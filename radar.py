"""投迹 · AI 硬件与 AI 应用早期项目雷达。仅依赖 Python 3.9+ 标准库、SQLite 与 curl。"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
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
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "var/radar.sqlite3"
DEFAULT_EXPORT_JSON = ROOT / "var/radar_export.json"
DEFAULT_HTML = ROOT / "pilot/radar.html"
BASELINE_FILE = ROOT / "pilot/baseline_cards.json"
USER_AGENT = "VentureAtlas/1.0 (+https://example.local)"

SOURCES = [
    ("TechCrunch AI", "rss", "global_news", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("SiliconANGLE", "rss", "global_news", "https://siliconangle.com/feed/"),
    ("Tech.eu", "rss", "global_funding", "https://tech.eu/feed/"),
    ("Crunchbase News", "rss", "global_funding", "https://news.crunchbase.com/feed/"),
    ("Product Hunt", "atom", "launch", "https://www.producthunt.com/feed"),
    ("YC Launches", "yc_json", "launch", "https://www.ycombinator.com/launches"),
    ("Show HN", "hn_json", "launch", "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn&hitsPerPage=40"),
    ("Hackster.io", "atom", "hardware", "https://www.hackster.io/news.rss"),
    ("The Robot Report", "rss", "hardware", "https://www.therobotreport.com/feed/"),
    ("投资界 Pedaily", "pedaily_html", "cn_vc", "https://news.pedaily.cn/"),
    ("极客公园 GeekPark", "rss", "cn_tech", "https://www.geekpark.net/rss"),
    ("量子位 QbitAI", "rss", "cn_tech", "https://www.qbitai.com/feed"),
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
    verdict TEXT NOT NULL,
    note TEXT,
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
VALID_VERDICTS = {"worth_digging", "noise", "bad_card", "watch"}
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
BOT_WALL_MARKERS = (
    "just a moment...",
    "cf-browser-verification",
    "enable javascript and cookies to continue",
    "attention required! | cloudflare",
)


def now_iso():
    """Return UTC ISO-8601 timestamp string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_str():
    """Return current UTC date as YYYY-MM-DD."""
    return datetime.now(timezone.utc).date().isoformat()


def dump_json(value):
    """Serialize JSON consistently with UTF-8 preservation."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def fetch_url(url, max_time=20):
    """Fetch HTTPS content via curl without bypassing anti-bot walls."""
    proc = subprocess.run(
        [
            "curl",
            "-sS",
            "-L",
            "--fail",
            "--max-time",
            str(max_time),
            "--retry",
            "1",
            "--proto",
            "=https,http",
            "--max-filesize",
            "6000000",
            "-A",
            USER_AGENT,
            url,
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
        self.title_parts = []
        self.chunks = []
        self.in_title = False
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1
        elif tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip_depth = max(0, self.skip_depth - 1)
        elif tag == "title":
            self.in_title = False
        elif tag in ("p", "li", "div", "br", "h1", "h2", "h3", "h4", "tr"):
            self.chunks.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data.strip())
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
        summary_parts = [p for p in [tagline, f"公司: {company_name}" if company_name else "", f"批次: {batch}" if batch else "", f"标签: {', '.join(tags)}" if tags else ""] if p]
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
    """Parse Show HN Algolia search_by_date JSON payload."""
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
    """Parse Pedaily news index HTML into normalized items."""
    fallback_date = fallback_date or today_str()
    pattern = re.compile(
        r'<a[^>]+href="(https://news\.pedaily\.cn/(\d{6})/\d+\.shtml)"[^>]*>(.*?)</a>',
        re.S,
    )
    best_by_url = {}
    for url, yyyymm, inner in pattern.findall(raw_html):
        title = " ".join(re.sub(r"<[^>]+>", "", html.unescape(inner)).split())
        if len(title) < 4:
            continue
        prev = best_by_url.get(url)
        if not prev or len(title) > len(prev["title"]):
            pub = fallback_date if fallback_date.replace("-", "").startswith(yyyymm) else f"{yyyymm[:4]}-{yyyymm[4:]}-01"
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
    if kind in ("rss", "atom"):
        return parse_rss_or_atom(raw_text, fallback_date)
    if kind == "yc_json":
        return parse_yc_launches(raw_text, fallback_date)
    if kind == "hn_json":
        return parse_show_hn(raw_text, fallback_date)
    if kind == "pedaily_html":
        return parse_pedaily_html(raw_text, fallback_date)
    raise ValueError(f"未知信源类型: {kind}")


def collect(db, source_filter=None):
    """Fetch all configured sources, upsert raw_items, and log each run."""
    ts = now_iso()
    today = today_str()
    has_failure = False
    for name, kind, group, url in SOURCES:
        if source_filter and name != source_filter:
            continue
        found = added = 0
        status = "成功"
        msg = ""
        try:
            raw_text = fetch_url(url)
            items = parse_source_payload(kind, raw_text, fallback_date=today)
            found = len(items)
            if not items:
                raise ValueError("解析结果为空，需检查信源格式")
            with db:
                for item in items:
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


def call_llm(db, stage, system_prompt, user_prompt, items_count=1, max_tokens=4096):
    """Call Anthropic-compatible LLM endpoint via curl and log token usage."""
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
    status = "成功"
    msg = ""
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
        return parse_json_response(text)
    except Exception as exc:
        status = "失败"
        msg = str(exc)[:300]
        raise
    finally:
        ms = int((time.monotonic() - t0) * 1000)
        with db:
            db.execute(
                "INSERT INTO llm_runs VALUES(?,?,?,?,?,?,?,?,?)",
                (now_iso(), stage, model, items_count, in_tok, out_tok, ms, status, msg),
            )


TRIAGE_SYSTEM = """你是早期科技投研助理，负责为投资团队做第一道线索粗筛。
当前只重点关注两个赛道：**AI 硬件**（智能穿戴、机器人与具身智能、端侧/嵌入式 AI 设备、开源 AI 硬件）与 **AI 应用**（明确面向具体用户或企业工作流的产品/Agent/垂直行业软件）。

