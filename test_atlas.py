import contextlib
import io
import sqlite3
import unittest
from unittest.mock import patch

import atlas


class PilotRegression(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(atlas.SCHEMA)
        atlas.apply_review(self.db, atlas.ROOT / "pilot/reference.json")

    def test_review_and_window_reconciliation(self):
        self.assertEqual(atlas.apply_review(self.db, atlas.ROOT / "pilot/reference.json"), 0)
        a = atlas.report(self.db, "2025-06-04", "2025-09-02", "2025-11-30")
        self.assertEqual({v["id"] for v in a["events"]},
                         {"glean-f", "harvey-e", "ambience-c", "decagon-c", "yice-prea"})
        self.assertEqual(a["currencies"]["USD"]["sum"], 824000000)
        self.assertEqual(a["coverage"], 4/5)
        self.assertNotIn("CNY", a["currencies"])
        b = atlas.report(self.db, "2025-09-02", "2025-12-01", "2025-11-30", reported=True)
        self.assertEqual({v["id"] for v in b["events"]},
                         {"aiyu-angel", "aiyu-prea", "quick-202511", "sierra-202509"})
        self.assertEqual((b["rounds"], b["exact_rounds"], b["currencies"]["USD"]["sum"]),
                         (4, 1, 350000000))

    def test_revision_keeps_original_period_and_one_round(self):
        for asof, amount in [("2025-06-03", 30500000), ("2025-06-04", 55500000)]:
            r = atlas.report(self.db, "2024-01-01", "2024-02-01", asof)
            self.assertEqual((r["rounds"], r["currencies"]["USD"]["sum"]), (1, amount))
        r = atlas.report(self.db, "2025-06-22", "2025-06-23", "2025-06-22")
        self.assertEqual((r["rounds"], r["exact_rounds"]), (1, 0))
        r = atlas.report(self.db, "2025-06-22", "2025-06-23", "2025-06-23")
        self.assertEqual((r["rounds"], r["currencies"]["USD"]["sum"]), (1, 131000000))

    def test_source_failure_is_distinct_from_no_new_links(self):
        page = atlas.Page()
        page.feed('<a href="/press/example">Example</a>')
        with contextlib.redirect_stdout(io.StringIO()):
            for _ in range(2):
                with patch("atlas.read_page", side_effect=[OSError("offline"), page]):
                    self.assertTrue(atlas.collect(self.db, 0))
        self.assertEqual(self.db.execute("SELECT status,added FROM runs ORDER BY rowid").fetchall(),
                         [("失败",0),("成功",1),("失败",0),("成功",0)])


if __name__ == "__main__":
    unittest.main()
