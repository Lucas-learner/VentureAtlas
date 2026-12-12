"""投迹 · AI 硬件与 AI 应用早期项目雷达。仅依赖 Python 3.9+ 标准库、SQLite 与 curl。"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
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
import threading
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "var/radar.sqlite3"
DEFAULT_EXPORT_JSON = ROOT / "var/radar_export.json"
DEFAULT_HTML = ROOT / "pilot/radar.html"
LOCAL_SOURCES_FILE = ROOT / "sources.local.json"
ENV_FILE = ROOT / ".env"
USER_AGENT = "VentureAtlas/3.5 (+https://example.local)"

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
DOMAIN_SUB_SECTORS = {
    "AI 硬件": ("具身与机器人", "穿戴与随身硬件", "世界模型与物理AI", "端侧与智能设备"),
    "AI 应用": ("企业工作流Agent", "垂直行业应用", "Agent安全与配套", "消费与内容应用"),
}
ENTITY_TYPES = ("创业团队", "大厂新品", "开源项目")
VALID_RELEVANCE = {"", "follow", "noise"}

INVESTOR_ALIAS_MAP = {
    "a16z": "a16z (Andreessen Horowitz)",
    "andreessen horowitz": "a16z (Andreessen Horowitz)",
    "andreessen horowitz (a16z)": "a16z (Andreessen Horowitz)",
    "a16z (andreessen horowitz)": "a16z (Andreessen Horowitz)",
    "sequoia": "Sequoia Capital",
    "sequoia capital": "Sequoia Capital",
    "红杉资本": "Sequoia Capital",
    "lightspeed": "Lightspeed",
    "lightspeed ventures": "Lightspeed",
    "lightspeed venture partners": "Lightspeed",
    "khosla": "Khosla Ventures",
    "khosla ventures": "Khosla Ventures",
    "accel": "Accel",
    "accel partners": "Accel",
    "general catalyst": "General Catalyst",
    "general catalyst customer value fund": "General Catalyst",
    "index": "Index Ventures",
    "index ventures": "Index Ventures",
    "kleiner perkins": "Kleiner Perkins",
    "gv": "GV",
    "google ventures": "GV",
    "谷歌gv": "GV",
    "menlo": "Menlo Ventures",
    "menlo ventures": "Menlo Ventures",
    "bessemer": "Bessemer Venture Partners",
    "bessemer venture partners": "Bessemer Venture Partners",
    "coatue": "Coatue",
    "coatue management": "Coatue",
    "thrive": "Thrive Capital",
    "thrive capital": "Thrive Capital",
    "founders fund": "Founders Fund",
    "benchmark": "Benchmark",
    "benchmark capital": "Benchmark",
    "greylock": "Greylock",
    "greylock partners": "Greylock",
    "lux": "Lux Capital",
    "lux capital": "Lux Capital",
    "insight": "Insight Partners",
    "insight partners": "Insight Partners",
    "first round": "First Round Capital",
    "first round capital": "First Round Capital",
    "nea": "NEA",
    "new enterprise associates": "NEA",
    "felicis": "Felicis",
    "felicis ventures": "Felicis",
    "redpoint": "Redpoint",
    "redpoint ventures": "Redpoint",
    "spark": "Spark Capital",
    "spark capital": "Spark Capital",
    "softbank": "SoftBank",
    "softbank group": "SoftBank",
    "softbank vision fund": "SoftBank",
    "softbank vision fund 2": "SoftBank",
    "软银": "SoftBank",
    "软银集团": "SoftBank",
    "软银愿景基金": "SoftBank",
    "yc": "Y Combinator",
    "y combinator": "Y Combinator",
    "sv angel": "SV Angel",
    "sv angels": "SV Angel",
    "usv": "Union Square Ventures",
    "union square ventures": "Union Square Ventures",
    "tiger": "Tiger Global",
    "tiger global": "Tiger Global",
    "tiger global management": "Tiger Global",
    "dst global": "DST Global",
    "dst global partners": "DST Global",
    "dst 全球": "DST Global",
    "dragoneer": "Dragoneer",
    "dragoneer 投资集团": "Dragoneer",
    "conviction": "Conviction",
    "conviction partners": "Conviction",
    "peak xv": "Peak XV Partners",
    "peak xv partners": "Peak XV Partners",
    "iconiq": "ICONIQ",
    "iconiq growth": "ICONIQ",
    "iconiq capital": "ICONIQ",
    "boxgroup": "BoxGroup",
    "box group": "BoxGroup",
    "bain capital": "Bain Capital",
    "bain capital ventures": "Bain Capital",
    "evantic": "Evantic Capital",
    "evantic capital": "Evantic Capital",
    "abstract": "Abstract Ventures",
    "abstract ventures": "Abstract Ventures",
    "m13": "M13",
    "m13 ventures": "M13",
    "ribbit": "Ribbit Capital",
    "ribbit capital": "Ribbit Capital",
    "together": "Together Fund",
    "together fund": "Together Fund",
    "d.e. shaw": "D.E. Shaw",
    "d.e. shaw ventures": "D.E. Shaw",
    "d. e. shaw": "D.E. Shaw",
    "d. e. shaw ventures": "D.E. Shaw",
    "firstmark capital": "FirstMark Capital",
    "bond": "BOND",
    "bond capital": "BOND",
    "time ventures": "TIME Ventures",
    "emergence": "Emergence Capital",
    "emergence capital": "Emergence Capital",
    "georgian": "Georgian",
    "georgian partners": "Georgian",
    "atreides": "Atreides Management",
    "atreides management": "Atreides Management",
    "acrew": "Acrew Capital",
    "acrew capital": "Acrew Capital",
    "goodwater": "Goodwater Capital",
    "goodwater capital": "Goodwater Capital",
    "fpv": "FPV Ventures",
    "fpv ventures": "FPV Ventures",
    "alkeon": "Alkeon Capital",
    "alkeon capital": "Alkeon Capital",
    "axiom": "Axiom Partners",
    "axiom partners": "Axiom Partners",
    "neo": "Neo",
    "neo ventures": "Neo",
    "prosus": "Prosus Ventures",
    "prosus ventures": "Prosus Ventures",
    "fidelity": "Fidelity",
    "fidelity management & research company": "Fidelity",
    "temasek": "Temasek",
    "淡马锡": "Temasek",
    "jeff bezos": "Jeff Bezos",
    "bezos expeditions": "Jeff Bezos",
    "贝索斯": "Jeff Bezos",
    "nvidia": "NVIDIA",
    "英伟达": "NVIDIA",
    "nventures": "NVIDIA",
    "nvidia ventures": "NVIDIA",
    "amd": "AMD",
    "amd ventures": "AMD",
    "google": "Google",
    "谷歌": "Google",
    "microsoft": "Microsoft",
    "微软": "Microsoft",
    "amazon": "Amazon",
    "亚马逊": "Amazon",
    "samsung": "Samsung",
    "三星": "Samsung",
    "qualcomm": "Qualcomm",
    "qualcomm ventures": "Qualcomm",
    "高通创投": "Qualcomm",
    "salesforce": "Salesforce Ventures",
    "salesforce ventures": "Salesforce Ventures",
    "accenture": "Accenture Ventures",
    "accenture ventures": "Accenture Ventures",
    "okta": "Okta Ventures",
    "okta ventures": "Okta Ventures",
    "twilio": "Twilio Ventures",
    "twilio ventures": "Twilio Ventures",
    "lockheed martin": "Lockheed Martin Ventures",
    "lockheed martin ventures": "Lockheed Martin Ventures",
    "openai": "OpenAI",
    "openai startup fund": "OpenAI",
    "红杉": "红杉中国",
    "红杉中国": "红杉中国",
    "红杉资本中国": "红杉中国",
    "hsg": "红杉中国",
    "hongshan": "红杉中国",
    "高瓴": "高瓴创投",
    "高瓴创投": "高瓴创投",
    "gl ventures": "高瓴创投",
    "经纬": "经纬创投",
    "经纬创投": "经纬创投",
    "经纬中国": "经纬创投",
    "matrix partners china": "经纬创投",
    "启明": "启明创投",
    "启明创投": "启明创投",
    "qiming venture partners": "启明创投",
    "奇绩": "奇绩创坛",
    "奇绩创坛": "奇绩创坛",
    "miracleplus": "奇绩创坛",
    "idg": "IDG资本",
    "idg资本": "IDG资本",
    "idg 资本": "IDG资本",
    "idg capital": "IDG资本",
    "顺为": "顺为资本",
    "顺为资本": "顺为资本",
    "shunwei capital": "顺为资本",
    "真格": "真格基金",
    "真格基金": "真格基金",
    "zhenfund": "真格基金",
    "源码": "源码资本",
    "源码资本": "源码资本",
    "source code capital": "源码资本",
    "五源": "五源资本",
    "五源资本": "五源资本",
    "5y capital": "五源资本",
    "君联": "君联资本",
    "君联资本": "君联资本",
    "达晨": "达晨财智",
    "达晨财智": "达晨财智",
    "蓝驰": "蓝驰创投",
    "蓝驰创投": "蓝驰创投",
    "lanchi ventures": "蓝驰创投",
    "高榕": "高榕创投",
    "高榕创投": "高榕创投",
    "高榕资本": "高榕创投",
    "gaorong ventures": "高榕创投",
    "gaorong capital": "高榕创投",
    "博裕": "博裕资本",
    "博裕资本": "博裕资本",
    "博裕创投": "博裕资本",
    "博裕投资": "博裕资本",
    "boyu capital": "博裕资本",
    "星连": "星连资本",
    "星连资本": "星连资本",
    "苏创投": "苏创投",
    "苏创投集团": "苏创投",
    "基石资本": "基石资本",
    "基石创投": "基石资本",
    "bv百度风投": "BV百度风投",
    "bv 百度风投": "BV百度风投",
    "百度bv风投": "BV百度风投",
    "百度风投": "BV百度风投",
    "中金资本": "中金资本",
    "中金资本旗下基金": "中金资本",
    "鼎晖vgc": "鼎晖VGC",
    "鼎晖 vgc": "鼎晖VGC",
    "鼎晖投资": "鼎晖投资",
    "cdh investments": "鼎晖投资",
    "cpe": "CPE源峰",
    "cpe源峰": "CPE源峰",
    "cpe 源峰": "CPE源峰",
    "bai": "BAI资本",
    "bai资本": "BAI资本",
    "bai 资本": "BAI资本",
    "bai capital": "BAI资本",
    "凯辉基金": "凯辉基金",
    "cathay innovation": "凯辉基金",
    "monolith": "Monolith砺思资本",
    "monolith砺思资本": "Monolith砺思资本",
    "砺思资本": "Monolith砺思资本",
    "绿洲": "绿洲资本",
    "绿洲资本": "绿洲资本",
    "上海科创": "上海科创基金",
    "上海科创基金": "上海科创基金",
    "商汤国香": "商汤国香资本",
    "商汤国香资本": "商汤国香资本",
    "钧山投资": "钧山投资",
    "钧山资本": "钧山投资",
    "中关村科学城": "中关村科学城基金",
    "中关村科学城基金": "中关村科学城基金",
    "英诺天使": "英诺天使基金",
    "英诺天使基金": "英诺天使基金",
    "中信建投": "中信建投资本",
    "中信建投资本": "中信建投资本",
    "金沙江联合": "金沙江联合资本",
    "金沙江联合资本": "金沙江联合资本",
    "上海半导体产投": "上海半导体产投",
    "上海半导体产投基金": "上海半导体产投",
    "沃赋创投": "沃赋创投",
    "沃赋资本": "沃赋创投",
    "大米创投": "大米创投",
    "大米资本": "大米创投",
    "策源资本": "策源资本",
    "策源基金": "策源资本",
    "卓璞资本": "卓璞资本",
    "卓璞基金": "卓璞资本",
    "海愿资本": "海愿资本",
    "海愿基金": "海愿资本",
    "真知创投": "真知创投",
    "真知资本": "真知创投",
    "弘毅资本": "弘毅投资",
    "弘毅投资": "弘毅投资",
    "临芯投资": "临芯投资",
    "临芯资本": "临芯投资",
    "元生资本": "元生资本",
    "元生创投": "元生资本",
    "lion x基金": "Lion X基金",
    "lion x 基金": "Lion X基金",
    "腾讯": "腾讯",
    "腾讯投资": "腾讯",
    "tencent": "腾讯",
    "阿里": "阿里巴巴",
    "阿里巴巴": "阿里巴巴",
    "alibaba": "阿里巴巴",
    "蚂蚁": "蚂蚁集团",
    "蚂蚁集团": "蚂蚁集团",
    "字节": "字节跳动",
    "字节跳动": "字节跳动",
    "bytedance": "字节跳动",
    "美团": "美团",
    "美团战投": "美团",
    "小米": "小米战投",
    "小米战投": "小米战投",
    "联想": "联想创投",
    "联想创投": "联想创投",
    "蔚来": "蔚来资本",
    "蔚来资本": "蔚来资本",
    "百度": "百度",
    "百度战投": "百度",
}

_INVESTOR_NOISE_EXACT = {
    "未披露", "未知", "n/a", "无", "none", "null", "老股东", "老股东跟投", "老股东全线加码",
    "现有投资方", "其他现有投资方", "天使投资人", "其他天使投资人", "多位天使投资人",
    "产业资本", "头部财务机构", "机构投资者", "地方政府引导基金", "战略合作伙伴联合体",
    "数十家一线机构", "多家一线投资机构", "多家机构跟投", "pipe 投资方", "中东资本",
    "多位国内外知名企业家", "知名投资人个人跟投", "掌门部分老股东", "财富100强高管天使投资人",
    "运动员与名人个人投资者",
}

_INVESTOR_NOISE_RE = re.compile(
    r"^(未披露|未具名|某知名|某头部|某互联网|老股东及|多家产业资本|其他.*投资人|.*高管个人|.*研究人员$)"
)


def normalize_investor_name(name):
    """Normalize common VC/investor aliases into a single canonical display name."""
    raw = re.sub(r"\s+", " ", (name or "").strip())
    if not raw:
        return ""
    low = raw.lower()
    if low in _INVESTOR_NOISE_EXACT or _INVESTOR_NOISE_RE.match(raw):
        return ""
    if low in INVESTOR_ALIAS_MAP:
        return INVESTOR_ALIAS_MAP[low]
    # Strip trailing parenthetical annotations like （领投）, （洽谈中）, (Y Combinator)
    cleaned = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", raw).strip()
    cleaned = re.sub(r"\s*(领投|跟投|拟领投|独家领投|联合领投)\s*$", "", cleaned).strip()
    if not cleaned:
        return ""
    low_clean = cleaned.lower()
    if low_clean in _INVESTOR_NOISE_EXACT or _INVESTOR_NOISE_RE.match(cleaned):
        return ""
    if low_clean in INVESTOR_ALIAS_MAP:
        return INVESTOR_ALIAS_MAP[low_clean]
    # Also try collapsing spaces between Latin and CJK (e.g. "BV 百度风投" -> "BV百度风投")
    compact_low = re.sub(r"(?<=[a-z0-9])\s+(?=[\u4e00-\u9fff])|(?<=[\u4e00-\u9fff])\s+(?=[a-z0-9])", "", low_clean)
    if compact_low in INVESTOR_ALIAS_MAP:
        return INVESTOR_ALIAS_MAP[compact_low]
    return cleaned


def _is_real_funding_signal(source, signal_type, funding):
    """Filter out non-funding accelerator batch tags (e.g. YC Launches product posts without funding details)."""
    if not isinstance(funding, dict) or not funding:
        return False
    amt = (funding.get("amount_raw") or "").strip()
    rnd = (funding.get("round") or "").strip()
    has_amount = amt not in ("", "未披露", "未知", "N/A", "未公布")
    if source == "YC Launches":
        if signal_type != "融资动态" and not has_amount:
            return False
        if not has_amount and ("yc" in rnd.lower() or "批次" in rnd or "孵化" in rnd or "加速器" in rnd or rnd in ("", "未披露")):
            return False
    return True


def _dedupe_funding_events(events):
    """Deduplicate multi-source reports of the same company funding round within a 45-day window."""
    if not events:
        return []
    by_proj = defaultdict(list)
    for ev in events:
        by_proj[ev["project_id"]].append(ev)

    def _parse_day(s):
        try:
            return date.fromisoformat((s or "")[:10])
        except ValueError:
            return None

    def _is_disclosed(v):
        return bool((v or "").strip()) and (v or "").strip() not in ("未披露", "未知", "N/A", "未公布")

    merged_all = []
    for pid, grp in by_proj.items():
        grp_sorted = sorted(grp, key=lambda e: (e.get("signal_date") or "", e.get("source") or ""))
        clusters = []
        for ev in grp_sorted:
            d_cur = _parse_day(ev.get("signal_date"))
            placed = False
            for cl in clusters:
                d_ref = _parse_day(cl[-1].get("signal_date"))
                if d_cur and d_ref and abs((d_cur - d_ref).days) <= 45:
                    cl.append(ev)
                    placed = True
                    break
            if not placed:
                clusters.append([ev])
        for cl in clusters:
            best = max(
                cl,
                key=lambda e: (
                    1 if _is_disclosed(e.get("amount_raw")) else 0,
                    1 if _is_disclosed(e.get("round")) else 0,
                    len(e.get("investors") or []),
                    len(e.get("summary") or ""),
                ),
            )
            all_invs = []
            seen_inv = set()
            for e in cl:
                for inv in (e.get("investors") or []):
                    norm = normalize_investor_name(inv)
                    if norm and norm not in seen_inv:
                        seen_inv.add(norm)
                        all_invs.append(norm)
            all_srcs = sorted({e.get("source") for e in cl if e.get("source")})
            earliest_date = min((e.get("signal_date") or "" for e in cl if e.get("signal_date")), default=best.get("signal_date") or "")
            item = dict(best)
            item["signal_date"] = earliest_date
            item["investors"] = all_invs
            item["sources"] = all_srcs
            merged_all.append(item)
    merged_all.sort(key=lambda e: (e.get("signal_date") or "", e.get("project_name") or ""), reverse=True)
    return merged_all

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
    ("爱范儿 ifanr", "rss_paged", "cn_tech", "https://www.ifanr.com/feed"),
    ("雷峰网 Leiphone", "rss", "cn_tech", "https://www.leiphone.com/feed"),
    ("钛媒体 TMTPost", "rss", "cn_vc", "https://www.tmtpost.com/rss"),
    ("少数派 SSPai", "rss", "cn_tech", "https://sspai.com/feed"),
    ("投资界 AI", "pedaily_channel_paged", "cn_vc", "https://news.pedaily.cn/i-ai/"),
    ("投资界 硬科技", "pedaily_channel_paged", "cn_vc", "https://news.pedaily.cn/i-hardware/"),
    ("极客公园 API", "geekpark_json_paged", "cn_tech", "https://mainssl.geekpark.net/api/v2"),
]

BACKFILL_SOURCES = {
    "TechCrunch AI",
    "Crunchbase News",
    "The Robot Report",
    "YC Launches",
    "Show HN",
    "量子位 QbitAI",
    "投资界 Pedaily",
}
CN_BACKFILL_SOURCES = {
    "投资界 AI",
    "投资界 硬科技",
    "极客公园 API",
    "爱范儿 ifanr",
}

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
    parent_company TEXT DEFAULT '',
    products_json TEXT DEFAULT '[]',
    lead TEXT NOT NULL,
    open_question TEXT,
    is_baseline INTEGER DEFAULT 0,
    first_seen TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS project_redirects(
    old_id TEXT PRIMARY KEY,
    new_id TEXT NOT NULL,
    merged_at TEXT NOT NULL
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
CREATE TABLE IF NOT EXISTS digests(
    period_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    highlights_json TEXT NOT NULL,
    funding_summary TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    sections_json TEXT NOT NULL DEFAULT '{}',
    markdown TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(period_type, period_key)
);
CREATE TABLE IF NOT EXISTS memos(
    project_id TEXT PRIMARY KEY,
    markdown TEXT NOT NULL,
    updated_at TEXT NOT NULL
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
        if "parent_company" not in proj_cols:
            db.execute("ALTER TABLE projects ADD COLUMN parent_company TEXT DEFAULT ''")
        if "products_json" not in proj_cols:
            db.execute("ALTER TABLE projects ADD COLUMN products_json TEXT DEFAULT '[]'")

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

        digest_cols = {r[1] for r in db.execute("PRAGMA table_info(digests)").fetchall()}
        if "sections_json" not in digest_cols:
            db.execute("ALTER TABLE digests ADD COLUMN sections_json TEXT NOT NULL DEFAULT '{}'")


def fetch_url(url, max_time=35):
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


def parse_miracleplus_posts(raw_html, fallback_date=None):
    """Read project and founder updates from MiraclePlus's public Jike profile."""
    script = re.search(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', raw_html, re.S)
    if not script:
        raise ValueError("奇绩创坛主页缺少公开动态数据")
    posts = json.loads(script.group(1))["props"]["pageProps"]["posts"]
    items = []
    for post in posts:
        link = post.get("linkInfo") or {}
        title = " ".join((link.get("title") or "").split())
        url = link.get("linkUrl") or ""
        if not url.startswith("https://mp.weixin.qq.com/s"):
            continue
        if not re.search(r"项目名单|路演|产品日|创业日|Founder Story|创始人访谈|获[^，。]{0,20}融资|完成融资", title, re.I):
            continue
        items.append({
            "url": url,
            "title": title,
            "published": normalize_date(post.get("createdAt"), fallback_date),
            "summary": (post.get("content") or "").strip()[:600],
            "extra": {},
        })
    return items


def parse_geekpark_json(raw_json, fallback_date=None):
    """Parse GeekPark v2 homepage JSON API items."""
    data = json.loads(raw_json)
    posts = data.get("homepage_posts") or data.get("posts") or []
    out = []
    seen = set()
    for entry in posts:
        post = entry.get("post") if isinstance(entry, dict) and isinstance(entry.get("post"), dict) else entry
        if not isinstance(post, dict):
            continue
        pid = post.get("id")
        title = re.sub(r"\s+", " ", html.unescape(str(post.get("title") or ""))).strip()
        if not pid or not title:
            continue
        link = f"https://www.geekpark.net/news/{pid}"
        if link in seen:
            continue
        seen.add(link)
        pub_raw = post.get("published_at") or ""
        pub = pub_raw[:10] if re.match(r"\d{4}-\d{2}-\d{2}", pub_raw) else (fallback_date or today_str())
        summary = re.sub(r"\s+", " ", html.unescape(str(post.get("abstract") or ""))).strip()[:900]
        out.append({"title": title, "url": link, "published": pub, "summary": summary, "extra": {"tags": post.get("tags") or []}})
    return out


def parse_source_payload(kind, raw_text, fallback_date=None):
    """Dispatch fetched source payload to the appropriate parser."""
    if kind in ("rss", "rss_paged", "atom"):
        return parse_rss_or_atom(raw_text, fallback_date)
    if kind in ("yc_json", "yc_json_paged"):
        return parse_yc_launches(raw_text, fallback_date)
    if kind in ("hn_json", "hn_json_paged"):
        return parse_show_hn(raw_text, fallback_date)
    if kind in ("pedaily_html", "pedaily_paged", "pedaily_channel_paged"):
        return parse_pedaily_html(raw_text, fallback_date)
    if kind == "geekpark_json_paged":
        return parse_geekpark_json(raw_text, fallback_date)
    if kind == "chinaventure_html":
        return parse_chinaventure_html(raw_text, fallback_date)
    if kind == "miracleplus_posts":
        return parse_miracleplus_posts(raw_text, fallback_date)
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


def _month_unix_slices(since_date, end_date):
    """Split [since_date, end_date] into UTC monthly (start_ts, end_ts, label) slices."""
    start_dt = datetime.strptime(since_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
    slices = []
    cur = start_dt
    while cur < end_dt:
        if cur.month == 12:
            nxt = cur.replace(year=cur.year + 1, month=1, day=1)
        else:
            nxt = cur.replace(month=cur.month + 1, day=1)
        slice_end = min(nxt, end_dt)
        slices.append((int(cur.timestamp()), int(slice_end.timestamp()), cur.strftime("%Y-%m")))
        cur = slice_end
    return slices


def _iter_backfill_urls(kind, base_url, since_date, end_date, max_pages=200, min_hn_points=30):
    """Yield (page_label, url) pairs for historical backfill up to max_pages."""
    if kind == "rss_paged":
        yield ("p1", base_url)
        sep = "&" if "?" in base_url else "?"
        for p in range(2, max_pages + 1):
            yield (f"p{p}", f"{base_url}{sep}paged={p}")
    elif kind == "yc_json_paged":
        sep = "&" if "?" in base_url else "?"
        for p in range(max_pages):
            yield (f"p{p}", f"{base_url}{sep}page={p}")
    elif kind == "pedaily_paged":
        # Use PE/VC investment channel for dense historical funding coverage (~14 pages/year)
        pe_base = "https://pe.pedaily.cn"
        for p in range(1, max_pages + 1):
            yield (f"p{p}", f"{pe_base}/{p}/")
    elif kind == "pedaily_channel_paged":
        root_u = base_url.rstrip("/")
        for p in range(1, max_pages + 1):
            yield (f"p{p}", f"{root_u}/{p}/")
    elif kind == "geekpark_json_paged":
        sep = "&" if "?" in base_url else "?"
        for p in range(1, max_pages + 1):
            yield (f"p{p}", f"{base_url}{sep}page={p}")
    elif kind == "hn_json_paged":
        for start_ts, end_ts, m_label in _month_unix_slices(since_date, end_date):
            for p in range(20):
                url = (
                    "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn"
                    f"&numericFilters=points%3E{int(min_hn_points)},created_at_i%3E={start_ts},created_at_i%3C{end_ts}"
                    f"&hitsPerPage=50&page={p}"
                )
                yield (f"{m_label}#p{p}", url)
    else:
        yield ("p1", base_url)


def collect(
    db,
    source_filter=None,
    pages=1,
    since=None,
    max_pages=200,
    backfill_only=False,
    cn_backfill_only=False,
    exclude_sources=None,
    min_hn_points=30,
):
    """Fetch all configured + local sources, upsert raw_items, and log runs.

    When `since` (YYYY-MM-DD) is set, paginates backwards until items are older than `since`
    (with monthly slicing for Show HN and PE/VC channel pagination for Pedaily).
    """
    ts = now_iso()
    today = today_str()
    has_failure = False
    excluded = {s.strip() for s in (exclude_sources or []) if s and s.strip()}

    for name, kind, group, url in get_all_sources():
        if source_filter and name != source_filter:
            continue
        if name in excluded:
            continue
        if since and cn_backfill_only and not source_filter and name not in CN_BACKFILL_SOURCES:
            continue
        if since and backfill_only and not source_filter and name not in BACKFILL_SOURCES:
            continue

        found = added = 0
        status = "成功"
        msg = ""
        seen_urls = set()

        if since:
            try:
                if kind == "hn_json_paged":
                    for start_ts, end_ts, m_label in _month_unix_slices(since, today):
                        for p in range(20):
                            page_url = (
                                "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn"
                                f"&numericFilters=points%3E{int(min_hn_points)},created_at_i%3E={start_ts},created_at_i%3C{end_ts}"
                                f"&hitsPerPage=50&page={p}"
                            )
                            raw_text = fetch_url(page_url)
                            items = parse_source_payload(kind, raw_text, fallback_date=today)
                            if not items:
                                break
                            new_on_page = 0
                            with db:
                                for item in items:
                                    pub = item.get("published") or ""
                                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub) and pub < since:
                                        continue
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
                                            item["url"], name, group, item["title"], pub,
                                            ts, item.get("summary", ""), dump_json(item.get("extra", {})),
                                            hashlib.sha256((item["title"] + item.get("summary", "")).encode()).hexdigest()[:16],
                                        ),
                                    )
                                    added += cur.rowcount
                            if len(items) < 50 or new_on_page == 0:
                                break
                            time.sleep(0.25)
                else:
                    pages_fetched = 0
                    for idx, (label, page_url) in enumerate(
                        _iter_backfill_urls(kind, url, since, today, max_pages=max_pages, min_hn_points=min_hn_points)
                    ):
                        if idx > 0:
                            time.sleep(0.35)
                        try:
                            raw_text = fetch_url(page_url)
                            items = parse_source_payload(kind, raw_text, fallback_date=today)
                        except Exception as exc:
                            if idx == 0:
                                raise
                            msg = f"第{idx+1}页({label})停止: {str(exc)[:120]}"
                            break
                        if not items:
                            if idx == 0 and kind != "miracleplus_posts":
                                raise ValueError("解析结果为空，需检查信源格式")
                            break
                        pages_fetched += 1
                        valid_dates = [
                            item["published"]
                            for item in items
                            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", item.get("published") or "")
                        ]
                        oldest_on_page = min(valid_dates) if valid_dates else ""
                        new_on_page = 0
                        with db:
                            for item in items:
                                pub = item.get("published") or ""
                                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub) and pub < since:
                                    continue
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
                                        item["url"], name, group, item["title"], pub,
                                        ts, item.get("summary", ""), dump_json(item.get("extra", {})),
                                        hashlib.sha256((item["title"] + item.get("summary", "")).encode()).hexdigest()[:16],
                                    ),
                                )
                                added += cur.rowcount
                        if pages_fetched % 15 == 0:
                            print(dump_json({"source": name, "page": label, "oldest": oldest_on_page, "found": found, "added": added}), flush=True)
                        if oldest_on_page and oldest_on_page < since:
                            msg = f"已回溯至 {oldest_on_page}（共 {pages_fetched} 页）"
                            break
                        if new_on_page == 0:
                            msg = f"第{idx+1}页无新条目停止"
                            break
            except Exception as exc:
                status = "失败"
                msg = str(exc)[:300]
                has_failure = True
        else:
            page_urls = build_page_urls(kind, url, pages)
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
                        if idx == 0 and kind != "miracleplus_posts":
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
        print(dump_json({"source": name, "status": status, "found": found, "added": added, "error": msg}), flush=True)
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


def load_dotenv(path=ENV_FILE):
    """Load simple KEY=VALUE lines from .env without overriding existing environment variables."""
    p = Path(path)
    if not p.exists():
        return
    for raw_line in p.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and ((v[0] == v[-1] == '"') or (v[0] == v[-1] == "'")):
            v = v[1:-1]
        if k:
            os.environ.setdefault(k, v)


_LLM_FALLBACK_LOCK = threading.Lock()
_EXHAUSTED_PROVIDERS = set()
_QUOTA_ERROR_MARKERS = (
    "rate_limit",
    "rate limit",
    "quota",
    "insufficient",
    "balance",
    "limit_exceeded",
    "limit exceeded",
    "usage limit",
    "billing",
    "429",
    "402",
    "overloaded",
    "credit",
    "exhausted",
)


def _normalize_provider_name(name):
    n = (name or "").strip().lower()
    return "anthropic" if n == "kimi" else n


def _is_quota_or_rate_error(exc):
    msg = str(exc).lower()
    return any(m in msg for m in _QUOTA_ERROR_MARKERS)


def resolve_llm_chain(stage="enrich"):
    """Return ordered list of LLM provider configs (supports comma-separated fallback, e.g. 'kimi,deepseek')."""
    pref = (os.environ.get("ATLAS_LLM_PROVIDER") or "auto").strip().lower()
    if "," in pref:
        chain = []
        for part in pref.split(","):
            p = _normalize_provider_name(part)
            if not p:
                continue
            try:
                chain.append(resolve_llm_config(stage, provider_override=p))
            except RuntimeError:
                continue
        if not chain:
            raise RuntimeError(f"ATLAS_LLM_PROVIDER={pref} 中没有可用的 API Key")
        return chain
    return [resolve_llm_config(stage)]


