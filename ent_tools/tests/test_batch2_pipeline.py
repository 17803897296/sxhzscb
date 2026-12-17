# -*- coding: utf-8 -*-
"""第二批「名单审批 + 后台补全/匹配」隔离集成测试：不碰活库、真实网络或真实消息。"""
import contextlib
import copy
import datetime
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import auth_srv  # noqa: E402
import fair_notices  # noqa: E402
import fair_ops as OPS  # noqa: E402
import fair_pipeline as FP  # noqa: E402
import fair_server as S  # noqa: E402
import repository  # noqa: E402
import reservation_store as RS  # noqa: E402
import roster_store  # noqa: E402


def _src_rows(entries):
    rows, meta_rows = [], []
    for i, ent in enumerate(entries, 1):
        if isinstance(ent, str):
            ent = {"name": ent}
        row = {
            "name": ent.get("name"),
            "booth": ent.get("booth", ""),
            "headcount": ent.get("headcount"),
            "zws": ent.get("zws"),
            "positions": ent.get("positions", ""),
            "application": ent.get("application", ""),
            "source_row": i,
            "source": "江苏91job",
        }
        rows.append(row)
        meta_rows.append({"dwmc": row["name"], "zwh": row["booth"],
                          "zprs": row["headcount"], "zws": row["zws"],
                          "zwxx": row["positions"]})
    names = []
    seen = set()
    for r in rows:
        if r["name"] not in seen:
            seen.add(r["name"])
            names.append(r["name"])
    meta = {
        "pages": 1, "done_pages": 1, "truncated": False,
        "reported_total": len(rows), "raw_records": len(rows),
        "unique_companies": len(names), "duplicates": [],
        "duplicate_count": 0, "total_mismatch": False, "complete": True,
        "fetched_at": "2026-12-17 10:00:00",
        "source_url": "https://www.91job.org.cn/recruitment/meetingDetail?xxdm=00000&zphid=z1",
    }
    return rows, meta


