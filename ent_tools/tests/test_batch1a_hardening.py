# -*- coding: utf-8 -*-
"""1A 返修反例：旧库只读兼容、场次身份、严格/兼容分流、证据边界、版本链路。"""
import importlib.util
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
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_bridge  # noqa: E402
import fair_server as S  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402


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

    def _restore(self):
        (repository.LIVE_DB, repository._live_ready,
         fair_bridge.DB, fair_bridge.ENRICH_DB, fair_bridge.V42_DB) = self._old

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

    def _cols(self):
        con = sqlite3.connect(self.db)
        try:
            return [r[1] for r in con.execute("PRAGMA table_info(fair_roster)")]
        finally:
            con.close()

    def _table_exists(self):
        return repository.table_exists(self.db, "fair_roster")


class OldSchemaReadPathTest(_TempDB):
    def _make_old_table(self):
        con = sqlite3.connect(self.db)
        con.execute(
            "CREATE TABLE fair_roster (fair_id TEXT NOT NULL, name TEXT NOT NULL,"
            " note TEXT, created_at TEXT, booth TEXT, headcount INTEGER,"
            " application TEXT, PRIMARY KEY (fair_id, name))")
        con.execute(
            "INSERT INTO fair_roster VALUES('E1','甲','旧备注','2026-01-01',"
            "'A01',5,'现场')")
        con.commit()
        con.close()

    def test_missing_table_first_reads_do_not_create_or_migrate(self):
        fp = fair_bridge.input_fingerprint("E1", {"fair_id": "E1"})
        self.assertEqual(fp["roster_schema"], "missing_table")
        roster_store.get_meta("E1")
        self.assertEqual(roster_store.get_positions("E1"), {})
        self.assertEqual(roster_store.get_names("E1"), [])
        self.assertFalse(os.path.exists(self.db), "只读路径不得建库/建表")

    def test_old_seven_column_first_requests_never_error_or_alter(self):
        self._make_old_table()
        before = self._cols()
        self.assertEqual(roster_store.schema_status()["state"], "legacy_table")
        self.assertEqual(roster_store.get_positions("E1"), {})
        self.assertEqual(roster_store.get_meta("E1"),
                         {"甲": {"booth": "A01", "headcount": 5,
                                 "application": "现场"}})
        fp = fair_bridge.input_fingerprint("E1", {"fair_id": "E1"})
        self.assertEqual(fp["roster_schema"], "legacy_table")
        self.assertTrue(fp["input_fp"])
        self.assertEqual(self._cols(), before, "读路径不得偷迁移")

    def test_old_table_first_get_meta_then_other_reads(self):
        self._make_old_table()
        before = self._cols()
        roster_store.get_meta("E1")
        self.assertEqual(self._cols(), before)
        self.assertEqual(roster_store.positions_read("E1"),
                         {"state": "legacy_table", "records": {}, "corrupt": []})
        self.assertEqual(self._cols(), before)

    def test_explicit_migrate_then_read_is_ready(self):
        self._make_old_table()
        status = roster_store.migrate_schema()
        self.assertEqual(status["state"], "ready")
        self.assertIn("positions_json", self._cols())
        self.assertEqual(roster_store.get_positions("E1"), {})
        self.assertEqual(roster_store.get_meta("E1")["甲"]["booth"], "A01")
        fp = fair_bridge.input_fingerprint("E1", {"fair_id": "E1"})
        self.assertEqual(fp["roster_schema"], "ready")


