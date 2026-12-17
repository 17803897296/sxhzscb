# -*- coding: utf-8 -*-
"""来源异常告警：跨天只保留一条 open，恢复后自动关闭，同日复发可重新打开。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_ops as OPS  # noqa: E402
import repository  # noqa: E402


class _AlertIso(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "isolated.db")
        self._old = (repository.LIVE_DB, repository._live_ready)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        self.addCleanup(self._restore)
        with repository.connect() as con:
            OPS._ensure(con)

    def _restore(self):
        repository.LIVE_DB, repository._live_ready = self._old


class SourceAlertCrossDayTests(_AlertIso):
    def test_persistent_errors_keep_one_open_alert_across_days(self):
        err_day1 = {"items": [], "scanned": 0,
                    "errors": ["查询「双选会」失败：timed out"]}
        r1 = OPS.apply_results(err_day1, now=datetime(2026, 12, 16, 23, 5))
        self.assertEqual([t["kind"] for t in r1["tasks_created"]],
                         ["source_alert"])
        r1b = OPS.apply_results(err_day1, now=datetime(2026, 12, 16, 23, 35))
        self.assertEqual(r1b["tasks_created"], [])
        self.assertEqual(len(OPS.list_tasks("open")), 1)

        err_day2 = {"items": [], "scanned": 0,
                    "errors": ["查询「双选会」失败：timed out",
                               "南京高校分站公告查询失败 12/12 所"]}
        r2 = OPS.apply_results(err_day2, now=datetime(2026, 12, 17, 0, 5))
        self.assertEqual([t["kind"] for t in r2["tasks_created"]],
                         ["source_alert"])
        self.assertEqual(r2["alerts_closed"], 1)
        open_tasks = OPS.list_tasks("open")
        self.assertEqual(len(open_tasks), 1)
        self.assertEqual(open_tasks[0]["title"], "公告检索来源异常（2026-12-17）")
        self.assertIn("12/12", open_tasks[0]["detail"])
        all_alert = [t for t in OPS.list_tasks("all")
                     if t["kind"] == "source_alert"]
        by_key = {t["title"]: t for t in all_alert}
        self.assertEqual(by_key["公告检索来源异常（2026-12-16）"]["status"],
                         "done")
        self.assertEqual(by_key["公告检索来源异常（2026-12-16）"]["closed_at"],
                         "2026-12-17 00:05:00")
        self.assertEqual(OPS.get_overview()["open_count"], 1)

        r3 = OPS.apply_results({"items": [], "scanned": 1, "errors": []},
                               now=datetime(2026, 12, 17, 0, 35))
        self.assertEqual(r3["alerts_closed"], 1)
        self.assertEqual(OPS.list_tasks("open"), [])

    def test_recurrence_after_auto_close_same_day_reopens_alert(self):
        err = {"items": [], "scanned": 0, "errors": ["91job 超时"]}
        OPS.apply_results(err, now=datetime(2026, 12, 17, 1, 0))
        OPS.apply_results({"items": [], "scanned": 1, "errors": []},
                          now=datetime(2026, 12, 17, 1, 30))
        self.assertEqual(OPS.list_tasks("open"), [])

        r = OPS.apply_results(
            {"items": [], "scanned": 0, "errors": ["91job 再次超时"]},
            now=datetime(2026, 12, 17, 2, 0))
        open_tasks = OPS.list_tasks("open")
        self.assertEqual(len(open_tasks), 1)
        self.assertEqual(open_tasks[0]["kind"], "source_alert")
        self.assertEqual(open_tasks[0]["detail"], "91job 再次超时")
        self.assertEqual(open_tasks[0]["closed_at"], "")
        self.assertEqual(r["alerts_closed"], 0)

    def test_legacy_duplicate_open_alerts_are_collapsed_on_next_failure(self):
        with repository.connect() as con:
            for day in ("2026-12-16", "2026-12-17"):
                con.execute(
                    "INSERT INTO fair_ops_tasks(dedupe_key,kind,status,title,"
                    "detail,event_ref,payload_json,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?)",
                    ("source_alert:" + day, "source_alert", "open",
                     "公告检索来源异常（%s）" % day, "旧告警", "", "{}",
                     day + " 00:00:00", day + " 00:00:00"))
        self.assertEqual(len(OPS.list_tasks("open")), 2)

        OPS.apply_results({"items": [], "scanned": 0, "errors": ["91job 超时"]},
                          now=datetime(2026, 12, 17, 1, 0))
        open_tasks = OPS.list_tasks("open")
        self.assertEqual(len(open_tasks), 1)
        self.assertEqual(open_tasks[0]["title"], "公告检索来源异常（2026-12-17）")
        self.assertEqual(open_tasks[0]["detail"], "91job 超时")
        self.assertEqual(open_tasks[0]["closed_at"], "")


if __name__ == "__main__":
    unittest.main()
