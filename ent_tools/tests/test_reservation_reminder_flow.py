# -*- coding: utf-8 -*-
"""预约提醒/匹配结果触达链路隔离测试：不触碰活库与真实账号。"""
import json
import os
import sys
import tempfile
import threading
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
        self.e1 = auth_srv.add_event("南京大学冬季双选会", "南京大学", "2026-12-20")
        self.e2 = auth_srv.add_event("东南大学冬季双选会", "东南大学", "2026-12-22")

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old


class ReminderStoreTests(_IsoBase):
    def test_list_messages_any_cross_events_and_incremental(self):
        e3 = auth_srv.add_event("河海大学双选会", "河海大学", "2026-12-24")
        m1 = message_store.create_message(self.e1, "一", "a")
        m2 = message_store.create_message(self.e2, "二", "b")
        message_store.create_message(e3, "三", "c")
        got = message_store.list_messages_any([self.e1, self.e2])
        self.assertEqual([x["id"] for x in got], [m1["id"], m2["id"]])
        after = message_store.list_messages_any(
            [self.e1, self.e2], after=m1["id"])
        self.assertEqual([x["id"] for x in after], [m2["id"]])
        self.assertEqual(message_store.list_messages_any([]), [])

    def test_reminder_recipients_strict_reserved_and_multiple_reminders(self):
        RS.subscribe("u_res", self.e1)
        RS.set_new_event_pref("u_pref", True)
        RS.set_new_event_pref("u_off", False)
        m1 = message_store.create_message(self.e1, "提醒一", "正文一")
        out1 = RS.notify_reminder(self.e1, "提醒一", "正文一",
                                  message_id=m1["id"])
        self.assertEqual(out1["audience"], "reserved")
        self.assertEqual(out1["recipients"], 1)
        self.assertEqual(out1["notified"], 1)
        m2 = message_store.create_message(self.e1, "提醒二", "正文二")
        out2 = RS.notify_reminder(self.e1, "提醒二", "正文二",
                                  message_id=m2["id"])
        self.assertEqual(out2["recipients"], 1)
        self.assertEqual(out2["notified"], 1)
        self.assertEqual(len(RS.list_user_notifications("u_res")), 2)
        self.assertEqual(RS.list_user_notifications("u_pref"), [])
        self.assertEqual(RS.list_user_notifications("u_off"), [])

        # 只有显式的新场预约提醒才并入全局新场次订阅者。
        m3 = message_store.create_message(self.e1, "新场提醒", "正文三")
        out3 = RS.notify_reminder(self.e1, "新场提醒", "正文三",
                                  message_id=m3["id"], audience="new_event")
        self.assertEqual(out3["audience"], "new_event")
        self.assertEqual(out3["recipients"], 2)
        self.assertEqual(out3["notified"], 2)
        self.assertEqual(len(RS.list_user_notifications("u_pref")), 1)
        self.assertEqual(len(RS.list_user_notifications("u_res")), 3)
        self.assertEqual(RS.list_user_notifications("u_off"), [])
        with self.assertRaises(ValueError):
            RS.notify_reminder(self.e1, "x", "y", audience="bogus")


