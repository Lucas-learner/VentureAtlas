"""投迹研判试验台。Python 3.9+、SQLite 和 curl。"""
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parent
INDEXES = {
    "投中网": ("https://www.chinaventure.com.cn/", r"/news/\d+-\d{8}-\d+\.html"),
    "Glean": ("https://www.glean.com/press", r"/press/[a-z0-9-]+"),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, url TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS versions(id TEXT, available TEXT, recorded TEXT NOT NULL, payload TEXT NOT NULL,
                                    PRIMARY KEY(id,available));
CREATE TABLE IF NOT EXISTS queue(url TEXT PRIMARY KEY, source TEXT NOT NULL, discovered TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS captures(url TEXT, digest TEXT, fetched TEXT NOT NULL, title TEXT,
                                    excerpt TEXT, published TEXT, PRIMARY KEY(url,digest));
CREATE TABLE IF NOT EXISTS runs(time TEXT, source TEXT, status TEXT, found INTEGER, added INTEGER, message TEXT);
CREATE TABLE IF NOT EXISTS screens(url TEXT, digest TEXT, reason TEXT NOT NULL, reviewed TEXT NOT NULL,
                                   PRIMARY KEY(url,digest));
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def apply_review(db, path):
    bundle = json.loads(Path(path).read_text())
    added = 0
    with db:
        for source in bundle["sources"]:
            value = dump(source)
            old = db.execute("SELECT payload FROM sources WHERE id=?", (source["id"],)).fetchone()
            if old and old[0] != value:
                raise ValueError("证据编号已存在且内容不同，请为更正分配新编号")
            db.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?)", (source["id"], source["url"], value))
        for row in bundle["versions"]:
            available = date.fromisoformat(row["available"])
            if date.fromisoformat(row["disclosed"]) > available:
                raise ValueError("披露时间晚于回放版本")
            if row["status"] not in ("确认", "报道", "待核", "排除", "线索"):
                raise ValueError("未知复核状态")
            if row["amount"] is not None and (type(row["amount"]) is not int or row["amount"] <= 0
                                               or not re.fullmatch("[A-Z]{3}", row["currency"])):
                raise ValueError("精确金额需要正整数原币单位及币种")
            if not row["evidence"]:
                raise ValueError("每个版本需要证据")
            for key in row["evidence"]:
                record = db.execute("SELECT payload FROM sources WHERE id=?", (key,)).fetchone()
                if not record or json.loads(record[0])["published"] > row["available"]:
                    raise ValueError(f"证据缺失或尚未公开 {key}")
            value = dump(row)
            key = (row["id"], row["available"])
            old = db.execute("SELECT payload FROM versions WHERE id=? AND available=?", key).fetchone()
            if old and old[0] != value:
                raise ValueError("历史版本不可覆盖，请提交后续版本")
            added += db.execute("INSERT OR IGNORE INTO versions VALUES(?,?,?,?)", (*key, now(), value)).rowcount
    return added


def report(db, start, end, asof, reported=False):
    if date.fromisoformat(start) >= date.fromisoformat(end):
        raise ValueError("结束日须晚于开始日")
    date.fromisoformat(asof)
    latest = {}
    for key, payload in db.execute("SELECT id,payload FROM versions WHERE available<=? ORDER BY available", (asof,)):
        latest[key] = json.loads(payload)
    scope = [v for v in latest.values() if start <= v["disclosed"] < end]
    accepted = {"确认", "报道"} if reported else {"确认"}
    rows = sorted((v for v in scope if v["status"] in accepted), key=lambda v: (v["disclosed"], v["id"]))
    amounts = defaultdict(list)
    for v in rows:
        if v["amount"] is not None:
            amounts[v["currency"]].append(v["amount"])
    n = sum(map(len, amounts.values()))
    return {"start": start, "end_exclusive": end, "evidence_as_of": asof,
            "status_counts": dict(Counter(v["status"] for v in scope)), "rounds": len(rows),
            "markets": dict(Counter(v["market"] for v in rows)), "exact_rounds": n,
            "coverage": n / len(rows) if rows else None,
            "currencies": {c: {"sum": sum(a), "max_share": max(a)/sum(a), "without_largest": sum(a)-max(a)}
                           for c, a in amounts.items()}, "events": rows}


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.title, self.words = [], [], []
        self.in_title = False
        self.hidden = 0
        self.published = ""
        self.description = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag in ("script", "style"):
            self.hidden += 1
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            key = attrs.get("property") or attrs.get("name")
            if key == "article:published_time":
                self.published = attrs.get("content", "")
            if key in ("description", "og:description") and attrs.get("content"):
                self.description = attrs["content"]

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data.strip())
        if not self.hidden and data.strip():
            self.words.append(" ".join(data.split()))


def read_page(url):
    response = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                               "--proto", "=https", "--proto-redir", "=https", "--max-time", "25",
                               "--retry", "1", "--max-filesize", "6000000", url],
                              capture_output=True, check=False)
    if response.returncode:
        raise OSError(response.stderr.decode(errors="replace").strip())
    p = Page()
    p.feed(response.stdout.decode("utf-8"))
    return p