def resolve_llm_config(stage="enrich", provider_override=None):
    """Resolve LLM API protocol, endpoint, key, and model (DeepSeek-first in auto mode)."""
    pref = _normalize_provider_name(provider_override or os.environ.get("ATLAS_LLM_PROVIDER") or "auto")
    if "," in pref:
        pref = _normalize_provider_name(pref.split(",", 1)[0])
    ds_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    oa_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    an_key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()

    if pref == "auto":
        if ds_key:
            provider = "deepseek"
        elif oa_key:
            provider = "openai"
        elif an_key:
            provider = "anthropic"
        else:
            raise RuntimeError("缺少 DEEPSEEK_API_KEY、OPENAI_API_KEY 或 ANTHROPIC_API_KEY")
    else:
        provider = pref

    stage_key = f"ATLAS_{(stage or 'llm').strip().upper()}_MODEL"
    override_model = (os.environ.get(stage_key) or os.environ.get("ATLAS_LLM_MODEL") or "").strip()

    if provider == "deepseek":
        if not ds_key:
            raise RuntimeError("缺少 DEEPSEEK_API_KEY 环境变量")
        base = (os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip().rstrip("/")
        endpoint = base if base.endswith("/chat/completions") else (base + "/chat/completions")
        ds_model = (os.environ.get("ATLAS_DEEPSEEK_MODEL") or "").strip()
        if not ds_model:
            ds_model = override_model if (override_model and "kimi" not in override_model.lower()) else "deepseek-flash"
        return {
            "protocol": "openai",
            "provider": "deepseek",
            "endpoint": endpoint,
            "api_key": ds_key,
            "model": ds_model,
        }
    if provider == "openai":
        if not oa_key:
            raise RuntimeError("缺少 OPENAI_API_KEY 环境变量")
        base = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/")
        endpoint = base if base.endswith("/chat/completions") else (base + "/chat/completions")
        return {
            "protocol": "openai",
            "provider": "openai",
            "endpoint": endpoint,
            "api_key": oa_key,
            "model": override_model or "gpt-4o-mini",
        }
    if provider == "anthropic":
        base = (os.environ.get("ANTHROPIC_BASE_URL") or "").strip().rstrip("/")
        if not base or not an_key:
            raise RuntimeError("缺少 ANTHROPIC_BASE_URL 或 ANTHROPIC_API_KEY 环境变量")
        endpoint = base + ("/messages" if base.endswith("/v1") else "/v1/messages")
        an_model = (os.environ.get("ATLAS_ANTHROPIC_MODEL") or "").strip()
        if not an_model:
            an_model = override_model if (override_model and not override_model.lower().startswith("deepseek")) else "kimi-for-coding"
        return {
            "protocol": "anthropic",
            "provider": "anthropic",
            "endpoint": endpoint,
            "api_key": an_key,
            "model": an_model,
        }
    if provider == "codex":
        codex_bin = (os.environ.get("CODEX_BIN") or "codex").strip()
        codex_model = (os.environ.get("ATLAS_CODEX_MODEL") or "").strip()
        return {
            "protocol": "codex_cli",
            "provider": "codex",
            "endpoint": codex_bin,
            "api_key": "",
            "model": codex_model or "codex-default",
        }
    raise ValueError(f"不支持的 LLM 提供商: {provider}")


def _call_llm_codex(cfg, stage, system_prompt, user_prompt, items_count=1):
    """Execute non-interactive `codex exec` using local ChatGPT/Codex quota (read-only ephemeral)."""
    import tempfile
    codex_bin = cfg["endpoint"]
    model = cfg["model"]
    combined_prompt = (
        f"[SYSTEM INSTRUCTIONS]\n{system_prompt}\n\n"
        f"[USER INPUT]\n{user_prompt}\n\n"
        "IMPORTANT: Do NOT run shell commands or inspect files. Output ONLY the valid JSON requested above."
    )
    t0 = time.monotonic()
    with tempfile.NamedTemporaryFile(prefix="atlas_codex_", suffix=".txt", delete=False) as tf:
        out_path = Path(tf.name)
    try:
        cmd = [codex_bin, "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "-o", str(out_path)]
        if model and model != "codex-default":
            cmd.extend(["-m", model])
        cmd.append("-")
        proc = subprocess.run(
            cmd,
            input=combined_prompt.encode("utf-8"),
            capture_output=True,
            timeout=240,
            check=False,
        )
        text = out_path.read_text(encoding="utf-8", errors="replace").strip() if out_path.exists() else ""
        if proc.returncode != 0 or not text:
            err_msg = (proc.stderr.decode("utf-8", "replace") or proc.stdout.decode("utf-8", "replace")).strip()
            raise RuntimeError(err_msg[-300:] or f"codex exec exit {proc.returncode}")
        parsed = parse_json_response(text)
        return parsed, {
            "time": now_iso(), "stage": stage, "model": model, "items_count": items_count,
            "input_tokens": 0, "output_tokens": 0,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "status": "成功", "message": "",
        }
    except Exception as exc:
        meta = {
            "time": now_iso(), "stage": stage, "model": model, "items_count": items_count,
            "input_tokens": 0, "output_tokens": 0,
            "duration_ms": int((time.monotonic() - t0) * 1000),
            "status": "失败", "message": str(exc)[:300],
        }
        exc.llm_meta = meta
        raise
    finally:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass


def _call_llm_http_single(cfg, stage, system_prompt, user_prompt, items_count=1, max_tokens=4096):
    """Execute a single LLM HTTP request against one resolved provider config."""
    if cfg["protocol"] == "codex_cli":
        return _call_llm_codex(cfg, stage, system_prompt, user_prompt, items_count=items_count)
    model = cfg["model"]
    endpoint = cfg["endpoint"]
    key = cfg["api_key"]
    protocol = cfg["protocol"]

    if protocol == "openai":
        headers = ["-H", "content-type: application/json", "-H", f"Authorization: Bearer {key}"]
        req_body = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if stage in ("digest", "memo", "enrich"):
            req_body["response_format"] = {"type": "json_object"}
        payload = json.dumps(req_body, ensure_ascii=False)
    else:
        headers = [
            "-H", "content-type: application/json",
            "-H", f"x-api-key: {key}",
            "-H", "anthropic-version: 2023-06-01",
        ]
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
                ["curl", "-sS", "--max-time", "180", "-X", "POST", endpoint, *headers, "-d", "@-"],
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
        if protocol == "openai":
            in_tok = int(usage.get("prompt_tokens") or 0)
            out_tok = int(usage.get("completion_tokens") or 0)
            choices = resp.get("choices") or []
            msg = choices[0].get("message") if choices else {}
            text = ((msg or {}).get("content") or "").strip()
        else:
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


def _call_llm_http(stage, system_prompt, user_prompt, items_count=1, max_tokens=4096):
    """Execute LLM HTTP request with optional comma-separated provider fallback (e.g. kimi,deepseek)."""
    chain = resolve_llm_chain(stage)
    if len(chain) == 1:
        return _call_llm_http_single(chain[0], stage, system_prompt, user_prompt, items_count=items_count, max_tokens=max_tokens)

    with _LLM_FALLBACK_LOCK:
        active = [c for c in chain if c["provider"] not in _EXHAUSTED_PROVIDERS]
    if not active:
        active = [chain[-1]]

    last_exc = None
    for idx, cfg in enumerate(active):
        try:
            return _call_llm_http_single(cfg, stage, system_prompt, user_prompt, items_count=items_count, max_tokens=max_tokens)
        except Exception as exc:
            last_exc = exc
            has_next = (idx + 1) < len(active)
            if has_next and _is_quota_or_rate_error(exc):
                with _LLM_FALLBACK_LOCK:
                    _EXHAUSTED_PROVIDERS.add(cfg["provider"])
                print(dump_json({"llm_fallback": f"{cfg['provider']} 额度/限流触发，自动切换至 {active[idx + 1]['provider']}"}), flush=True)
                continue
            if has_next:
                continue
            raise
    raise last_exc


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
3. 上述方向的一级市场股权融资（含种子轮、A轮及作市场资金动向参考的成长/成熟轮）与创始人创业动向；
4. **前沿实验室重大旗舰模型正式发布**：一线模型实验室（OpenAI / Anthropic / Google DeepMind / DeepSeek / 月之暗面 Kimi / MiniMax / 智谱 GLM / 阿里通义 Qwen / 字节豆包 Seed / 腾讯混元 / xAI Grok / Mistral / Meta Llama / 阶跃星辰等）正式发布的新一代旗舰基座模型或重大开源模型（归入 `AI 应用`，供跟踪底层能力拐点）。

必须淘汰（keep=false）的噪音：
- 宏观政策文件、政府规划、产业基金/子基金设立公示；
- IPO、二级市场股价、富豪榜、纯财报新闻、大会泛泛观点或综述；
- 与具体 AI 硬件或应用无关的纯底层算力芯片/数据中心基建，以及无正式发布事件的纯跑分榜单、零散实测水文、未证实传闻；
- 无产品化或可复用项目价值的周末 DIY 娱乐小玩具。

注意同时准确标注主体类型 `entity_type_hint`：`创业团队` / `大厂新品` / `开源项目`。

只输出合法 JSON 数组，不要额外说明。每个元素字段：
{"url": "...", "keep": true/false, "domain": "AI 硬件"|"AI 应用"|"", "entity_type_hint": "创业团队"|"大厂新品"|"开源项目", "signal_type": "产品发布"|"开源硬件与社区"|"创始人动向"|"融资动态"|"", "has_funding": true/false, "market": "中国"|"美国"|"海外其他", "priority": "high"|"medium"|"low", "project_name_hint": "简短项目名", "reason": "一句话说明理由"}"""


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
            elif "mp.weixin.qq.com" in u:
                parts.append("[微信原文页需在浏览器中打开，当前仅基于标题与摘要提炼]")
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
4. **受控枚举与实体归属**：
   - `entity_type` 必须严格从以下三选一：`"创业团队"` | `"大厂新品"` | `"开源项目"`
   - **避免按版本号分裂**：若报道的是专注型 AI 公司/创业团队（如月之暗面 Kimi、MiniMax、宇树科技、智元机器人、DeepSeek、智谱 AI、OpenAI、Anthropic 等）的新模型、新版本或新功能，`project_name` 必须填写**公司主体名**（如 `"月之暗面 (Kimi)"`、`"MiniMax"`、`"宇树科技"`），把具体产品/版本号填入 `product_name`（如 `"Kimi K2.6"`、`"Kimi 浏览器扩展"`），不要把版本号建为独立公司；
   - 若为超大型综合巨头（Google / Apple / Meta / 字节跳动 / 阿里巴巴 / 腾讯 / 华为 / 小鹏 / 特斯拉）的跨赛道独立产品线（如 `豆包手机`、`即梦 AI`、`千问 AI 眼镜`、`Tesla Robotaxi`），`project_name` 填该产品线名（去掉小版本号），`parent_company` 填母公司名（如 `"字节跳动"`），`entity_type` 填 `"大厂新品"`；第三方独立开发者围绕大厂生态做的工具（如 `Claude Reflect`）不得归入大厂。
   - 若为 YC Launches 产品发布帖、仅标注了 YC 批次（如 YC S26/F26）而未明确披露具体融资轮次与融资金额，`funding` 必须填 `null`（不要把孵化器批次当成融资事件）。
   - `sub_sector` 必须严格从以下 8 项中选一项：
     AI 硬件：`具身与机器人` / `穿戴与随身硬件` / `世界模型与物理AI` / `端侧与智能设备`
     AI 应用：`企业工作流Agent` / `垂直行业应用` / `Agent安全与配套` / `消费与内容应用`
5. **禁止编造**：`canonical_url` 仅填写原文明确提及的公司**独立官网或 GitHub 仓库**（严禁填写 TechCrunch/Tech.eu/Product Hunt/YC/HN/投中网/微信/推特等媒体或社区帖子链接），没有则留空 `""`；未提及金额填 `"未披露"`。若只有标题可用（正文不可读）且标题未明确指出具体公司或产品名（例如仅写“某触觉手套公司”“这家机器人企业”等匿名表述），或读完发现非目标项目，将 `skip_after_reading` 设为 `true`，并在 `skip_reason` 写明“标题未具名且正文不可读”或具体原因，严禁自造占位名称。

只输出单个合法 JSON 对象：
{
  "skip_after_reading": false,
  "skip_reason": "",
  "project_name": "规范公司主体名（或大厂跨赛道产品线名）",
  "parent_company": "若为大厂新品则填母公司名如 字节跳动/Google，否则留空",
  "product_name": "若本次报道涉及具体子产品或版本号如 Kimi K2.6 则填，否则留空",
  "aliases": ["中英文别名"],
  "canonical_url": "",
  "domain": "AI 硬件" 或 "AI 应用",
  "sub_sector": "8项受控枚举之一",
  "entity_type": "创业团队" 或 "大厂新品" 或 "开源项目",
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


def _classify_early_round(round_str):
    """Return True if a funding round string represents an early-stage round (Seed/Angel through Series A)."""
    r = (round_str or "").strip().lower()
    if not r or r in ("未披露", "未知", "n/a", "轮次未披露", "新一轮"):
        return False
    early_tokens = ("种子", "天使", "pre-seed", "seed", "angel", "pre-a", "pre a", "a轮", "a+轮", "a++", "series a", "首轮", "早期")
    late_tokens = ("b轮", "b+", "series b", "c轮", "series c", "d轮", "series d", "e轮", "series e", "f轮", "ipo", "上市", "并购", "被收购", "战略", "growth", "mezzanine")
    if any(t in r for t in late_tokens):
        return False
    return any(t in r for t in early_tokens)


def classify_investor_type(name):
    """Classify a canonical investor name into CVC/大厂战投, 国资与引导基金, or VC/财务机构."""
    n = (name or "").strip()
    low = n.lower()
    cvc_exact = {
        "nvidia", "amd", "google", "gv", "capitalg", "microsoft", "m12", "amazon", "samsung", "qualcomm",
        "salesforce ventures", "accenture ventures", "okta ventures", "twilio ventures", "lockheed martin ventures",
        "openai", "anthropic", "meta", "intel capital", "dell technologies capital", "softbank",
        "腾讯", "阿里巴巴", "阿里云", "蚂蚁集团", "字节跳动", "美团", "美团龙珠", "小米战投", "联想创投",
        "蔚来资本", "百度", "bv百度风投", "宁德时代", "商汤国香资本", "商汤", "复星锐正", "华为", "哈勃投资",
        "比亚迪", "上汽", "广汽", "北汽", "吉利", "京东", "顺丰", "科大讯飞", "360", "tcl", "日立集团", "日立创投",
    }
    if low in cvc_exact or any(k in n for k in ("战投", "产投", "集团旗下", "产业投资", "创投中心")):
        if not any(g in n for g in ("国投", "国资", "引导基金", "母基金", "科学城", "亦庄", "南山战新", "深创投", "苏创投", "锡创投", "浦东创投", "上海国投", "上海科创", "上海未来", "北京", "安徽", "重庆", "中关村", "国科", "中科创星", "建发", "国寿", "厦门国贸", "梁溪")):
            return "CVC / 大厂战投"
    gov_keywords = (
        "国投", "国资", "引导基金", "母基金", "科学城", "亦庄", "南山战新", "深创投", "苏创投", "锡创投",
        "浦东创投", "上海国投", "上海科创", "上海未来", "上海半导体", "北京市人工智能", "国家人工智能",
        "中关村", "国科投资", "中科创星", "建发新兴", "国寿长三角", "厦门国贸", "梁溪", "元禾", "毅达",
        "光谷", "杭州科创", "安徽省投资", "重庆产业", "央视融媒体", "temasek", "gic", "mgx", "mubadala", "cppib",
    )
    if any(k in low for k in gov_keywords):
        return "国资与引导基金"
    return "VC / 财务机构"


def merge_project_into(db, source_id, target_id, product_label=None, parent_company=None):
    """Safely merge source_id project into target_id, preserving redirects, signals, aliases, products, and feedback."""
    if not source_id or not target_id or source_id == target_id:
        return False
    src = db.execute(
        """SELECT id, name, aliases_json, canonical_url, domain, sub_sector, market,
                  one_liner, entity_type, parent_company, products_json, lead, open_question, first_seen, updated_at
           FROM projects WHERE id=?""",
        (source_id,),
    ).fetchone()
    tgt = db.execute(
        """SELECT id, name, aliases_json, canonical_url, domain, sub_sector, market,
                  one_liner, entity_type, parent_company, products_json, lead, open_question, first_seen, updated_at
           FROM projects WHERE id=?""",
        (target_id,),
    ).fetchone()
    if not src or not tgt:
        return False

    src_name = src[1]
    tgt_name = tgt[1]
    src_aliases = json.loads(src[2] or "[]")
    tgt_aliases = json.loads(tgt[2] or "[]")
    merged_aliases = [
        a for a in dict.fromkeys([*tgt_aliases, src_name, *src_aliases])
        if a and a.lower() != tgt_name.lower()
    ]
    src_prods = json.loads(src[10] or "[]")
    tgt_prods = json.loads(tgt[10] or "[]")
    extra_prod = [product_label.strip()] if (product_label and product_label.strip()) else []
    if not extra_prod and src_name.lower() != tgt_name.lower():
        extra_prod = [src_name]
    merged_prods = [
        p for p in dict.fromkeys([*tgt_prods, *extra_prod, *src_prods])
        if p and p.lower() != tgt_name.lower()
    ]
    merged_canon = tgt[3] or src[3] or ""
    merged_parent = parent_company if parent_company is not None else (tgt[9] or src[9] or "")
    merged_first = min(tgt[13], src[13]) if (tgt[13] and src[13]) else (tgt[13] or src[13])
    merged_upd = max(tgt[14], src[14]) if (tgt[14] and src[14]) else (tgt[14] or src[14])
    ts = now_iso()

    with db:
        # Move signals cleanly (skip duplicates by raw_url)
        for srow in db.execute(
            """SELECT raw_url, source, signal_date, signal_type, summary, evidence_url, evidence_label, funding_json, created_at
               FROM signals WHERE project_id=?""",
            (source_id,),
        ).fetchall():
            db.execute(
                """INSERT OR IGNORE INTO signals
                   (project_id, raw_url, source, signal_date, signal_type, summary, evidence_url, evidence_label, funding_json, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (target_id, *srow),
            )
        db.execute("DELETE FROM signals WHERE project_id=?", (source_id,))

        # Merge feedback if present
        s_fb = db.execute("SELECT watched, is_read, relevance, card_issue, note, updated_at FROM feedback WHERE project_id=?", (source_id,)).fetchone()
        if s_fb:
            t_fb = db.execute("SELECT watched, is_read, relevance, card_issue, note, updated_at FROM feedback WHERE project_id=?", (target_id,)).fetchone()
            if not t_fb:
                db.execute("UPDATE feedback SET project_id=? WHERE project_id=?", (target_id, source_id))
            else:
                w = max(int(t_fb[0] or 0), int(s_fb[0] or 0))
                r = max(int(t_fb[1] or 0), int(s_fb[1] or 0))
                rel = t_fb[2] or s_fb[2] or ""
                ci = max(int(t_fb[3] or 0), int(s_fb[3] or 0))
                note = t_fb[4] if (t_fb[4] and t_fb[4].strip()) else (s_fb[4] or "")
                db.execute(
                    "UPDATE feedback SET watched=?, is_read=?, relevance=?, card_issue=?, note=?, updated_at=? WHERE project_id=?",
                    (w, r, rel, ci, note, max(t_fb[5], s_fb[5]), target_id),
                )
                db.execute("DELETE FROM feedback WHERE project_id=?", (source_id,))

        # Merge memos if target lacks one
        s_memo = db.execute("SELECT markdown, updated_at FROM memos WHERE project_id=?", (source_id,)).fetchone()
        if s_memo:
            t_memo = db.execute("SELECT 1 FROM memos WHERE project_id=?", (target_id,)).fetchone()
            if not t_memo:
                db.execute("UPDATE memos SET project_id=? WHERE project_id=?", (target_id, source_id))
            else:
                db.execute("DELETE FROM memos WHERE project_id=?", (source_id,))

        # Update target project metadata
        db.execute(
            """UPDATE projects
               SET aliases_json=?, canonical_url=?, parent_company=?, products_json=?, first_seen=?, updated_at=?
               WHERE id=?""",
            (dump_json(merged_aliases), merged_canon, merged_parent, dump_json(merged_prods), merged_first, merged_upd, target_id),
        )

        # Record redirect and flatten any existing chains
        db.execute("UPDATE project_redirects SET new_id=?, merged_at=? WHERE new_id=?", (target_id, ts, source_id))
        db.execute(
            "INSERT OR REPLACE INTO project_redirects(old_id, new_id, merged_at) VALUES(?,?,?)",
            (source_id, target_id, ts),
        )
        db.execute("DELETE FROM projects WHERE id=?", (source_id,))
    return True


def upsert_enriched_project(db, raw_url, source, evidence_url, card):
    """Merge enriched card into existing non-baseline project or create a new project + signal."""
    ts = now_iso()
    name = (card.get("project_name") or "").strip()
    if not name:
        raise ValueError("缺少 project_name")
    parent_company = (card.get("parent_company") or "").strip()
    product_name = (card.get("product_name") or "").strip()
    aliases = [a.strip() for a in (card.get("aliases") or []) if isinstance(a, str) and a.strip()]
    if product_name and product_name.lower() != name.lower() and product_name not in aliases:
        aliases.append(product_name)
    canonical_url = (card.get("canonical_url") or "").strip()
    canon_key = normalize_canonical_key(canonical_url)
    if not canon_key or canonical_url == raw_url:
        canonical_url = ""
    candidate_names = {name.lower(), *(a.lower() for a in aliases)}

    existing = None
    for row in db.execute(
        """SELECT id, name, aliases_json, canonical_url, one_liner, lead, open_question, first_seen,
                  COALESCE(parent_company, ''), COALESCE(products_json, '[]'), updated_at,
                  domain, sub_sector, entity_type
           FROM projects WHERE is_baseline=0"""
    ).fetchall():
        (pid, pname, pali_json, pcanon, pone, plead, pq, pfirst, pparent, pprods_json, pupd,
         pdomain, psub, pentity) = row
        p_aliases = json.loads(pali_json or "[]")
        p_prods = json.loads(pprods_json or "[]")
        p_names = {pname.lower(), *(a.lower() for a in p_aliases)}
        p_key = normalize_canonical_key(pcanon)
        if (canon_key and p_key and canon_key == p_key) or (candidate_names & p_names):
            existing = {
                "id": pid, "name": pname, "aliases": p_aliases, "products": p_prods,
                "parent_company": pparent or "",
                "canonical_url": pcanon or canonical_url,
                "one_liner": pone or "", "lead": plead, "open_question": pq, "first_seen": pfirst,
                "updated_at": pupd or pfirst, "domain": pdomain, "sub_sector": psub, "entity_type": pentity,
                # Company-level aggregate (has sub-products) matched by a product/alias rather than by its own name:
                # keep the company profile instead of letting a single product card overwrite it.
                "keep_profile": bool(p_prods) and name.lower() != pname.lower(),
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
            extra_prods = [product_name] if product_name else []
            merged_prods = [p for p in dict.fromkeys([*existing["products"], *extra_prods]) if p and p.lower() != existing["name"].lower()]
            merged_parent = existing["parent_company"] or parent_company
            first_seen = min(existing["first_seen"], sig_date)
            updated_at = max(existing["updated_at"] or sig_date, sig_date)
            if existing["keep_profile"]:
                domain = existing["domain"] or domain
                sub_sector = existing["sub_sector"] or sub_sector
                entity_type = existing["entity_type"] or entity_type
                one_liner, lead, open_q = existing["one_liner"], existing["lead"], existing["open_question"]
            db.execute(
                """UPDATE projects
                   SET aliases_json=?, canonical_url=?, domain=?, sub_sector=?, entity_type=?,
                       parent_company=?, products_json=?,
                       one_liner=?, lead=?, open_question=?, first_seen=?, updated_at=?
                   WHERE id=?""",
                (
                    dump_json(merged_aliases), existing["canonical_url"], domain, sub_sector, entity_type,
                    merged_parent, dump_json(merged_prods),
                    one_liner or existing["one_liner"], lead if lead else existing["lead"],
                    open_q or existing["open_question"], first_seen,
                    updated_at, pid,
                ),
            )
        else:
            pid = _slug_id(name, canon_key)
            dedup_aliases = [a for a in dict.fromkeys(aliases) if a.lower() != name.lower()]
            init_prods = [product_name] if (product_name and product_name.lower() != name.lower()) else []
            db.execute(
                """INSERT INTO projects
                   (id, name, aliases_json, canonical_url, domain, sub_sector, market, one_liner, entity_type, parent_company, products_json, lead, open_question, is_baseline, first_seen, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)""",
                (
                    pid, name, dump_json(dedup_aliases), canonical_url, domain, sub_sector,
                    market, one_liner, entity_type, parent_company, dump_json(init_prods),
                    lead, open_q, sig_date, sig_date,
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
    """Select candidates balanced across AI 硬件/AI 应用, week buckets, and sources, favoring startups."""
    rows = db.execute(
        """SELECT r.url, r.source, r.title, r.published, r.summary, r.extra_json, r.triage_json
           FROM raw_items r
           WHERE r.triage_status='keep'
             AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.raw_url = r.url)"""
    ).fetchall()

    def _bucket(domain):
        by_week_source = defaultdict(list)
        for url, source, title, pub, summary, extra_s, triage_s in rows:
            triage = json.loads(triage_s or "{}")
            dom = triage.get("domain") or "AI 应用"
            if dom != domain:
                continue
            extra = json.loads(extra_s or "{}")
            ent = triage.get("entity_type_hint") or "创业团队"
            ent_rank = 0 if ent == "创业团队" else (1 if ent in ("开源项目", "个人开源") else 2)
            prio = PRIORITY_RANK.get(triage.get("priority", "low"), 2)
            wk = _week_bucket(pub)
            by_week_source[(wk, source)].append({
                "url": url, "source": source, "title": title, "published": pub or "",
                "summary": summary or "", "extra": extra, "triage": triage, "domain": dom,
                "week": wk,
                "sort_key": (ent_rank, prio, -(int(pub.replace("-", "")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub or "") else 0)),
            })
        # Group by week descending, then interleave across weeks & sources
        weeks_desc = sorted({wk for wk, _ in by_week_source.keys()}, reverse=True)
        week_queues = []
        for wk in weeks_desc:
            src_queues = [sorted(by_week_source[(w, s)], key=lambda x: x["sort_key"])
                          for w, s in sorted(by_week_source.keys()) if w == wk]
            wk_items = []
            while any(src_queues):
                for sq in src_queues:
                    if sq:
                        wk_items.append(sq.pop(0))
            if wk_items:
                week_queues.append(wk_items)
        interleaved = []
        while any(week_queues):
            for wq in week_queues:
                if wq:
                    interleaved.append(wq.pop(0))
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

            if isinstance(card, list) and card and isinstance(card[0], dict):
                card = card[0]
            if not isinstance(card, dict):
                print(dump_json({"url": item["url"], "error": f"模型返回非对象结构: {type(card).__name__}"}))
                continue

            try:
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
            except Exception as exc:
                print(dump_json({"url": item["url"], "error": f"入库失败: {str(exc)[:200]}"}))
                continue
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


DIGEST_SYSTEM = """你是早期科技投资团队的研究主编，请把本期统计好的项目与融资样本写成一段克制、准确、无废话的中文简报导语。
严格遵守：
1. 只基于输入给出的统计和项目事实，禁止编造任何未给出的数字、公司名或机构名。
2. 请使用输入中的 `period_label`（如“12月7日–12月13日”）来称呼时间范围，不要写“第50周”之类不直观的周次编号。
3. 输出单个合法 JSON 对象：{"summary": "2-3句（90-150字）本期重点观察，点出硬件/应用主线特征与资金流向重点"}"""

WEEKLY_DIGEST_SYSTEM = """你是早期硬科技与 AI 应用基金的研究主编，请站在投资合伙人周会视角撰写本周/本月的《投迹产业研究简报》，核心是以「产业主线、竞争格局分化、资金流向与大厂挤压/留白」为主体，公司仅作为印证主线的案例出现（绝对不要逐个复述公司名单）。
严格遵守：
1. 所有事实、数字、公司名和 `id` 必须严格源于输入材料中的 `companies` 与 `funding` 列表，严禁编造任何金额、轮次、投资方或不存在的 `id`。
2. 禁止在 `headline`、`summary`、`themes[].thesis` 中机械复述“本期共收录 X 家、硬件 Y 家、应用 Z 家”等总数流水账（这些数字已在顶部 KPI 卡片展示），请直接讲结构变化、技术/商业模式共性与赛道分化。
3. 使用输入中的 `period_label`（如“12月7日–12月13日”）来称呼时间范围，不要使用 ISO 周编号。
4. 按输入中的 `target_themes` 数量提炼跨公司主线：每条主线聚合 2–6 家最能印证该趋势的代表公司（`id` 与 `name` 原样取自输入，`role` 用 10–24 字说明它如何印证主线）。
5. 仅当输入 `companies` 中确实包含 `entity_type == "大厂新品"` 的项目时填写 `big_tech_moves`；若无大厂新品，则 `big_tech_moves` 返回 `{"summary": "", "companies": []}`。
6. 正文字符串内如需引号请使用中文引号 `“”` 或 `「」`（避免使用未转义英文双引号破坏 JSON），只输出单个合法 JSON 对象：
{
  "headline": "≤42字的一句话核心判断",
  "summary": "2-3句（90-160字）编辑部总评，讲结构变化、技术/商业共性与资金焦点",
  "themes": [
    {
      "title": "≤22字的主线标题（主题视角，不要只复述赛道名）",
      "domain": "AI 硬件 | AI 应用 | 跨赛道",
      "signal": "资金密集 | 密集发布 | 架构下沉 | 大厂切入 | 早期萌芽",
      "thesis": "2-3句（80-140字）跨公司洞察、分化点与中美/初创大厂对比",
      "companies": [
        {"id": "输入project_id", "name": "公司名", "role": "10-24字说明它如何印证该主线"}
      ]
    }
  ],
  "capital_takeaway": "2-3句（70-130字）资金流向与阶段/地域结构解读",
  "big_tech_moves": {
    "summary": "1-2句（50-100字）大厂动向及对初创的挤压或留白；若输入无大厂新品则空字符串",
    "companies": [{"id": "输入project_id", "name": "产品名", "role": "≤20字动向简述"}]
  },
  "watch_questions": ["2-3条下周具体投研/约聊研究问题（每条≤48字）"]
}"""

MEMO_SYSTEM = """你是服务早期投资团队的高级分析师，请为单个项目生成一份精炼的「1 页初筛备忘录」，帮助投资人决定是否约聊创始人。
严格遵守：
1. 所有事实必须源于输入材料；没有披露商业数据、定价或客户数时必须明确写“未披露/待核验”，严禁编造。
2. 只输出单个合法 JSON 对象：
{
  "thesis": "一句话投资假设（≤50字，为什么值得看）",
  "product_edge": "产品核心机制与相对现有方案的潜在差异（2-3句）",
  "commercial_status": "已知商业进展、付费/试点情况及最核心的证据缺口（2-3句）",
  "interview_questions": ["约聊创始人必问的5个具体、尖锐的问题（字符串数组）"]
}"""


def _period_key(date_str, ptype):
    d_str = (date_str or "")[:10]
    if ptype == "day":
        return d_str if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_str) else ""
    if ptype == "week":
        return _week_bucket(d_str) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_str) else ""
    if ptype == "month":
        return d_str[:7] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_str) else ""
    return ""


def _period_label(ptype, pkey):
    """Format period key into human-readable Chinese date range (no ISO week jargon)."""
    if ptype == "day" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", pkey or ""):
        d = date.fromisoformat(pkey)
        return f"{d.month}月{d.day}日"
    if ptype == "month" and re.fullmatch(r"\d{4}-\d{2}", pkey or ""):
        y, m = pkey.split("-")
        return f"{int(y)}年{int(m)}月"
    if ptype == "week":
        m = re.fullmatch(r"(\d{4})-W(\d{2})", pkey or "")
        if m:
            start = date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
            end = date.fromisocalendar(int(m.group(1)), int(m.group(2)), 7)
            if start.year == end.year:
                return f"{start.month}月{start.day}日–{end.month}月{end.day}日"
            return f"{start.year}年{start.month}月{start.day}日–{end.year}年{end.month}月{end.day}日"
    return pkey or ""


def _period_title(ptype, pkey):
    label = _period_label(ptype, pkey)
    if ptype == "day":
        return f"投迹日报 · {label}"
    if ptype == "week":
        return f"投迹周报 · {label}"
    return f"投迹月报 · {label}"


def _round_bucket(round_str):
    """Map heterogeneous funding round names into 4 clean stage buckets."""
    txt = (round_str or "").strip()
    if re.search(r"收购|并购|\bacq\b|m&a", txt, re.I):
        return "并购/未披露"
    if re.search(r"seed|天使|种子|pre-a|pre-seed|pre\s+a|天使\+|种子\+", txt, re.I):
        return "早期 (天使/种子/Pre-A)"
    if re.search(r"\bseries\s*[ab]\b|(?<![a-z])[ab][+＋12]?\s*轮|pre-b", txt, re.I):
        return "成长期 (A/B轮)"
    if re.search(r"\bseries\s*[c-z]\b|[cdefg][+＋]?\s*轮|战略|ipo|定增|债务", txt, re.I):
        return "中后期 (C轮+/战略)"
    return "并购/未披露"


def _build_fallback_sections(items, period_funding, metrics, ptype):
    """Build deterministic thematic digest sections when LLM synthesis is skipped or fails."""
    sector_rows = metrics.get("sector_breakdown") or []
    top_sec_names = [row["sub_sector"] for row in sector_rows[:2]]
    fund_sec_counts = Counter(e["sub_sector"] for e in period_funding).most_common(2)

    if top_sec_names and fund_sec_counts:
        headline = f"{'与'.join(top_sec_names)}供给活跃，资金聚焦{fund_sec_counts[0][0]}"
    elif top_sec_names:
        headline = f"本期活跃度集中于{'与'.join(top_sec_names)}"
    else:
        headline = "本期样本项目分布较分散，持续观察早期线索"

    by_sec = defaultdict(list)
    for p in items:
        by_sec[p["sub_sector"]].append(p)

    themes = []
    target_n = 4 if len(items) >= 15 else (3 if len(items) >= 6 else 2)
    for row in sector_rows[:target_n]:
        sec = row["sub_sector"]
        sec_items = sorted(
            by_sec.get(sec, []),
            key=lambda p: (
                0 if p["entity_type"] == "创业团队" else 1,
                0 if p.get("has_funding") else 1,
                -int(p.get("source_count") or 1),
                p.get("updated_at") or "",
            ),
        )
        if not sec_items:
            continue
        startups_n = row.get("startup_count", 0)
        fund_n = row.get("funding_count", 0)
        dom = row.get("domain") or sec_items[0].get("domain") or "跨赛道"
        signal = "资金密集" if fund_n >= 3 else ("大厂切入" if startups_n < len(sec_items) and (len(sec_items) - startups_n) >= 2 else ("密集发布" if len(sec_items) >= 4 else "早期萌芽"))
        mkts = Counter(p.get("market") for p in sec_items if p.get("market")).most_common(2)
        mkt_note = "、".join(f"{m}{c}家" for m, c in mkts)
        thesis = (
            f"{sec}方向在本期出现 {len(sec_items)} 个活跃样本（独立创业团队 {startups_n} 家"
            + (f"，含 {fund_n} 笔融资" if fund_n else "")
            + f"），地域集中在{mkt_note or '全球多地'}，代表产品切入{'硬件实体交付' if dom == 'AI 硬件' else '具体业务工作流'}。"
        )
        ev_companies = [
            {
                "id": p["id"],
                "name": p["name"],
                "role": (p.get("one_liner") or p.get("lead") or "")[:24],
            }
            for p in sec_items[:4]
        ]
        themes.append({
            "title": f"{sec}：{signal}",
            "domain": dom if dom in ("AI 硬件", "AI 应用", "跨赛道") else "跨赛道",
            "signal": signal,
            "thesis": thesis,
            "companies": ev_companies,
        })

    if period_funding:
        round_str = "、".join(f"{k} {v}笔" for k, v in (metrics.get("round_breakdown") or [])[:3])
        mkt_str = "、".join(f"{k} {v}家" for k, v in (metrics.get("market_breakdown") or [])[:3])
        inv_list = metrics.get("top_investors") or []
        inv_note = f"；活跃出现投资方包括{'、'.join(inv_list[:4])}" if inv_list else ""
        capital_takeaway = (
            f"样本内 {len(period_funding)} 笔融资按轮次分布为{round_str or '待披露'}，"
            f"本期观测项目地域覆盖{mkt_str or '多市场'}{inv_note}。"
        )
    else:
        mkt_str = "、".join(f"{k} {v}家" for k, v in (metrics.get("market_breakdown") or [])[:3])
        capital_takeaway = f"本期样本暂未观测到新增披露融资，项目地域覆盖{mkt_str or '多市场'}，以产品发布与社区线索为主。"

    big_tech_items = [p for p in items if p.get("entity_type") == "大厂新品"]
    if big_tech_items:
        bt_secs = "、".join(dict.fromkeys(p["sub_sector"] for p in big_tech_items[:3]))
        big_tech_moves = {
            "summary": f"本期共有 {len(big_tech_items)} 项大厂新品动向，集中在{bt_secs}，对独立创业团队的通用入口形成直接挤压。",
            "companies": [
                {"id": p["id"], "name": p["name"], "role": (p.get("one_liner") or p.get("sub_sector") or "")[:20]}
                for p in big_tech_items[:5]
            ],
        }
    else:
        big_tech_moves = {"summary": "", "companies": []}

    questions = []
    seen_q = set()
    for p in items:
        if p.get("entity_type") != "创业团队":
            continue
        q = (p.get("open_question") or "").strip()
        if q and q not in seen_q:
            seen_q.add(q)
            questions.append(f"{p['name']}：{q}"[:48])
        if len(questions) >= 3:
            break
    if not questions and top_sec_names:
        questions = [f"{top_sec_names[0]}方向本期新项目如何建立超越大厂入口的数据或供应链壁垒？"]

    return {
        "headline": headline[:45],
        "themes": themes,
        "capital_takeaway": capital_takeaway,
        "big_tech_moves": big_tech_moves,
        "watch_questions": questions,
    }


def _sanitize_digest_sections(raw_llm, items, period_funding, fallback):
    """Validate LLM-synthesized sections against actual period companies and fill missing slots safely."""
    if not isinstance(raw_llm, dict):
        return fallback

    by_id = {p["id"]: p for p in items}
    by_name = {p["name"].strip().lower(): p for p in items if p.get("name")}
    big_tech_ids = {p["id"] for p in items if p.get("entity_type") == "大厂新品"}

    def _resolve_companies(raw_list, limit=6, only_ids=None):
        resolved = []
        seen = set()
        if not isinstance(raw_list, list):
            return resolved
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            cid = str(entry.get("id") or "").strip()
            cname = str(entry.get("name") or "").strip()
            proj = by_id.get(cid) or by_name.get(cname.lower())
            if not proj:
                continue
            if only_ids is not None and proj["id"] not in only_ids:
                continue
            if proj["id"] in seen:
                continue
            seen.add(proj["id"])
            role = " ".join(str(entry.get("role") or "").split())[:36]
            if not role:
                role = (proj.get("one_liner") or proj.get("sub_sector") or "")[:24]
            resolved.append({
                "id": proj["id"],
                "name": proj["name"],
                "role": role,
                "has_funding": bool(proj.get("has_funding")),
                "sub_sector": proj.get("sub_sector") or "",
            })
            if len(resolved) >= limit:
                break
        return resolved

    valid_domains = {"AI 硬件", "AI 应用", "跨赛道"}
    valid_signals = {"资金密集", "密集发布", "架构下沉", "大厂切入", "早期萌芽"}

    clean_themes = []
    raw_themes = raw_llm.get("themes")
    if isinstance(raw_themes, list):
        for t in raw_themes[:5]:
            if not isinstance(t, dict):
                continue
            title = " ".join(str(t.get("title") or "").split())[:32]
            thesis = " ".join(str(t.get("thesis") or "").split())[:240]
            comps = _resolve_companies(t.get("companies"), limit=6)
            if not title or not thesis or not comps:
                continue
            dom = str(t.get("domain") or "").strip()
            if dom not in valid_domains:
                dom = "跨赛道"
            sig = str(t.get("signal") or "").strip()
            if sig not in valid_signals:
                sig = "密集发布"
            clean_themes.append({
                "title": title,
                "domain": dom,
                "signal": sig,
                "thesis": thesis,
                "companies": comps,
            })

    if not clean_themes:
        clean_themes = fallback.get("themes") or []

    headline = " ".join(str(raw_llm.get("headline") or "").split())[:55] or fallback.get("headline", "")
    capital_takeaway = " ".join(str(raw_llm.get("capital_takeaway") or "").split())[:240] or fallback.get("capital_takeaway", "")

    if not big_tech_ids:
        big_tech_moves = {"summary": "", "companies": []}
    else:
        raw_bt = raw_llm.get("big_tech_moves")
        if isinstance(raw_bt, dict):
            bt_sum = " ".join(str(raw_bt.get("summary") or "").split())[:200]
            bt_comps = _resolve_companies(raw_bt.get("companies"), limit=5, only_ids=big_tech_ids)
            if bt_sum and bt_comps:
                big_tech_moves = {"summary": bt_sum, "companies": bt_comps}
            else:
                big_tech_moves = fallback.get("big_tech_moves", {"summary": "", "companies": []})
        else:
            big_tech_moves = fallback.get("big_tech_moves", {"summary": "", "companies": []})

    raw_qs = raw_llm.get("watch_questions")
    watch_questions = []
    if isinstance(raw_qs, list):
        for q in raw_qs[:4]:
            qt = " ".join(str(q or "").split())[:72]
            if qt:
                watch_questions.append(qt)
    if not watch_questions:
        watch_questions = fallback.get("watch_questions") or []

    return {
        "headline": headline,
        "themes": clean_themes,
        "capital_takeaway": capital_takeaway,
        "big_tech_moves": big_tech_moves,
        "watch_questions": watch_questions,
    }


def generate_digests(db, period="all", use_llm=True, limit_periods=6, skip_existing=False, include_incomplete=False):
    """Build daily/weekly/monthly digests from projects and signals with graceful deterministic fallback."""
    payload = build_export_payload(db, mode="local")
    projects = payload["projects"]
    period_types = ["day", "week", "month"] if period == "all" else [period]
    ts = now_iso()
    cur_month = today_str()[:7]
    generated = []

    for ptype in period_types:
        if ptype not in ("day", "week", "month"):
            raise ValueError(f"未知简报周期: {ptype}")
        grouped = defaultdict(list)
        for p in projects:
            keys_for_proj = set()
            for s in (p.get("signals") or []):
                k = _period_key(s.get("signal_date"), ptype)
                if k:
                    keys_for_proj.add(k)
            if not keys_for_proj:
                k = _period_key(p.get("updated_at") or p.get("first_seen"), ptype)
                if k:
                    keys_for_proj.add(k)
            for k in keys_for_proj:
                grouped[k].append(p)

        sorted_keys = sorted(grouped.keys(), reverse=True)
        if ptype == "month" and not include_incomplete:
            sorted_keys = [k for k in sorted_keys if k < cur_month]
            with db:
                db.execute("DELETE FROM digests WHERE period_type='month' AND period_key >= ?", (cur_month,))
        for idx_k, pkey in enumerate(sorted_keys[:limit_periods]):
            items = grouped[pkey]
            period_funding = [
                e for e in payload["funding"]["events"]
                if _period_key(e.get("signal_date"), ptype) == pkey
            ]
            if skip_existing:
                existing = db.execute(
                    "SELECT summary, sections_json, metrics_json FROM digests WHERE period_type=? AND period_key=?",
                    (ptype, pkey),
                ).fetchone()
                if existing:
                    has_body = bool((existing[1] or "").strip()) if ptype in ("week", "month") else bool((existing[0] or "").strip())
                    old_m = json.loads(existing[2] or "{}")
                    old_tot = int(old_m.get("total") or 0)
                    old_fund = int(old_m.get("funding_count") or 0)
                    is_stale = (
                        abs(len(items) - old_tot) > max(2, int(old_tot * 0.1))
                        or abs(len(period_funding) - old_fund) >= 2
                    )
                    if has_body and not is_stale:
                        continue
            prev_pkey = sorted_keys[idx_k + 1] if (idx_k + 1) < len(sorted_keys) else None
            prev_items = grouped.get(prev_pkey, []) if prev_pkey else []
            prev_funding = [
                e for e in payload["funding"]["events"]
                if prev_pkey and _period_key(e.get("signal_date"), ptype) == prev_pkey
            ]
            prev_sec_counts = Counter(p["sub_sector"] for p in prev_items)

            hw_cnt = sum(1 for p in items if p["domain"] == "AI 硬件")
            app_cnt = sum(1 for p in items if p["domain"] == "AI 应用")
            startup_cnt = sum(1 for p in items if p["entity_type"] == "创业团队")
            big_tech_cnt = sum(1 for p in items if p["entity_type"] == "大厂新品")
            opensource_cnt = sum(1 for p in items if p["entity_type"] in ("开源项目", "个人开源"))
            sector_counts = Counter(p["sub_sector"] for p in items).most_common(4)
            fund_sector_counts = Counter(e["sub_sector"] for e in period_funding).most_common(3)
            market_breakdown = Counter(p.get("market") or "未知" for p in items).most_common()
            round_breakdown = Counter(_round_bucket(e.get("round")) for e in period_funding).most_common()
            inv_counter = Counter(
                inv.strip()
                for e in period_funding
                for inv in (e.get("investors") or [])
                if inv and inv.strip() and inv.strip() != "未披露"
            )
            top_investors = [name for name, _ in inv_counter.most_common(6)]

            sec_meta = {}
            for p in items:
                sec = p["sub_sector"]
                if sec not in sec_meta:
                    sec_meta[sec] = {"sub_sector": sec, "domain": p["domain"], "count": 0, "startup_count": 0, "funding_count": 0, "prev_count": prev_sec_counts.get(sec, 0)}
                sec_meta[sec]["count"] += 1
                if p.get("entity_type") == "创业团队":
                    sec_meta[sec]["startup_count"] += 1
            for e in period_funding:
                sec = e["sub_sector"]
                if sec in sec_meta:
                    sec_meta[sec]["funding_count"] += 1
            sector_breakdown = sorted(
                sec_meta.values(),
                key=lambda r: (-r["count"], -r["funding_count"], r["sub_sector"]),
            )

            ranked = sorted(
                items,
                key=lambda p: (
                    0 if p["entity_type"] == "创业团队" else 1,
                    0 if p.get("is_featured") else 1,
                    0 if p.get("has_funding") else 1,
                    -int(p.get("source_count") or 1),
                    p.get("updated_at") or "",
                ),
            )
            highlights = []
            hl_pool = [p for p in ranked if p["entity_type"] == "创业团队"] or ranked
            hl_limit = 8 if ptype in ("week", "month") else 6
            for p in hl_pool[:hl_limit]:
                highlights.append({
                    "id": p["id"],
                    "name": p["name"],
                    "domain": p["domain"],
                    "sub_sector": p["sub_sector"],
                    "entity_type": p["entity_type"],
                    "one_liner": p.get("one_liner") or p["lead"][:40],
                    "featured_reasons": p.get("featured_reasons") or [],
                    "has_funding": bool(p.get("has_funding")),
                    "updated_at": (p.get("updated_at") or "")[:10],
                })

            top_sec_str = "、".join(f"{k}({v})" for k, v in sector_counts) or "暂无"
            if period_funding:
                fund_sec_str = "、".join(f"{k}({v}笔)" for k, v in fund_sector_counts)
                funding_summary = f"样本内共观测到 {len(period_funding)} 笔融资，集中在 {fund_sec_str}。"
            else:
                funding_summary = "本期样本内暂无新增融资事件。"

            fallback_summary = (
                f"本期共收录 {len(items)} 家公司（AI 硬件 {hw_cnt} 家、AI 应用 {app_cnt} 家，其中独立创业团队 {startup_cnt} 家），"
                f"热点细分集中于 {top_sec_str}。{funding_summary}"
            )
            metrics = {
                "total": len(items), "hw": hw_cnt, "app": app_cnt,
                "startups": startup_cnt, "big_tech": big_tech_cnt, "opensource": opensource_cnt,
                "funding_count": len(period_funding),
                "prev_total": len(prev_items) if prev_pkey else None,
                "prev_funding_count": len(prev_funding) if prev_pkey else None,
                "prev_label": _period_label(ptype, prev_pkey) if prev_pkey else "",
                "top_sectors": sector_counts,
                "sector_breakdown": sector_breakdown,
                "market_breakdown": market_breakdown,
                "round_breakdown": round_breakdown,
                "top_investors": top_investors,
            }

            summary = fallback_summary
            label = _period_label(ptype, pkey)
            sections = {}
            title = _period_title(ptype, pkey)

            if ptype in ("week", "month"):
                fallback_sections = _build_fallback_sections(items, period_funding, metrics, ptype)
                sections = fallback_sections
                if use_llm and len(items) >= 2:
                    try:
                        target_themes = "3-4" if len(items) >= 15 else ("2-3" if len(items) >= 6 else "1-2")
                        non_bt = [p for p in ranked if p.get("entity_type") != "大厂新品"][:40]
                        bt_only = [p for p in ranked if p.get("entity_type") == "大厂新品"][:8]
                        seen_brief_ids = set()
                        brief_companies = []
                        for p in non_bt + bt_only:
                            if p["id"] in seen_brief_ids:
                                continue
                            seen_brief_ids.add(p["id"])
                            brief_companies.append({
                                "id": p["id"],
                                "name": p["name"],
                                "domain": p["domain"],
                                "sub_sector": p["sub_sector"],
                                "entity_type": p["entity_type"],
                                "market": p["market"],
                                "one_liner": p.get("one_liner") or "",
                                "has_funding": bool(p.get("has_funding")),
                            })
                        brief_input = {
                            "period_type": ptype,
                            "period_label": label,
                            "target_themes": target_themes,
                            "counts": {"total": len(items), "hw": hw_cnt, "app": app_cnt, "startups": startup_cnt, "big_tech": big_tech_cnt, "funding": len(period_funding)},
                            "prev_counts": {"label": metrics["prev_label"], "total": metrics["prev_total"], "funding": metrics["prev_funding_count"]} if prev_pkey else None,
                            "sector_breakdown": sector_breakdown,
                            "market_breakdown": market_breakdown,
                            "round_breakdown": round_breakdown,
                            "top_investors": top_investors,
                            "companies": brief_companies,
                            "funding": [
                                {
                                    "project_id": e["project_id"],
                                    "project_name": e["project_name"],
                                    "sub_sector": e["sub_sector"],
                                    "market": e["market"],
                                    "round": e["round"],
                                    "amount_raw": e["amount_raw"],
                                    "investors": e.get("investors") or [],
                                    "summary": (e.get("summary") or "")[:60],
                                }
                                for e in period_funding[:20]
                            ],
                        }
                        llm_res = call_llm(db, "digest", WEEKLY_DIGEST_SYSTEM, json.dumps(brief_input, ensure_ascii=False), items_count=len(items), max_tokens=16384)
                        if isinstance(llm_res, dict):
                            if (llm_res.get("summary") or "").strip():
                                summary = llm_res["summary"].strip()
                            sections = _sanitize_digest_sections(llm_res, items, period_funding, fallback_sections)
                    except Exception:
                        summary = fallback_summary
                        sections = fallback_sections

                md_lines = [f"# {title}", ""]
                if sections.get("headline"):
                    md_lines.extend([f"> **核心判断**：{sections['headline']}", ""])
                md_lines.extend([
                    "## 一、本期概览与结构",
                    summary,
                    f"- **样本结构**：{len(items)} 家公司（AI 硬件 {hw_cnt} / AI 应用 {app_cnt}，独立创业团队 {startup_cnt} 家） · 样本内融资 {len(period_funding)} 笔",
                    f"- **细分分布**：{top_sec_str}",
                    "",
                    "## 二、核心主线",
                ])
                for idx_t, th in enumerate(sections.get("themes") or [], 1):
                    md_lines.append(f"### {idx_t}. {th['title']}（{th['domain']} · {th['signal']}）")
                    md_lines.append(th["thesis"])
                    for c in (th.get("companies") or []):
                        md_lines.append(f"- **{c['name']}**：{c['role']}")
                    md_lines.append("")
                md_lines.extend([
                    "## 三、资金流向与重点融资",
                    sections.get("capital_takeaway") or funding_summary,
                ])
                if period_funding:
                    for e in period_funding[:12]:
                        inv = "、".join(e["investors"]) if e.get("investors") else "未披露"
                        md_lines.append(f"- {e['signal_date']} · **{e['project_name']}**（{e['sub_sector']}）| {e['round']} · {e['amount_raw']} | 投资方：{inv}")
                bt = sections.get("big_tech_moves") or {}
                if bt.get("summary"):
                    md_lines.extend(["", "## 四、大厂动向与参照", bt["summary"]])
                    for c in (bt.get("companies") or []):
                        md_lines.append(f"- **{c['name']}**：{c['role']}")
                qs = sections.get("watch_questions") or []
                if qs:
                    md_lines.extend(["", "## 五、下周研究问题"])
                    for q in qs:
                        md_lines.append(f"- {q}")
                md_lines.extend(["", "## 六、重点初创速览"])
                for h in highlights:
                    tags = f"[{h['domain']} · {h['sub_sector']}]"
                    reasons = f"（{' / '.join(h['featured_reasons'])}）" if h["featured_reasons"] else ""
                    md_lines.append(f"- **{h['name']}** {tags}{reasons}：{h['one_liner']}")
                markdown = "\n".join(md_lines)
            else:
                if use_llm:
                    try:
                        brief_input = {
                            "period_label": label,
                            "counts": {"total": len(items), "hw": hw_cnt, "app": app_cnt, "startups": startup_cnt, "funding": len(period_funding)},
                            "top_sectors": sector_counts,
                            "highlights": [{"name": h["name"], "domain": h["domain"], "sub_sector": h["sub_sector"], "one_liner": h["one_liner"]} for h in highlights],
                            "funding": [{"name": e["project_name"], "sub_sector": e["sub_sector"], "round": e["round"], "amount": e["amount_raw"]} for e in period_funding[:8]],
                        }
                        llm_res = call_llm(db, "digest", DIGEST_SYSTEM, json.dumps(brief_input, ensure_ascii=False), items_count=len(items), max_tokens=4096)
                        if isinstance(llm_res, dict) and (llm_res.get("summary") or "").strip():
                            summary = llm_res["summary"].strip()
                    except Exception:
                        summary = fallback_summary

                md_lines = [
                    f"# {title}",
                    "",
                    f"- **覆盖规模**：{len(items)} 家公司（AI 硬件 {hw_cnt} / AI 应用 {app_cnt}，创业团队 {startup_cnt} 家） · 样本内融资 {len(period_funding)} 笔",
                    f"- **本期概览**：{summary}",
                    f"- **资金动向**：{funding_summary}",
                    "",
                    "## 本期重点项目",
                ]
                for h in highlights:
                    tags = f"[{h['domain']} · {h['sub_sector']}]"
                    reasons = f"（{' / '.join(h['featured_reasons'])}）" if h["featured_reasons"] else ""
                    md_lines.append(f"- **{h['name']}** {tags}{reasons}：{h['one_liner']}")
                if period_funding:
                    md_lines.extend(["", "## 本期融资速览"])
                    for e in period_funding[:10]:
                        inv = "、".join(e["investors"]) if e.get("investors") else "未披露"
                        md_lines.append(f"- {e['signal_date']} · **{e['project_name']}**（{e['sub_sector']}）| {e['round']} · {e['amount_raw']} | 投资方：{inv}")
                markdown = "\n".join(md_lines)

            with db:
                db.execute(
                    """INSERT INTO digests(period_type, period_key, title, summary, highlights_json, funding_summary, metrics_json, sections_json, markdown, created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(period_type, period_key) DO UPDATE
                       SET title=excluded.title, summary=excluded.summary, highlights_json=excluded.highlights_json,
                           funding_summary=excluded.funding_summary, metrics_json=excluded.metrics_json,
                           sections_json=excluded.sections_json, markdown=excluded.markdown, created_at=excluded.created_at""",
                    (ptype, pkey, title, summary, dump_json(highlights), funding_summary, dump_json(metrics), dump_json(sections), markdown, ts),
                )
            generated.append({"period_type": ptype, "period_key": pkey, "companies": len(items), "funding": len(period_funding)})
    return generated


def generate_memo(db, project_id):
    """Generate and persist a 1-page research memo for a single project."""
    row = db.execute(
        """SELECT id, name, aliases_json, canonical_url, domain, sub_sector, market, one_liner, entity_type, lead, open_question
           FROM projects WHERE id=?""",
        (project_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"未找到项目: {project_id}")
    pid, name, ali_json, canon_url, dom, sub_sec, mkt, one_liner, ent_type, lead, open_q = row
    sigs = db.execute(
        """SELECT signal_date, source, signal_type, summary, evidence_url, funding_json
           FROM signals WHERE project_id=? ORDER BY signal_date DESC, id DESC""",
        (pid,),
    ).fetchall()
    extra_ctx = ""
    if canon_url and canon_url.startswith(("http://", "https://")):
        extra_ctx, _ = fetch_readable_context(canon_url, name, one_liner, {})

    prompt_payload = {
        "name": name, "aliases": json.loads(ali_json), "canonical_url": canon_url,
        "domain": dom, "sub_sector": sub_sec, "market": mkt, "entity_type": ent_type,
        "one_liner": one_liner, "lead": lead, "open_question": open_q,
        "signals": [
            {"date": s[0], "source": s[1], "type": s[2], "summary": s[3], "url": s[4], "funding": json.loads(s[5]) if s[5] else None}
            for s in sigs
        ],
        "official_page_excerpt": extra_ctx[:2600] if extra_ctx else "",
    }
    res = call_llm(db, "memo", MEMO_SYSTEM, json.dumps(prompt_payload, ensure_ascii=False), items_count=1, max_tokens=4096)
    qs = [q.strip() for q in (res.get("interview_questions") or []) if isinstance(q, str) and q.strip()][:5]
    lines = [
        f"# {name} · 1 页初筛备忘录",
        "",
        f"- **一句话假设**：{(res.get('thesis') or '').strip()}",
        f"- **产品与差异化**：{(res.get('product_edge') or '').strip()}",
        f"- **商业进展与缺口**：{(res.get('commercial_status') or '').strip()}",
        "",
        "## 约聊必问清单",
    ]
    for idx, q in enumerate(qs, 1):
        lines.append(f"{idx}. {q}")
    markdown = "\n".join(lines)
    ts = now_iso()
    with db:
        db.execute(
            """INSERT INTO memos(project_id, markdown, updated_at) VALUES(?,?,?)
               ON CONFLICT(project_id) DO UPDATE SET markdown=excluded.markdown, updated_at=excluded.updated_at""",
            (pid, markdown, ts),
        )
    return {"project_id": pid, "markdown": markdown, "updated_at": ts}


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
    memo_map = {
        pid: {"markdown": md, "updated_at": upd}
        for pid, md, upd in db.execute("SELECT project_id, markdown, updated_at FROM memos").fetchall()
    }
    signals_by_proj = defaultdict(list)
    funding_events = []

    proj_rows = db.execute(
        """SELECT id, name, aliases_json, canonical_url, domain, sub_sector, market,
                  one_liner, entity_type, COALESCE(parent_company, ''), COALESCE(products_json, '[]'),
                  lead, open_question, first_seen, updated_at
           FROM projects
           WHERE is_baseline=0
           ORDER BY updated_at DESC, first_seen DESC"""
    ).fetchall()
    proj_meta = {r[0]: r for r in proj_rows}
    redirect_map = dict(db.execute("SELECT old_id, new_id FROM project_redirects").fetchall())

    for pid, raw_url, source, sdate, stype, summary, eurl, elabel, fjson in db.execute(
        """SELECT project_id, raw_url, source, signal_date, signal_type, summary, evidence_url, evidence_label, funding_json
           FROM signals
           ORDER BY signal_date DESC, id DESC"""
    ).fetchall():
        funding = json.loads(fjson) if fjson else None
        is_real_fund = _is_real_funding_signal(source, stype, funding)
        norm_funding = None
        if is_real_fund:
            norm_invs = []
            seen_i = set()
            for inv in (funding.get("investors") or []):
                ni = normalize_investor_name(inv)
                if ni and ni not in seen_i:
                    seen_i.add(ni)
                    norm_invs.append(ni)
            norm_funding = dict(funding, investors=norm_invs)
        sig = {
            "raw_url": raw_url,
            "source": source,
            "signal_date": sdate,
            "signal_type": stype,
            "summary": summary,
            "evidence_url": eurl,
            "evidence_label": elabel or "原文链接",
            "funding": norm_funding,
        }
        signals_by_proj[pid].append(sig)
        if norm_funding and pid in proj_meta:
            pm = proj_meta[pid]
            ent_norm = "开源项目" if (pm[8] == "个人开源") else (pm[8] or "创业团队")
            funding_events.append({
                "project_id": pid,
                "project_name": pm[1],
                "domain": pm[4],
                "sub_sector": pm[5],
                "market": pm[6],
                "entity_type": ent_norm,
                "signal_date": sdate,
                "round": norm_funding.get("round") or "未披露",
                "amount_raw": norm_funding.get("amount_raw") or "未披露",
                "investors": norm_funding.get("investors") or [],
                "summary": norm_funding.get("summary") or summary,
                "evidence_url": eurl,
                "source": source,
            })

    funding_events = _dedupe_funding_events(funding_events)
    funding_by_proj = defaultdict(list)
    for fe in funding_events:
        funding_by_proj[fe["project_id"]].append(fe)
    investor_types = {}
    for fe in funding_events:
        for inv in (fe.get("investors") or []):
            if inv not in investor_types:
                investor_types[inv] = classify_investor_type(inv)

    projects = []
    for pid, name, ali_json, canon_url, dom, sub_sec, mkt, one_liner, ent_type, parent_co, prods_json, lead, open_q, first_s, upd in proj_rows:
        ent_type = "开源项目" if ent_type == "个人开源" else (ent_type or "创业团队")
        sigs = signals_by_proj.get(pid, [])
        primary_type = sigs[0]["signal_type"] if sigs else "产品发布"
        distinct_sources = sorted({s["source"] for s in sigs})
        proj_fundings = funding_by_proj.get(pid, [])
        has_funding = bool(proj_fundings) or any(s.get("funding") for s in sigs)
        latest_round = proj_fundings[0]["round"] if proj_fundings else ""
        latest_amount = proj_fundings[0]["amount_raw"] if proj_fundings else ""
        is_early_round = any(_classify_early_round(fe.get("round")) for fe in proj_fundings)
        known_investors = []
        seen_ki = set()
        for fe in proj_fundings:
            for inv in (fe.get("investors") or []):
                if inv not in seen_ki:
                    seen_ki.add(inv)
                    known_investors.append(inv)
        latest_signal = {
            "date": sigs[0]["signal_date"],
            "type": sigs[0]["signal_type"],
            "summary": sigs[0]["summary"],
            "source": sigs[0]["source"],
        } if sigs else None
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
            "aliases": json.loads(ali_json or "[]"),
            "parent_company": parent_co or "",
            "products": json.loads(prods_json or "[]"),
            "canonical_url": canon_url or "",
            "domain": dom,
            "sub_sector": sub_sec,
            "market": mkt,
            "one_liner": one_liner or "",
            "entity_type": ent_type or "创业团队",
            "signal_type": primary_type,
            "has_funding": has_funding,
            "latest_round": latest_round,
            "latest_amount": latest_amount,
            "is_early_round": is_early_round,
            "known_investors": known_investors,
            "latest_signal": latest_signal,
            "is_featured": is_featured,
            "featured_reasons": reasons[:2],
            "source_count": len(distinct_sources),
            "sources": distinct_sources,
            "lead": lead,
            "open_question": open_q or "",
            "first_seen": first_s,
            "updated_at": upd,
            "signals": sigs,
            "memo": memo_map.get(pid) if mode == "local" else None,
            "feedback": feedback_map.get(pid) if mode == "local" else None,
        })

    digests_by_type = {"day": [], "week": [], "month": []}
    for ptype, pkey, title, summary, hjson, fsum, mjson, sjson, md, c_at in db.execute(
        """SELECT period_type, period_key, title, summary, highlights_json, funding_summary, metrics_json, sections_json, markdown, created_at
           FROM digests ORDER BY period_key DESC"""
    ).fetchall():
        if ptype in digests_by_type:
            digests_by_type[ptype].append({
                "period_type": ptype,
                "period_key": pkey,
                "period_label": _period_label(ptype, pkey),
                "title": title,
                "summary": summary,
                "highlights": json.loads(hjson),
                "funding_summary": fsum,
                "metrics": json.loads(mjson),
                "sections": json.loads(sjson or "{}"),
                "markdown": md,
                "created_at": c_at,
            })

    latest_runs = {}
    for tm, src, status, found, added, msg in db.execute(
        "SELECT time, source, status, found, added, message FROM runs ORDER BY rowid"
    ).fetchall():
        latest_runs[src] = {"time": tm, "status": status, "found": found, "added": added, "message": msg or ""}

    source_funnel = []
    for name, kind, group, _ in get_all_sources():
        enriched_cnt = db.execute("SELECT COUNT(DISTINCT project_id) FROM signals WHERE source=?", (name,)).fetchone()[0]
        if mode == "public":
            pub_alias = {
                "投资界 AI": "投资界 Pedaily",
                "投资界 硬科技": "投资界 Pedaily",
                "极客公园 API": "极客公园 GeekPark",
            }
            pub_name = pub_alias.get(name, name)
            existing_pub = next((x for x in source_funnel if x["source"] == pub_name), None)
            if existing_pub:
                existing_pub["enriched_projects"] += enriched_cnt
            else:
                source_funnel.append({
                    "source": pub_name, "kind": kind, "group": group,
                    "enriched_projects": enriched_cnt,
                })
        else:
            triage_counts = dict(
                db.execute("SELECT triage_status, COUNT(*) FROM raw_items WHERE source=? GROUP BY triage_status", (name,)).fetchall()
            )
            date_span = db.execute("SELECT MIN(published), MAX(published) FROM raw_items WHERE source=?", (name,)).fetchone()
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
    if mode == "local":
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
        "redirects": redirect_map,
        "digests": digests_by_type,
        "funding": {"events": funding_events, "investor_types": investor_types},
        "sources": source_funnel,
        "llm_summary": llm_summary,
    }


HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="投迹 Venture Atlas — 追踪早期 AI 硬件与 AI 应用创业项目、一级市场融资脉冲与主题化周报/月报">
<meta property="og:title" content="投迹 · Venture Atlas — AI 硬件与应用投研雷达">
<meta property="og:description" content="追踪早期 AI 硬件与 AI 应用创业项目、一级市场融资脉冲与主题化周报/月报">
<meta property="og:type" content="website">
<meta property="og:image" content="https://atlas.zhang.sarl/logo.png">
<title>投迹 · Venture Atlas</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg?v=2">
<link rel="icon" href="/favicon.ico?v=2" sizes="any">
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png?v=2">
<script>
(function(){try{var s=JSON.parse(localStorage.getItem('venture-atlas.prefs.v1')||'{}');var t=s.theme||'system';var d=(t==='dark')||(t==='system'&&window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);if(d)document.documentElement.setAttribute('data-theme','dark');}catch(e){}})();
</script>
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
.brand { padding: 0 8px; display: flex; align-items: center; gap: 9px; border: 0; background: transparent; cursor: pointer; text-align: left; }
.brand-mark { width: 28px; height: 28px; border-radius: 7.5px; background: #101115; border: 1px solid rgba(255,255,255,0.09); display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; overflow: hidden; }
.brand-title { font-size: 16.5px; font-weight: 700; letter-spacing: -0.02em; color: var(--ink); }
.nav { margin-top: 24px; display: grid; gap: 4px; }
.nav-item {
  display: flex; align-items: center; gap: 10px;
  height: 38px; padding: 0 11px; border: 0; background: transparent;
  border-radius: var(--control); color: var(--muted); font-size: 14px; font-weight: 500; text-align: left;
  cursor: pointer; width: 100%;
}
.nav-item svg { flex-shrink: 0; opacity: 0.78; }
.nav-item:hover { color: var(--ink); background: var(--nav-hover); }
.nav-item:hover svg, .nav-item.active svg { opacity: 1; }
.nav-item.active { color: var(--ink); background: var(--nav-active); font-weight: 600; }
.sidebar-foot { margin-top: auto; padding-top: 8px; display: grid; gap: 4px; }
.sidebar-dock { display: flex; align-items: center; justify-content: space-between; gap: 4px; min-height: 34px; margin-top: 6px; padding-top: 8px; border-top: 1px solid var(--line); width: 100%; overflow: hidden; }
.sidebar-icons { display: flex; align-items: center; gap: 1px; flex-shrink: 0; }
.icon-btn {
  width: 28px; height: 28px; border-radius: 7px; border: 0; background: transparent;
  color: var(--muted); display: inline-flex; align-items: center; justify-content: center;
  cursor: pointer; text-decoration: none; padding: 0; flex-shrink: 0;
}
.icon-btn:hover, .icon-btn.active { color: var(--ink); background: var(--nav-hover); }
.auth-login-inline {
  border: 0; background: transparent; color: var(--muted); font-size: 13px; font-weight: 500;
  padding: 5px 8px; border-radius: 8px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
}
.auth-login-inline:hover { color: var(--ink); background: var(--nav-hover); }
.auth-user-inline { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; overflow: hidden; padding: 2px 2px; }
.auth-avatar { width: 22px; height: 22px; border-radius: 50%; background: var(--accent); color: var(--accent-ink); font-size: 11px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
.auth-user-email { font-size: 12px; color: var(--ink-body); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
.theme-chip { display: inline-flex; align-items: center; gap: 5px; }
.src-list-wrap { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 24px 32px; }
.src-cat-head { font-size: 15px; font-weight: 650; color: var(--ink); letter-spacing: -0.01em; padding-bottom: 8px; border-bottom: 1px solid var(--line-strong); }
.src-cat-list { list-style: none; margin: 0; padding: 0; display: grid; }
.src-cat-item { padding: 8px 2px; font-size: 13.5px; color: var(--muted); border-bottom: 1px solid var(--line); }
.src-cat-item:last-child { border-bottom: 0; }
.nav-quiet { display: flex; align-items: center; justify-content: space-between; border: 0; background: transparent; padding: 6px 10px; font-size: 12.5px; color: var(--muted); border-radius: 7px; text-align: left; }
.nav-quiet:hover { color: var(--ink); background: var(--nav-hover); }
.nav-quiet.active { color: var(--ink); background: var(--nav-active); font-weight: 550; }
.err-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--danger-ink); display: inline-block; }
.main { padding: 28px clamp(20px, 3vw, 44px) 28px; width: 100%; min-width: 0; min-height: 100dvh; display: flex; flex-direction: column; }
.search-wrap { position: relative; width: 100%; margin-bottom: 14px; }
.search-input {
  width: 100%; height: 40px; border-radius: 999px; background: var(--surface);
  border: 1px solid var(--line-strong); padding: 0 36px 0 16px; font-size: 13.5px; outline: none;
  -webkit-appearance: none; appearance: none;
}
.search-input::-webkit-search-cancel-button,
.search-input::-webkit-search-decoration { -webkit-appearance: none; appearance: none; display: none; }
.search-input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--line); }
.search-clear { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); border: 0; background: transparent; color: var(--muted); padding: 4px 8px; font-size: 14px; }
.chip-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 10px; }
.chip-sep { width: 1px; height: 16px; background: var(--line-strong); margin: 0 4px; }
.chip {
  border-radius: 999px; padding: 4px 11px; font-size: 12.5px; font-weight: 500;
  border: 1px solid var(--line); background: var(--surface); color: var(--muted);
}
.chip:hover { color: var(--ink); background: var(--surface-soft); }
.chip[aria-pressed="true"] { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
.bar-label-btn { border: 0; background: transparent; padding: 0; text-align: left; font: inherit; color: var(--ink-body); cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar-label-btn:hover, .bar-label-btn.active { color: var(--accent); font-weight: 600; text-decoration: underline; }
.inv-link { border: 0; background: transparent; padding: 0; font: inherit; color: var(--ink-body); cursor: pointer; text-align: left; }
.inv-link:hover { color: var(--accent); text-decoration: underline; }
.pill-btn { cursor: pointer; font: inherit; }
.pill-btn:hover { border-color: var(--accent); color: var(--accent); }
.investor-card { background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius); padding: 14px 16px; margin: 0 0 14px; }
.investor-card-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.investor-card-title { font-size: 16px; font-weight: 650; }
.investor-card-rows { display: grid; gap: 7px; font-size: 12.5px; }
.radar-list { display: grid; gap: 6px; }
.radar-row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 10px; align-items: center;
  background: var(--surface); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px 14px; cursor: pointer; transition: border-color .14s ease, background .14s ease;
}
.radar-row:hover { border-color: var(--line-strong); background: var(--surface-soft); }
.radar-row-main { min-width: 0; display: grid; gap: 4px; }
.radar-row-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.radar-row-name { font-size: 14.5px; font-weight: 650; color: var(--ink); }
.radar-row-desc { font-size: 12.5px; color: var(--ink-body); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.radar-row-side { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.load-more-wrap { display: flex; justify-content: center; margin: 16px 0 6px; }
.inv-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(268px, 1fr)); gap: 10px; }
.inv-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 12px 14px; cursor: pointer; display: grid; gap: 6px; text-align: left;
  transition: border-color .14s ease, background .14s ease;
}
.inv-card:hover { border-color: var(--accent); background: var(--surface-soft); }
.inv-card-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.inv-card-name { font-size: 14.5px; font-weight: 650; color: var(--ink); }
.inv-card-cnt { font-size: 12.5px; font-weight: 600; color: var(--accent); white-space: nowrap; }
.inv-card-meta { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.auth-banner {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  padding: 11px 14px; border-radius: var(--radius); border: 1px solid var(--line-strong);
  background: var(--surface); margin-bottom: 14px; font-size: 13px; color: var(--ink-body);
}
.auth-user-pill { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 10px; font-size: 12px; color: var(--ink-body); border-radius: 9px; background: var(--surface); border: 1px solid var(--line); }
.auth-avatar { width: 22px; height: 22px; border-radius: 50%; background: var(--accent); color: var(--accent-ink); font-size: 11px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
.auth-user-email { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0; }
.sidebar-account { margin-top: 6px; padding-top: 10px; border-top: 1px solid var(--line); display: grid; gap: 6px; }
.auth-cta-btn {
  width: 100%; display: flex; align-items: center; justify-content: center; gap: 6px;
  padding: 8px 10px; border-radius: 9px; border: 1px solid var(--line-strong);
  background: var(--surface); color: var(--ink); font-size: 12.5px; font-weight: 550; cursor: pointer;
}
.auth-cta-btn:hover { border-color: var(--accent); color: var(--accent); background: var(--surface-soft); }
.atlas-toast {
  position: fixed; right: 20px; bottom: 20px; z-index: 60;
  background: var(--ink); color: var(--bg); padding: 10px 14px; border-radius: 10px;
  font-size: 13px; display: flex; align-items: center; gap: 10px; box-shadow: var(--shadow-lg);
}
.atlas-toast button { border: 0; background: var(--accent); color: var(--accent-ink); border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; cursor: pointer; }
.sub-bar {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between;
  padding-bottom: 12px; border-bottom: 1px solid var(--line); margin-bottom: 18px;
}
.sub-left, .sub-right { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.meta { font-size: 12px; color: var(--muted); }
.active-tag { display: inline-flex; align-items: center; gap: 5px; padding: 3px 9px; border-radius: 999px; background: var(--app-bg); color: var(--app-ink); font-size: 12px; border: 0; }
.date-group { margin-bottom: 22px; }
.date-head { font-size: 12.5px; font-weight: 600; color: var(--muted); margin: 0 0 10px; padding-left: 2px; display: flex; align-items: center; gap: 8px; }
.cards { display: grid; gap: 10px; }
article.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 15px 20px; box-shadow: var(--shadow); cursor: pointer; transition: border-color .15s, opacity .15s;
}
article.card:hover { border-color: var(--line-strong); }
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
.drawer-head > div:first-child { min-width: 0; flex: 1; }
.drawer-actions { display: flex; gap: 6px; align-items: center; flex-shrink: 0; }
.drawer-icon-btn {
  width: 32px; height: 32px; padding: 0; border-radius: 8px;
  display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
  border: 1px solid var(--line-strong); background: var(--surface); color: var(--muted); cursor: pointer;
}
.drawer-icon-btn:hover { color: var(--ink); background: var(--surface-soft); }
.drawer-icon-btn[aria-pressed="true"] { background: var(--accent); color: var(--accent-ink); border-color: var(--accent); }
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
.kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-bottom: 14px; }
.kpi-card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 12px 15px; box-shadow: var(--shadow); }
.kpi-val { font-size: 22px; font-weight: 660; letter-spacing: -0.02em; margin-top: 2px; }
.kpi-delta { font-size: 11.5px; color: var(--muted); margin-top: 3px; font-weight: 450; }
.digest-box { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 16px 20px; box-shadow: var(--shadow); margin-bottom: 14px; }
.digest-headline { font-size: 17px; font-weight: 660; color: var(--ink); line-height: 1.45; margin-bottom: 8px; letter-spacing: -0.01em; }
.digest-sec-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin: 18px 0 10px; }
.digest-sec-head h2 { font-size: 14.5px; font-weight: 650; margin: 0; color: var(--ink); }
.theme-grid { display: grid; gap: 12px; margin-bottom: 16px; }
.theme-card { background: var(--surface); border: 1px solid var(--line); border-left: 3px solid var(--ink); border-radius: var(--radius); padding: 15px 18px; box-shadow: var(--shadow); }
.theme-card.theme-hw { border-left-color: var(--hw-ink); }
.theme-card.theme-app { border-left-color: var(--app-ink); }
.theme-card.theme-cross { border-left-color: var(--fund-ink); }
.theme-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.theme-title { font-size: 15.5px; font-weight: 640; color: var(--ink); margin: 0; }
.theme-thesis { font-size: 13.5px; color: var(--ink-body); line-height: 1.65; margin: 0; }
.theme-evidence { background: var(--surface-soft); border-radius: 8px; padding: 9px 12px; margin-top: 10px; display: grid; gap: 6px; }
.ev-row { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; font-size: 12.5px; color: var(--ink-body); }
.struct-grid { display: grid; grid-template-columns: 1.05fr 1fr; gap: 12px; margin-bottom: 14px; }
.bar-list { display: grid; gap: 8px; }
.bar-row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--ink-body); margin: 0; }
.bar-label { min-width: 112px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bar-track { flex: 1; height: 7px; background: var(--surface-soft); border-radius: 4px; overflow: hidden; }
.bar-fill { height: 100%; background: var(--accent); opacity: 0.72; }
.bar-fill.fill-hw { background: var(--hw-ink); opacity: 0.78; }
.bar-fill.fill-app { background: var(--app-ink); opacity: 0.78; }
.bar-val { min-width: 78px; text-align: right; font-size: 11.5px; color: var(--muted); white-space: nowrap; }
.mini-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 10px; margin-bottom: 16px; }
.mini-card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 12px 14px; box-shadow: var(--shadow); cursor: pointer; display: grid; gap: 6px; text-align: left; }
.mini-card:hover { border-color: var(--line-strong); }
.q-list { margin: 8px 0 0; padding-left: 18px; display: grid; gap: 6px; font-size: 13.5px; color: var(--ink-body); line-height: 1.6; }
.memo-pre { white-space: pre-wrap; font-family: inherit; font-size: 13px; line-height: 1.7; color: var(--ink-body); background: var(--surface-soft); padding: 12px 14px; border-radius: 9px; margin: 8px 0 0; }
.stepper { position: relative; display: inline-flex; align-items: center; gap: 4px; }
.pop-menu {
  position: absolute; top: calc(100% + 6px); left: 0; z-index: 60;
  min-width: 250px; max-height: 300px; overflow-y: auto;
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: 10px;
  box-shadow: var(--shadow-panel); padding: 6px; display: grid; gap: 3px;
}
.pop-item {
  display: flex; justify-content: space-between; align-items: center; gap: 10px;
  border: 0; background: transparent; padding: 6px 10px; border-radius: 7px; font-size: 12.5px; text-align: left;
}
.pop-item:hover { background: var(--surface-soft); }
.pop-item[aria-selected="true"] { background: var(--nav-active); font-weight: 600; }
.date-range-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: -2px 0 10px; font-size: 12.5px; color: var(--muted); }
.date-range-row input[type="date"] { padding: 4px 8px; font-size: 12.5px; }
.settings-grid { display: grid; gap: 20px; max-width: 720px; }
.setting-group { display: grid; gap: 8px; }
.setting-group-title { font-size: 12px; font-weight: 600; color: var(--muted); padding-left: 4px; letter-spacing: 0.02em; }
.setting-card { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); overflow: hidden; }
.setting-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding: 13px 16px; border-bottom: 1px solid var(--line); }
.setting-row:last-child { border-bottom: 0; }
.setting-nav-row {
  width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 12px;
  padding: 13px 16px; border: 0; border-bottom: 1px solid var(--line); border-radius: 0;
  background: transparent; color: var(--ink); font-size: 14px; font-weight: 500;
  text-align: left; text-decoration: none; cursor: pointer;
}
.setting-nav-row:last-child { border-bottom: 0; }
.setting-nav-row:hover { background: var(--surface-soft); }
.setting-nav-arrow { color: var(--faint); font-size: 15px; line-height: 1; }
.setting-title { font-size: 14px; font-weight: 550; }
.setting-desc { font-size: 12.5px; color: var(--muted); }
.setting-name-wrap { display: flex; align-items: center; gap: 6px; }
.setting-name-wrap input { height: 29px; padding: 0 11px; font-size: 12.5px; width: 120px; max-width: 36vw; border-radius: 999px; }
.auth-user-entry {
  border: 0; background: transparent; color: var(--ink-body); font-size: 13px; font-weight: 500;
  padding: 5px 8px; border-radius: 8px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px;
  min-width: 0; overflow: hidden;
}
.auth-user-entry:hover { color: var(--ink); background: var(--nav-hover); }
.auth-user-entry svg { flex-shrink: 0; color: var(--muted); }
.auth-user-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 112px; }
.empty { color: var(--muted); font-size: 14px; padding: 24px 0; }
.public-foot { margin-top: auto; padding-top: 24px; border-top: 1px solid var(--line); font-size: 12px; color: var(--faint); width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.agent-tabs { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 14px 0; }
.agent-tab {
  text-align: left; padding: 13px 15px; border-radius: var(--radius);
  border: 1px solid var(--line); background: var(--surface); box-shadow: var(--shadow);
  display: grid; gap: 4px; color: var(--ink);
}
.agent-tab:hover { border-color: var(--line-strong); background: var(--surface); }
.agent-tab[aria-pressed="true"] { border-color: var(--accent); background: var(--surface-soft); color: var(--ink); box-shadow: 0 0 0 1px var(--accent); }
.code-block {
  background: var(--surface-soft); border: 1px solid var(--line); border-radius: 9px;
  padding: 11px 13px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12.5px; line-height: 1.6; color: var(--ink); white-space: pre-wrap; word-break: break-all; margin: 8px 0 0;
}
.ep-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 0; border-bottom: 1px solid var(--line); }
.ep-row:last-child { border-bottom: 0; padding-bottom: 0; }
.sample-q { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 11px; border-radius: 8px; background: var(--surface-soft); font-size: 13px; color: var(--ink-body); }
.nav-label-short { display: none; }
.setting-links { display: flex; flex-wrap: wrap; gap: 8px; }
.digest-actions { display: flex; gap: 6px; align-items: center; flex-shrink: 0; }
.icon-label-btn { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; flex-shrink: 0; }
.boot-skeleton { display: grid; gap: 12px; margin-top: 6px; }
.sk-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; }
.sk-card { height: 78px; border-radius: var(--radius); background: var(--surface); border: 1px solid var(--line); position: relative; overflow: hidden; }
.sk-box { height: 140px; border-radius: var(--radius); background: var(--surface); border: 1px solid var(--line); position: relative; overflow: hidden; }
.sk-card::after, .sk-box::after { content: ""; position: absolute; inset: 0; background: linear-gradient(90deg, transparent, var(--surface-soft), transparent); animation: sk-shimmer 1.4s infinite; }
@keyframes sk-shimmer { from { transform: translateX(-100%); } to { transform: translateX(100%); } }
.facts-card {
  background: var(--surface-soft); border: 1px solid var(--line); border-radius: 10px;
  padding: 12px 14px; display: grid; gap: 9px; margin-top: 6px;
}
.fact-row { display: grid; grid-template-columns: 76px 1fr; gap: 8px; align-items: baseline; font-size: 13px; line-height: 1.55; }
.fact-label { color: var(--muted); font-size: 12px; font-weight: 500; white-space: nowrap; }
.fact-val { color: var(--ink-body); min-width: 0; }
.fact-rounds { display: grid; gap: 4px; }
.peer-list { display: grid; gap: 6px; margin-top: 6px; }
.peer-item {
  width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 10px;
  padding: 9px 12px; border-radius: 9px; border: 1px solid var(--line);
  background: var(--surface); color: var(--ink); text-align: left; cursor: pointer;
}
.peer-item:hover { border-color: var(--line-strong); background: var(--surface-soft); }
.peer-item-main { min-width: 0; flex: 1; }
.peer-item-name { font-size: 13.5px; font-weight: 600; color: var(--ink); }
.peer-item-sub { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }
.latest-tag {
  display: inline-block; font-size: 11px; font-weight: 600; color: var(--ink);
  background: var(--surface-soft); border: 1px solid var(--line); border-radius: 5px;
  padding: 0 5px; margin-right: 5px; vertical-align: 1px;
}
.radar-row-prods { font-size: 11.5px; color: var(--faint); margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.inv-rhythm-wrap { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); }
.inv-rhythm-bars { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 4px; align-items: end; height: 58px; margin-top: 6px; }
.inv-rhythm-col { display: flex; flex-direction: column; align-items: center; justify-content: flex-end; height: 100%; gap: 3px; }
.inv-rhythm-num { font-size: 10px; color: var(--muted); line-height: 1; min-height: 10px; }
.inv-rhythm-bar { width: 100%; max-width: 24px; border-radius: 3px 3px 0 0; background: var(--accent); opacity: 0.72; min-height: 2px; transition: opacity .15s; }
.inv-rhythm-bar.is-zero { background: var(--line-strong); opacity: 0.35; }
.inv-rhythm-lbl { font-size: 10px; color: var(--faint); line-height: 1; }
[hidden] { display: none !important; }
@media (max-width: 820px) {
  .chip-bar { flex-wrap: nowrap; overflow-x: auto; -webkit-overflow-scrolling: touch; scrollbar-width: none; padding-bottom: 2px; }
  .chip-bar::-webkit-scrollbar { display: none; }
  .chip-bar .chip, .chip-bar .meta, .chip-bar .chip-sep { flex-shrink: 0; }
  #radar-sector-chips { flex-wrap: nowrap !important; }
  .fact-row { grid-template-columns: 68px 1fr; }
  .radar-row { flex-direction: column; align-items: stretch; gap: 8px; }
  .radar-row-side { justify-content: space-between; }
  .page-head { gap: 10px; }
  .page-head h1 { font-size: 19px; line-height: 1.3; }
  .icon-label-btn .btn-label { display: none; }
  .icon-label-btn { width: 32px; height: 32px; padding: 0; justify-content: center; border-radius: 8px; }
  .app-shell { grid-template-columns: 1fr; }
  .sidebar {
    position: sticky; top: 0; z-index: 40;
    height: 52px; padding: 0 14px;
    flex-direction: row; flex-wrap: nowrap; align-items: center; justify-content: space-between;
    border-right: 0; border-bottom: 1px solid var(--line); gap: 8px;
    background: var(--bg); backdrop-filter: none; -webkit-backdrop-filter: none;
  }
  .brand { padding: 0; }
  .nav {
    position: fixed; left: 0; right: 0; bottom: 0; z-index: 50;
    margin: 0; padding: 6px 8px calc(6px + env(safe-area-inset-bottom, 0px));
    background: var(--sidebar); border-top: 1px solid var(--line);
    backdrop-filter: blur(22px) saturate(120%);
    display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 2px;
  }
  .nav .nav-item {
    flex-direction: column; justify-content: center; gap: 3px;
    height: 46px; padding: 4px 2px; font-size: 11px; border-radius: 9px;
  }
  .nav .nav-item svg { width: 17px; height: 17px; }
  .nav-label-full { display: none; }
  .nav-label-short { display: inline; line-height: 1; }
  .sidebar-foot {
    margin-top: 0; padding-top: 0; display: flex; align-items: center; gap: 4px;
  }
  .sidebar-dock {
    margin-top: 0; padding-top: 0; border-top: 0; width: auto; min-height: 0; gap: 4px;
  }
  .auth-user-name { max-width: 84px; }
  .settings-entry-label { display: none; }
  .main { padding: 16px 14px calc(76px + env(safe-area-inset-bottom, 0px)); }
  .atlas-toast { bottom: calc(74px + env(safe-area-inset-bottom, 0px)); right: 14px; left: 14px; justify-content: space-between; }
  .struct-grid, .agent-tabs { grid-template-columns: 1fr; }
}
</style>
</head>
<body>
<div class="app-shell">
  <aside class="sidebar">
    <button class="brand" data-view="digest" aria-label="投迹首页">
      <span class="brand-mark" aria-hidden="true">
        <svg width="28" height="28" viewBox="0 0 512 512" fill="none">
          <defs>
            <linearGradient id="bm-silver" x1="10%" y1="90%" x2="84%" y2="18%">
              <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.14"/>
              <stop offset="38%" stop-color="#D8DEE9" stop-opacity="0.56"/>
              <stop offset="76%" stop-color="#F3F6FA" stop-opacity="0.94"/>
              <stop offset="100%" stop-color="#FFFFFF" stop-opacity="1.0"/>
            </linearGradient>
          </defs>
          <path d="M 378 54 C 380 114, 392 130, 456 134 C 394 138, 382 152, 374 190 C 340 342, 224 432, 54 450 C 208 418, 314 330, 354 182 C 356 152, 344 138, 298 134 C 362 130, 374 114, 378 54 Z" fill="url(#bm-silver)"/>
        </svg>
      </span>
      <span class="brand-title">投迹</span>
    </button>
    <nav class="nav" aria-label="主视图">
      <button class="nav-item active" data-view="digest">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>
        <span class="nav-label-full">简报</span><span class="nav-label-short">简报</span>
      </button>
      <button class="nav-item" data-view="radar">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>
        <span class="nav-label-full">项目库</span><span class="nav-label-short">项目库</span>
      </button>
      <button class="nav-item" data-view="funding">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/></svg>
        <span class="nav-label-full">资金流向</span><span class="nav-label-short">资金</span>
      </button>
      <button class="nav-item" data-view="investors">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18"/><path d="M5 21V7l8-4v18"/><path d="M19 21V11l-6-4"/><path d="M9 9v.01M9 13v.01M9 17v.01"/></svg>
        <span class="nav-label-full">机构追踪</span><span class="nav-label-short">机构</span>
      </button>
      <button class="nav-item" data-view="watched">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>
        <span class="nav-label-full">我的关注</span><span class="nav-label-short">关注</span>
      </button>
    </nav>
    <div class="sidebar-foot">
      <div class="sidebar-dock">
        <button id="open-auth" class="auth-login-inline" hidden>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
          <span>登录</span>
        </button>
        <button id="auth-user-entry" class="auth-user-entry" data-view="settings" hidden>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
          <span id="auth-user-name" class="auth-user-name"></span>
        </button>
        <div class="sidebar-icons" style="margin-left:auto">
          <button id="open-add" class="icon-btn" hidden title="收录链接" aria-label="收录链接">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>
          </button>
          <button class="auth-login-inline" data-view="settings" title="设置" aria-label="设置">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
            <span class="settings-entry-label">设置</span>
          </button>
        </div>
      </div>
    </div>
  </aside>

  <main class="main">
    <section id="view-digest">
      <div class="page-head">
        <h1 id="digest-title">简报</h1>
        <div class="digest-actions">
          <button id="copy-digest-link" class="btn-xs icon-label-btn" title="复制本期简报链接" aria-label="复制本期简报链接">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
            <span class="btn-label">复制链接</span>
          </button>
          <button id="copy-digest-md" class="btn-xs icon-label-btn" title="复制本期简报 Markdown" aria-label="复制本期简报 Markdown">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
            <span class="btn-label">复制 Markdown</span>
          </button>
        </div>
      </div>
      <div class="chip-bar" id="digest-type-chips">
        <button class="chip" data-ptype="day" aria-pressed="false">日报</button>
        <button class="chip" data-ptype="week" aria-pressed="true">周报</button>
        <button class="chip" data-ptype="month" aria-pressed="false">月报</button>
        <span class="chip-sep"></span>
        <div class="stepper">
          <button id="digest-prev" class="btn-xs" title="更早一期">‹</button>
          <button id="digest-period-btn" class="chip" aria-expanded="false">— ▾</button>
          <button id="digest-next" class="btn-xs" title="更新一期">›</button>
          <div id="digest-archive-pop" class="pop-menu" hidden></div>
        </div>
      </div>
      <div id="boot-skeleton" class="boot-skeleton" aria-hidden="true">
        <div class="sk-grid"><div class="sk-card"></div><div class="sk-card"></div><div class="sk-card"></div><div class="sk-card"></div></div>
        <div class="sk-box"></div>
        <div class="sk-box" style="height:180px"></div>
      </div>
      <div id="digest-kpis" class="kpi-grid"></div>
      <div id="digest-overview" class="digest-box" hidden></div>
      <div id="digest-themes-sec" hidden>
        <div class="digest-sec-head"><h2>核心主线</h2><span class="meta">以产业趋势与分化为主体，点击公司名查看档案</span></div>
        <div id="digest-themes" class="theme-grid"></div>
      </div>
      <div id="digest-structure" class="struct-grid" hidden></div>
      <div id="digest-bigtech" class="digest-box" hidden></div>
      <div id="digest-questions" class="digest-box" hidden></div>
      <div id="digest-highlights-head" class="digest-sec-head" hidden><h2>重点项目</h2><span id="digest-highlights-note" class="meta"></span></div>
      <div id="digest-highlights" class="cards" style="margin-bottom:18px"></div>
      <div id="digest-funding-box" class="digest-box" hidden></div>
      <p id="digest-empty" class="empty" hidden>尚未生成该周期简报，请先运行 python3 radar.py digest --period all。</p>
    </section>

    <section id="view-radar" hidden>
      <div class="search-wrap">
        <input id="site-search" class="search-input" type="search" placeholder="搜索公司名、旗下产品/版本、一句话定位、细分赛道、投资方…">
        <button id="search-clear" class="search-clear" hidden aria-label="清空搜索">×</button>
      </div>
      <div class="chip-bar" id="radar-row1">
        <button class="chip" data-dom="" aria-pressed="true">全部赛道</button>
        <button class="chip" data-dom="AI 硬件" aria-pressed="false">AI 硬件</button>
        <button class="chip" data-dom="AI 应用" aria-pressed="false">AI 应用</button>
        <span class="chip-sep"></span>
        <button class="chip" data-days="7" aria-pressed="false">近 7 天</button>
        <button class="chip" data-days="30" aria-pressed="true">近 30 天</button>
        <button class="chip" data-days="90" aria-pressed="false">近 90 天</button>
        <button class="chip" data-days="0" aria-pressed="false">全部时间</button>
        <button class="chip" data-days="custom" aria-pressed="false">自定义</button>
      </div>
      <div id="radar-custom-dates" class="date-range-row" hidden>
        <span>起止日期：</span>
        <input id="r-from" type="date">
        <span>至</span>
        <input id="r-to" type="date">
        <button id="r-date-clear" class="btn-xs">重置</button>
      </div>
      <div class="chip-bar" id="radar-row2">
        <span class="meta" style="margin-right:2px">市场：</span>
        <button class="chip" data-rmkt="" aria-pressed="true">全部市场</button>
        <button class="chip" data-rmkt="中国" aria-pressed="false">中国</button>
        <button class="chip" data-rmkt="美国" aria-pressed="false">美国</button>
        <button class="chip" data-rmkt="海外其他" aria-pressed="false">海外其他</button>
        <span class="chip-sep"></span>
        <span class="meta" style="margin-right:2px">主体：</span>
        <button class="chip" data-ent="创业团队" aria-pressed="false">创业团队</button>
        <button class="chip" data-ent="大厂新品" aria-pressed="false">大厂新品</button>
        <button class="chip" data-ent="开源项目" aria-pressed="false">开源项目</button>
      </div>
      <div class="chip-bar" id="radar-row3">
        <span class="meta" style="margin-right:2px">融资：</span>
        <button class="chip" data-rfund="" aria-pressed="true">全部</button>
        <button class="chip" data-rfund="funding" aria-pressed="false">已披露融资</button>
        <button class="chip" data-rfund="early" aria-pressed="false">早期轮次（种子～A轮）</button>
        <span class="chip-sep"></span>
        <button class="chip" data-fflag="featured" aria-pressed="false">本期重点</button>
      </div>
      <div class="chip-bar" id="radar-sector-bar">
        <span class="meta" style="margin-right:2px">细分：</span>
        <div id="radar-sector-chips" style="display:flex;gap:6px;flex-wrap:wrap"></div>
      </div>
      <div class="sub-bar">
        <div class="sub-left">
          <span id="radar-count" class="meta"></span>
          <button id="active-tag-pill" class="active-tag" hidden></button>
        </div>
        <div class="sub-right" style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
          <span class="meta">排序：</span>
          <div id="radar-sort-chips" style="display:flex;gap:4px">
            <button class="btn-xs" data-rsort="score" aria-pressed="true">综合关注度</button>
            <button class="btn-xs" data-rsort="date" aria-pressed="false">最新动态</button>
            <button class="btn-xs" data-rsort="funding" aria-pressed="false">融资优先</button>
          </div>
          <span class="chip-sep"></span>
          <div id="radar-layout-chips" style="display:flex;gap:4px">
            <button class="btn-xs" data-rlayout="list" aria-pressed="true">列表</button>
            <button class="btn-xs" data-rlayout="card" aria-pressed="false">卡片</button>
          </div>
        </div>
      </div>
      <div id="radar-feed"></div>
      <p id="radar-empty" class="empty" hidden>当前条件下暂无匹配公司，可尝试调整时间范围或清空多选条件。</p>
    </section>

    <section id="view-funding" hidden>
      <div class="page-head"><h1>资金流向</h1></div>
      <div class="notice">
        口径说明：以下汇总本雷达采集窗口内观测到的一级市场融资事件，用于观察资本在细分方向、轮次与产品形态上的分布，不代表全市场精确总额。金额保留原文表述。
      </div>
      <div class="chip-bar" id="funding-chips">
        <button class="chip" data-fdays="7" aria-pressed="false">近 7 天</button>
        <button class="chip" data-fdays="30" aria-pressed="true">近 30 天</button>
        <button class="chip" data-fdays="90" aria-pressed="false">近 90 天</button>
        <button class="chip" data-fdays="0" aria-pressed="false">全部时间</button>
        <button class="chip" data-fdays="custom" aria-pressed="false">自定义</button>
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
      <div id="funding-custom-dates" class="date-range-row" hidden>
        <span>起止日期：</span>
        <input id="f-from" type="date">
        <span>至</span>
        <input id="f-to" type="date">
        <button id="f-date-clear" class="btn-xs">重置</button>
      </div>
      <div class="sub-bar" style="margin-bottom:10px">
        <input id="fund-inv-q" type="search" placeholder="按投资方检索出手记录（如 红杉 / Sequoia / 奇绩）" style="max-width:340px;width:100%;height:34px;border-radius:999px;padding:0 14px;font-size:12.5px;border:1px solid var(--line-strong);background:var(--surface);outline:none">
        <span class="meta">点击下方任意投资方名称可查看该机构出手画像与联合投资人</span>
      </div>
      <div class="grid" id="funding-stats"></div>
      <div id="investor-profile" class="investor-card" hidden></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>日期</th><th>公司</th><th>细分赛道</th><th>市场</th><th>轮次</th><th>原文金额</th><th>投资方</th><th>产品形态与业务</th><th>来源</th></tr></thead>
          <tbody id="fund-rows"></tbody>
        </table>
      </div>
    </section>

    <section id="view-investors" hidden>
      <div class="page-head">
        <h1>机构追踪</h1>
        <span id="inv-page-count" class="meta"></span>
      </div>
      <div class="notice">
        基于已归并去重的样本融资事件统计活跃投资机构出手偏好（已合并常见中英文机构别名，并剔除非融资公告的孵化器批次贴）。点击任意机构查看其赛道偏好、轮次分布与联合出手记录。
      </div>
      <div class="chip-bar" id="investor-chips">
        <button class="chip" data-idays="30" aria-pressed="false">近 30 天</button>
        <button class="chip" data-idays="90" aria-pressed="false">近 90 天</button>
        <button class="chip" data-idays="0" aria-pressed="true">全部时间</button>
        <span class="chip-sep"></span>
        <button class="chip" data-imkt="" aria-pressed="true">全部市场</button>
        <button class="chip" data-imkt="中国" aria-pressed="false">中国</button>
        <button class="chip" data-imkt="美国" aria-pressed="false">美国</button>
        <button class="chip" data-imkt="海外其他" aria-pressed="false">海外其他</button>
        <span class="chip-sep"></span>
        <button class="chip" data-idom="" aria-pressed="true">全部赛道</button>
        <button class="chip" data-idom="AI 硬件" aria-pressed="false">AI 硬件</button>
        <button class="chip" data-idom="AI 应用" aria-pressed="false">AI 应用</button>
        <span class="chip-sep"></span>
        <button class="chip" data-itype="" aria-pressed="true">全部类型</button>
        <button class="chip" data-itype="VC / 财务机构" aria-pressed="false">VC</button>
        <button class="chip" data-itype="CVC / 大厂战投" aria-pressed="false">CVC / 大厂战投</button>
        <button class="chip" data-itype="国资与引导基金" aria-pressed="false">国资与引导基金</button>
      </div>
      <div class="sub-bar" style="margin-bottom:12px;justify-content:flex-start;gap:10px">
        <input id="inv-page-search" type="search" placeholder="搜索投资机构（如 a16z / 红杉中国 / Sequoia / 高瓴 / 奇绩）" style="max-width:380px;width:100%;height:36px;border-radius:999px;padding:0 14px;font-size:13px;border:1px solid var(--line-strong);background:var(--surface);outline:none">
        <button id="inv-back-btn" class="btn-xs" style="height:36px;padding:0 14px;border-radius:999px;white-space:nowrap" hidden>← 返回机构榜单</button>
      </div>
      <div id="inv-detail-wrap" hidden>
        <div id="inv-detail-profile" class="investor-card"></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>日期</th><th>公司</th><th>细分赛道</th><th>市场</th><th>轮次</th><th>原文金额</th><th>联合投资方</th><th>业务摘要</th><th>来源</th></tr></thead>
            <tbody id="inv-detail-rows"></tbody>
          </table>
        </div>
      </div>
      <div id="inv-board-grid" class="inv-grid"></div>
      <p id="inv-board-empty" class="empty" hidden>当前筛选下暂无匹配的投资机构记录。</p>
    </section>

    <section id="view-watched" hidden>
      <div class="page-head"><h1>我的关注</h1><span id="watched-count" class="meta"></span></div>
      <div id="watched-login-banner" class="auth-banner" hidden>
        <span id="watched-login-text">当前关注仅保存在本机浏览器，登录后可跨设备云端同步。</span>
        <button id="watched-login-btn" class="btn-xs" aria-pressed="true">邮箱登录</button>
      </div>
      <div id="watched-list" class="cards"></div>
      <p id="watched-empty" class="empty" hidden>还没有关注或标为“值得跟进”的公司。点击项目卡片右上角「关注」即可加入追踪列表。</p>
    </section>

    <section id="view-sources" hidden>
      <div class="page-head">
        <h1 id="sources-title">收录信源</h1>
        <span id="gen-time" class="meta"></span>
      </div>
      <div id="sources-public-grid" class="src-list-wrap" hidden></div>
      <div class="grid" id="llm-stats" hidden></div>
      <div id="sources-local-table" class="table-wrap" hidden>
        <table>
          <thead><tr><th>信源</th><th>类型</th><th>状态</th><th>时间跨度</th><th>累计采集</th><th>粗筛保留</th><th>粗筛淘汰</th><th>入库公司</th><th>备注 / 错误</th></tr></thead>
          <tbody id="source-rows"></tbody>
        </table>
      </div>
    </section>

    <section id="view-settings" hidden>
      <div class="page-head"><h1>设置</h1></div>
      <div class="settings-grid">
        <div id="setting-account-group" class="setting-group" hidden>
          <div class="setting-group-title">账号</div>
          <div class="setting-card">
            <div id="setting-logged-out-row" class="setting-row">
              <div class="setting-title">未登录</div>
              <button id="setting-login-btn" class="chip" aria-pressed="true">邮箱登录</button>
            </div>
            <div id="setting-email-row" class="setting-row" hidden>
              <div class="setting-title">邮箱</div>
              <span id="setting-account-email" class="setting-desc"></span>
            </div>
            <div id="setting-name-row" class="setting-row" hidden>
              <div class="setting-title">昵称</div>
              <div class="setting-name-wrap">
                <input id="setting-name-input" type="text" maxlength="24" placeholder="输入昵称">
                <button id="setting-name-save" class="chip">保存</button>
              </div>
            </div>
            <div id="setting-logout-row" class="setting-row" hidden>
              <div class="setting-title">退出当前账号</div>
              <button id="setting-logout-btn" class="chip">退出登录</button>
            </div>
          </div>
        </div>

        <div class="setting-group">
          <div class="setting-group-title">偏好</div>
          <div class="setting-card">
            <div class="setting-row">
              <div class="setting-title">外观</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button class="chip theme-chip" data-set-theme="system" aria-pressed="true"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/></svg>跟随系统</button>
                <button class="chip theme-chip" data-set-theme="light" aria-pressed="false"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>浅色</button>
                <button class="chip theme-chip" data-set-theme="dark" aria-pressed="false"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>深色</button>
              </div>
            </div>
            <div class="setting-row">
              <div class="setting-title">密度</div>
              <div style="display:flex;gap:6px">
                <button class="chip" data-set-density="comfortable" aria-pressed="true">舒适卡片</button>
                <button class="chip" data-set-density="compact" aria-pressed="false">紧凑列表</button>
              </div>
            </div>
            <div class="setting-row">
              <div class="setting-title">默认时间</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button class="chip" data-set-days="7" aria-pressed="false">近 7 天</button>
                <button class="chip" data-set-days="30" aria-pressed="true">近 30 天</button>
                <button class="chip" data-set-days="90" aria-pressed="false">近 90 天</button>
                <button class="chip" data-set-days="0" aria-pressed="false">全部</button>
              </div>
            </div>
            <div class="setting-row">
              <div class="setting-title">默认主体</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button class="chip" data-set-ent="创业团队" aria-pressed="false">创业团队</button>
                <button class="chip" data-set-ent="大厂新品" aria-pressed="false">大厂新品</button>
                <button class="chip" data-set-ent="开源项目" aria-pressed="false">开源项目</button>
              </div>
            </div>
            <div id="setting-noise-card" class="setting-row" hidden>
              <div class="setting-title">隐藏已标噪音</div>
              <button id="set-hide-noise" class="chip" aria-pressed="true">已开启</button>
            </div>
            <div id="setting-tools-card" class="setting-row" hidden>
              <div class="setting-title">本地反馈备份</div>
              <button id="export-fb" class="btn-xs" hidden>导出 JSON</button>
            </div>
          </div>
        </div>

        <div class="setting-group">
          <div class="setting-group-title">关于</div>
          <div class="setting-card">
            <button class="setting-nav-row" data-view="agent">
              <span>Agent 接入</span><span class="setting-nav-arrow">›</span>
            </button>
            <button class="setting-nav-row" data-view="sources">
              <span style="display:inline-flex;align-items:center;gap:6px"><span id="nav-sources-label">收录信源</span><span id="src-err-dot" class="err-dot" hidden title="存在采集失败信源"></span></span>
              <span class="setting-nav-arrow">›</span>
            </button>
            <button id="setting-feedback-btn" class="setting-nav-row">
              <span>意见反馈</span><span class="setting-nav-arrow">›</span>
            </button>
            <a class="setting-nav-row" href="https://github.com/Lucas-learner/VentureAtlas" target="_blank" rel="noopener">
              <span>GitHub</span><span class="setting-nav-arrow">↗</span>
            </a>
          </div>
        </div>
      </div>
    </section>

    <section id="view-agent" hidden>
      <div class="page-head">
        <h1>把投迹接进你的 AI</h1>
      </div>
      <p class="meta" style="margin:-6px 0 6px;font-size:13.5px">匿名只读、免 Key，每日 08:30 更新。按工具任选一种：</p>
      <div class="agent-tabs" id="agent-tabs">
        <button class="agent-tab" data-atab="skill" aria-pressed="true">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px"><strong style="font-size:14.5px">Agent Skill</strong><span class="pill pill-feat">推荐</span></div>
          <span class="meta">装一次，以后直接用大白话问</span>
          <span class="meta">Claude Code · Codex · Gemini CLI · Cursor</span>
        </button>
        <button class="agent-tab" data-atab="rss" aria-pressed="false">
          <strong style="font-size:14.5px">RSS 订阅</strong>
          <span class="meta">用阅读器或工作流自动追更</span>
          <span class="meta">Folo · Reeder · n8n · Dify</span>
        </button>
        <button class="agent-tab" data-atab="api" aria-pressed="false">
          <strong style="font-size:14.5px">JSON / Markdown</strong>
          <span class="meta">匿名 GET，给脚本或任意 AI 直读</span>
          <span class="meta">ChatGPT · Kimi · Python · curl</span>
        </button>
      </div>

      <div id="agent-panel-skill">
        <div class="digest-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong>方式一：装成长期 Skill（发给你的 Agent 即可）</strong>
            <button class="btn-xs" data-copy-target="skill-install-prompt">复制提示词</button>
          </div>
          <p class="meta" style="margin:6px 0 0">把下面这段话直接发给 Claude Code、Codex、Gemini CLI 或 Cursor，它会自动读取规范并在需要时拉取最新简报与项目库。</p>
          <pre id="skill-install-prompt" class="code-block">请读取并安装投迹（Venture Atlas）Skill：https://atlas.zhang.sarl/skill/SKILL.md