class ReminderApiTests(_IsoBase):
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
        for acc, role in (("stu_r1", "student"), ("stu_r2", "student"),
                          ("stu_r3", "student"), ("maint_r", "maintainer")):
            ok, err, _u = auth_srv.register(acc, "IsoPass123", acc,
                                            "测试大学", "测试专业")
            self.assertTrue(ok, err)
            self.assertEqual(auth_srv.set_role(acc, role), 1)
            self.cookies[acc] = self._login(acc)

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

    def test_new_event_task_sends_reservation_reminder_and_auto_registers(self):
        stu_pref = self.cookies["stu_r1"]
        stu_off = self.cookies["stu_r2"]
        maint = self.cookies["maint_r"]
        code, d, _ = self._req("POST", "/api/fair/notification-prefs",
                               {"new_event": True}, cookie=stu_pref)
        self.assertEqual(code, 200)
        self.assertTrue(d["new_event"])
        t0 = datetime(2026, 12, 17, 1, 0)
        OPS.apply_results(
            {"items": [_ev("z0", "已有场次")], "scanned": 1, "errors": []},
            now=t0)
        r = OPS.apply_results(
            {"items": [_ev("z0", "已有场次"),
                       _ev("z9", "南京邮电大学冬季双选会", date="2099-12-22",
                           meta="2099-12-22 09:00 · 南京邮电大学 · 体育馆")],
             "scanned": 2, "errors": []}, now=t0)
        task = r["tasks_created"][0]
        code, out, _ = self._req(
            "POST", "/api/fair/ops/tasks/reserve-remind", {"id": task["id"]},
            cookie=maint)
        self.assertEqual(code, 201, out)
        self.assertTrue(out["ok"])
        self.assertTrue(out["event_created"])
        self.assertEqual(out["notified"], 1)
        self.assertEqual(out["recipients"], 1)
        self.assertIn("预约提醒", out["item"]["title"])
        eid = out["event_id"]
        self.assertTrue(auth_srv.event_exists(eid))
        self.assertEqual(OPS.get_task(task["id"])["status"], "done")
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e1,
            cookie=stu_pref)
        self.assertEqual(code, 200)
        notes = [it for it in m["items"]
                 if int(it["id"]) < 0 and it["event_id"] == eid]
        self.assertEqual(len(notes), 1)
        self.assertIn("预约提醒", notes[0]["title"])
        self.assertEqual(notes[0]["kind"].split(":")[0], "reminder")
        code, m_off, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e1,
            cookie=stu_off)
        self.assertEqual(
            [it for it in m_off["items"]
             if int(it["id"]) < 0 and it["event_id"] == eid], [])
        code, d, _ = self._req(
            "POST", "/api/fair/ops/tasks/reserve-remind", {"id": task["id"]},
            cookie=maint)
        self.assertEqual(code, 400)

    def test_event_message_reaches_reservers_only_and_pref_excluded(self):
        stu_res = self.cookies["stu_r1"]
        stu_pref = self.cookies["stu_r2"]
        stu_plain = self.cookies["stu_r3"]
        maint = self.cookies["maint_r"]
        self._req("POST", "/api/fair/event-subscriptions",
                  {"event_id": self.e1, "action": "subscribe"}, cookie=stu_res)
        self._req("POST", "/api/fair/notification-prefs",
                  {"new_event": True}, cookie=stu_pref)
        code, out, _ = self._req(
            "POST", "/api/fair/messages",
            {"event_id": self.e1, "title": "场次提醒", "body": "请准时参加"},
            cookie=maint)
        self.assertEqual(code, 201, out)
        self.assertEqual(out["audience"], "reserved")
        self.assertEqual(out["recipients"], 1)
        self.assertEqual(out["notified"], 1)
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s" % self.e1, cookie=stu_res)
        titles = [it["title"] for it in m["items"]]
        self.assertEqual(titles.count("场次提醒"), 1, "默认场次视图不与公共消息重复")
        self.assertEqual(len([it for it in m["items"]
                              if it.get("kind") == "reserve_ack"]), 1)
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=stu_pref)
        self.assertEqual(code, 200)
        got = [it for it in m["items"]
               if int(it["id"]) < 0 and it["event_id"] == self.e1
               and it["title"] == "场次提醒"]
        self.assertEqual(got, [], "全局新场订阅者不应收到本场临时变更个人通知")
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s" % self.e2, cookie=stu_plain)
        self.assertEqual(m["items"], [])

        self._req("POST", "/api/fair/messages",
                  {"event_id": self.e1, "title": "第二次提醒", "body": "带好简历"},
                  cookie=maint)
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=stu_pref)
        titles = [it["title"] for it in m["items"]
                  if int(it["id"]) < 0 and it["event_id"] == self.e1]
        self.assertNotIn("场次提醒", titles)
        self.assertNotIn("第二次提醒", titles)
        pref_uid = auth_srv.user_by_account("stu_r2")["user_id"]
        pref_notes = RS.list_user_notifications(pref_uid)
        self.assertEqual([n for n in pref_notes
                          if str(n.get("kind") or "").startswith("reminder:")], [])
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=stu_res)
        pub = [it["title"] for it in m["items"]
               if int(it["id"]) > 0 and it["event_id"] == self.e1]
        self.assertEqual(pub.count("场次提醒"), 1)
        self.assertEqual(pub.count("第二次提醒"), 1)
        res_uid = auth_srv.user_by_account("stu_r1")["user_id"]
        res_notes = RS.list_user_notifications(res_uid)
        rem_titles = [n["title"] for n in res_notes
                      if str(n.get("kind") or "").startswith("reminder:")]
        self.assertEqual(rem_titles.count("场次提醒"), 1)
        self.assertEqual(rem_titles.count("第二次提醒"), 1)
        self.assertFalse(any(str(n.get("kind") or "").startswith("reminder:")
                             for n in pref_notes))

    def test_subscribe_existing_roster_no_early_match_ready(self):
        stu = self.cookies["stu_r1"]
        roster_store.set_names(self.e1, ["甲企业", "乙企业"], {}, {})
        code, d, _ = self._req(
            "POST", "/api/fair/event-subscriptions",
            {"event_id": self.e1, "action": "subscribe"}, cookie=stu)
        self.assertEqual(code, 200)
        self.assertTrue(d["subscribed"])
        uid = auth_srv.user_by_account("stu_r1")["user_id"]
        notes = RS.list_user_notifications(uid)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["kind"], "reserve_ack")
        self.assertFalse(any(str(n.get("kind") or "").startswith("match_ready")
                             for n in notes),
                         "预约成功不得提前发送匹配结果通知")
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=stu)
        got = [it for it in m["items"]
               if int(it["id"]) < 0 and it["event_id"] == self.e1]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["kind"], "reserve_ack")
        self.assertEqual(got[0]["category"], "reserve")
        self.assertNotIn("匹配结果已就绪", got[0]["title"])
        code, m, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s" % self.e2, cookie=stu)
        self.assertEqual([it for it in m["items"] if int(it["id"]) < 0], [])


if __name__ == "__main__":
    unittest.main()
