# -*- coding: utf-8 -*-
"""企业端用户数据库赋予权限：隔离临时库 + 真实 Handler/auth_srv。"""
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
import repository  # noqa: E402


def _cookie_from_headers(headers):
    for part in (headers.get_all("Set-Cookie") or []):
        kv = part.split(";", 1)[0].strip()
        if kv.startswith(auth_srv.COOKIE_NAME + "="):
            return kv
    return ""


class UserRoleAdminE2ETest(unittest.TestCase):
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
        self.assertTrue(os.path.abspath(repository.LIVE_DB).startswith(self.td.name))
        self.assertTrue(os.path.abspath(auth_srv.DB).startswith(self.td.name))
        auth_srv.init()
        self.event = auth_srv.add_event("隔离测试场次", "测试大学", "2026-12-20")
        for acc, role, nick in (
                ("stu_iso", "student", "测试学生"),
                ("stu2_iso", "student", "测试学生二"),
                ("rev_iso", "reviewer", "测试审核员"),
                ("maint_iso", "maintainer", "测试维护者"),
                ("admin_iso", "admin", "测试管理员"),
                ("admin2_iso", "admin", "测试管理员二")):
            ok, err, u = auth_srv.register(acc, "IsoPass123", nick, "测试大学", "测试专业")
            self.assertTrue(ok, err)
            if role != "student":
                self.assertEqual(auth_srv.set_role(acc, role), 1)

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

    def _role_of(self, account):
        u = auth_srv.user_by_account(account)
        return u["role"] if u else None

    def _uid(self, account):
        return auth_srv.user_by_account(account)["user_id"]

    def _login_cookie(self, account):
        data = json.dumps({"account": account, "password": "IsoPass123"}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/auth/login" % self.port, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=5) as r:
            cookie = _cookie_from_headers(r.headers)
            self.assertTrue(cookie.startswith(auth_srv.COOKIE_NAME + "="))
            return cookie

    def test_guards_and_validation(self):
        anon = ""
        stu = self._login_cookie("stu_iso")
        rev = self._login_cookie("rev_iso")
        maint = self._login_cookie("maint_iso")

        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "maintainer"}, cookie=anon)
        self.assertEqual(code, 401, out)
        for cookie, label in ((stu, "学生"), (rev, "审核员")):
            code, out = self._req("POST", "/api/fair/users/role", {
                "account": "stu2_iso", "role": "maintainer"}, cookie=cookie)
            self.assertEqual(code, 403, (label, out))
        self.assertEqual(self._role_of("stu2_iso"), "student")

        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "superuser"}, cookie=maint)
        self.assertEqual(code, 400, out)
        code, out = self._req("POST", "/api/fair/users/role", {
            "role": "maintainer"}, cookie=maint)
        self.assertEqual(code, 400, out)
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "no_such_user", "role": "maintainer"}, cookie=maint)
        self.assertEqual(code, 404, out)
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "student"}, cookie=maint)
        self.assertEqual(code, 200, out)
        self.assertFalse(out["changed"])
        self.assertEqual(self._role_of("stu2_iso"), "student")

    def test_maintainer_grant_and_revoke(self):
        maint = self._login_cookie("maint_iso")
        stu2 = self._login_cookie("stu2_iso")

        code, out = self._req("GET", "/api/fair/users", cookie=stu2)
        self.assertEqual(code, 403, out)

        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "maintainer"}, cookie=maint)
        self.assertEqual(code, 200, out)
        self.assertTrue(out["changed"])
        self.assertEqual(out["user"]["role"], "maintainer")
        self.assertEqual(self._role_of("stu2_iso"), "maintainer")
        items = {u["account"]: u for u in auth_srv.list_users()}
        self.assertEqual(items["stu2_iso"]["role"], "maintainer")

        code, out = self._req("GET", "/api/fair/users", cookie=stu2)
        self.assertEqual(code, 200, out)

        code, out = self._req("POST", "/api/fair/users/role", {
            "user_id": self._uid("stu2_iso"), "role": "student"}, cookie=maint)
        self.assertEqual(code, 200, out)
        self.assertTrue(out["changed"])
        self.assertEqual(out["user"]["role"], "student")
        self.assertEqual(self._role_of("stu2_iso"), "student")

        code, out = self._req("GET", "/api/fair/users", cookie=stu2)
        self.assertEqual(code, 403, out)

        # 维护者也能把学生设成审核员（复核权限）
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "reviewer"}, cookie=maint)
        self.assertEqual(code, 200, out)
        self.assertEqual(self._role_of("stu2_iso"), "reviewer")

    def test_admin_boundaries(self):
        maint = self._login_cookie("maint_iso")
        admin = self._login_cookie("admin_iso")
        admin2 = self._login_cookie("admin2_iso")

        # 维护者不能授予或回收管理员，也不能改自己
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "admin"}, cookie=maint)
        self.assertEqual(code, 403, out)
        self.assertEqual(self._role_of("stu2_iso"), "student")
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "admin_iso", "role": "student"}, cookie=maint)
        self.assertEqual(code, 403, out)
        self.assertEqual(self._role_of("admin_iso"), "admin")
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "maint_iso", "role": "student"}, cookie=maint)
        self.assertEqual(code, 400, out)
        self.assertEqual(self._role_of("maint_iso"), "maintainer")

        # 管理员可以授予 / 回收管理员，也可以调整维护者；但不能改自己
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "admin"}, cookie=admin)
        self.assertEqual(code, 200, out)
        self.assertTrue(out["changed"])
        self.assertEqual(self._role_of("stu2_iso"), "admin")
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "admin2_iso", "role": "student"}, cookie=admin)
        self.assertEqual(code, 200, out)
        self.assertEqual(self._role_of("admin2_iso"), "student")
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "maint_iso", "role": "student"}, cookie=admin)
        self.assertEqual(code, 200, out)
        self.assertEqual(self._role_of("maint_iso"), "student")
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "admin_iso", "role": "student"}, cookie=admin)
        self.assertEqual(code, 400, out)
        self.assertEqual(self._role_of("admin_iso"), "admin")
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "stu2_iso", "role": "nope"}, cookie=admin)
        self.assertEqual(code, 400, out)
        code, out = self._req("POST", "/api/fair/users/role", {
            "account": "ghost_user", "role": "student"}, cookie=admin)
        self.assertEqual(code, 404, out)
        code, out = self._req("POST", "/api/fair/users/role", {
            "role": "student"}, cookie=admin)
        self.assertEqual(code, 400, out)

        # 被降级的管理员会话立即失去用户数据库访问权
        code, out = self._req("GET", "/api/fair/users", cookie=admin2)
        self.assertEqual(code, 403, out)


if __name__ == "__main__":
    unittest.main()