装好后开启新会话，试着回答：“投迹本周周报的核心主线和代表项目有哪些？”</pre>
        </div>
        <div class="digest-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong>方式二：不装 Skill，直接让带联网的 AI 读取</strong>
            <button class="btn-xs" data-copy-target="ai-direct-prompt">复制提示词</button>
          </div>
          <pre id="ai-direct-prompt" class="code-block">请先阅读 https://atlas.zhang.sarl/llms.txt 了解数据结构，然后结合 https://atlas.zhang.sarl/digests/week-latest.md 回答我的问题。</pre>
        </div>
        <div class="digest-box">
          <div style="font-weight:600;margin-bottom:8px">可以这样直接提问</div>
          <div style="display:grid;gap:8px">
            <div class="sample-q"><span>投迹本周周报的核心主线是什么？中美有哪些差异？</span><button class="btn-xs" data-copy-text="投迹本周周报的核心主线是什么？中美有哪些差异？">复制</button></div>
            <div class="sample-q"><span>近 30 天「具身与机器人」赛道里有哪些拿了融资的中国创业公司？</span><button class="btn-xs" data-copy-text="近 30 天「具身与机器人」赛道里有哪些拿了融资的中国创业公司？">复制</button></div>
            <div class="sample-q"><span>本周大厂在随身硬件和 Agent 上有哪些动作？给初创留了什么窗口？</span><button class="btn-xs" data-copy-text="本周大厂在随身硬件和 Agent 上有哪些动作？给初创留了什么窗口？">复制</button></div>
          </div>
        </div>
      </div>

      <div id="agent-panel-rss" hidden>
        <div class="digest-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong>RSS 2.0 订阅源（日 / 周 / 月简报）</strong>
            <button class="btn-xs" data-copy-text="https://atlas.zhang.sarl/feed.xml">复制地址</button>
          </div>
          <pre class="code-block">https://atlas.zhang.sarl/feed.xml</pre>
          <p class="meta" style="margin:10px 0 0">包含最近 15 期日报、周报与月报的结构化摘要，每条自动链回对应简报页面，可直接放入 Folo、Reeder、Inoreader 或 n8n / Dify 触发器。</p>
        </div>
      </div>

      <div id="agent-panel-api" hidden>
        <div class="digest-box">
          <div style="font-weight:600;margin-bottom:6px">公开静态端点（全部 HTTP GET · 无需鉴权）</div>
          <div class="ep-row">
            <div><div><strong>/llms.txt</strong></div><div class="meta">给大模型与 Agent 读的站点导航和字段说明</div></div>
            <button class="btn-xs" data-copy-text="https://atlas.zhang.sarl/llms.txt">复制地址</button>
          </div>
          <div class="ep-row">
            <div><div><strong>/digests/week-latest.md</strong></div><div class="meta">最新一期周报纯 Markdown（最省 Token；另有 day-latest.md / month-latest.md）</div></div>
            <button class="btn-xs" data-copy-text="https://atlas.zhang.sarl/digests/week-latest.md">复制地址</button>
          </div>
          <div class="ep-row">
            <div><div><strong>/api/digests.json</strong></div><div class="meta">最近多期日报、周报、月报结构化 JSON</div></div>
            <button class="btn-xs" data-copy-text="https://atlas.zhang.sarl/api/digests.json">复制地址</button>
          </div>
          <div class="ep-row">
            <div><div><strong>/api/latest.json</strong></div><div class="meta">全量项目卡、融资事件、公开信源与简报（已剔除私人备注与内部日志）</div></div>
            <button class="btn-xs" data-copy-text="https://atlas.zhang.sarl/api/latest.json">复制地址</button>
          </div>
        </div>
        <div class="digest-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong>Python / curl 快速取数</strong>
            <button class="btn-xs" data-copy-target="api-code-sample">复制代码</button>
          </div>
          <pre id="api-code-sample" class="code-block">curl -s https://atlas.zhang.sarl/digests/week-latest.md
