# -*- coding: utf-8 -*-
"""审核页角色门禁与现场照片上传校验（2026-12-15）。"""
import http.client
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

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


class PhotoGuard(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        old = S.SITE_PHOTOS
        S.SITE_PHOTOS = self.td.name
        self.addCleanup(lambda: setattr(S, "SITE_PHOTOS", old))

    def test_sniff_accepts_known_image_headers(self):
        self.assertEqual(S._sniff_image_ext(PNG), ".png")
        self.assertEqual(S._sniff_image_ext(JPG), ".jpg")
        self.assertEqual(S._sniff_image_ext(b"GIF89a" + b"0" * 10), ".gif")
        self.assertEqual(S._sniff_image_ext(b"RIFF\x00\x00\x00\x00WEBPVP8 "), ".webp")
        self.assertEqual(S._sniff_image_ext(b"BM" + b"0" * 20), ".bmp")

    def test_rejects_non_image_and_extension_is_from_content(self):
        for bad in (b"<html><script>alert(1)</script></html>",
                    b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
                    b""):
            with self.assertRaises(ValueError):
                S._save_site_photo("a.jpg", bad)
        self.assertEqual(os.listdir(self.td.name), [])

        rel = S._save_site_photo("evil.html", PNG)
        self.assertTrue(rel.endswith(".png"))
        self.assertFalse(rel.endswith(".html"))
        self.assertTrue(os.path.isfile(os.path.join(S.SITE_PHOTOS, os.path.basename(rel))))

    def test_unicode_stem_kept_and_length_bounded(self):
        rel = S._save_site_photo("普洛药业现场" + "x" * 80 + ".jpg", JPG)
        base = os.path.basename(rel)
        self.assertTrue(base.endswith(".jpg"))
        self.assertIn("普洛药业现场", base)
        self.assertLess(len(base), 80)


class ApiAccess(unittest.TestCase):
    USERS = {
        "stu": {"user_id": "u1", "account": "s1", "nickname": "学生",
                "school": "", "major": "", "role": "student"},
        "rev": {"user_id": "u2", "account": "r1", "nickname": "审核员",
                "school": "", "major": "", "role": "reviewer"},
        "maint": {"user_id": "u3", "account": "m1", "nickname": "维护者",
                  "school": "", "major": "", "role": "maintainer"},
    }

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        old_photos = S.SITE_PHOTOS
        S.SITE_PHOTOS = os.path.join(self.td.name, "photos")
        self.addCleanup(lambda: setattr(S, "SITE_PHOTOS", old_photos))

        self.patches = [
            mock.patch.object(S.auth_srv, "user_of",
                              side_effect=lambda tok, db=None: self.USERS.get(tok)),
            mock.patch.object(S.auth_srv, "list_events", lambda *a, **k: []),
            mock.patch.object(S.auth_srv, "default_event_id", lambda *a, **k: ""),
            mock.patch.object(S.auth_srv, "get_profile", lambda *a, **k: None),
            mock.patch.object(S.auth_srv, "list_profiles", lambda *a, **k: []),
            mock.patch.object(S.Handler, "log_message", lambda *a, **k: None),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def _json(self, method, path, body=None, cookie="", raw=None, ctype=None):
        data = raw
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", ctype or "application/json")
        if cookie:
            req.add_header("Cookie", "fair_uid=" + cookie)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def _raw_get(self, path, cookie=""):
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            headers = {"Cookie": "fair_uid=" + cookie} if cookie else {}
            con.request("GET", path, headers=headers)
            r = con.getresponse()
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
        finally:
            con.close()

    def test_auth_me_exposes_reviewer_role(self):
        code, out = self._json("GET", "/api/auth/me", cookie="stu")
        self.assertEqual(code, 200)
        self.assertFalse(out["reviewer"])
        self.assertFalse(out["maintainer"])
        code, out = self._json("GET", "/api/auth/me", cookie="rev")
        self.assertTrue(out["reviewer"])
        self.assertFalse(out["maintainer"])
        code, out = self._json("GET", "/api/auth/me", cookie="maint")
        self.assertTrue(out["reviewer"])
        self.assertTrue(out["maintainer"])

    def test_review_page_gate(self):
        for path in ("/review", "/review.html"):
            code, _h, body = self._raw_get(path)
            self.assertEqual(code, 200, path)
            self.assertIn("现场记录审核".encode("utf-8"), body)

            code, headers, _body = self._raw_get(path, cookie="stu")
            self.assertEqual(code, 302, path)
            self.assertEqual(headers.get("location"), "/")

            for tok in ("rev", "maint"):
                code, _h, body = self._raw_get(path, cookie=tok)
                self.assertEqual(code, 200, (path, tok))
                self.assertIn("现场记录审核".encode("utf-8"), body)

        src = open(os.path.join(os.path.dirname(ROOT), "demo", "review.html"),
                   encoding="utf-8").read()
        self.assertIn("me.reviewer", src)

    def test_tests_page_and_apis_require_maintainer(self):
        for path in ("/tests", "/tests.html"):
            for tok in ("", "stu", "rev"):
                code, headers, _body = self._raw_get(path, cookie=tok)
                self.assertEqual(code, 302, (path, tok))
                self.assertEqual(headers.get("location"), "/")
            code, _h, body = self._raw_get(path, cookie="maint")
            self.assertEqual(code, 200)
            self.assertIn("测试记录管理".encode("utf-8"), body)

        code, out = self._json("GET", "/api/fair/test-list")
        self.assertEqual(code, 401)
        code, out = self._json("GET", "/api/fair/test-list", cookie="stu")
        self.assertEqual(code, 403)
        code, out = self._json("GET", "/api/fair/test-list", cookie="rev")
        self.assertEqual(code, 403)
        with mock.patch.object(S.test_sessions, "listing", lambda limit=50: []):
            code, out = self._json("GET", "/api/fair/test-list", cookie="maint")
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"])

        code, out = self._json("GET", "/api/fair/test-detail?id=1", cookie="stu")
        self.assertEqual(code, 403)
        with mock.patch.object(S.test_sessions, "detail", lambda rid: {}):
            code, out = self._json("GET", "/api/fair/test-detail?id=1", cookie="maint")
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"])

        code, out = self._json("POST", "/api/fair/test-delete", {"id": 1})
        self.assertEqual(code, 401)
        with mock.patch.object(S.test_sessions, "delete") as dele:
            code, out = self._json("POST", "/api/fair/test-delete", {"id": 1},
                                   cookie="stu")
            self.assertEqual(code, 403)
            dele.assert_not_called()
            dele.return_value = {"ok": True}
            code, out = self._json("POST", "/api/fair/test-delete", {"id": 1},
                                   cookie="maint")
            self.assertEqual(code, 200)
            dele.assert_called_once_with(1)

    def test_similar_and_coverage_login_then_role(self):
        for path in ("/api/fair/similar-events?event_id=EV-A",
                     "/api/fair/coverage?event_id=EV-A"):
            code, out = self._json("GET", path)
            self.assertEqual(code, 401, path)
            code, out = self._json("GET", path, cookie="stu")
            self.assertEqual(code, 403, path)
        with mock.patch.object(S.fair_search, "similar_events",
                               lambda eid: {"ok": True, "items": []}), \
                mock.patch.object(S.site_records, "coverage",
                                  lambda eid: {"key_fields": [], "items": []}):
            for path in ("/api/fair/similar-events?event_id=EV-A",
                         "/api/fair/coverage?event_id=EV-A"):
                code, out = self._json("GET", path, cookie="rev")
                self.assertEqual(code, 200, path)
                self.assertTrue(out["ok"])

    def test_site_records_api_requires_reviewer(self):
        code, out = self._json("GET", "/api/fair/site-records", cookie="stu")
        self.assertEqual(code, 403)
        self.assertFalse(out["ok"])
        with mock.patch.object(S.site_records, "list_records", lambda **k: []):
            code, out = self._json("GET", "/api/fair/site-records", cookie="rev")
        self.assertEqual(code, 200)
        self.assertTrue(out["ok"])
        self.assertEqual(out["items"], [])

    def _multipart(self, fields, file_part=None):
        boundary = "----testboundary123"
        chunks = []
        for k, v in fields.items():
            chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                           % (boundary, k, v)).encode("utf-8"))
        if file_part:
            fname, data = file_part
            chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"photo\"; "
                           "filename=\"%s\"\r\nContent-Type: image/jpeg\r\n\r\n"
                           % (boundary, fname)).encode("utf-8"))
            chunks.append(data)
            chunks.append(b"\r\n")
        chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
        return b"".join(chunks), "multipart/form-data; boundary=" + boundary

    def test_site_record_rejects_non_image_upload(self):
        body, ctype = self._multipart(
            {"event_id": "EV-A", "company": "甲企业", "raw_text": ""},
            ("evil.html", b"<html><script>alert(1)</script></html>"))
        with mock.patch.object(S.roster_store, "get_names", lambda eid: ["甲企业"]), \
                mock.patch.object(S.auth_srv, "get_profile",
                                  lambda uid, eid=None: {"event_id": eid}), \
                mock.patch.object(S.site_records, "save_record") as save:
            code, out = self._json("POST", "/api/fair/site-record", cookie="stu",
                                   raw=body, ctype=ctype)
        self.assertEqual(code, 400)
        self.assertIn("只支持", out["error"])
        save.assert_not_called()
        self.assertFalse(os.path.isdir(S.SITE_PHOTOS) and os.listdir(S.SITE_PHOTOS))

    def test_site_record_accepts_png_and_starts_ocr(self):
        body, ctype = self._multipart(
            {"event_id": "EV-A", "company": "甲企业", "raw_text": "薪资 9000"},
            ("evil.html", PNG))
        with mock.patch.object(S.roster_store, "get_names", lambda eid: ["甲企业"]), \
                mock.patch.object(S.auth_srv, "get_profile",
                                  lambda uid, eid=None: {"event_id": eid}), \
                mock.patch.object(S.site_records, "save_record",
                                  lambda *a, **k: "SR-TEST"), \
                mock.patch.object(S.site_records, "set_ocr") as set_ocr, \
                mock.patch.object(S, "_site_ocr_worker") as worker:
            code, out = self._json("POST", "/api/fair/site-record", cookie="stu",
                                   raw=body, ctype=ctype)
            for _ in range(50):
                if worker.called:
                    break
                threading.Event().wait(0.02)
        self.assertEqual(code, 201)
        self.assertTrue(out["ok"])
        self.assertEqual(out["kind"], "photo")
        self.assertEqual(out["ocr_status"], "pending")
        set_ocr.assert_called_once_with("SR-TEST", "pending")
        worker.assert_called_once_with("SR-TEST", PNG)
        files = os.listdir(S.SITE_PHOTOS)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].endswith(".png"))

    def test_site_record_no_orphan_photo_when_rejected(self):
        body, ctype = self._multipart(
            {"event_id": "EV-A", "company": "不在名单", "raw_text": "现场原文"},
            ("photo.jpg", JPG))
        with mock.patch.object(S.roster_store, "get_names", lambda eid: ["甲企业"]), \
                mock.patch.object(S.auth_srv, "get_profile",
                                  lambda uid, eid=None: {"event_id": eid}), \
                mock.patch.object(S.site_records, "save_record") as save:
            code, out = self._json("POST", "/api/fair/site-record", cookie="stu",
                                   raw=body, ctype=ctype)
        self.assertEqual(code, 403)
        save.assert_not_called()
        self.assertFalse(os.path.isdir(S.SITE_PHOTOS) and os.listdir(S.SITE_PHOTOS))

        # 同一请求若未带原文且无属主画像，也不能先把照片落盘
        body, ctype = self._multipart(
            {"event_id": "EV-A", "company": "甲企业", "raw_text": ""},
            ("photo.jpg", JPG))
        with mock.patch.object(S.roster_store, "get_names", lambda eid: ["甲企业"]), \
                mock.patch.object(S.auth_srv, "get_profile",
                                  lambda uid, eid=None: None):
            code, out = self._json("POST", "/api/fair/site-record", cookie="stu",
                                   raw=body, ctype=ctype)
        self.assertEqual(code, 403)
        self.assertFalse(os.path.isdir(S.SITE_PHOTOS) and os.listdir(S.SITE_PHOTOS))

    def test_portal_has_review_entry_for_reviewers(self):
        src = open(os.path.join(os.path.dirname(ROOT), "demo", "portal.html"),
                   encoding="utf-8").read()
        for needle in ("btn-review", "审核台", "location.href = '/review'",
                       "user.role === 'reviewer'", "canReview"):
            self.assertIn(needle, src)

    def test_site_record_text_limits(self):
        with mock.patch.object(S.roster_store, "get_names", lambda eid: ["甲企业"]), \
                mock.patch.object(S.auth_srv, "get_profile",
                                  lambda uid, eid=None: {"event_id": eid}):
            code, out = self._json("POST", "/api/fair/site-record", cookie="stu",
                                   body={"event_id": "EV-A", "company": "甲" * 121,
                                         "raw_text": "x"})
            self.assertEqual(code, 400)
            code, out = self._json("POST", "/api/fair/site-record", cookie="stu",
                                   body={"event_id": "EV-A", "company": "甲企业",
                                         "raw_text": "x" * 4001})
            self.assertEqual(code, 400)
            self.assertIn("太长", out["error"])


if __name__ == "__main__":
    unittest.main()
