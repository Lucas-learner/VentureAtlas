"""投迹 · AI 硬件与 AI 应用早期项目雷达。仅依赖 Python 3.9+ 标准库、SQLite 与 curl。"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.entities import name2codepoint
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "var/radar.sqlite3"
DEFAULT_EXPORT_JSON = ROOT / "var/radar_export.json"
DEFAULT_HTML = ROOT / "pilot/radar.html"
USER_AGENT = "VentureAtlas/2.0 (+https://example.local)"

SUB_SECTORS = (
    "具身与机器人",
    "穿戴与随身硬件",
    "世界模型与物理AI",
    "端侧与智能设备",
    "企业工作流Agent",
    "垂直行业应用",
    "Agent安全与配套",
    "消费与内容应用",
)
ENTITY_TYPES = ("创业团队", "大厂新品", "个人开源")
VALID_RELEVANCE = {"", "follow", "noise"}

SOURCES = [
    ("TechCrunch AI", "rss_paged", "global_news", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("SiliconANGLE", "rss_paged", "global_news", "https://siliconangle.com/feed/"),
    ("Tech.eu", "rss_paged", "global_funding", "https://tech.eu/feed/"),
    ("Crunchbase News", "rss_paged", "global_funding", "https://news.crunchbase.com/feed/"),
    ("Product Hunt", "atom", "launch", "https://www.producthunt.com/feed"),
    ("YC Launches", "yc_json_paged", "launch", "https://www.ycombinator.com/launches"),
    ("Show HN", "hn_json_paged", "launch", "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn&numericFilters=points%3E15&hitsPerPage=50"),
    ("Hackster.io", "atom", "hardware", "https://www.hackster.io/news.rss"),
    ("The Robot Report", "rss_paged", "hardware", "https://www.therobotreport.com/feed/"),
    ("投资界 Pedaily", "pedaily_paged", "cn_vc", "https://news.pedaily.cn/"),
    ("极客公园 GeekPark", "rss", "cn_tech", "https://www.geekpark.net/rss"),
    ("量子位 QbitAI", "rss_paged", "cn_tech", "https://www.qbitai.com/feed"),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_items(
    url TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_group TEXT NOT NULL,
    title TEXT NOT NULL,
    published TEXT,
    discovered TEXT NOT NULL,
    summary TEXT,
    extra_json TEXT,
    digest TEXT,
    triage_status TEXT DEFAULT 'pending',
    triage_json TEXT
);
CREATE TABLE IF NOT EXISTS projects(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    aliases_json TEXT NOT NULL,
    canonical_url TEXT,
    domain TEXT NOT NULL,
    sub_sector TEXT NOT NULL,
    market TEXT NOT NULL,
    one_liner TEXT DEFAULT '',
    entity_type TEXT DEFAULT '创业团队',
    lead TEXT NOT NULL,
    open_question TEXT,
    is_baseline INTEGER DEFAULT 0,
    first_seen TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    raw_url TEXT NOT NULL,
    source TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence_url TEXT NOT NULL,
    evidence_label TEXT,
    funding_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, raw_url)
);
CREATE TABLE IF NOT EXISTS feedback(
    project_id TEXT PRIMARY KEY,
    watched INTEGER DEFAULT 0,
    relevance TEXT DEFAULT '',
    card_issue INTEGER DEFAULT 0,
    note TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs(
    time TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    found INTEGER NOT NULL,
    added INTEGER NOT NULL,
    message TEXT
);
CREATE TABLE IF NOT EXISTS llm_runs(
    time TEXT NOT NULL,
    stage TEXT NOT NULL,
    model TEXT NOT NULL,
    items_count INTEGER NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    duration_ms INTEGER,
    status TEXT NOT NULL,
    message TEXT
);
"""

XML_ALLOWED_ENTITIES = {"amp", "lt", "gt", "apos", "quot"}
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
BOT_WALL_MARKERS = (
    "just a moment...",
    "cf-browser-verification",
    "enable javascript and cookies to continue",
    "attention required! | cloudflare",
)
NON_COMPANY_HOSTS = {
    "techcrunch.com", "siliconangle.com", "tech.eu", "news.crunchbase.com",
    "producthunt.com", "ycombinator.com", "news.ycombinator.com", "hackster.io",
    "therobotreport.com", "news.pedaily.cn", "pedaily.cn", "geekpark.net",
    "qbitai.com", "twitter.com", "x.com", "youtube.com", "youtu.be",
    "linkedin.com", "medium.com", "substack.com",
}


def now_iso():
    """Return UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_str():
    """Return current UTC date as YYYY-MM-DD."""
    return datetime.now(timezone.utc).date().isoformat()


def dump_json(value):
    """Serialize JSON consistently with UTF-8 preservation."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def ensure_schema(db):
    """Create tables and migrate older v1 columns/feedback table non-destructively."""
    db.executescript(SCHEMA)
    proj_cols = {r[1] for r in db.execute("PRAGMA table_info(projects)").fetchall()}
    with db:
        if "one_liner" not in proj_cols:
            db.execute("ALTER TABLE projects ADD COLUMN one_liner TEXT DEFAULT ''")
        if "entity_type" not in proj_cols:
            db.execute("ALTER TABLE projects ADD COLUMN entity_type TEXT DEFAULT '创业团队'")

        fb_cols = {r[1] for r in db.execute("PRAGMA table_info(feedback)").fetchall()}
        if "verdict" in fb_cols and "relevance" not in fb_cols:
            old_rows = db.execute("SELECT project_id, verdict, note, updated_at FROM feedback").fetchall()
            db.execute("DROP TABLE feedback")
            db.execute(
                """CREATE TABLE feedback(
                       project_id TEXT PRIMARY KEY,
                       watched INTEGER DEFAULT 0,
                       relevance TEXT DEFAULT '',
                       card_issue INTEGER DEFAULT 0,
                       note TEXT DEFAULT '',
                       updated_at TEXT NOT NULL
                   )"""
            )
            for pid, verdict, note, upd in old_rows:
                watched = 1 if verdict == "watch" else 0
                rel = "follow" if verdict == "worth_digging" else ("noise" if verdict == "noise" else "")
                issue = 1 if verdict == "bad_card" else 0
                db.execute(
                    "INSERT INTO feedback VALUES(?,?,?,?,?,?)",
                    (pid, watched, rel, issue, note or "", upd),
                )