curl -s https://atlas.zhang.sarl/api/latest.json | python3 -c "import sys,json; d=json.load(sys.stdin); print(len(d['projects']), '家项目,', len(d['funding']['events']), '笔融资')"</pre>
        </div>
      </div>

      <p class="meta">仅输出结构化摘要与原文外链，不分发第三方全文。</p>
    </section>

    <footer class="public-foot">
      <span>投迹 · 公开信源整理，仅供参考</span>
    </footer>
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
      <div class="drawer-actions">
        <button id="drawer-copy-link" class="drawer-icon-btn" title="复制公司链接" aria-label="复制公司链接">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
        </button>
        <button id="drawer-watch" class="drawer-icon-btn" title="关注" aria-label="关注" aria-pressed="false">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>
        </button>
        <button id="drawer-close" class="drawer-icon-btn" title="关闭档案" aria-label="关闭档案">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      </div>
    </div>
    <div id="drawer-links" class="meta"></div>
    <div class="drawer-section">
      <h3>产品概览</h3>
      <p id="drawer-oneliner" class="one-liner"></p>
      <p id="drawer-lead" class="lead"></p>
      <div id="drawer-openq" class="open-q" hidden></div>
    </div>
    <div id="drawer-facts-sec" class="drawer-section">
      <h3>核心事实</h3>
      <div id="drawer-facts" class="facts-card"></div>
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
    <div id="drawer-note-sec" class="drawer-section" hidden>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px">
        <h3 style="margin:0">我的笔记</h3>
        <span id="drawer-pub-note-status" class="meta"></span>
      </div>
      <textarea id="drawer-pub-note" rows="3" placeholder="记录判断、竞品对比或跟进要点…" style="width:100%;padding:10px 12px;border-radius:10px;border:1px solid var(--line-strong);background:var(--surface-soft);color:var(--ink);font:inherit;font-size:13px;line-height:1.55;resize:vertical;outline:none"></textarea>
    </div>
    <div id="drawer-memo-sec" class="drawer-section">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px">
        <h3 style="margin:0">初筛备忘录</h3>
        <div style="display:flex;gap:6px">
          <button id="drawer-memo-copy" class="btn-xs" hidden>复制备忘录</button>
          <button id="drawer-memo-gen" class="btn-xs" hidden>生成 1 页备忘录</button>
        </div>
      </div>
      <div id="drawer-memo-status" class="meta"></div>
      <div id="drawer-memo-body" class="memo-pre" hidden></div>
    </div>
    <div id="drawer-peers-sec" class="drawer-section" hidden>
      <h3>同赛道其他项目</h3>
      <div id="drawer-peers" class="peer-list"></div>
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

<div id="auth-modal" class="drawer-backdrop" hidden>
  <div class="modal-card" role="dialog" aria-modal="true" style="max-width:400px">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
      <strong>邮箱登录 · 同步关注</strong>
      <button id="auth-close" class="btn-xs">关闭</button>
    </div>
    <p class="meta" style="margin:0 0 12px;line-height:1.55">输入邮箱获取 6 位验证码，无需密码。登录后会自动合并本机已关注的项目，并在多设备间同步。</p>
    <div style="display:grid;gap:8px;margin-bottom:10px">
      <div style="display:flex;gap:6px">
        <input id="auth-email-input" type="email" placeholder="name@example.com" style="flex:1;height:36px;padding:0 12px;border-radius:8px;border:1px solid var(--line-strong);background:var(--surface)">
        <button id="auth-send-btn" class="btn-xs" style="white-space:nowrap;padding:0 12px">发验证码</button>
      </div>
      <input id="auth-code-input" type="text" inputmode="numeric" maxlength="6" placeholder="输入 6 位数字验证码" style="height:36px;padding:0 12px;border-radius:8px;border:1px solid var(--line-strong);background:var(--surface);letter-spacing:3px">
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
      <span id="auth-status" class="meta"></span>
      <button id="auth-verify-btn" aria-pressed="true">登录并同步</button>
    </div>
  </div>
</div>

<div id="feedback-modal" class="drawer-backdrop" hidden>
  <div class="modal-card" role="dialog" aria-modal="true" style="max-width:440px">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
      <strong>产品反馈与建议</strong>
      <button id="fb-close" class="btn-xs">关闭</button>
    </div>
    <p class="meta" style="margin:0 0 10px;line-height:1.55">遇到数据错误、功能建议或希望补充某类信源，欢迎直接留言，我们会定期整理迭代。</p>
    <textarea id="fb-msg-input" rows="4" placeholder="写下你的建议或问题…" style="width:100%;padding:10px 12px;border-radius:8px;border:1px solid var(--line-strong);background:var(--surface);font:inherit;font-size:13px;resize:vertical;margin-bottom:8px"></textarea>
    <input id="fb-email-input" type="email" placeholder="联系邮箱（可选，已登录自动带入）" style="width:100%;height:34px;padding:0 12px;border-radius:8px;border:1px solid var(--line-strong);background:var(--surface);font-size:12.5px;margin-bottom:10px">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
      <span id="fb-status" class="meta"></span>
      <button id="fb-submit-btn" aria-pressed="true">提交反馈</button>
    </div>
  </div>
</div>

<div id="atlas-toast" class="atlas-toast" hidden>
  <span id="atlas-toast-msg"></span>
  <button id="atlas-toast-btn" hidden>去登录</button>
</div>

<script id="atlas-data" type="application/json">__ATLAS_DATA__</script>
<script>
function bootAtlas(DATA) {
const IS_LOCAL = DATA.mode === 'local';
const FB_KEY = 'venture-atlas.feedback.v4';
const PREFS_KEY = 'venture-atlas.prefs.v1';

const DOMAIN_SECTORS = {
  'AI 硬件': ['具身与机器人', '穿戴与随身硬件', '世界模型与物理AI', '端侧与智能设备'],
  'AI 应用': ['企业工作流Agent', '垂直行业应用', 'Agent安全与配套', '消费与内容应用'],
};
const ALL_SECTORS = [...DOMAIN_SECTORS['AI 硬件'], ...DOMAIN_SECTORS['AI 应用']];

const defaultPrefs = {
  theme: 'system',
  density: 'comfortable',
  defaultDays: 30,
  defaultEntities: [],
  hideNoise: IS_LOCAL,
};
let prefs = { ...defaultPrefs };
try {
  const saved = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
  if (saved && typeof saved === 'object') prefs = { ...defaultPrefs, ...saved };
} catch {}

function savePrefs(patch) {
  prefs = { ...prefs, ...patch };
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch {}
  applyPrefsToUI();
  renderAll();
}

const root = document.documentElement;
const sysDarkMQ = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
function applyPrefsToUI() {
  const isDark = prefs.theme === 'dark' || (prefs.theme === 'system' && sysDarkMQ && sysDarkMQ.matches);
  if (isDark) root.setAttribute('data-theme', 'dark');
  else root.removeAttribute('data-theme');
  for (const b of document.querySelectorAll('[data-set-theme]')) {
    b.setAttribute('aria-pressed', String(b.dataset.setTheme === prefs.theme));
  }
  for (const b of document.querySelectorAll('[data-set-density]')) {
    b.setAttribute('aria-pressed', String(b.dataset.setDensity === prefs.density));
  }
  for (const b of document.querySelectorAll('[data-set-days]')) {
    b.setAttribute('aria-pressed', String(parseInt(b.dataset.setDays, 10) === prefs.defaultDays));
  }
  const entSet = new Set(prefs.defaultEntities || []);
  for (const b of document.querySelectorAll('[data-set-ent]')) {
    b.setAttribute('aria-pressed', String(entSet.has(b.dataset.setEnt)));
  }
  const hn = document.getElementById('set-hide-noise');
  hn.setAttribute('aria-pressed', String(Boolean(prefs.hideNoise)));
  hn.textContent = prefs.hideNoise ? '已开启' : '已关闭';
}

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
  document.getElementById('setting-tools-card').hidden = false;
  document.getElementById('export-fb').hidden = false;
  document.getElementById('setting-noise-card').hidden = false;
  document.getElementById('nav-sources-label').textContent = '信源状态';
}

const authState = { checked: false, available: false, authenticated: false, email: '', display_name: '', watchlist: {}, promptedToast: false };
let toastTimer = null;
function showToast(msg, withLoginBtn = false) {
  const box = document.getElementById('atlas-toast');
  const mEl = document.getElementById('atlas-toast-msg');
  const bEl = document.getElementById('atlas-toast-btn');
  if (!box || !mEl || !bEl) return;
  mEl.textContent = msg;
  bEl.hidden = !withLoginBtn;
  box.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, 5000);
}

function syncAuthUI() {
  const openBtn = document.getElementById('open-auth');
  const userEntry = document.getElementById('auth-user-entry');
  const userNameEl = document.getElementById('auth-user-name');
  const banner = document.getElementById('watched-login-banner');
  const bText = document.getElementById('watched-login-text');
  const bBtn = document.getElementById('watched-login-btn');
  const sGroup = document.getElementById('setting-account-group');
  const sOutRow = document.getElementById('setting-logged-out-row');
  const sEmailRow = document.getElementById('setting-email-row');
  const sEmailVal = document.getElementById('setting-account-email');
  const sNameRow = document.getElementById('setting-name-row');
  const sNameInput = document.getElementById('setting-name-input');
  const sLogoutRow = document.getElementById('setting-logout-row');
  if (IS_LOCAL || !authState.available) {
    if (openBtn) openBtn.hidden = true;
    if (userEntry) userEntry.hidden = true;
    if (banner) banner.hidden = true;
    if (sGroup) sGroup.hidden = true;
    return;
  }
  if (sGroup) sGroup.hidden = false;
  if (authState.authenticated) {
    const shortName = authState.display_name || (authState.email.split('@')[0] || authState.email);
    if (openBtn) openBtn.hidden = true;
    if (userEntry) { userEntry.hidden = false; userEntry.title = authState.email; }
    if (userNameEl) userNameEl.textContent = shortName;
    if (sOutRow) sOutRow.hidden = true;
    if (sEmailRow) sEmailRow.hidden = false;
    if (sEmailVal) sEmailVal.textContent = authState.email;
    if (sNameRow) sNameRow.hidden = false;
    if (sNameInput && document.activeElement !== sNameInput) {
      sNameInput.value = authState.display_name || '';
      sNameInput.placeholder = (authState.email.split('@')[0] || '输入昵称');
    }
    if (sLogoutRow) sLogoutRow.hidden = false;
    if (banner) {
      banner.hidden = false;
      bText.textContent = `已登录 ${shortName} · 关注清单云端同步`;
      bBtn.hidden = true;
    }
  } else {
    if (openBtn) openBtn.hidden = false;
    if (userEntry) userEntry.hidden = true;
    if (sOutRow) sOutRow.hidden = false;
    if (sEmailRow) sEmailRow.hidden = true;
    if (sNameRow) sNameRow.hidden = true;
    if (sLogoutRow) sLogoutRow.hidden = true;
    if (banner) {
      banner.hidden = false;
      bText.textContent = '当前关注暂存在本机浏览器，登录后可跨设备云端同步。';
      bBtn.hidden = false;
    }
  }
}