严格保留（keep=true）的条件：
1. 具体的 AI 硬件产品、机器人或可复用的开源 AI 硬件项目；
2. 具体的 AI 应用产品发布、Show HN 开源工具或早期产品展示；
3. 大厂骨干/创始人离职创办 AI 硬件或 AI 应用公司；
4. AI 硬件或 AI 应用公司的一级市场股权融资（含早期及作为资金动向参考的成长/成熟轮）。

必须淘汰（keep=false）的噪音：
- 宏观政策文件、政府规划、产业基金/子基金设立公示；
- IPO、二级市场股价、富豪榜、纯财报评论、行业泛泛观点或会议报道；
- 纯基础大模型发布/算力芯片厂商新闻/通用云基建（除非它本身是面向用户或垂直工作流的 AI 应用或硬件产品）；
- 纯周末小玩具 DIY 教程且无明确产品化/创业/可复用开源硬件项目价值的内容。

只输出合法 JSON 数组，不要输出任何额外说明。每个元素字段：
{"url": "...", "keep": true/false, "domain": "AI 硬件"|"AI 应用"|"", "signal_type": "产品发布"|"开源硬件与社区"|"创始人动向"|"融资动态"|"", "has_funding": true/false, "market": "中国"|"美国"|"海外其他", "priority": "high"|"medium"|"low", "project_name_hint": "简短项目名", "reason": "一句话说明保留或淘汰理由"}"""


def screen(db, limit=160, batch_size=10):
    """Run Stage 1 batch LLM triage on pending raw_items, interleaved across sources."""
    all_pending = db.execute(
        """SELECT url, source, published, title, summary
           FROM raw_items
           WHERE triage_status='pending'
           ORDER BY published DESC, discovered DESC"""
    ).fetchall()
    by_source = defaultdict(list)
    for row in all_pending:
        by_source[row[1]].append(row)
    rows = []
    source_queues = list(by_source.values())
    while len(rows) < limit and any(source_queues):
        for q in source_queues:
            if q and len(rows) < limit:
                rows.append(q.pop(0))
    if not rows:
        print("没有待粗筛的原始条目。")
        return {"processed": 0, "kept": 0, "dropped": 0}

    kept = dropped = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        payload = [
            {
                "url": r[0],
                "source": r[1],
                "published": r[2],
                "title": r[3],
                "summary": (r[4] or "")[:280],
            }
            for r in batch
        ]
        user_prompt = f"请对以下 {len(payload)} 条原始条目逐一判定，返回等长 JSON 数组：\n" + json.dumps(payload, ensure_ascii=False)
        results = call_llm(db, "screen", TRIAGE_SYSTEM, user_prompt, items_count=len(batch))
        if not isinstance(results, list):
            raise ValueError("粗筛返回结果不是 JSON 数组")
        by_url = {item.get("url"): item for item in results if isinstance(item, dict) and item.get("url")}
        with db:
            for url, *_ in batch:
                res = by_url.get(url)
                if not res:
                    continue
                is_keep = bool(res.get("keep"))
                status = "keep" if is_keep else "drop"
                if is_keep:
                    kept += 1
                else:
                    dropped += 1
                db.execute(
                    "UPDATE raw_items SET triage_status=?, triage_json=? WHERE url=?",
                    (status, dump_json(res), url),
                )
        print(dump_json({"batch": i // batch_size + 1, "size": len(batch), "kept_so_far": kept, "dropped_so_far": dropped}))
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
            text = html_to_text(body, limit=2600 if idx == 0 else 1800)
            if len(text) > 120:
                parts.append(f"[抓取正文 {u}]:\n{text}")
                fetched_any = True
        except Exception as exc:
            parts.append(f"[抓取 {u} 失败: {str(exc)[:100]}]")
    return "\n\n".join(parts)[:6500], fetched_any


ENRICH_SYSTEM = """你是服务早期投资团队的研究员，需要把原始线索写进投迹项目扫描看板。
请严格遵守项目卡写作基线：
1. **lead（首段）** 用 2–4 句简洁中文，讲清三件事：
   - 产品给谁用（具体角色/人群）；
   - 能替他完成什么任务；
   - 哪项关键设计或产品机制让这件事成为可能，并配一个材料中真实存在的具体场景（不要只写“发布了新品/开源了项目/完成了融资”这种新闻导语）。
   - 如果原文只披露创始人背景或创业方向、尚未公开具体产品形态，必须如实写清“目前只披露了方向与团队背景，具体产品形态待公开”。
