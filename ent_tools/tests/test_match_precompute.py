# -*- coding: utf-8 -*-
"""匹配结果线上预生成：后台算好落盘，手机端只取下放结果。

锁四件事：
1. 只读模式缺缓存时不现场构建，返回 `_cache_missing`；
2. 保存画像 / 名单重建后后台预生成（先重判再构建落盘）；
3. GET /api/fair/payload 生成中返回 `computing:true`，不阻塞请求线程；
4. 名单重建先预生成再发通知。
"""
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
import fair_server as S  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402

DOCS = {
    "E1": {"event_id": "E1", "updated_at": "2026-12-17 10:00:00",
           "document": {"fair_id": "E1"}},
    "E2": {"event_id": "E2", "updated_at": "2026-12-17 10:00:00",
           "document": {"fair_id": "E2"}},
}


def _get_profile(uid, event_id=None, db=None):
    if uid == "u_no_prof":
        return None
    if event_id:
        return DOCS.get(event_id)
    return DOCS.get("E1")


def _preview(doc):
    return {"rows": [], "weights": {}, "profile": {},
            "stats": {}, "active_fair_id": doc.get("fair_id"),
            "roster": {"count": 1, "pending": False}}


class MatchPrecomputeCore(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dbt = tempfile.TemporaryDirectory()
        self.addCleanup(self.dbt.cleanup)
        self.db = os.path.join(self.dbt.name, "isolated.db")
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore_db)
        auth_srv.init()
        with repository.connect() as con:
            for eid in ("E1", "E2"):
                con.execute(
                    "INSERT INTO events(event_id,name,school,held_on,db_path,"
                    "status,created_at) VALUES(?,?,?,?,?,'open',?)",
                    (eid, "隔离场次 " + eid, "测试大学", "2026-12-20", "",
                     "2026-12-17 10:00:00"))
        roster_store.set_names("E1", ["甲企业"], {}, {})
        roster_store.set_names("E2", ["乙企业"], {}, {})
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()
        self.preview = mock.Mock(side_effect=_preview)
        self.rejudge = mock.Mock(return_value={"ok": True})
        for p in (
                mock.patch.object(S, "PAYLOAD_DIR", self.td.name),
                mock.patch.object(S.auth_srv, "get_profile", _get_profile),
                mock.patch.object(S.auth_srv, "user_by_id",
                                  lambda uid: {"user_id": uid}),
                mock.patch.object(S.fair_bridge, "build_preview", self.preview),
                mock.patch.object(S.fair_bridge, "rejudge_profile", self.rejudge),
                mock.patch.object(S.cache_guard, "build_fp", lambda: "FP"),
                mock.patch.object(S.clue_inject, "inject", lambda payload: None)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._clear_gen)

    def _restore_db(self):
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

    def _wait_idle(self, uid="u1", eid="E1", timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not S._user_gen_busy(uid, eid):
                return
            time.sleep(0.02)
        self.fail("后台预生成超时未完成")

    def _files(self):
        return sorted(os.listdir(self.td.name))

    def test_readonly_missing_returns_flag_without_building(self):
        out = S._user_payload({"user_id": "u1"}, "E1", build=False)
        self.assertTrue(out.get("_cache_missing"))
        self.assertEqual(out.get("event_id"), "E1")
        self.assertEqual(self.preview.call_count, 0)
        self.assertEqual(self._files(), [])

    def test_precompute_rejudges_builds_and_caches(self):
        self.assertTrue(S._precompute_user_async({"user_id": "u1"}, "E1",
                                                  rejudge=True))
        self._wait_idle()
        self.assertEqual(self.rejudge.call_count, 1)
        self.assertEqual(self.preview.call_count, 1)
        self.assertEqual(self._files(), ["u1__E1.json"])
        got = S._user_payload({"user_id": "u1"}, "E1", build=False)
        self.assertNotIn("_cache_missing", got)
        self.assertEqual(got.get("active_fair_id"), "E1")
        self.assertEqual(self.preview.call_count, 1)

    def test_second_submit_queues_rerun_while_busy(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_rejudge(doc, workers=10):
            entered.set()
            release.wait(5)
            return {"ok": True}

        self.rejudge.side_effect = slow_rejudge
        self.assertTrue(S._precompute_user_async({"user_id": "u1"}, "E1",
                                                  rejudge=True))
        self.assertTrue(entered.wait(3))
        self.assertFalse(S._precompute_user_async({"user_id": "u1"}, "E1",
                                                   rejudge=True))
        info = S._user_gen_info("u1", "E1")
        self.assertTrue(info.get("pending"))
        self.assertTrue(info.get("rejudge_pending"))
        release.set()
        self._wait_idle()
        self.assertEqual(self.rejudge.call_count, 2)
        self.assertEqual(self.preview.call_count, 2)
        self.assertTrue(os.path.isfile(os.path.join(self.td.name, "u1__E1.json")))

    def test_pregenerate_only_reserved_users_with_profile(self):
        with mock.patch.object(S.reservation_store, "list_user_ids",
                               lambda eid: ["u1", "u_no_prof", "u2"] if eid == "E1" else []):
            self.assertEqual(S._pregenerate_event_payloads("E1"), 2)
            self.assertEqual(S._pregenerate_event_payloads("E2"), 0)
        self.assertEqual(self.preview.call_count, 2)
        self.assertEqual(self.rejudge.call_count, 0)
        self.assertEqual(self._files(), ["u1__E1.json", "u2__E1.json"])

    def test_unreserved_not_pregenerated_on_roster_rebuild(self):
        with mock.patch.object(S.reservation_store, "list_user_ids",
                               lambda eid: []):
            self.assertEqual(S._pregenerate_event_payloads("E1"), 0)
        self.assertEqual(self.preview.call_count, 0)
        self.assertEqual(self._files(), [])

    def test_roster_worker_precomputes_without_ready_notify(self):
        order = []
        with mock.patch.object(S.fair_bridge, "build", lambda *a, **k: {"ok": True}), \
                mock.patch.object(S, "_pregenerate_event_payloads",
                                  lambda fid: order.append(("pregen", fid)) or 2), \
                mock.patch.object(S, "_roster_ready_notify",
                                  side_effect=AssertionError("should not notify")):
            S._roster_rebuild_worker("E1")
        self.assertEqual(order, [("pregen", "E1")])
        self.assertEqual(S._ROSTER_REBUILD.get("pregen"), 2)
        self.assertIsNone(S._ROSTER_REBUILD.get("notify"))
        self.assertIsNone(S._ROSTER_REBUILD.get("notify_error"))
        self.assertFalse(S._ROSTER_REBUILD.get("busy"))

    def test_roster_worker_pregen_failure_does_not_notify(self):
        def boom(fid):
            raise RuntimeError("pregen failed")

        with mock.patch.object(S.fair_bridge, "build", lambda *a, **k: {"ok": True}), \
                mock.patch.object(S, "_pregenerate_event_payloads", side_effect=boom), \
                mock.patch.object(S, "_roster_ready_notify",
                                  side_effect=AssertionError("should not notify")):
            S._roster_rebuild_worker("E1")
        self.assertIsNone(S._ROSTER_REBUILD.get("notify"))
        self.assertIsNone(S._ROSTER_REBUILD.get("notify_error"))
        self.assertIn("pregen failed", S._ROSTER_REBUILD.get("pregen_error") or "")
        self.assertFalse(S._ROSTER_REBUILD.get("busy"))


def _cookie_from_headers(headers):
    for part in (headers.get_all("Set-Cookie") or []):
        kv = part.split(";", 1)[0].strip()
        if kv.startswith(auth_srv.COOKIE_NAME + "="):
            return kv
    return ""


class MatchPrecomputeApi(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "isolated.db")
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore)
        patcher = mock.patch.object(S.Handler, "log_message", lambda *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        auth_srv.init()
        self.e1 = auth_srv.add_event("隔离预生成场次", "测试大学", "2026-12-20")
        ok, err, _u = auth_srv.register("stu_pre", "IsoPass123", "stu_pre",
                                        "测试大学", "测试专业")
        self.assertTrue(ok, err)
        self.stu = self._login("stu_pre")
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()
        self.addCleanup(self._clear_gen)

    def _clear_gen(self):
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old

    def _req(self, method, path, body=None, cookie=""):
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def _login(self, account, password="IsoPass123"):
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/auth/login" % self.port,
            data=json.dumps({"account": account, "password": password}).encode("utf-8"),
            method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=5) as r:
            cookie = _cookie_from_headers(r.headers)
        self.assertTrue(cookie.startswith(auth_srv.COOKIE_NAME + "="))
        return cookie

    def test_profile_save_queues_background_rejudge_only_when_reserved(self):
        with mock.patch.object(S, "_precompute_user_async", return_value=True) as pre:
            code, out = self._req("POST", "/api/fair/profile", {
                "event_id": self.e1,
                "document": {"fair_id": self.e1,
                             "identity": {"major": "测试专业"}}}, cookie=self.stu)
            self.assertEqual(code, 200, out)
            self.assertTrue(out.get("saved"))
            self.assertFalse(out.get("computing"))
            self.assertEqual(pre.call_count, 0)
            # 预约后保存画像才预约线上预生成
            uid = auth_srv.user_by_account("stu_pre")["user_id"]
            S.reservation_store.subscribe(uid, self.e1)
            code, out = self._req("POST", "/api/fair/profile", {
                "event_id": self.e1,
                "document": {"fair_id": self.e1,
                             "identity": {"major": "测试专业"}}}, cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertTrue(out.get("computing"))
        self.assertEqual(pre.call_count, 1)
        args, kwargs = pre.call_args
        self.assertEqual(args[1], self.e1)
        self.assertTrue(kwargs.get("rejudge"))

    def test_subscribe_with_existing_profile_triggers_precompute(self):
        uid = auth_srv.user_by_account("stu_pre")["user_id"]
        auth_srv.save_profile(uid, self.e1, {"fair_id": self.e1})
        with mock.patch.object(S, "_precompute_user_async", return_value=True) as pre:
            code, out = self._req("POST", "/api/fair/event-subscriptions", {
                "event_id": self.e1, "action": "subscribe"}, cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertTrue(out.get("subscribed"))
        self.assertEqual(pre.call_count, 1)
        self.assertEqual(pre.call_args.args[1], self.e1)

    def test_payload_readonly_returns_computing_and_queues_pregen(self):
        missing = {"ok": False, "_cache_missing": True,
                   "event_id": self.e1, "profile_missing": False}
        with mock.patch.object(S, "_user_payload", return_value=missing) as up, \
                mock.patch.object(S, "_precompute_user_async", return_value=True) as pre:
            code, out = self._req(
                "GET", "/api/fair/payload?event_id=" + self.e1, cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertTrue(out.get("computing"))
        self.assertEqual(out.get("event_id"), self.e1)
        self.assertEqual(up.call_count, 1)
        self.assertFalse(up.call_args.kwargs.get("build", True))
        self.assertEqual(pre.call_count, 1)
        self.assertEqual(pre.call_args.args[1], self.e1)
        self.assertFalse(pre.call_args.kwargs.get("rejudge"))

    def test_payload_returns_cached_without_precompute(self):
        ready = {"ok": True, "active_fair_id": self.e1, "generated_at": "2026-12-17",
                 "rows": [], "roster": {"count": 0, "pending": False}}
        with mock.patch.object(S, "_user_payload", return_value=ready) as up, \
                mock.patch.object(S, "_precompute_user_async") as pre:
            code, out = self._req(
                "GET", "/api/fair/payload?event_id=" + self.e1, cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out.get("active_fair_id"), self.e1)
        self.assertNotIn("computing", out)
        self.assertEqual(up.call_count, 1)
        self.assertEqual(pre.call_count, 0)

    def test_payload_busy_returns_computing(self):
        ready = {"ok": True, "active_fair_id": self.e1, "generated_at": "2026-12-17",
                 "rows": [], "roster": {"count": 0, "pending": False}}
        missing = {"ok": False, "_cache_missing": True,
                   "event_id": self.e1, "profile_missing": False}
        with mock.patch.object(S, "_user_payload", return_value=ready), \
                mock.patch.object(S, "_user_gen_busy", return_value=True), \
                mock.patch.object(S, "_user_gen_info",
                                  return_value={"started": "2026-12-17 10:00:00"}), \
                mock.patch.object(S, "_precompute_user_async") as pre:
            code, out = self._req(
                "GET", "/api/fair/payload?event_id=" + self.e1, cookie=self.stu)
            self.assertEqual(code, 200, out)
            self.assertTrue(out.get("computing"))
            self.assertEqual(pre.call_count, 0)
        # 生成中即使盘上缺缓存，也不能重复排队触发重算
        with mock.patch.object(S, "_user_payload", return_value=missing), \
                mock.patch.object(S, "_user_gen_busy", return_value=True), \
                mock.patch.object(S, "_user_gen_info",
                                  return_value={"started": "2026-12-17 10:00:00"}), \
                mock.patch.object(S, "_precompute_user_async") as pre:
            code, out = self._req(
                "GET", "/api/fair/payload?event_id=" + self.e1, cookie=self.stu)
            self.assertEqual(code, 200, out)
            self.assertTrue(out.get("computing"))
            self.assertEqual(pre.call_count, 0)

    def test_reserved_user_ids_dedupe_and_isolate_events(self):
        e2 = auth_srv.add_event("隔离第二场", "测试大学", "2026-12-21")
        S.reservation_store.subscribe("u_b", self.e1)
        S.reservation_store.subscribe("u_a", self.e1)
        S.reservation_store.subscribe("u_a", e2)
        self.assertEqual(S.reservation_store.list_user_ids(self.e1),
                         ["u_a", "u_b"])
        self.assertEqual(S.reservation_store.list_user_ids(e2), ["u_a"])
        S.reservation_store.unsubscribe("u_a", self.e1)
        roster_store.set_names(self.e1, ["甲企业"], {}, {})
        ready = {"ok": True, "rows": [],
                 "roster": {"count": 1, "pending": False}}
        prof = lambda uid, eid=None: (
            {"event_id": eid, "updated_at": "2026-12-17 10:00:00",
             "document": {"fair_id": eid}} if uid == "u_b" else None)
        with mock.patch.object(S.auth_srv, "get_profile", prof), \
                mock.patch.object(S.fair_bridge, "build_preview",
                                  return_value=ready), \
                mock.patch.object(S.clue_inject, "inject", lambda p: None):
            self.assertEqual(S._pregenerate_event_payloads(self.e1), 1)


if __name__ == "__main__":
    unittest.main()
