# -*- coding: utf-8 -*-
"""P2/P4 隔离测试：真实预约表、结果就绪通知、场次一键登记、来源名单预填对比、导入自动关单。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import auth_srv  # noqa: E402
import fair_ops as OPS  # noqa: E402
import fair_server as S  # noqa: E402
import message_store  # noqa: E402
import repository  # noqa: E402
import reservation_store as RS  # noqa: E402
import roster_store  # noqa: E402


def _ev(zid, title, date="2026-12-20", state="rolling", n=10, **kw):
    it = {
        "kind": "event", "zphid": zid, "title": title,
        "url": "https://example.com/fair/" + zid,
        "source": "江苏91job",
        "meta": date + " · 南京大学 · 体育馆",
        "date": date, "roster_state": state, "roster_count": n,
        "final_basis": "", "signup_deadline": "", "announcement_to": "unknown",
    }
    it.update(kw)
    return it


class _IsoBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "isolated.db")
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore)
        auth_srv.init()
        self.assertTrue(os.path.abspath(repository.LIVE_DB).startswith(self.td.name))
        self.assertTrue(os.path.abspath(auth_srv.DB).startswith(self.td.name))
        self.e1 = auth_srv.add_event("南京大学冬季双选会", "南京大学", "2026-12-20")

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old


class ReservationStoreTests(_IsoBase):
    def test_subscribe_unsubscribe_idempotent_and_validation(self):
        r1 = RS.subscribe("u1", self.e1)
        self.assertTrue(r1["subscribed"])
        self.assertTrue(r1["created"])
        r2 = RS.subscribe("u1", self.e1)
        self.assertFalse(r2["created"])
        self.assertEqual(RS.count_for_event(self.e1), 1)
        self.assertTrue(RS.is_subscribed("u1", self.e1))
        self.assertEqual(RS.list_user_ids(self.e1), ["u1"])
        self.assertEqual(len(RS.list_for_user("u1")), 1)
        RS.subscribe("u2", self.e1)
        self.assertEqual(RS.count_for_event(self.e1), 2)
        u1 = RS.unsubscribe("u1", self.e1)
        self.assertFalse(u1["subscribed"])
        self.assertTrue(u1["removed"])
        self.assertFalse(RS.is_subscribed("u1", self.e1))
        self.assertFalse(RS.unsubscribe("u1", self.e1)["removed"])
        self.assertEqual(RS.count_for_event(self.e1), 1)
        self.assertEqual(RS.list_user_ids(self.e1), ["u2"])
        self.assertEqual(RS.counts_by_event([self.e1, "EV-NONE"]),
                         {self.e1: 1, "EV-NONE": 0})
        with self.assertRaises(ValueError):
            RS.subscribe("u1", "EV-NOPE")
        with self.assertRaises(ValueError):
            RS.subscribe("", self.e1)
        with self.assertRaises(ValueError):
            RS.subscribe("u1", "")
        self.assertTrue(auth_srv.event_exists(self.e1))
        self.assertEqual(auth_srv.get_event(self.e1)["name"], "南京大学冬季双选会")
        self.assertIsNone(auth_srv.get_event("EV-NOPE"))

    def test_notify_roster_ready_is_deprecated_noop_and_keeps_old_messages(self):
        RS.subscribe("u1", self.e1)
        seed = message_store.create_message(
            self.e1, "匹配结果已就绪：南京大学冬季双选会",
            "旧版公共就绪通知（历史消息）")
        fp0 = RS.roster_fingerprint(self.e1)
        out0 = RS.notify_roster_ready(self.e1, event_name="南京大学冬季双选会",
                                      count=2, fp=fp0)
        self.assertEqual(out0["skipped"], "deprecated")
        self.assertEqual(out0["notified"], 0)
        self.assertIsNone(out0["message"])
        self.assertEqual([m["id"] for m in message_store.list_messages(self.e1)],
                         [seed["id"]])

        roster_store.set_names(self.e1, ["甲", "乙"], {}, {})
        fp1 = RS.roster_fingerprint(self.e1)
        self.assertNotEqual(fp0, fp1)
        out1 = RS.notify_roster_ready(self.e1, event_name="南京大学冬季双选会",
                                      count=2, fp=fp1,
                                      now=datetime(2026, 12, 16, 3, 0))
        self.assertEqual(out1["skipped"], "deprecated")
        self.assertIsNone(out1["message"])
        self.assertEqual([m["id"] for m in message_store.list_messages(self.e1)],
                         [seed["id"]], "旧公共就绪消息不删除，也不再新增")
        self.assertEqual(RS.list_user_notifications("u1"), [])

        roster_store.set_names(self.e1, ["甲", "乙", "丙"], {}, {})
        fp2 = RS.roster_fingerprint(self.e1)
        out2 = RS.notify_roster_ready(self.e1, event_name="南京大学冬季双选会",
                                      count=3, fp=fp2)
        self.assertEqual(out2["skipped"], "deprecated")
        self.assertEqual([m["id"] for m in message_store.list_messages(self.e1)],
                         [seed["id"]])
        self.assertEqual(RS.list_user_notifications("u1"), [])
        with repository.connect() as con:
            n = con.execute(
                "SELECT COUNT(*) FROM fair_reservation_notices WHERE event_id=?",
                (self.e1,)).fetchone()[0]
        self.assertEqual(n, 0)


class FairOpsP2P4Tests(_IsoBase):
    def test_register_event_from_new_event_task_is_idempotent(self):
        t0 = datetime(2026, 12, 16, 1, 0)
        OPS.apply_results({"items": [_ev("z0", "已有场次")], "scanned": 1,
                           "errors": []}, now=t0)
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "东南大学冬季双选会", date="2026-12-22",
                           meta="12-22 09:00 · 东南大学 · 体育馆")],
             "scanned": 2, "errors": []}, now=t0)
        task = r["tasks_created"][0]
        self.assertEqual(task["kind"], "new_event")
        n_before = len(auth_srv.list_events())
        out = OPS.register_event(task["id"], now=t0)
        self.assertTrue(out["created"])
        eid = out["event_id"]
        self.assertTrue(eid.startswith("EV-"))
        ev = auth_srv.get_event(eid)
        self.assertEqual(ev["name"], "东南大学冬季双选会")
        self.assertEqual(ev["school"], "东南大学")
        self.assertEqual(ev["held_on"], "2026-12-22")
        self.assertEqual(out["link"]["zphid"], "z9")
        self.assertEqual(out["link"]["item_key"], "z:z9")
        self.assertEqual(out["task"]["status"], "done")
        self.assertEqual(out["task"]["payload"]["event_id"], eid)
        again = OPS.register_event(task["id"], now=t0)
        self.assertFalse(again["created"])
        self.assertFalse(again["changed"])
        self.assertEqual(again["event_id"], eid)
        self.assertEqual(len(auth_srv.list_events()), n_before + 1)
        ov = OPS.get_overview()
        self.assertEqual(len(ov["links"]), 1)
        self.assertEqual(ov["links"][0]["event_id"], eid)
        self.assertEqual(ov["reservation_counts"], {})
        with self.assertRaises(LookupError):
            OPS.register_event(99999)
        src = {"items": [_ev("z0", "已有场次")], "scanned": 1,
               "errors": ["91job失败：timed out"]}
        OPS.apply_results(src, now=t0)
        alert = [t for t in OPS.list_tasks("open")
                 if t["kind"] == "source_alert"][0]
        with self.assertRaises(ValueError):
            OPS.register_event(alert["id"])

    def test_register_event_from_roster_final_keeps_task_open(self):
        OPS.apply_results(
            {"items": [_ev("z2", "南京大学冬季双选会", state="final", n=111,
                           final_basis="announcement_list")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        task = OPS.list_tasks("open")[0]
        self.assertEqual(task["kind"], "roster_final")
        n_before = len(auth_srv.list_events())
        out = OPS.register_event(task["id"])
        self.assertTrue(out["created"])
        eid = out["event_id"]
        self.assertEqual(out["task"]["status"], "open")
        self.assertEqual(out["task"]["payload"]["event_id"], eid)
        again = OPS.register_event(task["id"])
        self.assertFalse(again["created"])
        self.assertFalse(again["changed"])
        self.assertEqual(again["event_id"], eid)
        self.assertEqual(len(auth_srv.list_events()), n_before + 1)

        OPS.apply_results(
            {"items": [_ev("z0", "已有场次")], "scanned": 1, "errors": []},
            now=datetime(2026, 12, 16, 1, 0))
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "新场次", date="2026-12-22")],
             "scanned": 2, "errors": []}, now=datetime(2026, 12, 16, 2, 0))
        new_task = r["tasks_created"][0]
        OPS.close_task(new_task["id"], "dismissed")
        with self.assertRaises(ValueError):
            OPS.register_event(new_task["id"])

    def test_close_roster_tasks_only_closes_matching_event_tasks(self):
        OPS.apply_results(
            {"items": [_ev("z0", "已有场次")], "scanned": 1, "errors": []},
            now=datetime(2026, 12, 16, 1, 0))
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z8", "场次八", date="2026-12-20", state="final",
                           final_basis="announcement_list"),
                       _ev("z7", "场次七", date="2026-12-21", state="final",
                           final_basis="announcement_list")],
             "scanned": 3, "errors": []}, now=datetime(2026, 12, 16, 2, 0))
        tasks = {t["payload"]["zphid"]: t for t in r["tasks_created"]}
        e8 = OPS.register_event(tasks["z8"]["id"])["event_id"]
        OPS.register_event(tasks["z7"]["id"])
        closed = OPS.close_roster_tasks(e8, 12,
                                        now=datetime(2026, 12, 16, 3, 0))
        self.assertEqual(closed, [tasks["z8"]["id"]])
        t8 = OPS.get_task(tasks["z8"]["id"])
        self.assertEqual(t8["status"], "done")
        self.assertEqual(t8["payload"]["imported_count"], 12)
        self.assertEqual(t8["payload"]["imported_at"], "2026-12-16 03:00:00")
        self.assertEqual(t8["payload"]["event_id"], e8)
        self.assertEqual(OPS.get_task(tasks["z7"]["id"])["status"], "open")
        self.assertEqual(OPS.close_roster_tasks(e8, 12), [])
        self.assertEqual(OPS.close_roster_tasks("", 5), [])
        self.assertEqual(OPS.close_roster_tasks("EV-NOPE", 5), [])
        self.assertEqual(OPS.get_task(tasks["z7"]["id"])["status"], "open")

    def test_fetch_source_roster_names_paginates_dedupes_and_errors(self):
        calls = []

        def fake(url, payload=None, referer=None, timeout=12):
            calls.append((url, payload, referer, timeout))
            if payload["current"] == 1:
                return {"success": True, "result": {
                    "pages": 2, "records": [
                        {"dwmc": "甲企业"}, {"dwmc": "乙企业"}, {"dwmc": " "}]}}
            return {"success": True, "result": {
                "pages": 2, "records": [{"dwmc": "乙企业"}, {"dwmc": "丙企业"}]}}

        names, meta = OPS.fetch_source_roster_names("zX", fetcher=fake)
        self.assertEqual(names, ["甲企业", "乙企业", "丙企业"])
        self.assertEqual(meta["pages"], 2)
        self.assertEqual(meta["done_pages"], 2)
        self.assertFalse(meta["truncated"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1]["zphid"], "zX")
        self.assertEqual(calls[0][1]["size"], 200)
        self.assertIn("91job.org.cn", calls[0][0])
        self.assertTrue(calls[0][2].endswith("/recruitment/meetingList"))

        names1, meta1 = OPS.fetch_source_roster_names("zX", max_pages=1,
                                                      fetcher=fake)
        self.assertEqual(names1, ["甲企业", "乙企业"])
        self.assertTrue(meta1["truncated"])

        with self.assertRaises(ValueError):
            OPS.fetch_source_roster_names(
                "zX", fetcher=lambda *a, **k: {
                    "success": True, "result": {"pages": 1, "records": []}})
        with self.assertRaises(ValueError):
            OPS.fetch_source_roster_names(
                "zX", fetcher=lambda *a, **k: {"success": False,
                                              "message": "busy"})
        with self.assertRaises(ValueError):
            OPS.fetch_source_roster_names("", fetcher=fake)

    def test_prefill_roster_diff_is_read_only(self):
        OPS.apply_results(
            {"items": [_ev("z2", "南京大学冬季双选会", state="final", n=111,
                           final_basis="announcement_list")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        task = OPS.list_tasks("open")[0]
        with self.assertRaises(ValueError):
            OPS.prefill_roster(
                task["id"], fetcher=lambda *a, **k: self.fail("不应联网"))
        eid = OPS.register_event(task["id"])["event_id"]
        roster_store.set_names(eid, ["甲企业", "丁企业"], {}, {})

        def fake(*a, **k):
            return {"success": True, "result": {
                "pages": 1, "records": [
                    {"dwmc": "甲企业"}, {"dwmc": "乙企业"}, {"dwmc": "丙企业"}]}}

        out = OPS.prefill_roster(task["id"], fetcher=fake)
        self.assertTrue(out["ok"])
        self.assertEqual(out["event_id"], eid)
        self.assertEqual(out["zphid"], "z2")
        self.assertEqual(out["event_name"], "南京大学冬季双选会")
        self.assertEqual(out["names"], ["甲企业", "乙企业", "丙企业"])
        self.assertEqual(out["count"], 3)
        self.assertEqual(out["existing_count"], 2)
        self.assertEqual(out["added"], ["乙企业", "丙企业"])
        self.assertEqual(out["removed"], ["丁企业"])
        self.assertEqual(out["kept"], 1)
        self.assertFalse(out["same"])
        self.assertIn("zphid=z2", out["source_url"])
        self.assertFalse(out["truncated"])
        self.assertEqual(roster_store.get_names(eid), ["甲企业", "丁企业"])

        roster_store.set_names(eid, ["甲企业", "乙企业", "丙企业"], {}, {})
        same = OPS.prefill_roster(task["id"], event_id=eid, fetcher=fake)
        self.assertTrue(same["same"])
        self.assertEqual(same["added"], [])
        self.assertEqual(same["removed"], [])
        self.assertEqual(same["kept"], 3)

        with self.assertRaises(LookupError):
            OPS.prefill_roster(99999, fetcher=fake)
        with self.assertRaises(ValueError):
            OPS.prefill_roster(task["id"], event_id="EV-NOPE", fetcher=fake)

    def test_prefill_roster_by_event_after_task_closed(self):
        OPS.apply_results(
            {"items": [_ev("z2", "南京大学冬季双选会", state="final", n=3,
                           final_basis="announcement_list")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        task = OPS.list_tasks("open")[0]
        eid = OPS.register_event(task["id"])["event_id"]
        OPS.close_task(task["id"], "done")

        def fake(*a, **k):
            return {"success": True, "result": {
                "pages": 1, "records": [{"dwmc": "甲企业"}, {"dwmc": "乙企业"}]}}

        out = OPS.prefill_roster("", event_id=eid, fetcher=fake)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["task_id"])
        self.assertEqual(out["event_id"], eid)
        self.assertEqual(out["zphid"], "z2")
        self.assertEqual(out["names"], ["甲企业", "乙企业"])
        self.assertEqual(roster_store.get_names(eid), [])
        with self.assertRaises(ValueError):
            OPS.prefill_roster("", event_id="EV-NOPE", fetcher=fake)

    def test_prefill_roster_requires_zphid(self):
        OPS.apply_results(
            {"items": [_ev("", "无编号场次", state="final", n=3,
                           final_basis="announcement_list",
                           url="https://example.com/fair/noz")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        task = OPS.list_tasks("open")[0]
        eid = OPS.register_event(task["id"])["event_id"]
        self.assertTrue(eid.startswith("EV-"))
        with self.assertRaises(ValueError) as cm:
            OPS.prefill_roster(task["id"], fetcher=lambda *a, **k: None)
        self.assertIn("zphid", str(cm.exception))


class P2P4ApiE2ETest(_IsoBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(S.Handler, "log_message", lambda *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.cookies = {}
        for acc, role in (("stu_p2", "student"), ("stu_p2b", "student"),
                          ("maint_p2", "maintainer")):
            ok, err, _u = auth_srv.register(acc, "IsoPass123", acc,
                                            "测试大学", "测试专业")
            self.assertTrue(ok, err)
            self.assertEqual(auth_srv.set_role(acc, role), 1)
            self.cookies[acc] = self._login(acc)
        self._rb_saved = dict(S._ROSTER_REBUILD)
        self.addCleanup(self._restore_rebuild)
        S._ROSTER_REBUILD.update({"busy": False, "done": None, "error": None,
                                  "notify": None, "notify_error": None,
                                  "fair_id": ""})

    def _restore_rebuild(self):
        for _ in range(200):
            if not S._ROSTER_REBUILD["busy"]:
                break
            time.sleep(0.02)
        S._ROSTER_REBUILD.clear()
        S._ROSTER_REBUILD.update(self._rb_saved)

    def _req(self, method, path, body=None, cookie=""):
        data = (json.dumps(body, ensure_ascii=False).encode("utf-8")
                if body is not None else None)
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8")
                return (resp.status, json.loads(raw) if raw else {},
                        resp.headers.get_all("Set-Cookie") or [])
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            return e.code, (json.loads(raw) if raw else {}), []

    def _login(self, acc):
        _code, _d, cookies = self._req(
            "POST", "/api/auth/login",
            {"account": acc, "password": "IsoPass123"})
        for part in cookies:
            kv = part.split(";", 1)[0].strip()
            if kv.startswith(auth_srv.COOKIE_NAME + "="):
                return kv
        self.fail("login cookie missing")

    def test_subscriptions_api_flow_and_permissions(self):
        code, _d, _c = self._req("GET", "/api/fair/event-subscriptions")
        self.assertEqual(code, 401)
        code, _d, _c = self._req("POST", "/api/fair/event-subscriptions",
                                 {"event_id": self.e1, "action": "subscribe"})
        self.assertEqual(code, 401)
        stu = self.cookies["stu_p2"]
        code, d, _c = self._req("GET", "/api/fair/event-subscriptions",
                                cookie=stu)
        self.assertEqual(code, 200)
        self.assertEqual(d["items"], [])
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "subscribe"}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertTrue(d["subscribed"])
        self.assertTrue(d["changed"])
        self.assertEqual(d["count"], 1)
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "subscribe"}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertFalse(d["changed"])
        self.assertEqual(d["count"], 1)
        code, d, _c = self._req(
            "GET", "/api/fair/event-subscriptions?event_id=" + self.e1,
            cookie=stu)
        self.assertEqual(code, 200)
        self.assertTrue(d["subscribed"])
        self.assertEqual(d["count"], 1)
        self.assertEqual(len(d["items"]), 1)
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "subscribe"},
            cookie=self.cookies["stu_p2b"])
        self.assertEqual(code, 200)
        self.assertEqual(d["count"], 2)
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "unsubscribe"}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertFalse(d["subscribed"])
        self.assertTrue(d["changed"])
        self.assertEqual(d["count"], 1)
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "unsubscribe"}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertFalse(d["changed"])
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": "EV-NOPE", "action": "subscribe"}, cookie=stu)
        self.assertEqual(code, 400)
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "bogus"}, cookie=stu)
        self.assertEqual(code, 400)
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"action": "subscribe"}, cookie=stu)
        self.assertEqual(code, 400)
        code, d, _c = self._req(
            "GET", "/api/fair/event-subscriptions?event_id=EV-NOPE",
            cookie=stu)
        self.assertEqual(code, 400)

    def test_register_prefill_and_import_autoclose_via_api(self):
        stu = self.cookies["stu_p2"]
        mt = self.cookies["maint_p2"]
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                 {"id": 1}, cookie=stu)
        self.assertEqual(code, 403)
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/prefill",
                                 {"id": 1}, cookie=stu)
        self.assertEqual(code, 403)
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                 {"id": 1})
        self.assertEqual(code, 401)

        t0 = datetime(2026, 12, 16, 1, 0)
        OPS.apply_results({"items": [_ev("z0", "已有场次")], "scanned": 1,
                           "errors": []}, now=t0)
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "东南大学冬季双选会", date="2026-12-22",
                           meta="12-22 09:00 · 东南大学 · 体育馆"),
                       _ev("z2", "南京大学冬季双选会", date="2026-12-20",
                           state="final", n=111, final_basis="announcement_list")],
             "scanned": 3, "errors": []}, now=t0)
        ids = {t["payload"]["zphid"]: t["id"] for t in r["tasks_created"]}
        code, d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                {"id": ids["z9"]}, cookie=mt)
        self.assertEqual(code, 200)
        self.assertTrue(d["created"])
        e_new = d["event_id"]
        self.assertEqual(auth_srv.get_event(e_new)["school"], "东南大学")
        self.assertEqual(d["task"]["status"], "done")
        code, d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                {"id": ids["z9"]}, cookie=mt)
        self.assertEqual(code, 200)
        self.assertFalse(d["created"])
        self.assertEqual(d["event_id"], e_new)
        code, d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                {"id": ids["z2"]}, cookie=mt)
        self.assertEqual(code, 200)
        e_final = d["event_id"]
        self.assertEqual(d["task"]["status"], "open")
        self.assertEqual(d["task"]["payload"]["event_id"], e_final)
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                 {"id": 99999}, cookie=mt)
        self.assertEqual(code, 404)
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/prefill",
                                 {"id": 99999}, cookie=mt)
        self.assertEqual(code, 404)

        source_names = ["甲企业", "乙企业", "丙企业"]

        def fake_prefill(*a, **k):
            return (source_names,
                    {"pages": 1, "done_pages": 1, "truncated": False})

        with mock.patch.object(OPS, "fetch_source_roster_names",
                               side_effect=fake_prefill):
            code, d, _c = self._req("POST", "/api/fair/ops/tasks/prefill",
                                    {"id": ids["z2"]}, cookie=mt)
        self.assertEqual(code, 200)
        self.assertEqual(d["event_id"], e_final)
        self.assertEqual(d["added"], source_names)
        self.assertEqual(d["removed"], [])
        self.assertEqual(d["kept"], 0)
        self.assertEqual(d["existing_count"], 0)
        code, rl, _c = self._req("GET", "/api/fair/roster?event_id=" + e_final,
                                 cookie=mt)
        self.assertEqual(rl["count"], 0)

        with mock.patch.object(S, "_trigger_roster_rebuild",
                               lambda: False):
            code, d, _c = self._req(
                "POST", "/api/fair/roster",
                {"event_id": e_final, "names": ["甲企业", "丁企业"],
                 "rebuild": False}, cookie=mt)
        self.assertEqual(code, 200)
        self.assertEqual(d["count"], 2)
        self.assertEqual(d["closed_tasks"], [ids["z2"]])
        self.assertNotIn("autoclose_error", d)
        code, ops, _c = self._req("GET", "/api/fair/ops", cookie=mt)
        self.assertEqual(code, 200)
        self.assertTrue(all(t["id"] != ids["z2"] for t in ops["tasks"]))
        code, rl, _c = self._req("GET", "/api/fair/roster?event_id=" + e_final,
                                 cookie=mt)
        self.assertEqual(rl["names"], ["甲企业", "丁企业"])
        self.assertEqual(rl["subscribers"], 0)
        self.assertEqual(rl["notify"], None)
        self.assertEqual(rl["notify_error"], None)
        code, d, _c = self._req("GET", "/api/fair/ops", cookie=mt)
        self.assertEqual(d["reservation_counts"], {})

        OPS.apply_results(
            {"items": [_ev("z0", "已有场次")], "scanned": 1,
             "errors": ["91job失败：timed out"]}, now=t0)
        code, ops, _c = self._req("GET", "/api/fair/ops", cookie=mt)
        alert_id = [t["id"] for t in ops["tasks"]
                    if t["kind"] == "source_alert"][0]
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/register",
                                 {"id": alert_id}, cookie=mt)
        self.assertEqual(code, 400)
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/prefill",
                                 {"id": alert_id}, cookie=mt)
        self.assertEqual(code, 400)

    def test_rebuild_completion_precomputes_without_ready_notify(self):
        stu = self.cookies["stu_p2"]
        code, d, _c = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "subscribe"}, cookie=stu)
        self.assertEqual(code, 200)
        roster_store.set_names(self.e1, ["甲企业", "乙企业"], {}, {})

        started = threading.Event()

        def fake_build():
            started.set()
            return {"stats": {"jobs": 0}}

        def run_rebuild(fid):
            started.clear()
            S._ROSTER_REBUILD["fair_id"] = fid
            with mock.patch.object(S.fair_bridge, "build",
                                   side_effect=fake_build):
                self.assertTrue(S._trigger_roster_rebuild())
                self.assertTrue(started.wait(5))
                for _ in range(300):
                    if not S._ROSTER_REBUILD["busy"]:
                        break
                    time.sleep(0.02)
            self.assertFalse(S._ROSTER_REBUILD["busy"])

        run_rebuild(self.e1)
        self.assertIsNone(S._ROSTER_REBUILD["error"])
        self.assertIsNone(S._ROSTER_REBUILD["notify_error"])
        self.assertIsNone(S._ROSTER_REBUILD["notify"])
        self.assertEqual(message_store.list_messages(self.e1), [])
        code, rl, _c = self._req("GET", "/api/fair/roster?event_id=" + self.e1,
                                 cookie=self.cookies["maint_p2"])
        self.assertEqual(rl["subscribers"], 1)
        self.assertIsNone(rl["notify"])
        code, m, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu)
        self.assertEqual(code, 200)
        self.assertEqual(len(m["items"]), 1)
        ack = [x for x in m["items"] if x.get("kind") == "reserve_ack"]
        self.assertEqual(len(ack), 1)
        self.assertLess(ack[0]["id"], 0)
        self.assertEqual(ack[0]["category"], "reserve")
        self.assertFalse(any(str(x.get("kind") or "").startswith("match_ready")
                             for x in m["items"]))

        run_rebuild(self.e1)
        self.assertIsNone(S._ROSTER_REBUILD["notify"])
        self.assertEqual(message_store.list_messages(self.e1), [])

        roster_store.set_names(self.e1, ["甲企业", "乙企业", "丙企业"], {}, {})
        run_rebuild(self.e1)
        self.assertIsNone(S._ROSTER_REBUILD["notify"])
        self.assertEqual(message_store.list_messages(self.e1), [])
        code, m, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu)
        self.assertEqual(len([x for x in m["items"]
                              if x.get("kind") == "reserve_ack"]), 1)
        self.assertFalse(any(str(x.get("kind") or "").startswith("match_ready")
                             for x in m["items"]))

        e2 = auth_srv.add_event("东南大学双选会", "东南大学", "2026-12-22")
        roster_store.set_names(e2, ["某企业"], {}, {})
        run_rebuild(e2)
        self.assertIsNone(S._ROSTER_REBUILD["notify"])
        self.assertEqual(message_store.list_messages(e2), [])


    def test_events_catalog_api_and_notification_prefs_flow(self):
        stu = self.cookies["stu_p2"]
        stu_b = self.cookies["stu_p2b"]
        mt = self.cookies["maint_p2"]

        code, _d, _c = self._req("GET", "/api/fair/events")
        self.assertEqual(code, 401)
        code, d, _c = self._req("GET", "/api/auth/me", cookie=stu)
        self.assertEqual(code, 200)
        ev = [e for e in d["events"] if e["event_id"] == self.e1][0]
        self.assertEqual(ev["action"], "reserve")
        self.assertEqual(ev["action_label"], "预约")
        self.assertIn("名单", ev["state_label"])
        self.assertFalse(ev["has_roster"])
        self.assertTrue(all("action" in e and "state_label" in e
                            for e in d["events"]))

        roster_store.set_names(self.e1, ["甲企业", "乙企业"], {}, {})
        code, evs, _c = self._req("GET", "/api/fair/events", cookie=stu)
        self.assertEqual(code, 200)
        ready = [e for e in evs["events"] if e["event_id"] == self.e1][0]
        self.assertEqual(ready["action"], "match")
        self.assertEqual(ready["action_label"], "匹配")
        self.assertEqual(ready["state_label"], "有名单")
        self.assertEqual(ready["roster_count"], 2)

        code, _d, _c = self._req("GET", "/api/fair/notification-prefs")
        self.assertEqual(code, 401)
        code, _d, _c = self._req("POST", "/api/fair/notification-prefs",
                                 {"new_event": True})
        self.assertEqual(code, 401)
        code, d, _c = self._req("GET", "/api/fair/notification-prefs",
                                cookie=stu)
        self.assertEqual(code, 200)
        self.assertFalse(d["new_event"])
        code, d, _c = self._req("POST", "/api/fair/notification-prefs",
                                {"new_event": "yes"}, cookie=stu)
        self.assertEqual(code, 400)
        code, d, _c = self._req("POST", "/api/fair/notification-prefs",
                                {"new_event": True}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertTrue(d["new_event"])
        code, d, _c = self._req("GET", "/api/fair/notification-prefs",
                                cookie=stu_b)
        self.assertEqual(code, 200)
        self.assertFalse(d["new_event"], "只写本人偏好")

        t0 = datetime(2026, 12, 16, 1, 0)
        OPS.apply_results(
            {"items": [_ev("z0", "已有场次")], "scanned": 1, "errors": []},
            now=t0)
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "东南大学冬季双选会", date="2099-12-22",
                           meta="2099-12-22 09:00 · 东南大学 · 体育馆")],
             "scanned": 2, "errors": []}, now=t0)
        task = r["tasks_created"][0]
        code, reg, _c = self._req(
            "POST", "/api/fair/ops/tasks/register", {"id": task["id"]},
            cookie=mt)
        self.assertEqual(code, 200)
        self.assertTrue(reg["created"])
        self.assertIsNone(reg["notify_error"])
        self.assertEqual(reg["notify"]["notified"], 1)
        self.assertEqual(reg["notify"]["recipients"], 1)
        new_eid = reg["event_id"]

        code, m, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu)
        self.assertEqual(code, 200)
        notes = [it for it in m["items"] if int(it["id"]) < 0]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["event_id"], new_eid)
        self.assertIn("新增双选会", notes[0]["title"])
        self.assertEqual(m["last_seq"], 0, "个人通知不得推进正序消息游标")
        code, m_b, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu_b)
        self.assertEqual([it for it in m_b["items"] if int(it["id"]) < 0], [])

        code, reg2, _c = self._req(
            "POST", "/api/fair/ops/tasks/register", {"id": task["id"]},
            cookie=mt)
        self.assertEqual(code, 200)
        self.assertFalse(reg2["created"])
        code, m2, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu)
        self.assertEqual(len([it for it in m2["items"]
                              if int(it["id"]) < 0]), 1)

        code, d, _c = self._req("POST", "/api/fair/notification-prefs",
                                {"new_event": False}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertFalse(d["new_event"])
        r2 = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "东南大学冬季双选会", date="2099-12-22"),
                       _ev("za", "河海大学冬季双选会", date="2099-12-24",
                           meta="2099-12-24 09:00 · 河海大学 · 体育馆")],
             "scanned": 3, "errors": []}, now=t0)
        task2 = r2["tasks_created"][0]
        code, reg3, _c = self._req(
            "POST", "/api/fair/ops/tasks/register", {"id": task2["id"]},
            cookie=mt)
        self.assertEqual(code, 200)
        self.assertEqual(reg3["notify"]["skipped"], "no_subscribers")
        code, m3, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu)
        self.assertEqual(len([it for it in m3["items"]
                              if int(it["id"]) < 0]), 1)


if __name__ == "__main__":
    unittest.main()