2. **禁止编造**：所有场景、功能、融资轮次、金额、投资方、官网链接必须来自输入材料。未提及的金额填"未披露"或 null，未出现官网/仓库时 canonical_url 留空字符串 ""。
3. **二次去噪**：若读完正文发现这并不是具体的 AI 硬件或 AI 应用团队（例如只是纯学术讨论、纯观点文章、传统非 AI 业务或无效链接），将 `skip_after_reading` 设为 true。

只输出单个合法 JSON 对象，字段如下：
{
  "skip_after_reading": false,
  "skip_reason": "",
  "project_name": "规范项目或公司名称",
  "aliases": ["中英文别名或产品名"],
  "canonical_url": "原文中出现的官网或主仓库 URL，没有则留空",
  "domain": "AI 硬件" 或 "AI 应用",
  "sub_sector": "简洁细分赛道，如 机器人与具身智能 / 穿戴与随身硬件 / 端侧与开源硬件 / 企业工作流应用 / 垂直行业应用 / 消费与创作应用",
  "market": "中国" 或 "美国" 或 "海外其他",
  "lead": "符合写作基线的首段中文描述",
  "signal_date": "YYYY-MM-DD",
  "signal_type": "产品发布" 或 "开源硬件与社区" 或 "创始人动向" 或 "融资动态",
  "signal_summary": "1-2句客观事件事实，用于时间线核验",
  "evidence_label": "4-10字原文链接标签，如 官网发布 / Show HN 帖 / 融资报道",
  "open_question": "1句最关键的待核验商业或产品问题（明确缺哪项证据）",
  "funding": null 或 {"round": "如 天使轮/Seed/Series A", "amount_raw": "原文金额如 近2亿元 / €6M / 未披露", "investors": ["投资方名称"], "summary": "一句话说明这笔钱投向了什么具体产品或应用场景"}
}"""


def normalize_canonical_key(url):
    """Normalize canonical URL into a stable domain or github owner/repo key."""
    if not url:
        return ""
    parsed = urlsplit(url.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return ""
    if host == "github.com":
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2:
            return f"github.com/{parts[0].lower()}/{parts[1].lower()}"
    return host


def _slug_id(name, canonical_key):
    seed = canonical_key or name.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24]
    h = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{h}" if slug else f"proj-{h}"


def upsert_enriched_project(db, raw_url, source, evidence_url, card):
    """Merge enriched card into existing non-baseline project or create a new project + signal."""
    ts = now_iso()
    name = (card.get("project_name") or "").strip()
    if not name:
        raise ValueError("缺少 project_name")
    aliases = [a.strip() for a in (card.get("aliases") or []) if isinstance(a, str) and a.strip()]
    canonical_url = (card.get("canonical_url") or "").strip()
    canon_key = normalize_canonical_key(canonical_url)
    candidate_names = {name.lower(), *(a.lower() for a in aliases)}

    existing = None
    for row in db.execute(
        "SELECT id, name, aliases_json, canonical_url, lead, open_question, first_seen FROM projects WHERE is_baseline=0"
    ).fetchall():
        pid, pname, pali_json, pcanon, plead, pq, pfirst = row
        p_aliases = json.loads(pali_json)
        p_names = {pname.lower(), *(a.lower() for a in p_aliases)}
        p_key = normalize_canonical_key(pcanon)
        if (canon_key and p_key and canon_key == p_key) or (candidate_names & p_names):
            existing = {
                "id": pid,
                "name": pname,
                "aliases": p_aliases,
                "canonical_url": pcanon or canonical_url,
                "lead": plead,
                "open_question": pq,
                "first_seen": pfirst,
            }
            break

    sig_date = normalize_date(card.get("signal_date"), today_str())
    domain = card.get("domain") if card.get("domain") in ("AI 硬件", "AI 应用") else "AI 应用"
    sub_sector = (card.get("sub_sector") or "其他细分").strip()
    market = card.get("market") if card.get("market") in ("中国", "美国", "海外其他") else "海外其他"
    sig_type = card.get("signal_type") or "产品发布"
    funding = card.get("funding")
    funding_json = dump_json(funding) if isinstance(funding, dict) and (funding.get("round") or funding.get("amount_raw")) else None

    with db:
        if existing:
            pid = existing["id"]
            merged_aliases = list(dict.fromkeys([*existing["aliases"], name, *aliases]))
            merged_aliases = [a for a in merged_aliases if a.lower() != existing["name"].lower()]
            first_seen = min(existing["first_seen"], sig_date)
            new_lead = card.get("lead") if len(card.get("lead") or "") > len(existing["lead"] or "") else existing["lead"]
            db.execute(
                """UPDATE projects
                   SET aliases_json=?, canonical_url=?, sub_sector=?, lead=?, open_question=?, first_seen=?, updated_at=?
                   WHERE id=?""",
                (
                    dump_json(merged_aliases),
                    existing["canonical_url"],
                    sub_sector,
                    new_lead,
                    card.get("open_question") or existing["open_question"],
                    first_seen,
                    ts,
                    pid,
                ),
            )
        else:
            pid = _slug_id(name, canon_key)
            dedup_aliases = [a for a in dict.fromkeys(aliases) if a.lower() != name.lower()]
            db.execute(
                """INSERT INTO projects
                   (id, name, aliases_json, canonical_url, domain, sub_sector, market, lead, open_question, is_baseline, first_seen, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,0,?,?)""",
                (
                    pid,
                    name,
                    dump_json(dedup_aliases),
                    canonical_url,
                    domain,
                    sub_sector,
                    market,
                    (card.get("lead") or "").strip(),
                    (card.get("open_question") or "").strip(),
                    sig_date,
                    ts,
                ),
            )
        db.execute(
            """INSERT OR IGNORE INTO signals
               (project_id, raw_url, source, signal_date, signal_type, summary, evidence_url, evidence_label, funding_json, created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                pid,
                raw_url,
                source,
                sig_date,
                sig_type,
                (card.get("signal_summary") or "").strip(),
                evidence_url,
                (card.get("evidence_label") or "原文链接").strip(),
                funding_json,
                ts,
            ),
        )
    return pid, bool(existing)


