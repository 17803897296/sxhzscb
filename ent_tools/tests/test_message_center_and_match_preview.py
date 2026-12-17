# -*- coding: utf-8 -*-
"""消息中心展示/已读与匹配结果速览接口：隔离临时库测试（不触正式库、不重打分）。"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import auth_srv  # noqa: E402
import fair_server as S  # noqa: E402
import message_store  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402


def _cookie_from_headers(headers):
    for part in (headers.get_all("Set-Cookie") or []):
        kv = part.split(";", 1)[0].strip()
        if kv.startswith(auth_srv.COOKIE_NAME + "="):
            return kv
    return ""


class _Iso(unittest.TestCase):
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
        self.e1 = auth_srv.add_event("隔离场次一", "测试大学", "2026-12-20")
        self.e2 = auth_srv.add_event("隔离场次二", "另一大学", "2026-12-21")
        for acc, role in (("stu_a", "student"), ("maint_a", "maintainer")):
            ok, err, _u = auth_srv.register(acc, "IsoPass123", acc, "测试大学", "测试专业")
            self.assertTrue(ok, err)
            self.assertEqual(auth_srv.set_role(acc, role), 1)
        self.stu = self._login("stu_a")
        self.maint = self._login("maint_a")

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


class MessageCenterApiTest(_Iso):
    def test_messages_fields_and_read_state(self):
        code, sub = self._req("POST", "/api/fair/event-subscriptions", {
            "event_id": self.e1, "action": "subscribe"}, cookie=self.stu)
        self.assertEqual(code, 200, sub)
        code, out = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "入场地点变更",
            "body": "请从南门入场"}, cookie=self.maint)
        self.assertEqual(code, 201, out)
        pub_id = out["item"]["id"]
        code, got = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=self.stu)
        self.assertEqual(code, 200, got)
        self.assertTrue(got["has_unread_state"])
        # 预约时名单未出：订阅即写一条「已预约」个人通知，加公共消息共 2 条未读
        self.assertEqual(got["unread_count"], 2)
        acks = [it for it in got["items"] if it.get("kind") == "reserve_ack"]
        self.assertEqual(len(acks), 1)
        self.assertLess(int(acks[0]["id"]), 0)
        self.assertEqual(acks[0]["category"], "reserve")
        self.assertEqual(acks[0]["key"], "n:%d" % abs(int(acks[0]["id"])))
        self.assertTrue(acks[0]["title"].startswith("已预约"))
        items = [it for it in got["items"] if int(it["id"]) == pub_id]
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["category"], "notice")
        self.assertEqual(it["event_name"], "隔离场次一")
        self.assertEqual(it["school"], "测试大学")
        self.assertEqual(it["held_on"], "2026-12-20")
        self.assertEqual(it["place"], "")
        self.assertEqual(it["key"], "m:%d" % pub_id)
        self.assertFalse(it["read"])

        # 标记单条已读
        code, r = self._req("POST", "/api/fair/messages/read", {
            "event_id": self.e2, "scope": "all", "ids": [pub_id]}, cookie=self.stu)
        self.assertEqual(code, 200, r)
        self.assertEqual(r["marked"], 1)
        self.assertEqual(r["keys"], ["m:%d" % pub_id])
        code, got = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=self.stu)
        self.assertEqual(got["unread_count"], 1)
        self.assertFalse([x for x in got["items"]
                          if x.get("kind") == "reserve_ack"][0]["read"])

        # 非本人可见的场次消息（未预约的第三场）不能借 ids 标记
        e3 = auth_srv.add_event("隔离场次三", "第三大学", "2026-12-22")
        code, out2 = self._req("POST", "/api/fair/messages", {
            "event_id": e3, "title": "不相关场次提醒", "body": "x"},
            cookie=self.maint)
        hidden_id = out2["item"]["id"]
        for body in (
                {"event_id": self.e1, "ids": [hidden_id]},
                {"event_id": self.e2, "scope": "all", "ids": [hidden_id]}):
            code, r = self._req("POST", "/api/fair/messages/read", body,
                                cookie=self.stu)
            self.assertEqual(code, 200, r)
            self.assertEqual(r["marked"], 0, body)
        # all=True 只能标记可见的未读（此时是那条预约确认），不能顺手标隐藏消息
        code, r = self._req("POST", "/api/fair/messages/read", {
            "event_id": self.e2, "scope": "all", "all": True}, cookie=self.stu)
        self.assertEqual(code, 200, r)
        self.assertEqual(r["marked"], 1)
        self.assertNotIn("m:%d" % hidden_id, r["keys"])

        # 新消息后全部已读
        code, out3 = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "第二次提醒", "body": "带好学生证"},
            cookie=self.maint)
        self.assertEqual(code, 201)
        code, got = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=self.stu)
        self.assertEqual(got["unread_count"], 1)
        code, r = self._req("POST", "/api/fair/messages/read", {
            "event_id": self.e2, "scope": "all", "all": True}, cookie=self.stu)
        self.assertEqual(r["marked"], 1)
        code, got = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=self.stu)
        self.assertEqual(got["unread_count"], 0)
        # 不能借 all 标记其他场次不可见消息
        with repository.connect() as con:
            rows = con.execute(
                "SELECT item_key FROM fair_message_reads WHERE user_id=?",
                (auth_srv.user_by_account("stu_a")["user_id"],)).fetchall()
        keys = {r["item_key"] for r in rows}
        self.assertNotIn("m:%d" % hidden_id, keys)

        # 个人通知类别与负 id 规则保持
        uid = auth_srv.user_by_account("stu_a")["user_id"]
        reservation_store = S.reservation_store
        reservation_store.notify_reservers  # noqa: B018
        reservation_store.subscribe(uid, self.e1)
        reservation_store.notify_reminder(self.e1, "预约提醒：隔离场次一",
                                          "名单尚未公布", message_id=99)
        code, got = self._req(
            "GET", "/api/fair/messages?event_id=%s&scope=all" % self.e2,
            cookie=self.stu)
        rem = [x for x in got["items"] if x["title"].startswith("预约提醒")]
        self.assertEqual(len(rem), 1)
        self.assertLess(int(rem[0]["id"]), 0)
        self.assertEqual(rem[0]["kind"], "reminder:99")
        self.assertEqual(rem[0]["category"], "reserve")
        self.assertEqual(rem[0]["key"], "n:%d" % abs(int(rem[0]["id"])))
        self.assertFalse(rem[0]["read"])

    def test_read_requires_login(self):
        code, out = self._req("POST", "/api/fair/messages/read", {"all": True})
        self.assertEqual(code, 401)

    def test_meta_place_parsing(self):
        self.assertEqual(
            S._place_from_meta("2099-12-22 09:00 · 南京邮电大学 · 体育馆",
                               "南京邮电大学"), "体育馆")
        self.assertEqual(
            S._place_from_meta("2099-12-22 · 南京大学 · 江宁校区体育馆 · 体育馆",
                               "南京大学"), "江宁校区体育馆 · 体育馆")
        self.assertEqual(S._place_from_meta("", "x"), "")
        self.assertEqual(
            S._when_from_meta("2099-12-22 09:00 · 南京大学 · 体育馆", "2099-12-22"),
            "2099-12-22 09:00")


class MatchPreviewTest(_Iso):
    def _fake_rows(self):
        base = {"booth": "A01", "state": "hit", "hits": ["工艺工程师"],
                "intent_matches_backend": [{"intent": "工艺工程师",
                                            "job": "工艺工程师"}],
                "infer_matches_backend": [], "biz_recheck": {}}
        rows = []
        for i in range(7):
            r = dict(base)
            r.update({"name": "企业%d" % (i + 1), "booth": "A%02d" % (i + 1),
                      "score": 90 - i, "hits": ["岗位%d" % (i + 1)]})
            rows.append(r)
        # 第 3 条（原序）是主营业务无关：不进榜
        rows[2] = dict(rows[2], biz_fit={"fit": "no"}, state="hit")
        # 第 4 条改为推断命中：只能显示带提示的推断岗
        rows[3] = {"name": "企业4", "booth": "", "score": 80, "state": "inferred",
                   "hits": [], "intent_matches_backend": [],
                   "infer_matches_backend": [{"intent": "研发",
                                              "job": "推断岗A"}],
                   "biz_recheck": {}, "biz_fit": {}}
        # 第 5 条无分值、无展位
        rows[4] = {"name": "企业5", "booth": "", "score": None, "state": "hit",
                   "hits": ["岗位5"], "intent_matches_backend": [],
                   "infer_matches_backend": [], "biz_recheck": {}}
        return rows

    def _fake_payload(self, rows=None, pending=False, count=11):
        return {
            "ok": True,
            "rows": rows if rows is not None else self._fake_rows(),
            "roster": {"count": count, "pending": pending},
        }

    def _with_profile(self, payload=None, calls=None):
        prof = {"event_id": self.e1, "updated_at": "2026-12-17 10:00:00",
                "persona": "", "completeness": 80, "document": {"fair_id": self.e1}}

        def fake_get_profile(uid, event_id=None):
            return prof if event_id == self.e1 else None

        def fake_payload(user, eid):
            if calls is not None:
                calls.append((user["user_id"], eid))
            if isinstance(payload, Exception):
                raise payload
            return payload

        return (mock.patch.object(S.auth_srv, "get_profile", side_effect=fake_get_profile),
                mock.patch.object(S, "_user_payload", side_effect=fake_payload))

    def test_auth_and_validation(self):
        code, out = self._req("GET", "/api/fair/match-preview?event_id=" + self.e1)
        self.assertEqual(code, 401, out)
        code, out = self._req("GET", "/api/fair/match-preview?event_id=EV-NOPE",
                              cookie=self.stu)
        self.assertEqual(code, 400, out)
        # 未画像：不计算、状态明确
        code, out = self._req("GET", "/api/fair/match-preview?event_id=" + self.e1,
                              cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["status"], "profile_missing")
        self.assertEqual(out["items"], [])
        self.assertEqual(out["event"]["name"], "隔离场次一")

    def test_ready_order_top5_and_fields(self):
        calls = []
        p1, p2 = self._with_profile(self._fake_payload(), calls)
        with p1, p2:
            code, out = self._req(
                "GET", "/api/fair/match-preview?event_id=" + self.e1,
                cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["status"], "ready")
        self.assertEqual(out["total_companies"], 11)
        self.assertEqual(out["matched_total"], 6)
        self.assertTrue(out["has_more"])
        names = [it["name"] for it in out["items"]]
        # 保持原序，剔除 off-rank，不按示例分重排
        self.assertEqual(names, ["企业1", "企业2", "企业4", "企业5", "企业6"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], self.e1)
        first = out["items"][0]
        self.assertEqual(first["rank"], 1)
        self.assertEqual(first["score"], 90)
        self.assertEqual(first["score_type"], "composite")
        self.assertEqual(first["booth"], "A01")
        self.assertEqual(first["job"]["title"], "岗位1")
        self.assertEqual(first["job"]["inferred"], False)
        self.assertLessEqual(len(first["tags"]), 3)
        self.assertEqual(first["tags"][0], "明确对口")
        inf = out["items"][2]
        self.assertTrue(inf["inferred"])
        self.assertEqual(inf["job"]["title"], "推断岗A")
        self.assertTrue(inf["job"]["inferred"])
        self.assertIn("推断岗位", inf["tags"])
        self.assertIn("现场", inf["job"]["note"])
        self.assertNotIn("模型", inf["job"]["note"])
        self.assertEqual(inf["booth"], "")
        fifth = out["items"][3]
        self.assertIsNone(fifth["score"])
        self.assertEqual(fifth["score_type"], "")
        # 不泄露内部调试字段
        blob = json.dumps(out, ensure_ascii=False)
        for bad in ("intent_matches_backend", "biz_recheck", "decision", "rank_tier"):
            self.assertNotIn(bad, blob)

    def test_few_results_and_no_more(self):
        rows = self._fake_rows()[:2]
        p1, p2 = self._with_profile(self._fake_payload(rows=rows, count=5))
        with p1, p2:
            code, out = self._req(
                "GET", "/api/fair/match-preview?event_id=" + self.e1,
                cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["status"], "ready")
        self.assertEqual(len(out["items"]), 2)
        self.assertEqual(out["total_companies"], 5)
        self.assertEqual(out["matched_total"], 2)
        self.assertFalse(out["has_more"])

    def test_generating_and_empty(self):
        p1, p2 = self._with_profile(
            self._fake_payload(rows=[], pending=True, count=9))
        with p1, p2:
            code, out = self._req(
                "GET", "/api/fair/match-preview?event_id=" + self.e1,
                cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["status"], "generating")
        self.assertEqual(out["items"], [])
        self.assertEqual(out["total_companies"], 9)
        p1, p2 = self._with_profile(
            self._fake_payload(rows=[], pending=False, count=9))
        with p1, p2:
            code, out = self._req(
                "GET", "/api/fair/match-preview?event_id=" + self.e1,
                cookie=self.stu)
        self.assertEqual(out["status"], "empty")
        self.assertFalse(out["has_more"])

    def test_event_isolated_and_error_status(self):
        # e2 无画像，e1 有画像：不跨场次
        p1, p2 = self._with_profile(self._fake_payload())
        with p1, p2:
            code, a = self._req("GET", "/api/fair/match-preview?event_id=" + self.e1,
                                cookie=self.stu)
            code2, b = self._req("GET", "/api/fair/match-preview?event_id=" + self.e2,
                                 cookie=self.stu)
        self.assertEqual(code, 200)
        self.assertEqual(code2, 200)
        self.assertEqual(a["status"], "ready")
        self.assertEqual(b["status"], "profile_missing")
        self.assertEqual(b["event"]["name"], "隔离场次二")
        # 计算异常 → 500 且不暴露内部细节
        p1, p2 = self._with_profile(RuntimeError("secret internal detail"))
        with p1, p2:
            code, out = self._req(
                "GET", "/api/fair/match-preview?event_id=" + self.e1,
                cookie=self.stu)
        self.assertEqual(code, 500, out)
        self.assertNotIn("secret", json.dumps(out, ensure_ascii=False))

    def test_primary_job_rules(self):
        hit = {"state": "hit", "hits": ["真实岗"],
               "decision": {"matched_jobs": ["次选岗"]},
               "infer_matches_backend": [{"job": "推断岗"}]}
        job = S._preview_primary_job(hit)
        self.assertEqual(job["title"], "真实岗")
        self.assertFalse(job["inferred"])
        hit2 = {"state": "hit", "hits": [],
                "decision": {"matched_jobs": ["决策岗"]},
                "intent_matches_backend": [{"job": "意向岗"}]}
        self.assertEqual(S._preview_primary_job(hit2)["title"], "决策岗")
        inferred = {"state": "inferred", "hits": ["不应展示"],
                    "decision": {"matched_jobs": ["也不应展示"]},
                    "infer_matches_backend": [{"job": "推断岗"}]}
        job = S._preview_primary_job(inferred)
        self.assertEqual(job["title"], "推断岗")
        self.assertTrue(job["inferred"])
        self.assertIsNone(S._preview_primary_job(
            {"state": "inferred", "hits": [], "decision": {},
             "infer_matches_backend": []}))
        # 真实 payload 行可能把命中状态放在 decision.state，而非行顶层 state
        real = {"hits": ["研发员"], "infer_matches_backend": [],
                "decision": {"state": "hit", "matched_jobs": ["研发员"]}}
        job = S._preview_primary_job(real)
        self.assertEqual(job["title"], "研发员")
        self.assertFalse(job["inferred"])
        self.assertEqual(S._preview_fit_label(real), "明确对口")
        inf_real = {"hits": [], "infer_matches_backend": [{"job": "推断岗"}],
                    "decision": {"state": "inferred", "matched_jobs": []}}
        self.assertEqual(S._preview_fit_label(inf_real), "推断命中")
        self.assertTrue(S._preview_primary_job(inf_real)["inferred"])


class EventRosterApiTest(_Iso):
    def test_auth_and_bad_event(self):
        code, out = self._req("GET", "/api/fair/event-roster?event_id=" + self.e1)
        self.assertEqual(code, 401, out)
        code, out = self._req("GET", "/api/fair/event-roster?event_id=EV-NOPE",
                              cookie=self.stu)
        self.assertEqual(code, 400, out)

    def test_empty_and_ordered_roster_with_booth(self):
        code, out = self._req("GET", "/api/fair/event-roster?event_id=" + self.e1,
                              cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["event"]["name"], "隔离场次一")
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["items"], [])

        roster_store.set_names(
            self.e1, ["甲公司", "乙公司", "丙公司"],
            meta={"甲公司": {"booth": "A01"}, "丙公司": {"booth": "B02"}})
        code, out = self._req("GET", "/api/fair/event-roster?event_id=" + self.e1,
                              cookie=self.stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["total"], 3)
        self.assertEqual(out["items"], [
            {"name": "甲公司", "booth": "A01"},
            {"name": "乙公司", "booth": ""},
            {"name": "丙公司", "booth": "B02"},
        ])
        self.assertEqual(out["event_id"], self.e1)
        blob = json.dumps(out, ensure_ascii=False)
        for bad in ("headcount", "application", "positions_json"):
            self.assertNotIn(bad, blob)
        # 场次隔离：另一场仍为空名单
        code, out2 = self._req("GET", "/api/fair/event-roster?event_id=" + self.e2,
                               cookie=self.stu)
        self.assertEqual(code, 200, out2)
        self.assertEqual(out2["total"], 0)


if __name__ == "__main__":
    unittest.main()