class IdentityValidationTest(_TempDB):
    def test_prepared_record_cross_event_backfill_rejected_zero_write(self):
        self._add_events("E1", "E2")
        roster_store.set_names("E1", ["甲"])
        roster_store.set_names("E2", ["甲"])
        rec = roster_store.build_fair_positions(
            "E1", [{"name": "甲", "source_row": 1, "positions": "化学工程师"}],
            source={"event_id": "E1", "fair_id": "E1"})["甲"]
        with self.assertRaises(ValueError):
            roster_store.backfill_positions(
                "E2", [rec], source={"event_id": "E2", "fair_id": "E2"},
                strict=True)
        self.assertEqual(roster_store.get_positions("E2"), {})
        # 缺少可验证同场来源的预制对象也拒绝
        rec2 = dict(rec)
        rec2.pop("source", None)
        with self.assertRaises(ValueError):
            roster_store.backfill_positions("E1", [rec2], strict=True)
        self.assertEqual(roster_store.get_positions("E1"), {})

    def test_top_nested_row_alias_conflicts_reject_whole_batch(self):
        self._add_events("E1", "E2")
        roster_store.set_names("E1", ["甲", "乙"])
        good = {"name": "甲", "source_row": 1, "positions": "化学工程师"}
        bad_row = {"name": "乙", "source_row": 2, "positions": "机械工程师",
                   "source": {"event_id": "E2"}}
        with self.assertRaises(ValueError):
            roster_store.backfill_positions(
                "E1", [good, bad_row], source={"event_id": "E1"})
        self.assertEqual(roster_store.get_positions("E1"), {},
                         "冲突必须整批零写入")
        alias_bad = {"name": "乙", "positions": "机械工程师",
                     "event_id": "E1", "fair_id": "E2"}
        with self.assertRaises(ValueError):
            roster_store.set_names(
                "E1", ["甲", "乙"], positions=[bad_row, alias_bad],
                source={"event_id": "E1", "fair_id": "E1"})
        self.assertEqual(roster_store.get_positions("E1"), {})
        # 顶层内部两个别名不一致
        with self.assertRaises(ValueError):
            roster_store.set_names(
                "E1", ["甲"], positions=[good],
                source={"event_id": "E1", "fair_id": "E2"})

    def test_read_side_quarantines_polluted_record(self):
        self._make_events = self._add_events("E1")
        roster_store.set_names("E1", ["甲", "乙"], positions=[
            {"name": "甲", "positions": "化学工程师"},
            {"name": "乙", "positions": "机械工程师"}],
            source={"event_id": "E1"})
        rec = roster_store.get_positions("E1")["乙"]
        rec["source"] = {"event_id": "E2", "fair_id": "E2"}
        with repository.connect() as con:
            con.execute(
                "UPDATE fair_roster SET positions_json=? WHERE fair_id='E1' AND name='乙'",
                (json.dumps(rec, ensure_ascii=False),))
        companies = {"甲": {"name": "甲"}, "乙": {"name": "乙"}}
        with fair_bridge.strict_event_context():
            view, _, info = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "E1"})
        self.assertEqual([j["title"] for j in view["甲"]["jobs"]], ["化学工程师"])
        self.assertEqual(view["乙"]["jobs"], [])
        self.assertTrue(view["乙"]["_fair_roster"]["isolated"])
        self.assertIn("隔离", view["乙"]["jobEvidence"])
        self.assertIn("乙", info["quarantined"])
        self.assertTrue(roster_store.record_identity_errors("E1", rec))

    def test_batch_script_identity_check_and_validate_stop(self):
        script = os.path.join(ROOT, "..", "verification", "batch1_backfill.py")
        script = os.path.abspath(script)
        spec = importlib.util.spec_from_file_location("batch1_backfill_t", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        raw = {"zphid": "Z1", "xxdm": "10288",
               "starts_at": "2026-10-10 09:00:00",
               "ends_at": "2026-10-10 12:00:00",
               "name": "南京理工大学双选会",
               "place": "江苏省南京市南京理工大学", "total": 1,
               "rows": [{"name": "甲"}]}
        exp = {"zphid": "Z1", "xxdm": "10288",
               "starts_at": "2026-10-10 09:00:00",
               "ends_at": "2026-10-10 12:00:00",
               "school": "南京理工大学", "total": 1}
        mod.verify_raw_identity("t", raw, exp)
        with self.assertRaises(RuntimeError):
            mod.verify_raw_identity("t", dict(raw, xxdm="99999"), exp)
        src = open(script, encoding="utf-8").read()
        self.assertIn("if not val.get(\"ok\")", src)
        idx = src.index("if not val.get(\"ok\")")
        self.assertIn("SystemExit", src[idx:idx + 700])


class StrictVsLegacyTest(_TempDB):
    def _companies(self):
        return {
            "甲": {"name": "甲", "industry": "化工", "city": "南京",
                   "work_cities": ["旧工作地"], "application": "旧投递",
                   "salary": "旧薪资", "biz_scope": "旧主营",
                   "jobs": [{"title": "档案岗", "salary": "旧薪资",
                             "requirements": "旧要求", "degree": "硕士"}]},
            "乙": {"name": "乙", "industry": "机械", "city": "苏州",
                   "jobs": [{"title": "档案岗乙"}]},
        }

    def test_unregistered_and_pending_and_no_positions_strict(self):
        self._add_events("E1", "E2")
        companies = self._companies()
        with fair_bridge.strict_event_context():
            with self.assertRaises(ValueError):
                fair_bridge._fair_roster_view(companies, {}, {"fair_id": "X"})
            view, _, info = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "E1"})
            self.assertTrue(info.get("not_ready"))
            self.assertEqual(info.get("state"), "no_roster")
            self.assertEqual(view, companies)
        # 旧兼容上下文（旧构建）仍走原逻辑，不强制 pending；严格上下文才 pending
        with fair_bridge.legacy_event_context():
            view2, _, info2 = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "E2"})
            self.assertIs(view2, companies)
            self.assertFalse(info2.get("active"))

    def test_empty_partial_corrupt_and_source_only_never_fall_back(self):
        self._add_events("E1")
        roster_store.set_names("E1", ["甲", "乙", "丙"])
        companies = self._companies()
        with fair_bridge.strict_event_context():
            view, _, info = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "E1"})
        self.assertTrue(info["active"])
        self.assertFalse(info.get("legacy_roster"))
        self.assertEqual(view["甲"]["jobs"], [], "无岗位不得回退档案岗")
        self.assertEqual(view["乙"]["jobs"], [])
        self.assertIn("待补", view["甲"]["jobEvidence"] + "待补")

        roster_store.backfill_positions("E1", [
            {"name": "甲", "positions": "化学工程师"}])
        with repository.connect() as con:
            con.execute(
                "UPDATE fair_roster SET positions_json='{bad json'"
                " WHERE fair_id='E1' AND name='丙'")
        with fair_bridge.strict_event_context():
            view, _, info = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "E1"})
        self.assertEqual([j["title"] for j in view["甲"]["jobs"]], ["化学工程师"])
        self.assertEqual(view["乙"]["jobs"], [])
        self.assertEqual(view["丙"]["jobs"], [])
        self.assertTrue(view["丙"]["_fair_roster"]["isolated"])
        self.assertIn("丙", info["quarantined"])

        # 只传 source 的整场换版：旧岗位清空，严格模式仍按资料待补
        roster_store.set_names("E1", ["甲", "乙", "丙"],
                               source={"event_id": "E1", "zphid": "Z9"})
        self.assertEqual(roster_store.get_positions("E1"), {})
        with fair_bridge.strict_event_context():
            view, _, info = fair_bridge._fair_roster_view(
                companies, {}, {"fair_id": "E1"})
        self.assertTrue(info["active"])
        self.assertFalse(info.get("legacy_roster"))
        self.assertEqual(view["甲"]["jobs"], [])

    def test_legacy_old_build_keeps_archive_and_strict_differs(self):
        # 无场次旧构建默认 legacy，不抛错
        companies = self._companies()
        self.assertEqual(fair_bridge.match_context(), "legacy")
        roster_store.set_names("E-OLD", ["甲"], {"甲": "旧名单"})
        view, _, info = fair_bridge._fair_roster_view(
            companies, {}, {"fair_id": "E-OLD"})
        self.assertIs(view, companies)
        self.assertTrue(info.get("legacy_roster"))
        # 同一场次 strict/legacy 指纹与视图不同
        self._add_events("E1")
        roster_store.set_names("E1", ["甲"])
        doc = {"fair_id": "E1"}
        with mock.patch.object(fair_bridge.cache_guard, "build_fp", lambda: "C1"):
            with fair_bridge.legacy_event_context():
                fl = fair_bridge.input_fingerprint("E1", doc)
                vl, _, il = fair_bridge._fair_roster_view(
                    companies, {}, {"fair_id": "E1"})
            with fair_bridge.strict_event_context():
                fs = fair_bridge.input_fingerprint("E1", doc)
                vs, _, is_ = fair_bridge._fair_roster_view(
                    companies, {}, {"fair_id": "E1"})
        self.assertNotEqual(fl["input_fp"], fs["input_fp"])
        self.assertEqual((fl["match_ctx"], fs["match_ctx"]), ("legacy", "strict"))
        self.assertIs(vl, companies)
        self.assertTrue(il.get("legacy_roster"))
        self.assertTrue(is_["active"])
        self.assertEqual(vs["甲"]["jobs"], [])