def fetch_url(url, max_time=20):
    """Fetch HTTPS/HTTP content via curl without bypassing anti-bot walls."""
    proc = subprocess.run(
        [
            "curl", "-sS", "-L", "--fail", "--max-time", str(max_time),
            "--retry", "1", "--proto", "=https,http", "--max-filesize", "6000000",
            "-A", USER_AGENT, url,
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode:
        err = proc.stderr.decode("utf-8", "replace").strip() or f"curl exit {proc.returncode}"
        raise OSError(err)
    return proc.stdout.decode("utf-8", "replace")


class TextExtractor(HTMLParser):
    """Extract clean readable text and title from HTML fragments or full pages."""

    def __init__(self):
        super().__init__()
        self.chunks = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth = max(0, self.skip_depth - 1)
        elif tag in ("p", "li", "div", "br", "h1", "h2", "h3", "h4", "tr"):
            self.chunks.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            cleaned = " ".join(data.split())
            if cleaned:
                self.chunks.append(cleaned)

    def get_text(self, limit=4000):
        raw = " ".join(self.chunks)
        raw = re.sub(r"\s*\n\s*", "\n", raw)
        raw = re.sub(r"[ \t]{2,}", " ", raw)
        return raw.strip()[:limit]


def html_to_text(raw_html, limit=800):
    """Strip HTML tags and decode entities into concise plain text."""
    if not raw_html:
        return ""
    parser = TextExtractor()
    parser.feed(html.unescape(raw_html))
    return parser.get_text(limit=limit)


def normalize_date(raw_date, fallback=None):
    """Normalize RFC 2822 / ISO-8601 / common date strings to YYYY-MM-DD."""
    fallback = fallback or today_str()
    if not raw_date:
        return fallback
    text = raw_date.strip()
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if m_iso:
        try:
            return date.fromisoformat(m_iso.group(1)).isoformat()
        except ValueError:
            pass
    try:
        dt = parsedate_to_datetime(text)
        return dt.date().isoformat()
    except (TypeError, ValueError):
        pass
    m_cn = re.search(r"(\d{4})\D(\d{1,2})\D(\d{1,2})", text)
    if m_cn:
        try:
            return date(int(m_cn.group(1)), int(m_cn.group(2)), int(m_cn.group(3))).isoformat()
        except ValueError:
            pass
    return fallback


def sanitize_xml(raw_xml):
    """Clean invalid XML control characters and non-XML named HTML entities."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", raw_xml)

    def _replace_entity(match):
        name = match.group(1)
        if name in XML_ALLOWED_ENTITIES:
            return match.group(0)
        cp = name2codepoint.get(name)
        return f"&#{cp};" if cp is not None else ""

    cleaned = re.sub(r"&([a-zA-Z][a-zA-Z0-9]*);", _replace_entity, cleaned)
    return cleaned.lstrip("\ufeff \t\r\n")


def _child_text(elem, *names):
    for name in names:
        node = elem.find(name)
        if node is not None and node.text and node.text.strip():
            return node.text.strip()
    return ""


def parse_rss_or_atom(raw_xml, fallback_date=None):
    """Parse RSS 2.0 or Atom feeds into normalized item dictionaries."""
    fallback_date = fallback_date or today_str()
    cleaned = sanitize_xml(raw_xml)
    if cleaned.lstrip().lower().startswith("<!doctype html") or "<html" in cleaned[:240].lower():
        raise ValueError("返回内容为 HTML 而非 XML Feed")
    root = ET.fromstring(cleaned)
    items = []

    rss_items = root.findall(".//item")
    if rss_items:
        for item in rss_items:
            title = html.unescape(_child_text(item, "title"))
            link = _child_text(item, "link", "guid")
            pub = _child_text(
                item,
                "pubDate",
                "{http://purl.org/dc/elements/1.1/}date",
                "published",
                "updated",
            )
            desc = _child_text(
                item,
                "description",
                "{http://purl.org/rss/1.0/modules/content/}encoded",
            )
            if title and link.startswith(("http://", "https://")):
                items.append({
                    "url": link.strip(),
                    "title": " ".join(title.split()),
                    "published": normalize_date(pub, fallback_date),
                    "summary": html_to_text(desc, 600),
                    "extra": {},
                })
        return items

    atom_ns = "{http://www.w3.org/2005/Atom}"
    entries = root.findall(f".//{atom_ns}entry") or root.findall(".//entry")
    for entry in entries:
        title = html.unescape(_child_text(entry, f"{atom_ns}title", "title"))
        link = ""
        for lnk in entry.findall(f"{atom_ns}link") + entry.findall("link"):
            rel = lnk.attrib.get("rel", "alternate")
            href = lnk.attrib.get("href", "")
            if href and rel == "alternate":
                link = href
                break
            if href and not link:
                link = href
        pub = _child_text(entry, f"{atom_ns}published", f"{atom_ns}updated", "published", "updated")
        desc = _child_text(entry, f"{atom_ns}content", f"{atom_ns}summary", "content", "summary")
        if title and link.startswith(("http://", "https://")):
            items.append({
                "url": link.strip(),
                "title": " ".join(title.split()),
                "published": normalize_date(pub, fallback_date),
                "summary": html_to_text(desc, 600),
                "extra": {},
            })
    return items


def parse_yc_launches(raw_json, fallback_date=None):
    """Parse YC Launches JSON feed."""
    fallback_date = fallback_date or today_str()
    data = json.loads(raw_json)
    items = []
    for hit in data.get("hits", []):
        launch_url = hit.get("search_path") or ""
        if not launch_url and hit.get("slug"):
            launch_url = f"https://www.ycombinator.com/launches/{hit['slug']}"
        title = (hit.get("title") or "").strip()
        if not launch_url or not title:
            continue
        company = hit.get("company") or {}
        tagline = (hit.get("tagline") or "").strip()
        company_name = (company.get("name") or "").strip()
        company_url = (company.get("url") or "").strip()
        tags = company.get("tags") or []
        batch = company.get("batch") or ""
        summary_parts = [
            p for p in [
                tagline,
                f"公司: {company_name}" if company_name else "",
                f"批次: {batch}" if batch else "",
                f"标签: {', '.join(tags)}" if tags else "",
            ] if p
        ]
        items.append({
            "url": launch_url,
            "title": " ".join(title.split()),
            "published": normalize_date(hit.get("created_at"), fallback_date),
            "summary": " | ".join(summary_parts)[:600],
            "extra": {
                "company_name": company_name,
                "company_url": company_url,
                "batch": batch,
                "tags": tags,
            },
        })
    return items


def parse_show_hn(raw_json, fallback_date=None):
    """Parse Show HN Algolia JSON payload."""
    fallback_date = fallback_date or today_str()
    data = json.loads(raw_json)
    items = []
    for hit in data.get("hits", []):
        oid = str(hit.get("objectID") or "").strip()
        title = (hit.get("title") or "").strip()
        if not oid or not title:
            continue
        hn_url = f"https://news.ycombinator.com/item?id={oid}"
        story_url = (hit.get("url") or "").strip()
        story_text = html_to_text(hit.get("story_text") or "", 500)
        points = hit.get("points") or 0
        comments = hit.get("num_comments") or 0
        summary = story_text or f"Show HN ({points} points, {comments} comments) -> {story_url}"
        items.append({
            "url": hn_url,
            "title": " ".join(title.split()),
            "published": normalize_date(hit.get("created_at"), fallback_date),
            "summary": summary[:600],
            "extra": {
                "story_url": story_url,
                "points": points,
                "num_comments": comments,
            },
        })
    return items


def parse_pedaily_html(raw_html, fallback_date=None):
    """Parse Pedaily news list HTML, extracting per-row YYYY-MM-DD timestamps when present."""
    fallback_date = fallback_date or today_str()
    best_by_url = {}
    blocks = re.findall(r"<li[^>]*>(.*?)</li>", raw_html, re.S) or [raw_html]
    link_re = re.compile(r'<a[^>]+href="(https://news\.pedaily\.cn/(\d{6})/\d+\.shtml)"[^>]*>(.*?)</a>', re.S)
    for block in blocks:
        row_date_m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", block)
        for url, yyyymm, inner in link_re.findall(block):
            title = " ".join(re.sub(r"<[^>]+>", "", html.unescape(inner)).split())
            if len(title) < 4:
                continue
            prev = best_by_url.get(url)
            if not prev or len(title) > len(prev["title"]):
                if row_date_m:
                    pub = row_date_m.group(1)
                elif fallback_date.replace("-", "").startswith(yyyymm):
                    pub = fallback_date
                else:
                    pub = f"{yyyymm[:4]}-{yyyymm[4:]}-01"
                best_by_url[url] = {
                    "url": url,
                    "title": title,
                    "published": pub,
                    "summary": "",
                    "extra": {},
                }
    return list(best_by_url.values())


def parse_source_payload(kind, raw_text, fallback_date=None):
    """Dispatch fetched source payload to the appropriate parser."""
    if kind in ("rss", "rss_paged", "atom"):
        return parse_rss_or_atom(raw_text, fallback_date)
    if kind in ("yc_json", "yc_json_paged"):
        return parse_yc_launches(raw_text, fallback_date)
    if kind in ("hn_json", "hn_json_paged"):
        return parse_show_hn(raw_text, fallback_date)
    if kind in ("pedaily_html", "pedaily_paged"):
        return parse_pedaily_html(raw_text, fallback_date)
    raise ValueError(f"未知信源类型: {kind}")


def build_page_urls(kind, base_url, pages):
    """Generate page URLs up to requested page depth for paginated sources."""
    pages = max(1, int(pages))
    if kind == "rss_paged":
        urls = [base_url]
        sep = "&" if "?" in base_url else "?"
        for p in range(2, pages + 1):
            urls.append(f"{base_url}{sep}paged={p}")
        return urls
    if kind in ("yc_json_paged", "hn_json_paged"):
        sep = "&" if "?" in base_url else "?"
        return [f"{base_url}{sep}page={p}" for p in range(pages)]
    if kind == "pedaily_paged":
        # Fetch chronological pages; sample deeper pages when pages >= 3 to cover multiple days.
        if pages == 1:
            return [base_url]
        page_nums = [1, 3, 6] if pages == 3 else [1, 2, 4, 7, 10][:pages]
        urls = [base_url if p == 1 else f"{base_url.rstrip('/')}/{p}/" for p in page_nums]
        return urls
    return [base_url]


def collect(db, source_filter=None, pages=1):
    """Fetch all configured sources (optionally multi-page), upsert raw_items, and log runs."""
    ts = now_iso()
    today = today_str()
    has_failure = False
    for name, kind, group, url in SOURCES:
        if source_filter and name != source_filter:
            continue
        found = added = 0
        status = "成功"
        msg = ""
        page_urls = build_page_urls(kind, url, pages)
        seen_urls = set()
        try:
            for idx, page_url in enumerate(page_urls):
                try:
                    raw_text = fetch_url(page_url)
                    items = parse_source_payload(kind, raw_text, fallback_date=today)
                except Exception as exc:
                    if idx == 0:
                        raise
                    msg = f"第{idx+1}页停止: {str(exc)[:120]}"
                    break
                if not items:
                    if idx == 0:
                        raise ValueError("解析结果为空，需检查信源格式")
                    break
                new_on_page = 0
                with db:
                    for item in items:
                        if item["url"] in seen_urls:
                            continue
                        seen_urls.add(item["url"])
                        found += 1
                        new_on_page += 1
                        cur = db.execute(
                            """INSERT OR IGNORE INTO raw_items
                               (url, source, source_group, title, published, discovered, summary, extra_json, digest)
                               VALUES(?,?,?,?,?,?,?,?,?)""",
                            (
                                item["url"],
                                name,
                                group,
                                item["title"],
                                item["published"],
                                ts,
                                item.get("summary", ""),
                                dump_json(item.get("extra", {})),
                                hashlib.sha256((item["title"] + item.get("summary", "")).encode()).hexdigest()[:16],
                            ),
                        )
                        added += cur.rowcount
                if new_on_page == 0:
                    break
        except Exception as exc:
            status = "失败"
            msg = str(exc)[:300]
            has_failure = True
        with db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)", (ts, name, status, found, added, msg))
        print(dump_json({"source": name, "status": status, "found": found, "added": added, "error": msg}))
    return has_failure


def extract_anthropic_text(resp_json):
    """Extract only text blocks from Anthropic-compatible responses (skipping thinking blocks)."""
    blocks = resp_json.get("content") or []
    texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(t for t in texts if t).strip()


def parse_json_response(text):
    """Extract JSON object or array from LLM text, tolerating code fences and surrounding prose."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start = cleaned.find(open_ch)
        end = cleaned.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError(f"无法从模型输出解析 JSON: {cleaned[:200]}")


def _call_llm_http(stage, system_prompt, user_prompt, items_count=1, max_tokens=4096):
    """Execute Anthropic-compatible LLM HTTP request (thread-safe, no DB access)."""
    base = os.environ.get("ANTHROPIC_BASE_URL", "").strip().rstrip("/")
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    model = os.environ.get("ATLAS_LLM_MODEL", "kimi-for-coding").strip() or "kimi-for-coding"
    if not base or not key:
        raise RuntimeError("缺少 ANTHROPIC_BASE_URL 或 ANTHROPIC_API_KEY 环境变量")
    endpoint = base + ("/messages" if base.endswith("/v1") else "/v1/messages")
    payload = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
    }, ensure_ascii=False)

    t0 = time.monotonic()
    in_tok = out_tok = 0
    status = "成功"
    msg = ""
    try:
        last_err = None
        for attempt in range(2):
            proc = subprocess.run(
                [
                    "curl", "-sS", "--max-time", "180", "-X", "POST", endpoint,
                    "-H", "content-type: application/json",
                    "-H", f"x-api-key: {key}",
                    "-H", "anthropic-version: 2023-06-01",
                    "-d", "@-",
                ],
                input=payload.encode("utf-8"),
                capture_output=True,
                check=False,
            )
            if proc.returncode == 0:
                break
            last_err = OSError(proc.stderr.decode("utf-8", "replace").strip() or f"curl exit {proc.returncode}")
            if attempt == 0:
                time.sleep(2)
        else:
            raise last_err
        resp = json.loads(proc.stdout.decode("utf-8", "replace"))
        if resp.get("type") == "error" or "error" in resp:
            raise RuntimeError(dump_json(resp.get("error", resp)))
        usage = resp.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        text = extract_anthropic_text(resp)
        if not text:
            raise ValueError("模型未返回 text 内容")
        parsed = parse_json_response(text)
        return parsed, {
            "time": now_iso(), "stage": stage, "model": model, "items_count": items_count,
            "input_tokens": in_tok, "output_tokens": out_tok,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "status": status, "message": msg,
        }
    except Exception as exc:
        meta = {
            "time": now_iso(), "stage": stage, "model": model, "items_count": items_count,
            "input_tokens": in_tok, "output_tokens": out_tok,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "status": "失败", "message": str(exc)[:300],
        }
        exc.llm_meta = meta
        raise


