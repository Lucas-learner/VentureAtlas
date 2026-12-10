#!/usr/bin/env python3
"""Format and push the latest daily/weekly/monthly digest from SQLite via shared notify CLI."""

import argparse
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "var" / "radar.sqlite3"
DEFAULT_NOTIFY = Path.home() / ".local" / "bin" / "notify"


def format_digest_card(row, base_url):
    """Build concise Feishu title, markdown body, and deep-link URL for a digest row."""
    ptype = row["period_type"]
    pkey = row["period_key"]
    title = row["title"]
    summary = (row["summary"] or "").strip()
    funding_sum = (row["funding_summary"] or "").strip()
    metrics = json.loads(row["metrics_json"] or "{}")
    sections = json.loads(row["sections_json"] or "{}")
    highlights = json.loads(row["highlights_json"] or "[]")

    lines = []
    if ptype in ("week", "month") and sections.get("themes"):
        if sections.get("headline"):
            lines.append(f"**核心判断**：{sections['headline']}")
            lines.append("")
        if summary:
            lines.append(summary)
            lines.append("")
        lines.append("**核心主线**")
        for t in (sections.get("themes") or [])[:4]:
            comps = "、".join(c["name"] for c in (t.get("companies") or [])[:3])
            suffix = f"（{comps}）" if comps else ""
            lines.append(f"• **{t['title']}**{suffix}")
        cap = (sections.get("capital_takeaway") or funding_sum).strip()
        if cap:
            lines.extend(["", f"**资金动向**：{cap}"])
    else:
        total = metrics.get("total", 0)
        hw = metrics.get("hw", 0)
        app = metrics.get("app", 0)
        fc = metrics.get("funding_count", 0)
        lines.append(f"**覆盖**：{total} 家公司（硬件 {hw} / 应用 {app}）· 融资 {fc} 笔")
        if summary:
            lines.extend(["", summary])
        if highlights:
            lines.extend(["", "**本期重点项目**"])
            for h in highlights[:5]:
                lines.append(f"• **{h['name']}**（{h.get('sub_sector', '')}）：{h.get('one_liner', '')}")
        if funding_sum:
            lines.extend(["", f"**资金**：{funding_sum}"])

    base = base_url.rstrip("/")
    url = f"{base}/#digest={ptype}:{pkey}"
    return title, "\n".join(lines), url


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--period", choices=["day", "week", "month"], required=True)
    p.add_argument("--base-url", default="https://atlas.zhang.sarl")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    if not args.db.exists():
        print(f"[push_digest] 数据库不存在: {args.db}")
        return 1

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """SELECT period_type, period_key, title, summary, highlights_json, funding_summary, metrics_json, sections_json
           FROM digests WHERE period_type=? ORDER BY period_key DESC LIMIT 1""",
        (args.period,),
    ).fetchone()
    conn.close()

    if not row:
        print(f"[push_digest] 暂无 {args.period} 简报，跳过推送。")
        return 0

    title, body, url = format_digest_card(row, args.base_url)
    if args.dry_run:
        print(f"TITLE: {title}\nURL: {url}\n--- BODY ---\n{body}")
        return 0

    notify_bin = str(DEFAULT_NOTIFY) if DEFAULT_NOTIFY.exists() else (shutil.which("notify") or "notify")
    proc = subprocess.run(
        [
            notify_bin,
            "--channel", "digest",
            "--level", "info",
            "--source", "VentureAtlas",
            "--allow-unconfigured",
            "--title", title,
            "--body", body,
            "--url", url,
            "--url-label", "打开投迹简报",
        ],
        check=False,
    )
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
