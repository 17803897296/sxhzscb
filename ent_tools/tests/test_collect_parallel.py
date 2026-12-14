# -*- coding: utf-8 -*-
"""采集编排的输入/续跑/排序守卫（不联网、不碰活库）。"""
import argparse
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import collect_roster as C
import zh_search as Z


def args(**kw):
    base = {"event": "", "names": None, "retry_miss": False}
    base.update(kw)
    return argparse.Namespace(**base)


class PickTodoTests(unittest.TestCase):
    def test_unknown_event_is_an_error(self):
        with mock.patch.object(C.roster_store, "has_event", return_value=False):
            with self.assertRaises(C.InputError):
                C._pick_todo(args(event="FAIR-NOPE"))

    def test_registered_but_empty_roster_does_not_fall_back(self):
        with mock.patch.object(C.roster_store, "has_event", return_value=True), \
                mock.patch.object(C.roster_store, "get_names", return_value=[]):
            with self.assertRaises(C.InputError):
                C._pick_todo(args(event="FAIR-64U75QJ9"))

    def test_names_file_dedupes_and_keeps_order(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "names.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("甲公司\n乙公司\n甲公司\n\n 丙公司 \n")
        self.assertEqual(C._pick_todo(args(names=path)),
                         ["甲公司", "乙公司", "丙公司"])

    def test_missing_retry_file_is_an_error(self):
        old = C.MISS
        C.MISS = os.path.join(tempfile.gettempdir(), "definitely-not-here-miss.json")
        try:
            with self.assertRaises(C.InputError):
                C._pick_todo(args(retry_miss=True))
        finally:
            C.MISS = old

    def test_resume_only_skips_written_with_jobs(self):
        receipts = {"甲": {"written": True, "jobs": 3},
                    "乙": {"written": False, "jobs": 0, "error": "写库失败"},
                    "丙": {"written": True, "jobs": 0}}
        self.assertEqual(C._pending(["甲", "乙", "丙"], receipts), ["乙", "丙"])
        # scope_only 的「写入」就是成功（主营补出来了），不看岗位数。
        self.assertEqual(C._pending(["甲", "乙", "丙"], receipts, keep_missing=True),
                         ["乙"])

    def test_state_roundtrip_is_atomic(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "s.json")
        C._dump_atomic(path, {"receipts": {"甲": {"written": True}}})
        self.assertEqual(C._load_state(path)["receipts"]["甲"]["written"], True)
        self.assertFalse(os.path.exists(path + ".tmp"))

    def test_corrupt_state_is_treated_as_empty(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "s.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(C._load_state(path), {})


class MainLoopTests(unittest.TestCase):
    """协调线程写库：一家成功、一家异常，互不连坐；写失败必须非零退出。"""

    def setUp(self):
        import sqlite3
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "t.db")
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE company_jobs(name TEXT PRIMARY KEY, item_json TEXT, updated_at TEXT)")
        con.commit()
        con.close()
        self.names = os.path.join(self.tmp.name, "names.txt")
        with open(self.names, "w", encoding="utf-8") as f:
            f.write("好公司\n坏公司\n")
        self.old = (C.DB, C.MISS, C.RUNS, C.PROGRESS, C.portal.MODEL_ON)
        C.DB = self.db
        C.MISS = os.path.join(self.tmp.name, "miss.json")
        C.RUNS = os.path.join(self.tmp.name, "runs")
        C.PROGRESS = os.path.join(self.tmp.name, "progress.md")

        def fake_build(name):
            if name == "坏公司":
                raise RuntimeError("boom")
            return {"name": name, "city": "南京", "jobs": [
                {"title": "结构工程师", "requirements": "工作地点：南京", "source_url": "https://x"}]}
        self.build = mock.patch.object(C.portal, "build", side_effect=fake_build)
        self.build.start()

    def tearDown(self):
        self.build.stop()
        C.DB, C.MISS, C.RUNS, C.PROGRESS, C.portal.MODEL_ON = self.old

    def _run(self, argv):
        with mock.patch.object(sys, "argv", ["collect_roster.py"] + argv):
            return C.main()

    def test_one_failure_does_not_block_the_other(self):
        code = self._run(["--names", self.names, "--workers", "2", "--no-model"])
        self.assertEqual(code, 0)
        con = __import__("sqlite3").connect(self.db)
        row = con.execute("SELECT item_json FROM company_jobs WHERE name='好公司'").fetchone()
        con.close()
        self.assertIsNotNone(row)
        miss = json.load(open(C.MISS, encoding="utf-8"))
        self.assertIn("坏公司", miss)

    def test_write_failure_is_nonzero_and_not_receipted_as_written(self):
        def boom(*a, **k):
            raise OSError("disk full")
        with mock.patch.object(C.company_store, "save", side_effect=boom):
            code = self._run(["--names", self.names, "--workers", "2", "--no-model"])
        self.assertEqual(code, 2)
        state = C._load_state(C._state_path("", C._run_id("", "collect")))
        self.assertTrue(all(not r.get("written") for r in state["receipts"].values()))


class SkipLogicTests(unittest.TestCase):
    def _item(self, jobs, source="校招公告", date=None):
        return {"jobSource": source, "date": date or time.strftime("%Y-%m-%d"),
                "jobs": jobs}

    def test_inferred_only_cannot_skip(self):
        item = self._item([{"title": "结构工程师", "source_url": "",
                            "job_source_kind": "大模型推断"}])
        self.assertFalse(C._can_skip(item))

    def test_generic_only_cannot_skip(self):
        self.assertFalse(C._can_skip(self._item(
            [{"title": "管培生", "source_url": "https://x"}])))

    def test_missing_source_url_cannot_skip(self):
        self.assertFalse(C._can_skip(self._item([{"title": "结构工程师",
                                                  "source_url": ""}])))

    def test_stale_date_cannot_skip(self):
        self.assertFalse(C._can_skip(self._item(
            [{"title": "结构工程师", "source_url": "https://x"}], date="2025-01-01")))

    def test_real_directed_jobs_with_source_can_skip(self):
        self.assertTrue(C._can_skip(self._item(
            [{"title": "结构工程师", "source_url": "https://x"}])))

    def test_non_campus_source_cannot_skip(self):
        self.assertFalse(C._can_skip(self._item(
            [{"title": "结构工程师", "source_url": "https://x"}], source="websearch")))


class SearchOrderTests(unittest.TestCase):
    def test_strong_360_beats_weak_bing(self):
        weak = [{"url": "https://weak/%d" % i, "title": "某词条 %d" % i, "engine": "bing"}
                for i in range(6)]
        strong = [{"url": "https://job.example/zhaopin", "title": "甲公司招聘",
                   "engine": "360"}]
        with mock.patch.object(Z, "bing", return_value=weak), \
                mock.patch.object(Z, "search360", return_value=strong):
            got = Z.search("甲公司 招聘", n=6, keys=["甲公司"], want=3)
        self.assertEqual(got[0]["url"], "https://job.example/zhaopin")
        self.assertIn("https://job.example/zhaopin", [r["url"] for r in got])

    def test_url_deduped_before_truncation(self):
        dup = [{"url": "https://a", "title": "甲公司招聘", "engine": "bing"}]
        with mock.patch.object(Z, "bing", return_value=dup * 3), \
                mock.patch.object(Z, "search360", return_value=[]):
            got = Z.search("甲公司", n=2, keys=["甲公司"], want=3)
        self.assertEqual([r["url"] for r in got], ["https://a"])


if __name__ == "__main__":
    unittest.main()
