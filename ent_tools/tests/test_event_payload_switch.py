# -*- coding: utf-8 -*-
"""场次切换：登录用户按 event_id 取各自画像，缓存按用户+场次隔离（2026-12-13）。

锁三件事：
1. `_user_payload(user, event_id)` 真的按场次取画像，不落到「最近一份」；
2. 不同场次写不同缓存文件，切回上一场能命中，不拿错场次的榜单；
3. 只作废指定场次缓存；路径里的场次 ID 做了清洗，不能穿目录。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_server as S  # noqa: E402

DOCS = {
    "E1": {"event_id": "E1", "updated_at": "2026-12-06 10:00:00",
           "document": {"fair_id": "E1"}},
    "E2": {"event_id": "E2", "updated_at": "2026-12-20 10:00:00",
           "document": {"fair_id": "E2"}},
    "E/1": {"event_id": "E/1", "updated_at": "2026-12-21 10:00:00",
            "document": {"fair_id": "E/1"}},
}


def _get_profile(uid, event_id=None, db=None):
    if event_id:
        return DOCS.get(event_id)
    return DOCS["E2"]


def _preview(doc):
    return {"rows": [], "weights": {}, "profile": {},
            "stats": {}, "active_fair_id": doc.get("fair_id")}


class EventPayloadSwitch(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.preview = mock.Mock(side_effect=_preview)
        self.patches = [
            mock.patch.object(S, "PAYLOAD_DIR", self.td.name),
            mock.patch.object(S.auth_srv, "get_profile", _get_profile),
            mock.patch.object(S.fair_bridge, "build_preview", self.preview),
            mock.patch.object(S.cache_guard, "build_fp", lambda: "FP"),
            mock.patch.object(S.clue_inject, "inject", lambda payload: None),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def _files(self):
        return sorted(os.listdir(self.td.name))

    def test_each_event_has_its_own_cache_and_payload(self):
        a = S._user_payload({"user_id": "u1"}, "E1")
        b = S._user_payload({"user_id": "u1"}, "E2")
        self.assertEqual(a["active_fair_id"], "E1")
        self.assertEqual(b["active_fair_id"], "E2")
        self.assertEqual(self._files(), ["u1__E1.json", "u1__E2.json"])

        again = S._user_payload({"user_id": "u1"}, "E1")
        self.assertEqual(again["active_fair_id"], "E1")
        # E1 第二次应命中缓存，不为它再算一遍
        self.assertEqual(self.preview.call_count, 2)

    def test_missing_event_does_not_fall_back_to_latest(self):
        out = S._user_payload({"user_id": "u1"}, "E9")
        self.assertTrue(out.get("profile_missing"))
        self.assertEqual(self._files(), [])

    def test_invalidate_only_named_event(self):
        S._user_payload({"user_id": "u1"}, "E1")
        S._user_payload({"user_id": "u1"}, "E2")
        S._invalidate_user_payload("u1", "E1")
        self.assertEqual(self._files(), ["u1__E2.json"])
        S._invalidate_user_payload("u1")
        self.assertEqual(self._files(), [])

    def test_event_id_cannot_escape_cache_dir(self):
        S._user_payload({"user_id": "u1"}, "E/1")
        files = self._files()
        self.assertEqual(files, ["u1__E_1.json"])
        self.assertTrue(os.path.isfile(os.path.join(self.td.name, files[0])))

    def test_cache_meta_records_event(self):
        S._user_payload({"user_id": "u1"}, "E2")
        with open(os.path.join(self.td.name, "u1__E2.json"), encoding="utf-8") as f:
            payload = json.load(f)
        self.assertEqual(payload["_user_meta"]["event_id"], "E2")
        self.assertEqual(payload["_user_meta"]["user_id"], "u1")


class EventFrontendWiring(unittest.TestCase):
    def _src(self, name):
        path = os.path.join(ROOT, "js", name)
        with open(path, "rb") as f:
            return f.read().decode("utf-8")

    def test_collector_and_report_both_send_event_id(self):
        self.assertIn("function fairEventId()", self._src("shim.js"))
        self.assertIn("event_id: (typeof fairEventId === 'function'", self._src("fair.js"))
        report = self._src("report.js")
        self.assertIn("var _url='/api/fair/payload'", report)
        self.assertIn("encodeURIComponent(_eid)", report)
        self.assertIn("fair_id:_eid||P.fair_id", report)
        self.assertIn("fair_id: (typeof fairEventId === 'function'", self._src("match.js"))

    def test_server_scopes_profile_and_roster_by_event(self):
        path = os.path.join(ROOT, "fair_server.py")
        with open(path, "rb") as f:
            src = f.read().decode("utf-8")
        self.assertIn('doc["fair_id"] = eid', src)
        self.assertIn('body.get("fair_id") or body.get("event_id")', src)


if __name__ == "__main__":
    unittest.main()
