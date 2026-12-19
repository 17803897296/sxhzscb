# -*- coding: utf-8 -*-
"""画像沿用（隔离测试）：本场无画像时只读沿用最近一份往场画像，不写库、不覆盖原场。"""
import contextlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import auth_srv  # noqa: E402
import fair_server as S  # noqa: E402
import repository  # noqa: E402
import reservation_store as RS  # noqa: E402


class _IsoBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "iso.db")
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore)
        auth_srv.init()
        self.e1 = auth_srv.add_event("第一场", "甲大学", "2026-12-01")
        self.e2 = auth_srv.add_event("第二场", "甲大学", "2026-12-20")
        ok, err, u = auth_srv.register("stu_inherit", "secret1", "沿用同学")
        self.assertTrue(ok, err)
        self.uid = u["user_id"]

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old


class ProfileInheritCore(_IsoBase):
    def test_inherit_readonly_and_projection(self):
        auth_srv.save_profile(self.uid, self.e1,
                              {"fair_id": self.e1, "major": "信管"},
                              persona="p1", completeness=80)
        p = auth_srv.get_profile(self.uid, self.e2)
        self.assertIsNotNone(p)
        self.assertTrue(p["inherited"])
        self.assertEqual(p["event_id"], self.e2)
        self.assertEqual(p["document"].get("fair_id"), self.e2)
        self.assertEqual(p["document"].get("major"), "信管")
        self.assertEqual(p["from_event_id"], self.e1)
        self.assertEqual(p["from_event_name"], "第一场")
        self.assertEqual(p["completeness"], 80)
        # 只读兜底：没有给第二场写一份
        self.assertEqual([x["event_id"] for x in auth_srv.list_profiles(self.uid)],
                         [self.e1])
        self.assertIsNone(auth_srv.get_profile(self.uid, self.e2, inherit=False))

    def test_own_profile_beats_inherited_and_latest_other_wins(self):
        auth_srv.save_profile(self.uid, self.e1, {"fair_id": self.e1, "tag": "one"})
        e3 = auth_srv.add_event("第三场", "甲大学", "2026-12-25")
        auth_srv.save_profile(self.uid, e3, {"fair_id": e3, "tag": "three"})
        p = auth_srv.get_profile(self.uid, self.e2)
        self.assertTrue(p["inherited"])
        self.assertEqual(p["from_event_id"], e3)
        self.assertEqual(p["document"].get("tag"), "three")
        auth_srv.save_profile(self.uid, self.e2, {"fair_id": self.e2, "tag": "own"})
        p2 = auth_srv.get_profile(self.uid, self.e2)
        self.assertFalse(p2["inherited"])
        self.assertEqual(p2["document"].get("tag"), "own")

    def test_no_profile_anywhere_still_missing(self):
        self.assertIsNone(auth_srv.get_profile(self.uid, self.e2))
        self.assertIsNone(auth_srv.effective_profile(self.uid, self.e2))


class ProfileInheritConsumers(_IsoBase):
    def test_subscriber_list_marks_inherited_and_counts_present(self):
        auth_srv.save_profile(self.uid, self.e1, {"fair_id": self.e1},
                              persona="p1", completeness=70)
        RS.subscribe(self.uid, self.e2)
        items = RS.list_subscribers(self.e2)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertTrue(it["has_profile"])
        self.assertTrue(it["profile_inherited"])
        self.assertEqual(it["profile_from_event"], self.e1)
        self.assertEqual(it["profile_completeness"], 70)

    def test_user_payload_spec_uses_inherited_profile_for_target_event(self):
        auth_srv.save_profile(self.uid, self.e1,
                              {"fair_id": self.e1, "identity": {"major": "信管"}},
                              persona="p1", completeness=70)
        self.payload_dir = os.path.join(self.td.name, "payloads")
        os.makedirs(self.payload_dir, exist_ok=True)
        seen_docs = []

        def fake_ifp(eid, doc):
            seen_docs.append((eid, doc))
            return {"input_fp": "i", "roster_fp": "r", "meta_fp": "m",
                    "archive_fp": "a", "profile_fp": "p", "profile_doc_fp": "d",
                    "code_fp": "c", "match_ctx": "x"}

        def fake_build(doc):
            seen_docs.append(("build", doc))
            return {"ok": True, "rows": [{"name": "甲企业", "score": 80}],
                    "weights": {}, "profile": doc,
                    "stats": {"companies": 1, "jobs": 1},
                    "active_fair_id": doc.get("fair_id")}

        with mock.patch.object(S, "PAYLOAD_DIR", self.payload_dir), \
                mock.patch.object(S.fair_bridge, "input_fingerprint", fake_ifp), \
                mock.patch.object(S.fair_bridge, "strict_event_context",
                                  contextlib.nullcontext), \
                mock.patch.object(S.fair_bridge, "build_preview", fake_build), \
                mock.patch.object(S.clue_inject, "inject", lambda p: None):
            spec = S._user_payload_spec({"user_id": self.uid}, self.e2)
            self.assertFalse(spec.get("profile_missing"))
            self.assertEqual(spec["eid"], self.e2)
            self.assertTrue(spec["profile_inherited"])
            self.assertEqual(spec["profile_from_event"], self.e1)
            self.assertTrue(spec["path"].endswith("u_" + self.uid[2:] + "__" + self.e2 + ".json")
                            or os.path.basename(spec["path"]) == self.uid + "__" + self.e2 + ".json")
            payload = S._user_payload({"user_id": self.uid}, self.e2)
            self.assertTrue(payload.get("profile_inherited"))
            self.assertEqual(payload.get("profile_from_event"), self.e1)
            self.assertEqual(payload.get("active_fair_id"), self.e2)
        self.assertTrue(any(eid == self.e2 and doc.get("fair_id") == self.e2
                            for eid, doc in seen_docs[:2]))
        self.assertTrue(any(k == "build" and doc.get("fair_id") == self.e2
                            for k, doc in seen_docs))
        # 仍然只保留原场一份画像
        self.assertEqual([x["event_id"] for x in auth_srv.list_profiles(self.uid)],
                         [self.e1])

    def test_frontend_notices_are_wired(self):
        with open(os.path.join(ROOT, "js", "report.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn("_inheritedProfileNoticeHtml", js)
        self.assertIn("要修改本场画像", js)
        with open(os.path.join(ROOT, "..", "demo", "enterprises.html"),
                  encoding="utf-8") as f:
            ent = f.read()
        self.assertIn("profile_inherited", ent)
        self.assertIn("沿用往场画像", ent)


if __name__ == "__main__":
    unittest.main()
