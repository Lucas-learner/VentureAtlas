"""投迹 · AI 硬件与 AI 应用早期项目雷达。仅依赖 Python 3.9+ 标准库、SQLite 与 curl。"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.entities import name2codepoint
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
LOCAL_SOURCES_FILE = ROOT / "sources.local.json"
USER_AGENT = "VentureAtlas/3.0 (+https://example.local)"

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
    ("投中网 ChinaVenture", "chinaventure_html", "cn_vc", "https://www.chinaventure.com.cn/"),
    ("极客公园 GeekPark", "rss", "cn_tech", "https://www.geekpark.net/rss"),
    ("量子位 QbitAI", "rss_paged", "cn_tech", "https://www.qbitai.com/feed"),
    ("爱范儿 ifanr", "rss", "cn_tech", "https://www.ifanr.com/feed"),
    ("雷峰网 Leiphone", "rss", "cn_tech", "https://www.leiphone.com/feed"),
    ("钛媒体 TMTPost", "rss", "cn_vc", "https://www.tmtpost.com/rss"),
    ("少数派 SSPai", "rss", "cn_tech", "https://sspai.com/feed"),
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
    is_read INTEGER DEFAULT 0,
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
    "qbitai.com", "chinaventure.com.cn", "ifanr.com", "leiphone.com",
    "tmtpost.com", "sspai.com", "mp.weixin.qq.com", "twitter.com", "x.com",
    "youtube.com", "youtu.be", "linkedin.com", "medium.com", "substack.com",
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


def get_all_sources(local_file=LOCAL_SOURCES_FILE):
    """Return built-in SOURCES plus optional user-configured entries from sources.local.json."""
    items = list(SOURCES)
    seen_names = {s[0] for s in items}
    if local_file and Path(local_file).exists():
        try:
            extra = json.loads(Path(local_file).read_text(encoding="utf-8"))
            if isinstance(extra, list):
                for entry in extra:
                    if not isinstance(entry, dict):
                        continue
                    name = (entry.get("name") or "").strip()
                    kind = (entry.get("kind") or "atom").strip()
                    group = (entry.get("group") or "cn_wechat").strip()
                    url = (entry.get("url") or "").strip()
                    if name and url and name not in seen_names:
                        items.append((name, kind, group, url))
                        seen_names.add(name)
        except Exception:
            pass
    return items


def ensure_schema(db):
    """Create tables and migrate older v1/v2 columns cleanly."""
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
                       is_read INTEGER DEFAULT 0,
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
                    "INSERT INTO feedback VALUES(?,?,?,?,?,?,?)",
                    (pid, watched, 0, rel, issue, note or "", upd),
                )
        elif "is_read" not in fb_cols:
            db.execute("ALTER TABLE feedback ADD COLUMN is_read INTEGER DEFAULT 0")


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
    """Extract clean readable text from HTML fragments or full pages."""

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
                item, "pubDate", "{http://purl.org/dc/elements/1.1/}date", "published", "updated",
            )
            desc = _child_text(
                item, "description", "{http://purl.org/rss/1.0/modules/content/}encoded",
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
                "company_name": company_name, "company_url": company_url,
                "batch": batch, "tags": tags,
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
            "extra": {"story_url": story_url, "points": points, "num_comments": comments},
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
                    "url": url, "title": title, "published": pub, "summary": "", "extra": {},
                }
    return list(best_by_url.values())


def parse_chinaventure_html(raw_html, fallback_date=None):
    """Parse ChinaVenture homepage HTML links into normalized items."""
    fallback_date = fallback_date or today_str()
    best_by_url = {}
    pattern = re.compile(r'<a[^>]+href="(/news/\d+-(\d{8})-\d+\.html)"[^>]*>(.*?)</a>', re.S)
    for path, yyyymmdd, inner in pattern.findall(raw_html):
        url = f"https://www.chinaventure.com.cn{path}"
        text = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(inner)).split())
        text = re.sub(r"\s*·\s*\d+\s*(?:小时|分钟|天)前$", "", text).strip()
        if len(text) < 5:
            continue
        prev = best_by_url.get(url)
        if not prev or len(text) > len(prev["title"] + prev["summary"]):
            pub = f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"
            parts = text.split(" ", 1)
            if len(parts) == 2 and len(parts[0]) >= 8 and len(parts[1]) >= 10:
                title, summary = parts[0], parts[1][:400]
            else:
                title, summary = text[:120], ""
            best_by_url[url] = {
                "url": url, "title": title, "published": normalize_date(pub, fallback_date),
                "summary": summary, "extra": {},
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
    if kind == "chinaventure_html":
        return parse_chinaventure_html(raw_text, fallback_date)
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
        if pages == 1:
            return [base_url]
        page_nums = [1, 5, 12] if pages == 3 else [1, 2, 5, 10, 15][:pages]
        return [base_url if p == 1 else f"{base_url.rstrip('/')}/{p}/" for p in page_nums]
    return [base_url]


def collect(db, source_filter=None, pages=1):
    """Fetch all configured + local sources, upsert raw_items, and log runs."""
    ts = now_iso()
    today = today_str()
    has_failure = False
    for name, kind, group, url in get_all_sources():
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
                                item["url"], name, group, item["title"], item["published"],
                                ts, item.get("summary", ""), dump_json(item.get("extra", {})),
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
            "status": "成功", "message": "",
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
            {"url": r[0], "source": r[1], "published": r[2], "title": r[3], "summary": (r[4] or "")[:260]}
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
   - 严禁在中文句子中夹杂未翻译的英文普通词，专有名词/产品型号/技术缩写除外；
   - 若原文未披露具体产品形态，只用 1–2 句如实写清“目前仅披露方向或融资用途，具体产品形态待公开”。
3. **open_question（待核验）**：1 句短句（≤45 字），指出当前最缺哪项商业或技术验证证据。
4. **受控枚举**：
   - `entity_type` 必须严格从以下三选一：`"创业团队"` | `"大厂新品"` | `"个人开源"`
   - `sub_sector` 必须严格从以下 8 项中选一项：
     AI 硬件：`具身与机器人` / `穿戴与随身硬件` / `世界模型与物理AI` / `端侧与智能设备`
     AI 应用：`企业工作流Agent` / `垂直行业应用` / `Agent安全与配套` / `消费与内容应用`
5. **禁止编造**：`canonical_url` 仅填写原文明确提及的公司**独立官网或 GitHub 仓库**（严禁填写 TechCrunch/Tech.eu/Product Hunt/YC/HN/投中网/微信/推特等媒体或社区帖子链接），没有则留空 `""`；未提及金额填 `"未披露"`。若读完发现非目标项目，将 `skip_after_reading` 设为 true。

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
                    dump_json(merged_aliases), existing["canonical_url"], sub_sector, entity_type,
                    one_liner or existing["one_liner"], lead if lead else existing["lead"],
                    open_q or existing["open_question"], first_seen,
                    max(existing["first_seen"], sig_date), pid,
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


def add_url_item(db, url, source="手动收录"):
    """Clip a single article/WeChat URL directly into raw_items, enrich it, and merge into projects."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("链接必须以 http:// 或 https:// 开头")
    ts = now_iso()
    today = today_str()
    ctx, fetched_any = fetch_readable_context(url, url, "", {})
    with db:
        db.execute(
            """INSERT INTO raw_items (url, source, source_group, title, published, discovered, summary, extra_json, digest, triage_status, triage_json)
               VALUES(?,?,?,?,?,?,?,?,?,'keep',?)
               ON CONFLICT(url) DO UPDATE SET triage_status='keep'""",
            (
                url, source, "manual", url, today, ts, ctx[:500], "{}",
                hashlib.sha256(url.encode()).hexdigest()[:16],
                dump_json({"keep": True, "manual": True}),
            ),
        )
    user_prompt = f"信源: {source}\n发布日期: {today}\n原始链接: {url}\n请根据以下可用材料生成结构化项目卡：\n{ctx}"
    card = call_llm(db, "add", ENRICH_SYSTEM, user_prompt, items_count=1)
    if card.get("skip_after_reading"):
        raise ValueError("内容与 AI 硬件或 AI 应用项目无关: " + (card.get("skip_reason") or ""))
    pid, was_merged = upsert_enriched_project(db, url, source, url, card)
    return {
        "project_id": pid,
        "name": card.get("project_name"),
        "domain": card.get("domain"),
        "fetched_fulltext": fetched_any,
        "action": "merged" if was_merged else "created",
    }