async function initPublicAuth() {
  if (IS_LOCAL || location.protocol === 'file:') return;
  try {
    const res = await fetch('/api/user/me', { credentials: 'same-origin' });
    if (!res.ok) return;
    const data = await res.json();
    authState.available = true;
    authState.checked = true;
    authState.authenticated = Boolean(data.authenticated);
    authState.email = data.email || '';
    authState.display_name = data.display_name || '';
    authState.watchlist = data.watchlist || {};
    syncAuthUI();
    renderAll();
  } catch {}
}

function getFb(pid) {
  const base = { watched: false, relevance: '', card_issue: false, note: '' };
  if (IS_LOCAL) return { ...base, ...serverFb[pid] };
  const mergeRedirected = (store) => {
    let acc = store && store[pid] ? { ...store[pid] } : null;
    const redirs = DATA.redirects || {};
    for (const [oldId, newId] of Object.entries(redirs)) {
      if (newId === pid && store && store[oldId]) {
        const prev = store[oldId];
        acc = acc ? { ...prev, ...acc, watched: Boolean(acc.watched || prev.watched), note: acc.note || prev.note || '' } : { ...prev };
      }
    }
    return acc || {};
  };
  if (authState.authenticated) return { ...base, ...mergeRedirected(localStore), ...mergeRedirected(authState.watchlist) };
  return { ...base, ...mergeRedirected(localStore) };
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
  } else if (authState.authenticated) {
    if (next.watched) authState.watchlist[pid] = { watched: true, note: next.note || '', updated_at: next.updated_at };
    else delete authState.watchlist[pid];
    try {
      const res = await fetch('/api/user/watchlist', {
        method: 'PUT',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ project_id: pid, watched: Boolean(next.watched), note: next.note || '' }),
      });
      if (res.ok) {
        const d = await res.json();
        if (d.watchlist) authState.watchlist = d.watchlist;
      }
    } catch {}
  } else {
    localStore[pid] = next;
    try { localStorage.setItem(FB_KEY, JSON.stringify(localStore)); } catch {}
    if (authState.available && patch.watched && !authState.promptedToast) {
      authState.promptedToast = true;
      showToast('已暂存至本机 · 邮箱登录可跨设备同步关注', true);
    }
  }
  renderAll();
}

const authModal = document.getElementById('auth-modal');
function openAuthModal() {
  if (!authModal) return;
  document.getElementById('auth-status').textContent = '';
  authModal.hidden = false;
  document.getElementById('auth-email-input').focus();
}
const openAuthBtn = document.getElementById('open-auth');
if (openAuthBtn) openAuthBtn.onclick = openAuthModal;
const watchedLoginBtn = document.getElementById('watched-login-btn');
if (watchedLoginBtn) watchedLoginBtn.onclick = openAuthModal;
const toastLoginBtn = document.getElementById('atlas-toast-btn');
if (toastLoginBtn) toastLoginBtn.onclick = () => { document.getElementById('atlas-toast').hidden = true; openAuthModal(); };
const authCloseBtn = document.getElementById('auth-close');
if (authCloseBtn) authCloseBtn.onclick = () => { authModal.hidden = true; };
if (authModal) authModal.onclick = e => { if (e.target === authModal) authModal.hidden = true; };

let sendCooldown = 0;
let sendTimer = null;
const authSendBtn = document.getElementById('auth-send-btn');
if (authSendBtn) {
  authSendBtn.onclick = async () => {
    if (sendCooldown > 0) return;
    const email = document.getElementById('auth-email-input').value.trim();
    const st = document.getElementById('auth-status');
    if (!email) { st.textContent = '请先输入邮箱地址'; return; }
    st.textContent = '正在发送验证码…';
    try {
      const res = await fetch('/api/user/send-code', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ email }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || '发送失败');
      st.textContent = '验证码已发送，请查收邮件（10 分钟内有效）';
      sendCooldown = 60;
      authSendBtn.textContent = `${sendCooldown}s`;
      if (sendTimer) clearInterval(sendTimer);
      sendTimer = setInterval(() => {
        sendCooldown -= 1;
        if (sendCooldown <= 0) {
          clearInterval(sendTimer);
          authSendBtn.textContent = '发验证码';
        } else {
          authSendBtn.textContent = `${sendCooldown}s`;
        }
      }, 1000);
      document.getElementById('auth-code-input').focus();
    } catch (err) {
      st.textContent = err.message;
    }
  };
}

const authVerifyBtn = document.getElementById('auth-verify-btn');
if (authVerifyBtn) {
  authVerifyBtn.onclick = async () => {
    const email = document.getElementById('auth-email-input').value.trim();
    const code = document.getElementById('auth-code-input').value.trim();
    const st = document.getElementById('auth-status');
    if (!email || !code) { st.textContent = '请填写邮箱与 6 位验证码'; return; }
    st.textContent = '正在验证…';
    try {
      const res = await fetch('/api/user/verify-code', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ email, code }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || '验证失败');
      authState.authenticated = true;
      authState.email = d.email || email;
      authState.display_name = d.display_name || '';
      authState.watchlist = d.watchlist || {};

      const localItems = Object.entries(localStore)
        .filter(([, v]) => v && v.watched)
        .map(([pid, v]) => ({ project_id: pid, watched: true, note: v.note || '' }));
      if (localItems.length) {
        const mr = await fetch('/api/user/watchlist/merge', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ items: localItems }),
        });
        if (mr.ok) {
          const md = await mr.json();
          if (md.watchlist) authState.watchlist = md.watchlist;
        }
      }
      authModal.hidden = true;
      syncAuthUI();
      renderAll();
      showToast(`欢迎回来，${authState.email} · 关注已同步`, false);
    } catch (err) {
      st.textContent = err.message;
    }
  };
}

const doLogout = async () => {
  try { await fetch('/api/user/logout', { method: 'POST', credentials: 'same-origin' }); } catch {}
  authState.authenticated = false;
  authState.email = '';
  authState.display_name = '';
  authState.watchlist = {};
  syncAuthUI();
  renderAll();
  showToast('已退出登录', false);
};
const settingLogoutBtn = document.getElementById('setting-logout-btn');
if (settingLogoutBtn) settingLogoutBtn.onclick = doLogout;
const settingLoginBtn = document.getElementById('setting-login-btn');
if (settingLoginBtn) settingLoginBtn.onclick = openAuthModal;
const settingNameSave = document.getElementById('setting-name-save');
if (settingNameSave) {
  settingNameSave.onclick = async () => {
    const inp = document.getElementById('setting-name-input');
    const name = (inp ? inp.value : '').trim();
    try {
      const res = await fetch('/api/user/profile', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ display_name: name }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || '保存失败');
      authState.display_name = d.display_name || '';
      syncAuthUI();
      showToast('已更新昵称', false);
    } catch (err) {
      showToast(err.message || '保存失败', false);
    }
  };
}

const fbModal = document.getElementById('feedback-modal');
const openFeedbackModal = () => {
  if (!fbModal) return;
  document.getElementById('fb-status').textContent = '';
  const em = document.getElementById('fb-email-input');
  if (em && !em.value && authState.email) em.value = authState.email;
  fbModal.hidden = false;
  document.getElementById('fb-msg-input').focus();
};
const settingFbBtn = document.getElementById('setting-feedback-btn');
if (settingFbBtn && fbModal) {
  settingFbBtn.onclick = openFeedbackModal;
  document.getElementById('fb-close').onclick = () => { fbModal.hidden = true; };
  fbModal.onclick = e => { if (e.target === fbModal) fbModal.hidden = true; };
  document.getElementById('fb-submit-btn').onclick = async () => {
    const msg = document.getElementById('fb-msg-input').value.trim();
    const email = document.getElementById('fb-email-input').value.trim();
    const st = document.getElementById('fb-status');
    if (msg.length < 2) { st.textContent = '请至少输入 2 个字'; return; }
    st.textContent = '提交中…';
    try {
      const res = await fetch('/api/user/feedback', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ message: msg, email, page_view: activeView }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || '提交失败');
      document.getElementById('fb-msg-input').value = '';
      fbModal.hidden = true;
      showToast('感谢反馈，已收到并记录', false);
    } catch (err) {
      st.textContent = err.message;
    }
  };
}

document.getElementById('gen-time').textContent = '每日 08:30 更新 · 最近更新 ' + DATA.generated_at.slice(0, 16).replace('T', ' ');
if (IS_LOCAL && (DATA.sources || []).some(s => s.last_status === '失败')) {
  document.getElementById('src-err-dot').hidden = false;
}

// Navigation
function setHash(h) {
  try {
    if (h) history.replaceState(null, '', h);
    else if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  } catch {}
}

let activeView = 'digest';
function switchView(v, opts = {}) {
  activeView = v;
  for (const b of document.querySelectorAll('[data-view]')) {
    b.classList.toggle('active', b.dataset.view === v);
  }
  document.getElementById('view-digest').hidden = v !== 'digest';
  document.getElementById('view-radar').hidden = v !== 'radar';
  document.getElementById('view-funding').hidden = v !== 'funding';
  document.getElementById('view-investors').hidden = v !== 'investors';
  document.getElementById('view-watched').hidden = v !== 'watched';
  document.getElementById('view-sources').hidden = v !== 'sources';
  document.getElementById('view-agent').hidden = v !== 'agent';
  document.getElementById('view-settings').hidden = v !== 'settings';
  if (!opts.keepHash && v !== 'digest') setHash('#view=' + v);
  renderAll();
}
for (const b of document.querySelectorAll('[data-view]')) {
  b.onclick = () => {
    if (b.dataset.view === 'investors' && state.isel) state.isel = '';
    switchView(b.dataset.view);
  };
}

for (const b of document.querySelectorAll('#agent-tabs [data-atab]')) {
  b.onclick = () => {
    const t = b.dataset.atab;
    for (const x of document.querySelectorAll('#agent-tabs [data-atab]')) x.setAttribute('aria-pressed', String(x === b));
    document.getElementById('agent-panel-skill').hidden = t !== 'skill';
    document.getElementById('agent-panel-rss').hidden = t !== 'rss';
    document.getElementById('agent-panel-api').hidden = t !== 'api';
  };
}
for (const b of document.querySelectorAll('[data-copy-text], [data-copy-target]')) {
  b.onclick = () => {
    const txt = b.dataset.copyTarget
      ? (document.getElementById(b.dataset.copyTarget)?.textContent || '')
      : (b.dataset.copyText || '');
    if (navigator.clipboard && txt) navigator.clipboard.writeText(txt).catch(() => {});
    const old = b.textContent;
    b.textContent = '已复制';
    setTimeout(() => { b.textContent = old; }, 1500);
  };
}

// Filters state (zero dropdowns)
const state = {
  query: '', domain: '', market: '', fundFilter: '',
  entities: new Set(prefs.defaultEntities || []),
  focusFlags: new Set(),
  sectors: new Set(),
  days: String(prefs.defaultDays), from: '', to: '',
  sourceTag: '',
  rsort: 'score', rlayout: 'list', rlimit: 100,
  fdays: String(prefs.defaultDays), ffrom: '', fto: '', fdom: '', fmkt: '', finv: '', finvQ: '',
  idays: '0', imkt: '', idom: '', itype: '', isearch: '', isel: '',
  openPid: '', ptype: 'week', pkey: '',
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

function syncRadarFilterChips() {
  for (const b of document.querySelectorAll('#radar-row1 [data-dom]')) {
    b.setAttribute('aria-pressed', String(b.dataset.dom === state.domain));
  }
  for (const b of document.querySelectorAll('#radar-row1 [data-days]')) {
    b.setAttribute('aria-pressed', String(b.dataset.days === state.days));
  }
  document.getElementById('radar-custom-dates').hidden = state.days !== 'custom';
  for (const b of document.querySelectorAll('#radar-row2 [data-rmkt]')) {
    b.setAttribute('aria-pressed', String(b.dataset.rmkt === state.market));
  }
  for (const b of document.querySelectorAll('#radar-row2 [data-ent]')) {
    b.setAttribute('aria-pressed', String(state.entities.has(b.dataset.ent)));
  }
  for (const b of document.querySelectorAll('#radar-row3 [data-rfund]')) {
    b.setAttribute('aria-pressed', String(b.dataset.rfund === state.fundFilter));
  }
  for (const b of document.querySelectorAll('#radar-row3 [data-fflag]')) {
    b.setAttribute('aria-pressed', String(state.focusFlags.has(b.dataset.fflag)));
  }
  const secList = state.domain ? (DOMAIN_SECTORS[state.domain] || ALL_SECTORS) : ALL_SECTORS;
  const secWrap = document.getElementById('radar-sector-chips');
  secWrap.innerHTML = '';
  for (const sec of secList) {
    const btn = document.createElement('button');
    btn.className = 'chip';
    btn.textContent = sec;
    btn.setAttribute('aria-pressed', String(state.sectors.has(sec)));
    btn.onclick = () => {
      if (state.sectors.has(sec)) state.sectors.delete(sec); else state.sectors.add(sec);
      syncRadarFilterChips();
      renderRadar();
    };
    secWrap.appendChild(btn);
  }
}

for (const b of document.querySelectorAll('#radar-row1 [data-dom]')) {
  b.onclick = () => {
    state.domain = b.dataset.dom;
    if (state.domain) {
      const allowed = new Set(DOMAIN_SECTORS[state.domain] || []);
      for (const s of [...state.sectors]) if (!allowed.has(s)) state.sectors.delete(s);
    }
    syncRadarFilterChips();
    renderRadar();
  };
}
for (const b of document.querySelectorAll('#radar-row1 [data-days]')) {
  b.onclick = () => {
    state.days = b.dataset.days;
    syncRadarFilterChips();
    renderRadar();
  };
}
document.getElementById('r-from').onchange = e => { state.from = e.target.value; renderRadar(); };
document.getElementById('r-to').onchange = e => { state.to = e.target.value; renderRadar(); };
document.getElementById('r-date-clear').onclick = () => {
  state.from = ''; state.to = '';
  document.getElementById('r-from').value = '';
  document.getElementById('r-to').value = '';
  state.days = String(prefs.defaultDays);
  syncRadarFilterChips();
  renderRadar();
};

for (const b of document.querySelectorAll('#radar-row2 [data-rmkt]')) {
  b.onclick = () => {
    state.market = b.dataset.rmkt;
    state.rlimit = 100;
    syncRadarFilterChips();
    renderRadar();
  };
}
for (const b of document.querySelectorAll('#radar-row2 [data-ent]')) {
  b.onclick = () => {
    const val = b.dataset.ent;
    if (state.entities.has(val)) state.entities.delete(val); else state.entities.add(val);
    state.rlimit = 100;
    syncRadarFilterChips();
    renderRadar();
  };
}
for (const b of document.querySelectorAll('#radar-row3 [data-rfund]')) {
  b.onclick = () => {
    state.fundFilter = b.dataset.rfund;
    state.rlimit = 100;
    syncRadarFilterChips();
    renderRadar();
  };
}
for (const b of document.querySelectorAll('#radar-row3 [data-fflag]')) {
  b.onclick = () => {
    const val = b.dataset.fflag;
    if (state.focusFlags.has(val)) state.focusFlags.delete(val); else state.focusFlags.add(val);
    state.rlimit = 100;
    syncRadarFilterChips();
    renderRadar();
  };
}

function setSourceFilter(value) {
  state.sourceTag = value;
  const pill = document.getElementById('active-tag-pill');
  if (value) {
    pill.textContent = '信源: ' + value + ' ×';
    pill.hidden = false;
  } else {
    pill.hidden = true;
  }
  renderRadar();
}
document.getElementById('active-tag-pill').onclick = () => setSourceFilter('');

// Funding chips + custom dates
function syncFundingChips() {
  for (const b of document.querySelectorAll('#funding-chips [data-fdays]')) {
    b.setAttribute('aria-pressed', String(b.dataset.fdays === state.fdays));
  }
  document.getElementById('funding-custom-dates').hidden = state.fdays !== 'custom';
  for (const b of document.querySelectorAll('#funding-chips [data-fdom]')) {
    b.setAttribute('aria-pressed', String(b.dataset.fdom === state.fdom));
  }
  for (const b of document.querySelectorAll('#funding-chips [data-fmkt]')) {
    b.setAttribute('aria-pressed', String(b.dataset.fmkt === state.fmkt));
  }
}
for (const btn of document.querySelectorAll('#funding-chips .chip')) {
  btn.onclick = () => {
    if ('fdays' in btn.dataset) state.fdays = btn.dataset.fdays;
    else if ('fdom' in btn.dataset) state.fdom = btn.dataset.fdom;
    else if ('fmkt' in btn.dataset) state.fmkt = btn.dataset.fmkt;
    syncFundingChips();
    renderFunding();
  };
}
document.getElementById('f-from').onchange = e => { state.ffrom = e.target.value; renderFunding(); };
document.getElementById('f-to').onchange = e => { state.fto = e.target.value; renderFunding(); };
document.getElementById('f-date-clear').onclick = () => {
  state.ffrom = ''; state.fto = '';
  document.getElementById('f-from').value = '';
  document.getElementById('f-to').value = '';
  state.fdays = String(prefs.defaultDays);
  syncFundingChips();
  renderFunding();
};

// Settings bindings
for (const b of document.querySelectorAll('[data-set-theme]')) {
  b.onclick = () => savePrefs({ theme: b.dataset.setTheme });
}
for (const b of document.querySelectorAll('[data-set-density]')) {
  b.onclick = () => savePrefs({ density: b.dataset.setDensity });
}
for (const b of document.querySelectorAll('[data-set-days]')) {
  b.onclick = () => {
    const d = parseInt(b.dataset.setDays, 10);
    state.days = String(d);
    state.fdays = String(d);
    savePrefs({ defaultDays: d });
    syncRadarFilterChips();
    syncFundingChips();
  };
}
for (const b of document.querySelectorAll('[data-set-ent]')) {
  b.onclick = () => {
    const s = new Set(prefs.defaultEntities || []);
    if (s.has(b.dataset.setEnt)) s.delete(b.dataset.setEnt); else s.add(b.dataset.setEnt);
    state.entities = new Set(s);
    savePrefs({ defaultEntities: [...s] });
    syncRadarFilterChips();
  };
}
document.getElementById('set-hide-noise').onclick = () => savePrefs({ hideNoise: !prefs.hideNoise });

function matchesDateFilter(dateStr, modeStr, fromStr, toStr) {
  const dt = (dateStr || '').slice(0, 10);
  if (!dt) return true;
  if (modeStr === 'custom') {
    if (fromStr && dt < fromStr) return false;
    if (toStr && dt > toStr) return false;
    return true;
  }
  const days = parseInt(modeStr, 10);
  if (!days || days <= 0) return true;
  const ref = new Date(DATA.reference_date + 'T00:00:00Z');
  const d = new Date(dt + 'T00:00:00Z');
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
  const isCompact = prefs.density === 'compact';
  el.className = 'card' + (isCompact ? ' compact' : '');
  const domPill = p.domain === 'AI 硬件' ? 'pill-hw' : 'pill-app';
  const featHtml = p.is_featured && p.featured_reasons && p.featured_reasons.length
    ? `<span class="pill pill-feat">重点 · ${esc(p.featured_reasons[0])}</span>` : '';
  const multiSrcHtml = p.source_count > 1
    ? `<span class="pill pill-soft">${p.source_count} 源报道</span>` : '';
  const srcTagsHtml = (p.sources || []).map(s => `<button class="pill pill-soft pill-btn src-tag" data-src="${esc(s)}">${esc(s)}</button>`).join('');

  const parentHtml = p.parent_company ? `<span class="pill pill-soft">${esc(p.parent_company)}</span>` : '';
  const fundLabel = p.has_funding
    ? ((p.latest_round && p.latest_round !== '未披露' ? p.latest_round : '含融资') + (p.latest_amount && p.latest_amount !== '未披露' ? ' · ' + p.latest_amount : ''))
    : '';
  const latestSigHtml = p.latest_signal && p.latest_signal.summary
    ? `<div class="radar-row-desc" style="margin-top:6px"><span class="latest-tag">最新 · ${esc((p.latest_signal.date || '').slice(5))}</span>${esc(p.latest_signal.summary)}</div>` : '';
  const prodsHtml = (p.products || []).length
    ? `<div class="radar-row-prods">旗下产品/版本：${esc(p.products.slice(0, 5).join(' · '))}</div>` : '';

  el.innerHTML = `
    <div class="card-top">
      <div class="pills">
        <span class="pill ${domPill}">${esc(p.domain)}</span>
        <button class="pill pill-soft pill-btn sec-tag" data-sec="${esc(p.sub_sector)}">${esc(p.sub_sector)}</button>
        <span class="pill pill-soft">${esc(p.entity_type)}</span>
        ${parentHtml}
        ${fundLabel ? `<span class="pill pill-fund">${esc(fundLabel)}</span>` : ''}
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
    ${latestSigHtml}
    ${prodsHtml}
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
  el.querySelector('.sec-tag').onclick = e => {
    e.stopPropagation();
    if (state.sectors.has(p.sub_sector)) state.sectors.delete(p.sub_sector); else state.sectors.add(p.sub_sector);
    if (activeView !== 'radar') switchView('radar');
    else { syncRadarFilterChips(); renderRadar(); }
  };
  for (const st of el.querySelectorAll('.src-tag')) {
    st.onclick = e => {
      e.stopPropagation();
      setSourceFilter(st.dataset.src);
      if (activeView !== 'radar') switchView('radar');
    };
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
    p.name, p.parent_company || '', ...(p.aliases || []), ...(p.products || []),
    p.one_liner, p.lead, p.sub_sector, p.market, ...(p.known_investors || []),
    ...(p.signals || []).map(s => s.summary + ' ' + (s.funding ? (s.funding.investors || []).join(' ') : '')),
  ].join(' ').toLowerCase();
  return hay.includes(q);
}

function projectScore(p) {
  let s = 0;
  if (p.entity_type === '创业团队') s += 14;
  else if (p.entity_type === '开源项目') s += 6;
  if (p.has_funding) s += 16;
  if (p.is_featured) s += 6;
  s += Math.min(20, Math.max(0, (p.source_count || 1) - 1) * 9);
  const d = (p.updated_at || p.first_seen || '').slice(0, 10);
  if (d && DATA.reference_date) {
    const diff = (new Date(DATA.reference_date + 'T00:00:00Z') - new Date(d + 'T00:00:00Z')) / 86400000;
    if (!isNaN(diff) && diff >= 0) s += Math.max(0, 18 - diff * 0.12);
  }
  return s;
}

function buildListRowElement(p) {
  const fb = getFb(p.id);
  const row = document.createElement('div');
  row.className = 'radar-row';
  const domPill = p.domain === 'AI 硬件' ? 'pill-hw' : 'pill-app';
  const latestFund = (p.signals || []).find(s => s.funding);
  const fundBadge = latestFund
    ? `<span class="pill pill-fund">${esc((latestFund.funding.round && latestFund.funding.round !== '未披露' ? latestFund.funding.round : '含融资') + (latestFund.funding.amount_raw && latestFund.funding.amount_raw !== '未披露' ? ' · ' + latestFund.funding.amount_raw : ''))}</span>`
    : (p.has_funding ? '<span class="pill pill-fund">含融资</span>' : '');
  const dt = (p.updated_at || p.first_seen || '').slice(0, 10);
  const parentTag = p.parent_company ? `<span class="pill pill-soft">${esc(p.parent_company)}</span>` : '';
  const latestSum = p.latest_signal && p.latest_signal.summary ? p.latest_signal.summary : '';
  const descHtml = latestSum && (p.products && p.products.length || (p.signals || []).length > 1)
    ? `<span class="latest-tag">最新</span>${esc(latestSum)}`
    : esc(p.one_liner || latestSum || p.lead || '');
  const prodsLine = (p.products || []).length
    ? `<div class="radar-row-prods">旗下产品/版本：${esc(p.products.slice(0, 4).join(' · '))}${p.products.length > 4 ? ` 等 ${p.products.length} 项` : ''}</div>`
    : '';
  row.innerHTML = `
    <div class="radar-row-main">
      <div class="radar-row-head">
        <span class="radar-row-name">${esc(p.name)}</span>
        <span class="pill ${domPill}">${esc(p.sub_sector)}</span>
        <span class="pill pill-soft">${esc(p.entity_type)}</span>
        ${parentTag}
        <span class="pill pill-soft">${esc(p.market)}</span>
        ${fundBadge}
        ${p.source_count > 1 ? `<span class="pill pill-soft">${p.source_count} 源</span>` : ''}
      </div>
      <div class="radar-row-desc">${descHtml}</div>
      ${prodsLine}
    </div>
    <div class="radar-row-side">
      <span class="meta" style="white-space:nowrap">${esc(dt)}</span>
      <button class="btn-xs btn-watch" aria-pressed="${fb.watched}">${fb.watched ? '已关注' : '关注'}</button>
    </div>
  `;
  row.onclick = () => openDrawer(p.id);
  row.querySelector('.btn-watch').onclick = e => { e.stopPropagation(); saveFb(p.id, { watched: !fb.watched }); };
  return row;
}

for (const b of document.querySelectorAll('#radar-sort-chips [data-rsort]')) {
  b.onclick = () => {
    state.rsort = b.dataset.rsort;
    state.rlimit = 100;
    for (const x of document.querySelectorAll('#radar-sort-chips [data-rsort]')) x.setAttribute('aria-pressed', String(x === b));
    renderRadar();
  };
}
for (const b of document.querySelectorAll('#radar-layout-chips [data-rlayout]')) {
  b.onclick = () => {
    state.rlayout = b.dataset.rlayout;
    for (const x of document.querySelectorAll('#radar-layout-chips [data-rlayout]')) x.setAttribute('aria-pressed', String(x === b));
    renderRadar();
  };
}

function renderRadar() {
  const hideNoise = IS_LOCAL && prefs.hideNoise;
  const matched = [];
  for (const p of DATA.projects) {
    const fb = getFb(p.id);
    if (hideNoise && fb.relevance === 'noise') continue;
    if (!matchesDateFilter(p.updated_at || p.first_seen, state.days, state.from, state.to)) continue;
    if (state.domain && p.domain !== state.domain) continue;
    if (state.market && p.market !== state.market) continue;
    if (state.entities.size && !state.entities.has(p.entity_type)) continue;
    if (state.fundFilter === 'funding' && !p.has_funding) continue;
    if (state.fundFilter === 'early' && !p.is_early_round) continue;
    if (state.focusFlags.has('featured') && !p.is_featured) continue;
    if (state.sectors.size && !state.sectors.has(p.sub_sector)) continue;
    if (state.sourceTag && !(p.sources || []).includes(state.sourceTag)) continue;
    if (!matchesSearch(p, state.query)) continue;
    matched.push(p);
  }

  const feed = document.getElementById('radar-feed');
  feed.innerHTML = '';

  if (state.rsort === 'date') {
    const sorted = matched.slice().sort((a, b) => ((b.updated_at || b.first_seen || '').localeCompare(a.updated_at || a.first_seen || '')) || (projectScore(b) - projectScore(a)));
    const visible = sorted.slice(0, state.rlimit);
    const byDay = new Map();
    for (const p of visible) {
      const day = (p.updated_at || p.first_seen || '').slice(0, 10) || '未知';
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day).push(p);
    }
    for (const day of [...byDay.keys()].sort((a, b) => b.localeCompare(a))) {
      const groupItems = byDay.get(day);
      const sec = document.createElement('div');
      sec.className = 'date-group';
      const wrapCls = state.rlayout === 'list' ? 'radar-list' : 'cards';
      sec.innerHTML = `<div class="date-head"><span>${esc(formatDateHeader(day))}</span><span class="meta">· ${groupItems.length} 家公司</span></div><div class="${wrapCls}"></div>`;
      const list = sec.querySelector('.' + wrapCls);
      for (const p of groupItems) list.appendChild(state.rlayout === 'list' ? buildListRowElement(p) : buildCardElement(p));
      feed.appendChild(sec);
    }
  } else {
    const sorted = matched.slice().sort((a, b) => {
      if (state.rsort === 'funding') {
        const fd = Number(Boolean(b.has_funding)) - Number(Boolean(a.has_funding));
        if (fd) return fd;
        return ((b.updated_at || '').localeCompare(a.updated_at || '')) || (projectScore(b) - projectScore(a));
      }
      return (projectScore(b) - projectScore(a)) || ((b.updated_at || '').localeCompare(a.updated_at || ''));
    });
    const visible = sorted.slice(0, state.rlimit);
    const wrap = document.createElement('div');
    wrap.className = state.rlayout === 'list' ? 'radar-list' : 'cards';
    for (const p of visible) wrap.appendChild(state.rlayout === 'list' ? buildListRowElement(p) : buildCardElement(p));
    feed.appendChild(wrap);
  }

  if (matched.length > state.rlimit) {
    const more = document.createElement('div');
    more.className = 'load-more-wrap';
    more.innerHTML = `<button class="chip">加载更多（已显示 ${state.rlimit} / ${matched.length} 家）</button>`;
    more.querySelector('button').onclick = () => { state.rlimit += 100; renderRadar(); };
    feed.appendChild(more);
  }

  document.getElementById('radar-count').textContent = `${matched.length} 家公司`;
  document.getElementById('radar-empty').hidden = matched.length !== 0;
}

// Company Profile Drawer
const drawerWrap = document.getElementById('company-drawer');
function openDrawer(pid) {
  const resolvedPid = (DATA.redirects && DATA.redirects[pid]) || pid;
  const p = DATA.projects.find(x => x.id === resolvedPid);
  if (!p) return;
  pid = p.id;
  state.openPid = pid;

  const domPill = p.domain === 'AI 硬件' ? 'pill-hw' : 'pill-app';
  document.getElementById('drawer-pills').innerHTML = `
    <span class="pill ${domPill}">${esc(p.domain)}</span>
    <span class="pill pill-soft">${esc(p.sub_sector)}</span>
    <span class="pill pill-soft">${esc(p.entity_type)}</span>
    ${p.parent_company ? `<span class="pill pill-soft">${esc(p.parent_company)}</span>` : ''}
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

  // Core Facts Card (100% deterministic from collected evidence)
  const factsEl = document.getElementById('drawer-facts');
  if (factsEl) {
    const factRows = [];
    if (p.latest_signal && p.latest_signal.summary) {
      factRows.push(`<div class="fact-row"><span class="fact-label">最新进展</span><div class="fact-val"><strong>${esc(p.latest_signal.date)}</strong> · ${esc(p.latest_signal.type)} · ${esc(p.latest_signal.summary)}</div></div>`);
    }
    const projFunds = (DATA.funding && DATA.funding.events ? DATA.funding.events : []).filter(e => e.project_id === p.id);
    if (projFunds.length === 1) {
      const fe = projFunds[0];
      factRows.push(`<div class="fact-row"><span class="fact-label">融资记录</span><div class="fact-val"><span class="pill pill-fund">${esc(fe.round)} · ${esc(fe.amount_raw)}</span> <span class="meta">${esc(fe.signal_date)}</span></div></div>`);
    } else if (projFunds.length > 1) {
      const roundsHtml = projFunds.map(fe => `<div><span class="pill pill-fund">${esc(fe.round)} · ${esc(fe.amount_raw)}</span> <span class="meta">${esc(fe.signal_date)}</span></div>`).join('');
      factRows.push(`<div class="fact-row"><span class="fact-label">融资记录</span><div class="fact-val fact-rounds"><span class="meta">样本内收录 ${projFunds.length} 轮（按原文披露列示）</span>${roundsHtml}</div></div>`);
    }
    if ((p.known_investors || []).length) {
      const invBtns = p.known_investors.map(inv => `<button class="pill pill-soft pill-btn drawer-inv-jump" data-inv="${esc(inv)}">${esc(inv)}</button>`).join('');
      factRows.push(`<div class="fact-row"><span class="fact-label">已知投资方</span><div class="fact-val pills">${invBtns}</div></div>`);
    }
    if ((p.products || []).length) {
      const prodPills = p.products.map(pr => `<span class="pill pill-soft">${esc(pr)}</span>`).join('');
      factRows.push(`<div class="fact-row"><span class="fact-label">旗下产品</span><div class="fact-val pills">${prodPills}</div></div>`);
    }
    if (p.parent_company) {
      const siblings = DATA.projects.filter(x => x.id !== p.id && x.parent_company === p.parent_company).slice(0, 5);
      const sibHtml = siblings.length
        ? `<div class="pills" style="margin-top:4px">${siblings.map(x => `<button class="pill pill-soft pill-btn drawer-peer-jump" data-pid="${esc(x.id)}">${esc(x.name)}</button>`).join('')}</div>`
        : '';
      factRows.push(`<div class="fact-row"><span class="fact-label">所属母公司</span><div class="fact-val"><strong>${esc(p.parent_company)}</strong>${siblings.length ? ' <span class="meta">· 同母公司其他 AI 产品：</span>' : ''}${sibHtml}</div></div>`);
    }
    factRows.push(`<div class="fact-row"><span class="fact-label">收录轨迹</span><div class="fact-val meta">首次收录 ${esc(p.first_seen)} · ${p.source_count || 1} 家信源 · ${(p.signals || []).length} 条动态</div></div>`);
    factsEl.innerHTML = factRows.join('');
    for (const b of factsEl.querySelectorAll('.drawer-inv-jump')) {
      b.onclick = () => { closeDrawer(); openInvestor(b.dataset.inv); };
    }
    for (const b of factsEl.querySelectorAll('.drawer-peer-jump')) {
      b.onclick = () => openDrawer(b.dataset.pid);
    }
  }

  // Same-sector Peer Projects (pure objective taxonomy match)
  const peersSec = document.getElementById('drawer-peers-sec');
  const peersEl = document.getElementById('drawer-peers');
  if (peersSec && peersEl) {
    const peers = DATA.projects
      .filter(x => x.id !== p.id && x.sub_sector === p.sub_sector)
      .sort((a, b) => {
        const sameEntA = a.entity_type === p.entity_type ? 1 : 0;
        const sameEntB = b.entity_type === p.entity_type ? 1 : 0;
        if (sameEntB !== sameEntA) return sameEntB - sameEntA;
        const sameMktA = a.market === p.market ? 1 : 0;
        const sameMktB = b.market === p.market ? 1 : 0;
        if (sameMktB !== sameMktA) return sameMktB - sameMktA;
        return projectScore(b) - projectScore(a);
      })
      .slice(0, 4);
    if (peers.length) {
      peersEl.innerHTML = peers.map(x => `
        <button class="peer-item" data-pid="${esc(x.id)}">
          <div class="peer-item-main">
            <div class="peer-item-name">${esc(x.name)} <span class="meta" style="font-weight:400">· ${esc(x.market)}${x.latest_round && x.latest_round !== '未披露' ? ' · ' + esc(x.latest_round) : ''}</span></div>
            <div class="peer-item-sub">${esc(x.one_liner || (x.latest_signal ? x.latest_signal.summary : '') || x.lead || '')}</div>
          </div>
          <span class="meta" style="white-space:nowrap">${esc((x.updated_at || x.first_seen || '').slice(0, 10))}</span>
        </button>
      `).join('');
      for (const b of peersEl.querySelectorAll('.peer-item')) {
        b.onclick = () => openDrawer(b.dataset.pid);
      }
      peersSec.hidden = false;
    } else {
      peersSec.hidden = true;
    }
  }

  const timeline = document.getElementById('drawer-timeline');
  timeline.innerHTML = (p.signals || []).map(s => {
    const fTag = s.funding ? ` <span class="pill pill-fund">${esc(s.funding.round || '')} ${esc(s.funding.amount_raw || '')}</span>` : '';
    const inv = s.funding && (s.funding.investors || []).length ? `（投资方：${esc(s.funding.investors.join('、'))}）` : '';
    return `<li><b>${esc(s.signal_date)}</b> · ${esc(s.source)} · ${esc(s.signal_type)}${fTag}<br>${esc(s.summary)}${inv} <a href="${esc(s.evidence_url)}" target="_blank" rel="noopener">${esc(s.evidence_label || '原文')} ↗</a></li>`;
  }).join('');

  syncDrawerControls(pid);
  renderDrawerMemo(p);
  drawerWrap.hidden = false;
  setHash('#company=' + encodeURIComponent(p.id));
  const copyLinkBtn = document.getElementById('drawer-copy-link');
  copyLinkBtn.onclick = () => {
    const shareUrl = location.origin + location.pathname + '#company=' + encodeURIComponent(p.id);
    if (navigator.clipboard) navigator.clipboard.writeText(shareUrl).catch(() => {});
    copyLinkBtn.setAttribute('aria-pressed', 'true');
    showToast('已复制公司档案链接', false);
    setTimeout(() => { copyLinkBtn.setAttribute('aria-pressed', 'false'); }, 1200);
  };
}

function renderDrawerMemo(p) {
  const memoSec = document.getElementById('drawer-memo-sec');
  if (!IS_LOCAL) {
    if (memoSec) memoSec.hidden = !(p.memo && p.memo.markdown);
  } else if (memoSec) {
    memoSec.hidden = false;
  }
  const genBtn = document.getElementById('drawer-memo-gen');
  const copyBtn = document.getElementById('drawer-memo-copy');
  const statusEl = document.getElementById('drawer-memo-status');
  const bodyEl = document.getElementById('drawer-memo-body');
  const memo = p.memo;
  statusEl.textContent = '';
  genBtn.hidden = !IS_LOCAL;
  if (memo && memo.markdown) {
    bodyEl.textContent = memo.markdown;
    bodyEl.hidden = false;
    copyBtn.hidden = false;
    genBtn.textContent = '重新生成';
    copyBtn.onclick = () => {
      if (navigator.clipboard) navigator.clipboard.writeText(memo.markdown).catch(() => {});
      copyBtn.textContent = '已复制';
      setTimeout(() => { copyBtn.textContent = '复制备忘录'; }, 1500);
    };
  } else {
    bodyEl.hidden = true;
    copyBtn.hidden = true;
    genBtn.textContent = '生成 1 页备忘录';
    if (!IS_LOCAL) statusEl.textContent = '暂无备忘录';
  }
  if (IS_LOCAL) {
    genBtn.onclick = async () => {
      genBtn.disabled = true;
      statusEl.textContent = '正在结合原文生成 1 页初筛备忘录…';
      try {
        const res = await fetch('/api/memo', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ project_id: p.id }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || '生成失败');
        p.memo = { markdown: data.markdown, updated_at: data.updated_at };
        renderDrawerMemo(p);
      } catch (err) {
        statusEl.textContent = '失败：' + err.message;
      } finally {
        genBtn.disabled = false;
      }
    };
  }
}