def _record_llm_run(db, meta):
    with db:
        db.execute(
            "INSERT INTO llm_runs VALUES(?,?,?,?,?,?,?,?,?)",
            (
                meta["time"], meta["stage"], meta["model"], meta["items_count"],
                meta["input_tokens"], meta["output_tokens"], meta["duration_ms"],
                meta["status"], meta["message"],
            ),
        )


def call_llm(db, stage, system_prompt, user_prompt, items_count=1, max_tokens=4096):
    """Call LLM and record token metrics to SQLite."""
    try:
        parsed, meta = _call_llm_http(stage, system_prompt, user_prompt, items_count, max_tokens)
        _record_llm_run(db, meta)
        return parsed
    except Exception as exc:
        if hasattr(exc, "llm_meta"):
            _record_llm_run(db, exc.llm_meta)
        raise


TRIAGE_SYSTEM = """你是服务早期投资研究团队的线索粗筛助理（对标阿尔法公社、嘉程资本周报视角）。
聚焦两个赛道：**AI 硬件** 与 **AI 应用**。

严格保留（keep=true）的范围：
1. **AI 硬件**：机器人与具身智能、穿戴与随身 AI 硬件、端侧与智能设备、以及直接驱动物理/机器人控制的世界模型与 VLA 技术；
2. **AI 应用**：企业工作流 Agent、垂直行业应用（医疗/金融/制造/法律/销售等）、消费与内容应用，以及**紧贴 Agent 落地的语音交互、安全合规、评测与沙箱配套工具**；
3. 上述方向的一级市场股权融资（含种子轮、A轮及作市场资金动向参考的成长/成熟轮）与创始人创业动向。

必须淘汰（keep=false）的噪音：
- 宏观政策文件、政府规划、产业基金/子基金设立公示；
- IPO、二级市场股价、富豪榜、纯财报新闻、大会泛泛观点或综述；
- 与具体 AI 硬件或应用无关的纯底层算力芯片/数据中心/通用千亿基座大模型榜单新闻；
- 无产品化或可复用项目价值的周末 DIY 娱乐小玩具。

注意同时准确标注主体类型 `entity_type_hint`：`创业团队` / `大厂新品` / `个人开源`。

只输出合法 JSON 数组，不要额外说明。每个元素字段：
{"url": "...", "keep": true/false, "domain": "AI 硬件"|"AI 应用"|"", "entity_type_hint": "创业团队"|"大厂新品"|"个人开源", "signal_type": "产品发布"|"开源硬件与社区"|"创始人动向"|"融资动态"|"", "has_funding": true/false, "market": "中国"|"美国"|"海外其他", "priority": "high"|"medium"|"low", "project_name_hint": "简短项目名", "reason": "一句话说明理由"}"""


def _week_bucket(pub_str):
    try:
        d = date.fromisoformat((pub_str or "")[:10])
        iso = d.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    except ValueError:
        return "0000-W00"


def screen(db, limit=160, batch_size=10, workers=3):
    """Run Stage 1 batch LLM triage interleaved across sources and weeks."""
    all_pending = db.execute(
        """SELECT url, source, published, title, summary
           FROM raw_items
           WHERE triage_status='pending'
           ORDER BY published DESC, discovered DESC"""
    ).fetchall()

    # Interleave across (source, week_bucket) so limited runs cover full 30-day window evenly.
    buckets = defaultdict(list)
    for row in all_pending:
        buckets[(row[1], _week_bucket(row[2]))].append(row)
    ordered_keys = sorted(buckets.keys(), key=lambda k: k[1], reverse=True)
    rows = []
    while len(rows) < limit and any(buckets[k] for k in ordered_keys):
        for k in ordered_keys:
            if buckets[k] and len(rows) < limit:
                rows.append(buckets[k].pop(0))

    if not rows:
        print("没有待粗筛的原始条目。")
        return {"processed": 0, "kept": 0, "dropped": 0}

    batches = [rows[i:i + batch_size] for i in range(0, len(rows), batch_size)]

    def _run_batch(idx_batch):
        idx, batch = idx_batch
        payload = [
            {
                "url": r[0], "source": r[1], "published": r[2],
                "title": r[3], "summary": (r[4] or "")[:260],
            }
            for r in batch
        ]
        user_prompt = f"请对以下 {len(payload)} 条原始条目逐一判定，返回等长 JSON 数组：\n" + json.dumps(payload, ensure_ascii=False)
        parsed, meta = _call_llm_http("screen", TRIAGE_SYSTEM, user_prompt, items_count=len(batch))
        return idx, batch, parsed, meta

    kept = dropped = 0
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
        futures = [pool.submit(_run_batch, (i + 1, b)) for i, b in enumerate(batches)]
        for fut in as_completed(futures):
            try:
                idx, batch, results, meta = fut.result()
                _record_llm_run(db, meta)
            except Exception as exc:
                if hasattr(exc, "llm_meta"):
                    _record_llm_run(db, exc.llm_meta)
                print(dump_json({"error": str(exc)[:200]}))
                continue
            if not isinstance(results, list):
                continue
            by_url = {item.get("url"): item for item in results if isinstance(item, dict) and item.get("url")}
            b_kept = b_drop = 0
            with db:
                for url, *_ in batch:
                    res = by_url.get(url)
                    if not res:
                        continue
                    is_keep = bool(res.get("keep"))
                    status = "keep" if is_keep else "drop"
                    if is_keep:
                        kept += 1
                        b_kept += 1
                    else:
                        dropped += 1
                        b_drop += 1
                    db.execute(
                        "UPDATE raw_items SET triage_status=?, triage_json=? WHERE url=?",
                        (status, dump_json(res), url),
                    )
            print(dump_json({"batch": idx, "size": len(batch), "kept": b_kept, "dropped": b_drop}))
    return {"processed": kept + dropped, "kept": kept, "dropped": dropped}


def fetch_readable_context(raw_url, title, summary, extra):
    """Fetch article and linked product page text safely; fall back to RSS/API summary on failure."""
    parts = [f"标题: {title}"]
    if summary:
        parts.append(f"摘要: {summary}")
    if extra:
        parts.append(f"附加元数据: {dump_json(extra)}")

    urls_to_try = [raw_url]
    for k in ("story_url", "company_url"):
        u = (extra or {}).get(k)
        if u and u.startswith(("http://", "https://")) and u not in urls_to_try:
            urls_to_try.append(u)

    fetched_any = False
    for idx, u in enumerate(urls_to_try):
        try:
            body = fetch_url(u, max_time=15)
            lower = body[:2000].lower()
            if any(marker in lower for marker in BOT_WALL_MARKERS):
                parts.append(f"[来源页面 {u} 存在访问验证，已跳过]")
                continue
            text = html_to_text(body, limit=2400 if idx == 0 else 1600)
            if len(text) > 120:
                parts.append(f"[抓取正文 {u}]:\n{text}")
                fetched_any = True
        except Exception as exc:
            parts.append(f"[抓取 {u} 失败: {str(exc)[:100]}]")
    return "\n\n".join(parts)[:6200], fetched_any


