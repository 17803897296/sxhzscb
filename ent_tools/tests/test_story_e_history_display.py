# -*- coding: utf-8 -*-
"""Story E：跨场历史展示来源、现场提交不改排名、个人标记与消息边界。"""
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

import fair_server as S  # noqa: E402
import repository  # noqa: E402
import roster_store  # noqa: E402
import site_records  # noqa: E402

TARGET = "EV-06E38FF7"
SOURCE = "EV-43EAA960"


class HistorySourceDisplayTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self._old = site_records.DB
        site_records.DB = os.path.join(self.td.name, "hist.db")
        self.addCleanup(lambda: setattr(site_records, "DB", self._old))

    def test_each_record_keeps_its_own_kind_date_and_source(self):
        photo = site_records.save_record(SOURCE, "甲企业", kind="photo",
                                         photo_path="p.jpg")
        note = site_records.save_record(SOURCE, "甲企业", kind="note",
                                        raw_text="海报原文")
        both = site_records.save_record(SOURCE, "甲企业", kind="photo",
                                        photo_path="p2.jpg", raw_text="海报+照片")
        site_records.approve(photo, [{"field": "工作地", "value": "南京江宁"}])
        site_records.approve(note, [{"field": "薪资", "value": "9000"}])
        site_records.approve(both, [{"field": "作息", "value": "双休"}])
        # 未审核 / 驳回的字段不能混进历史展示
        raw = site_records.save_record(SOURCE, "甲企业", kind="note",
                                       raw_text="未经核实")
        site_records.approve(raw, [{"field": "住宿", "value": "四人间"}])
        site_records.reject(raw, reviewer="r1")
        got = site_records.history_map(TARGET).get("甲企业") or []
        by_val = {h["value"]: h for h in got}
        self.assertEqual(set(by_val), {"南京江宁", "9000", "双休"})
        self.assertTrue(by_val["南京江宁"]["source"].endswith("现场照片"),
                        by_val["南京江宁"]["source"])
        self.assertTrue(by_val["9000"]["source"].endswith("现场文字"),
                        by_val["9000"]["source"])
        self.assertTrue(by_val["双休"]["source"].endswith("现场照片与文字"),
                        by_val["双休"]["source"])
        for h in got:
            self.assertEqual(set(h), {"field", "value", "source", "event_id",
                                      "event_date", "event_name"})
            self.assertEqual(h["event_date"], "2026-12-06")
            self.assertNotIn("展位", h)
            self.assertNotIn("headcount", h)
            self.assertNotIn("application", h)

    def test_frontend_history_render_and_site_privacy_contracts(self):
        js = open(os.path.join(ROOT, "js", "report.js"), "rb").read().decode("utf-8")
        self.assertIn("拍照前请避开人脸、电话和二维码", js)
        self.assertIn("上一场已审核资料", js)
        self.assertIn("_histSource", js)
        self.assertIn("h.source", js)
        self.assertIn("h.event_date", js)
        self.assertIn("h.event_name", js)
        self.assertNotIn("_hv[0].event_date", js,
                         "不能用第一条历史日期替代每条自己的来源日期")
        self.assertNotIn("现场照片", js,
                         "前端不得把历史记录一律称作现场照片")
        self.assertIn("未保存", js)
        self.assertIn("form.__siteBusy", js)
        self.assertIn("已记录，赛后审核", js)
        # 历史展示块只渲染字段/值/来源，不继承展位、人数、投递方式
        start = js.index("const _hist=")
        block = js[start:start + 900]
        for banned in ("booth", "headcount", "application", "展位", "投递方式"):
            self.assertNotIn(banned, block)

    def test_no_fake_reservation_backend_in_production(self):
        srv = open(os.path.join(ROOT, "fair_server.py"), "rb").read().decode("utf-8")
        self.assertNotIn("/api/fair/subscribe", srv)
        self.assertNotIn("/api/fair/reserve", srv)
        self.assertIn('"/api/fair/messages"', srv)
        # 生产报告页只展示已有站内消息入口，不伪造预约回执
        js = open(os.path.join(ROOT, "js", "report.js"), "rb").read().decode("utf-8")
        self.assertNotIn("预约成功", js)
        self.assertNotIn("已预约", js)


class SiteRecordServerTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "site.db")
        self._old = (site_records.DB, S.auth_srv.user_of, S.auth_srv.get_profile,
                     S.roster_store.get_names, S._trigger_roster_rebuild)
        site_records.DB = self.db
        self.server_db = os.path.join(self.td.name, "main.db")
        self._old_repo = (repository.LIVE_DB, repository._live_ready)
        repository.LIVE_DB = self.server_db
        repository._live_ready = True
        S.auth_srv.user_of = lambda tok, db=None: (
            {"user_id": "stu1", "role": "student"} if tok == "stu" else None)
        S.auth_srv.get_profile = lambda uid, eid=None: (
            {"event_id": eid, "document": {}} if uid == "stu1" and eid == "E1" else None)
        S.roster_store.get_names = lambda eid: ["甲企业"] if eid == "E1" else []
        self.rebuild = []
        S._trigger_roster_rebuild = lambda: self.rebuild.append(1) or True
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

    def _restore(self):
        (site_records.DB, S.auth_srv.user_of, S.auth_srv.get_profile,
         S.roster_store.get_names, S._trigger_roster_rebuild) = self._old
        repository.LIVE_DB, repository._live_ready = self._old_repo

    def _req(self, method, path, body=None, cookie="stu"):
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

    def test_raw_submit_no_rank_change_and_repeatable(self):
        code, out = self._req("POST", "/api/fair/site-record", {
            "event_id": "E1", "company": "甲企业", "raw_text": "海报：工作地南京"})
        self.assertEqual(code, 201)
        self.assertEqual((out["review_status"], out["ocr_status"]), ("raw", "none"))
        rec = site_records.get(out["record_id"])
        self.assertEqual(rec["review_status"], "raw")
        self.assertEqual(rec["approved_facts_json"], "[]")
        self.assertEqual(self.rebuild, [], "现场提交不得触发本场重算")
        # 重复提交不会误报成功或改状态；每次都是 raw 待审记录
        code2, out2 = self._req("POST", "/api/fair/site-record", {
            "event_id": "E1", "company": "甲企业", "raw_text": "海报：工作地南京"})
        self.assertEqual(code2, 201)
        self.assertNotEqual(out["record_id"], out2["record_id"])
        self.assertEqual(site_records.get(out2["record_id"])["review_status"], "raw")
        self.assertEqual(self.rebuild, [])

    def test_auth_roster_profile_and_messages_guards(self):
        code, _ = self._req("POST", "/api/fair/site-record", {
            "event_id": "E1", "company": "甲企业", "raw_text": "x"}, cookie="")
        self.assertEqual(code, 401)
        code, _ = self._req("POST", "/api/fair/site-record", {
            "event_id": "E1", "company": "不在名单", "raw_text": "x"})
        self.assertEqual(code, 403)
        code, _ = self._req("POST", "/api/fair/site-record", {
            "event_id": "E2", "company": "甲企业", "raw_text": "x"})
        self.assertEqual(code, 403)
        # 站内消息读取必须登录；匿名不能拿到任何提醒
        code, _ = self._req("GET", "/api/fair/messages?event_id=E1", cookie="")
        self.assertEqual(code, 401)


if __name__ == "__main__":
    unittest.main()
