# -*- coding: utf-8 -*-
"""H08：跨场历史证据只挂展示，不改本场 score / rank / state（2026-12-14）。

目标场 EV-06E38FF7（12-20），来源场 EV-43EAA960（12-06，同批次/同城/同校组）。
同一画像、同一名单、同一版代码，分别走 raw / 驳回 / 通过 / 撤销 / 再通过，
(name, score, rank, decision.state) 必须始终相同；history 只在 approved 时出现，
撤销后清空，再通过也不重复。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_bridge  # noqa: E402
import fair_search  # noqa: E402
import roster_store  # noqa: E402
import site_records  # noqa: E402

TARGET = "EV-06E38FF7"
SOURCE = "EV-43EAA960"


def _official_profile():
    import json
    import sqlite3
    seed = os.path.join(ROOT, "data", "careersafari.db.seed")
    con = sqlite3.connect("file:%s?mode=ro" % seed.replace("\\", "/"), uri=True)
    try:
        fid = con.execute("select fair_id from fair_active where id='current'").fetchone()[0]
        return json.loads(con.execute(
            "select document_json from fair_profiles where fair_id=?", (fid,)).fetchone()[0])
    finally:
        con.close()


def _ranks(payload):
    return [(r.get("name"), r.get("score"), r.get("rank"),
             (r.get("decision") or {}).get("state")) for r in payload["rows"]]


def _history_of(payload, name):
    row = [r for r in payload["rows"] if r.get("name") == name][0]
    return row.get("history") or []


class HistoryNoRankImpact(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "history.db")
        self._old = site_records.DB
        site_records.DB = self.db

    def tearDown(self):
        site_records.DB = self._old

    # 目标场在活库里是「已登记但名单为空」；测试只想验证历史挂载，
    # 因此按「未登记名单」处理（回到全库 145 家），不写活库。
    @mock.patch.object(roster_store, "has_event", return_value=False)
    def test_h08_history_does_not_move_rank(self, _has_event):
        profile = _official_profile()
        profile["fair_id"] = TARGET
        before = fair_bridge.build_preview(profile)
        self.assertTrue(before["rows"], "画像应有可排的企业")
        base = _ranks(before)
        name = before["rows"][0]["name"]

        rid = site_records.save_record(SOURCE, name, photo_path="demo.jpg")

        raw = fair_bridge.build_preview(profile)
        self.assertEqual(base, _ranks(raw), "raw 记录不得影响名次")
        self.assertFalse(_history_of(raw, name), "raw 未审核，不应挂到报告")

        self.assertEqual(site_records.reject(rid, reviewer="r1"), 1)
        rejected = fair_bridge.build_preview(profile)
        self.assertEqual(base, _ranks(rejected), "驳回记录不得影响名次")
        self.assertFalse(_history_of(rejected, name), "驳回记录不应挂到报告")

        self.assertEqual(site_records.approve(rid, [
            {"field": "薪资", "value": "税前 9000–11000"},
            {"field": "城市", "value": "南京、苏州"},
        ], reviewer="r1"), 1)
        after = fair_bridge.build_preview(profile)
        self.assertEqual(base, _ranks(after),
                         "历史证据不得改变 score / rank / decision.state")
        hist = _history_of(after, name)
        self.assertEqual([h["field"] for h in hist], ["薪资", "工作地"],
                         "城市应归一为工作地，字段白名单外的不入库")
        self.assertEqual(hist[0]["event_date"], "2026-12-06")
        self.assertEqual(hist[0]["event_name"], "2026冬季校园双选会（虚构）")

        # 撤销审核：复用同一批 rows 时必须先清旧 history，不能残留
        self.assertEqual(site_records.reject(rid, reviewer="r1"), 1)
        withdrawn = fair_bridge.build_preview(profile)
        self.assertEqual(base, _ranks(withdrawn), "撤销审核不得影响名次")
        self.assertFalse(_history_of(withdrawn, name), "撤销后旧历史必须清空")

        # 再通过：能重新挂上，且同一字段只有一份
        self.assertEqual(site_records.approve(rid, [
            {"field": "工作地", "value": "南京、苏州"},
        ], reviewer="r2"), 1)
        again = fair_bridge.build_preview(profile)
        self.assertEqual(base, _ranks(again), "再通过不得影响名次")
        hist2 = _history_of(again, name)
        self.assertEqual([h["field"] for h in hist2], ["工作地"])
        self.assertEqual(len(hist2), 1, "重复挂历史不能追加成两份")

        # 记录所属场次自己不能当「上一场」复用
        self.assertEqual(site_records.attach_history([{"name": name}], SOURCE), 0)


class HistorySources(unittest.TestCase):
    @staticmethod
    def _catalog_without_target_times():
        """真实场次现在有起止时间了；fail-closed 用「目录缺时间」构造，别依赖数据现状。"""
        cat = [dict(x) for x in fair_search._load_catalog()]
        for x in cat:
            if x["fair_id"] == TARGET:
                x.pop("starts_at", None)
                x.pop("ends_at", None)
        return cat

    def test_source_must_end_before_target(self):
        # 12-01 时来源场还没结束：不能当历史来源
        early = fair_search.history_sources(
            TARGET, now=fair_search._parse_dt("2026-12-01T00:00:00+08:00"))
        self.assertEqual(early["fair_ids"], [])

    def test_normal_source_list(self):
        got = fair_search.history_sources(TARGET)
        self.assertTrue(got["ok"])
        self.assertIn(SOURCE, got["fair_ids"])

    def test_missing_target_time_fails_closed(self):
        from unittest import mock
        with mock.patch.object(fair_search, "_load_catalog",
                               return_value=self._catalog_without_target_times()):
            got = fair_search.history_sources(TARGET)
        self.assertFalse(got["ok"])
        self.assertEqual(got["fair_ids"], [])
        self.assertIn("起止时间", got["error"])

    def test_different_school_group_excluded(self):
        from unittest import mock
        cat = fair_search._load_catalog()
        cat = cat + [{
            "fair_id": "EV-OTH", "name": "他校场", "batch": "2026冬季",
            "city": "南京", "school_group": "SEU", "held_on": "2026-12-06",
            "starts_at": "2026-12-06T09:00:00+08:00",
            "ends_at": "2026-12-06T17:00:00+08:00",
        }, {
            "fair_id": "EV-LATER", "name": "更晚场", "batch": "2026冬季",
            "city": "南京", "school_group": "NJU", "held_on": "2026-12-21",
            "starts_at": "2026-12-21T09:00:00+08:00",
            "ends_at": "2026-12-21T17:00:00+08:00",
        }]
        with mock.patch.object(fair_search, "_load_catalog", return_value=cat):
            got = fair_search.history_sources(TARGET)
        self.assertNotIn("EV-OTH", got["fair_ids"], "不同学校组不能当历史来源")
        self.assertNotIn("EV-LATER", got["fair_ids"], "晚于目标场的不能当历史来源")
        self.assertIn(SOURCE, got["fair_ids"])


class FieldWhitelist(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = site_records.DB
        site_records.DB = os.path.join(self.td.name, "wl.db")

    def tearDown(self):
        site_records.DB = self._old

    def test_alias_normalized_and_unknown_dropped(self):
        import json
        rid = site_records.save_record(SOURCE, "某公司", raw_text="海报")
        self.assertEqual(site_records.approve(rid, [
            {"field": "城市", "value": "南京"},
            {"field": "老板", "value": "张总"},
        ]), 1)
        got = json.loads(site_records.get(rid)["approved_facts_json"])
        self.assertEqual(got, [{"field": "工作地", "value": "南京"}])

    def test_no_known_field_rejected(self):
        rid = site_records.save_record(SOURCE, "某公司")
        with self.assertRaises(ValueError):
            site_records.approve(rid, [{"field": "老板", "value": "张总"}])


class ReviewGuard(unittest.TestCase):
    """审核窗口 fail-closed：场次没结束 / 缺时间 / 不存在，一律不放行。"""

    def setUp(self):
        import site_review
        self.site_review = site_review
        self.now = fair_search._parse_dt("2026-12-14T12:00:00+08:00")
        self._patch = mock.patch.object(fair_search, "_now", return_value=self.now)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_guard_refuses_unfinished_event(self):
        ok, why = self.site_review.review_guard({"fair_id": TARGET})
        self.assertFalse(ok)
        self.assertIn("尚未结束", why)

    def test_guard_allows_finished_event(self):
        ok, why = self.site_review.review_guard({"fair_id": SOURCE})
        self.assertTrue(ok, why)

    def test_guard_refuses_missing_window(self):
        from unittest import mock
        with mock.patch.object(fair_search, "_load_catalog",
                               return_value=HistorySources._catalog_without_target_times()):
            ok, why = self.site_review.review_guard({"fair_id": TARGET})
        self.assertFalse(ok)
        self.assertIn("起止时间", why)

    def test_guard_refuses_unknown_or_missing(self):
        self.assertFalse(self.site_review.review_guard(None)[0])
        self.assertFalse(self.site_review.review_guard({"fair_id": "EV-NOPE"})[0])


if __name__ == "__main__":
    unittest.main()