ENRICH_SYSTEM = """你是服务早期投资团队的研究员，需要把原始线索提炼成高度克制、一目了然的项目卡。
请严格遵守以下写作规范：
1. **one_liner（一句话定位）**：不超过 32 个汉字，直白说清「给谁用 + 帮他解决什么问题」。
2. **lead（核心设计与场景）**：**严格控制在 2 句话、65–110 个汉字以内**！讲清“哪项产品设计或技术机制最有价值”，并用 1 个材料中真实存在的具体场景说明。
   - 严禁把新闻发布/融资当导语；严禁公关套话；
   - 严禁在中文句子中夹杂未翻译的英文普通词（如 engagement、take care of you、dedicated hardware），专有名词/产品型号/技术缩写除外；
   - 若原文未披露具体产品形态，只用 1–2 句如实写清“目前仅披露方向或融资用途，具体产品形态待公开”。
3. **open_question（待核验）**：1 句短句（≤45 字），指出当前最缺哪项商业或技术验证证据。
4. **受控枚举**：
   - `entity_type` 必须严格从以下三选一：`"创业团队"` | `"大厂新品"` | `"个人开源"`
   - `sub_sector` 必须严格从以下 8 项中选一项：
     AI 硬件：`具身与机器人` / `穿戴与随身硬件` / `世界模型与物理AI` / `端侧与智能设备`
     AI 应用：`企业工作流Agent` / `垂直行业应用` / `Agent安全与配套` / `消费与内容应用`
5. **禁止编造**：`canonical_url` 仅填写原文明确提及的公司**独立官网或 GitHub 仓库**（严禁填写 TechCrunch/Tech.eu/Product Hunt/YC/HN/推特等媒体或社区帖子链接），没有则留空 `""`；未提及金额填 `"未披露"`。若读完发现非目标项目，将 `skip_after_reading` 设为 true。

只输出单个合法 JSON 对象：
{
  "skip_after_reading": false,
  "skip_reason": "",
  "project_name": "规范项目或公司名",
  "aliases": ["中英文别名"],
  "canonical_url": "",
  "domain": "AI 硬件" 或 "AI 应用",
  "sub_sector": "8项受控枚举之一",
  "entity_type": "创业团队" 或 "大厂新品" 或 "个人开源",
  "market": "中国" 或 "美国" 或 "海外其他",
  "one_liner": "≤32字：给谁用 + 干什么",
  "lead": "65-110字：核心设计 + 1个具体场景",
  "signal_date": "YYYY-MM-DD",
  "signal_type": "产品发布" 或 "开源硬件与社区" 或 "创始人动向" 或 "融资动态",
  "signal_summary": "1句话客观事件事实（≤60字）",
  "evidence_label": "4-10字原文标签",
  "open_question": "≤45字最关键待核验问题",
  "funding": null 或 {"round": "如 天使轮/Seed/Series A", "amount_raw": "原文金额如 近2亿元/€6M/未披露", "investors": ["投资方"], "summary": "≤35字说明产品形态与核心业务"}
}"""


def normalize_canonical_key(url):
    """Normalize canonical URL into a stable domain or github owner/repo key, ignoring media/aggregator hosts."""
    if not url:
        return ""
    parsed = urlsplit(url.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return ""
    if any(host == h or host.endswith("." + h) for h in NON_COMPANY_HOSTS):
        return ""
    if host == "github.com":
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2:
            return f"github.com/{parts[0].lower()}/{parts[1].lower()}"
        return ""
    return host


def _slug_id(name, canonical_key):
    seed = canonical_key or name.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24]
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{h}" if slug else f"proj-{h}"


def _normalize_sub_sector(raw_val, domain):
    val = (raw_val or "").strip()
    if val in SUB_SECTORS:
        return val
    for s in SUB_SECTORS:
        if s in val or val in s:
            return s
    return "具身与机器人" if domain == "AI 硬件" else "企业工作流Agent"


def _normalize_entity_type(raw_val):
    val = (raw_val or "").strip()
    return val if val in ENTITY_TYPES else "创业团队"