def reset_cards(db):
    """Clear generated projects and signals while preserving raw_items and feedback."""
    with db:
        db.execute("DELETE FROM signals")
        db.execute("DELETE FROM projects")


def save_single_feedback(db, row):
    """Persist one non-overlapping feedback record into SQLite."""
    pid = (row.get("project_id") or "").strip()
    if not pid:
        return False
    ts = now_iso()
    if "relevance" in row or "watched" in row or "card_issue" in row or "is_read" in row:
        watched = 1 if row.get("watched") else 0
        is_read = 1 if row.get("is_read") else 0
        rel = (row.get("relevance") or "").strip()
        if rel not in VALID_RELEVANCE:
            rel = ""
        issue = 1 if row.get("card_issue") else 0
        note = (row.get("note") or "").strip()
    else:
        verdict = (row.get("verdict") or "").strip()
        watched = 1 if verdict == "watch" else 0
        is_read = 0
        rel = "follow" if verdict == "worth_digging" else ("noise" if verdict == "noise" else "")
        issue = 1 if verdict == "bad_card" else 0
        note = (row.get("note") or "").strip()

    with db:
        if not watched and not is_read and not rel and not issue and not note:
            db.execute("DELETE FROM feedback WHERE project_id=?", (pid,))
            return False
        db.execute(
            """INSERT INTO feedback(project_id, watched, is_read, relevance, card_issue, note, updated_at)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(project_id) DO UPDATE
               SET watched=excluded.watched, is_read=excluded.is_read, relevance=excluded.relevance,
                   card_issue=excluded.card_issue, note=excluded.note, updated_at=excluded.updated_at""",
            (pid, watched, is_read, rel, issue, note, row.get("updated_at") or ts),
        )
    return True


