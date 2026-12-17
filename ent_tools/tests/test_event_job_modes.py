# -*- coding: utf-8 -*-
"""分场岗位来源模式：档案推断模式 vs 本场公布岗位原文模式。"""
import contextlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_bridge  # noqa: E402
import job_level  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402


NEUTRAL_FIT = {"fit": "ask", "jobs": [], "evidence": [], "basis": "",
               "note": "", "via": "fallback"}


class JobLevelBatchTitleTest(unittest.TestCase):
    def test_specific_titles_with_batch_suffix_kept(self):
        for title in ("研发助理工程师（2027届）",
                      "海外销售助理（2027届应届生）",
                      "2027届管培生", "27届校招储备生", "校园招聘专员"):
            self.assertTrue(job_level.is_job_title(title), title)

    def test_pure_batch_and_category_titles_still_filtered(self):
        for title in ("2027届校园招聘", "2027校园招聘",
                      "中国电子云2027秋季校园招聘", "京东方2027校园招聘岗位",
                      "【经纬恒润】2027校园招聘", "2027届/硕士",
                      "硕士", "机械类", "公务员"):
            self.assertFalse(job_level.is_job_title(title), title)


class _TempDB(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "t.db")
        self._old = (repository.LIVE_DB, repository._live_ready,
                     fair_bridge.DB, fair_bridge.ENRICH_DB, fair_bridge.V42_DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        fair_bridge.DB = self.db
        fair_bridge.ENRICH_DB = os.path.join(self.td.name, "no_enrich.db")
        fair_bridge.V42_DB = os.path.join(self.td.name, "no_v42.db")
        self.addCleanup(self._restore)
        with repository.connect() as con:
            con.execute("CREATE TABLE company_jobs (name TEXT PRIMARY KEY, item_json TEXT)")
            con.execute(
                "CREATE TABLE llm_match (name TEXT PRIMARY KEY, state TEXT,"
                " priority INTEGER, matched_jobs TEXT, reason TEXT, gaps TEXT,"
                " verify_question TEXT, has_jd INTEGER, profile_fp TEXT)")
            con.execute(
                "CREATE TABLE fair_profiles (fair_id TEXT PRIMARY KEY,"
                " created_at TEXT, document_json TEXT)")
            con.execute(
                "CREATE TABLE events (event_id TEXT PRIMARY KEY, name TEXT,"
                " school TEXT, held_on TEXT, db_path TEXT, status TEXT,"
                " created_at TEXT)")

    def _restore(self):
        (repository.LIVE_DB, repository._live_ready,
         fair_bridge.DB, fair_bridge.ENRICH_DB, fair_bridge.V42_DB) = self._old

    def _add_event(self, fair_id):
        with repository.connect() as con:
            con.execute(
                "INSERT INTO events(event_id,name,status,created_at)"
                " VALUES(?,?,'open','2026-12-15')", (fair_id, "测试场-" + fair_id))

    def _add_company(self, name, jobs, **extra):
        item = {"name": name, "industry": "食品", "biz_scope": "食品配料研发生产",
                "jobs": jobs}
        item.update(extra)
        with repository.connect() as con:
            con.execute("INSERT INTO company_jobs(name,item_json) VALUES(?,?)",
                        (name, json.dumps(item, ensure_ascii=False)))

    def _set_roster(self, fair_id, names, rows=None, source=None):
        if rows is None:
            roster_store.set_names(fair_id, names, source=source)
        else:
            roster_store.set_names(fair_id, names, positions=rows, source=source)

    def _run(self, profile, expect_fit=False):
        calls = {"unknown": 0, "fit_all": 0, "fit_one": 0}

        def ub(*a, **k):
            calls["unknown"] += 1
            return {}

        def fa(*a, **k):
            calls["fit_all"] += 1
            return {}

        def fo(*a, **k):
            calls["fit_one"] += 1
            return dict(NEUTRAL_FIT)

        stack = contextlib.ExitStack()
        patches = [
            mock.patch.object(fair_bridge.cache_guard, "purge_invalid", lambda: []),
            mock.patch.object(fair_bridge.cache_guard, "status", lambda **k: {}),
            mock.patch.object(fair_bridge.cache_guard, "build_fp", lambda: "FP"),
            mock.patch.object(fair_bridge.intent_semantics, "build_map",
                              lambda *a, **k: {}),
            mock.patch.object(fair_bridge.hit_verify, "build_verdicts",
                              lambda *a, **k: ({}, {})),
            mock.patch.object(fair_bridge.biz_recheck, "dump_diag",
                              lambda *a, **k: ""),
            mock.patch.object(fair_bridge.unknown_infer, "build_map", ub),
            mock.patch.object(fair_bridge, "fit_all", fa),
            mock.patch.object(fair_bridge, "fit_one", fo),
        ]
        for p in patches:
            stack.enter_context(p)
        try:
            with fair_bridge.strict_event_context():
                st = fair_bridge.load_inputs(profile_override=profile)
                rows, cn, bn, bd = fair_bridge.match_rows(st)
                payload = fair_bridge.assemble(st, rows, cn, bn, bd, persist=False)
                return payload, calls, st
        finally:
            stack.close()

    @staticmethod
    def _profile(fair_id, intended=("食品研发工程师",)):
        return {"fair_id": fair_id,
                "identity": {"major": "食品科学与工程", "degree": "本科"},
                "answers": {"intended_jobs": list(intended),
                            "city_pref": ["南京"]}}


class ModeAndCacheTest(_TempDB):
    def test_job_mode_and_fingerprint_switch(self):
        self._add_event("EV-A")
        self._add_event("EV-E")
        self._add_event("EV-0")
        roster_store.set_names(
            "EV-A", ["甲"],
            positions=[{"name": "甲", "positions": "食品研发工程师"}],
            source={"event_id": "EV-A", "fair_id": "EV-A",
                    "origin": "company_jobs"})
        roster_store.set_names(
            "EV-E", ["甲"],
            positions=[{"name": "甲", "positions": "行政专员"}],
            source={"event_id": "EV-E", "fair_id": "EV-E", "source": "91job"})
        roster_store.set_names(
            "EV-0", ["甲"],
            source={"event_id": "EV-0", "fair_id": "EV-0", "source": "91job"})
        self.assertEqual(roster_store.job_mode("EV-A"), "archive_infer")
        self.assertEqual(roster_store.job_mode("EV-E"), "event_jobs")
        self.assertEqual(roster_store.job_mode("EV-0"), "")
        sa = roster_store.event_status("EV-A")
        se = roster_store.event_status("EV-E")
        self.assertEqual((sa["job_mode"], sa["allow_infer"]),
                         ("archive_infer", True))
        self.assertEqual((se["job_mode"], se["allow_infer"]),
                         ("event_jobs", False))
        with mock.patch.object(fair_bridge.cache_guard, "build_fp", lambda: "C1"):
            p1 = fair_bridge.input_fingerprint("EV-A", {"fair_id": "EV-A"})
            # 同一场同一企业从档案来源切回本场来源：模式与缓存指纹必须失效
            roster_store.set_names(
                "EV-A", ["甲"],
                positions=[{"name": "甲", "positions": "食品研发工程师"}],
                source={"event_id": "EV-A", "fair_id": "EV-A",
                        "source": "91job"})
            p2 = fair_bridge.input_fingerprint("EV-A", {"fair_id": "EV-A"})
        self.assertEqual(p1["job_mode"], "archive_infer")
        self.assertEqual(p2["job_mode"], "event_jobs")
        self.assertNotEqual(p1["roster_fp"], p2["roster_fp"])
        self.assertNotEqual(p1["input_fp"], p2["input_fp"])


class ViewModeIsolationTest(_TempDB):
    def test_archive_and_event_views_same_company_do_not_cross(self):
        self._add_event("EV-A")
        self._add_event("EV-E")
        self._add_company("南京泛成生物科技有限公司", [
            {"title": "质量工程师", "source_url": "https://arch.example/1"},
            {"title": "食品研发工程师", "job_source_kind": fair_bridge.INFER_JOB_KIND,
             "source_url": ""},
        ])
        self._add_company("全推断公司", [
            {"title": "食品研发工程师", "job_source_kind": fair_bridge.INFER_JOB_KIND,
             "source_url": ""},
        ])
        names = ["南京泛成生物科技有限公司", "全推断公司"]
        roster_store.set_names(
            "EV-A", names,
            positions=[{"name": n, "positions": "食品研发工程师, 质量工程师"}
                       for n in names],
            source={"event_id": "EV-A", "fair_id": "EV-A",
                    "origin": "company_jobs"})
        roster_store.set_names(
            "EV-E", names,
            positions=[{"name": n, "positions": "行政专员, 采购专员"}
                       for n in names],
            source={"event_id": "EV-E", "fair_id": "EV-E", "source": "91job"})
        with repository.connect() as con:
            rows = con.execute("SELECT item_json FROM company_jobs").fetchall()
        before = {r["item_json"] for r in rows}
        with fair_bridge.strict_event_context():
            companies, _, _ = fair_bridge.read_db()
            va, la, ia = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "EV-A"})
            ve, le, ie = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "EV-E"})
        with repository.connect() as con:
            after = {r["item_json"]
                     for r in con.execute("SELECT item_json FROM company_jobs")}
        self.assertEqual(before, after, "视图不得回写共享档案")

        self.assertEqual((ia["mode"], ia["allow_infer"]),
                         ("archive_infer", True))
        ca = va["南京泛成生物科技有限公司"]
        self.assertEqual(ca["jobSource"], "企业档案")
        self.assertNotIn("双选会名单", ca["jobEvidence"])
        by_title = {j["title"]: j for j in ca["jobs"]}
        self.assertEqual(by_title["质量工程师"]["job_source_kind"], "企业档案")
        self.assertEqual(by_title["质量工程师"]["source_label"], "企业档案")
        self.assertEqual(by_title["食品研发工程师"]["job_source_kind"],
                         fair_bridge.INFER_JOB_KIND)
        self.assertEqual(by_title["食品研发工程师"]["source_label"],
                         "推断岗位 · 待确认")
        self.assertEqual(by_title["食品研发工程师"]["roster_kind"], "inferred")
        self.assertTrue(la["南京泛成生物科技有限公司"]["has_jd"])
        self.assertFalse(la["全推断公司"]["has_jd"])

        self.assertEqual((ie["mode"], ie["allow_infer"]),
                         ("event_jobs", False))
        ce = ve["南京泛成生物科技有限公司"]
        self.assertEqual(ce["jobSource"], "双选会名单")
        self.assertIn("本场双选会名单", ce["jobEvidence"])
        self.assertEqual([j["title"] for j in ce["jobs"]],
                         ["行政专员", "采购专员"])
        self.assertTrue(all(j["job_source_kind"] == "双选会名单"
                            for j in ce["jobs"]))
        self.assertNotIn("食品研发工程师",
                         json.dumps(ce, ensure_ascii=False))