def upsert_enriched_project(db, raw_url, source, evidence_url, card):
    """Merge enriched card into existing non-baseline project or create a new project + signal."""
    ts = now_iso()
    name = (card.get("project_name") or "").strip()
    if not name:
        raise ValueError("缺少 project_name")
    aliases = [a.strip() for a in (card.get("aliases") or []) if isinstance(a, str) and a.strip()]
    canonical_url = (card.get("canonical_url") or "").strip()
    canon_key = normalize_canonical_key(canonical_url)
    if not canon_key or canonical_url == raw_url:
        canonical_url = ""
    candidate_names = {name.lower(), *(a.lower() for a in aliases)}

    existing = None
    for row in db.execute(
        "SELECT id, name, aliases_json, canonical_url, one_liner, lead, open_question, first_seen FROM projects WHERE is_baseline=0"
    ).fetchall():
        pid, pname, pali_json, pcanon, pone, plead, pq, pfirst = row
        p_aliases = json.loads(pali_json)
        p_names = {pname.lower(), *(a.lower() for a in p_aliases)}
        p_key = normalize_canonical_key(pcanon)
        if (canon_key and p_key and canon_key == p_key) or (candidate_names & p_names):
            existing = {
                "id": pid, "name": pname, "aliases": p_aliases,
                "canonical_url": pcanon or canonical_url,
                "one_liner": pone or "", "lead": plead, "open_question": pq, "first_seen": pfirst,
            }
            break

    sig_date = normalize_date(card.get("signal_date"), today_str())
    domain = card.get("domain") if card.get("domain") in ("AI 硬件", "AI 应用") else "AI 应用"
    sub_sector = _normalize_sub_sector(card.get("sub_sector"), domain)
    entity_type = _normalize_entity_type(card.get("entity_type"))
    market = card.get("market") if card.get("market") in ("中国", "美国", "海外其他") else "海外其他"
    sig_type = card.get("signal_type") or "产品发布"
    one_liner = (card.get("one_liner") or "").strip()
    lead = (card.get("lead") or "").strip()
    open_q = (card.get("open_question") or "").strip()
    funding = card.get("funding")
    funding_json = dump_json(funding) if isinstance(funding, dict) and (funding.get("round") or funding.get("amount_raw")) else None

    with db:
        if existing:
            pid = existing["id"]
            merged_aliases = [a for a in dict.fromkeys([*existing["aliases"], name, *aliases]) if a.lower() != existing["name"].lower()]
            first_seen = min(existing["first_seen"], sig_date)
            db.execute(
                """UPDATE projects
                   SET aliases_json=?, canonical_url=?, sub_sector=?, entity_type=?,
                       one_liner=?, lead=?, open_question=?, first_seen=?, updated_at=?
                   WHERE id=?""",
                (
                    dump_json(merged_aliases),
                    existing["canonical_url"],
                    sub_sector,
                    entity_type,
                    one_liner or existing["one_liner"],
                    lead if lead else existing["lead"],
                    open_q or existing["open_question"],
                    first_seen,
                    sig_date if sig_date > existing["first_seen"] else ts[:10],
                    pid,
                ),
            )
        else:
            pid = _slug_id(name, canon_key)
            dedup_aliases = [a for a in dict.fromkeys(aliases) if a.lower() != name.lower()]
            db.execute(
                """INSERT INTO projects
                   (id, name, aliases_json, canonical_url, domain, sub_sector, market, one_liner, entity_type, lead, open_question, is_baseline, first_seen, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,0,?,?)""",
                (
                    pid, name, dump_json(dedup_aliases), canonical_url, domain, sub_sector,
                    market, one_liner, entity_type, lead, open_q, sig_date, sig_date,
                ),
            )
        db.execute(
            """INSERT OR IGNORE INTO signals
               (project_id, raw_url, source, signal_date, signal_type, summary, evidence_url, evidence_label, funding_json, created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                pid, raw_url, source, sig_date, sig_type,
                (card.get("signal_summary") or "").strip(),
                evidence_url, (card.get("evidence_label") or "原文链接").strip(),
                funding_json, ts,
            ),
        )
    return pid, bool(existing)


def select_enrich_candidates(db, limit=28):
    """Select candidates balanced across AI 硬件/AI 应用, sources, and dates, favoring startups."""
    rows = db.execute(
        """SELECT r.url, r.source, r.title, r.published, r.summary, r.extra_json, r.triage_json
           FROM raw_items r
           WHERE r.triage_status='keep'
             AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.raw_url = r.url)"""
    ).fetchall()

    def _bucket(domain):
        by_source = defaultdict(list)
        for url, source, title, pub, summary, extra_s, triage_s in rows:
            triage = json.loads(triage_s or "{}")
            dom = triage.get("domain") or "AI 应用"
            if dom != domain:
                continue
            extra = json.loads(extra_s or "{}")
            ent = triage.get("entity_type_hint") or "创业团队"
            ent_rank = 0 if ent == "创业团队" else (1 if ent == "个人开源" else 2)
            prio = PRIORITY_RANK.get(triage.get("priority", "low"), 2)
            by_source[source].append({
                "url": url, "source": source, "title": title, "published": pub or "",
                "summary": summary or "", "extra": extra, "triage": triage, "domain": dom,
                "sort_key": (ent_rank, prio, -(int(pub.replace("-", "")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub or "") else 0)),
            })
        queues = [sorted(v, key=lambda x: x["sort_key"]) for _, v in sorted(by_source.items())]
        interleaved = []
        while any(queues):
            for q in queues:
                if q:
                    interleaved.append(q.pop(0))
        return interleaved

    hw = _bucket("AI 硬件")
    app = _bucket("AI 应用")
    chosen = []
    i = j = 0
    while len(chosen) < limit and (i < len(hw) or j < len(app)):
        if i < len(hw):
            chosen.append(hw[i])
            i += 1
        if len(chosen) < limit and j < len(app):
            chosen.append(app[j])
            j += 1
    return chosen


def enrich(db, limit=28, workers=3):
    """Fetch first-hand context concurrently, generate concise cards, and merge entities."""
    candidates = select_enrich_candidates(db, limit=limit)
    if not candidates:
        print("没有待精读入库的候选条目。")
        return {"processed": 0, "created": 0, "merged": 0, "dropped": 0}

    def _process_one(item):
        ctx, fetched_any = fetch_readable_context(item["url"], item["title"], item["summary"], item["extra"])
        user_prompt = (
            f"信源: {item['source']}\n发布日期: {item['published']}\n原始链接: {item['url']}\n"
            f"粗筛提示: {dump_json(item['triage'])}\n\n请根据以下可用材料生成结构化项目卡：\n{ctx}"
        )
        card, meta = _call_llm_http("enrich", ENRICH_SYSTEM, user_prompt, items_count=1)
        return item, card, fetched_any, meta

    created = merged = dropped = 0
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
        futures = [pool.submit(_process_one, c) for c in candidates]
        for fut in as_completed(futures):
            try:
                item, card, fetched_any, meta = fut.result()
                _record_llm_run(db, meta)
            except Exception as exc:
                if hasattr(exc, "llm_meta"):
                    _record_llm_run(db, exc.llm_meta)
                print(dump_json({"error": str(exc)[:200]}))
                continue

            if card.get("skip_after_reading"):
                dropped += 1
                triage = item["triage"]
                triage["drop_after_read_reason"] = card.get("skip_reason", "")
                with db:
                    db.execute(
                        "UPDATE raw_items SET triage_status='drop_after_read', triage_json=? WHERE url=?",
                        (dump_json(triage), item["url"]),
                    )
                print(dump_json({"url": item["url"], "action": "drop_after_read"}))
                continue

            evidence_url = item["extra"].get("story_url") or item["url"]
            pid, was_merged = upsert_enriched_project(db, item["url"], item["source"], evidence_url, card)
            if was_merged:
                merged += 1
            else:
                created += 1
            print(dump_json({
                "project_id": pid,
                "name": card.get("project_name"),
                "domain": card.get("domain"),
                "entity_type": card.get("entity_type"),
                "sub_sector": card.get("sub_sector"),
                "fetched_fulltext": fetched_any,
                "action": "merged" if was_merged else "created",
            }))
    return {"processed": created + merged + dropped, "created": created, "merged": merged, "dropped": dropped}


def reset_cards(db):
    """Clear generated projects and signals while preserving raw_items and feedback."""
    with db:
        db.execute("DELETE FROM signals")
        db.execute("DELETE FROM projects")


def build_export_payload(db):
    """Build complete data payload for radar_export.json and pilot/radar.html."""
    feedback_map = {
        pid: {
            "watched": bool(watched),
            "relevance": rel or "",
            "card_issue": bool(issue),
            "note": note or "",
            "updated_at": updated,
        }
        for pid, watched, rel, issue, note, updated in db.execute(
            "SELECT project_id, watched, relevance, card_issue, note, updated_at FROM feedback"
        ).fetchall()
    }
    signals_by_proj = defaultdict(list)
    funding_events = []

    proj_rows = db.execute(
        """SELECT id, name, aliases_json, canonical_url, domain, sub_sector, market,
                  one_liner, entity_type, lead, open_question, first_seen, updated_at
           FROM projects
           WHERE is_baseline=0
           ORDER BY updated_at DESC, first_seen DESC"""
    ).fetchall()
    proj_meta = {r[0]: r for r in proj_rows}

    for pid, raw_url, source, sdate, stype, summary, eurl, elabel, fjson in db.execute(
        """SELECT project_id, raw_url, source, signal_date, signal_type, summary, evidence_url, evidence_label, funding_json
           FROM signals
           ORDER BY signal_date DESC, id DESC"""
    ).fetchall():
        funding = json.loads(fjson) if fjson else None
        sig = {
            "raw_url": raw_url,
            "source": source,
            "signal_date": sdate,
            "signal_type": stype,
            "summary": summary,
            "evidence_url": eurl,
            "evidence_label": elabel or "原文链接",
            "funding": funding,
        }
        signals_by_proj[pid].append(sig)
        if funding and pid in proj_meta:
            pm = proj_meta[pid]
            funding_events.append({
                "project_id": pid,
                "project_name": pm[1],
                "domain": pm[4],
                "sub_sector": pm[5],
                "market": pm[6],
                "entity_type": pm[8] or "创业团队",
                "signal_date": sdate,
                "round": funding.get("round") or "未披露",
                "amount_raw": funding.get("amount_raw") or "未披露",
                "investors": funding.get("investors") or [],
                "summary": funding.get("summary") or summary,
                "evidence_url": eurl,
                "source": source,
            })

    projects = []
    for pid, name, ali_json, canon_url, dom, sub_sec, mkt, one_liner, ent_type, lead, open_q, first_s, upd in proj_rows:
        sigs = signals_by_proj.get(pid, [])
        primary_type = sigs[0]["signal_type"] if sigs else "产品发布"
        projects.append({
            "id": pid,
            "name": name,
            "aliases": json.loads(ali_json),
            "canonical_url": canon_url or "",
            "domain": dom,
            "sub_sector": sub_sec,
            "market": mkt,
            "one_liner": one_liner or "",
            "entity_type": ent_type or "创业团队",
            "signal_type": primary_type,
            "lead": lead,
            "open_question": open_q or "",
            "first_seen": first_s,
            "updated_at": upd,
            "signals": sigs,
            "feedback": feedback_map.get(pid),
        })

    latest_runs = {}
    for tm, src, status, found, added, msg in db.execute(
        "SELECT time, source, status, found, added, message FROM runs ORDER BY rowid"
    ).fetchall():
        latest_runs[src] = {"time": tm, "status": status, "found": found, "added": added, "message": msg or ""}

    source_funnel = []
    for name, kind, group, _ in SOURCES:
        triage_counts = dict(
            db.execute("SELECT triage_status, COUNT(*) FROM raw_items WHERE source=? GROUP BY triage_status", (name,)).fetchall()
        )
        date_span = db.execute(
            "SELECT MIN(published), MAX(published) FROM raw_items WHERE source=?", (name,)
        ).fetchone()
        enriched_cnt = db.execute(
            "SELECT COUNT(DISTINCT project_id) FROM signals WHERE source=?", (name,)
        ).fetchone()[0]
        run_info = latest_runs.get(name, {"time": "", "status": "未运行", "found": 0, "added": 0, "message": ""})
        source_funnel.append({
            "source": name,
            "kind": kind,
            "group": group,
            "last_status": run_info["status"],
            "last_time": run_info["time"],
            "last_found": run_info["found"],
            "last_error": run_info["message"],
            "min_date": (date_span[0] or "") if date_span else "",
            "max_date": (date_span[1] or "") if date_span else "",
            "total_raw": sum(triage_counts.values()),
            "pending": triage_counts.get("pending", 0),
            "kept": triage_counts.get("keep", 0),
            "dropped": triage_counts.get("drop", 0),
            "drop_after_read": triage_counts.get("drop_after_read", 0),
            "enriched_projects": enriched_cnt,
        })

    llm_summary = []
    for stage, model, calls, items_cnt, in_tok, out_tok, dur_ms in db.execute(
        """SELECT stage, model, COUNT(*), COALESCE(SUM(items_count),0),
                  COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0), COALESCE(SUM(duration_ms),0)
           FROM llm_runs
           GROUP BY stage, model"""
    ).fetchall():
        llm_summary.append({
            "stage": stage, "model": model, "calls": calls, "items": items_cnt,
            "input_tokens": in_tok, "output_tokens": out_tok, "duration_ms": dur_ms,
        })

    return {
        "generated_at": now_iso(),
        "reference_date": today_str(),
        "projects": projects,
        "funding": {"events": funding_events},
        "sources": source_funnel,
        "llm_summary": llm_summary,
    }


HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>投迹 · Venture Atlas</title>
<style>
:root {
  color-scheme: light;
  --bg: #fafaf8;
  --surface: #fffefd;
  --surface-soft: #f4f4f1;
  --sidebar: rgba(244, 244, 241, 0.88);
  --ink: #1d1d1f;
  --ink-body: #3a3a3e;
  --muted: #6e6e73;
  --faint: #98989d;
  --line: rgba(29, 29, 31, 0.08);
  --line-strong: rgba(29, 29, 31, 0.16);
  --accent: #303638;
  --accent-ink: #ffffff;
  --nav-active: #eaeae6;
  --nav-hover: rgba(234, 234, 230, 0.55);
  --hw-bg: #ecf5f0; --hw-ink: #264b3b;
  --app-bg: #edf3f9; --app-ink: #233e5c;
  --fund-bg: #f6f1ea; --fund-ink: #5a422b;
  --danger-ink: #8f2d27; --danger-bg: rgba(143, 45, 39, 0.08);
  --radius: 13px;
  --control: 9px;
  --shadow: 0 1px 2px rgba(20, 22, 24, 0.02), 0 8px 24px rgba(20, 22, 24, 0.025);
  --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Helvetica Neue", Arial, sans-serif;
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --bg: #131415;
  --surface: #1b1c1e;
  --surface-soft: #242629;
  --sidebar: rgba(24, 25, 27, 0.88);
  --ink: #f0f0ee;
  --ink-body: #c9cacf;
  --muted: #a2a3a8;
  --faint: #73757a;
  --line: rgba(255, 255, 255, 0.09);
  --line-strong: rgba(255, 255, 255, 0.18);
  --accent: #e5e7e6;
  --accent-ink: #161819;
  --nav-active: #2a2c2f;
  --nav-hover: rgba(255, 255, 255, 0.06);
  --hw-bg: rgba(98, 163, 132, 0.17); --hw-ink: #cbe8da;
  --app-bg: rgba(104, 148, 196, 0.17); --app-ink: #d2e3f5;
  --fund-bg: rgba(181, 145, 108, 0.17); --fund-ink: #ebd9c5;
  --danger-ink: #f08078; --danger-bg: rgba(240, 128, 120, 0.14);
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.28), 0 8px 24px rgba(0, 0, 0, 0.34);
}
*, *::before, *::after { box-sizing: border-box; }
html, body {
  margin: 0; min-height: 100%; background: var(--bg); color: var(--ink);
  font-family: var(--font-sans); -webkit-font-smoothing: antialiased;
  letter-spacing: -0.01em; line-height: 1.55;
}
a { color: var(--ink-body); text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
a:hover { color: var(--ink); }
button, select, input {
  font: inherit; font-size: 13px; color: var(--ink);
  border: 1px solid var(--line-strong); background: var(--surface);
  border-radius: var(--control); padding: 6px 11px;
}
button { cursor: pointer; transition: background .15s, border-color .15s; }
button:hover { background: var(--surface-soft); }
button[aria-pressed="true"] { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
.app-shell { min-height: 100dvh; display: grid; grid-template-columns: 218px minmax(0, 1fr); }
.sidebar {
  background: var(--sidebar); border-right: 1px solid var(--line);
  padding: 28px 16px 20px; display: flex; flex-direction: column;
  position: sticky; top: 0; height: 100dvh;
  backdrop-filter: blur(22px) saturate(120%);
}
.brand { padding: 0 10px; }
.brand-title { font-size: 19px; font-weight: 700; letter-spacing: -0.03em; }
.brand-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
.nav { margin-top: 32px; display: grid; gap: 6px; }
.nav-item {
  display: flex; align-items: center; justify-content: space-between;
  height: 40px; padding: 0 12px; border: 0; background: transparent;
  border-radius: var(--control); color: var(--muted); font-size: 14px; font-weight: 500; text-align: left;
}
.nav-item:hover { color: var(--ink); background: var(--nav-hover); }
.nav-item.active { color: var(--ink); background: var(--nav-active); font-weight: 600; }
.sidebar-foot { margin-top: auto; display: grid; gap: 8px; padding-top: 16px; border-top: 1px solid var(--line); }
.sidebar-foot .meta { font-size: 11px; color: var(--faint); padding: 0 4px; }
.main { padding: 30px 36px 64px; max-width: 1080px; width: 100%; }
.page-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; margin-bottom: 18px; flex-wrap: wrap; }
.page-head h1 { margin: 0; font-size: 24px; font-weight: 650; letter-spacing: -0.03em; }
.seg { display: inline-flex; background: var(--surface-soft); padding: 3px; border-radius: 10px; border: 1px solid var(--line); gap: 2px; }
.seg button { border: 0; background: transparent; padding: 5px 13px; border-radius: 7px; color: var(--muted); font-weight: 500; }
.seg button[aria-pressed="true"] { background: var(--surface); color: var(--ink); box-shadow: 0 1px 2px rgba(0,0,0,0.06); }
.filters {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  padding: 12px 0 16px; border-bottom: 1px solid var(--line); margin-bottom: 18px;
}
.chk { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--muted); margin-left: auto; cursor: pointer; }
.cards { display: grid; gap: 12px; max-width: 860px; }
article.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 18px 22px; box-shadow: var(--shadow);
}
.card-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 6px; }
.pills { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; color: var(--muted); }
.pill { padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 550; }
.pill-hw { background: var(--hw-bg); color: var(--hw-ink); }
.pill-app { background: var(--app-bg); color: var(--app-ink); }
.pill-fund { background: var(--fund-bg); color: var(--fund-ink); }
.pill-soft { background: var(--surface-soft); color: var(--muted); }
.card-title-row { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.card-title-row h2 { margin: 0; font-size: 19px; font-weight: 640; letter-spacing: -0.02em; }
.aliases { font-size: 12px; color: var(--faint); }
.one-liner { margin: 0 0 6px; font-size: 15px; font-weight: 560; color: var(--ink); line-height: 1.5; }
.lead { margin: 0 0 10px; font-size: 14px; font-weight: 400; color: var(--ink-body); line-height: 1.72; }
.open-q {
  margin: 0 0 10px; padding: 6px 11px; border-left: 2px solid var(--line-strong);
  font-size: 13px; color: var(--muted); background: var(--surface-soft); border-radius: 0 6px 6px 0;
}
details { margin-top: 8px; }
summary { cursor: pointer; font-size: 12.5px; font-weight: 550; color: var(--muted); width: fit-content; }
summary:hover { color: var(--ink); }
ol.timeline { margin: 8px 0 4px; padding-left: 18px; font-size: 13px; color: var(--ink-body); }
ol.timeline li { margin: 5px 0; }
.card-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--line);
}
.foot-left, .foot-right { display: flex; gap: 6px; align-items: center; }
.btn-subtle { padding: 4px 10px; font-size: 12px; border-radius: 7px; color: var(--muted); border-color: var(--line); background: transparent; }
.btn-subtle:hover { color: var(--ink); background: var(--surface-soft); }
.btn-subtle.is-issue[aria-pressed="true"] { background: var(--danger-bg); color: var(--danger-ink); border-color: transparent; }
.btn-subtle.is-noise[aria-pressed="true"] { background: var(--surface-soft); color: var(--ink); border-color: var(--line-strong); }
.note-row { margin-top: 8px; display: flex; gap: 8px; }
.note-row input { width: 100%; font-size: 12.5px; padding: 6px 10px; background: var(--bg); }
.notice {
  background: var(--surface-soft); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 14px; font-size: 13px; color: var(--muted); margin-bottom: 16px;
}
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 18px; }
.panel { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px 16px; box-shadow: var(--shadow); }
.panel h3 { margin: 0 0 10px; font-size: 14px; font-weight: 600; color: var(--ink); }
.bar-row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; margin: 6px 0; color: var(--ink-body); }
.bar-label { min-width: 108px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar-track { flex: 1; height: 6px; background: var(--surface-soft); border-radius: 4px; overflow: hidden; }
.bar-fill { height: 100%; background: var(--accent); opacity: 0.72; }
.table-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid var(--line); padding: 9px 12px; text-align: left; vertical-align: top; }
th { background: var(--surface-soft); font-weight: 600; font-size: 12px; color: var(--muted); }
tr:last-child td { border-bottom: 0; }
.empty { color: var(--muted); font-size: 14px; padding: 24px 0; }
[hidden] { display: none !important; }
@media (max-width: 820px) {
  .app-shell { grid-template-columns: 1fr; }
  .sidebar { position: static; height: auto; flex-direction: row; flex-wrap: wrap; align-items: center; gap: 10px; padding: 14px 16px; }
  .nav { margin-top: 0; grid-auto-flow: column; }
  .sidebar-foot { margin-top: 0; margin-left: auto; border-top: 0; padding-top: 0; grid-auto-flow: column; align-items: center; }
  .main { padding: 20px 16px 48px; }
}
</style>
</head>
<body>
<div class="app-shell">
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-title">投迹 Venture Atlas</div>
      <div class="brand-sub">AI 硬件与应用雷达</div>
    </div>
    <nav class="nav" aria-label="主视图">
      <button class="nav-item active" data-view="radar"><span>项目扫描</span><span id="nav-cnt-radar" class="meta"></span></button>
      <button class="nav-item" data-view="funding"><span>资金流向</span><span id="nav-cnt-fund" class="meta"></span></button>
      <button class="nav-item" data-view="sources"><span>信源状态</span><span id="nav-cnt-src" class="meta"></span></button>
    </nav>
    <div class="sidebar-foot">
      <button id="theme-toggle">切换深色</button>
      <button id="export-fb">导出反馈 JSON</button>
      <div id="gen-time" class="meta"></div>
    </div>
  </aside>

  <main class="main">
    <section id="view-radar">
      <div class="page-head">
        <h1>项目扫描</h1>
        <div class="seg" role="tablist" aria-label="项目范围">
          <button class="scope-tab" data-scope="all" aria-pressed="true">全部项目</button>
          <button class="scope-tab" data-scope="watched" aria-pressed="false">我的关注</button>
        </div>
      </div>
      <div class="filters">
        <select id="f-days">
          <option value="7">近 7 天</option>
          <option value="30" selected>近 30 天</option>
          <option value="0">全部时间</option>
        </select>
        <select id="f-domain"><option value="">全部赛道</option><option>AI 硬件</option><option>AI 应用</option></select>
        <select id="f-entity"><option value="">全部主体</option><option>创业团队</option><option>大厂新品</option><option>个人开源</option></select>
        <select id="f-signal"><option value="">全部路径</option><option>产品发布</option><option>开源硬件与社区</option><option>创始人动向</option><option>融资动态</option></select>
        <select id="f-market"><option value="">全部市场</option><option>中国</option><option>美国</option><option>海外其他</option></select>
        <select id="f-source"><option value="">全部信源</option></select>
        <span id="radar-count" class="meta"></span>
        <label class="chk"><input type="checkbox" id="hide-noise" checked> 隐藏已标噪音</label>
      </div>
      <div id="radar-list" class="cards"></div>
      <p id="radar-empty" class="empty" hidden>当前筛选条件下暂无项目，可尝试放宽时间范围或筛选条件。</p>
    </section>

    <section id="view-funding" hidden>
      <div class="page-head">
        <h1>资金流向</h1>
      </div>
      <div class="notice">
        口径说明：以下汇总本雷达采集窗口内观测到的一级市场融资事件，用于观察资本在细分方向、轮次与产品形态上的分布，不代表全市场精确总额。金额一律保留原文表述。
      </div>
      <div class="filters">
        <select id="fund-days">
          <option value="7">近 7 天</option>
          <option value="30" selected>近 30 天</option>
          <option value="0">全部时间</option>
        </select>
        <select id="fund-domain"><option value="">全部赛道</option><option>AI 硬件</option><option>AI 应用</option></select>
        <select id="fund-market"><option value="">全部市场</option><option>中国</option><option>美国</option><option>海外其他</option></select>
        <span id="fund-count" class="meta"></span>
      </div>
      <div class="grid" id="funding-stats"></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>日期</th><th>项目</th><th>细分赛道</th><th>市场</th><th>轮次</th><th>原文金额</th><th>投资方</th><th>产品形态与业务</th><th>来源</th></tr></thead>
          <tbody id="fund-rows"></tbody>
        </table>
      </div>
    </section>

    <section id="view-sources" hidden>
      <div class="page-head">
        <h1>信源状态</h1>
      </div>
      <div class="grid" id="llm-stats"></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>信源</th><th>类型</th><th>状态</th><th>时间跨度</th><th>累计采集</th><th>粗筛保留</th><th>粗筛淘汰</th><th>入库项目</th><th>备注 / 错误</th></tr></thead>
          <tbody id="source-rows"></tbody>
        </table>
      </div>
    </section>
  </main>
</div>

<script id="atlas-data" type="application/json">__ATLAS_DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('atlas-data').textContent);
const FB_KEY = 'venture-atlas.feedback.v3';
const THEME_KEY = 'venture-atlas.theme.v1';

// Theme management aligned with GoalCal
const root = document.documentElement;
const themeBtn = document.getElementById('theme-toggle');
function applyTheme(t) {
  if (t === 'dark') {
    root.setAttribute('data-theme', 'dark');
    themeBtn.textContent = '切换浅色';
  } else {
    root.removeAttribute('data-theme');
    themeBtn.textContent = '切换深色';
  }
  try { localStorage.setItem(THEME_KEY, t); } catch {}
}
try {
  const savedTheme = localStorage.getItem(THEME_KEY);
  if (savedTheme === 'dark') applyTheme('dark');
} catch {}
themeBtn.onclick = () => applyTheme(root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');

let localFb = {};
try { localFb = JSON.parse(localStorage.getItem(FB_KEY) || '{}') || {}; } catch {}

function getFb(p) {
  return localFb[p.id] || p.feedback || { watched: false, relevance: '', card_issue: false, note: '' };
}
function updateFb(p, patch) {
  const cur = { ...getFb(p), ...patch, updated_at: new Date().toISOString() };
  if (!cur.watched && !cur.relevance && !cur.card_issue && !cur.note) delete localFb[p.id];
  else localFb[p.id] = cur;
  try { localStorage.setItem(FB_KEY, JSON.stringify(localFb)); } catch {}
  renderRadar();
}

document.getElementById('gen-time').textContent = '更新 · ' + DATA.generated_at.slice(0, 16).replace('T', ' ');
document.getElementById('nav-cnt-radar').textContent = DATA.projects.length;
document.getElementById('nav-cnt-fund').textContent = DATA.funding.events.length;
document.getElementById('nav-cnt-src').textContent = DATA.sources.length;

for (const btn of document.querySelectorAll('.nav-item')) {
  btn.onclick = () => {
    for (const b of document.querySelectorAll('.nav-item')) b.classList.toggle('active', b === btn);
    const v = btn.dataset.view;
    document.getElementById('view-radar').hidden = v !== 'radar';
    document.getElementById('view-funding').hidden = v !== 'funding';
    document.getElementById('view-sources').hidden = v !== 'sources';
  };
}

const srcSet = new Set();
for (const p of DATA.projects) for (const s of (p.signals || [])) srcSet.add(s.source);
const fSource = document.getElementById('f-source');
for (const s of [...srcSet].sort()) {
  const opt = document.createElement('option');
  opt.value = s; opt.textContent = s; fSource.appendChild(opt);
}

let activeScope = 'all';
for (const tab of document.querySelectorAll('.scope-tab')) {
  tab.onclick = () => {
    activeScope = tab.dataset.scope;
    for (const t of document.querySelectorAll('.scope-tab')) t.setAttribute('aria-pressed', String(t === tab));
    renderRadar();
  };
}
for (const id of ['f-days', 'f-domain', 'f-entity', 'f-signal', 'f-market', 'f-source', 'hide-noise']) {
  document.getElementById(id).onchange = renderRadar;
}

function withinDays(dateStr, days) {
  if (!days || days <= 0 || !dateStr) return true;
  const ref = new Date(DATA.reference_date + 'T00:00:00Z');
  const d = new Date(dateStr.slice(0, 10) + 'T00:00:00Z');
  if (isNaN(d.getTime())) return true;
  return (ref - d) / 86400000 <= days;
}

function esc(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function renderRadar() {
  const days = parseInt(document.getElementById('f-days').value, 10);
  const dom = document.getElementById('f-domain').value;
  const ent = document.getElementById('f-entity').value;
  const sig = document.getElementById('f-signal').value;
  const mkt = document.getElementById('f-market').value;
  const src = document.getElementById('f-source').value;
  const hideNoise = document.getElementById('hide-noise').checked;

  const list = document.getElementById('radar-list');
  list.innerHTML = '';
  let shown = 0;

  for (const p of DATA.projects) {
    const fb = getFb(p);
    if (activeScope === 'watched' && !fb.watched) continue;
    if (hideNoise && fb.relevance === 'noise') continue;
    if (!withinDays(p.updated_at || p.first_seen, days)) continue;
    if (dom && p.domain !== dom) continue;
    if (ent && p.entity_type !== ent) continue;
    if (sig && p.signal_type !== sig && !(p.signals || []).some(s => s.signal_type === sig)) continue;
    if (mkt && p.market !== mkt) continue;
    if (src && !(p.signals || []).some(s => s.source === src)) continue;

    shown++;
    const el = document.createElement('article');
    el.className = 'card';
    const domPill = p.domain === 'AI 硬件' ? 'pill-hw' : 'pill-app';
    const hasFund = (p.signals || []).some(s => s.funding);
    const sigHtml = (p.signals || []).map(s => {
      const fTag = s.funding ? ` <span class="pill pill-fund">${esc(s.funding.round || '')} ${esc(s.funding.amount_raw || '')}</span>` : '';
      return `<li><b>${esc(s.signal_date)}</b> · ${esc(s.source)} · ${esc(s.signal_type)}${fTag} — ${esc(s.summary)} <a href="${esc(s.evidence_url)}" target="_blank" rel="noopener">${esc(s.evidence_label || '原文')}</a></li>`;
    }).join('');
    const showNoteRow = fb.card_issue || Boolean(fb.note);

    el.innerHTML = `
      <div class="card-top">
        <div class="pills">
          <span class="pill ${domPill}">${esc(p.domain)}</span>
          <span class="pill pill-soft">${esc(p.sub_sector)}</span>
          <span class="pill pill-soft">${esc(p.entity_type)}</span>
          ${hasFund ? '<span class="pill pill-fund">含融资</span>' : ''}
          <span>${esc(p.market)} · ${(p.updated_at || p.first_seen || '').slice(0,10)}</span>
        </div>
        <button class="btn-subtle btn-watch" aria-pressed="${fb.watched}">${fb.watched ? '已关注' : '关注'}</button>
      </div>
      <div class="card-title-row">
        <h2>${esc(p.name)}</h2>
        ${p.aliases && p.aliases.length ? `<span class="aliases">${esc(p.aliases.slice(0,3).join(' / '))}</span>` : ''}
      </div>
      ${p.one_liner ? `<p class="one-liner">${esc(p.one_liner)}</p>` : ''}
      <p class="lead">${esc(p.lead)}</p>
      ${p.open_question ? `<div class="open-q">待核验：${esc(p.open_question)}</div>` : ''}
      <details>
        <summary>时间线与原文 (${(p.signals || []).length})${p.canonical_url ? ` · <a href="${esc(p.canonical_url)}" target="_blank" rel="noopener">官网/仓库</a>` : ''}</summary>
        <ol class="timeline">${sigHtml}</ol>
      </details>
      <div class="card-foot">
        <div class="foot-left">
          <button class="btn-subtle btn-follow" aria-pressed="${fb.relevance === 'follow'}">值得跟进</button>
          <button class="btn-subtle is-noise btn-noise" aria-pressed="${fb.relevance === 'noise'}">标为噪音</button>
        </div>
        <div class="foot-right">
          <button class="btn-subtle is-issue btn-issue" aria-pressed="${fb.card_issue}">卡片待改</button>
        </div>
      </div>
      ${showNoteRow ? `<div class="note-row"><input type="text" placeholder="写一句哪里需要改进（如：场景不清 / 归类有误）" value="${esc(fb.note || '')}"></div>` : ''}
    `;

    el.querySelector('.btn-watch').onclick = () => updateFb(p, { watched: !fb.watched });
    el.querySelector('.btn-follow').onclick = () => updateFb(p, { relevance: fb.relevance === 'follow' ? '' : 'follow' });
    el.querySelector('.btn-noise').onclick = () => updateFb(p, { relevance: fb.relevance === 'noise' ? '' : 'noise' });
    el.querySelector('.btn-issue').onclick = () => updateFb(p, { card_issue: !fb.card_issue });
    const noteInput = el.querySelector('.note-row input');
    if (noteInput) {
      noteInput.onchange = e => updateFb(p, { note: e.target.value.trim() });
    }
    list.appendChild(el);
  }
  document.getElementById('radar-count').textContent = shown + ' 个项目';
  document.getElementById('radar-empty').hidden = shown !== 0;
}

document.getElementById('export-fb').onclick = () => {
  const rows = Object.entries(localFb).map(([project_id, v]) => ({ project_id, ...v }));
  const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'radar-feedback.json';
  a.click();
};

function countMap(arr, fn) {
  const m = new Map();
  for (const item of arr) {
    for (const k of fn(item)) {
      if (!k) continue;
      m.set(k, (m.get(k) || 0) + 1);
    }
  }
  return [...m.entries()].sort((a, b) => b[1] - a[1]);
}

function renderBars(title, entries) {
  const max = entries.length ? Math.max(...entries.map(e => e[1])) : 1;
  const rows = entries.slice(0, 8).map(([k, v]) => `
    <div class="bar-row">
      <span class="bar-label" title="${esc(k)}">${esc(k)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round(v/max*100)}%"></div></div>
      <strong>${v}</strong>
    </div>
  `).join('') || '<div class="meta">暂无样本</div>';
  return `<div class="panel"><h3>${esc(title)}</h3>${rows}</div>`;
}

function renderFunding() {
  const days = parseInt(document.getElementById('fund-days').value, 10);
  const dom = document.getElementById('fund-domain').value;
  const mkt = document.getElementById('fund-market').value;
  const filtered = DATA.funding.events.filter(e =>
    withinDays(e.signal_date, days) && (!dom || e.domain === dom) && (!mkt || e.market === mkt)
  );

  document.getElementById('funding-stats').innerHTML =
    renderBars('细分赛道分布', countMap(filtered, e => [e.sub_sector])) +
    renderBars('投资轮次', countMap(filtered, e => [e.round])) +
    renderBars('高频投资方', countMap(filtered, e => e.investors || [])) +
    renderBars('市场分布', countMap(filtered, e => [e.market]));

  const tbody = document.getElementById('fund-rows');
  tbody.innerHTML = filtered.map(e => `
    <tr>
      <td>${esc(e.signal_date)}</td>
      <td><strong>${esc(e.project_name)}</strong></td>
      <td>${esc(e.sub_sector)}</td>
      <td>${esc(e.market)}</td>
      <td>${esc(e.round)}</td>
      <td>${esc(e.amount_raw)}</td>
      <td>${esc((e.investors || []).join('、') || '未披露')}</td>
      <td>${esc(e.summary)}</td>
      <td><a href="${esc(e.evidence_url)}" target="_blank" rel="noopener">${esc(e.source)}</a></td>
    </tr>
  `).join('') || '<tr><td colspan="9" class="meta">当前筛选下暂无融资事件</td></tr>';
  document.getElementById('fund-count').textContent = filtered.length + ' 笔样本融资';
}
for (const id of ['fund-days', 'fund-domain', 'fund-market']) {
  document.getElementById(id).onchange = renderFunding;
}

function renderSources() {
  document.getElementById('llm-stats').innerHTML = (DATA.llm_summary || []).map(r => `
    <div class="panel">
      <h3>LLM · ${esc(r.stage)} (${esc(r.model)})</h3>
      <div style="font-size:13px;color:var(--ink-body)">调用 ${r.calls} 次 · 处理 ${r.items} 条</div>
      <div style="font-size:13px;color:var(--muted)">Input ${r.input_tokens.toLocaleString()} · Output ${r.output_tokens.toLocaleString()}</div>
      <div style="font-size:12px;color:var(--faint)">耗时 ${(r.duration_ms / 1000).toFixed(1)}s</div>
    </div>
  `).join('') || '<div class="panel"><h3>LLM 运行记录</h3><div class="meta">尚无记录</div></div>';

  document.getElementById('source-rows').innerHTML = (DATA.sources || []).map(s => `
    <tr>
      <td><strong>${esc(s.source)}</strong></td>
      <td>${esc(s.kind)}</td>
      <td>${esc(s.last_status)}</td>
      <td>${s.min_date && s.max_date ? `${esc(s.min_date)} ~ ${esc(s.max_date)}` : '—'}</td>
      <td>${s.total_raw}</td>
      <td>${s.kept}</td>
      <td>${s.dropped}</td>
      <td>${s.enriched_projects}</td>
      <td style="color:var(--muted)">${esc(s.last_error || '—')}</td>
    </tr>
  `).join('');
}

renderRadar();
renderFunding();
renderSources();
</script>
</body>
</html>
"""