def capture(db, url):
    page = read_page(url)
    title = " ".join(page.title)
    if not title or not page.words:
        raise ValueError("文章缺少标题或可读正文")
    if not page.published:
        for line in page.words:
            published = re.search(r"\b(20\d\d-\d\d-\d\d)(?: \d\d:\d\d:\d\d)?\b", line)
            if published and len(line) < 45:
                page.published = published[1]
                break
            published = re.search(r"Published\s+([A-Z][a-z]{2})\s+(\d{1,2}),\s+(20\d\d)", line)
            if published:
                page.published = datetime.strptime(" ".join(published.groups()), "%b %d %Y").date().isoformat()
                break
    lead = next((line for line in page.words if len(line)>80 and any(term in line for term in
                 ("announced", "announces", "融资", "投资", "披露"))), "")
    excerpt = (page.description or lead or title)[:480]
    digest = hashlib.sha256(" ".join(page.words).encode()).hexdigest()
    with db:
        db.execute("""INSERT INTO captures VALUES(?,?,?,?,?,?) ON CONFLICT(url,digest) DO UPDATE
                      SET fetched=excluded.fetched, title=excluded.title, excerpt=excluded.excerpt,
                          published=excluded.published""",
                   (url, digest, now(), title, excerpt, page.published))


def collect(db, limit):
    partial = False
    for name, (index, pattern) in INDEXES.items():
        found = added = 0
        errors = []
        try:
            page = read_page(index)
            links = {}
            for href in page.links:
                parsed = urlsplit(urljoin(index, href))
                if parsed.netloc == urlsplit(index).netloc and re.fullmatch(pattern, parsed.path):
                    links["https://" + parsed.netloc + parsed.path] = None
            if not links:
                raise ValueError("列表无可识别文章，需检查结构")
            found = len(links)
            with db:
                for url in links:
                    added += db.execute("INSERT OR IGNORE INTO queue VALUES(?,?,?)", (url, name, now())).rowcount
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
        if found:
            pending = db.execute("""SELECT url FROM queue q WHERE source=? AND NOT EXISTS
                                 (SELECT 1 FROM captures c WHERE c.url=q.url)
                                 ORDER BY discovered,url LIMIT ?""", (name, limit)).fetchall()
            for (url,) in pending:
                try:
                    capture(db, url)
                except (OSError, ValueError) as exc:
                    errors.append(f"{url} {exc}")
        status = "失败" if not found else ("部分失败" if errors else "成功")
        with db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)", (now(), name, status, found, added, " | ".join(errors)))
        print(dump({"source": name, "status": status, "found": found, "new_links": added, "errors": errors}))
        partial |= bool(errors)
    return partial


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=ROOT / "var/atlas.sqlite3")
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("review")
    a.add_argument("file", nargs="?", default=ROOT / "pilot/reference.json")
    a = sub.add_parser("report")
    a.add_argument("start")
    a.add_argument("end")
    a.add_argument("--as-of", default="9999-12-31", help="历史材料可用日期（模拟）")
    a.add_argument("--reported", action="store_true", help="含具名媒体报道")
    a = sub.add_parser("collect")
    a.add_argument("--limit", type=int, default=2, help="每源单次补取正文数")
    sub.add_parser("queue")
    sub.add_parser("status", help="每源最近批次及待处理的链接数")
    a = sub.add_parser("article", help="从同一来源补取或重读指定历史文章")
    a.add_argument("url")
    a = sub.add_parser("screen", help="记录当前文章版本的复核结论或关联事件编号")
    a.add_argument("url")
    a.add_argument("reason")
    args = p.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.db)
    db.executescript(SCHEMA)
    if args.command == "review":
        print("新增复核版本", apply_review(db, args.file))
    elif args.command == "report":
        print(json.dumps(report(db, args.start, args.end, args.as_of, args.reported), ensure_ascii=False, indent=2))
    elif args.command == "collect":
        if args.limit < 0:
            p.error("limit 必须非负")
        return int(collect(db, args.limit))
    elif args.command == "article":
        target = urlsplit(args.url)
        name = next((name for name, (index, pattern) in INDEXES.items()
                     if target.scheme == "https" and target.netloc == urlsplit(index).netloc
                     and re.fullmatch(pattern, target.path) and not (target.query or target.fragment)), None)
        if not name:
            p.error("此地址不属于已接入来源的文章")
        with db:
            db.execute("INSERT OR IGNORE INTO queue VALUES(?,?,?)", (args.url, name, now()))
        capture(db, args.url)
    elif args.command == "queue":
        for row in db.execute("""SELECT q.source, c.url,c.title,c.excerpt,c.published FROM queue q
             JOIN captures c USING(url) WHERE NOT EXISTS(SELECT 1 FROM screens s WHERE s.url=c.url AND s.digest=c.digest)
             AND c.fetched=(SELECT MAX(v.fetched) FROM captures v WHERE v.url=c.url) ORDER BY q.discovered"""):
            print(dump(dict(zip(("source","url","title","excerpt","published"), row))))
    elif args.command == "status":
        for name in INDEXES:
            latest = db.execute("""SELECT time,status,found,added,message FROM runs
                                   WHERE source=? ORDER BY rowid DESC LIMIT 1""",(name,)).fetchone()
            totals = db.execute("""SELECT COUNT(*), COUNT(c.url), COUNT(s.url) FROM queue q
                LEFT JOIN captures c ON c.url=q.url AND c.fetched=(SELECT MAX(v.fetched) FROM captures v WHERE v.url=q.url)
                LEFT JOIN screens s ON s.url=c.url AND s.digest=c.digest WHERE q.source=?""",(name,)).fetchone()
            print(dump({"source": name, "last_run": dict(zip(("utc","status","found","new_links","message"), latest or ())),
                        "known_links":totals[0], "awaiting_fetch":totals[0]-totals[1],
                        "awaiting_review":totals[1]-totals[2], "reviewed":totals[2]}))
    else:
        c = db.execute("SELECT digest FROM captures WHERE url=? ORDER BY fetched DESC LIMIT 1", (args.url,)).fetchone()
        if not c:
            p.error("这条文章尚未采集")
        with db:
            db.execute("INSERT OR IGNORE INTO screens VALUES(?,?,?,?)", (args.url, c[0], args.reason, now()))
    db.close()


if __name__ == "__main__":
    raise SystemExit(main())