class ModeEndToEndTest(_TempDB):
    def _archive_company(self, name="南京泛成生物科技有限公司",
                         all_inferred=True):
        jobs = [{"title": "食品研发工程师",
                 "job_source_kind": fair_bridge.INFER_JOB_KIND, "source_url": ""},
                {"title": "化工工艺工程师",
                 "job_source_kind": fair_bridge.INFER_JOB_KIND, "source_url": ""}]
        if not all_inferred:
            jobs = [{"title": "质量工程师",
                     "source_url": "https://arch.example/1"}] + jobs
        self._add_company(name, jobs)

    def test_南京泛成反例_档案保留推断_场次只用原文(self):
        self._archive_company()
        self._add_event("EV-NJU")
        self._add_event("EV-NUAA")
        roster_store.set_names(
            "EV-NJU", ["南京泛成生物科技有限公司"],
            positions=[{"name": "南京泛成生物科技有限公司",
                        "positions": "食品研发工程师, 化工工艺工程师"}],
            source={"event_id": "EV-NJU", "fair_id": "EV-NJU",
                    "origin": "company_jobs"})
        roster_store.set_names(
            "EV-NUAA", ["南京泛成生物科技有限公司"],
            positions=[{"name": "南京泛成生物科技有限公司",
                        "positions": "行政专员, 采购专员"}],
            source={"event_id": "EV-NUAA", "fair_id": "EV-NUAA",
                    "source": "91job"})

        pa, ca, _ = self._run(self._profile("EV-NJU"))
        self.assertEqual(len(pa["rows"]), 1)
        ra = pa["rows"][0]
        ta = json.dumps(ra, ensure_ascii=False)
        self.assertIn("食品研发工程师", ta)
        self.assertEqual(ra["evidence"]["jobSource"], "企业档案")
        self.assertNotIn("双选会名单", ta)
        self.assertFalse(ra.get("roster_evidence"))
        self.assertEqual(ra["job_count"], 0, "推断岗不计入已发布岗")
        self.assertIn("推断岗位", ra.get("inferred_job_notice", ""))
        self.assertTrue(any(m["job"] == "食品研发工程师"
                            and "推断岗位" in m["reason"]
                            for m in ra["infer_matches_backend"]))
        self.assertGreater(ca["unknown"], 0)

        pe, ce, _ = self._run(self._profile("EV-NUAA"))
        self.assertEqual(pe["rows"], [])
        self.assertEqual({k: ce[k] for k in ("unknown", "fit_all", "fit_one")},
                         {"unknown": 0, "fit_all": 0, "fit_one": 0})
        miss = {m["name"]: m for m in pe["roster"]["missing"]}
        na = miss["南京泛成生物科技有限公司"]
        self.assertEqual(na["category"], "no_direction_match")
        self.assertNotIn("企业不招", na["why"])
        self.assertNotIn("食品研发工程师", json.dumps(pe["rows"], ensure_ascii=False))
        self.assertNotIn("食品研发工程师",
                         json.dumps(pe["roster"], ensure_ascii=False))
        self.assertNotIn("食品研发工程师",
                         json.dumps(pe["biz_fit_no"], ensure_ascii=False))

    def test_event_mode_empty_placeholder_generic_batch_and_hit(self):
        self._archive_company(name="档案有推断公司")
        names = ["无记录公司", "空文本公司", "占位公司", "泛岗公司",
                 "全过滤公司", "届别公司", "正常公司", "档案有推断公司"]
        self._add_event("EV-MIX")
        rows = [
            {"name": "空文本公司", "positions": ""},
            {"name": "占位公司", "positions": "详见招聘简章"},
            {"name": "泛岗公司", "positions": "管培生（硕士）, 储备干部"},
            {"name": "全过滤公司", "positions": "2027届校园招聘, 研发技术类"},
            {"name": "届别公司", "positions": "2027届校园招聘, 研发助理工程师（2027届）"},
            {"name": "正常公司", "positions": "食品研发工程师, 行政专员"},
        ]
        roster_store.set_names(
            "EV-MIX", names, positions=rows,
            source={"event_id": "EV-MIX", "fair_id": "EV-MIX",
                    "source": "91job"})
        payload, calls, _ = self._run(self._profile("EV-MIX"))
        self.assertEqual(calls, {"unknown": 0, "fit_all": 0, "fit_one": 0})
        miss = {m["name"]: m for m in payload["roster"]["missing"]}
        for n in ("无记录公司", "空文本公司"):
            self.assertEqual(miss[n]["category"], "no_roster_jobs")
            self.assertIn("不代表不招", miss[n]["why"])
        self.assertEqual(miss["占位公司"]["category"], "no_roster_jobs")
        self.assertIn("待补", miss["占位公司"]["why"])
        self.assertEqual(miss["泛岗公司"]["category"], "needs_verify")
        self.assertIn("不自动算对口", miss["泛岗公司"]["why"])
        self.assertEqual(miss["全过滤公司"]["category"], "needs_verify")
        self.assertEqual(miss["档案有推断公司"]["category"], "no_roster_jobs")
        self.assertIn("不代表不招", miss["档案有推断公司"]["why"])
        # 档案里同一家仅有推断岗位，本场模式不得借来入榜
        full = json.dumps(payload["rows"] + payload["roster"]["missing"],
                          ensure_ascii=False)
        self.assertNotIn("化工工艺工程师", full)

        got = {r["name"]: r for r in payload["rows"]}
        self.assertIn("正常公司", got)
        rn = got["正常公司"]
        self.assertEqual(rn["decision"]["state"], "hit")
        self.assertEqual(rn["job_count"], 2)
        self.assertTrue(rn.get("roster_evidence"))
        self.assertEqual(rn["evidence"]["jobSource"], "双选会名单")
        self.assertTrue(all(j in ("食品研发工程师", "行政专员")
                            for j in rn["job_titles"]))
        self.assertTrue(any("本场列有" in m["reason"]
                            for m in rn["intent_matches_backend"]))
        if "届别公司" in got:
            rj = got["届别公司"]
            self.assertNotIn("2027届校园招聘", rj["job_titles"])
            self.assertIn("研发助理工程师（2027届）", rj["job_titles"])
        else:
            self.assertEqual(miss["届别公司"]["category"], "no_direction_match")
        # 推断新增岗位为 0：入榜/问句/通知不能出现档案推断岗
        self.assertTrue(all(not r["inferred_jobs"] for r in payload["rows"]))
        self.assertTrue(all(not r["inferred_job_notice"]
                            for r in payload["rows"]))
        self.assertTrue(all(not r["infer_matches_backend"]
                            for r in payload["rows"]))


