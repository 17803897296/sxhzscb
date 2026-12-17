# -*- coding: utf-8 -*-
"""维护者 → 学生端站内提醒端到端：隔离临时库 + 真实 Handler/auth_srv/message_store。"""
import json
import os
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

import auth_srv  # noqa: E402
import fair_server as S  # noqa: E402
import message_store  # noqa: E402
import repository  # noqa: E402


def _cookie_from_headers(headers):
    for part in (headers.get_all("Set-Cookie") or []):
        kv = part.split(";", 1)[0].strip()
        if kv.startswith(auth_srv.COOKIE_NAME + "="):
            return kv
    return ""


class MaintainerMessagesE2ETest(unittest.TestCase):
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
        # 隔离保护：任何请求前确认所有写路径都指向临时目录
        self.assertTrue(os.path.abspath(repository.LIVE_DB).startswith(self.td.name))
        self.assertTrue(os.path.abspath(auth_srv.DB).startswith(self.td.name))
        auth_srv.init()
        self.e1 = auth_srv.add_event("隔离测试场次一", "测试大学", "2026-12-20")
        self.e2 = auth_srv.add_event("隔离测试场次二", "测试大学", "2026-12-21")
        self.accounts = {}
        for acc, role, nick in (
                ("stu_iso", "student", "测试学生"),
                ("rev_iso", "reviewer", "测试审核员"),
                ("maint_iso", "maintainer", "测试维护者"),
                ("admin_iso", "admin", "测试管理员")):
            ok, err, _u = auth_srv.register(acc, "IsoPass123", nick, "测试大学", "测试专业")
            self.assertTrue(ok, err)
            self.assertEqual(auth_srv.set_role(acc, role), 1)
            self.accounts[acc] = self._login(acc)

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old

    def _req(self, method, path, body=None, cookie="", raw=None):
        data = raw
        if data is None and body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8")), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8")), e.headers

    def _login(self, account, password="IsoPass123"):
        code, out, headers = self._req(
            "POST", "/api/auth/login", {"account": account, "password": password})
        self.assertEqual(code, 200, out)
        cookie = _cookie_from_headers(headers)
        self.assertTrue(cookie.startswith(auth_srv.COOKIE_NAME + "="), headers)
        return cookie

    def test_auth_matrix_and_send_read_flow(self):
        anon = ""
        stu = self.accounts["stu_iso"]
        rev = self.accounts["rev_iso"]
        maint = self.accounts["maint_iso"]
        admin = self.accounts["admin_iso"]

        # 匿名：读/发都必须 401
        code, out, _ = self._req("GET", "/api/fair/messages?event_id=" + self.e1)
        self.assertEqual(code, 401, out)
        code, out, _ = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "匿名", "body": "x"}, cookie=anon)
        self.assertEqual(code, 401, out)

        # 学生 / 审核员：不能发送
        for cookie, label in ((stu, "学生"), (rev, "审核员")):
            code, out, _ = self._req("POST", "/api/fair/messages", {
                "event_id": self.e1, "title": "越权", "body": "x"}, cookie=cookie)
            self.assertEqual(code, 403, (label, out))

        # 维护者发送成功并写库
        code, out, _ = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "集合提醒", "body": "13:30 在体育馆东门集合"},
            cookie=maint)
        self.assertEqual(code, 201, out)
        item = out["item"]
        self.assertEqual(item["event_id"], self.e1)
        self.assertEqual(item["title"], "集合提醒")
        self.assertEqual(item["body"], "13:30 在体育馆东门集合")
        self.assertEqual(item["sender"], "测试维护者")
        self.assertGreater(item["seq"], 0)
        first_seq = item["seq"]

        # 管理员同样具备维护者权限
        code, out2, _ = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "管理员提醒", "body": "请带好简历"},
            cookie=admin)
        self.assertEqual(code, 201, out2)
        self.assertGreater(out2["item"]["seq"], first_seq)

        # 学生按场次读取：按序拿到两条；跨场 E2 为空
        code, got, _ = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e1, cookie=stu)
        self.assertEqual(code, 200, got)
        self.assertEqual([it["title"] for it in got["items"]], ["集合提醒", "管理员提醒"])
        self.assertEqual(got["last_seq"], out2["item"]["seq"])
        code, other, _ = self._req(
            "GET", "/api/fair/messages?event_id=" + self.e2, cookie=stu)
        self.assertEqual(code, 200, other)
        self.assertEqual(other["items"], [])
        self.assertEqual(other["last_seq"], 0)

        # 增量：after=last_seq 无新消息；再来一条只返回新消息
        code, inc, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&after=%d" % (self.e1, got["last_seq"]),
            cookie=stu)
        self.assertEqual(code, 200, inc)
        self.assertEqual(inc["items"], [])
        code, out3, _ = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "第三条", "body": "新增"},
            cookie=maint)
        self.assertEqual(code, 201, out3)
        code, inc2, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&after=%d" % (self.e1, got["last_seq"]),
            cookie=stu)
        self.assertEqual(code, 200, inc2)
        self.assertEqual([it["title"] for it in inc2["items"]], ["第三条"])

        # 入库核对
        rows = message_store.list_messages(self.e1, after=0, limit=50)
        self.assertEqual(len(rows), 3)

    def test_validation_and_event_guards(self):
        maint = self.accounts["maint_iso"]
        stu = self.accounts["stu_iso"]
        bad_cases = [
            ({"event_id": self.e1, "title": "", "body": "x"}, "空标题"),
            ({"event_id": self.e1, "title": "   ", "body": "x"}, "空白标题"),
            ({"event_id": self.e1, "title": "题" * 81, "body": "x"}, "标题超长"),
            ({"event_id": self.e1, "title": "正常", "body": "文" * 501}, "正文超长"),
            ({"event_id": "EV-NOT-EXIST", "title": "正常", "body": "x"}, "不存在场次"),
        ]
        for body, label in bad_cases:
            code, out, _ = self._req("POST", "/api/fair/messages", body, cookie=maint)
            self.assertEqual(code, 400, (label, out))

        # 边界长度允许
        code, ok, _ = self._req("POST", "/api/fair/messages", {
            "event_id": self.e1, "title": "题" * 80, "body": "文" * 500}, cookie=maint)
        self.assertEqual(code, 201, ok)
        self.assertEqual(len(ok["item"]["title"]), 80)
        self.assertEqual(len(ok["item"]["body"]), 500)

        # 学生读取：场次不存在 / 参数非法 → 400
        code, out, _ = self._req(
            "GET", "/api/fair/messages?event_id=EV-NOT-EXIST", cookie=stu)
        self.assertEqual(code, 400, out)
        code, out, _ = self._req(
            "GET", "/api/fair/messages?event_id=%s&after=abc" % self.e1, cookie=stu)
        self.assertEqual(code, 400, out)

        # 省略 event_id 时默认读取当前场次（最新 open），不泄漏别的场次
        code, out, _ = self._req("GET", "/api/fair/messages", cookie=stu)
        self.assertEqual(code, 200, out)
        self.assertEqual(out["event_id"], auth_srv.default_event_id())


if __name__ == "__main__":
    unittest.main()