def import_feedback(db, file_path):
    """Import exported browser feedback JSON array into SQLite feedback table."""
    rows = json.loads(Path(file_path).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("反馈文件必须为 JSON 数组")
    saved = 0
    for row in rows:
        if isinstance(row, dict) and save_single_feedback(db, row):
            saved += 1
    return saved


def build_export_payload(db, mode="public"):
    """Build complete data payload for radar_export.json, pilot/radar.html, and local server."""
    feedback_map = {
        pid: {
            "watched": bool(watched),
            "is_read": bool(is_read),
            "relevance": rel or "",
            "card_issue": bool(issue),
            "note": note or "",
            "updated_at": updated,
        }
        for pid, watched, is_read, rel, issue, note, updated in db.execute(
            "SELECT project_id, watched, is_read, relevance, card_issue, note, updated_at FROM feedback"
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
        distinct_sources = sorted({s["source"] for s in sigs})
        has_funding = any(s.get("funding") for s in sigs)
        has_yc = "YC Launches" in distinct_sources
        reasons = []
        if len(distinct_sources) >= 2:
            reasons.append(f"{len(distinct_sources)} 源报道")
        if has_funding and ent_type == "创业团队":
            reasons.append("融资动态")
        if has_yc:
            reasons.append("YC 孵化")
        if sub_sec in ("世界模型与物理AI", "具身与机器人") and ent_type == "创业团队" and len(reasons) < 2:
            reasons.append("前沿硬件")
        is_featured = (ent_type == "创业团队") and (len(distinct_sources) >= 2 or has_funding or has_yc)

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
            "has_funding": has_funding,
            "is_featured": is_featured,
            "featured_reasons": reasons[:2],
            "source_count": len(distinct_sources),
            "sources": distinct_sources,
            "lead": lead,
            "open_question": open_q or "",
            "first_seen": first_s,
            "updated_at": upd,
            "signals": sigs,
            "feedback": feedback_map.get(pid) if mode == "local" else None,
        })

    latest_runs = {}
    for tm, src, status, found, added, msg in db.execute(
        "SELECT time, source, status, found, added, message FROM runs ORDER BY rowid"
    ).fetchall():
        latest_runs[src] = {"time": tm, "status": status, "found": found, "added": added, "message": msg or ""}

    source_funnel = []
    for name, kind, group, _ in get_all_sources():
        triage_counts = dict(
            db.execute("SELECT triage_status, COUNT(*) FROM raw_items WHERE source=? GROUP BY triage_status", (name,)).fetchall()
        )
        date_span = db.execute("SELECT MIN(published), MAX(published) FROM raw_items WHERE source=?", (name,)).fetchone()
        enriched_cnt = db.execute("SELECT COUNT(DISTINCT project_id) FROM signals WHERE source=?", (name,)).fetchone()[0]
        run_info = latest_runs.get(name, {"time": "", "status": "未运行", "found": 0, "added": 0, "message": ""})
        source_funnel.append({
            "source": name, "kind": kind, "group": group,
            "last_status": run_info["status"], "last_time": run_info["time"],
            "last_found": run_info["found"], "last_error": run_info["message"],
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
        "mode": mode,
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
  --feat-bg: #f5efe4; --feat-ink: #7a4e12;
  --danger-ink: #8f2d27; --danger-bg: rgba(143, 45, 39, 0.08);
  --backdrop: rgba(29, 29, 31, 0.28);
  --radius: 13px;
  --control: 9px;
  --shadow: 0 1px 2px rgba(20, 22, 24, 0.02), 0 8px 24px rgba(20, 22, 24, 0.025);
  --shadow-panel: -8px 0 28px rgba(20, 22, 24, 0.08);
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
  --feat-bg: rgba(208, 155, 76, 0.16); --feat-ink: #ebc78a;
  --danger-ink: #f08078; --danger-bg: rgba(240, 128, 120, 0.14);
  --backdrop: rgba(0, 0, 0, 0.56);
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.28), 0 8px 24px rgba(0, 0, 0, 0.34);
  --shadow-panel: -8px 0 28px rgba(0, 0, 0, 0.42);
}
*, *::before, *::after { box-sizing: border-box; }
html, body {
  margin: 0; min-height: 100%; background: var(--bg); color: var(--ink);
  font-family: var(--font-sans); -webkit-font-smoothing: antialiased;
  letter-spacing: -0.01em; line-height: 1.55;
}
a { color: var(--ink-body); text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
a:hover { color: var(--ink); }
button, input {
  font: inherit; font-size: 13px; color: var(--ink);
  border: 1px solid var(--line-strong); background: var(--surface);
  border-radius: var(--control); padding: 6px 11px;
}
button { cursor: pointer; transition: background .14s, border-color .14s, opacity .14s; }
button:hover { background: var(--surface-soft); }
button[aria-pressed="true"] { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
.app-shell { min-height: 100dvh; display: grid; grid-template-columns: 216px minmax(0, 1fr); }
.sidebar {
  background: var(--sidebar); border-right: 1px solid var(--line);
  padding: 26px 15px 18px; display: flex; flex-direction: column;
  position: sticky; top: 0; height: 100dvh;
  backdrop-filter: blur(22px) saturate(120%);
}
.brand { padding: 0 10px; }
.brand-title { font-size: 18px; font-weight: 700; letter-spacing: -0.03em; }
.brand-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
.nav { margin-top: 28px; display: grid; gap: 5px; }
.nav-item {
  display: flex; align-items: center; justify-content: space-between;
  height: 39px; padding: 0 12px; border: 0; background: transparent;
  border-radius: var(--control); color: var(--muted); font-size: 14px; font-weight: 500; text-align: left;
}
.nav-item:hover { color: var(--ink); background: var(--nav-hover); }
.nav-item.active { color: var(--ink); background: var(--nav-active); font-weight: 600; }
.unread-pill { font-size: 11px; padding: 1px 7px; border-radius: 999px; background: var(--surface); color: var(--muted); border: 1px solid var(--line); }
.sidebar-foot { margin-top: auto; display: grid; gap: 6px; padding-top: 14px; border-top: 1px solid var(--line); }
.nav-quiet { display: flex; align-items: center; justify-content: space-between; border: 0; background: transparent; padding: 6px 10px; font-size: 12.5px; color: var(--muted); border-radius: 7px; text-align: left; }
.nav-quiet:hover { color: var(--ink); background: var(--nav-hover); }
.nav-quiet.active { color: var(--ink); background: var(--nav-active); font-weight: 550; }
.err-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--danger-ink); display: inline-block; }
.main { padding: 28px 36px 64px; max-width: 1060px; width: 100%; }
.search-wrap { position: relative; max-width: 860px; margin-bottom: 14px; }
.search-input {
  width: 100%; height: 40px; border-radius: 999px; background: var(--surface);
  border: 1px solid var(--line-strong); padding: 0 36px 0 16px; font-size: 13.5px; outline: none;
}
.search-input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--line); }
.search-clear { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); border: 0; background: transparent; color: var(--muted); padding: 4px 8px; font-size: 14px; }
.chip-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 10px; max-width: 860px; }
.chip-sep { width: 1px; height: 16px; background: var(--line-strong); margin: 0 4px; }
.chip {
  border-radius: 999px; padding: 4px 11px; font-size: 12.5px; font-weight: 500;
  border: 1px solid var(--line); background: var(--surface); color: var(--muted);
}
.chip:hover { color: var(--ink); background: var(--surface-soft); }
.chip[aria-pressed="true"] { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
.sub-bar {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between;
  max-width: 860px; padding-bottom: 12px; border-bottom: 1px solid var(--line); margin-bottom: 18px;
}
.sub-left, .sub-right { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.meta { font-size: 12px; color: var(--muted); }
.active-tag { display: inline-flex; align-items: center; gap: 5px; padding: 3px 9px; border-radius: 999px; background: var(--app-bg); color: var(--app-ink); font-size: 12px; border: 0; }
.date-group { margin-bottom: 22px; max-width: 860px; }
.date-head { font-size: 12.5px; font-weight: 600; color: var(--muted); margin: 0 0 10px; padding-left: 2px; display: flex; align-items: center; gap: 8px; }
.cards { display: grid; gap: 10px; }
article.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 15px 20px; box-shadow: var(--shadow); cursor: pointer; transition: border-color .15s, opacity .15s;
}
article.card:hover { border-color: var(--line-strong); }
article.card.is-read { opacity: 0.78; }
article.card.compact { padding: 11px 16px; }
article.card.compact .lead { display: none; }
.card-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 5px; }
.pills { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; font-size: 11.5px; color: var(--muted); }
.pill { padding: 2px 7px; border-radius: 6px; font-size: 11px; font-weight: 550; border: 0; }
.pill-btn { cursor: pointer; }
.pill-btn:hover { filter: brightness(0.95); }
.pill-hw { background: var(--hw-bg); color: var(--hw-ink); }
.pill-app { background: var(--app-bg); color: var(--app-ink); }
.pill-fund { background: var(--fund-bg); color: var(--fund-ink); }
.pill-feat { background: var(--feat-bg); color: var(--feat-ink); }
.pill-soft { background: var(--surface-soft); color: var(--muted); }
.card-title-row { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
.card-title-row h2 { margin: 0; font-size: 17.5px; font-weight: 640; letter-spacing: -0.02em; }
.aliases { font-size: 12px; color: var(--faint); }
.one-liner { margin: 0 0 5px; font-size: 14.5px; font-weight: 540; color: var(--ink); line-height: 1.48; }
.lead { margin: 0 0 8px; font-size: 13.5px; font-weight: 400; color: var(--ink-body); line-height: 1.68; }
.card-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 8px; font-size: 12px; color: var(--muted); flex-wrap: wrap; }
.foot-actions { display: flex; gap: 5px; align-items: center; }
.btn-xs { padding: 3px 9px; font-size: 11.5px; border-radius: 6px; border: 1px solid var(--line); background: transparent; color: var(--muted); }
.btn-xs:hover { color: var(--ink); background: var(--surface-soft); }
.btn-xs[aria-pressed="true"] { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
.btn-xs.is-issue[aria-pressed="true"] { background: var(--danger-bg); color: var(--danger-ink); border-color: transparent; }

/* Company Profile Drawer */
.drawer-backdrop { position: fixed; inset: 0; background: var(--backdrop); z-index: 90; display: flex; justify-content: flex-end; }
.drawer {
  width: min(560px, 100vw); height: 100%; background: var(--surface); border-left: 1px solid var(--line);
  box-shadow: var(--shadow-panel); padding: 26px 28px 40px; overflow-y: auto; display: flex; flex-direction: column; gap: 16px;
}
.drawer-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.drawer-head h2 { margin: 4px 0 2px; font-size: 22px; font-weight: 660; letter-spacing: -0.02em; }
.drawer-section h3 { margin: 0 0 8px; font-size: 13px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.03em; }
.open-q { padding: 8px 12px; border-left: 2px solid var(--line-strong); font-size: 13px; color: var(--muted); background: var(--surface-soft); border-radius: 0 7px 7px 0; }
ol.timeline { margin: 0; padding-left: 18px; font-size: 13.5px; color: var(--ink-body); }
ol.timeline li { margin: 8px 0; }
.drawer-fb { padding: 12px 14px; background: var(--surface-soft); border-radius: 10px; display: grid; gap: 8px; }
.drawer-fb input { width: 100%; font-size: 12.5px; background: var(--surface); }

/* Funding & Sources */
.page-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
.page-head h1 { margin: 0; font-size: 22px; font-weight: 650; letter-spacing: -0.03em; }
.notice { background: var(--surface-soft); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; font-size: 13px; color: var(--muted); margin-bottom: 14px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 18px; }
.panel { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px 16px; box-shadow: var(--shadow); }
.panel h3 { margin: 0 0 10px; font-size: 13.5px; font-weight: 600; color: var(--ink); }
.bar-row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; margin: 6px 0; color: var(--ink-body); }
.bar-label { min-width: 108px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar-track { flex: 1; height: 6px; background: var(--surface-soft); border-radius: 4px; overflow: hidden; }
.bar-fill { height: 100%; background: var(--accent); opacity: 0.72; }
.table-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid var(--line); padding: 9px 12px; text-align: left; vertical-align: top; }
th { background: var(--surface-soft); font-weight: 600; font-size: 12px; color: var(--muted); }
tr:last-child td { border-bottom: 0; }
.link-btn { border: 0; background: transparent; padding: 0; color: var(--ink); font-weight: 600; text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; text-align: left; }
.modal-card { width: min(460px, 92vw); background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 20px; box-shadow: var(--shadow-panel); margin: auto; }
.empty { color: var(--muted); font-size: 14px; padding: 24px 0; }
[hidden] { display: none !important; }
@media (max-width: 820px) {
  .app-shell { grid-template-columns: 1fr; }
  .sidebar { position: static; height: auto; flex-direction: row; flex-wrap: wrap; align-items: center; gap: 8px; padding: 14px 16px; }
  .nav { margin-top: 0; grid-auto-flow: column; }
  .sidebar-foot { margin-top: 0; margin-left: auto; border-top: 0; padding-top: 0; grid-auto-flow: column; align-items: center; }
  .main { padding: 18px 14px 48px; }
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
      <button class="nav-item active" data-view="radar"><span>项目库</span><span id="nav-unread" class="unread-pill" hidden></span></button>
      <button class="nav-item" data-view="funding"><span>资金流向</span></button>
      <button class="nav-item" data-view="watched"><span>我的关注</span></button>
    </nav>
    <div class="sidebar-foot">
      <button class="nav-quiet" data-view="sources"><span>信源状态</span><span id="src-err-dot" class="err-dot" hidden title="存在采集失败信源"></span></button>
      <button id="theme-toggle" class="nav-quiet">切换深色</button>
      <button id="open-add" class="nav-quiet" hidden>+ 收录链接</button>
      <button id="export-fb" class="nav-quiet" hidden>导出反馈 JSON</button>
      <div id="gen-time" class="meta" style="padding:2px 10px"></div>
    </div>
  </aside>

  <main class="main">
    <section id="view-radar">
      <div class="search-wrap">
        <input id="site-search" class="search-input" type="search" placeholder="搜索公司名、一句话定位、细分赛道、投资方…">
        <button id="search-clear" class="search-clear" hidden aria-label="清空搜索">×</button>
      </div>
      <div class="chip-bar" id="radar-chips">
        <button class="chip" data-dom="" aria-pressed="true">全部</button>
        <button class="chip" data-dom="AI 硬件" aria-pressed="false">AI 硬件</button>
        <button class="chip" data-dom="AI 应用" aria-pressed="false">AI 应用</button>
        <span class="chip-sep"></span>
        <button class="chip" data-focus="startup" aria-pressed="false">仅创业团队</button>
        <button class="chip" data-focus="featured" aria-pressed="false">本期重点</button>
        <button class="chip" data-focus="funding" aria-pressed="false">含融资</button>
        <span class="chip-sep"></span>
        <button class="chip" data-days="7" aria-pressed="false">近 7 天</button>
        <button class="chip" data-days="30" aria-pressed="true">近 30 天</button>
        <button class="chip" data-days="0" aria-pressed="false">全部时间</button>
      </div>
      <div class="sub-bar">
        <div class="sub-left">
          <span id="radar-count" class="meta"></span>
          <button id="active-tag-pill" class="active-tag" hidden></button>
        </div>
        <div class="sub-right">
          <button id="btn-unread-only" class="btn-xs" aria-pressed="false">只看未读</button>
          <button id="btn-density" class="btn-xs" aria-pressed="false">紧凑列表</button>
          <button id="btn-hide-noise" class="btn-xs" aria-pressed="true" hidden>隐藏噪音</button>
        </div>
      </div>
      <div id="radar-feed"></div>
      <p id="radar-empty" class="empty" hidden>当前条件下暂无匹配公司，可尝试切换时间范围或清空筛选。</p>
    </section>

    <section id="view-funding" hidden>
      <div class="page-head"><h1>资金流向</h1></div>
      <div class="notice">
        口径说明：以下汇总本雷达采集窗口内观测到的一级市场融资事件，用于观察资本在细分方向、轮次与产品形态上的分布，不代表全市场精确总额。金额保留原文表述。
      </div>
      <div class="chip-bar" id="funding-chips">
        <button class="chip" data-fdays="7" aria-pressed="false">近 7 天</button>
        <button class="chip" data-fdays="30" aria-pressed="true">近 30 天</button>
        <button class="chip" data-fdays="0" aria-pressed="false">全部时间</button>
        <span class="chip-sep"></span>
        <button class="chip" data-fdom="" aria-pressed="true">全部赛道</button>
        <button class="chip" data-fdom="AI 硬件" aria-pressed="false">AI 硬件</button>
        <button class="chip" data-fdom="AI 应用" aria-pressed="false">AI 应用</button>
        <span class="chip-sep"></span>
        <button class="chip" data-fmkt="" aria-pressed="true">全部市场</button>
        <button class="chip" data-fmkt="中国" aria-pressed="false">中国</button>
        <button class="chip" data-fmkt="美国" aria-pressed="false">美国</button>
        <button class="chip" data-fmkt="海外其他" aria-pressed="false">海外其他</button>
        <span id="fund-count" class="meta" style="margin-left:auto"></span>
      </div>
      <div class="grid" id="funding-stats"></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>日期</th><th>公司</th><th>细分赛道</th><th>市场</th><th>轮次</th><th>原文金额</th><th>投资方</th><th>产品形态与业务</th><th>来源</th></tr></thead>
          <tbody id="fund-rows"></tbody>
        </table>
      </div>
    </section>

    <section id="view-watched" hidden>
      <div class="page-head"><h1>我的关注</h1><span id="watched-count" class="meta"></span></div>
      <div id="watched-list" class="cards"></div>
      <p id="watched-empty" class="empty" hidden>还没有关注或标为“值得跟进”的公司。点击项目卡片右上角「关注」即可加入追踪列表。</p>
    </section>

    <section id="view-sources" hidden>
      <div class="page-head"><h1>信源状态</h1></div>
      <div class="grid" id="llm-stats"></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>信源</th><th>类型</th><th>状态</th><th>时间跨度</th><th>累计采集</th><th>粗筛保留</th><th>粗筛淘汰</th><th>入库公司</th><th>备注 / 错误</th></tr></thead>
          <tbody id="source-rows"></tbody>
        </table>
      </div>
    </section>
  </main>
</div>

<div id="company-drawer" class="drawer-backdrop" hidden>
  <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
    <div class="drawer-head">
      <div>
        <div id="drawer-pills" class="pills"></div>
        <h2 id="drawer-title"></h2>
        <div id="drawer-aliases" class="aliases"></div>
      </div>
      <div style="display:flex;gap:6px;align-items:center">
        <button id="drawer-watch" class="btn-xs">关注</button>
        <button id="drawer-close" class="btn-xs" aria-label="关闭档案">关闭</button>
      </div>
    </div>
    <div id="drawer-links" class="meta"></div>
    <div class="drawer-section">
      <h3>产品概览</h3>
      <p id="drawer-oneliner" class="one-liner"></p>
      <p id="drawer-lead" class="lead"></p>
      <div id="drawer-openq" class="open-q" hidden></div>
    </div>
    <div id="drawer-fb-box" class="drawer-fb" hidden>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <div style="display:flex;gap:6px">
          <button id="drawer-follow" class="btn-xs">值得跟进</button>
          <button id="drawer-noise" class="btn-xs">标为噪音</button>
        </div>
        <button id="drawer-issue" class="btn-xs is-issue">卡片待改</button>
      </div>
      <input id="drawer-note" type="text" placeholder="记录研究备注或卡片修改意见（自动保存）">
    </div>
    <div class="drawer-section">
      <h3>重要历史动态</h3>
      <ol id="drawer-timeline" class="timeline"></ol>
    </div>
  </aside>
</div>

<div id="add-modal" class="drawer-backdrop" hidden>
  <div class="modal-card" role="dialog" aria-modal="true">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
      <strong>收录文章或微信链接</strong>
      <button id="add-close" class="btn-xs">取消</button>
    </div>
    <p class="meta" style="margin:0 0 10px">粘贴微信公众号文章或科技媒体链接，系统将抓取正文、按基线写卡并自动归并进项目库。</p>
    <input id="add-url-input" type="url" placeholder="https://mp.weixin.qq.com/s/..." style="width:100%;margin-bottom:8px">
    <input id="add-src-input" type="text" value="手动收录" placeholder="信源备注（如：阿尔法公社）" style="width:100%;margin-bottom:12px">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <span id="add-status" class="meta"></span>
      <button id="add-submit" aria-pressed="true">抓取并入库</button>
    </div>
  </div>
</div>

<script id="atlas-data" type="application/json">__ATLAS_DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('atlas-data').textContent);
const IS_LOCAL = DATA.mode === 'local';
const FB_KEY = 'venture-atlas.feedback.v4';
const THEME_KEY = 'venture-atlas.theme.v1';