class ArchiveRulesUnitTest(_TempDB):
    def test_source_class_keeps_distinct_labels(self):
        self.assertEqual(fair_bridge.source_class(
            {"jobSource": "双选会名单"}, []), ("roster", "本场双选会名单"))
        self.assertEqual(fair_bridge.source_class(
            {"jobSource": "企业档案"}, []), ("archive", "企业档案"))

    def test_event_intake_fit_infer_pack_never_invent(self):
        ctx = SimpleNamespace(
            _allow_infer=False, _fit_map={}, unknown_map={"甲": {
                "likely": ["食品研发工程师"], "reason": "x", "via": "llm"}},
            enrich={}, v42={}, W={"industry": 1, "scale": 1, "city": 1,
                                  "company_type": 1},
            profile={"intended_jobs": ["食品研发工程师"],
                     "field_priorities": []},
            _dom_fields=[], by_title={}, bm={})
        c = {"name": "甲", "jobSource": "双选会名单",
             "_fair_roster": {"mode": "event_jobs", "allow_infer": False,
                              "jobs": [{"title": "行政专员",
                                        "job_source_kind": "双选会名单"}]}}
        prep = fair_bridge._row_intake(
            ctx, "甲", c, {"ask_jobs": ["行政专员"]},
            [{"title": "行政专员", "job_source_kind": "双选会名单"}], [])
        self.assertFalse(prep.allow_infer)
        self.assertFalse(prep.unknown)
        self.assertEqual(prep.likely, [])
        with mock.patch.object(fair_bridge, "fit_one",
                               side_effect=AssertionError("fit_one called")):
            fit_info, fit, _basis = fair_bridge._fit_verdict(
                ctx, "甲", c, prep, "inferred")
        self.assertEqual(fit_info["via"], "fallback")
        self.assertEqual(fit, "ask")
        ev = {"gaps": [], "m_eff": {"state": "inferred"}, "real": set()}
        text, ask, qs, pairs, _diag, soft = fair_bridge._infer_pack(
            ctx, "甲", c, ev, prep)
        blob = json.dumps([text, ask, qs, pairs, soft], ensure_ascii=False)
        self.assertIn("行政专员", blob)
        self.assertNotIn("食品研发工程师", blob)
        self.assertEqual(pairs, [])
        self.assertEqual(soft, [])

        prep_empty = SimpleNamespace(allow_infer=False, jobs=[], inferred=[],
                                     js="未知", fit_info=dict(NEUTRAL_FIT),
                                     fit="ask", basis="", ask_x="")
        c_ph = {"name": "甲", "_fair_roster": {
            "mode": "event_jobs", "allow_infer": False,
            "placeholders": [{"title": "详见招聘简章"}]}}
        text2, ask2, qs2, p2, _d2, s2 = fair_bridge._infer_pack(
            ctx, "甲", c_ph, ev, prep_empty)
        blob2 = json.dumps([text2, ask2, qs2], ensure_ascii=False)
        self.assertIn("待补", blob2)
        self.assertIn("不代表企业不招", blob2)
        self.assertNotIn("食品研发工程师", blob2)
        self.assertEqual((p2, s2), ([], []))

    def test_missing_reason_archive_and_event_categories(self):
        c_arch_inf = {"_fair_roster": {
            "mode": "archive_infer",
            "jobs": [{"title": "食品研发工程师",
                      "job_source_kind": fair_bridge.INFER_JOB_KIND,
                      "roster_kind": "inferred"}]}}
        cat, why, _ = fair_bridge._roster_missing_reason(
            c_arch_inf, SimpleNamespace(jobs=[]))
        self.assertEqual(cat, "needs_verify")
        self.assertIn("推断岗位", why)
        c_arch_ph = {"_fair_roster": {
            "mode": "archive_infer", "jobs": [],
            "placeholders": [{"title": "详见简章"}]}}
        self.assertEqual(fair_bridge._roster_missing_reason(
            c_arch_ph, SimpleNamespace(jobs=[]))[0], "no_roster_jobs")
        c_arch_named = {"_fair_roster": {
            "mode": "archive_infer",
            "jobs": [{"title": "行政专员", "job_source_kind": "企业档案",
                      "roster_kind": "named"}]}}
        self.assertEqual(fair_bridge._roster_missing_reason(
            c_arch_named, SimpleNamespace(jobs=[{"title": "行政专员"}]))[0],
            "no_direction_match")
        self.assertIsNone(fair_bridge._roster_judge_record(
            "甲", c_arch_named, SimpleNamespace(jobs=[]), {}, "in_rank"))


if __name__ == "__main__":
    unittest.main()