def select_enrich_candidates(db, limit=18):
    """Select balanced AI 硬件 and AI 应用 candidates from kept raw_items not yet in signals."""
    rows = db.execute(
        """SELECT r.url, r.source, r.title, r.published, r.summary, r.extra_json, r.triage_json
           FROM raw_items r
           WHERE r.triage_status='keep'
             AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.raw_url = r.url)""",
    ).fetchall()
    parsed = []
    for url, source, title, pub, summary, extra_s, triage_s in rows:
        triage = json.loads(triage_s or "{}")
        extra = json.loads(extra_s or "{}")
        prio = PRIORITY_RANK.get(triage.get("priority", "low"), 2)
        has_fund = 0 if triage.get("has_funding") else 1
        dom = triage.get("domain") or "AI 应用"
        parsed.append({
            "url": url,
            "source": source,
            "title": title,
            "published": pub or "",
            "summary": summary or "",
            "extra": extra,
            "triage": triage,
            "domain": dom,
            "sort_key": (prio, has_fund, -(int(pub.replace("-", "") or 0) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub or "") else 0)),
        })
    hw = sorted((x for x in parsed if x["domain"] == "AI 硬件"), key=lambda x: x["sort_key"])
    app = sorted((x for x in parsed if x["domain"] != "AI 硬件"), key=lambda x: x["sort_key"])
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


def enrich(db, limit=18):
    """Fetch first-hand context, generate baseline project cards, and merge entities."""
    candidates = select_enrich_candidates(db, limit=limit)
    if not candidates:
        print("没有待精读入库的候选条目。")
        return {"processed": 0, "created": 0, "merged": 0, "dropped": 0}

    created = merged = dropped = 0
    for item in candidates:
        ctx, fetched_any = fetch_readable_context(item["url"], item["title"], item["summary"], item["extra"])
        user_prompt = (
            f"信源: {item['source']}\n发布日期: {item['published']}\n原始链接: {item['url']}\n"
            f"粗筛提示: {dump_json(item['triage'])}\n\n请根据以下可用材料生成结构化项目卡：\n{ctx}"
        )
        card = call_llm(db, "enrich", ENRICH_SYSTEM, user_prompt, items_count=1)
        if card.get("skip_after_reading"):
            dropped += 1
            triage = item["triage"]
            triage["drop_after_read_reason"] = card.get("skip_reason", "")
            with db:
                db.execute(
                    "UPDATE raw_items SET triage_status='drop_after_read', triage_json=? WHERE url=?",
                    (dump_json(triage), item["url"]),
                )
            print(dump_json({"url": item["url"], "action": "drop_after_read", "reason": card.get("skip_reason", "")}))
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
            "has_funding": bool(card.get("funding")),
            "fetched_fulltext": fetched_any,
            "action": "merged" if was_merged else "created",
        }))
    return {"processed": len(candidates), "created": created, "merged": merged, "dropped": dropped}


def load_baseline_cards():
    """Load preserved curated baseline cards from pilot/baseline_cards.json."""
    if not BASELINE_FILE.exists():
        return []
    return json.loads(BASELINE_FILE.read_text(encoding="utf-8"))