// Theme
const root = document.documentElement;
const themeBtn = document.getElementById('theme-toggle');
function applyTheme(t) {
  if (t === 'dark') { root.setAttribute('data-theme', 'dark'); themeBtn.textContent = '切换浅色'; }
  else { root.removeAttribute('data-theme'); themeBtn.textContent = '切换深色'; }
  try { localStorage.setItem(THEME_KEY, t); } catch {}
}
try { if (localStorage.getItem(THEME_KEY) === 'dark') applyTheme('dark'); } catch {}
themeBtn.onclick = () => applyTheme(root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');

// Mode-aware state (local SQLite vs zero-login public localStorage)
let localStore = {};
if (!IS_LOCAL) {
  try { localStore = JSON.parse(localStorage.getItem(FB_KEY) || '{}') || {}; } catch {}
}
const serverFb = {};
for (const p of DATA.projects) {
  if (p.feedback) serverFb[p.id] = p.feedback;
}

if (IS_LOCAL) {
  document.getElementById('open-add').hidden = false;
  document.getElementById('export-fb').hidden = false;
  document.getElementById('btn-hide-noise').hidden = false;
}

function getFb(pid) {
  const base = { watched: false, is_read: false, relevance: '', card_issue: false, note: '' };
  return { ...base, ...(IS_LOCAL ? serverFb[pid] : localStore[pid]) };
}

async function saveFb(pid, patch) {
  const next = { ...getFb(pid), ...patch, updated_at: new Date().toISOString() };
  if (IS_LOCAL) {
    serverFb[pid] = next;
    try {
      await fetch('/api/feedback', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ project_id: pid, ...next }),
      });
    } catch {}
  } else {
    localStore[pid] = next;
    try { localStorage.setItem(FB_KEY, JSON.stringify(localStore)); } catch {}
  }
  renderAll();
}

