# -*- coding: utf-8 -*-
"""维护者运营自动化（fair_ops）：基线 / 变化待办 / 幂等 / 来源告警 / 提醒发送 / API 权限。"""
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


def _notice(url, title, date="2026-12-16", source="南京大学就业网"):
    return {"kind": "notice", "title": title, "url": url, "source": source,
            "meta": date + " · 公告", "date": date}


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

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old


class OpsDiffTests(_IsoBase):
    def test_baseline_seeds_snapshots_and_only_flags_upcoming_final(self):
        now = datetime(2026, 12, 16, 1, 0)
        got = {"scanned": 4, "errors": [], "items": [
            _ev("z1", "进行中场次", state="rolling", n=30),
            _ev("z2", "已定稿场次", state="final", n=111,
                final_basis="announcement_list", signup_deadline="2026-12-15 18:00"),
            _ev("z3", "往期已定稿", date="2026-12-01", state="final", n=80,
                final_basis="announcement_list"),
            _notice("https://example.com/n1", "某双选会公告"),
        ]}
        res = OPS.apply_results(got, now=now)
        self.assertTrue(res["baseline"])
        self.assertEqual([t["kind"] for t in res["tasks_created"]], ["roster_final"])
        t = res["tasks_created"][0]
        self.assertIn("z2", t["event_ref"])
        self.assertEqual(t["payload"]["roster_count"], 111)
        self.assertIn("名单已定稿", t["payload"]["reminder"]["title"])
        self.assertLessEqual(len(t["payload"]["reminder"]["title"]), 80)
        self.assertLessEqual(len(t["payload"]["reminder"]["body"]), 500)
        ov = OPS.get_overview()
        self.assertEqual(ov["open_count"], 1)
        self.assertEqual(len(ov["events"]), 3)
        z2 = [e for e in ov["events"] if e["zphid"] == "z2"][0]
        self.assertEqual(z2["roster_state"], "final")
        self.assertEqual(z2["state_label"], "名单已定稿")
        self.assertEqual(ov["health"]["last_patrol_at"], "2026-12-16 01:00:00")
        self.assertTrue(ov["health"]["last_ok"])
        self.assertFalse(ov["health"]["baseline"] is False)

    def test_rolling_to_final_creates_task_once(self):
        t0 = datetime(2026, 12, 16, 1, 0)
        OPS.apply_results(
            {"items": [_ev("z1", "南大双选会", state="rolling", n=20)],
             "scanned": 1, "errors": []}, now=t0)
        got = {"items": [_ev("z1", "南大双选会", state="final", n=111,
                             final_basis="announcement_list",
                             signup_deadline="2026-12-15 18:00")],
               "scanned": 1, "errors": []}
        r1 = OPS.apply_results(got, now=datetime(2026, 12, 16, 2, 0))
        self.assertFalse(r1["baseline"])
        self.assertEqual(len(r1["tasks_created"]), 1)
        task = r1["tasks_created"][0]
        self.assertEqual(task["kind"], "roster_final")
        self.assertIn("名单更新中 → 名单已定稿", task["detail"])
        self.assertIn("111", task["detail"])
        self.assertIn("2026-12-15 18:00", task["detail"])
        r2 = OPS.apply_results(got, now=datetime(2026, 12, 16, 3, 0))
        self.assertEqual(r2["tasks_created"], [])
        self.assertEqual(len(OPS.list_tasks("open")), 1)
        snaps = OPS.get_overview()["events"]
        self.assertEqual(snaps[0]["roster_count"], 111)
        self.assertEqual(snaps[0]["updated_at"], "2026-12-16 03:00:00")

    def test_new_event_and_fair_notice_after_baseline(self):
        t0 = datetime(2026, 12, 16, 1, 0)
        OPS.apply_results(
            {"items": [_ev("z0", "已有场次", state="rolling", n=3)],
             "scanned": 1, "errors": []}, now=t0)
        got = {"scanned": 4, "errors": [], "items": [
            _ev("z0", "已有场次", state="rolling", n=3),
            _ev("z9", "新场次", date="2026-12-22", state="rolling", n=5),
            _ev("z10", "已过期新发现", date="2026-12-10", state="rolling", n=5),
            _notice("https://example.com/n2", "关于举办冬季双选会的通知"),
            _notice("https://example.com/n3", "就业指导讲座通知"),
        ]}
        r = OPS.apply_results(got, now=t0)
        self.assertFalse(r["baseline"])
        kinds = sorted(t["kind"] for t in r["tasks_created"])
        self.assertEqual(kinds, ["new_event", "new_notice"])
        new_event = [t for t in r["tasks_created"] if t["kind"] == "new_event"][0]
        self.assertIn("z9", new_event["event_ref"])
        self.assertIn("发现新场次", new_event["title"])
        new_notice = [t for t in r["tasks_created"] if t["kind"] == "new_notice"][0]
        self.assertIn("n2", new_notice["payload"]["url"])
        self.assertNotIn("reminder", new_notice["payload"])
        r2 = OPS.apply_results(got, now=t0)
        self.assertEqual(r2["tasks_created"], [])

    def test_source_alert_created_once_per_day_and_auto_closed_on_recovery(self):
        t = datetime(2026, 12, 16, 1, 0)
        r1 = OPS.apply_results(
            {"items": [_ev("z1", "场次一")], "scanned": 0,
             "errors": ["91job双选会失败：timed out"]}, now=t)
        self.assertEqual([x["kind"] for x in r1["tasks_created"]], ["source_alert"])
        r2 = OPS.apply_results(
            {"items": [_ev("z1", "场次一")], "scanned": 0,
             "errors": ["91job双选会失败：timed out", "南大失败"]}, now=t)
        self.assertEqual(r2["tasks_created"], [])
        tasks = OPS.list_tasks("open")
        self.assertEqual(len(tasks), 1)
        self.assertIn("南大失败", tasks[0]["detail"])
        self.assertEqual(tasks[0]["kind"], "source_alert")
        r3 = OPS.apply_results(
            {"items": [_ev("z1", "场次一")], "scanned": 1, "errors": []},
            now=datetime(2026, 12, 16, 2, 0))
        self.assertEqual(r3["alerts_closed"], 1)
        self.assertEqual(OPS.list_tasks("open"), [])
        done = OPS.list_tasks("done")
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["kind"], "source_alert")
        self.assertEqual(done[0]["closed_at"], "2026-12-16 02:00:00")

    def test_close_task_transitions_and_validation(self):
        OPS.apply_results(
            {"items": [_ev("z1", "定稿场次", state="final", n=5,
                           final_basis="announcement_list")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        tid = OPS.list_tasks("open")[0]["id"]
        r1 = OPS.close_task(tid, "dismissed")
        self.assertTrue(r1["changed"])
        self.assertEqual(r1["task"]["status"], "dismissed")
        r2 = OPS.close_task(tid, "done")
        self.assertFalse(r2["changed"])
        self.assertEqual(r2["task"]["status"], "dismissed")
        self.assertIsNone(OPS.close_task(99999))
        with self.assertRaises(ValueError):
            OPS.close_task(tid, "bogus")

    def test_send_task_reminder_requires_event_and_closes_task(self):
        eid = auth_srv.add_event("隔离场次", "测试大学", "2026-12-20")
        OPS.apply_results(
            {"items": [_ev("z1", "南京大学冬季双选会", state="final", n=88,
                           final_basis="announcement_list")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        task = OPS.list_tasks("open")[0]
        with self.assertRaises(ValueError):
            OPS.send_task_reminder(task["id"], "NO-SUCH-EVENT")
        with self.assertRaises(LookupError):
            OPS.send_task_reminder(9999, eid)
        item = OPS.send_task_reminder(task["id"], eid, created_by="u1",
                                      created_by_name="维护者")
        self.assertEqual(item["event_id"], eid)
        self.assertIn("名单已定稿", item["title"])
        self.assertEqual(item["sender"], "维护者")
        msgs = message_store.list_messages(eid)
        self.assertEqual(len(msgs), 1)
        self.assertIn("88", msgs[0]["body"])
        self.assertEqual(OPS.get_task(task["id"])["status"], "done")
        with self.assertRaises(ValueError):
            OPS.send_task_reminder(task["id"], eid)

    def test_task_without_draft_cannot_send_reminder(self):
        eid = auth_srv.add_event("隔离场次", "测试大学", "2026-12-20")
        OPS.apply_results(
            {"items": [_ev("z0", "已有场次")], "scanned": 1, "errors": []},
            now=datetime(2026, 12, 16, 1, 0))
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "新场次", date="2026-12-22")],
             "scanned": 2, "errors": []}, now=datetime(2026, 12, 16, 2, 0))
        tid = r["tasks_created"][0]["id"]
        with self.assertRaises(ValueError) as cm:
            OPS.send_task_reminder(tid, eid)
        self.assertIn("没有可发送的提醒草稿", str(cm.exception))

    def test_patrol_now_records_exception_as_source_alert(self):
        def boom(_kw):
            raise RuntimeError("network down")

        res = OPS.patrol_now("", now=datetime(2026, 12, 16, 1, 0), searcher=boom)
        self.assertFalse(res["ok"])
        self.assertEqual([t["kind"] for t in res["tasks_created"]], ["source_alert"])
        ov = OPS.get_overview()
        self.assertFalse(ov["health"]["last_ok"])
        self.assertIn("network down", ov["health"]["last_errors"][0])

    def test_format_report_lists_health_tasks_and_events(self):
        OPS.apply_results(
            {"items": [_ev("z1", "定稿场次", state="final", n=12,
                           final_basis="announcement_list")],
             "scanned": 1, "errors": []}, now=datetime(2026, 12, 16, 1, 0))
        text = OPS.format_report()
        self.assertIn("最近巡检", text)
        self.assertIn("待办（1）", text)
        self.assertIn("名单已定稿：定稿场次", text)
        self.assertIn("[final]", text)
        self.assertIn("12 家", text)


class OpsApiE2ETest(_IsoBase):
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
        self.e1 = auth_srv.add_event("隔离场次", "测试大学", "2026-12-20")
        self.cookies = {}
        for acc, role in (("stu_ops", "student"), ("maint_ops", "maintainer")):
            ok, err, _u = auth_srv.register(acc, "IsoPass123", acc,
                                            "测试大学", "测试专业")
            self.assertTrue(ok, err)
            self.assertEqual(auth_srv.set_role(acc, role), 1)
            self.cookies[role] = self._login(acc)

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

    def test_ops_endpoints_require_maintainer_and_full_flow(self):
        fixture = {"scanned": 1, "errors": [], "items": [
            _ev("z1", "南京大学冬季双选会", state="final", n=66,
                final_basis="announcement_list")]}
        code, _d, _c = self._req("GET", "/api/fair/ops")
        self.assertEqual(code, 401)
        code, _d, _c = self._req("GET", "/api/fair/ops",
                                 cookie=self.cookies["student"])
        self.assertEqual(code, 403)
        code, _d, _c = self._req("POST", "/api/fair/ops/patrol", {},
                                 cookie=self.cookies["student"])
        self.assertEqual(code, 403)
        code, _d, _c = self._req("POST", "/api/fair/ops/tasks/remind",
                                 {"id": 1, "event_id": self.e1},
                                 cookie=self.cookies["student"])
        self.assertEqual(code, 403)

        with mock.patch.object(OPS.fair_notices, "run_search",
                               return_value=fixture):
            code, d, _c = self._req("POST", "/api/fair/ops/patrol", {},
                                    cookie=self.cookies["maintainer"])
            self.assertEqual(code, 200)
            self.assertTrue(d["ok"])
            for _ in range(100):
                code, ov, _c = self._req("GET", "/api/fair/ops",
                                         cookie=self.cookies["maintainer"])
                if not ov["patrol"]["busy"]:
                    break
                time.sleep(0.05)
        self.assertEqual(code, 200)
        self.assertFalse(ov["patrol"]["busy"])
        self.assertEqual(ov["open_count"], 1)
        task = ov["tasks"][0]
        self.assertEqual(task["kind"], "roster_final")
        self.assertEqual(ov["health"]["last_patrol_at"] != "", True)
        self.assertEqual(len(ov["events"]), 1)

        code, d, _c = self._req(
            "POST", "/api/fair/ops/tasks/remind",
            {"id": task["id"], "event_id": self.e1},
            cookie=self.cookies["maintainer"])
        self.assertEqual(code, 201)
        self.assertIn("名单已定稿", d["item"]["title"])
        code, m, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1,
            cookie=self.cookies["student"])
        self.assertEqual(code, 200)
        self.assertEqual(len(m["items"]), 1)
        self.assertIn("名单已定稿", m["items"][0]["title"])
        code, ov, _c = self._req("GET", "/api/fair/ops",
                                 cookie=self.cookies["maintainer"])
        self.assertEqual(ov["open_count"], 0)

        OPS.apply_results(
            {"items": fixture["items"] + [
                _ev("z2", "东南大学双选会", state="final", n=40,
                    final_basis="announcement_list")],
             "scanned": 2, "errors": []}, now=datetime(2026, 12, 16, 4, 0))
        code, ov, _c = self._req("GET", "/api/fair/ops",
                                 cookie=self.cookies["maintainer"])
        tid = ov["tasks"][0]["id"]
        self.assertEqual(ov["tasks"][0]["kind"], "roster_final")
        code, d, _c = self._req(
            "POST", "/api/fair/ops/tasks/close",
            {"id": 99999, "status": "done"},
            cookie=self.cookies["maintainer"])
        self.assertEqual(code, 404)
        code, d, _c = self._req(
            "POST", "/api/fair/ops/tasks/close",
            {"id": tid, "status": "dismissed"},
            cookie=self.cookies["maintainer"])
        self.assertEqual(code, 200)
        self.assertTrue(d["changed"])
        self.assertEqual(d["task"]["status"], "dismissed")
        code, d, _c = self._req(
            "POST", "/api/fair/ops/tasks/close",
            {"id": tid, "status": "done"},
            cookie=self.cookies["maintainer"])
        self.assertEqual(code, 200)
        self.assertFalse(d["changed"])
        code, d, _c = self._req(
            "POST", "/api/fair/ops/tasks/close",
            {"id": tid, "status": "bogus"},
            cookie=self.cookies["maintainer"])
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