def build_export_payload(db):
    """Build complete data payload for radar_export.json and pilot/radar.html."""
    feedback_map = {
        pid: {"verdict": verdict, "note": note or "", "updated_at": updated}
        for pid, verdict, note, updated in db.execute("SELECT project_id, verdict, note, updated_at FROM feedback").fetchall()
    }
    signals_by_proj = defaultdict(list)
    funding_events = []

    proj_rows = db.execute(
        """SELECT id, name, aliases_json, canonical_url, domain, sub_sector, market, lead, open_question, is_baseline, first_seen, updated_at
           FROM projects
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
                "signal_date": sdate,
                "round": funding.get("round") or "未披露轮次",
                "amount_raw": funding.get("amount_raw") or "未披露",
                "investors": funding.get("investors") or [],
                "summary": funding.get("summary") or summary,
                "evidence_url": eurl,
                "source": source,
            })

    projects = []
    for pid, name, ali_json, canon_url, dom, sub_sec, mkt, lead, open_q, is_base, first_s, upd in proj_rows:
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
            "signal_type": primary_type,
            "lead": lead,
            "lead_links": [],
            "extra_links": [{"label": "官网/仓库", "url": canon_url}] if canon_url else [],
            "open_question": open_q or "",
            "is_baseline": bool(is_base),
            "first_seen": first_s,
            "updated_at": upd,
            "signals": sigs,
            "feedback": feedback_map.get(pid),
        })

    for bc in load_baseline_cards():
        bc_copy = dict(bc)
        bc_copy["is_baseline"] = True
        bc_copy["feedback"] = feedback_map.get(bc_copy["id"])
        projects.append(bc_copy)

    # Funding pulse summary
    sub_sector_counts = Counter(e["sub_sector"] for e in funding_events)
    round_counts = Counter(e["round"] for e in funding_events)
    market_counts = Counter(e["market"] for e in funding_events)
    investor_counts = Counter(inv for e in funding_events for inv in e["investors"] if inv)

    # Source funnel stats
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
        enriched_cnt = db.execute(
            "SELECT COUNT(DISTINCT project_id) FROM signals WHERE source=?", (name,)
        ).fetchone()[0]
        run_info = latest_runs.get(name, {"time": "", "status": "未运行", "found": 0, "added": 0, "message": ""})
        total_raw = sum(triage_counts.values())
        kept_cnt = triage_counts.get("keep", 0)
        source_funnel.append({
            "source": name,
            "kind": kind,
            "group": group,
            "last_status": run_info["status"],
            "last_time": run_info["time"],
            "last_found": run_info["found"],
            "last_error": run_info["message"],
            "total_raw": total_raw,
            "pending": triage_counts.get("pending", 0),
            "kept": kept_cnt,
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
            "stage": stage,
            "model": model,
            "calls": calls,
            "items": items_cnt,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "duration_ms": dur_ms,
        })

    return {
        "generated_at": now_iso(),
        "projects": projects,
        "funding": {
            "events": funding_events,
            "by_sub_sector": sub_sector_counts.most_common(),
            "by_round": round_counts.most_common(),
            "by_market": market_counts.most_common(),
            "top_investors": investor_counts.most_common(15),
        },
        "sources": source_funnel,
        "llm_summary": llm_summary,
    }


HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>投迹 · AI 硬件与应用发现雷达</title>
<style>
:root{color-scheme:light;--ink:#162928;--muted:#526864;--teal:#006c5c;--line:#ccd9d2;--paper:#f6f8f2;--amber:#9a5b13;--warn-bg:#fdf6e7;--card:#ffffff}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
header{background:#173c36;color:#fff}
.bar,main{max-width:1120px;margin:auto;padding:0 24px}
.bar{min-height:62px;display:flex;align-items:center;justify-content:space-between;gap:12px}
.brand{font-size:21px;font-weight:750}.brand small{font:12px monospace;color:#c3d7ca;margin-left:10px}
.bar time{font-size:12px;color:#d4e4df}
nav.views{display:flex;gap:8px;margin:20px 0 14px;flex-wrap:wrap}
button,select,input{font:inherit;font-size:13px;border:1px solid #afc1b9;background:#fff;border-radius:7px;padding:6px 11px;color:var(--ink)}
button{cursor:pointer}
button[aria-pressed=true],.view-btn.active{background:var(--teal);color:#fff;border-color:var(--teal)}
.tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:12px 0;margin-bottom:16px}
.group{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
article.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 22px;margin-bottom:12px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap}
.meta{font-size:12px;color:var(--muted)}
h2{margin:3px 0 6px;font-size:22px;line-height:1.3}
.lead{font-size:16px;font-weight:500;margin:8px 0}
.question{border-left:3px solid #d0b375;background:var(--warn-bg);padding:6px 12px;font-size:13px;margin:10px 0}
details{margin-top:10px}
summary{cursor:pointer;color:var(--teal);font-weight:600;font-size:13px}
ol{padding-left:20px;margin:8px 0}
li{margin:6px 0;font-size:14px}
a{color:var(--teal);text-underline-offset:3px}
.actions{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:10px;padding-top:10px;border-top:1px dashed #e1e8e4}
.actions input{flex:1;min-width:180px}
.badge{display:inline-block;padding:2px 7px;border-radius:5px;font-size:12px;background:#e6f0ed;color:var(--teal);margin-right:6px}
.notice{background:var(--warn-bg);border:1px solid #e7d19f;border-radius:8px;padding:10px 14px;font-size:13px;color:#624112;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-bottom:18px}
.panel{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.panel h3{margin:0 0 10px;font-size:15px}
.bar-row{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:13px;margin:6px 0}
.bar-track{flex:1;height:8px;background:#eaf0ec;border-radius:4px;overflow:hidden}
.bar-fill{height:100%;background:var(--teal)}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);font-size:13px}
th,td{border-bottom:1px solid #e4ebe7;padding:8px 10px;text-align:left;vertical-align:top}
th{background:#eef4f1;font-weight:600}
.empty{color:var(--muted);padding:18px 0}
[hidden]{display:none!important}
@media(max-width:640px){.bar,main{padding:0 14px}article.card{padding:14px}}
</style>
</head>
<body>
<header>
  <div class="bar">
    <div class="brand">投迹 <small>Venture Atlas · AI 硬件与应用雷达</small></div>
    <time id="gen-time"></time>
  </div>
</header>
<main>
  <nav class="views" aria-label="主视图">
    <button class="view-btn active" data-view="radar">项目扫描</button>
    <button class="view-btn" data-view="funding">资金流向（市场动态）</button>
    <button class="view-btn" data-view="sources">信源与运行状态</button>
  </nav>

  <section id="view-radar">
    <div class="tools">
      <div class="group">
        <button class="scope-tab" data-scope="live" aria-pressed="true">自动发现</button>
        <button class="scope-tab" data-scope="saved" aria-pressed="false">我的关注 / 标记</button>
        <button class="scope-tab" data-scope="baseline" aria-pressed="false">历史基线样例</button>
      </div>
      <div class="group">
        <select id="f-domain"><option value="">全部赛道</option><option>AI 硬件</option><option>AI 应用</option><option>开发者工具</option></select>
        <select id="f-signal"><option value="">全部路径</option><option>产品发布</option><option>开源硬件与社区</option><option>创始人动向</option><option>融资动态</option></select>
        <select id="f-market"><option value="">全部市场</option><option>中国</option><option>美国</option><option>海外其他</option></select>
        <select id="f-source"><option value="">全部信源</option></select>
        <button id="export-fb">导出反馈 JSON</button>
        <span id="radar-count" class="meta"></span>
      </div>
    </div>
    <div id="radar-list"></div>
    <p id="radar-empty" class="empty" hidden>当前筛选条件下暂无项目。</p>
  </section>

  <section id="view-funding" hidden>
    <div class="notice">
      <strong>口径说明：</strong>以下仅统计本雷达样本内观测到的一级市场融资事件，用于观察“钱往哪些细分方向、轮次和产品形态走”，<strong>不代表全市场精确融资总额或完整行业统计</strong>。金额一律保留原文币种与表述，不做跨币种强行加总。
    </div>
    <div class="grid" id="funding-stats"></div>
    <div class="tools">
      <div class="group">
        <select id="fund-domain"><option value="">全部赛道</option><option>AI 硬件</option><option>AI 应用</option></select>
        <select id="fund-market"><option value="">全部市场</option><option>中国</option><option>美国</option><option>海外其他</option></select>
        <span id="fund-count" class="meta"></span>
      </div>
    </div>
    <div style="overflow-x:auto">
      <table>
        <thead><tr><th>日期</th><th>项目</th><th>赛道 / 细分</th><th>市场</th><th>轮次</th><th>原文金额</th><th>投资方</th><th>钱投向什么产品</th><th>原文</th></tr></thead>
        <tbody id="fund-rows"></tbody>
      </table>
    </div>
  </section>

  <section id="view-sources" hidden>
    <div class="grid" id="llm-stats"></div>
    <div style="overflow-x:auto">
      <table>
        <thead><tr><th>信源</th><th>类型</th><th>最近状态</th><th>最近抓取</th><th>累计采集</th><th>粗筛保留</th><th>粗筛淘汰</th><th>精读淘汰</th><th>入库项目</th><th>最近错误</th></tr></thead>
        <tbody id="source-rows"></tbody>
      </table>
    </div>
  </section>
</main>
<script id="atlas-data" type="application/json">__ATLAS_DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('atlas-data').textContent);
const FB_KEY = 'venture-atlas.feedback.v2';
let localFb = {};
try { localFb = JSON.parse(localStorage.getItem(FB_KEY) || '{}') || {}; } catch {}

function getFb(id, serverFb) {
  return localFb[id] || serverFb || null;
}
function saveFb(id, verdict, note) {
  const prev = localFb[id] || {};
  const nextVerdict = (verdict !== undefined) ? verdict : (prev.verdict || '');
  const nextNote = (note !== undefined) ? note : (prev.note || '');
  if (!nextVerdict && !nextNote) delete localFb[id];
  else localFb[id] = { verdict: nextVerdict, note: nextNote, updated_at: new Date().toISOString() };
  try { localStorage.setItem(FB_KEY, JSON.stringify(localFb)); } catch {}
  renderRadar();
}

document.getElementById('gen-time').textContent = '生成时间 · ' + DATA.generated_at.slice(0, 16).replace('T', ' ');

// View switching
for (const btn of document.querySelectorAll('.view-btn')) {
  btn.onclick = () => {
    for (const b of document.querySelectorAll('.view-btn')) b.classList.toggle('active', b === btn);
    const v = btn.dataset.view;
    document.getElementById('view-radar').hidden = v !== 'radar';
    document.getElementById('view-funding').hidden = v !== 'funding';
    document.getElementById('view-sources').hidden = v !== 'sources';
  };
}

// Populate source dropdown
const srcSet = new Set();
for (const p of DATA.projects) for (const s of (p.signals || [])) srcSet.add(s.source);
const fSource = document.getElementById('f-source');
for (const s of [...srcSet].sort()) {
  const opt = document.createElement('option');
  opt.value = s; opt.textContent = s; fSource.appendChild(opt);
}

let activeScope = 'live';
for (const tab of document.querySelectorAll('.scope-tab')) {
  tab.onclick = () => {
    activeScope = tab.dataset.scope;
    for (const t of document.querySelectorAll('.scope-tab')) t.setAttribute('aria-pressed', String(t === tab));
    renderRadar();
  };
}
for (const id of ['f-domain', 'f-signal', 'f-market', 'f-source']) {
  document.getElementById(id).onchange = renderRadar;
}

function esc(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function renderRadar() {
  const dom = document.getElementById('f-domain').value;
  const sig = document.getElementById('f-signal').value;
  const mkt = document.getElementById('f-market').value;
  const src = document.getElementById('f-source').value;
  const list = document.getElementById('radar-list');
  list.innerHTML = '';
  let shown = 0;

  for (const p of DATA.projects) {
    const fb = getFb(p.id, p.feedback);
    if (activeScope === 'live' && p.is_baseline) continue;
    if (activeScope === 'baseline' && !p.is_baseline) continue;
    if (activeScope === 'saved' && (!fb || !fb.verdict)) continue;
    if (dom && p.domain !== dom) continue;
    if (sig && p.signal_type !== sig && !(p.signals || []).some(s => s.signal_type === sig)) continue;
    if (mkt && p.market !== mkt) continue;
    if (src && !(p.signals || []).some(s => s.source === src)) continue;

    shown++;
    const el = document.createElement('article');
    el.className = 'card';
    const leadLinksHtml = (p.lead_links || []).map(l => ` <a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.label)}</a>`).join('');
    const extraLinksHtml = (p.extra_links || []).map(l => `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.label)}</a>`).join(' · ');
    const sigHtml = (p.signals || []).map(s => {
      const fTag = s.funding ? ` <span class="badge">${esc(s.funding.round || '')} ${esc(s.funding.amount_raw || '')}</span>` : '';
      return `<li><b>${esc(s.signal_date)}</b> [${esc(s.source)} · ${esc(s.signal_type)}]${fTag} ${esc(s.summary)} <a href="${esc(s.evidence_url)}" target="_blank" rel="noopener">${esc(s.evidence_label || '原文')}</a></li>`;
    }).join('');
    const verdict = fb ? fb.verdict : '';
    const note = fb ? fb.note : '';

    el.innerHTML = `
      <div class="top">
        <div>
          <div class="meta">${esc(p.domain)} · ${esc(p.sub_sector)} · ${esc(p.market)} · ${esc(p.signal_type)} · 更新 ${esc(p.updated_at.slice(0,10))}</div>
          <h2>${esc(p.name)}</h2>
        </div>
        <div>${p.aliases && p.aliases.length ? `<span class="meta">别名: ${esc(p.aliases.join(' / '))}</span>` : ''}</div>
      </div>
      <p class="lead">${esc(p.lead)}${leadLinksHtml}</p>
      ${p.open_question ? `<div class="question"><strong>待核验：</strong>${esc(p.open_question)}</div>` : ''}
      <details><summary>时间线与原文 (${(p.signals || []).length})</summary>
        <ol>${sigHtml}</ol>
        ${extraLinksHtml ? `<p class="meta">相关入口：${extraLinksHtml}</p>` : ''}
      </details>
      <div class="actions">
        <button data-v="watch" aria-pressed="${verdict === 'watch'}">关注</button>
        <button data-v="worth_digging" aria-pressed="${verdict === 'worth_digging'}">值得深挖</button>
        <button data-v="noise" aria-pressed="${verdict === 'noise'}">噪音</button>
        <button data-v="bad_card" aria-pressed="${verdict === 'bad_card'}">写得差</button>
        <input type="text" placeholder="可选：记录为什么值得看或哪里写得不好" value="${esc(note)}">
      </div>
    `;
    for (const b of el.querySelectorAll('.actions button')) {
      b.onclick = () => saveFb(p.id, verdict === b.dataset.v ? '' : b.dataset.v, el.querySelector('.actions input').value);
    }
    el.querySelector('.actions input').onchange = e => saveFb(p.id, verdict, e.target.value);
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

function renderBars(title, entries) {
  const max = entries.length ? Math.max(...entries.map(e => e[1])) : 1;
  const rows = entries.slice(0, 8).map(([k, v]) => `
    <div class="bar-row">
      <span style="min-width:95px">${esc(k)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round(v/max*100)}%"></div></div>
      <strong>${v}</strong>
    </div>
  `).join('') || '<p class="meta">暂无样本</p>';
  return `<div class="panel"><h3>${esc(title)}</h3>${rows}</div>`;
}

function renderFunding() {
  const f = DATA.funding;
  document.getElementById('funding-stats').innerHTML =
    renderBars('钱往哪些细分方向走', f.by_sub_sector) +
    renderBars('观测到的轮次分布', f.by_round) +
    renderBars('市场分布', f.by_market) +
    renderBars('高频出现投资方', f.top_investors);

  const dom = document.getElementById('fund-domain').value;
  const mkt = document.getElementById('fund-market').value;
  const tbody = document.getElementById('fund-rows');
  tbody.innerHTML = '';
  let shown = 0;
  for (const e of f.events) {
    if (dom && e.domain !== dom) continue;
    if (mkt && e.market !== mkt) continue;
    shown++;
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${esc(e.signal_date)}</td>
      <td><strong>${esc(e.project_name)}</strong></td>
      <td>${esc(e.domain)} · ${esc(e.sub_sector)}</td>
      <td>${esc(e.market)}</td>
      <td>${esc(e.round)}</td>
      <td>${esc(e.amount_raw)}</td>
      <td>${esc((e.investors || []).join('、') || '未披露')}</td>
      <td>${esc(e.summary)}</td>
      <td><a href="${esc(e.evidence_url)}" target="_blank" rel="noopener">${esc(e.source)}</a></td>
    `;
    tbody.appendChild(tr);
  }
  document.getElementById('fund-count').textContent = shown + ' 笔样本融资';
}
document.getElementById('fund-domain').onchange = renderFunding;
document.getElementById('fund-market').onchange = renderFunding;

function renderSources() {
  const llmHtml = (DATA.llm_summary || []).map(r => `
    <div class="panel">
      <h3>LLM · ${esc(r.stage)} (${esc(r.model)})</h3>
      <div class="meta">调用 ${r.calls} 次 · 处理 ${r.items} 条</div>
      <div>Input: ${r.input_tokens.toLocaleString()} · Output: ${r.output_tokens.toLocaleString()}</div>
      <div class="meta">总耗时: ${(r.duration_ms / 1000).toFixed(1)}s</div>
    </div>
  `).join('') || '<div class="panel"><h3>LLM 运行记录</h3><p class="meta">尚无记录</p></div>';
  document.getElementById('llm-stats').innerHTML = llmHtml;

  const tbody = document.getElementById('source-rows');
  tbody.innerHTML = (DATA.sources || []).map(s => `
    <tr>
      <td><strong>${esc(s.source)}</strong></td>
      <td>${esc(s.kind)}</td>
      <td>${esc(s.last_status)}</td>
      <td>${s.last_found}</td>
      <td>${s.total_raw}</td>
      <td>${s.kept}</td>
      <td>${s.dropped}</td>
      <td>${s.drop_after_read}</td>
      <td>${s.enriched_projects}</td>
      <td>${esc(s.last_error)}</td>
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
        "projects_live": sum(1 for p in payload["projects"] if not p["is_baseline"]),
        "projects_baseline": sum(1 for p in payload["projects"] if p["is_baseline"]),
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
            verdict = (row.get("verdict") or "").strip()
            note = (row.get("note") or "").strip()
            if not pid or (verdict and verdict not in VALID_VERDICTS):
                continue
            if not verdict and not note:
                db.execute("DELETE FROM feedback WHERE project_id=?", (pid,))
            else:
                db.execute(
                    """INSERT INTO feedback VALUES(?,?,?,?)
                       ON CONFLICT(project_id) DO UPDATE
                       SET verdict=excluded.verdict, note=excluded.note, updated_at=excluded.updated_at""",
                    (pid, verdict or "watch", note, row.get("updated_at") or ts),
                )
                saved += 1
    return saved


def print_stats(db):
    """Print crisp summary of sources, discovery funnel, funding pulse, and LLM cost."""
    payload = build_export_payload(db)
    live = [p for p in payload["projects"] if not p["is_baseline"]]
    print(f"自动发现项目数: {len(live)} (AI 硬件: {sum(1 for p in live if p['domain']=='AI 硬件')}, AI 应用: {sum(1 for p in live if p['domain']=='AI 应用')})")
    print(f"样本内融资事件: {len(payload['funding']['events'])} 笔")
    print("\n--- 信源漏斗 ---")
    for s in payload["sources"]:
        print(f"{s['source']:20s} | 状态:{s['last_status']} | 采集:{s['total_raw']:3d} | 保留:{s['kept']:2d} | 淘汰:{s['dropped']:3d} | 精读淘汰:{s['drop_after_read']:2d} | 入库:{s['enriched_projects']:2d}")
    print("\n--- 资金流向细分 ---")
    for k, v in payload["funding"]["by_sub_sector"]:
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

    a = sub.add_parser("screen", help="Stage 1: LLM 批量粗筛")
    a.add_argument("--limit", type=int, default=160)
    a.add_argument("--batch-size", type=int, default=10)

    a = sub.add_parser("enrich", help="Stage 2: 精读抓正文、按基线生成项目卡并实体归并")
    a.add_argument("--limit", type=int, default=18)

    a = sub.add_parser("export", help="导出数据并生成 pilot/radar.html")
    a.add_argument("--out", type=Path, default=DEFAULT_HTML)
    a.add_argument("--json-out", type=Path, default=DEFAULT_EXPORT_JSON)

    sub.add_parser("stats", help="查看信源漏斗、发现数、资金流向和 LLM 消耗")

    a = sub.add_parser("import-feedback", help="导入看板导出的反馈 JSON")
    a.add_argument("file", type=Path)

    args = p.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.db)
    db.executescript(SCHEMA)

    if args.command == "collect":
        return int(collect(db, source_filter=args.source))
    if args.command == "screen":
        print(dump_json(screen(db, limit=args.limit, batch_size=args.batch_size)))
    elif args.command == "enrich":
        print(dump_json(enrich(db, limit=args.limit)))
    elif args.command == "export":
        print(dump_json(export_dashboard(db, html_out=args.out, json_out=args.json_out)))
    elif args.command == "stats":
        print_stats(db)
    elif args.command == "import-feedback":
        print("已导入反馈条数", import_feedback(db, args.file))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