document.getElementById('gen-time').textContent = '更新 · ' + DATA.generated_at.slice(0, 16).replace('T', ' ');
if ((DATA.sources || []).some(s => s.last_status === '失败')) {
  document.getElementById('src-err-dot').hidden = false;
}

// Navigation
let activeView = 'radar';
function switchView(v) {
  activeView = v;
  for (const b of document.querySelectorAll('[data-view]')) {
    b.classList.toggle('active', b.dataset.view === v);
  }
  document.getElementById('view-radar').hidden = v !== 'radar';
  document.getElementById('view-funding').hidden = v !== 'funding';
  document.getElementById('view-watched').hidden = v !== 'watched';
  document.getElementById('view-sources').hidden = v !== 'sources';
  renderAll();
}
for (const b of document.querySelectorAll('[data-view]')) {
  b.onclick = () => switchView(b.dataset.view);
}

// Filters state (zero dropdowns)
const state = {
  query: '', domain: '', focus: '', days: 30,
  tagType: '', tagValue: '', unreadOnly: false, compact: false, hideNoise: IS_LOCAL,
  fdays: 30, fdom: '', fmkt: '', openPid: '',
};

const searchEl = document.getElementById('site-search');
const searchClear = document.getElementById('search-clear');
searchEl.oninput = () => {
  state.query = searchEl.value.trim().toLowerCase();
  searchClear.hidden = !state.query;
  renderRadar();
};
searchClear.onclick = () => {
  searchEl.value = ''; state.query = ''; searchClear.hidden = true; renderRadar();
};

for (const btn of document.querySelectorAll('#radar-chips .chip')) {
  btn.onclick = () => {
    if ('dom' in btn.dataset) {
      state.domain = btn.dataset.dom;
      for (const b of document.querySelectorAll('#radar-chips [data-dom]')) b.setAttribute('aria-pressed', String(b === btn));
    } else if ('focus' in btn.dataset) {
      const f = btn.dataset.focus;
      state.focus = state.focus === f ? '' : f;
      for (const b of document.querySelectorAll('#radar-chips [data-focus]')) b.setAttribute('aria-pressed', String(b.dataset.focus === state.focus));
    } else if ('days' in btn.dataset) {
      state.days = parseInt(btn.dataset.days, 10);
      for (const b of document.querySelectorAll('#radar-chips [data-days]')) b.setAttribute('aria-pressed', String(b === btn));
    }
    renderRadar();
  };
}

document.getElementById('btn-unread-only').onclick = () => {
  state.unreadOnly = !state.unreadOnly;
  document.getElementById('btn-unread-only').setAttribute('aria-pressed', String(state.unreadOnly));
  renderRadar();
};
document.getElementById('btn-density').onclick = () => {
  state.compact = !state.compact;
  document.getElementById('btn-density').setAttribute('aria-pressed', String(state.compact));
  renderRadar();
};
document.getElementById('btn-hide-noise').onclick = () => {
  state.hideNoise = !state.hideNoise;
  document.getElementById('btn-hide-noise').setAttribute('aria-pressed', String(state.hideNoise));
  renderRadar();
};

function setTagFilter(type, value) {
  state.tagType = type; state.tagValue = value;
  const pill = document.getElementById('active-tag-pill');
  if (value) {
    pill.textContent = (type === 'source' ? '信源: ' : '细分: ') + value + ' ×';
    pill.hidden = false;
  } else {
    pill.hidden = true;
  }
  renderRadar();
}
document.getElementById('active-tag-pill').onclick = () => setTagFilter('', '');

