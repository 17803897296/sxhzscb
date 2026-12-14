# -*- coding: utf-8 -*-
"""用户级「已去 / 已投递」标记：跨场保留、只用于展示过滤（2026-12-14）。

锁三件事：
1. 标记按 (user_id, company, mark) 存，不绑定场次，下一场仍读得到；
2. 排行表两个选项「把已投递去掉 / 把已去去掉」只过滤展示，不改分数/名次；
3. 接口未登录只读返回空、写入 401；登录用户只能读写自己的标记。
"""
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

import user_marks  # noqa: E402
import fair_server as S  # noqa: E402


class MarksStore(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = user_marks.DB
        user_marks.DB = os.path.join(self.td.name, "marks.db")
        self.addCleanup(lambda: setattr(user_marks, "DB", self._old))

    def test_marks_survive_next_event_and_isolate_users(self):
        a = user_marks.set_mark("u1", "甲企业", "visited", event_id="E1")
        self.assertEqual((a["company"], a["mark"], a["event_id"]),
                         ("甲企业", "visited", "E1"))
        self.assertTrue(a["updated_at"])
        user_marks.set_mark("u1", "甲企业", "applied", event_id="E1")
        user_marks.set_mark("u1", "乙企业", "visited", event_id="E1")

        got = user_marks.list_marks("u1")
        self.assertEqual(
            {(x["company"], x["mark"]) for x in got},
            {("甲企业", "visited"), ("甲企业", "applied"), ("乙企业", "visited")})
        self.assertEqual(user_marks.list_marks("u2"), [], "不同用户标记必须隔离")
        self.assertEqual(user_marks.list_marks(""), [])

        # 下一场不带 event_id 读取 → 上一场标记全部还在（跨场记住）
        nxt = user_marks.list_marks("u1")
        self.assertIn(("甲企业", "applied"),
                      {(x["company"], x["mark"]) for x in nxt})
        # 按场次筛只用于审计最近标记场次，不参与跨场读取
        self.assertEqual(user_marks.list_marks("u1", "E2"), [])
        self.assertEqual(len(user_marks.list_marks("u1", "E1")), 3)

        # 取消只删一个标记，另一个保留
        self.assertIsNone(user_marks.set_mark("u1", "甲企业", "visited", on=False))
        left = {(x["company"], x["mark"]) for x in user_marks.list_marks("u1")}
        self.assertEqual(left, {("甲企业", "applied"), ("乙企业", "visited")})

    def test_marks_show_cross_event_and_upsert_latest_event(self):
        user_marks.set_mark("u1", "甲企业", "visited", event_id="E1")
        row = user_marks.set_mark("u1", "甲企业", "visited", event_id="E2")
        self.assertEqual(row["event_id"], "E2")
        got = user_marks.list_marks("u1")
        self.assertEqual(len(got), 1, "同一用户同一企业同一标记只能有一行")

    def test_validation(self):
        for args in (("", "甲", "visited"),
                     ("u1", "", "visited"),
                     ("u1", "甲", "other")):
            with self.assertRaises(ValueError):
                user_marks.set_mark(*args)


class MarksApi(unittest.TestCase):
    USERS = {
        "tok1": {"user_id": "u1", "account": "a1", "nickname": "甲",
                 "school": "", "major": "", "role": "student"},
        "tok2": {"user_id": "u2", "account": "a2", "nickname": "乙",
                 "school": "", "major": "", "role": "student"},
    }

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = user_marks.DB
        user_marks.DB = os.path.join(self.td.name, "marks.db")
        self.addCleanup(lambda: setattr(user_marks, "DB", self._old))

        self.patches = [
            mock.patch.object(S.auth_srv, "user_of",
                              side_effect=lambda tok, db=None: self.USERS.get(tok)),
            mock.patch.object(S.Handler, "log_message", lambda *a, **k: None),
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

    def _req(self, method, path, body=None, cookie=""):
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

    def test_api_login_and_user_isolation(self):
        code, out = self._req("GET", "/api/fair/marks")
        self.assertEqual(code, 200)
        self.assertFalse(out["login"])
        self.assertEqual(out["items"], [])

        code, out = self._req("POST", "/api/fair/marks",
                              {"company": "甲企业", "mark": "visited", "on": True,
                               "event_id": "E1"})
        self.assertEqual(code, 401)

        code, out = self._req("POST", "/api/fair/marks",
                              {"company": "甲企业", "mark": "applied", "on": True,
                               "event_id": "E1"}, cookie="tok1")
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"] and out["item"]["mark"] == "applied")

        code, out = self._req("GET", "/api/fair/marks", cookie="tok1")
        self.assertTrue(out["login"])
        self.assertEqual([(x["company"], x["mark"]) for x in out["items"]],
                         [("甲企业", "applied")])
        code, out = self._req("GET", "/api/fair/marks", cookie="tok2")
        self.assertEqual(out["items"], [], "u2 不应看到 u1 的标记")

        code, out = self._req("POST", "/api/fair/marks",
                              {"company": "甲企业", "mark": "applied", "on": False},
                              cookie="tok1")
        self.assertEqual(code, 200)
        self.assertFalse(out["on"])
        code, out = self._req("GET", "/api/fair/marks", cookie="tok1")
        self.assertEqual(out["items"], [])


class MarksFrontendWiring(unittest.TestCase):
    def test_report_has_mark_buttons_and_two_independent_filters(self):
        src = open(os.path.join(ROOT, "js", "report.js"), encoding="utf-8").read()
        for needle in ("/api/fair/marks", "把已投递去掉", "把已去去掉",
                       "data-hide-mark", "data-mark", "hideMarks.applied",
                       "hideMarks.visited", "markOn(r.name,'applied')",
                       "markOn(r.name,'visited')"):
            self.assertIn(needle, src)
        # 过滤必须在 render 的展示过滤阶段；calcOne/recompute 不得读标记
        calc = src[src.index("function thinCalcOne"):src.index("var PREVIEW=null")]
        self.assertNotIn("hideMarks", calc)
        self.assertNotIn("userMarks", calc)


if __name__ == "__main__":
    unittest.main()