def export_dashboard(db, html_out=DEFAULT_HTML, json_out=DEFAULT_EXPORT_JSON):
    """Export SQLite payload to JSON and render self-contained radar.html."""
    payload = build_export_payload(db)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html_text = HTML_TEMPLATE.replace("__ATLAS_DATA__", safe_json)
    html_out.parent.mkdir(parents=True, exist_ok=True)
    html_out.write_text(html_text, encoding="utf-8")
    return {
        "projects": len(payload["projects"]),
        "funding_events": len(payload["funding"]["events"]),
        "html": str(html_out),
        "json": str(json_out),
    }


def import_feedback(db, file_path):
    """Import exported browser feedback JSON array into SQLite feedback table."""
    rows = json.loads(Path(file_path).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("反馈文件必须为 JSON 数组")
    ts = now_iso()
    saved = 0
    with db:
        for row in rows:
            pid = (row.get("project_id") or "").strip()
            if not pid:
                continue
            if "relevance" in row or "watched" in row or "card_issue" in row:
                watched = 1 if row.get("watched") else 0
                rel = (row.get("relevance") or "").strip()
                if rel not in VALID_RELEVANCE:
                    rel = ""
                issue = 1 if row.get("card_issue") else 0
                note = (row.get("note") or "").strip()
            else:
                verdict = (row.get("verdict") or "").strip()
                watched = 1 if verdict == "watch" else 0
                rel = "follow" if verdict == "worth_digging" else ("noise" if verdict == "noise" else "")
                issue = 1 if verdict == "bad_card" else 0
                note = (row.get("note") or "").strip()

            if not watched and not rel and not issue and not note:
                db.execute("DELETE FROM feedback WHERE project_id=?", (pid,))
            else:
                db.execute(
                    """INSERT INTO feedback VALUES(?,?,?,?,?,?)
                       ON CONFLICT(project_id) DO UPDATE
                       SET watched=excluded.watched, relevance=excluded.relevance,
                           card_issue=excluded.card_issue, note=excluded.note, updated_at=excluded.updated_at""",
                    (pid, watched, rel, issue, note, row.get("updated_at") or ts),
                )
                saved += 1
    return saved


def print_stats(db):
    """Print crisp summary of sources, discovery funnel, funding pulse, and LLM cost."""
    payload = build_export_payload(db)
    projs = payload["projects"]
    dates = [p["updated_at"][:10] for p in projs if p.get("updated_at")]
    print(f"项目总数: {len(projs)} (AI 硬件: {sum(1 for p in projs if p['domain']=='AI 硬件')}, AI 应用: {sum(1 for p in projs if p['domain']=='AI 应用')})")
    if dates:
        print(f"项目时间跨度: {min(dates)} ~ {max(dates)}")
    print(f"样本内融资事件: {len(payload['funding']['events'])} 笔")
    print("\n--- 信源漏斗 ---")
    for s in payload["sources"]:
        span = f"{s['min_date']}~{s['max_date']}" if s["min_date"] else "-"
        print(f"{s['source']:20s} | {s['last_status']} | {span:21s} | 采集:{s['total_raw']:3d} | 保留:{s['kept']:2d} | 淘汰:{s['dropped']:3d} | 入库:{s['enriched_projects']:2d}")
    print("\n--- 细分赛道分布 (融资) ---")
    for k, v in Counter(e["sub_sector"] for e in payload["funding"]["events"]).most_common():
        print(f"  {k}: {v}")
    print("\n--- LLM 消耗 ---")
    for r in payload["llm_summary"]:
        print(f"  {r['stage']} ({r['model']}): {r['calls']} calls, {r['items']} items, in={r['input_tokens']}, out={r['output_tokens']}, {r['duration_ms']}ms")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("collect", help="采集 12 个信源")
    a.add_argument("--source", default=None, help="仅采集指定信源名称")
    a.add_argument("--pages", type=int, default=1, help="分页采集页数（如 3 可拉长至近月窗口）")

    a = sub.add_parser("screen", help="Stage 1: LLM 批量粗筛")
    a.add_argument("--limit", type=int, default=160)
    a.add_argument("--batch-size", type=int, default=10)
    a.add_argument("--workers", type=int, default=3)

    a = sub.add_parser("enrich", help="Stage 2: 精读抓正文、生成精简项目卡并实体归并")
    a.add_argument("--limit", type=int, default=28)
    a.add_argument("--workers", type=int, default=3)

    sub.add_parser("reset-cards", help="清空已生成项目卡和信号（保留原始采集和人工反馈）")

    a = sub.add_parser("export", help="导出数据并生成 pilot/radar.html")
    a.add_argument("--out", type=Path, default=DEFAULT_HTML)
    a.add_argument("--json-out", type=Path, default=DEFAULT_EXPORT_JSON)

    sub.add_parser("stats", help="查看信源漏斗、发现数、资金流向和 LLM 消耗")

    a = sub.add_parser("import-feedback", help="导入看板导出的反馈 JSON")
    a.add_argument("file", type=Path)

    args = p.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.db)
    ensure_schema(db)

    if args.command == "collect":
        return int(collect(db, source_filter=args.source, pages=args.pages))
    if args.command == "screen":
        print(dump_json(screen(db, limit=args.limit, batch_size=args.batch_size, workers=args.workers)))
    elif args.command == "enrich":
        print(dump_json(enrich(db, limit=args.limit, workers=args.workers)))
    elif args.command == "reset-cards":
        reset_cards(db)
        print("已清空 projects 和 signals。")
    elif args.command == "export":
        print(dump_json(export_dashboard(db, html_out=args.out, json_out=args.json_out)))
    elif args.command == "stats":
        print_stats(db)
    elif args.command == "import-feedback":
        print("已导入反馈条数", import_feedback(db, args.file))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
