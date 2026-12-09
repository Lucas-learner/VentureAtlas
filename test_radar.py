import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import radar


RSS_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Demo</title>
  <item>
    <title>RoboHand&bull; Launches Tactile Gripper\x07</title>
    <link>https://example.com/robohand</link>
    <pubDate>Wed, 09 Dec 2026 12:00:00 +0000</pubDate>
    <description>&lt;p&gt;Dexterous hand for assembly.&lt;/p&gt;</description>
  </item>
</channel></rss>"""

ATOM_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>PocketNote Open Pendant</title>
    <link rel="alternate" href="https://example.com/pocketnote"/>
    <published>2026-12-08T22:26:23Z</published>
    <summary>BLE wearable note taker</summary>
  </entry>
</feed>"""

YC_FIXTURE = json.dumps({
    "hits": [{
        "id": 1,
        "title": "Artie Catalog: AI data catalog",
        "tagline": "Connect warehouse in minutes.",
        "slug": "znm-artie",
        "search_path": "https://www.ycombinator.com/launches/znm-artie",
        "created_at": "2026-12-08T18:54:36.238Z",
        "company": {"name": "Artie", "url": "https://www.artie.com/", "batch": "S23", "tags": ["AI"]},
    }]
})

HN_FIXTURE = json.dumps({
    "hits": [{
        "objectID": "50822134",
        "title": "Show HN: Acme Terminal",
        "url": "https://acmeterminal.com/",
        "created_at": "2026-12-09T13:08:43Z",
        "story_text": "<p>Hardware instrument reference</p>",
        "points": 22,
        "num_comments": 5,
    }]
})

PEDAILY_FIXTURE = """
<ul>
  <li><a href="https://news.pedaily.cn/202612/573040.shtml"><img src="a.jpg"/></a>
      <a href="https://news.pedaily.cn/202612/573040.shtml">汉阳科技完成近2亿元新一轮融资，深耕扫雪机器人赛道</a>
      <span>2026-12-06 16:30</span></li>
</ul>
"""


class RadarTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        radar.ensure_schema(self.db)

    def test_parsers(self):
        rss_items = radar.parse_source_payload("rss_paged", RSS_FIXTURE, "2026-12-09")
        self.assertEqual(len(rss_items), 1)
        self.assertEqual(rss_items[0]["published"], "2026-12-09")
        self.assertIn("RoboHand•", rss_items[0]["title"])
        self.assertEqual(rss_items[0]["summary"], "Dexterous hand for assembly.")

        atom_items = radar.parse_source_payload("atom", ATOM_FIXTURE, "2026-12-09")
        self.assertEqual(atom_items[0]["published"], "2026-12-08")
        self.assertEqual(atom_items[0]["url"], "https://example.com/pocketnote")

        yc_items = radar.parse_source_payload("yc_json_paged", YC_FIXTURE, "2026-12-09")
        self.assertEqual(yc_items[0]["extra"]["company_url"], "https://www.artie.com/")

        hn_items = radar.parse_source_payload("hn_json_paged", HN_FIXTURE, "2026-12-09")
        self.assertEqual(hn_items[0]["url"], "https://news.ycombinator.com/item?id=50822134")
        self.assertEqual(hn_items[0]["extra"]["story_url"], "https://acmeterminal.com/")

        pd_items = radar.parse_source_payload("pedaily_paged", PEDAILY_FIXTURE, "2026-12-09")
        self.assertEqual(len(pd_items), 1)
        self.assertEqual(pd_items[0]["published"], "2026-12-06")
        self.assertIn("汉阳科技", pd_items[0]["title"])

    def test_collect_pagination_and_failure_isolation(self):
        two_sources = [
            ("BadSource", "rss_paged", "global_news", "https://bad.local/rss"),
            ("PagedSource", "rss_paged", "global_news", "https://good.local/rss"),
        ]
        # BadSource fails on page 1; PagedSource succeeds on page 1 and hits 404 on page 2
        with patch.object(radar, "SOURCES", two_sources), \
             patch("radar.fetch_url", side_effect=[OSError("timeout"), RSS_FIXTURE, OSError("404")]), \
             contextlib.redirect_stdout(io.StringIO()):
            failed = radar.collect(self.db, pages=2)
        self.assertTrue(failed)
        runs = self.db.execute("SELECT source, status, found, added, message FROM runs ORDER BY rowid").fetchall()
        self.assertEqual(runs[0][:4], ("BadSource", "失败", 0, 0))
        self.assertEqual(runs[1][:4], ("PagedSource", "成功", 1, 1))
        self.assertIn("第2页停止", runs[1][4])

    def test_v1_schema_migration(self):
        legacy_db = sqlite3.connect(":memory:")
        self.addCleanup(legacy_db.close)
        legacy_db.executescript("""
            CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT, aliases_json TEXT, canonical_url TEXT,
                                 domain TEXT, sub_sector TEXT, market TEXT, lead TEXT, open_question TEXT,
                                 is_baseline INTEGER DEFAULT 0, first_seen TEXT, updated_at TEXT);
            CREATE TABLE feedback(project_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, note TEXT, updated_at TEXT NOT NULL);
            INSERT INTO feedback VALUES('p1', 'worth_digging', '值得约', '2026-12-09');
            INSERT INTO feedback VALUES('p2', 'bad_card', '太长', '2026-12-09');
        """)
        radar.ensure_schema(legacy_db)
        p_cols = {r[1] for r in legacy_db.execute("PRAGMA table_info(projects)").fetchall()}
        self.assertTrue({"one_liner", "entity_type"} <= p_cols)
        rows = dict((r[0], r[1:]) for r in legacy_db.execute("SELECT project_id, watched, relevance, card_issue, note FROM feedback").fetchall())
        self.assertEqual(rows["p1"], (0, "follow", 0, "值得约"))
        self.assertEqual(rows["p2"], (0, "", 1, "太长"))

    def test_llm_thinking_extraction_and_fenced_json(self):
        resp = {
            "content": [
                {"type": "thinking", "thinking": "Let me analyze..."},
                {"type": "text", "text": "Here is the JSON:\n```json\n[{\"url\":\"https://a.com\",\"keep\":true}]\n```"},
            ]
        }
        text = radar.extract_anthropic_text(resp)
        parsed = radar.parse_json_response(text)
        self.assertEqual(parsed, [{"url": "https://a.com", "keep": True}])

    def test_entity_merge_controlled_sector_and_idempotency(self):
        card1 = {
            "project_name": "Kestrel Bot",
            "aliases": ["Kestrel"],
            "canonical_url": "https://github.com/kestrel-ai/bot/releases",
            "domain": "AI 硬件",
            "sub_sector": "具身与机器人",
            "entity_type": "创业团队",
            "market": "美国",
            "one_liner": "给中小仓库管理员提供语音指挥的桌面分拣机械臂。",
            "lead": "通过端侧视觉闭环把误抓率压低，在试点仓中实现日均千件自动分拣。",
            "signal_date": "2026-12-08",
            "signal_type": "开源硬件与社区",
            "signal_summary": "在 GitHub 发布控制固件。",
            "evidence_label": "GitHub 仓库",
            "open_question": "实际负载与量产成本未知。",
            "funding": None,
        }
        card2 = {
            "project_name": "Kestrel",
            "aliases": ["Kestrel Robotics"],
            "canonical_url": "https://github.com/kestrel-ai/bot",
            "domain": "AI 硬件",
            "sub_sector": "具身与机器人",
            "entity_type": "创业团队",
            "market": "美国",
            "one_liner": "给中小仓库管理员提供语音指挥的分拣机械臂。",
            "lead": "用端侧视觉闭环替代传统示教编程，管理员口述规则即可在货架工位完成混杂件分拣。",
            "signal_date": "2026-12-09",
            "signal_type": "融资动态",
            "signal_summary": "完成 500 万美元种子轮融资。",
            "evidence_label": "融资报道",
            "open_question": "试点转化成年度合同的比例未知。",
            "funding": {
                "round": "Seed",
                "amount_raw": "$5M",
                "investors": ["Acme Ventures"],
                "summary": "仓储分拣机械臂视觉控制模组。",
            },
        }
        pid1, m1 = radar.upsert_enriched_project(self.db, "https://src1.com", "Show HN", "https://github.com/kestrel-ai/bot", card1)
        pid2, m2 = radar.upsert_enriched_project(self.db, "https://src2.com", "TechCrunch AI", "https://src2.com", card2)
        self.assertFalse(m1)
        self.assertTrue(m2)
        self.assertEqual(pid1, pid2)
        radar.upsert_enriched_project(self.db, "https://src2.com", "TechCrunch AI", "https://src2.com", card2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM signals").fetchone()[0], 2)

        # Two distinct startups both mistakenly citing techcrunch.com article URLs must NOT merge
        c_tc1 = dict(card1, project_name="AlphaBot", aliases=[], canonical_url="https://techcrunch.com/2026/12/01/alphabot/")
        c_tc2 = dict(card1, project_name="BetaFlow", aliases=[], canonical_url="https://techcrunch.com/2026/12/02/betaflow/")
        p_a, _ = radar.upsert_enriched_project(self.db, "https://techcrunch.com/1", "TechCrunch AI", "https://techcrunch.com/1", c_tc1)
        p_b, merged_b = radar.upsert_enriched_project(self.db, "https://techcrunch.com/2", "TechCrunch AI", "https://techcrunch.com/2", c_tc2)
        self.assertFalse(merged_b)
        self.assertNotEqual(p_a, p_b)
        self.assertEqual(self.db.execute("SELECT canonical_url FROM projects WHERE id=?", (p_a,)).fetchone()[0], "")

    def test_funding_export_and_non_overlapping_feedback(self):
        card = {
            "project_name": "汉阳科技",
            "aliases": ["Yarbo"],
            "canonical_url": "https://yarbo.com",
            "domain": "AI 硬件",
            "sub_sector": "具身与机器人",
            "entity_type": "创业团队",
            "market": "中国",
            "one_liner": "面向北美独栋住宅庭院的模块化扫雪割草机器人。",
            "lead": "以扫雪重载主机为通用底盘底座，用户通过快速更换模组兼容割草与吹叶，实现一台机器全年使用。",
            "signal_date": "2026-12-09",
            "signal_type": "融资动态",
            "signal_summary": "完成近 2 亿元新一轮融资。",
            "evidence_label": "投资界报道",
            "open_question": "北美冬季复购与售后维修成本未知。",
            "funding": {
                "round": "新一轮",
                "amount_raw": "近2亿元",
                "investors": ["某产业资本"],
                "summary": "庭院扫雪机器人量产交付。",
            },
        }
        pid, _ = radar.upsert_enriched_project(self.db, "https://news.pedaily.cn/202612/573040.shtml", "投资界 Pedaily", "https://news.pedaily.cn/202612/573040.shtml", card)
        with tempfile.TemporaryDirectory() as td:
            fb_file = Path(td) / "fb.json"
            fb_file.write_text(json.dumps([{"project_id": pid, "watched": True, "relevance": "follow", "card_issue": True, "note": "补充单价"}]), encoding="utf-8")
            self.assertEqual(radar.import_feedback(self.db, fb_file), 1)
            html_out = Path(td) / "radar.html"
            json_out = Path(td) / "radar.json"
            res = radar.export_dashboard(self.db, html_out=html_out, json_out=json_out)
            self.assertEqual(res["projects"], 1)
            self.assertEqual(res["funding_events"], 1)
            html_text = html_out.read_text(encoding="utf-8")
            for required in (
                "全部项目", "我的关注", "细分赛道分布", "投资轮次", "高频投资方",
                "产品形态与业务", "值得跟进", "标为噪音", "卡片待改", "#fafaf8", "data-theme", "汉阳科技"
            ):
                self.assertIn(required, html_text)
            self.assertNotIn("自动发现", html_text)
            self.assertNotIn("历史基线样例", html_text)


if __name__ == "__main__":
    unittest.main()