function syncDrawerControls(pid) {
  const fb = getFb(pid);
  const wBtn = document.getElementById('drawer-watch');
  const wLabel = fb.watched ? '已关注' : '关注';
  wBtn.title = wLabel;
  wBtn.setAttribute('aria-label', wLabel);
  wBtn.setAttribute('aria-pressed', String(fb.watched));
  const wSvg = wBtn.querySelector('svg');
  if (wSvg) wSvg.setAttribute('fill', fb.watched ? 'currentColor' : 'none');
  wBtn.onclick = () => saveFb(pid, { watched: !getFb(pid).watched });

  const pubNoteSec = document.getElementById('drawer-note-sec');
  const pubNoteEl = document.getElementById('drawer-pub-note');
  const pubNoteSt = document.getElementById('drawer-pub-note-status');
  if (pubNoteSec && pubNoteEl) {
    pubNoteSec.hidden = IS_LOCAL;
    if (!IS_LOCAL) {
      if (document.activeElement !== pubNoteEl) pubNoteEl.value = fb.note || '';
      if (pubNoteSt) {
        pubNoteSt.textContent = fb.note ? (authState.authenticated ? '已同步' : '已保存') : '';
      }
      let noteTimer = null;
      const commitPubNote = async () => {
        if (noteTimer) { clearTimeout(noteTimer); noteTimer = null; }
        const val = pubNoteEl.value.trim();
        const curFb = getFb(pid);
        if (val === (curFb.note || '')) {
          if (pubNoteSt) pubNoteSt.textContent = val ? (authState.authenticated ? '已同步' : '已保存') : '';
          return;
        }
        const patch = val ? { watched: true, note: val } : { note: '' };
        await saveFb(pid, patch);
        if (pubNoteSt) {
          pubNoteSt.textContent = val ? (authState.authenticated ? '已同步' : '已保存') : '';
        }
      };
      pubNoteEl.oninput = () => {
        if (pubNoteSt) pubNoteSt.textContent = '保存中…';
        if (noteTimer) clearTimeout(noteTimer);
        noteTimer = setTimeout(commitPubNote, 800);
      };
      pubNoteEl.onblur = commitPubNote;
    }
  }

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

function closeDrawer() {
  state.openPid = '';
  drawerWrap.hidden = true;
  if ((location.hash || '').startsWith('#company=')) {
    if (activeView === 'digest' && state.pkey) setHash(`#digest=${state.ptype}:${state.pkey}`);
    else if (activeView !== 'digest') setHash('#view=' + activeView);
    else setHash('');
  }
}
document.getElementById('drawer-close').onclick = closeDrawer;
drawerWrap.onclick = e => { if (e.target === drawerWrap) closeDrawer(); };
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    closeDrawer();
    document.getElementById('add-modal').hidden = true;
    if (authModal) authModal.hidden = true;
    if (fbModal) fbModal.hidden = true;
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
function openInvestor(name) {
  const clean = (name || '').trim();
  if (!clean) return;
  state.isel = clean;
  state.idays = '0';
  state.imkt = '';
  state.idom = '';
  state.isearch = '';
  const sEl = document.getElementById('inv-page-search');
  if (sEl) sEl.value = '';
  syncInvestorChips();
  switchView('investors', { keepHash: true });
  try { history.replaceState(null, '', '#investor=' + encodeURIComponent(clean)); } catch {}
  renderInvestors();
}

function syncInvestorChips() {
  for (const b of document.querySelectorAll('#investor-chips [data-idays]')) b.setAttribute('aria-pressed', String(b.dataset.idays === state.idays));
  for (const b of document.querySelectorAll('#investor-chips [data-imkt]')) b.setAttribute('aria-pressed', String(b.dataset.imkt === state.imkt));
  for (const b of document.querySelectorAll('#investor-chips [data-idom]')) b.setAttribute('aria-pressed', String(b.dataset.idom === state.idom));
  for (const b of document.querySelectorAll('#investor-chips [data-itype]')) b.setAttribute('aria-pressed', String(b.dataset.itype === state.itype));
}
for (const b of document.querySelectorAll('#investor-chips [data-idays]')) {
  b.onclick = () => { state.idays = b.dataset.idays; syncInvestorChips(); renderInvestors(); };
}
for (const b of document.querySelectorAll('#investor-chips [data-imkt]')) {
  b.onclick = () => { state.imkt = b.dataset.imkt; syncInvestorChips(); renderInvestors(); };
}
for (const b of document.querySelectorAll('#investor-chips [data-idom]')) {
  b.onclick = () => { state.idom = b.dataset.idom; syncInvestorChips(); renderInvestors(); };
}
for (const b of document.querySelectorAll('#investor-chips [data-itype]')) {
  b.onclick = () => { state.itype = b.dataset.itype; syncInvestorChips(); renderInvestors(); };
}
const invSearchEl = document.getElementById('inv-page-search');
if (invSearchEl) {
  invSearchEl.oninput = () => {
    state.isearch = invSearchEl.value.trim().toLowerCase();
    if (state.isearch) state.isel = '';
    renderInvestors();
  };
}
const invBackBtn = document.getElementById('inv-back-btn');
if (invBackBtn) {
  invBackBtn.onclick = () => {
    state.isel = '';
    try { history.replaceState(null, '', '#view=investors'); } catch {}
    renderInvestors();
  };
}

function renderInvestors() {
  const pool = DATA.funding.events.filter(e =>
    matchesDateFilter(e.signal_date, state.idays, '', '') && (!state.imkt || e.market === state.imkt) && (!state.idom || e.domain === state.idom)
  );
  const detailWrap = document.getElementById('inv-detail-wrap');
  const gridEl = document.getElementById('inv-board-grid');
  const emptyEl = document.getElementById('inv-board-empty');
  const countEl = document.getElementById('inv-page-count');

  if (state.isel) {
    const deals = pool.filter(e => (e.investors || []).includes(state.isel));
    const dates = deals.map(e => e.signal_date).filter(Boolean).sort();
    const span = dates.length > 1 ? `${dates[0]} ～ ${dates[dates.length - 1]}` : (dates[0] || '暂无');
    const secTop = countMap(deals, e => [e.sub_sector]).slice(0, 6);
    const rndTop = countMap(deals, e => [e.round]).slice(0, 6);
    const mktTop = countMap(deals, e => [e.market]).slice(0, 4);
    const coTop = countMap(deals, e => (e.investors || []).filter(x => x && x !== '未披露' && x !== state.isel)).slice(0, 8);

    const invTypeMap = (DATA.funding && DATA.funding.investor_types) || {};
    const invTypeLbl = invTypeMap[state.isel] || '';
    // Build 12-month deal rhythm mini bar chart
    const refYM = (DATA.reference_date || '2026-12').slice(0, 7);
    const [ry, rm] = refYM.split('-').map(Number);
    const months12 = [];
    for (let i = 11; i >= 0; i--) {
      const d = new Date(Date.UTC(ry, (rm || 12) - 1 - i, 1));
      const ym = d.getUTCFullYear() + '-' + String(d.getUTCMonth() + 1).padStart(2, '0');
      months12.push(ym);
    }
    const ymCounts = new Map(months12.map(m => [m, 0]));
    for (const d of deals) {
      const ym = (d.signal_date || '').slice(0, 7);
      if (ymCounts.has(ym)) ymCounts.set(ym, ymCounts.get(ym) + 1);
    }
    const maxYm = Math.max(1, ...ymCounts.values());
    const rhythmBars = months12.map(ym => {
      const cnt = ymCounts.get(ym) || 0;
      const h = cnt ? Math.max(6, Math.round((cnt / maxYm) * 34)) : 2;
      const mm = ym.slice(5);
      return `<div class="inv-rhythm-col" title="${esc(ym)}：${cnt} 笔"><span class="inv-rhythm-num">${cnt || ''}</span><div class="inv-rhythm-bar${cnt ? '' : ' is-zero'}" style="height:${h}px"></div><span class="inv-rhythm-lbl">${mm}</span></div>`;
    }).join('');

    const profEl = document.getElementById('inv-detail-profile');
    profEl.innerHTML = `
      <div class="investor-card-head">
        <div>
          <span class="investor-card-title">${esc(state.isel)}</span>
          ${invTypeLbl ? `<span class="pill pill-soft" style="margin-left:6px;vertical-align:2px">${esc(invTypeLbl)}</span>` : ''}
          <span class="meta" style="margin-left:8px">共出手 <strong>${deals.length}</strong> 笔 · 活跃区间 ${esc(span)}</span>
        </div>
      </div>
      <div class="investor-card-rows">
        <div class="pills"><span class="meta">赛道偏好：</span>${secTop.map(([k, v]) => `<span class="pill pill-soft">${esc(k)} · ${v}</span>`).join('') || '<span class="meta">暂无</span>'}</div>
        <div class="pills"><span class="meta">轮次分布：</span>${rndTop.map(([k, v]) => `<span class="pill pill-fund">${esc(k)} · ${v}</span>`).join('') || '<span class="meta">暂无</span>'}</div>
        <div class="pills"><span class="meta">市场分布：</span>${mktTop.map(([k, v]) => `<span class="pill pill-soft">${esc(k)} · ${v}</span>`).join('') || '<span class="meta">暂无</span>'}</div>
        ${coTop.length ? `<div class="pills"><span class="meta">常联合出手：</span>${coTop.map(([k, v]) => `<button class="pill pill-soft pill-btn" data-co-inv="${esc(k)}">${esc(k)} · ${v}</button>`).join('')}</div>` : ''}
      </div>
      <div class="inv-rhythm-wrap">
        <div class="meta">近 12 个月出手节奏（按月）</div>
        <div class="inv-rhythm-bars">${rhythmBars}</div>
      </div>
    `;
    for (const b of profEl.querySelectorAll('[data-co-inv]')) {
      b.onclick = () => openInvestor(b.dataset.coInv);
    }

    const tbody = document.getElementById('inv-detail-rows');
    tbody.innerHTML = deals.map(e => {
      const coHtml = (e.investors || []).filter(x => x && x !== state.isel && x !== '未披露').map(inv =>
        `<button class="inv-link" data-inv="${esc(inv)}">${esc(inv)}</button>`
      ).join('、') || '—';
      return `
        <tr>
          <td>${esc(e.signal_date)}</td>
          <td><button class="link-btn" data-pid="${esc(e.project_id)}">${esc(e.project_name)}</button></td>
          <td>${esc(e.sub_sector)}</td>
          <td>${esc(e.market)}</td>
          <td>${esc(e.round)}</td>
          <td>${esc(e.amount_raw)}</td>
          <td>${coHtml}</td>
          <td>${esc(e.summary)}</td>
          <td><a href="${esc(e.evidence_url)}" target="_blank" rel="noopener">${esc(e.source)}</a></td>
        </tr>
      `;
    }).join('') || '<tr><td colspan="9" class="meta">当前筛选下暂无该机构出手记录</td></tr>';
    for (const b of tbody.querySelectorAll('.link-btn')) b.onclick = () => openDrawer(b.dataset.pid);
    for (const b of tbody.querySelectorAll('.inv-link')) b.onclick = () => openInvestor(b.dataset.inv);

    detailWrap.hidden = false;
    gridEl.hidden = true;
    emptyEl.hidden = true;
    if (invBackBtn) invBackBtn.hidden = false;
    countEl.textContent = `${state.isel} · ${deals.length} 笔出手`;
    return;
  }

  detailWrap.hidden = true;
  if (invBackBtn) invBackBtn.hidden = true;

  const invTypeMap = (DATA.funding && DATA.funding.investor_types) || {};
  const byInv = new Map();
  for (const e of pool) {
    for (const inv of (e.investors || [])) {
      if (!inv || inv === '未披露') continue;
      if (state.itype && (invTypeMap[inv] || 'VC / 财务机构') !== state.itype) continue;
      if (state.isearch && !inv.toLowerCase().includes(state.isearch)) continue;
      if (!byInv.has(inv)) byInv.set(inv, []);
      byInv.get(inv).push(e);
    }
  }
  const ranked = [...byInv.entries()]
    .filter(([, list]) => state.isearch ? list.length >= 1 : list.length >= 2)
    .sort((a, b) => (b[1].length - a[1].length) || a[0].localeCompare(b[0]));

  countEl.textContent = `共 ${ranked.length} 家活跃机构（≥${state.isearch ? 1 : 2} 笔出手）`;
  gridEl.hidden = ranked.length === 0;
  emptyEl.hidden = ranked.length !== 0;

  gridEl.innerHTML = ranked.slice(0, 80).map(([inv, list]) => {
    const topSec = countMap(list, e => [e.sub_sector]).slice(0, 2).map(([k, v]) => `${k}(${v})`).join(' · ');
    const topRnd = countMap(list, e => [e.round]).slice(0, 2).map(([k]) => k).join(' / ');
    const samples = list.slice(0, 3).map(e => e.project_name).join('、');
    const latest = list[0]?.signal_date || '';
    return `
      <button class="inv-card" data-open-inv="${esc(inv)}">
        <div class="inv-card-top">
          <span class="inv-card-name">${esc(inv)}</span>
          <span class="inv-card-cnt">${list.length} 笔</span>
        </div>
        <div class="inv-card-meta">偏好：${esc(topSec || '多赛道')}</div>
        <div class="inv-card-meta">轮次：${esc(topRnd || '未披露')} · 最近 ${esc(latest)}</div>
        <div class="inv-card-meta">代表：${esc(samples)}</div>
      </button>
    `;
  }).join('');
  for (const b of gridEl.querySelectorAll('[data-open-inv]')) {
    b.onclick = () => openInvestor(b.dataset.openInv);
  }
}

const fundInvInput = document.getElementById('fund-inv-q');
if (fundInvInput) {
  fundInvInput.oninput = () => {
    state.finvQ = fundInvInput.value.trim().toLowerCase();
    if (state.finvQ) state.finv = '';
    renderFunding();
  };
}

function renderFunding() {
  const base = DATA.funding.events.filter(e =>
    matchesDateFilter(e.signal_date, state.fdays, state.ffrom, state.fto) && (!state.fdom || e.domain === state.fdom) && (!state.fmkt || e.market === state.fmkt)
  );
  const invEntries = countMap(base, e => (e.investors || []).filter(x => x && x !== '未披露'));
  const invMax = invEntries.length ? invEntries[0][1] : 1;
  const invRows = invEntries.slice(0, 8).map(([k, v]) => `
    <div class="bar-row">
      <button class="bar-label-btn${state.finv === k ? ' active' : ''}" data-inv="${esc(k)}" title="查看 ${esc(k)} 全部出手">${esc(k)}</button>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round(v/invMax*100)}%"></div></div>
      <strong>${v}</strong>
    </div>
  `).join('') || '<div class="meta">暂无样本</div>';
  const invPanel = `<div class="panel"><h3>高频投资方（可点击看画像）</h3>${invRows}</div>`;

  const statsEl = document.getElementById('funding-stats');
  statsEl.innerHTML =
    renderBars('细分赛道分布', countMap(base, e => [e.sub_sector])) +
    renderBars('投资轮次', countMap(base, e => [e.round])) +
    invPanel +
    renderBars('市场分布', countMap(base, e => [e.market]));
  for (const b of statsEl.querySelectorAll('[data-inv]')) {
    b.onclick = () => {
      state.finv = state.finv === b.dataset.inv ? '' : b.dataset.inv;
      state.finvQ = '';
      if (fundInvInput) fundInvInput.value = '';
      if (state.finv) {
        try { history.replaceState(null, '', '#investor=' + encodeURIComponent(state.finv)); } catch {}
      } else {
        try { history.replaceState(null, '', '#view=funding'); } catch {}
      }
      renderFunding();
    };
  }

  let filtered = base;
  if (state.finv) {
    filtered = base.filter(e => (e.investors || []).includes(state.finv));
  } else if (state.finvQ) {
    filtered = base.filter(e => (e.investors || []).some(inv => inv.toLowerCase().includes(state.finvQ)));
  }

  const profEl = document.getElementById('investor-profile');
  if (state.finv) {
    const dates = filtered.map(e => e.signal_date).filter(Boolean).sort();
    const span = dates.length > 1 ? `${dates[0]} ～ ${dates[dates.length - 1]}` : (dates[0] || '暂无');
    const secTop = countMap(filtered, e => [e.sub_sector]).slice(0, 5);
    const rndTop = countMap(filtered, e => [e.round]).slice(0, 5);
    const coTop = countMap(filtered, e => (e.investors || []).filter(x => x && x !== '未披露' && x !== state.finv)).slice(0, 6);
    profEl.innerHTML = `
      <div class="investor-card-head">
        <div>
          <span class="investor-card-title">${esc(state.finv)}</span>
          <span class="meta" style="margin-left:8px">当前窗口共出手 <strong>${filtered.length}</strong> 笔 · 时间跨度 ${esc(span)}</span>
        </div>
        <button id="clear-inv-btn" class="btn-xs">清除机构筛选</button>
      </div>
      <div class="investor-card-rows">
        <div class="pills"><span class="meta">赛道偏好：</span>${secTop.map(([k, v]) => `<span class="pill pill-soft">${esc(k)} · ${v}</span>`).join('') || '<span class="meta">暂无</span>'}</div>
        <div class="pills"><span class="meta">轮次分布：</span>${rndTop.map(([k, v]) => `<span class="pill pill-fund">${esc(k)} · ${v}</span>`).join('') || '<span class="meta">暂无</span>'}</div>
        ${coTop.length ? `<div class="pills"><span class="meta">常联合出手：</span>${coTop.map(([k, v]) => `<button class="pill pill-soft pill-btn" data-co-inv="${esc(k)}">${esc(k)} · ${v}</button>`).join('')}</div>` : ''}
      </div>
    `;
    profEl.hidden = false;
    document.getElementById('clear-inv-btn').onclick = () => {
      state.finv = '';
      try { history.replaceState(null, '', '#view=funding'); } catch {}
      renderFunding();
    };
    for (const b of profEl.querySelectorAll('[data-co-inv]')) {
      b.onclick = () => openInvestor(b.dataset.coInv);
    }
  } else {
    profEl.hidden = true;
    profEl.innerHTML = '';
  }

  const tbody = document.getElementById('fund-rows');
  tbody.innerHTML = filtered.map(e => {
    const invHtml = (e.investors || []).filter(Boolean).map(inv =>
      inv === '未披露' ? esc(inv) : `<button class="inv-link" data-inv="${esc(inv)}">${esc(inv)}</button>`
    ).join('、') || '未披露';
    return `
      <tr>
        <td>${esc(e.signal_date)}</td>
        <td><button class="link-btn" data-pid="${esc(e.project_id)}">${esc(e.project_name)}</button></td>
        <td>${esc(e.sub_sector)}</td>
        <td>${esc(e.market)}</td>
        <td>${esc(e.round)}</td>
        <td>${esc(e.amount_raw)}</td>
        <td>${invHtml}</td>
        <td>${esc(e.summary)}</td>
        <td><a href="${esc(e.evidence_url)}" target="_blank" rel="noopener">${esc(e.source)}</a></td>
      </tr>
    `;
  }).join('') || '<tr><td colspan="9" class="meta">当前筛选下暂无融资事件</td></tr>';
  for (const b of tbody.querySelectorAll('.link-btn')) {
    b.onclick = () => openDrawer(b.dataset.pid);
  }
  for (const b of tbody.querySelectorAll('.inv-link')) {
    b.onclick = () => openInvestor(b.dataset.inv);
  }
  document.getElementById('fund-count').textContent = (state.finv ? `${state.finv} · ` : '') + filtered.length + ' 笔样本融资';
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
  const titleEl = document.getElementById('sources-title');
  const pubGrid = document.getElementById('sources-public-grid');
  const llmEl = document.getElementById('llm-stats');
  const localTable = document.getElementById('sources-local-table');

  if (!IS_LOCAL) {
    titleEl.textContent = '收录信源';
    llmEl.hidden = true;
    localTable.hidden = true;
    pubGrid.hidden = false;
    const groupMeta = [
      { key: 'global_news', label: '海外科技与创投媒体', extraKeys: ['global_funding'] },
      { key: 'launch', label: '产品发布与开源社区' },
      { key: 'hardware', label: 'AI 硬件与机器人' },
      { key: 'cn_vc', label: '中文一级市场与创投' },
      { key: 'cn_tech', label: '中文科技媒体', extraKeys: ['cn_news'] },
      { key: 'cn_wechat', label: '微信公众号（精选）' },
    ];
    const allSrc = DATA.sources || [];
    const sectionsHtml = [];
    for (const gm of groupMeta) {
      const keys = new Set([gm.key, ...(gm.extraKeys || [])]);
      const items = allSrc.filter(s => keys.has(s.group));
      if (!items.length) continue;
      const rows = items.map(s => `<li class="src-cat-item">${esc(s.source)}</li>`).join('');
      sectionsHtml.push(`<div><div class="src-cat-head">${esc(gm.label)}</div><ul class="src-cat-list">${rows}</ul></div>`);
    }
    pubGrid.innerHTML = sectionsHtml.join('') || '<div class="empty">暂无公开信源</div>';
    return;
  }

  titleEl.textContent = '信源状态';
  pubGrid.hidden = true;
  llmEl.hidden = false;
  localTable.hidden = false;
  llmEl.innerHTML = (DATA.llm_summary || []).map(r => `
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

// Digest view (stepper + archive popover)
const archivePop = document.getElementById('digest-archive-pop');
const periodBtn = document.getElementById('digest-period-btn');
periodBtn.onclick = e => {
  e.stopPropagation();
  const next = archivePop.hidden;
  archivePop.hidden = !next;
  periodBtn.setAttribute('aria-expanded', String(next));
};
document.addEventListener('click', e => {
  if (!archivePop.hidden && !archivePop.contains(e.target) && e.target !== periodBtn) {
    archivePop.hidden = true;
    periodBtn.setAttribute('aria-expanded', 'false');
  }
});

for (const b of document.querySelectorAll('#digest-type-chips [data-ptype]')) {
  b.onclick = () => {
    state.ptype = b.dataset.ptype;
    state.pkey = '';
    archivePop.hidden = true;
    for (const x of document.querySelectorAll('#digest-type-chips [data-ptype]')) x.setAttribute('aria-pressed', String(x === b));
    renderDigest();
  };
}

function renderDigest() {
  const list = (DATA.digests || {})[state.ptype] || [];
  archivePop.innerHTML = '';
  const themesSec = document.getElementById('digest-themes-sec');
  const themesWrap = document.getElementById('digest-themes');
  const structWrap = document.getElementById('digest-structure');
  const btBox = document.getElementById('digest-bigtech');
  const qBox = document.getElementById('digest-questions');
  const hlHead = document.getElementById('digest-highlights-head');
  const hlWrap = document.getElementById('digest-highlights');
  const fBox = document.getElementById('digest-funding-box');

  if (!list.length) {
    document.getElementById('digest-title').textContent = '简报';
    periodBtn.textContent = '暂无 ▾';
    document.getElementById('digest-prev').disabled = true;
    document.getElementById('digest-next').disabled = true;
    document.getElementById('digest-kpis').innerHTML = '';
    document.getElementById('digest-overview').hidden = true;
    themesSec.hidden = true;
    themesWrap.innerHTML = '';
    structWrap.hidden = true;
    structWrap.innerHTML = '';
    btBox.hidden = true;
    qBox.hidden = true;
    hlHead.hidden = true;
    hlWrap.innerHTML = '';
    fBox.hidden = true;
    document.getElementById('digest-empty').hidden = false;
    return;
  }
  document.getElementById('digest-empty').hidden = true;
  if (!state.pkey || !list.some(d => d.period_key === state.pkey)) state.pkey = list[0].period_key;
  const idx = Math.max(0, list.findIndex(d => d.period_key === state.pkey));
  const cur = list[idx];
  periodBtn.textContent = (cur.period_label || cur.period_key) + ' ▾';
  document.getElementById('digest-next').disabled = idx <= 0;
  document.getElementById('digest-prev').disabled = idx >= list.length - 1;
  document.getElementById('digest-next').onclick = () => { if (idx > 0) { state.pkey = list[idx - 1].period_key; renderDigest(); } };
  document.getElementById('digest-prev').onclick = () => { if (idx < list.length - 1) { state.pkey = list[idx + 1].period_key; renderDigest(); } };

  for (const d of list) {
    const itemBtn = document.createElement('button');
    itemBtn.className = 'pop-item';
    itemBtn.setAttribute('aria-selected', String(d.period_key === cur.period_key));
    itemBtn.innerHTML = `<span>${esc(d.period_label || d.period_key)}</span><span class="meta">${(d.metrics || {}).total || 0} 家</span>`;
    itemBtn.onclick = () => { state.pkey = d.period_key; archivePop.hidden = true; renderDigest(); };
    archivePop.appendChild(itemBtn);
  }

  document.getElementById('digest-title').textContent = cur.title;
  if (activeView === 'digest' && !(location.hash || '').startsWith('#company=')) {
    setHash(`#digest=${state.ptype}:${cur.period_key}`);
  }
  const m = cur.metrics || {};
  const sec = cur.sections || {};
  const isRichReport = state.ptype !== 'day' && Array.isArray(sec.themes) && sec.themes.length > 0;

  function fmtDelta(curVal, prevVal) {
    if (prevVal === null || prevVal === undefined) return '';
    const diff = (curVal || 0) - (prevVal || 0);
    if (diff > 0) return `较上期 +${diff}`;
    if (diff < 0) return `较上期 ${diff}`;
    return '较上期持平';
  }
  const mktSummary = (m.market_breakdown || []).slice(0, 3).map(x => `${x[0]} ${x[1]}`).join(' · ');

  document.getElementById('digest-kpis').innerHTML = `
    <div class="kpi-card"><div class="meta">覆盖公司</div><div class="kpi-val">${m.total || 0}</div>${m.prev_total !== null && m.prev_total !== undefined ? `<div class="kpi-delta">${esc(fmtDelta(m.total, m.prev_total))}</div>` : ''}</div>
    <div class="kpi-card"><div class="meta">AI 硬件 / AI 应用</div><div class="kpi-val">${m.hw || 0} / ${m.app || 0}</div>${mktSummary ? `<div class="kpi-delta">${esc(mktSummary)}</div>` : ''}</div>
    <div class="kpi-card"><div class="meta">独立创业团队</div><div class="kpi-val">${m.startups || 0}</div>${m.big_tech ? `<div class="kpi-delta">另含大厂新品 ${m.big_tech}</div>` : ''}</div>
    <div class="kpi-card"><div class="meta">样本内融资</div><div class="kpi-val">${m.funding_count || 0}</div>${m.prev_funding_count !== null && m.prev_funding_count !== undefined ? `<div class="kpi-delta">${esc(fmtDelta(m.funding_count, m.prev_funding_count))}</div>` : ''}</div>
  `;

  const ov = document.getElementById('digest-overview');
  ov.innerHTML = `
    ${isRichReport && sec.headline ? `<div class="digest-headline">${esc(sec.headline)}</div>` : `<div style="font-weight:600;margin-bottom:6px">本期概览</div>`}
    <div style="font-size:14px;color:var(--ink-body);line-height:1.7">${esc(cur.summary)}</div>
    ${!isRichReport ? `<div class="meta" style="margin-top:8px">资金动向：${esc(cur.funding_summary)}</div>` : ''}
  `;
  ov.hidden = false;

  if (isRichReport) {
    themesWrap.innerHTML = '';
    for (const t of sec.themes) {
      const domCls = t.domain === 'AI 硬件' ? 'theme-hw' : (t.domain === 'AI 应用' ? 'theme-app' : 'theme-cross');
      const domPill = t.domain === 'AI 硬件' ? 'pill-hw' : (t.domain === 'AI 应用' ? 'pill-app' : 'pill-fund');
      const card = document.createElement('article');
      card.className = 'theme-card ' + domCls;
      const evHtml = (t.companies || []).map(c => `
        <div class="ev-row">
          <button class="link-btn digest-c-link" data-pid="${esc(c.id)}">${esc(c.name)}</button>
          ${c.has_funding ? '<span class="pill pill-fund">含融资</span>' : ''}
          <span>${esc(c.role || '')}</span>
        </div>
      `).join('');
      card.innerHTML = `
        <div class="theme-head">
          <h3 class="theme-title">${esc(t.title)}</h3>
          <div class="pills">
            <span class="pill ${domPill}">${esc(t.domain || '跨赛道')}</span>
            <span class="pill pill-feat">${esc(t.signal || '密集发布')}</span>
          </div>
        </div>
        <p class="theme-thesis">${esc(t.thesis)}</p>
        ${evHtml ? `<div class="theme-evidence">${evHtml}</div>` : ''}
      `;
      for (const btn of card.querySelectorAll('.digest-c-link')) {
        btn.onclick = () => openDrawer(btn.dataset.pid);
      }
      themesWrap.appendChild(card);
    }
    themesSec.hidden = false;

    const sb = m.sector_breakdown || [];
    if (sb.length) {
      const maxC = Math.max(1, ...sb.map(r => r.count || 0));
      const barsHtml = sb.map(r => {
        const pct = Math.round(((r.count || 0) / maxC) * 100);
        const fCls = r.domain === 'AI 硬件' ? 'fill-hw' : 'fill-app';
        return `
          <div class="bar-row">
            <span class="bar-label" title="${esc(r.sub_sector)}">${esc(r.sub_sector)}</span>
            <div class="bar-track"><div class="bar-fill ${fCls}" style="width:${pct}%"></div></div>
            <span class="bar-val">${r.count} 家${r.funding_count ? ` · ${r.funding_count}融` : ''}</span>
          </div>
        `;
      }).join('');
      const roundPills = (m.round_breakdown || []).map(x => `<span class="pill pill-fund">${esc(x[0])} · ${x[1]}</span>`).join('');
      const mktPills = (m.market_breakdown || []).map(x => `<span class="pill pill-soft">${esc(x[0])} · ${x[1]}</span>`).join('');
      const invPills = (m.top_investors || []).map(inv => `<button class="pill pill-soft pill-btn" data-digest-inv="${esc(inv)}">${esc(inv)}</button>`).join('');
      structWrap.innerHTML = `
        <div class="panel">
          <h3>细分赛道分布</h3>
          <div class="bar-list">${barsHtml}</div>
        </div>
        <div class="panel">
          <h3>资金与地域结构</h3>
          <p style="font-size:13px;color:var(--ink-body);line-height:1.65;margin:0 0 10px">${esc(sec.capital_takeaway || cur.funding_summary)}</p>
          ${roundPills ? `<div class="pills" style="margin-bottom:8px"><span class="meta">轮次：</span>${roundPills}</div>` : ''}
          ${mktPills ? `<div class="pills" style="margin-bottom:8px"><span class="meta">地域：</span>${mktPills}</div>` : ''}
          ${invPills ? `<div class="pills"><span class="meta">活跃投资方：</span>${invPills}</div>` : ''}
        </div>
      `;
      for (const b of structWrap.querySelectorAll('[data-digest-inv]')) {
        b.onclick = () => openInvestor(b.dataset.digestInv);
      }
      structWrap.hidden = false;
    } else {
      structWrap.hidden = true;
    }

    const bt = sec.big_tech_moves || {};
    if (bt.summary) {
      const btList = (bt.companies || []).map(c => `
        <div class="ev-row">
          <button class="link-btn digest-bt-link" data-pid="${esc(c.id)}">${esc(c.name)}</button>
          <span>${esc(c.role || '')}</span>
        </div>
      `).join('');
      btBox.innerHTML = `
        <div style="font-weight:600;margin-bottom:6px">大厂动向与参照</div>
        <div style="font-size:13.5px;color:var(--ink-body);line-height:1.65">${esc(bt.summary)}</div>
        ${btList ? `<div class="theme-evidence">${btList}</div>` : ''}
      `;
      for (const b of btBox.querySelectorAll('.digest-bt-link')) b.onclick = () => openDrawer(b.dataset.pid);
      btBox.hidden = false;
    } else {
      btBox.hidden = true;
    }

    const qs = sec.watch_questions || [];
    if (qs.length) {
      qBox.innerHTML = `<div style="font-weight:600;margin-bottom:4px">下周研究问题</div><ol class="q-list">${qs.map(q => `<li>${esc(q)}</li>`).join('')}</ol>`;
      qBox.hidden = false;
    } else {
      qBox.hidden = true;
    }
  } else {
    themesSec.hidden = true;
    structWrap.hidden = true;
    btBox.hidden = true;
    qBox.hidden = true;
  }

  hlWrap.innerHTML = '';
  const hls = cur.highlights || [];
  if (hls.length) {
    hlHead.hidden = false;
    hlHead.querySelector('h2').textContent = isRichReport ? '重点初创速览' : '本期重点项目';
    document.getElementById('digest-highlights-note').textContent = isRichReport ? '点击卡片打开公司档案抽屉' : '';
    if (isRichReport) {
      hlWrap.className = 'mini-grid';
      for (const h of hls) {
        const p = DATA.projects.find(x => x.id === h.id);
        const domCls = (p ? p.domain : h.domain) === 'AI 硬件' ? 'pill-hw' : 'pill-app';
        const card = document.createElement('button');
        card.className = 'mini-card';
        card.innerHTML = `
          <div class="pills">
            <span class="pill ${domCls}">${esc(h.sub_sector || (p && p.sub_sector) || '')}</span>
            ${(h.has_funding || (p && p.has_funding)) ? '<span class="pill pill-fund">含融资</span>' : ''}
          </div>
          <div style="font-size:14.5px;font-weight:640;color:var(--ink)">${esc(h.name)}</div>
          <div style="font-size:12.5px;color:var(--ink-body);line-height:1.5">${esc(h.one_liner || (p && p.one_liner) || '')}</div>
        `;
        card.onclick = () => openDrawer(h.id);
        hlWrap.appendChild(card);
      }
    } else {
      hlWrap.className = 'cards';
      for (const h of hls) {
        const p = DATA.projects.find(x => x.id === h.id);
        if (p) { hlWrap.appendChild(buildCardElement(p)); continue; }
        const card = document.createElement('article');
        card.className = 'card';
        card.innerHTML = `<div class="card-title-row"><h2>${esc(h.name)}</h2></div><p class="one-liner">${esc(h.one_liner)}</p>`;
        hlWrap.appendChild(card);
      }
    }
  } else {
    hlHead.hidden = true;
  }

  function isoWeekKey(isoDay) {
    if (!/^\\d{4}-\\d{2}-\\d{2}$/.test(isoDay)) return '';
    const d = new Date(isoDay + 'T00:00:00Z');
    const dayNum = d.getUTCDay() || 7;
    d.setUTCDate(d.getUTCDate() + 4 - dayNum);
    const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
    const wk = Math.ceil((((d - yearStart) / 86400000) + 1) / 7);
    return `${d.getUTCFullYear()}-W${String(wk).padStart(2, '0')}`;
  }

  const periodFunds = (DATA.funding.events || []).filter(e => {
    const dt = (e.signal_date || '').slice(0, 10);
    if (state.ptype === 'day') return dt === cur.period_key;
    if (state.ptype === 'month') return dt.slice(0, 7) === cur.period_key;
    return isoWeekKey(dt) === cur.period_key;
  });
  if (periodFunds.length) {
    const renderFundRows = limitCount => periodFunds.slice(0, limitCount).map(e => `
      <div style="font-size:13px;margin:6px 0;color:var(--ink-body)">
        <span class="meta">${esc(e.signal_date)}</span> ·
        <button class="link-btn digest-f-link" data-pid="${esc(e.project_id)}">${esc(e.project_name)}</button>
        （${esc(e.sub_sector)}）· <span class="pill pill-fund">${esc(e.round)} ${esc(e.amount_raw)}</span>
        · 投资方：${esc((e.investors || []).join('、') || '未披露')}
      </div>
    `).join('');
    const showAll = periodFunds.length <= 8;
    fBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
        <span style="font-weight:600">本期融资明细（${periodFunds.length} 笔）</span>
        ${!showAll ? '<button id="digest-fund-toggle" class="btn-xs">展开全部</button>' : ''}
      </div>
      <div id="digest-fund-list">${renderFundRows(showAll ? periodFunds.length : 8)}</div>
    `;
    const bindFundLinks = () => {
      for (const b of fBox.querySelectorAll('.digest-f-link')) b.onclick = () => openDrawer(b.dataset.pid);
    };
    bindFundLinks();
    const toggleBtn = document.getElementById('digest-fund-toggle');
    if (toggleBtn) {
      let expanded = false;
      toggleBtn.onclick = () => {
        expanded = !expanded;
        document.getElementById('digest-fund-list').innerHTML = renderFundRows(expanded ? periodFunds.length : 8);
        toggleBtn.textContent = expanded ? '收起' : '展开全部';
        bindFundLinks();
      };
    }
    fBox.hidden = false;
  } else {
    fBox.hidden = true;
  }

  const copyLinkBtn = document.getElementById('copy-digest-link');
  copyLinkBtn.onclick = () => {
    const shareUrl = location.origin + location.pathname + `#digest=${state.ptype}:${cur.period_key}`;
    if (navigator.clipboard) navigator.clipboard.writeText(shareUrl).catch(() => {});
    copyLinkBtn.setAttribute('aria-pressed', 'true');
    showToast('已复制本期简报链接', false);
    setTimeout(() => { copyLinkBtn.setAttribute('aria-pressed', 'false'); }, 1200);
  };

  const copyBtn = document.getElementById('copy-digest-md');
  copyBtn.onclick = () => {
    if (navigator.clipboard) navigator.clipboard.writeText(cur.markdown || '').catch(() => {});
    copyBtn.setAttribute('aria-pressed', 'true');
    showToast('已复制本期简报 Markdown', false);
    setTimeout(() => { copyBtn.setAttribute('aria-pressed', 'false'); }, 1200);
  };
}

function renderAll() {
  renderRadar();
  if (activeView === 'digest') renderDigest();
  if (activeView === 'funding') renderFunding();
  if (activeView === 'investors') renderInvestors();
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
  const rows = DATA.projects.map(p => ({ project_id: p.id, ...getFb(p.id) })).filter(r => r.watched || r.relevance || r.card_issue || r.note);
  const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'radar-feedback.json';
  a.click();
};

function applyHashRoute() {
  const h = (location.hash || '').replace(/^#/, '');
  if (!h) return;
  if (h.startsWith('digest=')) {
    const parts = h.slice(7).split(':');
    const pt = parts[0];
    const pk = decodeURIComponent(parts.slice(1).join(':') || '');
    if (pt === 'day' || pt === 'week' || pt === 'month') {
      state.ptype = pt;
      state.pkey = pk;
      for (const x of document.querySelectorAll('#digest-type-chips [data-ptype]')) {
        x.setAttribute('aria-pressed', String(x.dataset.ptype === pt));
      }
      switchView('digest', { keepHash: true });
    }
    return;
  }
  if (h.startsWith('company=')) {
    const pid = decodeURIComponent(h.slice(8));
    if (DATA.projects.some(p => p.id === pid)) openDrawer(pid);
    return;
  }
  if (h.startsWith('investor=')) {
    const inv = decodeURIComponent(h.slice(9));
    if (inv) openInvestor(inv);
    return;
  }
  if (h.startsWith('view=')) {
    const v = h.slice(5);
    if (['digest', 'radar', 'funding', 'investors', 'watched', 'sources', 'agent', 'settings'].includes(v)) {
      switchView(v, { keepHash: true });
    }
  }
}

const bootSk = document.getElementById('boot-skeleton');
if (bootSk) bootSk.hidden = true;
applyPrefsToUI();
if (sysDarkMQ && sysDarkMQ.addEventListener) {
  sysDarkMQ.addEventListener('change', () => { if (prefs.theme === 'system') applyPrefsToUI(); });
}
syncRadarFilterChips();
syncFundingChips();
renderAll();
initPublicAuth();
applyHashRoute();
window.addEventListener('hashchange', applyHashRoute);
window.__hydrateAtlasData = (fullData) => {
  Object.assign(DATA, fullData);
  DATA._is_boot = false;
  renderAll();
  if (location.hash) applyHashRoute();
};
}

(async () => {
  const raw = JSON.parse(document.getElementById('atlas-data').textContent);
  if (raw && (raw._boot_url || raw._data_url)) {
    let booted = false;
    const fullPromise = raw._data_url
      ? fetch(raw._data_url, { cache: 'default' }).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      : null;
    if (raw._boot_url) {
      try {
        const br = await fetch(raw._boot_url, { cache: 'default' });
        if (br.ok) {
          bootAtlas(await br.json());
          booted = true;
        }
      } catch {}
    }
    if (fullPromise) {
      try {
        const fullData = await fullPromise;
        if (booted && window.__hydrateAtlasData) {
          window.__hydrateAtlasData(fullData);
        } else {
          bootAtlas(fullData);
        }
      } catch (err) {
        if (!booted) {
          const sk = document.getElementById('boot-skeleton');
          if (sk) sk.hidden = true;
          const m = document.querySelector('main');
          if (m) m.innerHTML = '<div class="empty">数据加载失败：' + String(err) + '，请刷新重试。</div>';
        }
      }
    }
  } else {
    bootAtlas(raw);
  }
})();
</script>
</body>
</html>
"""


def render_html(payload, data_url=None, boot_url=None):
    """Render HTML dashboard from export payload (inline JSON or async boot/data shell)."""
    if data_url or boot_url:
        embedded = {}
        if boot_url:
            embedded["_boot_url"] = boot_url
        if data_url:
            embedded["_data_url"] = data_url
    else:
        embedded = payload
    safe_json = json.dumps(embedded, ensure_ascii=False).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("__ATLAS_DATA__", safe_json)


def _parse_rfc822_date(iso_str):
    """Convert ISO timestamp/date to RFC-822 string for RSS 2.0 pubDate."""
    raw = (iso_str or "").strip()
    dt = None
    try:
        if len(raw) == 10:
            dt = datetime.fromisoformat(raw + "T08:30:00+08:00")
        elif raw:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        dt = None
    if dt is None:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return format_datetime(dt.astimezone(timezone.utc), usegmt=True)


def export_agent_bundle(payload, out_dir, base_url="https://atlas.zhang.sarl"):
    """Generate static AI/Agent/RSS discovery endpoints alongside public radar HTML."""
    base = base_url.rstrip("/")
    out = Path(out_dir)
    for sub in ("skill", "digests", "api", "agent"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    digests = payload.get("digests") or {}
    latest_week = (digests.get("week") or [{}])[0]
    latest_week_key = latest_week.get("period_key") or "暂无"

    # 1. llms.txt
    llms_txt = "\n".join([
        "# 投迹 · Venture Atlas",
        "",
        "> 早期 AI 硬件与 AI 应用投研雷达 + 一级市场融资脉搏（匿名只读、无需 API Key）。",
        f"> 更新节奏：每天 08:30 更新日报与项目库，每周一 09:00 定稿周报，每月 1 日 09:15 定稿月报。",
        f"> 当前快照：{len(payload.get('projects') or [])} 家公司 · {len((payload.get('funding') or {}).get('events') or [])} 笔融资 · 最新周报 `{latest_week_key}` · 生成于 {payload.get('generated_at', '')}",
        "",
        "## 推荐读取方式",
        f"- Agent Skill 规范：{base}/skill/SKILL.md",
        f"- 最新周报（纯 Markdown，最省 Token）：{base}/digests/week-latest.md",
        f"- 最新日报（纯 Markdown）：{base}/digests/day-latest.md",
        f"- 最新月报（纯 Markdown）：{base}/digests/month-latest.md",
        f"- 多期简报结构化 JSON：{base}/api/digests.json",
        f"- 全量项目、融资与公开信源 JSON：{base}/api/latest.json",
        f"- RSS 2.0 订阅源（日/周/月简报）：{base}/feed.xml",
        "",
        "## 主要数据结构（api/latest.json）",
        "- `projects[]`: `id`, `name`, `domain`（AI 硬件 | AI 应用）, `sub_sector`（8 个受控细分）, `entity_type`（创业团队 | 大厂新品 | 开源项目）, `market`（中国 | 美国 | 海外其他）, `one_liner`, `lead`, `open_question`, `has_funding`, `sources[]`, `signals[]`",
        "- `funding.events[]`: `project_id`, `project_name`, `sub_sector`, `market`, `signal_date`, `round`, `amount_raw`, `investors[]`, `summary`, `evidence_url`, `source`",
        "- `digests.week[] / .day[] / .month[]`: `period_key`, `period_label`, `title`, `summary`, `funding_summary`, `metrics`, `sections`（含 `headline`, `themes[]`, `capital_takeaway`, `big_tech_moves`, `watch_questions`）, `markdown`",
        "",
        "## 使用边界",
        "- 仅包含公开报道的结构化提炼与原文外链（`evidence_url`），不分发第三方文章正文；金额保持原文口径，引用时请保留对应公司链接或来源出处。",
        "",
    ])
    (out / "llms.txt").write_text(llms_txt, encoding="utf-8")

    # 2. skill/SKILL.md
    skill_md = "\n".join([
        "---",
        "name: venture-atlas",
        "description: Query Venture Atlas (投迹) for early-stage AI hardware and AI application startups, primary-market funding events, and thematic daily/weekly/monthly investment digests (anonymous read-only, no API key).",
        "---",
        "",
        "# 投迹（Venture Atlas）数据源使用指南",
        "",
        f"数据主页：{base}/ （全部公开接口匿名 HTTP GET 只读，无需 API Key）。",
        "",
        "## 按问题选择读取路径（优先读最轻的文件）",
        "",
        f"1. **看本周 / 本日 / 本月核心趋势、大厂动向或投资主线**：优先读取 `{base}/digests/week-latest.md`（或 `day-latest.md` / `month-latest.md`）。",
        f"2. **跨多周比较结构变化、读取结构化主题 JSON**：读取 `{base}/api/digests.json`。",
        f"3. **按细分赛道、地域（中国/美国/海外其他）、融资轮次或投资方筛选具体公司**：读取 `{base}/api/latest.json`（过滤 `projects[]` 与 `funding.events[]`）。",
        f"4. **不确定字段含义时**：先查看 `{base}/llms.txt`。",
        "",
        "## 回答规范",
        "",
        "- 严格基于拉取到的字段作答，不要编造未披露的融资金额或投资方；`amount_raw` 保留原文写法。",
        "- 提到具体公司或融资事件时，附上 `{base}/#company=<project_id>` 或原文 `evidence_url` 方便用户核验。",
        "- 提到某期周报时，可附上 `{base}/#digest=week:<period_key>` 直达链接。",
        "",
    ])
    (out / "skill" / "SKILL.md").write_text(skill_md, encoding="utf-8")

    # 3. digests/*-latest.md
    for pt in ("week", "day", "month"):
        lst = digests.get(pt) or []
        md_text = lst[0].get("markdown") if lst else f"# 暂无{pt}简报\n"
        (out / "digests" / f"{pt}-latest.md").write_text(md_text or "", encoding="utf-8")

    # 4. api/boot.json (lightweight first-paint bundle), api/latest.json & api/digests.json
    boot_digests = {}
    boot_pids = set()
    for pt in ("week", "day", "month"):
        lst = digests.get(pt) or []
        if lst:
            latest = lst[0]
            boot_digests[pt] = [latest]
            for h in (latest.get("highlights") or []):
                if isinstance(h, dict) and h.get("id"):
                    boot_pids.add(h["id"])
            for th in ((latest.get("sections") or {}).get("themes") or []):
                for ev in (th.get("evidence") or []):
                    if isinstance(ev, dict) and ev.get("project_id"):
                        boot_pids.add(ev["project_id"])
            for fe in ((latest.get("sections") or {}).get("funding_events") or []):
                if isinstance(fe, dict) and fe.get("project_id"):
                    boot_pids.add(fe["project_id"])
        else:
            boot_digests[pt] = []
    boot_projects = [p for p in (payload.get("projects") or []) if p.get("id") in boot_pids]
    boot_funding_events = ((payload.get("funding") or {}).get("events") or [])[:60]
    boot_payload = {
        "mode": payload.get("mode", "public"),
        "generated_at": payload.get("generated_at"),
        "reference_date": payload.get("reference_date"),
        "projects": boot_projects,
        "digests": boot_digests,
        "funding": {"events": boot_funding_events},
        "sources": payload.get("sources") or [],
        "llm_summary": [],
        "_is_boot": True,
    }
    (out / "api" / "boot.json").write_text(
        json.dumps(boot_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (out / "api" / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    digests_doc = {
        "base_url": base,
        "generated_at": payload.get("generated_at"),
        "digests": digests,
    }
    (out / "api" / "digests.json").write_text(json.dumps(digests_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # 5. feed.xml (RSS 2.0)
    feed_entries = []
    for pt, limit_n in (("week", 6), ("month", 3), ("day", 6)):
        for d in (digests.get(pt) or [])[:limit_n]:
            feed_entries.append((d.get("created_at") or "", pt, d))
    feed_entries.sort(key=lambda x: (x[2].get("period_key") or "", x[0]), reverse=True)
    rss_items = []
    for c_at, pt, d in feed_entries[:15]:
        pkey = d.get("period_key") or ""
        link = f"{base}/#digest={pt}:{pkey}"
        sec = d.get("sections") or {}
        parts = []
        if sec.get("headline"):
            parts.append(f"核心判断：{sec['headline']}")
        if d.get("summary"):
            parts.append(d["summary"])
        if d.get("funding_summary"):
            parts.append(d["funding_summary"])
        desc = "\n\n".join(parts) or d.get("title") or ""
        rss_items.append(
            "  <item>\n"
            f"    <title>{xml_escape(d.get('title') or pkey)}</title>\n"
            f"    <link>{xml_escape(link)}</link>\n"
            f"    <guid isPermaLink=\"false\">{xml_escape(f'atlas:{pt}:{pkey}')}</guid>\n"
            f"    <pubDate>{xml_escape(_parse_rfc822_date(c_at))}</pubDate>\n"
            f"    <description>{xml_escape(desc)}</description>\n"
            "  </item>"
        )
    rss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        '<channel>\n'
        f'  <title>{xml_escape("投迹 · Venture Atlas 简报订阅")}</title>\n'
        f'  <link>{xml_escape(base + "/")}</link>\n'
        f'  <description>{xml_escape("早期 AI 硬件与应用投研雷达 · 日报 / 周报 / 月报")}</description>\n'
        '  <language>zh-cn</language>\n'
        f'  <lastBuildDate>{xml_escape(_parse_rfc822_date(payload.get("generated_at")))}</lastBuildDate>\n'
        + "\n".join(rss_items)
        + "\n</channel>\n</rss>\n"
    )
    (out / "feed.xml").write_text(rss_xml, encoding="utf-8")

    # 6. /agent direct entry page
    agent_html = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0;url=/#view=agent">'
        '<title>把投迹接进你的 AI · Venture Atlas</title>'
        '</head><body><script>location.replace("/#view=agent");</script>'
        '<p><a href="/#view=agent">前往投迹 Agent 接入说明</a></p></body></html>\n'
    )
    (out / "agent" / "index.html").write_text(agent_html, encoding="utf-8")

    # 7. Static brand icons (favicon.svg / favicon.ico / apple-touch-icon.png / logo.png)
    assets_dir = Path(__file__).resolve().parent / "assets"
    for src_name, dst_name in (
        ("logo.svg", "favicon.svg"),
        ("favicon.ico", "favicon.ico"),
        ("apple-touch-icon.png", "apple-touch-icon.png"),
        ("logo.png", "logo.png"),
    ):
        src_p = assets_dir / src_name
        if src_p.exists():
            (out / dst_name).write_bytes(src_p.read_bytes())


def export_dashboard(db, html_out=DEFAULT_HTML, json_out=DEFAULT_EXPORT_JSON, agent_dir=None, base_url="https://atlas.zhang.sarl"):
    """Export SQLite payload to JSON, render public radar.html, and optionally emit static Agent/RSS bundle."""
    payload = build_export_payload(db, mode="public")
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    html_text = render_html(payload)
    html_out.parent.mkdir(parents=True, exist_ok=True)
    html_out.write_text(html_text, encoding="utf-8")
    if agent_dir is not None:
        ad = Path(agent_dir)
        ad.mkdir(parents=True, exist_ok=True)
        (ad / "index.html").write_text(
            render_html(payload, data_url="/api/latest.json", boot_url="/api/boot.json"),
            encoding="utf-8",
        )
        export_agent_bundle(payload, ad, base_url=base_url)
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
                elif self.path == "/api/memo":
                    res = generate_memo(conn, data.get("project_id"))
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
    load_dotenv()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("collect", help="采集全部内置与本地信源")
    a.add_argument("--source", default=None, help="仅采集指定信源名称")
    a.add_argument("--pages", type=int, default=1, help="分页采集页数（如 3 可拉长至近月窗口）")
    a.add_argument("--since", default=None, help="按发布日期回溯至 YYYY-MM-DD（自动翻页并按月切片 Show HN）")
    a.add_argument("--max-pages", type=int, default=200, help="--since 模式下单信源最大翻页数")
    a.add_argument("--backfill-only", action="store_true", help="--since 模式下仅采集支持深度回溯的核心信源")
    a.add_argument("--cn-backfill-only", action="store_true", help="--since 模式下仅采集 4 个中文深度回溯信源")
    a.add_argument("--exclude-sources", default="", help="跳过指定信源（逗号分隔）")
    a.add_argument("--min-hn-points", type=int, default=30, help="--since 模式下 Show HN 最低点赞门槛")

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

    a = sub.add_parser("digest", help="生成日/周/月简报")
    a.add_argument("--period", choices=["all", "day", "week", "month"], default="all")
    a.add_argument("--limit-periods", type=int, default=6, help="最多重生成最近 N 期")
    a.add_argument("--no-llm", action="store_true", help="跳过 LLM 导语，纯本地聚合生成")
    a.add_argument("--skip-existing", action="store_true", help="跳过已有正文的期数（便于历史补跑断点续跑）")
    a.add_argument("--include-incomplete", action="store_true", help="允许生成尚未结束的自然月月报（默认只出已完结月份）")

    a = sub.add_parser("memo", help="为指定项目生成 1 页初筛备忘录")
    a.add_argument("project_id")

    sub.add_parser("reset-cards", help="清空已生成项目卡和信号（保留原始采集和人工反馈）")

    a = sub.add_parser("export", help="导出数据并生成公开静态版 pilot/radar.html")
    a.add_argument("--out", type=Path, default=DEFAULT_HTML)
    a.add_argument("--json-out", type=Path, default=DEFAULT_EXPORT_JSON)
    a.add_argument("--agent-dir", type=Path, default=None, help="同步导出静态站点及 llms.txt / skill / rss / api 包目录")
    a.add_argument("--base-url", default="https://atlas.zhang.sarl")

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
        excludes = [x.strip() for x in (args.exclude_sources or "").split(",") if x.strip()]
        return int(collect(
            db,
            source_filter=args.source,
            pages=args.pages,
            since=args.since,
            max_pages=args.max_pages,
            backfill_only=args.backfill_only,
            cn_backfill_only=args.cn_backfill_only,
            exclude_sources=excludes,
            min_hn_points=args.min_hn_points,
        ))
    if args.command == "screen":
        print(dump_json(screen(db, limit=args.limit, batch_size=args.batch_size, workers=args.workers)))
    elif args.command == "enrich":
        print(dump_json(enrich(db, limit=args.limit, workers=args.workers)))
    elif args.command == "add":
        print(dump_json(add_url_item(db, args.url, source=args.source)))
    elif args.command == "digest":
        print(dump_json(generate_digests(
            db,
            period=args.period,
            use_llm=not args.no_llm,
            limit_periods=args.limit_periods,
            skip_existing=args.skip_existing,
            include_incomplete=args.include_incomplete,
        )))
    elif args.command == "memo":
        print(dump_json(generate_memo(db, args.project_id)))
    elif args.command == "reset-cards":
        reset_cards(db)
        print("已清空 projects 和 signals。")
    elif args.command == "export":
        print(dump_json(export_dashboard(db, html_out=args.out, json_out=args.json_out, agent_dir=args.agent_dir, base_url=args.base_url)))
    elif args.command == "stats":
        print_stats(db)
    elif args.command == "import-feedback":
        print("已导入反馈条数", import_feedback(db, args.file))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