for (const btn of document.querySelectorAll('#funding-chips .chip')) {
  btn.onclick = () => {
    if ('fdays' in btn.dataset) {
      state.fdays = parseInt(btn.dataset.fdays, 10);
      for (const b of document.querySelectorAll('#funding-chips [data-fdays]')) b.setAttribute('aria-pressed', String(b === btn));
    } else if ('fdom' in btn.dataset) {
      state.fdom = btn.dataset.fdom;
      for (const b of document.querySelectorAll('#funding-chips [data-fdom]')) b.setAttribute('aria-pressed', String(b === btn));
    } else if ('fmkt' in btn.dataset) {
      state.fmkt = btn.dataset.fmkt;
      for (const b of document.querySelectorAll('#funding-chips [data-fmkt]')) b.setAttribute('aria-pressed', String(b === btn));
    }
    renderFunding();
  };
}

function withinDays(dateStr, days) {
  if (!days || days <= 0 || !dateStr) return true;
  const ref = new Date(DATA.reference_date + 'T00:00:00Z');
  const d = new Date(dateStr.slice(0, 10) + 'T00:00:00Z');
  if (isNaN(d.getTime())) return true;
  return (ref - d) / 86400000 <= days;
}

function formatDateHeader(isoDay) {
  if (!isoDay) return '未知日期';
  const ref = DATA.reference_date;
  const d = new Date(isoDay + 'T00:00:00Z');
  const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const wd = isNaN(d.getTime()) ? '' : weekdays[d.getUTCDay()];
  const prefix = isoDay === ref ? '今天 ' : '';
  const m = parseInt(isoDay.slice(5, 7), 10);
  const day = parseInt(isoDay.slice(8, 10), 10);
  return `${prefix}${m}月${day}日 · ${wd}`;
}