class _Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "isolated.db")
        self.payload_dir = os.path.join(self.td.name, "payloads")
        os.makedirs(self.payload_dir, exist_ok=True)
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore)
        auth_srv.init()

        self.code_fp = "code-1"
        self.build_calls = 0
        self.fail_boom = True
        self.lookup_calls = []
        self.sources = {}
        self.source_meta_override = {}
        self._acc_seq = 0

        def fake_ifp(eid, doc):
            raw = json.dumps(doc or {}, sort_keys=True, ensure_ascii=False,
                             default=str)
            h = hashlib.blake2b(raw.encode("utf-8"), digest_size=8).hexdigest()
            return {
                "input_fp": "in-" + str(eid) + "-" + h[:8],
                "roster_fp": roster_store.positions_fp(eid),
                "meta_fp": roster_store.meta_fp(eid),
                "archive_fp": "archive",
                "profile_fp": "pf:" + h,
                "profile_doc_fp": "pdoc:" + h,
                "code_fp": self.code_fp,
                "match_ctx": "ctx-" + str(eid),
            }

        def fake_build(doc):
            self.build_calls += 1
            doc = doc or {}
            mode = str(doc.get("mode") or "ready")
            if mode == "boom" and self.fail_boom:
                raise RuntimeError("build boom")
            eid = str(doc.get("fair_id") or "")
            names = roster_store.get_names(eid)
            meta = roster_store.get_meta(eid) or {}
            if mode == "zero":
                rows = []
            else:
                first = names[0] if names else "甲企业"
                rows = [{
                    "name": first,
                    "booth": str((meta.get(first) or {}).get("booth") or ""),
                    "score": doc.get("score", 88),
                    "state": "hit",
                    "hits": ["开发工程师"],
                    "decision": {"state": "hit",
                                 "matched_jobs": ["开发工程师"]},
                    "biz_fit": {"fit": "yes"},
                    "note": doc.get("note") or "",
                    "generated_at": "2026-12-17",
                }]
            return {"ok": True, "rows": rows,
                    "roster": {"count": len(names), "pending": False},
                    "generated_at": "2026-12-17",
                    "code_fp": self.code_fp}

        def fake_lookup(payload):
            names = list((payload or {}).get("names") or [])
            self.lookup_calls.append(names)
            return {"ok": True, "cached": 0,
                    "companies": [{"name": n, "jobs": [{"title": "开发工程师"}],
                                   "note": "数据库命中"} for n in names],
                    "missed": []}

        self._fake_lookup = fake_lookup
        patchers = [
            mock.patch.object(S.Handler, "log_message", lambda *a, **k: None),
            mock.patch.object(S, "PAYLOAD_DIR", self.payload_dir),
            mock.patch.object(S.fair_bridge, "strict_event_context",
                              lambda: contextlib.nullcontext()),
            mock.patch.object(S.fair_bridge, "legacy_event_context",
                              lambda: contextlib.nullcontext()),
            mock.patch.object(S.fair_bridge, "input_fingerprint",
                              side_effect=fake_ifp),
            mock.patch.object(S.fair_bridge, "build_preview",
                              side_effect=fake_build),
            mock.patch.object(S.clue_inject, "inject", lambda payload: None),
            mock.patch.object(FP, "api_lookup", side_effect=fake_lookup),
            mock.patch.object(OPS, "fetch_source_roster_rows",
                              side_effect=self._fetch_rows),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()
        self.addCleanup(self._clear_gen)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.maint = self.make_user("maint", "maintainer")
        self.reviewer = self.make_user("reviewer", "reviewer")

    def _fetch_rows(self, zphid, max_pages=10, fetcher=None, fetched_at=None):
        if zphid not in self.sources:
            raise ValueError("来源名单为空（91job 暂未公布该场企业名单）。")
        val = self.sources[zphid]
        if isinstance(val, Exception):
            raise val
        rows, meta = copy.deepcopy(val)
        meta.update(self.source_meta_override.get(zphid) or {})
        if fetched_at:
            meta["fetched_at"] = fetched_at
        return rows, meta

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old

    def _clear_gen(self):
        deadline = time.time() + 5
        while time.time() < deadline:
            with S._USER_GEN_LOCK:
                if not any(st.get("busy") for st in S._USER_GEN.values()):
                    break
            time.sleep(0.02)
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()

    def _req(self, method, path, body=None, cookie=""):
        data = (json.dumps(body, ensure_ascii=False).encode("utf-8")
                if body is not None else None)
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data,
            method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
                return (resp.status, json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            return e.code, (json.loads(raw) if raw else {})

    def make_user(self, prefix, role="student"):
        self._acc_seq += 1
        acc = "%s_%d" % (prefix, self._acc_seq)
        ok, err, user = auth_srv.register(
            acc, "IsoPass123", acc, "测试大学", "测试专业")
        self.assertTrue(ok, err)
        if role != "student":
            self.assertEqual(auth_srv.set_role(acc, role), 1)
        uid = user["user_id"]
        ok, err, _u, token = auth_srv.login(acc, "IsoPass123")
        self.assertTrue(ok, err)
        return {"acc": acc, "uid": uid,
                "cookie": "%s=%s" % (auth_srv.COOKIE_NAME, token)}

    def add_event(self, name="隔离双选会", held_on="2099-12-22"):
        eid = auth_srv.add_event(name, "测试大学", held_on)
        auth_srv.add_event  # keep
        return eid

    def bind_source(self, eid, zphid, item_key=None):
        item_key = item_key or ("z:" + zphid)
        with repository.connect() as con:
            OPS._ensure(con)
            con.execute(
                "INSERT OR REPLACE INTO fair_event_links(event_id,item_key,"
                "zphid,title,url,held_on,school,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (eid, item_key, zphid, "隔离场次", "", "2099-12-22",
                 "测试大学", "2026-12-17 10:00:00", "2026-12-17 10:00:00"))

    def set_source(self, zphid, entries=None, **meta):
        rows, meta0 = _src_rows(entries or ["甲企业", "乙企业"])
        if meta:
            meta0.update(meta)
        self.sources[zphid] = (rows, meta0)
        return self.sources[zphid]

    def add_user(self, eid, mode="ready", subscribe=True):
        u = self.make_user("stu")
        if mode is not None:
            doc = {"fair_id": eid, "mode": mode}
            auth_srv.save_profile(u["uid"], eid, doc, persona="", completeness=100)
        if subscribe:
            RS.subscribe(u["uid"], eid)
        return u

    def approve(self, body, cookie=None):
        return self._req("POST", "/api/fair/roster/approve", body,
                         cookie=(cookie or self.maint["cookie"]))

    def wait(self, task_id, timeout=12):
        v = FP.wait_task(task_id, timeout=timeout)
        self.assertIsNotNone(v)
        return v

    def overview_item(self, eid):
        code, d = self._req("GET", "/api/fair/reservations",
                            cookie=self.maint["cookie"])
        self.assertEqual(code, 200, d)
        for it in d["items"]:
            if it["event_id"] == eid:
                return it
        return None


class SourceAdapterTests(unittest.TestCase):
    def test_structured_91job_fields_and_incomplete_flags(self):
        def fake(url, payload=None, referer=None, timeout=12):
            if payload["current"] == 1:
                return {"success": True, "result": {
                    "pages": 2, "total": 4, "records": [
                        {"dwmc": "甲企业", "zwh": "A01", "zprs": 3,
                         "zws": "2", "zwxx": "开发工程师；测试工程师"},
                        {"dwmc": "乙企业", "zwh": "B02", "zprs": 2,
                         "zwxx": ""}]}}
            return {"success": True, "result": {
                "pages": 2, "total": 4, "records": [
                    {"dwmc": "乙企业", "zwh": "B02", "zprs": 2,
                     "zwxx": ""},
                    {"dwmc": "丙企业", "zwh": "C03", "zprs": 1,
                     "zwxx": "运营"}]}}

        rows, meta = OPS.fetch_source_roster_rows(
            "z9", fetcher=fake, fetched_at="2026-12-17 11:00:00")
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["booth"], "A01")
        self.assertEqual(rows[0]["headcount"], 3)
        self.assertEqual(rows[0]["positions"], "开发工程师；测试工程师")
        self.assertEqual(rows[0]["application"], "")
        self.assertEqual(rows[0]["source"], "江苏91job")
        self.assertEqual(meta["pages"], 2)
        self.assertFalse(meta["truncated"])
        self.assertEqual(meta["raw_records"], 4)
        self.assertEqual(meta["reported_total"], 4)
        self.assertTrue(meta["complete"])
        self.assertEqual(meta["fetched_at"], "2026-12-17 11:00:00")
        self.assertEqual(meta["duplicates"], [{"name": "乙企业", "rows": 2}])
        names, m2 = OPS.fetch_source_roster_names("z9", fetcher=fake)
        self.assertEqual(names, ["甲企业", "乙企业", "丙企业"])
        self.assertEqual(m2["pages"], 2)

        rows1, meta1 = OPS.fetch_source_roster_rows("z9", max_pages=1, fetcher=fake)
        self.assertTrue(meta1["truncated"])
        self.assertFalse(meta1["complete"])
        self.assertEqual(len(rows1), 2)

        rows_t, meta_t = OPS.fetch_source_roster_rows(
            "z9", fetcher=lambda *a, **k: {
                "success": True, "result": {
                    "pages": 1, "total": 9,
                    "records": [{"dwmc": "甲企业", "zwxx": "岗"}]}})
        self.assertTrue(meta_t["total_mismatch"])
        self.assertFalse(meta_t["complete"])

        for bad in (
            lambda *a, **k: {"success": True, "result": {"pages": 1, "records": []}},
            lambda *a, **k: {"success": False, "message": "busy"},
        ):
            with self.assertRaises(ValueError):
                OPS.fetch_source_roster_rows("z9", fetcher=bad)
        with self.assertRaises(ValueError):
            OPS.fetch_source_roster_rows("", fetcher=fake)

    def test_ops_ignores_deadline_as_final_and_accepted_announcement_final(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        db = os.path.join(td.name, "ops.db")
        old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = db
        repository._live_ready = True
        auth_srv.DB = db
        self.addCleanup(self._restore_ops, old)
        auth_srv.init()
        t0 = datetime.datetime(2026, 12, 16, 1, 0)
        base = OPS.apply_results(
            {"items": [{"kind": "event", "key": "z:base", "zphid": "base",
                        "title": "空白", "url": "", "meta": "", "date": "2099-01-01",
                        "roster_state": "rolling", "roster_count": 0}],
             "scanned": 1, "errors": []}, now=t0)
        self.assertTrue(base["ok"])
        got = OPS.apply_results(
            {"items": [
                {"kind": "event", "key": "z:dl", "zphid": "dl",
                 "title": "截止有人场", "url": "", "meta": "",
                 "date": "2099-12-22", "roster_state": "final",
                 "final_basis": "deadline", "roster_count": 20,
                 "deadline_passed": True},
                {"kind": "event", "key": "z:an", "zphid": "an",
                 "title": "公告名单场", "url": "", "meta": "",
                 "date": "2099-12-23", "roster_state": "final",
                 "final_basis": "announcement_list", "roster_count": 30},
            ], "scanned": 2, "errors": []}, now=t0)
        tasks = got["tasks_created"]
        roster_tasks = [t for t in tasks if t["kind"] == "roster_final"]
        self.assertEqual(len(roster_tasks), 1)
        self.assertEqual(roster_tasks[0]["event_ref"], "z:an")
        self.assertFalse([t for t in tasks if t["kind"] == "roster_final"
                          and "截止有人场" in t["title"]])
        ov = OPS.get_overview()
        snaps = {s["zphid"]: s for s in ov["events"]}
        self.assertEqual(snaps["dl"]["roster_state"], "closed")
        self.assertEqual(snaps["dl"]["final_basis"], "")
        self.assertEqual(snaps["an"]["roster_state"], "final")
        self.assertEqual(snaps["an"]["final_basis"], "announcement_list")

    def _restore_ops(self, old):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = old


class PipelineDraftApprovalTests(_Base):
    def test_draft_dedupe_approval_writes_event_jobs_and_rejects_source_version_change(self):
        eid = self.add_event("草稿审批场")
        self.bind_source(eid, "z1")
        self.set_source("z1", [
            {"name": "甲企业", "booth": "A01", "headcount": 3,
             "positions": "开发工程师；测试工程师", "application": "现场投递"},
            {"name": "乙企业", "booth": "B02", "headcount": 2,
             "positions": ""},
        ])
        code, d1 = self._req("POST", "/api/fair/roster/draft",
                             {"event_id": eid}, cookie=self.maint["cookie"])
        self.assertEqual(code, 200, d1)
        code, d2 = self._req("POST", "/api/fair/roster/draft",
                             {"event_id": eid}, cookie=self.maint["cookie"])
        self.assertEqual(code, 200, d2)
        self.assertEqual(d1["draft_id"], d2["draft_id"])
        pv = d1["preview"]
        self.assertEqual(pv["count"], 2)
        self.assertTrue(pv["complete"])
        self.assertFalse(pv["truncated"])
        self.assertEqual(pv["added"], ["甲企业", "乙企业"])
        self.assertEqual(pv["source"], "江苏91job")
        self.assertTrue(pv["fetched_at"])
        self.assertFalse(pv["needs_confirm"])
        code, _d = self._req("POST", "/api/fair/roster/draft",
                             {"event_id": eid}, cookie=self.reviewer["cookie"])
        self.assertEqual(code, 403)

        # 来源内容变化：旧 pending 草稿立即失效
        self.set_source("z1", [
            {"name": "甲企业", "booth": "A09", "headcount": 3,
             "positions": "开发工程师", "application": "现场投递"},
            {"name": "乙企业", "booth": "B02", "headcount": 2,
             "positions": ""},
        ])
        code, d3 = self._req("POST", "/api/fair/roster/draft",
                             {"event_id": eid}, cookie=self.maint["cookie"])
        self.assertEqual(code, 200, d3)
        self.assertNotEqual(d3["draft_id"], d1["draft_id"])
        self.assertEqual(FP.get_draft(d1["draft_id"])["status"], "invalid")
        code, conflict = self.approve({"draft_id": d1["draft_id"]})
        self.assertEqual(code, 409, conflict)
        self.assertEqual(conflict["code"], "draft_invalid")
        self.assertEqual(roster_store.get_names(eid), [])

        # 名单版本被改版：草稿审批必须版本冲突，不覆盖旧可用名单
        roster_store.set_names(eid, ["已有企业"], {}, {})
        code, conflict = self.approve({"draft_id": d3["draft_id"]})
        self.assertEqual(code, 409, conflict)
        self.assertEqual(conflict["code"], "roster_changed")
        self.assertEqual(roster_store.get_names(eid), ["已有企业"])
        self.assertEqual(FP.list_tasks(eid), [])
        roster_store.set_names(eid, [], {}, {})

        # 重新核对后一次审批：写入本场岗位原文、展位、人数，相同内容重复点击同一任务
        code, d4 = self._req("POST", "/api/fair/roster/draft",
                             {"event_id": eid}, cookie=self.maint["cookie"])
        self.assertEqual(code, 200, d4)
        code, ap1 = self.approve({"draft_id": d4["draft_id"]})
        self.assertEqual(code, 200, ap1)
        self.assertFalse(ap1["duplicate"])
        self.assertEqual(ap1["job_mode"], "event_jobs")
        self.assertEqual(roster_store.get_names(eid), ["甲企业", "乙企业"])
        meta = roster_store.get_meta(eid)
        self.assertEqual(meta["甲企业"]["booth"], "A09")
        self.assertEqual(meta["甲企业"]["headcount"], 3)
        self.assertEqual(meta["甲企业"]["application"], "现场投递")
        recs = roster_store.get_positions(eid)
        self.assertEqual(recs["甲企业"]["source"]["origin"], "event_jobs")
        self.assertEqual(recs["甲企业"]["source"]["zphid"], "z1")
        self.assertEqual(recs["甲企业"]["source"]["fetched_at"], "2026-12-17 10:00:00")
        self.assertEqual(len(recs["甲企业"]["jobs"]), 1)
        self.assertEqual(recs["乙企业"]["jobs"], [])
        self.assertEqual(roster_store.job_mode(eid), "event_jobs")
        tid = ap1["task_id"]
        v = self.wait(tid)
        self.assertEqual(v["status"], "done")

        # 相同输入再点“通过并开始匹配”：返回同一任务，不重复创建
        code, ap2 = self.approve({"event_id": eid})
        self.assertEqual(code, 200, ap2)
        self.assertTrue(ap2["duplicate"])
        self.assertEqual(ap2["task_id"], tid)
        self.assertEqual(len(FP.list_tasks(eid)), 1)
        code, pipe = self._req(
            "GET", "/api/fair/pipeline?event_id=" + eid,
            cookie=self.maint["cookie"])
        self.assertEqual(code, 200, pipe)
        self.assertEqual(pipe["latest"]["id"], tid)
        self.assertTrue(pipe["latest"]["completed"])
        self.assertEqual(pipe["latest"]["result_state"], "incomplete")
        self.assertFalse(pipe["latest"]["notify_ready"])

    def test_approval_anomalies_confirm_blocking_and_manual_source(self):
        eid = self.add_event("异常核对场")
        self.bind_source(eid, "z2")
        roster_store.set_names(eid, ["甲企业", "乙企业", "丙企业"], {}, {})
        self.set_source("z2", [
            {"name": "甲企业", "booth": "A01", "positions": "开发"},
            {"name": "甲企业", "booth": "A02", "positions": "测试"},
            {"name": "丁企业", "booth": "D01", "positions": "运营"},
        ])
        code, j = self.approve({"event_id": eid})
        self.assertEqual(code, 409, j)
        self.assertEqual(j["code"], "confirm_required")
        self.assertTrue(j["confirm_reasons"])
        self.assertEqual(j["preview"]["count"], 2)
        self.assertIn("乙企业", j["preview"]["removed"])
        self.assertEqual(roster_store.get_names(eid), ["甲企业", "乙企业", "丙企业"])
        self.assertEqual(FP.list_tasks(eid), [])

        code, ok = self.approve({"event_id": eid, "confirm_anomalies": True})
        self.assertEqual(code, 200, ok)
        self.assertTrue(ok["ok"])
        self.assertEqual(roster_store.get_names(eid), ["甲企业", "丁企业"])
        v = self.wait(ok["task_id"])
        self.assertIn(v["status"], ("done", "failed", "superseded"))

        # 来源缺页/合计不符：阻断审批，保留上一个可用结果
        eid2 = self.add_event("缺页阻断场")
        self.bind_source(eid2, "z3")
        roster_store.set_names(eid2, ["旧企业"], {}, {})
        self.set_source("z3", ["新甲", "新乙"], truncated=True,
                        complete=False, pages=2, done_pages=1)
        code, block = self.approve({"event_id": eid2})
        self.assertEqual(code, 409, block)
        self.assertEqual(block["code"], "source_incomplete")
        self.assertEqual(roster_store.get_names(eid2), ["旧企业"])
        self.assertEqual(FP.list_tasks(eid2), [])

        # 未绑定来源的场次：只提示人工补充，不自动抓取/不猜场次
        eid3 = self.add_event("无来源场")
        self.set_source("z9", ["甲企业"])
        code, manual = self.approve({"event_id": eid3, "zphid": "z9"})
        self.assertEqual(code, 400, manual)
        self.assertEqual(manual["code"], "source_mismatch")
        code, manual2 = self.approve({"event_id": eid3})
        self.assertEqual(code, 400, manual2)
        self.assertEqual(manual2["code"], "manual_required")

    def test_source_binding_rejects_wrong_event_and_ambiguous(self):
        ea = self.add_event("甲场")
        eb = self.add_event("乙场")
        ec = self.add_event("丙场")
        self.bind_source(ea, "z5")
        self.set_source("z5", ["甲场企业"])
        # z5 绑定甲场，拿它给乙场审批：拒绝错场
        code, bad = self.approve({"event_id": eb, "zphid": "z5"})
        self.assertEqual(code, 400, bad)
        self.assertEqual(bad["code"], "source_mismatch")
        self.assertEqual(roster_store.get_names(eb), [])
        # 同一来源编号出现在两个已登记场次 → 无法安全确定归属
        self.bind_source(ec, "z5", item_key="z:z5:ec")
        code, amb = self.approve({"event_id": ea})
        self.assertEqual(code, 400, amb)
        self.assertEqual(amb["code"], "source_ambiguous")
        self.assertEqual(roster_store.get_names(ea), [])
        # 待办归属场次与目标场次不一致也拒绝
        self.bind_source(ea, "z6")
        self.set_source("z6", ["甲场企业"])
        with repository.connect() as con:
            OPS._ensure(con)
            cur = con.execute(
                "INSERT INTO fair_ops_tasks(dedupe_key,kind,status,title,"
                "detail,event_ref,payload_json,created_at,updated_at)"
                " VALUES('roster_final:test:z6','roster_final','open',"
                "'名单已定稿：甲场','','z:z6',?, '2026-12-17 10:00:00',"
                "'2026-12-17 10:00:00')",
                (json.dumps({"item_key": "z:z6", "zphid": "z6",
                             "event_id": ea, "title": "甲场",
                             "date": "2099-12-22"}, ensure_ascii=False),))
            tid_task = cur.lastrowid
        code, mismatch = self.approve({"task_id": tid_task, "event_id": eb})
        self.assertEqual(code, 400, mismatch)
        self.assertEqual(mismatch["code"], "source_mismatch")


class PipelineTaskTests(_Base):
    def _make_event(self, name, zphid, entries, users):
        eid = self.add_event(name)
        self.bind_source(eid, zphid)
        self.set_source(zphid, entries)
        for u in users:
            if isinstance(u, dict) and "uid" in u:
                RS.subscribe(u["uid"], eid)
            else:
                self.add_user(eid)
        return eid

    def test_enrich_categories_user_verification_and_retry(self):
        eid = self.add_event("补全分类场")
        self.bind_source(eid, "z7")
        self.set_source("z7", [
            {"name": "甲企业", "booth": "A01", "positions": "开发工程师"},
            {"name": "乙企业", "booth": "A02", "positions": ""},
            {"name": "丙企业", "booth": "A03", "positions": "测试"},
            {"name": "丁企业", "booth": "A04", "positions": ""},
        ])

        def lookup(payload):
            self.lookup_calls.append(payload)
            return {"ok": True, "cached": 0,
                    "companies": [{"name": "甲企业",
                                   "jobs": [{"title": "开发工程师"}],
                                   "note": "数据库命中"}],
                    "missed": [
                        {"name": "乙企业", "jobs": [], "note": "未检索到企业"},
                        {"name": "丙企业", "jobs": [], "note": "request timed out"},
                        {"name": "丁企业", "jobs": [],
                         "note": "库内已收录，未查到岗位"},
                    ]}
        with mock.patch.object(FP, "api_lookup", side_effect=lookup):
            ready_u = [self.add_user(eid, "ready") for _ in range(3)]
            zero_u = self.add_user(eid, "zero")
            boom_u = self.add_user(eid, "boom")
            self.add_user(eid, None)
            self.add_user(eid, None)
            code, ap = self.approve({"event_id": eid})
            self.assertEqual(code, 200, ap)
            tid = ap["task_id"]
            v = self.wait(tid)
        self.assertEqual(v["status"], "failed", v)
        self.assertEqual(v["result_state"], "failed")
        self.assertFalse(v["notify_ready"])
        self.assertEqual(v["counts"]["ready"], 3)
        self.assertEqual(v["counts"]["zero_hit"], 1)
        self.assertEqual(v["counts"]["profile_missing"], 2)
        self.assertEqual(v["counts"]["failed"], 1)
        st = v["stats"]
        self.assertEqual(self.lookup_calls[0]["names"],
                         ["甲企业", "乙企业", "丙企业", "丁企业"])
        self.assertEqual(st["enrich_hit"], 1)
        self.assertEqual(st["enrich_missed"], 1)
        self.assertEqual(st["enrich_network_failed"], 1)
        self.assertEqual(st["enrich_data_insufficient"], 1,
                         "库内零岗企业必须为资料不足，不能计作补全成功")
        self.assertEqual(st["event_jobs_present"], 2)
        self.assertEqual(st["event_jobs_missing"], 2)
        items = {x["name"]: x for x in v["enrich"]["items"]}
        self.assertEqual(items["丁企业"]["status"], "data_insufficient")
        self.assertEqual(items["丁企业"]["jobs_count"], 0)
        # 失败者不是成功：逐人错误可定位
        failed_u = [u for u in v["users"] if u["status"] == "failed"]
        self.assertEqual([u["user_id"] for u in failed_u], [boom_u["uid"]])
        self.assertIn("boom", failed_u[0]["error"])
        # 完成前不发个人匹配通知
        code, msgs = self._req("GET", "/api/fair/messages?event_id=" + eid,
                               cookie=ready_u[0]["cookie"])
        self.assertEqual(code, 200, msgs)
        self.assertFalse([m for m in msgs["items"]
                          if str(m.get("kind") or "").startswith("match_ready")])

        # 修复构建失败后重试同一任务：只重置失败者，成功后任务真正完成
        self.fail_boom = False
        v2 = FP.retry_task(tid)
        self.assertEqual(v2["id"], tid)
        self.assertIn(v2["status"], ("queued", "running", "done"))
        v3 = self.wait(tid)
        self.assertEqual(v3["status"], "done", v3)
        self.assertEqual(v3["result_state"], "ready")
        self.assertTrue(v3["notify_ready"])
        self.assertEqual(v3["counts"]["failed"], 0)
        self.assertEqual(v3["counts"]["ready"], 4)
        self.assertEqual(v3["id"], tid)
        # 重复重试已完成且无失败 → 同一任务幂等，不再排队
        again = FP.retry_task(tid)
        self.assertEqual(again["status"], "done")
        # 只有可发者收到通知：2 缺画像者不在发送范围
        item = self.overview_item(eid)
        self.assertEqual(item["sendable_count"], 5)
        self.assertEqual(item["profile_missing_count"], 2)
        code, sent = self._req(
            "POST", "/api/fair/reservations/notify",
            {"event_id": eid, "snapshot": item["snapshot"]},
            cookie=self.maint["cookie"])
        self.assertEqual(code, 200, sent)
        self.assertEqual(sent["notified"], 5)
        item2 = self.overview_item(eid)
        self.assertEqual(item2["sendable_count"], 0)
        self.assertEqual(item2["pending_count"], 2)
        for u in ready_u + [zero_u]:
            code, msgs = self._req("GET", "/api/fair/messages?event_id=" + eid,
                                   cookie=u["cookie"])
            ready = [m for m in msgs["items"]
                     if str(m.get("kind") or "").startswith("match_ready")]
            self.assertEqual(len(ready), 1, u["acc"])

    def test_late_reservation_and_profile_saved_use_same_task_entry(self):
        eid = self.add_event("同一入口场")
        self.bind_source(eid, "z8")
        self.set_source("z8", ["甲企业", "乙企业"])
        u1 = self.add_user(eid, "ready")
        u2 = self.add_user(eid, None)          # 先预约、缺画像
        code, ap = self.approve({"event_id": eid})
        self.assertEqual(code, 200, ap)
        tid = ap["task_id"]
        v = self.wait(tid)
        self.assertEqual(v["status"], "done", v)
        self.assertEqual(v["counts"]["ready"], 1)
        self.assertEqual(v["counts"]["profile_missing"], 1)
        self.assertFalse(v["notify_ready"] is False)
        # u2 补画像 → 走同一任务入口，只补它，不重做 u1
        before_builds = self.build_calls
        code, out = self._req(
            "POST", "/api/fair/profile",
            {"event_id": eid, "document": {"fair_id": eid, "mode": "ready"}},
            cookie=u2["cookie"])
        self.assertEqual(code, 200, out)
        deadline = time.time() + 10
        while time.time() < deadline:
            v = FP.task_view(tid)
            if v["status"] == "done" and v["counts"]["ready"] == 2:
                break
            time.sleep(0.03)
        self.assertEqual(v["id"], tid)
        self.assertEqual(v["counts"]["ready"], 2)
        self.assertEqual(v["counts"]["profile_missing"], 0)
        self.assertGreaterEqual(self.build_calls - before_builds, 1)

        # 晚预约者（已有画像）→ 同一任务入口单独处理
        u3 = self.make_user("late")
        auth_srv.save_profile(u3["uid"], eid,
                              {"fair_id": eid, "mode": "ready"},
                              persona="", completeness=100)
        code, sub = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": eid, "action": "subscribe"}, cookie=u3["cookie"])
        self.assertEqual(code, 200, sub)
        deadline = time.time() + 10
        while time.time() < deadline:
            v = FP.task_view(tid)
            if v["status"] == "done" and v["counts"]["ready"] == 3:
                break
            time.sleep(0.03)
        self.assertEqual(v["id"], tid)
        self.assertEqual(v["counts"]["ready"], 3)
        self.assertEqual(len(FP.list_tasks(eid)), 1)
        # 预约取消后该用户不构成有效发送对象
        RS.unsubscribe(u1["uid"], eid)
        item = self.overview_item(eid)
        self.assertEqual(item["count"], 2)
        self.assertEqual(item["sendable_count"], 2)

    def test_concurrency_restart_resume_and_stale_version(self):
        # 跨场并发：两个场次同时阻塞在补全，应同时在跑（2 workers）
        eid_a = self.add_event("并发甲场")
        eid_b = self.add_event("并发乙场")
        self.bind_source(eid_a, "za")
        self.bind_source(eid_b, "zb")
        self.set_source("za", ["甲场企业"])
        self.set_source("zb", ["乙场企业"])
        active = {"n": 0, "max": 0}
        guard = threading.Lock()
        both = threading.Barrier(2, timeout=5)

        def slow_lookup(payload):
            names = payload.get("names") or []
            if "甲场企业" in names or "乙场企业" in names:
                with guard:
                    active["n"] += 1
                    active["max"] = max(active["max"], active["n"])
                try:
                    both.wait()
                    time.sleep(0.15)
                except threading.BrokenBarrierError:
                    pass
                finally:
                    with guard:
                        active["n"] -= 1
            return {"ok": True, "cached": 0,
                    "companies": [{"name": n, "jobs": [{"title": "岗位"}],
                                   "note": "数据库命中"} for n in names],
                    "missed": []}
        with mock.patch.object(FP, "api_lookup", side_effect=slow_lookup):
            code, ap_a = self.approve({"event_id": eid_a})
            code2, ap_b = self.approve({"event_id": eid_b})
            self.assertEqual((code, code2), (200, 200))
            va = self.wait(ap_a["task_id"])
            vb = self.wait(ap_b["task_id"])
        self.assertEqual(va["status"], "done", va)
        self.assertEqual(vb["status"], "done", vb)
        self.assertGreaterEqual(active["max"], 2, "不同场次应可并发")
        self.assertEqual(va["result_state"], "incomplete")  # 无预约者→未完成通知

        # 旧版保护：任务运行中来源/名单改版并重新审批 → 旧任务 superseded，不覆盖新版
        eid = self.add_event("改版场")
        self.bind_source(eid, "zc")
        self.set_source("zc", ["旧甲"])
        entered = threading.Event()
        release = threading.Event()

        def block_lookup(payload):
            entered.set()
            release.wait(5)
            return {"ok": True, "cached": 0,
                    "companies": [{"name": n, "jobs": [{"title": "岗位"}],
                                   "note": "数据库命中"} for n in payload.get("names") or []],
                    "missed": []}
        self.add_user(eid, "ready")
        with mock.patch.object(FP, "api_lookup", side_effect=block_lookup):
            code, ap1 = self.approve({"event_id": eid})
            self.assertEqual(code, 200, ap1)
            self.assertTrue(entered.wait(3))
            self.set_source("zc", ["旧甲", "新乙"])
            code, ap2 = self.approve({"event_id": eid})
            self.assertEqual(code, 200, ap2)
            self.assertNotEqual(ap2["task_id"], ap1["task_id"])
            release.set()
            v_old = self.wait(ap1["task_id"])
            v_new = self.wait(ap2["task_id"])
        self.assertEqual(v_old["status"], "superseded", v_old)
        self.assertEqual(v_old["result_state"], "superseded")
        self.assertFalse(v_old["completed"])
        self.assertEqual(v_new["status"], "done", v_new)
        self.assertEqual(v_new["result_state"], "ready")
        self.assertTrue(v_new["is_current"])
        self.assertEqual(roster_store.get_names(eid), ["旧甲", "新乙"])
        # 重试旧任务：版本冲突，要求重新审批
        with self.assertRaises(FP.Conflict) as cm:
            FP.retry_task(ap1["task_id"])
        self.assertEqual(cm.exception.code, "roster_changed")

        # 重启续跑：留下 running 任务与 matching 用户，resume_all 后继续完成
        eid_r = self.add_event("续跑场")
        self.bind_source(eid_r, "zr")
        self.set_source("zr", ["续跑企业"])
        roster_store.set_names(
            eid_r, ["续跑企业"], {}, {"续跑企业": {"booth": "A01"}},
            positions=[{"name": "续跑企业", "booth": "A01", "positions": "开发"}],
            source={"event_id": eid_r, "fair_id": eid_r, "zphid": "zr",
                    "origin": "event_jobs", "source": "江苏91job"})
        u = self.add_user(eid_r, "ready")
        ver = FP.roster_version(eid_r)
        now_s = FP._now()
        with repository.connect() as con:
            FP._ensure(con)
            cur = con.execute(
                "INSERT INTO fair_pipeline_tasks(dedupe_key,event_id,"
                "event_version,draft_id,status,stage,progress_json,stats_json,"
                "error,retry_count,created_at,started_at,updated_at)"
                " VALUES(?,?,?,0,'running','matching',?,'{\"enrich_completed\":true,"
                "\"enrich_retry\":false}','',0,?,?,?)",
                ("ev:%s:%s" % (eid_r, ver), eid_r, ver,
                 json.dumps({"stage": "matching"}), now_s, now_s, now_s))
            tid_r = cur.lastrowid
            con.execute(
                "INSERT INTO fair_pipeline_users(task_id,event_id,event_version,"
                "user_id,status,error,error_kind,result_fp,result_status,"
                "retry_count,updated_at) VALUES(?,?,?,?,'matching','','','','',0,?)",
                (tid_r, eid_r, ver, u["uid"], now_s))
        ids = FP.resume_all()
        self.assertIn(tid_r, ids)
        v_r = self.wait(tid_r)
        self.assertEqual(v_r["status"], "done", v_r)
        self.assertEqual(v_r["counts"]["ready"], 1)
        self.assertEqual(v_r["result_state"], "ready")

    def test_pregenerate_counts_only_real_products(self):
        eid = self.add_event("预生成计数场")
        self.bind_source(eid, "zp")
        self.set_source("zp", ["甲企业"])
        roster_store.set_names(
            eid, ["甲企业"], {}, {"甲企业": {"booth": "A01"}},
            positions=[{"name": "甲企业", "booth": "A01", "positions": "开发"}],
            source={"event_id": eid, "fair_id": eid, "zphid": "zp",
                    "origin": "event_jobs", "source": "江苏91job"})
        u1 = self.add_user(eid, "ready")
        u2 = self.add_user(eid, "zero")
        u3 = self.add_user(eid, "boom")
        u4 = self.add_user(eid, None)
        done = S._pregenerate_event_payloads(eid)
        self.assertEqual(done, 2, "报错/缺画像都不能记为成功，只算真实 ready/zero_hit 产物")
        st = lambda u: S._inspect_user_result(u["uid"], eid)["status"]
        self.assertEqual(st(u1), "ready")
        self.assertEqual(st(u2), "zero_hit")
        self.assertEqual(st(u3), "failed")
        self.assertEqual(st(u4), "profile_missing")

    def test_zero_result_state_and_notify_ready(self):
        eid = self.add_event("零命中状态场")
        self.bind_source(eid, "zz")
        self.set_source("zz", ["零岗企业"])
        u = self.add_user(eid, "zero")
        code, ap = self.approve({"event_id": eid})
        self.assertEqual(code, 200, ap)
        v = self.wait(ap["task_id"])
        self.assertEqual(v["status"], "done", v)
        self.assertEqual(v["result_state"], "zero")
        self.assertTrue(v["completed"])
        self.assertTrue(v["notify_ready"])
        self.assertEqual(v["counts"]["zero_hit"], 1)
        self.assertEqual(v["counts"]["failed"], 0)
        item = self.overview_item(eid)
        self.assertEqual(item["sendable_count"], 1)
        self.assertEqual(item["zero_hit_sendable_count"], 1)
        self.assertEqual(u["uid"], v["users"][0]["user_id"])

    def test_approval_to_student_open_cached_and_events_not_mixed(self):
        ea = self.add_event("南林场次", "2099-12-22")
        eb = self.add_event("南邮场次", "2099-12-23")
        self.bind_source(ea, "z_lin")
        self.bind_source(eb, "z_you")
        self.set_source("z_lin", [
            {"name": "南林甲企业", "booth": "L01", "positions": "林学岗"}])
        self.set_source("z_you", [
            {"name": "南邮乙企业", "booth": "Y02", "positions": "通信岗"}])
        u = self.make_user("both")
        for eid, doc in ((ea, {"fair_id": ea, "mode": "ready", "company": "x"}),
                         (eb, {"fair_id": eb, "mode": "ready"})):
            auth_srv.save_profile(u["uid"], eid, doc, persona="", completeness=100)
            RS.subscribe(u["uid"], eid)
        code, ap1 = self.approve({"event_id": ea})
        code2, ap2 = self.approve({"event_id": eb})
        self.assertEqual((code, code2), (200, 200))
        va = self.wait(ap1["task_id"])
        vb = self.wait(ap2["task_id"])
        self.assertEqual((va["status"], vb["status"]), ("done", "done"))
        # 未发送前学生消息中心没有个人就绪消息
        code, msgs = self._req("GET", "/api/fair/messages?event_id=" + ea,
                               cookie=u["cookie"])
        self.assertEqual(code, 200, msgs)
        self.assertFalse([m for m in msgs["items"]
                          if str(m.get("kind") or "").startswith("match_ready")])
        # 发送两场
        for eid in (ea, eb):
            item = self.overview_item(eid)
            self.assertEqual(item["sendable_count"], 1)
            code, sent = self._req(
                "POST", "/api/fair/reservations/notify",
                {"event_id": eid, "snapshot": item["snapshot"]},
                cookie=self.maint["cookie"])
            self.assertEqual(code, 200, sent)
            self.assertEqual(sent["notified"], 1)
        # 学生打开两场：读缓存，不现场重算，岗位/展位不串场
        before = self.build_calls
        code, pa = self._req("GET", "/api/fair/payload?event_id=" + ea,
                             cookie=u["cookie"])
        code2, pb = self._req("GET", "/api/fair/payload?event_id=" + eb,
                              cookie=u["cookie"])
        self.assertEqual((code, code2), (200, 200))
        self.assertEqual(pa["rows"][0]["name"], "南林甲企业")
        self.assertEqual(pa["rows"][0]["booth"], "L01")
        self.assertEqual(pb["rows"][0]["name"], "南邮乙企业")
        self.assertEqual(pb["rows"][0]["booth"], "Y02")
        self.assertEqual(self.build_calls, before, "打开结果不得触发现场重算")
        code, ma = self._req("GET", "/api/fair/messages?event_id=" + ea,
                             cookie=u["cookie"])
        ready = [m for m in ma["items"]
                 if str(m.get("kind") or "").startswith("match_ready")]
        self.assertEqual(len(ready), 1)


class EnterprisePageContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(ROOT), "demo", "enterprises.html")
        with open(path, encoding="utf-8") as f:
            cls.html = f.read()

    def _slice(self, start, end):
        i = self.html.find(start)
        self.assertGreaterEqual(i, 0, start)
        j = self.html.find(end, i + len(start))
        self.assertGreater(j, 0, end)
        return self.html[i:j]

    def test_server_approval_path_has_no_switch_fill_or_simulated_click(self):
        import_body = self._slice("async function importReservationRoster",
                                  "async function sendReservationResults")
        ops_body = self._slice("async function approveOpsRoster",
                               "async function loadOps")
        for body in (import_body, ops_body):
            for forbidden in ("applyEvent(", "mnames", "mlookup", ".click()",
                              "/api/fair/ops/tasks/prefill", "showWork(",
                              "dispatchEvent(new Event(\"input\""):
                self.assertNotIn(forbidden, body)
        approve_body = self._slice("async function approveRoster",
                                   "function approvalDoneText")
        self.assertIn("/api/fair/roster/approve", approve_body)
        self.assertIn("confirm_anomalies: true", approve_body)
        self.assertIn("confirm_required", approve_body)
        self.assertIn("draft_id: out.d.draft_id", approve_body)
        self.assertIn("手动补充一次", self.html)
        self.assertNotIn("预填来源名单", self.html)
        self.assertNotIn("/api/fair/ops/tasks/prefill", self.html)

    def test_ops_ui_shows_pipeline_progress_states_and_retry(self):
        for token in ("/api/fair/pipeline/retry", "enrich_data_insufficient",
                      "event_jobs_missing", "enrich_network_failed",
                      "notify_ready", "未真实完成：不发通知", "旧版已失效",
                      "重试失败项", "通过并开始匹配", "opsPipelineActive",
                      "后台匹配任务已结束"):
            self.assertIn(token, self.html)
        reg_body = self._slice("async function registerOpsTask",
                               "opsPatrol.addEventListener")
        self.assertNotIn("initEvents(d.event_id)", reg_body)
        self.assertIn("initEvents(activeEid", reg_body)
        send_body = self._slice("async function sendOpsReminder",
                                "async function sendOpsReserveReminder")
        self.assertNotIn("const target = currentEid()", send_body)
        self.assertIn("tp.event_id", send_body)
        self.assertIn('getElementById("mnames")', self.html)


if __name__ == "__main__":
    unittest.main()