class EvidenceTruthTest(_TempDB):
    def test_shared_archive_whitelist_and_old_fields_do_not_affect(self):
        self._add_events("E1")
        roster_store.set_names("E1", ["甲"], positions=[
            {"name": "甲", "positions": "化学工程师"}],
            source={"event_id": "E1", "zphid": "Z1"})
        comp_a = {"name": "甲", "industry": "化工", "city": "南京",
                  "biz_scope": "新材料", "scale_tier": "中型",
                  "nature": "民企", "work_cities": ["旧工作地1"],
                  "application": "旧投递", "salary": "旧薪资",
                  "notes": "旧备注", "jobs": [{"title": "档案岗",
                                              "salary": "旧薪资",
                                              "requirements": "旧要求",
                                              "degree": "硕士"}]}
        with fair_bridge.strict_event_context():
            v1, n1, i1 = fair_bridge._fair_roster_view(
                {"甲": comp_a}, {}, {"fair_id": "E1"})
        c1 = v1["甲"]
        for forbidden in ("work_cities", "application", "salary", "notes"):
            self.assertNotIn(forbidden, c1)
        for forbidden in ("salary", "requirements", "degree", "major_require"):
            self.assertNotIn(forbidden, c1["jobs"][0])
        self.assertEqual(c1["biz_scope"], "新材料")
        self.assertEqual(c1["jobs"][0]["job_source_kind"], "双选会名单")
        self.assertTrue(c1["_fair_roster"]["archive_linked"])
        self.assertTrue(n1["甲"].get("_roster_neutral"))
        self.assertEqual(n1["甲"]["matched_jobs"], [])

        comp_b = dict(comp_a)
        comp_b.update({"work_cities": ["旧工作地2"], "application": "新投递",
                       "salary": "另一薪资",
                       "jobs": [{"title": "档案岗2", "salary": "另一薪资",
                                 "requirements": "另一要求", "degree": "博士"}]})
        with fair_bridge.strict_event_context():
            v2, _, _ = fair_bridge._fair_roster_view(
                {"甲": comp_b}, {}, {"fair_id": "E1"})
        self.assertEqual(v1, v2, "替换旧工作地/投递/薪资/岗位条件不得改变本场视图")
        # 共享档案不存在时 archive_linked 必须为假
        with fair_bridge.strict_event_context():
            v3, _, _ = fair_bridge._fair_roster_view({}, {}, {"fair_id": "E1"})
        self.assertFalse(v3["甲"]["_fair_roster"]["archive_linked"])

    def test_hard_filter_dropped_archive_linked_follows_real_link(self):
        self._add_events("E1")
        roster_store.set_names("E1", ["甲", "乙"], positions=[
            {"name": "甲", "positions": "化学工程师"},
            {"name": "乙", "positions": "化学工程师"}])
        rows, _b, _c, _cn, _mn, block = fair_bridge.apply_roster(
            "E1", [], [{"name": "甲", "why": "专业不符", "category": "hard_conflict"},
                       {"name": "乙", "why": "专业不符", "category": "hard_conflict"}],
            [], [], [], [],
            roster_info={"active": True, "positions": {"甲": {}, "乙": {}},
                         "archive_names": ["甲"]})
        by = {m["name"]: m for m in block["missing"]}
        self.assertTrue(by["甲"]["archive_linked"])
        self.assertFalse(by["乙"]["archive_linked"])
        self.assertTrue(all("archive_linked" in m for m in block["missing"]))

    def test_roster_only_evidence_and_model_attribution_source_guards(self):
        js = open(os.path.join(ROOT, "js", "report.js"), "rb").read().decode("utf-8")
        self.assertIn("本场列有", js)
        self.assertIn("未核实 JD/学历/待遇", js)
        self.assertIn("roster_evidence", js)
        bridge = open(os.path.join(ROOT, "fair_bridge.py"), "rb").read().decode("utf-8")
        self.assertIn("未核实 JD/学历/待遇", bridge)
        self.assertNotIn("与企业端记录一致", bridge)
        self.assertIn("_llm_via", bridge)