function esc(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function buildCardElement(p) {
  const fb = getFb(p.id);
  const el = document.createElement('article');
  el.className = 'card' + (fb.is_read ? ' is-read' : '') + (state.compact ? ' compact' : '');
  const domPill = p.domain === 'AI 硬件' ? 'pill-hw' : 'pill-app';
  const featHtml = p.is_featured && p.featured_reasons && p.featured_reasons.length
    ? `<span class="pill pill-feat">重点 · ${esc(p.featured_reasons[0])}</span>` : '';
  const multiSrcHtml = p.source_count > 1
    ? `<span class="pill pill-soft">${p.source_count} 源报道</span>` : '';
  const srcTagsHtml = (p.sources || []).map(s => `<button class="pill pill-soft pill-btn src-tag" data-src="${esc(s)}">${esc(s)}</button>`).join('');

  el.innerHTML = `
    <div class="card-top">
      <div class="pills">
        <span class="pill ${domPill}">${esc(p.domain)}</span>
        <button class="pill pill-soft pill-btn sec-tag" data-sec="${esc(p.sub_sector)}">${esc(p.sub_sector)}</button>
        <span class="pill pill-soft">${esc(p.entity_type)}</span>
        ${p.has_funding ? '<span class="pill pill-fund">含融资</span>' : ''}
        ${featHtml}
        ${multiSrcHtml}
      </div>
      <button class="btn-xs btn-watch" aria-pressed="${fb.watched}">${fb.watched ? '已关注' : '关注'}</button>
    </div>
    <div class="card-title-row">
      <h2>${esc(p.name)}</h2>
      ${p.aliases && p.aliases.length ? `<span class="aliases">${esc(p.aliases.slice(0,3).join(' / '))}</span>` : ''}
    </div>
    ${p.one_liner ? `<p class="one-liner">${esc(p.one_liner)}</p>` : ''}
    <p class="lead">${esc(p.lead)}</p>
    <div class="card-foot">
      <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap">
        <span>${esc(p.market)} · ${(p.signals || []).length} 条历史 · </span>${srcTagsHtml}
      </div>
      ${IS_LOCAL ? `
      <div class="foot-actions">
        <button class="btn-xs btn-follow" aria-pressed="${fb.relevance === 'follow'}">跟进</button>
        <button class="btn-xs btn-noise" aria-pressed="${fb.relevance === 'noise'}">噪音</button>
        <button class="btn-xs is-issue btn-issue" aria-pressed="${fb.card_issue}">待改</button>
      </div>` : ''}
    </div>
  `;

  el.onclick = () => openDrawer(p.id);
  el.querySelector('.sec-tag').onclick = e => { e.stopPropagation(); setTagFilter('sector', p.sub_sector); };
  for (const st of el.querySelectorAll('.src-tag')) {
    st.onclick = e => { e.stopPropagation(); setTagFilter('source', st.dataset.src); };
  }
  el.querySelector('.btn-watch').onclick = e => { e.stopPropagation(); saveFb(p.id, { watched: !fb.watched }); };
  if (IS_LOCAL) {
    el.querySelector('.btn-follow').onclick = e => { e.stopPropagation(); saveFb(p.id, { relevance: fb.relevance === 'follow' ? '' : 'follow' }); };
    el.querySelector('.btn-noise').onclick = e => { e.stopPropagation(); saveFb(p.id, { relevance: fb.relevance === 'noise' ? '' : 'noise' }); };
    el.querySelector('.btn-issue').onclick = e => { e.stopPropagation(); saveFb(p.id, { card_issue: !fb.card_issue }); openDrawer(p.id); };
  }
  return el;
}

function matchesSearch(p, q) {
  if (!q) return true;
  const hay = [
    p.name, ...(p.aliases || []), p.one_liner, p.lead, p.sub_sector, p.market,
    ...(p.signals || []).map(s => s.summary + ' ' + (s.funding ? (s.funding.investors || []).join(' ') : '')),
  ].join(' ').toLowerCase();
  return hay.includes(q);
}

function renderRadar() {
  let unreadTotal = 0;
  const matched = [];
  for (const p of DATA.projects) {
    const fb = getFb(p.id);
    if (!fb.is_read && !(state.hideNoise && fb.relevance === 'noise')) unreadTotal++;
    if (state.hideNoise && fb.relevance === 'noise') continue;
    if (state.unreadOnly && fb.is_read) continue;
    if (!withinDays(p.updated_at || p.first_seen, state.days)) continue;
    if (state.domain && p.domain !== state.domain) continue;
    if (state.focus === 'startup' && p.entity_type !== '创业团队') continue;
    if (state.focus === 'featured' && !p.is_featured) continue;
    if (state.focus === 'funding' && !p.has_funding) continue;
    if (state.tagType === 'sector' && p.sub_sector !== state.tagValue) continue;
    if (state.tagType === 'source' && !(p.sources || []).includes(state.tagValue)) continue;
    if (!matchesSearch(p, state.query)) continue;
    matched.push(p);
  }

  const unreadPill = document.getElementById('nav-unread');
  unreadPill.textContent = unreadTotal > 0 ? unreadTotal + ' 未读' : '';
  unreadPill.hidden = unreadTotal === 0;

  const byDay = new Map();
  for (const p of matched) {
    const day = (p.updated_at || p.first_seen || '').slice(0, 10) || '未知';
    if (!byDay.has(day)) byDay.set(day, []);
    byDay.get(day).push(p);
  }
  const daysSorted = [...byDay.keys()].sort((a, b) => b.localeCompare(a));
  const feed = document.getElementById('radar-feed');
  feed.innerHTML = '';

  for (const day of daysSorted) {
    const groupItems = byDay.get(day).sort((a, b) => Number(b.is_featured) - Number(a.is_featured));
    const sec = document.createElement('div');
    sec.className = 'date-group';
    sec.innerHTML = `<div class="date-head"><span>${esc(formatDateHeader(day))}</span><span class="meta">· ${groupItems.length} 家公司</span></div><div class="cards"></div>`;
    const list = sec.querySelector('.cards');
    for (const p of groupItems) list.appendChild(buildCardElement(p));
    feed.appendChild(sec);
  }

  document.getElementById('radar-count').textContent = `${matched.length} 家公司`;
  document.getElementById('radar-empty').hidden = matched.length !== 0;
}

// Company Profile Drawer
const drawerWrap = document.getElementById('company-drawer');
function openDrawer(pid) {
  const p = DATA.projects.find(x => x.id === pid);
  if (!p) return;
  state.openPid = pid;
  const fb = getFb(pid);
  if (!fb.is_read) saveFb(pid, { is_read: true });

  const domPill = p.domain === 'AI 硬件' ? 'pill-hw' : 'pill-app';
  document.getElementById('drawer-pills').innerHTML = `
    <span class="pill ${domPill}">${esc(p.domain)}</span>
    <span class="pill pill-soft">${esc(p.sub_sector)}</span>
    <span class="pill pill-soft">${esc(p.entity_type)}</span>
    <span class="pill pill-soft">${esc(p.market)}</span>
    ${p.is_featured && p.featured_reasons.length ? `<span class="pill pill-feat">重点 · ${esc(p.featured_reasons.join(' / '))}</span>` : ''}
  `;
  document.getElementById('drawer-title').textContent = p.name;
  document.getElementById('drawer-aliases').textContent = (p.aliases || []).length ? '别名：' + p.aliases.join(' / ') : '';
  document.getElementById('drawer-links').innerHTML = p.canonical_url
    ? `官网 / 主仓库：<a href="${esc(p.canonical_url)}" target="_blank" rel="noopener">${esc(p.canonical_url)} ↗</a>`
    : `首次发现：${esc(p.first_seen)} · 最近动态：${esc(p.updated_at)}`;
  document.getElementById('drawer-oneliner').textContent = p.one_liner || '';
  document.getElementById('drawer-lead').textContent = p.lead || '';
  const oq = document.getElementById('drawer-openq');
  if (p.open_question) { oq.textContent = '待核验：' + p.open_question; oq.hidden = false; } else { oq.hidden = true; }

  const timeline = document.getElementById('drawer-timeline');
  timeline.innerHTML = (p.signals || []).map(s => {
    const fTag = s.funding ? ` <span class="pill pill-fund">${esc(s.funding.round || '')} ${esc(s.funding.amount_raw || '')}</span>` : '';
    const inv = s.funding && (s.funding.investors || []).length ? `（投资方：${esc(s.funding.investors.join('、'))}）` : '';
    return `<li><b>${esc(s.signal_date)}</b> · ${esc(s.source)} · ${esc(s.signal_type)}${fTag}<br>${esc(s.summary)}${inv} <a href="${esc(s.evidence_url)}" target="_blank" rel="noopener">${esc(s.evidence_label || '原文')} ↗</a></li>`;
  }).join('');

  syncDrawerControls(pid);
  drawerWrap.hidden = false;
}

function syncDrawerControls(pid) {
  const fb = getFb(pid);
  const wBtn = document.getElementById('drawer-watch');
  wBtn.textContent = fb.watched ? '已关注' : '关注';
  wBtn.setAttribute('aria-pressed', String(fb.watched));
  wBtn.onclick = () => saveFb(pid, { watched: !getFb(pid).watched });

  const fbBox = document.getElementById('drawer-fb-box');
  fbBox.hidden = !IS_LOCAL;
  if (IS_LOCAL) {
    const fBtn = document.getElementById('drawer-follow');
    const nBtn = document.getElementById('drawer-noise');
    const iBtn = document.getElementById('drawer-issue');
    const noteIn = document.getElementById('drawer-note');
    fBtn.setAttribute('aria-pressed', String(fb.relevance === 'follow'));
    nBtn.setAttribute('aria-pressed', String(fb.relevance === 'noise'));
    iBtn.setAttribute('aria-pressed', String(fb.card_issue));
    noteIn.value = fb.note || '';
    fBtn.onclick = () => saveFb(pid, { relevance: getFb(pid).relevance === 'follow' ? '' : 'follow' });
    nBtn.onclick = () => saveFb(pid, { relevance: getFb(pid).relevance === 'noise' ? '' : 'noise' });
    iBtn.onclick = () => saveFb(pid, { card_issue: !getFb(pid).card_issue });
    noteIn.onchange = () => saveFb(pid, { note: noteIn.value.trim() });
  }
}

document.getElementById('drawer-close').onclick = () => { state.openPid = ''; drawerWrap.hidden = true; };
drawerWrap.onclick = e => { if (e.target === drawerWrap) { state.openPid = ''; drawerWrap.hidden = true; } };
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    state.openPid = ''; drawerWrap.hidden = true;
    document.getElementById('add-modal').hidden = true;
  }
});

