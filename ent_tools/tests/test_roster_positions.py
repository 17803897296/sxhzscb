# -*- coding: utf-8 -*-
"""第 1 批：本场名单岗位接入（存储/解析/回填/组装/缓存）。"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_bridge  # noqa: E402
import fair_server as S  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402


NO_LEAK_KEYS = ("requirements", "salary", "degree", "major_require", "city_require")


class _TempDB(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "t.db")
        self._old_live = repository.LIVE_DB
        self._old_ready = repository._live_ready
        repository.LIVE_DB = self.db
        repository._live_ready = True
        self.addCleanup(self._restore_repo)

    def _restore_repo(self):
        repository.LIVE_DB = self._old_live
        repository._live_ready = self._old_ready

    def _add_events(self, *ids):
        with repository.connect() as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY,"
                " name TEXT, school TEXT, held_on TEXT, db_path TEXT,"
                " status TEXT, created_at TEXT)")
            for eid in ids:
                con.execute(
                    "INSERT OR IGNORE INTO events(event_id,name,status,created_at)"
                    " VALUES(?,?,'open','2026-12-15')", (eid, "测试场-" + eid))


class ParseAndMergeTest(unittest.TestCase):
    def test_split_keeps_brackets_slash_and_unclosed_text(self):
        raw = ("外贸业务员, 研发工程师（机械方向，用AI赋能） , C/C++, "
               "2027届/硕士, 未闭合(岗位, 化学工程师,,")
        self.assertEqual(roster_store.split_positions(raw), [
            "外贸业务员", "研发工程师（机械方向，用AI赋能）", "C/C++",
            "2027届/硕士", "未闭合(岗位", "化学工程师"])

    def test_placeholder_generic_and_html(self):
        rec = roster_store.build_fair_positions("EV-T", [{
            "name": "甲公司", "source_row": 3,
            "positions": "详见招聘简章, 管培生（硕士）,, 储备干部, 研发&amp;测试,",
        }], source={"zphid": "Z9"})["甲公司"]
        self.assertEqual([j["title"] for j in rec["jobs"]],
                         ["管培生（硕士）", "储备干部", "研发&测试"])
        self.assertEqual(rec["generic"], ["管培生（硕士）", "储备干部"])
        self.assertEqual([p["title"] for p in rec["placeholders"]], ["详见招聘简章"])
        self.assertEqual(rec["jobs"][0]["kind"], "generic")
        self.assertEqual(rec["jobs"][2]["kind"], "named")
        self.assertEqual(rec["jobs"][0]["source"], "24365:Z9")
        self.assertTrue(all(j["source_row"] == 3 for j in rec["jobs"]))
        self.assertEqual([j["source_line"] for j in rec["jobs"]], [2, 3, 4])

    def test_duplicate_rows_merge_and_conflicts_record_not_sum(self):
        rows = [
            {"name": "苏州艾科瑞思智能装备股份有限公司", "source_row": 70,
             "booth": "-", "headcount": "22", "zws": "2",
             "positions": "机械工程师, 研发智造管培生（机械方向，用AI赋能）,"},
            {"name": "苏州艾科瑞思智能装备股份有限公司", "source_row": 171,
             "booth": "-", "headcount": "22", "zws": "2",
             "positions": "机械工程师, 研发智造管培生（机械方向，用AI赋能）,"},
        ]
        rec = roster_store.build_fair_positions("FAIR-20261016", rows)["苏州艾科瑞思智能装备股份有限公司"]
        self.assertEqual([j["title"] for j in rec["jobs"]],
                         ["机械工程师", "研发智造管培生（机械方向，用AI赋能）"])
        self.assertEqual(rec["jobs"][0]["source_rows"], [70, 171])
        self.assertEqual(rec["raw_lines"][0]["source_row"], 70)
        self.assertEqual(rec["raw_lines"][1]["source_row"], 171)
        self.assertEqual(rec["raw"].count("机械工程师"), 1)
        self.assertEqual(rec["conflicts"], [])
        self.assertEqual(rec["line_count"], 2)

        rows2 = [
            {"name": "乙公司", "source_row": 2, "booth": "A01",
             "headcount": "5", "zws": "2", "positions": "机械工程师"},
            {"name": "乙公司", "source_row": 9, "booth": "A02",
             "headcount": "8", "zws": "3", "positions": "机械工程师, 电气工程师"},
        ]
        rec2 = roster_store.build_fair_positions("EV-T", rows2)["乙公司"]
        self.assertEqual([j["title"] for j in rec2["jobs"]], ["机械工程师", "电气工程师"])
        self.assertEqual(rec2["jobs"][0]["source_rows"], [2, 9])
        fields = {c["field"]: c["values"] for c in rec2["conflicts"]}
        self.assertEqual(fields["booth"], ["A01", "A02"])
        self.assertEqual(fields["headcount"], ["5", "8"])
        self.assertEqual(fields["zws"], ["2", "3"])
        self.assertEqual(rec2["meta"]["booth"], "A01")

    def test_different_company_names_never_merged(self):
        rec = roster_store.build_fair_positions("EV-T", [
            {"name": "甲公司", "positions": "化学工程师"},
            {"name": "甲分公司", "positions": "化学工程师"},
        ])
        self.assertEqual(sorted(rec), sorted(["甲公司", "甲分公司"]))


class BackfillAndSetsTest(_TempDB):
    def test_preview_is_readonly_and_reports_diff(self):
        self._add_events("EV-T")
        roster_store.set_names("EV-T", ["甲", "乙"], {"甲": "旧备注"})
        rows = [
            {"name": "甲", "source_row": 1, "booth": "A01", "headcount": "5",
             "positions": "机械工程师"},
            {"name": "甲", "source_row": 2, "booth": "A02", "headcount": "5",
             "positions": "电气工程师"},
            {"name": "丙", "source_row": 3, "positions": "化学工程师"},
        ]
        prev = roster_store.preview_backfill("EV-T", rows, source={"event_id": "EV-T"})
        self.assertTrue(prev["ok"])
        self.assertEqual([u["name"] for u in prev["updates"]], ["甲"])
        self.assertEqual(prev["updates"][0]["new_jobs"], ["机械工程师", "电气工程师"])
        self.assertEqual(prev["unmatched"], ["丙"])
        self.assertEqual(prev["missing_in_import"], ["乙"])
        self.assertEqual(prev["duplicates"], [{"name": "甲", "rows": 2}])
        self.assertEqual(len(prev["conflicts"]), 1)
        self.assertEqual(roster_store.get_positions("EV-T"), {}, "预览不得写库")

        # 空库预览不应建表/建文件
        empty_db = os.path.join(self.td.name, "empty.db")
        repository.LIVE_DB = empty_db
        p2 = roster_store.preview_backfill("EV-X", rows)
        self.assertFalse(os.path.exists(empty_db))
        self.assertEqual(len(p2["unmatched"]), 2)

    def test_validate_import_checks_mapping_and_diff(self):
        self._add_events("EV-T")
        roster_store.set_names("EV-T", ["乙"], positions=[{"name": "乙", "positions": "旧岗"}])
        raw = [{"name": "甲", "booth": "A01", "headcount": "3", "positions": "化学工程师,"},
               {"name": "甲", "booth": "A02", "headcount": "3", "positions": "化学工程师,"}]
        src = {"event_id": "EV-T", "zphid": "Z1", "name": "场次名",
               "starts_at": "2026-10-10 09:00:00", "school": "某校", "xxdm": "10001"}
        expected = {"zphid": "Z2", "name": "另一个名字", "starts_at": "2026-10-11 09:00:00",
                    "ends_at": "2026-10-11 12:00:00", "school": "另一校",
                    "xxdm": "10002", "total": 3}
        val = roster_store.validate_import("EV-T", raw, source=src, expected=expected)
        self.assertFalse(val["ok"])
        joined = " ".join(val["errors"])
        for token in ("zphid", "name", "starts_at", "school", "xxdm"):
            self.assertIn(token, joined)
        self.assertIn("原始行数 2 ≠ 场次声明 total 3", val["warnings"])
        self.assertEqual(val["unique_companies"], 1)
        self.assertEqual(val["with_jobs"], 1)
        self.assertEqual(val["duplicates"], [{"name": "甲", "rows": 2}])
        self.assertEqual(val["added"], ["甲"])
        self.assertEqual(val["removed"], ["乙"])
        # 与当前名单集合一致时无增删
        val2 = roster_store.validate_import("EV-T", raw, current_names=["甲"])
        self.assertEqual((val2["added"], val2["removed"]), ([], []))
        # 未登记场次在 events 表存在时拒绝
        val3 = roster_store.validate_import("EV-NOPE", raw)
        self.assertFalse(val3["ok"])
        self.assertIn("场次未登记", " ".join(val3["errors"]))

    def test_backfill_only_positions_idempotent_and_preserves_columns(self):
        self._add_events("EV-T", "EV-U")
        roster_store.set_names("EV-T", ["甲", "乙"], {"甲": "备注甲"},
                               meta={"甲": {"booth": "A01", "headcount": 5,
                                            "application": "现场"}})
        roster_store.set_names("EV-U", ["甲"], positions=[
            {"name": "甲", "positions": "装配调试技术员"}])
        rows = [
            {"name": "甲", "source_row": 1, "positions": "化学工程师,"},
            {"name": "甲", "source_row": 2, "positions": "化工工艺工程师,"},
            {"name": "不存在", "source_row": 3, "positions": "其他岗"},
        ]
        with repository.connect() as con:
            before = [list(r) for r in con.execute(
                "SELECT fair_id,name,note,created_at,booth,headcount,application"
                " FROM fair_roster ORDER BY fair_id,name")]
        out1 = roster_store.backfill_positions("EV-T", rows, source={"event_id": "EV-T"})
        self.assertEqual(out1["updated"], 1)
        self.assertEqual(out1["updated_names"], ["甲"])
        self.assertEqual(out1["unmatched"], ["不存在"])
        with repository.connect() as con:
            after = [list(r) for r in con.execute(
                "SELECT fair_id,name,note,created_at,booth,headcount,application"
                " FROM fair_roster ORDER BY fair_id,name")]
        self.assertEqual(before, after, "补录不得改动名单/备注/展位/人数等列")
        rec = roster_store.get_positions("EV-T")["甲"]
        self.assertEqual([j["title"] for j in rec["jobs"]],
                         ["化学工程师", "化工工艺工程师"])
        self.assertEqual([j["source_rows"] for j in rec["jobs"]], [[1], [2]])
        self.assertEqual([ln["source_row"] for ln in rec["raw_lines"]], [1, 2])
        self.assertIsNone(roster_store.get_positions("EV-U").get("甲", {}).get("x"),
                          "不存在的键不应出现")
        self.assertEqual([j["title"] for j in roster_store.get_positions("EV-U")["甲"]["jobs"]],
                         ["装配调试技术员"])
        out2 = roster_store.backfill_positions("EV-T", rows, source={"event_id": "EV-T"})
        self.assertEqual((out2["updated"], out2["unchanged"]), (0, 1))
        self.assertEqual(roster_store.preview_backfill("EV-T", rows)["updates"], [])

    def test_backfill_strict_rollback_and_event_guard(self):
        self._add_events("EV-T")
        roster_store.set_names("EV-T", ["甲", "乙"])
        roster_store.set_names("EV-T", ["甲", "乙"], source={"event_id": "EV-T"})
        # 跨场来源直接拒绝
        with self.assertRaises(ValueError):
            roster_store.backfill_positions("EV-T", [{"name": "甲", "positions": "x"}],
                                            source={"event_id": "EV-OTHER"})
        # strict 遇到名单外企业拒绝，且不部分写入
        with self.assertRaises(ValueError):
            roster_store.backfill_positions(
                "EV-T", [{"name": "甲", "positions": "化学工程师"},
                         {"name": "丙", "positions": "机械工程师"}], strict=True)
        self.assertEqual(roster_store.get_positions("EV-T"), {})
        # 未登记场次拒绝
        with self.assertRaises(ValueError):
            roster_store.backfill_positions("EV-NOPE", [{"name": "甲", "positions": "x"}])
        # 中途触发器失败 → 整个事务回滚，第一行也不能留下
        with repository.connect() as con:
            con.execute(
                "CREATE TRIGGER boom BEFORE UPDATE OF positions_json ON fair_roster"
                " WHEN NEW.name='乙' BEGIN SELECT RAISE(ABORT,'boom'); END")
        with self.assertRaises(Exception):
            roster_store.backfill_positions(
                "EV-T", [{"name": "甲", "positions": "化学工程师"},
                         {"name": "乙", "positions": "机械工程师"}])
        self.assertEqual(roster_store.get_positions("EV-T"), {},
                         "中途失败不得留下半场岗位")
        with repository.connect() as con:
            con.execute("DROP TRIGGER boom")
        ok = roster_store.backfill_positions(
            "EV-T", [{"name": "甲", "positions": "化学工程师"},
                     {"name": "乙", "positions": "机械工程师"}])
        self.assertEqual(ok["updated"], 2)

    def test_set_names_preserves_or_replaces_positions(self):
        self._add_events("EV-T")
        roster_store.set_names("EV-T", ["甲", "乙"], positions=[
            {"name": "甲", "positions": "化学工程师"},
            {"name": "乙", "positions": "机械工程师"},
        ], source={"event_id": "EV-T"})
        # 只改备注/名单：同名企业岗位保留，不因保存备注清空
        roster_store.set_names("EV-T", ["甲", "乙"], {"甲": "新备注"})
        self.assertEqual(
            [j["title"] for j in roster_store.get_positions("EV-T")["甲"]["jobs"]],
            ["化学工程师"])
        # 整场正式换版：只给 source，旧岗位一律清空
        roster_store.set_names("EV-T", ["甲", "乙"], source={"event_id": "EV-T", "zphid": "Z2"})
        self.assertEqual(roster_store.get_positions("EV-T"), {})
        # 带新 positions：缺项留空，不静默带旧岗位
        roster_store.set_names("EV-T", ["甲", "乙"], positions=[
            {"name": "甲", "positions": "新岗位"}])
        pos = roster_store.get_positions("EV-T")
        self.assertEqual([j["title"] for j in pos["甲"]["jobs"]], ["新岗位"])
        self.assertNotIn("乙", pos)


class RosterViewAndJudgeTest(_TempDB):
    def test_view_enumerates_roster_jobs_and_does_not_mutate_archive(self):
        roster_store.set_names("EV-T", ["甲", "乙", "丙"], positions=[
            {"name": "甲", "positions": "管培生（硕士）,"},
            {"name": "乙", "positions": "化学工程师,"},
            {"name": "丙", "positions": "详见招聘简章"},
        ], source={"event_id": "EV-T", "zphid": "Z1"})
        companies = {
            "甲": {"name": "甲", "industry": "医药", "city": "南京",
                  "jobs": [{"title": "装配调试技术员", "salary": "10k",
                            "requirements": "本科"}]},
            "档案内企业": {"name": "档案内企业", "industry": "化工",
                        "jobs": [{"title": "化学工程师"}]},
        }
        llm = {"甲": {"state": "hit", "priority": 5,
                       "matched_jobs": ["装配调试技术员"]}}
        view, nllm, info = fair_bridge._fair_roster_view(
            companies, llm, {"fair_id": "EV-T"}, raw_profile={"fair_id": "EV-T"})
        self.assertEqual(list(view), ["甲", "乙", "丙"])
        self.assertNotIn("档案内企业", view)
        self.assertIsNot(view["甲"], companies["甲"], "不得原地改共享对象")
        self.assertEqual([j["title"] for j in companies["甲"]["jobs"]], ["装配调试技术员"])
        self.assertEqual([j["title"] for j in view["甲"]["jobs"]], ["管培生（硕士）"])
        job = view["甲"]["jobs"][0]
        self.assertEqual(job["job_source_kind"], "双选会名单")
        self.assertEqual(job["roster_kind"], "generic")
        self.assertEqual(job["source"], "24365:Z1")
        self.assertEqual(job["source_row"], 1)
        for k in NO_LEAK_KEYS:
            self.assertNotIn(k, job, "名单岗位不得夹带档案条件")
        self.assertEqual(view["甲"]["industry"], "医药", "共享背景字段可左连")
        self.assertTrue(view["甲"]["_fair_roster"]["archive_linked"])
        self.assertEqual(nllm["甲"]["state"], "inferred")
        self.assertEqual(nllm["甲"]["matched_jobs"], [])
        self.assertTrue(nllm["甲"].get("_roster_neutral"))
        self.assertNotIn("乙", companies)
        self.assertEqual(view["乙"]["industry"], "未知")
        self.assertFalse(view["乙"]["_fair_roster"]["archive_linked"])
        self.assertEqual([j["title"] for j in view["乙"]["jobs"]], ["化学工程师"])
        self.assertEqual(view["丙"]["jobs"], [])
        self.assertIn("占位", view["丙"]["jobEvidence"])
        self.assertIn("待补", view["丙"]["jobEvidence"])
        self.assertTrue(info["active"])
        self.assertEqual(info["names"], ["甲", "乙", "丙"])

    def test_view_borrows_enrich_background_without_archive_link(self):
        roster_store.set_names("EV-E", ["乙"], positions=[
            {"name": "乙", "positions": "化学工程师"}])
        enrich = {"乙": {
            "name": "乙", "industry": "医药", "nature": "民企", "city": "台州",
            "scale_tier": "大型", "segment": "生物/制药", "ind_code": "pharma",
            "non_enterprise": 0, "_src": "v4-enrich-20261115",
            "jobs": [{"title": "档案岗位不得带入"}],
        }}
        view, _, info = fair_bridge._fair_roster_view(
            {}, {}, {"fair_id": "EV-E"}, enrich=enrich)
        c = view["乙"]
        self.assertEqual(c["industry"], "医药")
        self.assertEqual(c["nature"], "民企")
        self.assertEqual(c["city"], "台州")
        self.assertEqual(c["scale_tier"], "大型")
        self.assertEqual(c["ind_code"], "pharma")
        self.assertEqual(c["data_src"], "v4-enrich-20261115")
        self.assertFalse(c["_fair_roster"]["archive_linked"])
        self.assertEqual(info["archive_names"], [])
        self.assertEqual([j["title"] for j in c["jobs"]], ["化学工程师"])
        self.assertIsInstance(enrich["乙"]["jobs"], list, "不得原地改增补库对象")

    def test_legacy_roster_without_positions_keeps_archive_matching(self):
        roster_store.set_names("EV-OLD", ["甲", "乙"], {"甲": "旧名单"})
        companies = {"甲": {"name": "甲", "jobs": [{"title": "装配调试技术员"}]},
                     "丙": {"name": "丙", "jobs": []}}
        llm = {"甲": {"state": "hit"}}
        view, nllm, info = fair_bridge._fair_roster_view(
            companies, llm, {"fair_id": "EV-OLD"})
        self.assertEqual(view, companies)
        self.assertIs(view, companies)
        self.assertEqual(nllm, llm)
        self.assertFalse(info["active"])
        self.assertTrue(info["legacy_roster"])
        self.assertEqual(info["names"], ["甲", "乙"])

    def test_same_company_two_events_have_separate_positions(self):
        roster_store.set_names("EV-A", ["甲"], positions=[
            {"name": "甲", "positions": "管培生（硕士）"}])
        roster_store.set_names("EV-B", ["甲"], positions=[
            {"name": "甲", "positions": "化学工程师"}])
        companies = {"甲": {"name": "甲", "jobs": [{"title": "装配调试技术员"}]}}
        va, _, _ = fair_bridge._fair_roster_view(companies, {}, {"fair_id": "EV-A"})
        vb, _, _ = fair_bridge._fair_roster_view(companies, {}, {"fair_id": "EV-B"})
        self.assertEqual([j["title"] for j in va["甲"]["jobs"]], ["管培生（硕士）"])
        self.assertEqual([j["title"] for j in vb["甲"]["jobs"]], ["化学工程师"])
        self.assertEqual(va["甲"]["_fair_roster"]["fair_id"], "EV-A")
        self.assertEqual(vb["甲"]["_fair_roster"]["fair_id"], "EV-B")

    def test_judge_missing_category_and_job_verdicts(self):
        rec = roster_store.build_fair_positions("EV-T", [{
            "name": "甲", "source_row": 4,
            "positions": "管培生（硕士）, 化学工程师, 高级化学工程师, 现场岗, 非岗位名, 化学工程师",
        }], source={"zphid": "Z1"})["甲"]
        c = {"_fair_roster": {
            "fair_id": "EV-T", "archive_linked": False,
            "has_positions_record": True, "source": rec["source"],
            "raw": rec["raw"], "raw_lines": rec["raw_lines"],
            "jobs": fair_bridge._fair_roster_jobs(rec, "EV-T"),
            "placeholders": rec["placeholders"], "generic": rec["generic"],
            "conflicts": rec["conflicts"], "meta": rec["meta"]},
             "jobs": fair_bridge._fair_roster_jobs(rec, "EV-T")}
        jobs = c["jobs"]
        titles = [j["title"] for j in jobs]
        prep = SimpleNamespace(jobs=jobs, state_final="inferred")
        ev = {
            "real": ["化学工程师"],
            "lvl_blocked": [{"job": "高级化学工程师", "intent": "化学工程师"}],
            "dropped_jobs": ["非岗位名"],
            "hv_denied": [],
            "asks": [{"job": "现场岗", "intent": "化学工程师", "kind": "verify"}],
            "m_eff": {"state": "hit"},
        }
        rows = fair_bridge._roster_job_rows(c, prep, ev)
        verdicts = {r["title"]: r["verdict"] for r in rows}
        self.assertEqual(verdicts["化学工程师"], "hit")
        self.assertEqual(verdicts["高级化学工程师"], "level_blocked")
        self.assertEqual(verdicts["现场岗"], "ask:verify")
        self.assertEqual(verdicts["非岗位名"], "different_function")
        self.assertEqual(verdicts["管培生（硕士）"], "generic_verify")
        self.assertEqual(len(titles), 5)
        # 仅泛岗 → needs_verify，不自动算对口
        c_gen = {"_fair_roster": {
            "has_positions_record": True, "jobs": [
                {"title": "管培生（硕士）", "roster_kind": "generic"}],
            "placeholders": [], "generic": ["管培生（硕士）"]}}
        cat, why, subs = fair_bridge._roster_missing_reason(
            c_gen, SimpleNamespace(jobs=[{"title": "管培生（硕士）"}]))
        self.assertEqual(cat, "needs_verify")
        self.assertIn("不自动算对口", why)
        # 无岗位记录 / 占位 / 有方向但无匹配
        c_none = {"_fair_roster": {"has_positions_record": False, "jobs": [],
                                   "placeholders": [], "generic": []}}
        self.assertEqual(fair_bridge._roster_missing_reason(
            c_none, SimpleNamespace(jobs=[]))[0], "no_roster_jobs")
        c_ph = {"_fair_roster": {"has_positions_record": True, "jobs": [],
                                  "placeholders": [{"title": "详见简章"}], "generic": []}}
        cat_ph, why_ph, _ = fair_bridge._roster_missing_reason(
            c_ph, SimpleNamespace(jobs=[]))
        self.assertEqual(cat_ph, "no_roster_jobs")
        self.assertIn("待补", why_ph)
        c_named = {"_fair_roster": {
            "has_positions_record": True,
            "jobs": [{"title": "化学工程师", "roster_kind": "named"}],
            "placeholders": [], "generic": []}}
        self.assertEqual(fair_bridge._roster_missing_reason(
            c_named, SimpleNamespace(jobs=[{"title": "化学工程师"}]))[0],
            "no_direction_match")
        # 内部留档记录按合同带好逐岗/来源/边界
        judge = fair_bridge._roster_judge_record("甲", c, prep, ev, "in_rank", in_rank=True)
        self.assertEqual(judge["name"], "甲")
        self.assertEqual(judge["fair_id"], "EV-T")
        self.assertTrue(judge["in_rank"])
        self.assertEqual(judge["raw"], rec["raw"])
        self.assertEqual(judge["jobs"][0]["source_row"], 4)
        self.assertTrue(judge["evidence_boundary"])

    def test_apply_roster_outputs_four_categories_once(self):
        roster_store.set_names("EV-T", ["甲", "乙", "丙", "丁"], positions=[
            {"name": "甲", "positions": "化学工程师"},
            {"name": "乙", "positions": "管培生（硕士）"},
            {"name": "丙", "positions": "详见简章"},
            {"name": "丁", "positions": "化学工程师"},
        ])
        judge = {
            "甲": {"name": "甲", "category": "in_rank", "in_rank": True},
            "乙": {"name": "乙", "category": "needs_verify", "why": "本场仅列出泛岗",
                   "reasons": ["仅泛岗/方向不明，待核实"], "in_rank": False,
                   "jobs": [{"title": "管培生（硕士）", "verdict": "generic_verify"}],
                   "placeholders": [], "source": {"event_id": "EV-T"},
                   "raw": "管培生（硕士）", "raw_lines": []},
            "丙": {"name": "丙", "category": "no_roster_jobs", "why": "资料待补",
                   "reasons": ["占位内容，资料待补"], "in_rank": False,
                   "jobs": [], "placeholders": [{"title": "详见简章"}],
                   "source": {"event_id": "EV-T"}, "raw": "详见简章", "raw_lines": []},
        }
        dropped = [{"name": "丁", "why": "教培类（学生未选择接受）",
                    "category": "hard_conflict"}]
        rows, _b, _c, _cn, _mn, block = fair_bridge.apply_roster(
            "EV-T", [{"name": "甲"}], dropped, [], [], [], [],
            judge=judge, roster_info={"active": True, "positions": {}})
        self.assertEqual([r["name"] for r in rows], ["甲"])
        self.assertEqual(block["count"], 4)
        self.assertEqual(block["in_rank"], 1)
        miss = block["missing"]
        self.assertEqual(len(miss), 3)
        self.assertEqual(len({m["name"] for m in miss}), 3, "每家只出现一次")
        by = {m["name"]: m for m in miss}
        self.assertEqual(by["乙"]["category"], "needs_verify")
        self.assertEqual(by["乙"]["jobs"][0]["verdict"], "generic_verify")
        self.assertEqual(by["丙"]["category"], "no_roster_jobs")
        self.assertEqual(by["丙"]["raw"], "详见简章")
        self.assertEqual(by["丁"]["category"], "hard_conflict")
        self.assertEqual(block["categories"], {
            "needs_verify": 1, "no_roster_jobs": 1, "hard_conflict": 1})


class FingerprintAndServerCacheTest(_TempDB):
    def setUp(self):
        super().setUp()
        self._old_db = fair_bridge.DB
        self._old_enrich = fair_bridge.ENRICH_DB
        self._old_v42 = fair_bridge.V42_DB
        fair_bridge.DB = self.db
        fair_bridge.ENRICH_DB = os.path.join(self.td.name, "no_enrich.db")
        fair_bridge.V42_DB = os.path.join(self.td.name, "no_v42.db")
        self.addCleanup(self._restore_bridge_paths)
        with repository.connect() as con:
            con.execute("CREATE TABLE company_jobs (name TEXT PRIMARY KEY, item_json TEXT)")
            con.execute("INSERT INTO company_jobs(name,item_json) VALUES('甲',?)",
                        (json.dumps({"name": "甲", "jobs": [{"title": "装配调试技术员"}]},
                                    ensure_ascii=False),))

    def _restore_bridge_paths(self):
        fair_bridge.DB = self._old_db
        fair_bridge.ENRICH_DB = self._old_enrich
        fair_bridge.V42_DB = self._old_v42

    def test_input_fingerprint_tracks_each_real_input(self):
        roster_store.set_names("EV-T", ["甲"], positions=[
            {"name": "甲", "positions": "化学工程师"}],
            meta={"甲": {"booth": "A01", "headcount": 2}})
        doc = {"fair_id": "EV-T", "identity": {"major": "化学", "degree": ""}}
        with mock.patch.object(fair_bridge.cache_guard, "build_fp", lambda: "C1"):
            p1 = fair_bridge.input_fingerprint("EV-T", doc)
            p1b = fair_bridge.input_fingerprint("EV-T", dict(doc))
        self.assertEqual(p1["input_fp"], p1b["input_fp"])
        self.assertRegex(p1["input_fp"], r"^[0-9a-f]+$")
        roster_store.backfill_positions("EV-T", [
            {"name": "甲", "positions": "化学工程师, 化工工艺工程师"}])
        p2 = fair_bridge.input_fingerprint("EV-T", doc)
        self.assertNotEqual(p1["roster_fp"], p2["roster_fp"])
        self.assertNotEqual(p1["input_fp"], p2["input_fp"])
        roster_store.set_names("EV-T", ["甲"], meta={
            "甲": {"booth": "A02", "headcount": 2}},
            positions=roster_store.get_positions("EV-T"))
        p3 = fair_bridge.input_fingerprint("EV-T", doc)
        self.assertNotEqual(p2["meta_fp"], p3["meta_fp"])
        self.assertNotEqual(p2["input_fp"], p3["input_fp"])
        with repository.connect() as con:
            con.execute("UPDATE company_jobs SET item_json=? WHERE name='甲'",
                        (json.dumps({"name": "甲", "jobs": [{"title": "化学工程师"}]},
                                    ensure_ascii=False),))
        p4 = fair_bridge.input_fingerprint("EV-T", doc)
        self.assertNotEqual(p3["archive_fp"], p4["archive_fp"])
        doc2 = {"fair_id": "EV-T", "identity": {"major": "化学", "degree": "本科"}}
        p5 = fair_bridge.input_fingerprint("EV-T", doc2)
        self.assertNotEqual(p4["profile_doc_fp"], p5["profile_doc_fp"])
        self.assertNotEqual(p4["input_fp"], p5["input_fp"])
        with mock.patch.object(fair_bridge.cache_guard, "build_fp", lambda: "C2"):
            p6 = fair_bridge.input_fingerprint("EV-T", doc2)
        self.assertNotEqual(p5["code_fp"], p6["code_fp"])
        self.assertNotEqual(p5["input_fp"], p6["input_fp"])

    def test_user_payload_cache_invalidation_and_event_isolation(self):
        roster_store.set_names("EV1", ["甲"], positions=[
            {"name": "甲", "positions": "化学工程师"}])
        roster_store.set_names("EV2", ["甲"], positions=[
            {"name": "甲", "positions": "装配调试技术员"}])
        docs = {
            "EV1": {"event_id": "EV1", "updated_at": "2026-12-15 10:00:00",
                    "document": {"fair_id": "EV1", "identity": {"major": "化学"}}},
            "EV2": {"event_id": "EV2", "updated_at": "2026-12-15 10:00:00",
                    "document": {"fair_id": "EV2", "identity": {"major": "化学"}}},
        }
        calls = []
        state = {"disp": "D1"}

        def fake_preview(doc):
            calls.append(doc.get("fair_id"))
            return {"rows": [], "weights": {}, "profile": {}, "stats": {},
                    "active_fair_id": doc.get("fair_id")}

        patches = [
            mock.patch.object(S, "PAYLOAD_DIR", self.td.name),
            mock.patch.object(S.auth_srv, "get_profile",
                              side_effect=lambda uid, eid=None: docs.get(eid)),
            mock.patch.object(S.fair_bridge, "build_preview", side_effect=fake_preview),
            mock.patch.object(S.cache_guard, "build_fp", lambda: "FP"),
            mock.patch.object(S.clue_inject, "inject", lambda payload: None),
            mock.patch.object(S.display_version, "for_event",
                              side_effect=lambda eid: state["disp"]),
            mock.patch.object(S.site_records, "attach_history", lambda *a, **k: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        a = S._user_payload({"user_id": "u1"}, "EV1")
        b = S._user_payload({"user_id": "u1"}, "EV2")
        self.assertEqual(calls, ["EV1", "EV2"])
        self.assertEqual(a["_user_meta"]["event_id"], "EV1")
        self.assertEqual(b["_user_meta"]["event_id"], "EV2")
        for k in ("input_fp", "roster_fp", "meta_fp", "archive_fp",
                  "profile_fp", "profile_doc_fp", "code_fp"):
            self.assertTrue(a["_user_meta"].get(k), k)
        S._user_payload({"user_id": "u1"}, "EV1")
        S._user_payload({"user_id": "u1"}, "EV2")
        self.assertEqual(calls, ["EV1", "EV2"], "同输入应命中盘缓存")

        # 仅改 EV1 同名企业岗位 → EV1 失效重算，EV2 不受影响
        roster_store.backfill_positions("EV1", [
            {"name": "甲", "positions": "化学工程师, 化工工艺工程师"}])
        S._user_payload({"user_id": "u1"}, "EV1")
        S._user_payload({"user_id": "u1"}, "EV2")
        self.assertEqual(calls, ["EV1", "EV2", "EV1"])

        # 仅保存备注/名单不动岗位 → 不重算
        roster_store.set_names("EV1", ["甲"], {"甲": "只是备注"})
        S._user_payload({"user_id": "u1"}, "EV1")
        self.assertEqual(calls, ["EV1", "EV2", "EV1"])

        # 展位元数据变动 → 重算
        roster_store.set_names("EV1", ["甲"], meta={
            "甲": {"booth": "A09", "headcount": 2}},
            positions=roster_store.get_positions("EV1"))
        S._user_payload({"user_id": "u1"}, "EV1")
        self.assertEqual(calls, ["EV1", "EV2", "EV1", "EV1"])

        # 共享档案同名企业内容变动 → 重算
        with repository.connect() as con:
            con.execute("UPDATE company_jobs SET item_json=? WHERE name='甲'",
                        (json.dumps({"name": "甲", "jobs": [{"title": "新档案岗"}]},
                                    ensure_ascii=False),))
        S._user_payload({"user_id": "u1"}, "EV1")
        self.assertEqual(calls, ["EV1", "EV2", "EV1", "EV1", "EV1"])

        # 旧缓存缺新指纹 → 自动重算，不整目录清空
        path1 = os.path.join(self.td.name, "u1__EV1.json")
        path2 = os.path.join(self.td.name, "u1__EV2.json")
        with open(path1, "w", encoding="utf-8") as f:
            json.dump({"rows": [], "_user_meta": {"key": "legacy"}}, f)
        with open(path2, encoding="utf-8") as f:
            ev2_before = f.read()
        S._user_payload({"user_id": "u1"}, "EV1")
        self.assertEqual(calls, ["EV1", "EV2", "EV1", "EV1", "EV1", "EV1"])
        with open(path2, encoding="utf-8") as f:
            self.assertEqual(f.read(), ev2_before, "只重算旧缓存那个场次")

        # 纯展示版本变化 → 只重挂展示，不重新匹配
        state["disp"] = "D2"
        redecorated = S._user_payload({"user_id": "u1"}, "EV1")
        self.assertEqual(len(calls), 6, "展示变化不得重跑匹配")
        self.assertEqual(redecorated["display_fp"], "D2")
        self.assertEqual(redecorated["_user_meta"]["display_fp"], "D2")


class RosterApiTest(_TempDB):
    def setUp(self):
        super().setUp()
        self._add_events("EV-T")
        roster_store.set_names("EV-T", ["甲", "乙"])
        self.patches = [
            mock.patch.object(S.auth_srv, "user_of",
                              lambda tok, db=None: {"user_id": "u1", "role": "maintainer"}),
            mock.patch.object(S.auth_srv, "is_maintainer", lambda u: True),
            mock.patch.object(S.Handler, "log_message", lambda *a, **k: None),
            mock.patch.object(S, "_trigger_roster_rebuild", lambda: False),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def _req(self, method, path, body=None, cookie="tok"):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", "fair_uid=" + cookie)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_roster_backfill_api_and_normal_save(self):
        code, out = self._req("POST", "/api/fair/roster", {
            "fair_id": "EV-T", "mode": "backfill", "strict": False,
            "source": {"event_id": "EV-T", "zphid": "Z1"},
            "rows": [{"name": "甲", "source_row": 1, "positions": "化学工程师,"},
                     {"name": "不存在", "positions": "x"}],
        })
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"])
        self.assertEqual(out["updated"], 1)
        self.assertEqual(out["unmatched"], ["不存在"])
        self.assertEqual([j["title"] for j in roster_store.get_positions("EV-T")["甲"]["jobs"]],
                         ["化学工程师"])
        # 普通保存（只名单/备注）不得清掉已导入岗位
        code, out = self._req("POST", "/api/fair/roster", {
            "fair_id": "EV-T", "names": ["甲", "乙"],
            "missing": [{"name": "乙", "note": "备注"}]})
        self.assertEqual(code, 200)
        self.assertEqual([j["title"] for j in roster_store.get_positions("EV-T")["甲"]["jobs"]],
                         ["化学工程师"])
        # strict 遇到名单外企业 → 400 且不写
        code, out = self._req("POST", "/api/fair/roster", {
            "fair_id": "EV-T", "mode": "backfill", "strict": True,
            "rows": [{"name": "甲", "positions": "别的岗"},
                     {"name": "不存在", "positions": "x"}]})
        self.assertEqual(code, 400)
        self.assertEqual([j["title"] for j in roster_store.get_positions("EV-T")["甲"]["jobs"]],
                         ["化学工程师"])
        # 未登记场次 → 400
        code, out = self._req("POST", "/api/fair/roster", {
            "fair_id": "EV-NOPE", "mode": "backfill",
            "rows": [{"name": "甲", "positions": "x"}]})
        self.assertEqual(code, 400)

    def test_version_endpoint_returns_input_fingerprint(self):
        payload_path = os.path.join(self.td.name, "fair_payload.json")
        with open(payload_path, "w", encoding="utf-8") as f:
            json.dump({"generated_at": "G1", "active_fair_id": "EV-T",
                       "profile": {"fair_id": "EV-T"}}, f)
        roster_store.set_names("EV-T", ["甲", "乙"], positions=[
            {"name": "甲", "positions": "化学工程师"}])
        with mock.patch.object(S, "PAYLOAD", payload_path), \
                mock.patch.object(S.display_version, "for_event", lambda eid: "D1"):
            code, out = self._req("GET", "/api/fair/version?fair_id=EV-T", cookie="")
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"])
        self.assertEqual(out["generated_at"], "G1")
        self.assertEqual(out["fair_id"], "EV-T")
        self.assertEqual(out["display_fp"], "D1")
        expect = fair_bridge.input_fingerprint(
            "EV-T", {"fair_id": "EV-T"}, )
        self.assertEqual(out["input_fingerprint"]["roster_fp"], expect["roster_fp"])
        self.assertEqual(out["input_fingerprint"]["input_fp"], expect["input_fp"])


if __name__ == "__main__":
    unittest.main()