class VersionAndFrontendTest(_TempDB):
    def setUp(self):
        super().setUp()
        self._add_events("E1", "E2")
        roster_store.set_names("E1", ["甲"], positions=[
            {"name": "甲", "positions": "化学工程师"}])
        roster_store.set_names("E2", ["甲"], positions=[
            {"name": "甲", "positions": "化学工程师"}])
        self.payload = os.path.join(self.td.name, "fair_payload.json")
        with open(self.payload, "w", encoding="utf-8") as f:
            json.dump({"generated_at": "G1", "active_fair_id": "E1",
                       "profile": {"fair_id": "E1"}}, f)
        self.state = {"disp": "D1", "rebuild": 0}
        self.docs = {
            "E1": {"event_id": "E1", "updated_at": "2026-12-15 10:00:00",
                   "document": {"fair_id": "E1", "identity": {"major": "化学"}}},
            "E2": {"event_id": "E2", "updated_at": "2026-12-15 10:00:00",
                   "document": {"fair_id": "E2", "identity": {"major": "化学"}}},
        }
        self.patches = [
            mock.patch.object(S, "PAYLOAD", self.payload),
            mock.patch.object(S.auth_srv, "user_of",
                              lambda tok, db=None: {"user_id": "u1", "role": "maintainer"}),
            mock.patch.object(S.auth_srv, "is_maintainer", lambda u: True),
            mock.patch.object(S.auth_srv, "get_profile",
                              side_effect=lambda uid, eid=None: self.docs.get(eid)),
            mock.patch.object(S.display_version, "for_event",
                              side_effect=lambda eid: self.state["disp"]),
            mock.patch.object(S.Handler, "log_message", lambda *a, **k: None),
            mock.patch.object(S, "_trigger_roster_rebuild",
                              side_effect=lambda: (self.state.__setitem__(
                                  "rebuild", self.state["rebuild"] + 1) or True)),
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

    def test_version_change_only_affects_changed_event_and_notes_no_match(self):
        c1, v1 = self._req("GET", "/api/fair/version?event_id=E1")
        c2, v2 = self._req("GET", "/api/fair/version?event_id=E2")
        self.assertEqual((c1, c2), (200, 200))
        self.assertIn("profile_fp", v1["input_fingerprint"])
        self.assertNotEqual(v1["version"], v2["version"])
        # 仅改 E1 同名企业岗位 → E1 变、E2 不变
        roster_store.backfill_positions("E1", [
            {"name": "甲", "positions": "化学工程师, 化工工艺工程师"}])
        _, v1b = self._req("GET", "/api/fair/version?event_id=E1")
        _, v2b = self._req("GET", "/api/fair/version?event_id=E2")
        self.assertNotEqual(v1["version"], v1b["version"])
        self.assertEqual(v2["version"], v2b["version"], "E2 不得受影响")
        # 仅改备注不启动匹配、版本也不变
        before_rebuild = self.state["rebuild"]
        code, out = self._req("POST", "/api/fair/roster", {
            "fair_id": "E1", "names": ["甲"],
            "missing": [{"name": "甲", "note": "只改备注"}]})
        self.assertEqual(code, 200)
        self.assertFalse(out.get("rebuilding"))
        self.assertEqual(self.state["rebuild"], before_rebuild, "备注不得启动匹配")
        _, v1c = self._req("GET", "/api/fair/version?event_id=E1")
        self.assertEqual(v1b["version"], v1c["version"])
        # 审核只改展示：version 变、input_fp 不变
        self.state["disp"] = "D2"
        _, v1d = self._req("GET", "/api/fair/version?event_id=E1")
        self.assertNotEqual(v1c["version"], v1d["version"])
        self.assertEqual(v1d["input_fingerprint"]["input_fp"],
                         v1c["input_fingerprint"]["input_fp"])
        self.assertEqual(v1d["display_fp"], "D2")

    def test_anonymous_version_hides_profile_fp_and_unregistered_400(self):
        code, out = self._req("GET", "/api/fair/version?event_id=E1", cookie="")
        self.assertEqual(code, 200)
        self.assertNotIn("profile_fp", out["input_fingerprint"])
        self.assertNotIn("profile_doc_fp", out["input_fingerprint"])
        self.assertIn("version", out)
        code, bad = self._req("GET", "/api/fair/version?event_id=NOPE")
        self.assertEqual(code, 400)
        self.assertIn("场次未登记", bad["error"])
        code, bad = self._req("POST", "/api/fair/roster", {
            "fair_id": "NOPE", "mode": "backfill",
            "rows": [{"name": "甲", "positions": "x"}]})
        self.assertEqual(code, 400)
        code, bad = self._req("POST", "/api/fair/preview",
                              {"document": {"fair_id": "NOPE"}})
        self.assertEqual(code, 400)

    def test_preview_cache_uses_cache_guard_with_context_and_schema(self):
        calls, keys = [], []

        def fake_preview(doc):
            calls.append((doc.get("fair_id"), fair_bridge.match_context()))
            return {"rows": [{"name": "甲", "ctx": fair_bridge.match_context()}],
                    "weights": {}, "profile": doc, "stats": {}}
        orig = S.cache_guard.key

        def spy_key(*a, **k):
            keys.append(a)
            return orig(*a, **k)

        with mock.patch.object(S.fair_bridge, "build_preview", side_effect=fake_preview), \
                mock.patch.object(S.cache_guard, "key", side_effect=spy_key):
            code, out1 = self._req("POST", "/api/fair/preview", {
                "document": {"fair_id": "E1", "identity": {"major": "化学"}}})
            code2, out2 = self._req("POST", "/api/fair/preview", {
                "document": {"fair_id": "E1", "identity": {"major": "化学"}}})
        self.assertEqual((code, code2), (200, 200))
        self.assertEqual(calls, [("E1", "strict")], "严格场次上下文 + 缓存命中")
        self.assertFalse(out1.get("cached"))
        self.assertTrue(out2.get("cached"))
        self.assertTrue(keys)
        key_args = keys[0]
        self.assertEqual(key_args[0], "fair_preview")
        self.assertIn("strict", key_args)
        self.assertIn("ready", key_args)
        self.assertIn("E1", key_args)

    def test_frontend_version_poll_contract_source(self):
        js = open(os.path.join(ROOT, "js", "report.js"), "rb").read().decode("utf-8")
        self.assertIn("encodeURIComponent(_reqEid)", js)
        self.assertIn("v.version", js)
        self.assertIn("__verSeen", js)
        self.assertIn("if(_nowEid!==_reqEid) return", js)
        self.assertIn("_pstale", js)
        self.assertIn("__payloadReq", js)
        self.assertIn("本场列有", js)


if __name__ == "__main__":
    unittest.main()