// Funding view
function countMap(arr, fn) {
  const m = new Map();
  for (const item of arr) for (const k of fn(item)) if (k) m.set(k, (m.get(k) || 0) + 1);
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
  const filtered = DATA.funding.events.filter(e =>
    withinDays(e.signal_date, state.fdays) && (!state.fdom || e.domain === state.fdom) && (!state.fmkt || e.market === state.fmkt)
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
      <td><button class="link-btn" data-pid="${esc(e.project_id)}">${esc(e.project_name)}</button></td>
      <td>${esc(e.sub_sector)}</td>
      <td>${esc(e.market)}</td>
      <td>${esc(e.round)}</td>
      <td>${esc(e.amount_raw)}</td>
      <td>${esc((e.investors || []).join('、') || '未披露')}</td>
      <td>${esc(e.summary)}</td>
      <td><a href="${esc(e.evidence_url)}" target="_blank" rel="noopener">${esc(e.source)}</a></td>
    </tr>
  `).join('') || '<tr><td colspan="9" class="meta">当前筛选下暂无融资事件</td></tr>';
  for (const b of tbody.querySelectorAll('.link-btn')) {
    b.onclick = () => openDrawer(b.dataset.pid);
  }
  document.getElementById('fund-count').textContent = filtered.length + ' 笔样本融资';
}

// Watched view
function renderWatched() {
  const list = document.getElementById('watched-list');
  list.innerHTML = '';
  const items = DATA.projects.filter(p => {
    const fb = getFb(p.id);
    return fb.watched || fb.relevance === 'follow';
  });
  for (const p of items) list.appendChild(buildCardElement(p));
  document.getElementById('watched-count').textContent = items.length + ' 家公司';
  document.getElementById('watched-empty').hidden = items.length !== 0;
}

// Sources view
function renderSources() {
  document.getElementById('llm-stats').innerHTML = (DATA.llm_summary || []).map(r => `
    <div class="panel">
      <h3>LLM · ${esc(r.stage)} (${esc(r.model)})</h3>
      <div class="meta">调用 ${r.calls} 次 · 处理 ${r.items} 条</div>
      <div class="meta">Input ${r.input_tokens.toLocaleString()} · Output ${r.output_tokens.toLocaleString()}</div>
      <div class="meta">耗时 ${(r.duration_ms / 1000).toFixed(1)}s</div>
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
      <td class="meta">${esc(s.last_error || '—')}</td>
    </tr>
  `).join('');
}

function renderAll() {
  renderRadar();
  if (activeView === 'funding') renderFunding();
  if (activeView === 'watched') renderWatched();
  if (activeView === 'sources') renderSources();
  if (state.openPid && !drawerWrap.hidden) syncDrawerControls(state.openPid);
}

// Local add modal & export backup
const addModal = document.getElementById('add-modal');
document.getElementById('open-add').onclick = () => {
  document.getElementById('add-status').textContent = '';
  addModal.hidden = false;
  document.getElementById('add-url-input').focus();
};
document.getElementById('add-close').onclick = () => { addModal.hidden = true; };
document.getElementById('add-submit').onclick = async () => {
  const url = document.getElementById('add-url-input').value.trim();
  const src = document.getElementById('add-src-input').value.trim() || '手动收录';
  const st = document.getElementById('add-status');
  if (!url) { st.textContent = '请先输入链接'; return; }
  st.textContent = '抓取与提炼中，请稍候…';
  try {
    const res = await fetch('/api/add', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ url, source: src }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || '收录失败');
    st.textContent = `已入库：${data.name}，正在刷新…`;
    location.reload();
  } catch (err) {
    st.textContent = '失败：' + err.message;
  }
};
document.getElementById('export-fb').onclick = () => {
  const rows = DATA.projects.map(p => ({ project_id: p.id, ...getFb(p.id) })).filter(r => r.watched || r.is_read || r.relevance || r.card_issue || r.note);
  const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'radar-feedback.json';
  a.click();
};

renderAll();
</script>
</body>
</html>
"""


def render_html(payload):
    """Render self-contained HTML dashboard from export payload."""
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("__ATLAS_DATA__", safe_json)


def export_dashboard(db, html_out=DEFAULT_HTML, json_out=DEFAULT_EXPORT_JSON):
    """Export SQLite payload to JSON and render zero-login public radar.html."""
    payload = build_export_payload(db, mode="public")
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    html_text = render_html(payload)
    html_out.parent.mkdir(parents=True, exist_ok=True)
    html_out.write_text(html_text, encoding="utf-8")
    return {
        "projects": len(payload["projects"]),
        "funding_events": len(payload["funding"]["events"]),
        "html": str(html_out),
        "json": str(json_out),
    }


def create_server(db_path, host="127.0.0.1", port=8765):
    """Create local ThreadingHTTPServer bound strictly to localhost for real-time SQLite feedback."""
    db_path = Path(db_path)

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            conn = sqlite3.connect(db_path)
            try:
                ensure_schema(conn)
                body = render_html(build_export_payload(conn, mode="local")).encode("utf-8")
            finally:
                conn.close()
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(min(length, 1_000_000))
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception:
                self._send_json(400, {"error": "无效 JSON"})
                return
            conn = sqlite3.connect(db_path)
            try:
                ensure_schema(conn)
                if self.path == "/api/feedback":
                    save_single_feedback(conn, data)
                    self._send_json(200, {"ok": True})
                elif self.path == "/api/add":
                    res = add_url_item(conn, data.get("url"), data.get("source") or "手动收录")
                    self._send_json(200, res)
                else:
                    self._send_json(404, {"error": "未知接口"})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            finally:
                conn.close()

        def log_message(self, format, *args):
            return

    return ThreadingHTTPServer((host, port), Handler)


def print_stats(db):
    """Print crisp summary of sources, discovery funnel, funding pulse, and LLM cost."""
    payload = build_export_payload(db, mode="local")
    projs = payload["projects"]
    dates = [p["updated_at"][:10] for p in projs if p.get("updated_at")]
    print(f"项目总数: {len(projs)} (AI 硬件: {sum(1 for p in projs if p['domain']=='AI 硬件')}, AI 应用: {sum(1 for p in projs if p['domain']=='AI 应用')})")
    if dates:
        print(f"项目时间跨度: {min(dates)} ~ {max(dates)}")
    print(f"样本内融资事件: {len(payload['funding']['events'])} 笔")
    print("\n--- 信源漏斗 ---")
    for s in payload["sources"]:
        span = f"{s['min_date']}~{s['max_date']}" if s["min_date"] else "-"
        print(f"{s['source']:22s} | {s['last_status']} | {span:21s} | 采集:{s['total_raw']:3d} | 保留:{s['kept']:2d} | 淘汰:{s['dropped']:3d} | 入库:{s['enriched_projects']:2d}")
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

    a = sub.add_parser("collect", help="采集全部内置与本地信源")
    a.add_argument("--source", default=None, help="仅采集指定信源名称")
    a.add_argument("--pages", type=int, default=1, help="分页采集页数（如 3 可拉长至近月窗口）")

    a = sub.add_parser("screen", help="Stage 1: LLM 批量粗筛")
    a.add_argument("--limit", type=int, default=160)
    a.add_argument("--batch-size", type=int, default=10)
    a.add_argument("--workers", type=int, default=3)

    a = sub.add_parser("enrich", help="Stage 2: 精读抓正文、生成精简项目卡并实体归并")
    a.add_argument("--limit", type=int, default=28)
    a.add_argument("--workers", type=int, default=3)

    a = sub.add_parser("add", help="手动收录单篇文章/微信链接并入库")
    a.add_argument("url")
    a.add_argument("--source", default="手动收录")

    sub.add_parser("reset-cards", help="清空已生成项目卡和信号（保留原始采集和人工反馈）")

    a = sub.add_parser("export", help="导出数据并生成公开静态版 pilot/radar.html")
    a.add_argument("--out", type=Path, default=DEFAULT_HTML)
    a.add_argument("--json-out", type=Path, default=DEFAULT_EXPORT_JSON)

    a = sub.add_parser("serve", help="启动本地自用工作台（实时写入 SQLite，免登录）")
    a.add_argument("--port", type=int, default=8765)

    sub.add_parser("stats", help="查看信源漏斗、发现数、资金流向和 LLM 消耗")

    a = sub.add_parser("import-feedback", help="导入看板导出的反馈 JSON")
    a.add_argument("file", type=Path)

    args = p.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)

    if args.command == "serve":
        db = sqlite3.connect(args.db)
        ensure_schema(db)
        db.close()
        srv = create_server(args.db, port=args.port)
        print(f"投迹本地工作台已启动: http://127.0.0.1:{args.port}/ (Ctrl+C 退出)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0

    db = sqlite3.connect(args.db)
    ensure_schema(db)

    if args.command == "collect":
        return int(collect(db, source_filter=args.source, pages=args.pages))
    if args.command == "screen":
        print(dump_json(screen(db, limit=args.limit, batch_size=args.batch_size, workers=args.workers)))
    elif args.command == "enrich":
        print(dump_json(enrich(db, limit=args.limit, workers=args.workers)))
    elif args.command == "add":
        print(dump_json(add_url_item(db, args.url, source=args.source)))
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
