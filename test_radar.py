import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request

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

CHINAVENTURE_FIXTURE = """
<div>
  <a href="/news/114-20261209-394406.html">灵动佳芯完成超亿元A轮融资 本轮融资由宁德时代与元禾璞华联合领投 投中网 · 8小时前</a>
</div>
"""


class RadarTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        radar.ensure_schema(self.db)

    def test_parsers_and_local_sources(self):
        rss_items = radar.parse_source_payload("rss_paged", RSS_FIXTURE, "2026-12-09")
        self.assertEqual(len(rss_items), 1)
        self.assertEqual(rss_items[0]["published"], "2026-12-09")
        self.assertIn("RoboHand•", rss_items[0]["title"])

        atom_items = radar.parse_source_payload("atom", ATOM_FIXTURE, "2026-12-09")
        self.assertEqual(atom_items[0]["published"], "2026-12-08")

        yc_items = radar.parse_source_payload("yc_json_paged", YC_FIXTURE, "2026-12-09")
        self.assertEqual(yc_items[0]["extra"]["company_url"], "https://www.artie.com/")

        hn_items = radar.parse_source_payload("hn_json_paged", HN_FIXTURE, "2026-12-09")
        self.assertEqual(hn_items[0]["extra"]["story_url"], "https://acmeterminal.com/")

        pd_items = radar.parse_source_payload("pedaily_paged", PEDAILY_FIXTURE, "2026-12-09")
        self.assertEqual(pd_items[0]["published"], "2026-12-06")

        cv_items = radar.parse_source_payload("chinaventure_html", CHINAVENTURE_FIXTURE, "2026-12-09")
        self.assertEqual(len(cv_items), 1)
        self.assertEqual(cv_items[0]["url"], "https://www.chinaventure.com.cn/news/114-20261209-394406.html")
        self.assertEqual(cv_items[0]["published"], "2026-12-09")
        self.assertIn("灵动佳芯", cv_items[0]["title"])

        with tempfile.TemporaryDirectory() as td:
            loc = Path(td) / "sources.local.json"
            loc.write_text(json.dumps([
                {"name": "阿尔法公社(微信RSS)", "kind": "atom", "group": "cn_wechat", "url": "http://127.0.0.1:4000/a.atom"}
            ]), encoding="utf-8")
            all_src = radar.get_all_sources(loc)
            self.assertEqual(len(all_src), len(radar.SOURCES) + 1)
            self.assertEqual(all_src[-1][0], "阿尔法公社(微信RSS)")

    def test_miracleplus_picks_original_project_updates(self):
        posts = [
            {
                "linkInfo": {
                    "title": "奇绩创坛秋季创业营完整项目名单",
                    "linkUrl": "https://mp.weixin.qq.com/s/cohort",
                },
                "createdAt": "2026-12-07T06:17:13.867Z",
            },
            {
                "linkInfo": {
                    "title": "第一次创业怎么找客户｜奇绩创业公开课",
                    "linkUrl": "https://mp.weixin.qq.com/s/lecture",
                },
                "createdAt": "2026-12-05T06:17:13.867Z",
            },
        ]
        state = json.dumps({"props": {"pageProps": {"posts": posts}}})
        page = f'<script id="__NEXT_DATA__" type="application/json">{state}</script>'
        items = radar.parse_source_payload("miracleplus_posts", page)
        self.assertEqual([(item["url"], item["published"]) for item in items], [
            ("https://mp.weixin.qq.com/s/cohort", "2026-12-07"),
        ])

    def test_collect_pagination_and_failure_isolation(self):
        two_sources = [
            ("BadSource", "rss_paged", "global_news", "https://bad.local/rss"),
            ("PagedSource", "rss_paged", "global_news", "https://good.local/rss"),
        ]
        with patch.object(radar, "get_all_sources", return_value=two_sources), \
             patch("radar.fetch_url", side_effect=[OSError("timeout"), RSS_FIXTURE, OSError("404")]), \
             contextlib.redirect_stdout(io.StringIO()):
            failed = radar.collect(self.db, pages=2)
        self.assertTrue(failed)
        runs = self.db.execute("SELECT source, status, found, added, message FROM runs ORDER BY rowid").fetchall()
        self.assertEqual(runs[0][:4], ("BadSource", "失败", 0, 0))
        self.assertEqual(runs[1][:4], ("PagedSource", "成功", 1, 1))
        self.assertIn("第2页停止", runs[1][4])

    def test_v1_and_v2_schema_migration(self):
        legacy_db = sqlite3.connect(":memory:")
        self.addCleanup(legacy_db.close)
        legacy_db.executescript("""
            CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT, aliases_json TEXT, canonical_url TEXT,
                                 domain TEXT, sub_sector TEXT, market TEXT, lead TEXT, open_question TEXT,
                                 is_baseline INTEGER DEFAULT 0, first_seen TEXT, updated_at TEXT);
            CREATE TABLE feedback(project_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, note TEXT, updated_at TEXT NOT NULL);
            INSERT INTO feedback VALUES('p1', 'worth_digging', '值得约', '2026-12-09');
        """)
        radar.ensure_schema(legacy_db)
        fb_cols = {r[1] for r in legacy_db.execute("PRAGMA table_info(feedback)").fetchall()}
        self.assertTrue({"watched", "is_read", "relevance", "card_issue", "note"} <= fb_cols)
        row = legacy_db.execute("SELECT watched, is_read, relevance, card_issue, note FROM feedback WHERE project_id='p1'").fetchone()
        self.assertEqual(row, (0, 0, "follow", 0, "值得约"))

        # v2 feedback table (no is_read) migrated via ALTER TABLE must also work with save_single_feedback
        v2_db = sqlite3.connect(":memory:")
        self.addCleanup(v2_db.close)
        v2_db.executescript("""
            CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT, aliases_json TEXT, canonical_url TEXT,
                                 domain TEXT, sub_sector TEXT, market TEXT, one_liner TEXT, entity_type TEXT,
                                 lead TEXT, open_question TEXT, is_baseline INTEGER DEFAULT 0, first_seen TEXT, updated_at TEXT);
            CREATE TABLE feedback(project_id TEXT PRIMARY KEY, watched INTEGER DEFAULT 0, relevance TEXT DEFAULT '',
                                 card_issue INTEGER DEFAULT 0, note TEXT DEFAULT '', updated_at TEXT NOT NULL);
        """)
        radar.ensure_schema(v2_db)
        radar.save_single_feedback(v2_db, {"project_id": "p2", "watched": True, "is_read": True, "relevance": "follow", "note": "ok"})
        row2 = v2_db.execute("SELECT watched, is_read, relevance, note FROM feedback WHERE project_id='p2'").fetchone()
        self.assertEqual(row2, (1, 1, "follow", "ok"))

    def test_llm_thinking_extraction_and_fenced_json(self):
        resp = {
            "content": [
                {"type": "thinking", "thinking": "Let me analyze..."},
                {"type": "text", "text": "Here is the JSON:\n```json\n[{\"url\":\"https://a.com\",\"keep\":true}]\n```"},
            ]
        }
        self.assertEqual(radar.parse_json_response(radar.extract_anthropic_text(resp)), [{"url": "https://a.com", "keep": True}])

    def test_dotenv_and_deepseek_provider(self):
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env"
            env_file.write_text('DEEPSEEK_API_KEY="sk-ds-test"\nATLAS_MEMO_MODEL=deepseek-reasoner\n', encoding="utf-8")
            clean_env = {"ANTHROPIC_API_KEY": "sk-an", "ANTHROPIC_BASE_URL": "https://api.kimi.com"}
            with patch.dict(os.environ, clean_env, clear=True):
                radar.load_dotenv(env_file)
                cfg_screen = radar.resolve_llm_config("screen")
                cfg_memo = radar.resolve_llm_config("memo")
                self.assertEqual((cfg_screen["provider"], cfg_screen["protocol"], cfg_screen["model"]),
                                 ("deepseek", "openai", "deepseek-flash"))
                self.assertEqual(cfg_screen["endpoint"], "https://api.deepseek.com/chat/completions")
                self.assertEqual(cfg_memo["model"], "deepseek-reasoner")

                fake_stdout = json.dumps({
                    "choices": [{"message": {"content": '```json\n{"summary": "本期聚焦具身智能。"}\n```'}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 35},
                }).encode("utf-8")
                fake_proc = subprocess.CompletedProcess([], 0, stdout=fake_stdout, stderr=b"")
                with patch("subprocess.run", return_value=fake_proc):
                    parsed, meta = radar._call_llm_http("digest", "sys", "usr", items_count=3)
                self.assertEqual(parsed, {"summary": "本期聚焦具身智能。"})
                self.assertEqual((meta["input_tokens"], meta["output_tokens"], meta["model"]), (120, 35, "deepseek-flash"))

            # Anthropic fallback when DEEPSEEK_API_KEY is absent
            with patch.dict(os.environ, clean_env, clear=True):
                cfg_an = radar.resolve_llm_config("screen")
                self.assertEqual((cfg_an["provider"], cfg_an["protocol"]), ("anthropic", "anthropic"))

            # Comma-separated fallback chain: kimi -> deepseek on quota error
            chain_env = {
                "ATLAS_LLM_PROVIDER": "kimi,deepseek",
                "ATLAS_LLM_MODEL": "deepseek-flash",
                "DEEPSEEK_API_KEY": "sk-ds-test",
                "ANTHROPIC_API_KEY": "sk-an-test",
                "ANTHROPIC_BASE_URL": "https://api.kimi.com/coding/",
            }
            radar._EXHAUSTED_PROVIDERS.clear()
            with patch.dict(os.environ, chain_env, clear=True):
                chain = radar.resolve_llm_chain("screen")
                self.assertEqual([(c["provider"], c["model"]) for c in chain], [("anthropic", "kimi-for-coding"), ("deepseek", "deepseek-flash")])
                err_resp = subprocess.CompletedProcess([], 0, stdout=json.dumps({"type": "error", "error": {"type": "rate_limit_error", "message": "quota exceeded"}}).encode("utf-8"), stderr=b"")
                ok_resp = subprocess.CompletedProcess([], 0, stdout=json.dumps({"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode("utf-8"), stderr=b"")
                with patch("subprocess.run", side_effect=[err_resp, ok_resp]):
                    parsed, meta = radar._call_llm_http("screen", "sys", "usr", items_count=1)
                self.assertEqual(parsed, {"ok": True})
                self.assertEqual(meta["model"], "deepseek-flash")
                self.assertIn("anthropic", radar._EXHAUSTED_PROVIDERS)
            radar._EXHAUSTED_PROVIDERS.clear()

    def test_entity_merge_media_guard_and_idempotency(self):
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
        card2 = dict(card1, project_name="Kestrel", canonical_url="https://github.com/kestrel-ai/bot", signal_date="2026-12-09")
        pid1, m1 = radar.upsert_enriched_project(self.db, "https://src1.com", "Show HN", "https://github.com/kestrel-ai/bot", card1)
        pid2, m2 = radar.upsert_enriched_project(self.db, "https://src2.com", "TechCrunch AI", "https://src2.com", card2)
        self.assertFalse(m1)
        self.assertTrue(m2)
        self.assertEqual(pid1, pid2)

        c_tc1 = dict(card1, project_name="AlphaBot", aliases=[], canonical_url="https://techcrunch.com/2026/12/01/alphabot/")
        c_tc2 = dict(card1, project_name="BetaFlow", aliases=[], canonical_url="https://techcrunch.com/2026/12/02/betaflow/")
        p_a, _ = radar.upsert_enriched_project(self.db, "https://techcrunch.com/1", "TechCrunch AI", "https://techcrunch.com/1", c_tc1)
        p_b, merged_b = radar.upsert_enriched_project(self.db, "https://techcrunch.com/2", "TechCrunch AI", "https://techcrunch.com/2", c_tc2)
        self.assertFalse(merged_b)
        self.assertNotEqual(p_a, p_b)
        self.assertEqual(self.db.execute("SELECT canonical_url FROM projects WHERE id=?", (p_a,)).fetchone()[0], "")

        # A product card matched via alias must not overwrite a company-level aggregate profile,
        # and updated_at must track the latest signal (not first_seen).
        self.db.execute("UPDATE projects SET products_json=? WHERE id=?", (radar.dump_json(["Kestrel Arm"]), pid1))
        self.db.commit()
        c_prod = dict(card1, project_name="Kestrel Gallery", aliases=["Kestrel"], canonical_url="",
                      sub_sector="消费与内容应用", entity_type="大厂新品", one_liner="作品社区画廊", lead="社区画廊介绍",
                      signal_date="2026-12-11")
        p_c, merged_c = radar.upsert_enriched_project(self.db, "https://src3.com", "Product Hunt", "https://src3.com", c_prod)
        self.assertTrue(merged_c)
        self.assertEqual(p_c, pid1)
        row = self.db.execute("SELECT one_liner, sub_sector, entity_type, updated_at FROM projects WHERE id=?", (pid1,)).fetchone()
        self.assertEqual(row[0], card1["one_liner"])
        self.assertEqual(row[1], "具身与机器人")
        self.assertEqual(row[2], "创业团队")
        self.assertEqual(row[3], "2026-12-11")

    def test_zero_dropdown_export_dual_mode_and_local_server(self):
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
            "funding": {"round": "新一轮", "amount_raw": "近2亿元", "investors": ["某产业资本"], "summary": "庭院扫雪机器人量产交付。"},
        }
        pid, _ = radar.upsert_enriched_project(self.db, "https://news.pedaily.cn/202612/573040.shtml", "投资界 Pedaily", "https://news.pedaily.cn/202612/573040.shtml", card)
        with tempfile.TemporaryDirectory() as td:
            html_out = Path(td) / "radar.html"
            json_out = Path(td) / "radar.json"
            res = radar.export_dashboard(self.db, html_out=html_out, json_out=json_out)
            self.assertEqual(res["projects"], 1)
            public_html = html_out.read_text(encoding="utf-8")
            self.assertNotIn("<select", public_html)
            for forbidden in ("nav-unread", "btn-unread-only", "clear-local-read"):
                self.assertNotIn(forbidden, public_html)
            self.assertIn('"mode": "public"', public_html)
            for required in (
                "简报", "日报", "周报", "月报", "复制 Markdown", "drawer-memo",
                "设置", "舒适卡片", "紧凑列表", "digest-period-btn", "r-from", "r-to",
                "digest-themes", "digest-structure", "digest-bigtech", "digest-questions",
                "og:title", "public-foot", "copy-digest-link", "drawer-copy-link", "applyHashRoute",
                "具身与机器人", "世界模型与物理AI",
                "项目库", "资金流向", "我的关注", "细分赛道分布", "投资轮次", "高频投资方",
                "产品形态与业务", "company-drawer", "site-search", "汉阳科技"
            ):
                self.assertIn(required, public_html)

            self.assertEqual(radar._period_label("day", "2026-12-09"), "12月9日")
            self.assertEqual(radar._period_label("week", "2026-W50"), "12月7日–12月13日")
            self.assertEqual(radar._period_label("week", "2026-W49"), "11月30日–12月6日")
            self.assertEqual(radar._period_label("week", "2026-W01"), "2025年12月29日–2026年1月4日")
            self.assertEqual(radar._period_label("month", "2026-12"), "2026年12月")

            digests = radar.generate_digests(self.db, period="all", use_llm=False, include_incomplete=True)
            self.assertEqual({d["period_type"] for d in digests}, {"day", "week", "month"})
            payload_with_digest = radar.build_export_payload(self.db, mode="public")
            self.assertEqual(len(payload_with_digest["digests"]["week"]), 1)
            self.assertEqual(payload_with_digest["digests"]["week"][0]["period_label"], "12月7日–12月13日")
            self.assertIn("汉阳科技", payload_with_digest["digests"]["week"][0]["markdown"])

            with self.db:
                self.db.execute("INSERT INTO memos VALUES(?,?,?)", (pid, "# 内部备忘录\n约聊重点", "2026-12-10T00:00:00Z"))
                self.db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?)", ("2026-12-10T00:00:00Z", "TechCrunch AI", "失败", 0, 0, "private error"))
                self.db.execute("INSERT INTO llm_runs VALUES(?,?,?,?,?,?,?,?,?)", ("2026-12-10T00:00:00Z", "enrich", "deepseek-flash", 1, 100, 50, 500, "成功", ""))
            public_with_memo = radar.build_export_payload(self.db, mode="public")
            self.assertIsNone(public_with_memo["projects"][0]["memo"])
            self.assertEqual(public_with_memo["llm_summary"], [])
            for src_entry in public_with_memo["sources"]:
                self.assertEqual(set(src_entry.keys()), {"source", "kind", "group", "enriched_projects"})
            local_with_memo = radar.build_export_payload(self.db, mode="local")
            self.assertIn("内部备忘录", local_with_memo["projects"][0]["memo"]["markdown"])
            self.assertTrue(local_with_memo["llm_summary"])
            tc_local = next(s for s in local_with_memo["sources"] if s["source"] == "TechCrunch AI")
            self.assertEqual(tc_local["last_status"], "失败")
            self.assertEqual(tc_local["last_error"], "private error")

            local_html = radar.render_html(local_with_memo)
            self.assertIn('"mode": "local"', local_html)

            # Test local HTTP server GET /, POST /api/feedback, and POST /api/memo
            db_file = Path(td) / "test_srv.sqlite3"
            disk_db = sqlite3.connect(db_file)
            radar.ensure_schema(disk_db)
            radar.upsert_enriched_project(disk_db, "https://news.pedaily.cn/202612/573040.shtml", "投资界 Pedaily", "https://news.pedaily.cn/202612/573040.shtml", card)
            disk_db.close()

            srv = radar.create_server(db_file, host="127.0.0.1", port=0)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                page_body = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode("utf-8")
                self.assertIn('"mode": "local"', page_body)
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/feedback",
                    data=json.dumps({"project_id": pid, "watched": True, "is_read": True, "relevance": "follow", "card_issue": False, "note": "约聊"}).encode("utf-8"),
                    headers={"content-type": "application/json"},
                    method="POST",
                )
                resp = json.loads(urllib.request.urlopen(req, timeout=5).read().decode("utf-8"))
                self.assertTrue(resp["ok"])

                mock_memo_res = {
                    "thesis": "北美扫雪机器人出海标杆，1+N 复用底盘提高季节利用率。",
                    "product_edge": "扫雪重型底盘兼容割草吹叶模块。",
                    "commercial_status": "众筹超360万美元，复购成本待核验。",
                    "interview_questions": ["冬季退货率？", "渠道毛利？", "商用回款？", "售后半径？", "竞品壁垒？"],
                }
                with patch("radar.fetch_readable_context", return_value=("ctx", True)), \
                     patch("radar.call_llm", return_value=mock_memo_res):
                    mreq = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/memo",
                        data=json.dumps({"project_id": pid}).encode("utf-8"),
                        headers={"content-type": "application/json"},
                        method="POST",
                    )
                    mresp = json.loads(urllib.request.urlopen(mreq, timeout=5).read().decode("utf-8"))
                self.assertIn("约聊必问清单", mresp["markdown"])
            finally:
                srv.shutdown()
                srv.server_close()

            check_db = sqlite3.connect(db_file)
            fb_row = check_db.execute("SELECT watched, is_read, relevance, note FROM feedback WHERE project_id=?", (pid,)).fetchone()
            memo_row = check_db.execute("SELECT markdown FROM memos WHERE project_id=?", (pid,)).fetchone()
            check_db.close()
            self.assertEqual(fb_row, (1, 1, "follow", "约聊"))
            self.assertIn("北美扫雪机器人出海标杆", memo_row[0])

    def test_week_balanced_enrich_selection(self):
        with self.db:
            for i, pub in enumerate(["2026-12-09", "2026-12-09", "2026-12-09", "2026-11-20"]):
                self.db.execute(
                    """INSERT INTO raw_items(url, source, source_group, title, published, discovered, summary, extra_json, digest, triage_status, triage_json)
                       VALUES(?,?,?,?,?,?,?,?,?,'keep',?)""",
                    (
                        f"https://ex.com/{i}", "TechCrunch AI", "global_news", f"Item {i}",
                        pub, "2026-12-09", "", "{}", f"d{i}",
                        json.dumps({"domain": "AI 应用", "entity_type_hint": "创业团队", "priority": "high"}),
                    ),
                )
        chosen = radar.select_enrich_candidates(self.db, limit=2)
        self.assertEqual(len(chosen), 2)
        self.assertEqual({c["published"] for c in chosen}, {"2026-12-09", "2026-11-20"})

    def test_digest_sections_schema_migration(self):
        old_db = sqlite3.connect(":memory:")
        old_db.executescript("""
            CREATE TABLE digests(
                period_type TEXT NOT NULL,
                period_key TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT NOT NULL,
                highlights_json TEXT NOT NULL,
                funding_summary TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                markdown TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(period_type, period_key)
            );
            INSERT INTO digests VALUES('week','2026-W49','投迹周报','old sum','[]','none','{}','# old','2026-12-06T00:00:00Z');
        """)
        radar.ensure_schema(old_db)
        cols = {r[1] for r in old_db.execute("PRAGMA table_info(digests)").fetchall()}
        self.assertIn("sections_json", cols)
        payload = radar.build_export_payload(old_db, mode="public")
        self.assertEqual(payload["digests"]["week"][0]["sections"], {})
        old_db.close()

    def test_weekly_digest_themes_fallback_and_sanitization(self):
        cards = [
            ("https://news.ycombinator.com/item?id=101", "Show HN", "https://robot.local", {
                "project_name": "RoboArm",
                "aliases": [],
                "canonical_url": "https://robot.local",
                "domain": "AI 硬件",
                "sub_sector": "具身与机器人",
                "entity_type": "创业团队",
                "market": "美国",
                "one_liner": "面向工厂的桌面装配机械臂",
                "lead": "用单臂力控实现精密插接。已在电子产线试运行。",
                "signal_date": "2026-12-08",
                "signal_type": "融资动态",
                "signal_summary": "完成 Seed 轮 500 万美元融资。",
                "evidence_label": "Show HN",
                "open_question": "良率与换线耗时是否达标？",
                "funding": {"round": "Seed", "amount_raw": "$5M", "investors": ["YC"], "summary": "桌面装配机械臂"},
            }),
            ("https://techcrunch.com/2026/12/08/bt", "TechCrunch AI", "https://bigtech.local", {
                "project_name": "BigTech Ear",
                "aliases": [],
                "canonical_url": "https://bigtech.local",
                "domain": "AI 硬件",
                "sub_sector": "穿戴与随身硬件",
                "entity_type": "大厂新品",
                "market": "美国",
                "one_liner": "大厂随身AI耳机入口",
                "lead": "全天候语音转写耳机。",
                "signal_date": "2026-12-08",
                "signal_type": "产品发布",
                "signal_summary": "大厂发布AI耳机。",
                "evidence_label": "TechCrunch",
                "open_question": "续航是否满足全天佩戴？",
                "funding": None,
            }),
            ("https://36kr.com/p/w49", "投资界 Pedaily", "https://flow.local", {
                "project_name": "FlowBot",
                "aliases": [],
                "canonical_url": "https://flow.local",
                "domain": "AI 应用",
                "sub_sector": "企业工作流Agent",
                "entity_type": "创业团队",
                "market": "中国",
                "one_liner": "面向财务的发票核销Agent",
                "lead": "自动校验三单匹配并接入ERP。",
                "signal_date": "2026-12-02",
                "signal_type": "融资动态",
                "signal_summary": "完成 A 轮数千万元融资。",
                "evidence_label": "投资界",
                "open_question": "大型ERP定制周期是否过长？",
                "funding": {"round": "Series A", "amount_raw": "数千万元", "investors": ["红杉"], "summary": "财务Agent"},
            }),
        ]
        pids = {}
        for rurl, src, eurl, c in cards:
            pid, _ = radar.upsert_enriched_project(self.db, rurl, src, eurl, c)
            pids[c["project_name"]] = pid

        radar.generate_digests(self.db, period="week", use_llm=False)
        only_one_day = radar.generate_digests(self.db, period="day", use_llm=False, limit_periods=1)
        self.assertEqual(len(only_one_day), 1)
        self.assertEqual(only_one_day[0]["period_key"], "2026-12-08")
        payload = radar.build_export_payload(self.db, mode="public")
        weeks = payload["digests"]["week"]
        self.assertEqual(len(weeks), 2)
        w50 = weeks[0]
        self.assertEqual(w50["period_key"], "2026-W50")
        self.assertEqual(w50["metrics"]["prev_total"], 1)
        self.assertTrue(w50["metrics"]["sector_breakdown"])
        self.assertTrue(w50["metrics"]["market_breakdown"])
        self.assertTrue(w50["metrics"]["round_breakdown"])
        self.assertTrue(w50["sections"]["headline"])
        self.assertTrue(w50["sections"]["themes"])
        self.assertTrue(w50["sections"]["capital_takeaway"])
        self.assertTrue(w50["sections"]["big_tech_moves"]["summary"])
        self.assertTrue(w50["sections"]["watch_questions"])
        self.assertIn("## 二、核心主线", w50["markdown"])

        items_w50 = [p for p in payload["projects"] if p["id"] in (pids["RoboArm"], pids["BigTech Ear"])]
        sanitized = radar._sanitize_digest_sections(
            {
                "headline": "物理落地与大厂随身入口并行",
                "themes": [
                    {
                        "title": "桌面机械臂率先拿到产线预算",
                        "domain": "AI 硬件",
                        "signal": "资金密集",
                        "thesis": "工业力控切入细分装配工序。",
                        "companies": [
                            {"id": "fake-id", "name": "HallucinatedCo", "role": "不存在"},
                            {"id": pids["RoboArm"], "name": "RoboArm", "role": "种子轮验证力控装配"},
                        ],
                    }
                ],
                "capital_takeaway": "早期资本聚焦工业机器人。",
                "big_tech_moves": {
                    "summary": "大厂持续收口随身音频入口。",
                    "companies": [
                        {"id": "wrong", "name": "BigTech Ear", "role": "靠名匹配大厂新品"},
                        {"id": pids["RoboArm"], "name": "RoboArm", "role": "非大厂应被过滤"},
                    ],
                },
                "watch_questions": ["良率数据能否支撑规模复制？"],
            },
            items_w50,
            [],
            w50["sections"],
        )
        self.assertEqual([c["id"] for c in sanitized["themes"][0]["companies"]], [pids["RoboArm"]])
        self.assertEqual([c["id"] for c in sanitized["big_tech_moves"]["companies"]], [pids["BigTech Ear"]])

    def test_export_agent_bundle(self):
        import xml.etree.ElementTree as ET

        card = {
            "project_name": "HoloArm",
            "aliases": [],
            "canonical_url": "https://holoarm.local",
            "domain": "AI 硬件",
            "sub_sector": "具身与机器人",
            "entity_type": "创业团队",
            "market": "中国",
            "one_liner": "面向产线的柔性装配机械臂",
            "lead": "通过力控传感器完成精密插接，已在消费电子厂验证。",
            "signal_date": "2026-12-09",
            "signal_type": "融资动态",
            "signal_summary": "完成天使轮数千万元融资。",
            "evidence_label": "硬氪报道",
            "open_question": "大批量良率待核验。",
            "funding": {"round": "天使轮", "amount_raw": "数千万元", "investors": ["某基金"], "summary": "柔性装配机械臂"},
        }
        radar.upsert_enriched_project(self.db, "https://mp.weixin.qq.com/s/test", "硬氪", "https://mp.weixin.qq.com/s/test", card)
        radar.generate_digests(self.db, period="all", use_llm=False, include_incomplete=True)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            html_out = td_path / "radar.html"
            json_out = td_path / "radar.json"
            dist_dir = td_path / "dist"
            radar.export_dashboard(self.db, html_out=html_out, json_out=json_out, agent_dir=dist_dir)

            for rel in (
                "index.html",
                "agent/index.html",
                "llms.txt",
                "skill/SKILL.md",
                "digests/week-latest.md",
                "digests/day-latest.md",
                "digests/month-latest.md",
                "api/latest.json",
                "api/digests.json",
                "feed.xml",
            ):
                p = dist_dir / rel
                self.assertTrue(p.exists(), f"Missing {rel}")
                self.assertTrue(p.read_text(encoding="utf-8").strip(), f"Empty {rel}")

            rss_root = ET.fromstring((dist_dir / "feed.xml").read_text(encoding="utf-8"))
            items = rss_root.findall("./channel/item")
            self.assertTrue(len(items) >= 3)

            latest_json = json.loads((dist_dir / "api/latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest_json["mode"], "public")
            self.assertEqual(latest_json["llm_summary"], [])
            for src_entry in latest_json["sources"]:
                self.assertEqual(set(src_entry.keys()), {"source", "kind", "group", "enriched_projects"})

            skill_txt = (dist_dir / "skill/SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(skill_txt.startswith("---\nname: venture-atlas\n"))
            self.assertIn("https://atlas.zhang.sarl/", skill_txt)

            html_txt = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("<select", html_txt)
            self.assertIn("view-agent", html_txt)
            self.assertIn("view-investors", html_txt)
            self.assertIn("radar-sort-chips", html_txt)
            self.assertIn("开源项目", html_txt)
            self.assertNotIn("个人开源", html_txt)
            self.assertIn("把投迹接进你的 AI", html_txt)
            self.assertIn("investor-profile", html_txt)
            self.assertIn("openInvestor", html_txt)
            self.assertIn("drawer-facts", html_txt)
            self.assertIn("drawer-peers", html_txt)
            self.assertIn("data-rmkt", html_txt)
            self.assertIn("data-rfund", html_txt)
            self.assertIn("data-itype", html_txt)
            self.assertIn("inv-rhythm-bars", html_txt)
            self.assertIn('"_data_url": "/api/latest.json"', html_txt)
            standalone_txt = html_out.read_text(encoding="utf-8")
            self.assertNotIn('"_data_url"', standalone_txt)
            self.assertIn("HoloArm", standalone_txt)

    def test_funding_cleaning_dedup_and_vc_normalization(self):
        self.assertEqual(radar.normalize_investor_name("a16z"), "a16z (Andreessen Horowitz)")
        self.assertEqual(radar.normalize_investor_name("Andreessen Horowitz"), "a16z (Andreessen Horowitz)")
        self.assertEqual(radar.normalize_investor_name("Sequoia"), "Sequoia Capital")
        self.assertEqual(radar.normalize_investor_name("红杉资本"), "Sequoia Capital")
        self.assertEqual(radar.normalize_investor_name("HSG"), "红杉中国")
        self.assertEqual(radar.normalize_investor_name("HSG（原红杉中国）"), "红杉中国")
        self.assertEqual(radar.normalize_investor_name("Lightspeed Venture Partners（领投）"), "Lightspeed")
        self.assertEqual(radar.normalize_investor_name("软银（领投）"), "SoftBank")
        self.assertEqual(radar.normalize_investor_name("NVentures（英伟达）"), "NVIDIA")
        self.assertEqual(radar.normalize_investor_name("BV 百度风投"), "BV百度风投")
        self.assertEqual(radar.normalize_investor_name("Boyu Capital"), "博裕资本")
        self.assertEqual(radar.normalize_investor_name("高榕资本"), "高榕创投")
        self.assertEqual(radar.normalize_investor_name("老股东跟投"), "")
        self.assertEqual(radar.normalize_investor_name("某知名上市企业"), "")
        self.assertEqual(radar.normalize_investor_name("未披露（原文称由多家机构领投）"), "")

        # Non-funding YC Launches product post should be filtered out
        yc_launch_card = {
            "project_name": "LaunchBot", "aliases": [], "canonical_url": "https://launchbot.ai",
            "domain": "AI 应用", "sub_sector": "企业工作流Agent", "entity_type": "创业团队",
            "market": "美国", "one_liner": "demo", "lead": "lead",
            "signal_date": "2026-08-10", "signal_type": "产品发布", "signal_summary": "YC launch",
            "evidence_label": "YC", "open_question": "q",
            "funding": {"round": "YC Summer 2026", "amount_raw": "未披露", "investors": ["Y Combinator"], "summary": "YC"},
        }
        radar.upsert_enriched_project(self.db, "https://yc.local/1", "YC Launches", "https://yc.local/1", yc_launch_card)

        # Same company reported twice within 10 days should merge into 1 funding event with normalized investors
        f1 = {
            "project_name": "RoboSync", "aliases": [], "canonical_url": "https://robosync.ai",
            "domain": "AI 硬件", "sub_sector": "具身与机器人", "entity_type": "创业团队",
            "market": "美国", "one_liner": "demo", "lead": "lead",
            "signal_date": "2026-08-12", "signal_type": "融资动态", "signal_summary": "seed",
            "evidence_label": "TC", "open_question": "q",
            "funding": {"round": "Seed", "amount_raw": "$10M", "investors": ["a16z", "Sequoia"], "summary": "seed"},
        }
        f2 = dict(f1, signal_date="2026-08-15", funding={"round": "Seed", "amount_raw": "未披露", "investors": ["Andreessen Horowitz", "Lightspeed Venture Partners"], "summary": "seed"})
        radar.upsert_enriched_project(self.db, "https://tc.local/r1", "TechCrunch AI", "https://tc.local/r1", f1)
        radar.upsert_enriched_project(self.db, "https://cb.local/r2", "Crunchbase News", "https://cb.local/r2", f2)

        payload = radar.build_export_payload(self.db, mode="public")
        events = payload["funding"]["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["project_name"], "RoboSync")
        self.assertEqual(events[0]["amount_raw"], "$10M")
        self.assertEqual(set(events[0]["investors"]), {"a16z (Andreessen Horowitz)", "Sequoia Capital", "Lightspeed"})

    def test_project_merge_redirects_and_facts_payload(self):
        self.assertTrue(radar._classify_early_round("Pre-A轮"))
        self.assertTrue(radar._classify_early_round("Seed"))
        self.assertFalse(radar._classify_early_round("Series C"))
        self.assertEqual(radar.classify_investor_type("腾讯"), "CVC / 大厂战投")
        self.assertEqual(radar.classify_investor_type("深创投"), "国资与引导基金")
        self.assertEqual(radar.classify_investor_type("红杉中国"), "VC / 财务机构")

        c1 = {
            "project_name": "月之暗面 (Kimi)", "product_name": "Kimi K2.5", "aliases": ["Moonshot"],
            "canonical_url": "https://kimi.moonshot.cn", "domain": "AI 应用", "sub_sector": "企业工作流Agent",
            "entity_type": "创业团队", "market": "中国", "one_liner": "长上下文与智能体助手", "lead": "核心设计描述",
            "signal_date": "2026-01-28", "signal_type": "融资动态", "signal_summary": "完成新一轮融资并发布 K2.5",
            "evidence_label": "融资报道", "open_question": "商业化节奏",
            "funding": {"round": "Series A", "amount_raw": "$200M", "investors": ["红杉中国", "腾讯"], "summary": "Kimi 融资"},
        }
        c2 = {
            "project_name": "Kimi 浏览器扩展", "aliases": [], "canonical_url": "",
            "domain": "AI 应用", "sub_sector": "消费与内容应用", "entity_type": "大厂新品",
            "market": "中国", "one_liner": "浏览器自动操作扩展", "lead": "录制网页操作",
            "signal_date": "2026-09-25", "signal_type": "产品发布", "signal_summary": "发布 Kimi 浏览器扩展",
            "evidence_label": "产品报道", "open_question": "留存率", "funding": None,
        }
        pid1, _ = radar.upsert_enriched_project(self.db, "https://a.local/1", "极客公园 API", "https://a.local/1", c1)
        pid2, _ = radar.upsert_enriched_project(self.db, "https://a.local/2", "爱范儿 ifanr", "https://a.local/2", c2)
        self.assertNotEqual(pid1, pid2)
        self.assertTrue(radar.merge_project_into(self.db, pid2, pid1, product_label="Kimi 浏览器扩展"))

        payload = radar.build_export_payload(self.db, mode="public")
        self.assertEqual(payload["redirects"].get(pid2), pid1)
        proj = next(x for x in payload["projects"] if x["id"] == pid1)
        self.assertIn("Kimi K2.5", proj["products"])
        self.assertIn("Kimi 浏览器扩展", proj["products"])
        self.assertEqual(proj["latest_signal"]["date"], "2026-09-25")
        self.assertTrue(proj["is_early_round"])
        self.assertEqual(set(proj["known_investors"]), {"红杉中国", "腾讯"})
        self.assertEqual(payload["funding"]["investor_types"]["腾讯"], "CVC / 大厂战投")

    def test_geekpark_parser_and_codex_provider(self):
        gp_json = json.dumps({
            "homepage_posts": [
                {"post": {"id": 375235, "title": "国产具身机器人完成A轮融资", "abstract": "摘要内容", "published_at": "2026-08-12T10:00:00+08:00"}}
            ]
        })
        items = radar.parse_source_payload("geekpark_json_paged", gp_json)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://www.geekpark.net/news/375235")
        self.assertEqual(items[0]["published"], "2026-08-12")

        with patch.dict(os.environ, {"ATLAS_LLM_PROVIDER": "codex"}, clear=True):
            cfg = radar.resolve_llm_config("screen")
            self.assertEqual((cfg["provider"], cfg["protocol"]), ("codex", "codex_cli"))

    def test_backfill_collect_and_skip_existing_digests(self):
        slices = radar._month_unix_slices("2026-01-01", "2026-03-10")
        self.assertEqual([s[2] for s in slices], ["2026-01", "2026-02", "2026-03"])

        rss_p1 = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
          <item><title>New AI</title><link>https://tc.local/1</link><pubDate>Tue, 05 May 2026 10:00:00 +0000</pubDate></item>
        </channel></rss>"""
        rss_p2 = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
          <item><title>Old AI</title><link>https://tc.local/0</link><pubDate>Mon, 20 Apr 2026 10:00:00 +0000</pubDate></item>
        </channel></rss>"""
        sources = [
            ("TechCrunch AI", "rss_paged", "global_news", "https://tc.local/feed/"),
            ("SiliconANGLE", "rss_paged", "global_news", "https://sa.local/feed/"),
        ]
        with patch.object(radar, "get_all_sources", return_value=sources), \
             patch("radar.fetch_url", side_effect=[rss_p1, rss_p2]) as mock_fetch, \
             patch("radar.time.sleep"), \
             contextlib.redirect_stdout(io.StringIO()):
            failed = radar.collect(self.db, since="2026-05-01", max_pages=10, backfill_only=True)
        self.assertFalse(failed)
        self.assertEqual(mock_fetch.call_count, 2)
        urls = [r[0] for r in self.db.execute("SELECT url FROM raw_items").fetchall()]
        self.assertEqual(urls, ["https://tc.local/1"])

        # Verify skip_existing avoids regenerating existing digests
        card = {
            "project_name": "SkipDemo", "aliases": [], "canonical_url": "https://skip.local",
            "domain": "AI 应用", "sub_sector": "企业工作流Agent", "entity_type": "创业团队",
            "market": "美国", "one_liner": "demo", "lead": "demo lead",
            "signal_date": "2026-05-05", "signal_type": "产品发布", "signal_summary": "launched",
            "evidence_label": "TC", "open_question": "q", "funding": None,
        }
        radar.upsert_enriched_project(self.db, "https://tc.local/1", "TechCrunch AI", "https://tc.local/1", card)
        first = radar.generate_digests(self.db, period="month", use_llm=False, limit_periods=12, skip_existing=True)
        self.assertEqual(len(first), 1)
        second = radar.generate_digests(self.db, period="month", use_llm=False, limit_periods=12, skip_existing=True)
        self.assertEqual(second, [])

        # Verify incomplete current month is skipped by default and cleaned up
        cur_day = radar.today_str()
        cur_card = dict(card, project_name="CurMonthCo", canonical_url="https://cur.local", signal_date=cur_day)
        radar.upsert_enriched_project(self.db, "https://tc.local/cur", "TechCrunch AI", "https://tc.local/cur", cur_card)
        radar.generate_digests(self.db, period="month", use_llm=False, limit_periods=12, include_incomplete=True)
        keys_with_cur = [r[0] for r in self.db.execute("SELECT period_key FROM digests WHERE period_type='month'").fetchall()]
        self.assertIn(cur_day[:7], keys_with_cur)
        radar.generate_digests(self.db, period="month", use_llm=False, limit_periods=12, skip_existing=True)
        keys_completed = [r[0] for r in self.db.execute("SELECT period_key FROM digests WHERE period_type='month'").fetchall()]
        self.assertNotIn(cur_day[:7], keys_completed)
        self.assertIn("2026-05", keys_completed)


if __name__ == "__main__":
    unittest.main()
