# -*- coding: utf-8 -*-
"""个人结果缓存 key 兼容 + 企业端“等待结果”自动补算（隔离测试）。"""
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
import cache_guard  # noqa: E402
import fair_server as S  # noqa: E402
import repository  # noqa: E402
import reservation_store as RS  # noqa: E402


def _ifp():
    return {"input_fp": "i", "roster_fp": "r", "meta_fp": "m",
            "archive_fp": "a", "profile_fp": "p", "profile_doc_fp": "d",
            "code_fp": "c", "match_ctx": "strict"}


class _IsoBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "iso.db")
        self.payload_dir = os.path.join(self.td.name, "payloads")
        os.makedirs(self.payload_dir, exist_ok=True)
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB,
                     S.PAYLOAD_DIR)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        S.PAYLOAD_DIR = self.payload_dir
        self.addCleanup(self._restore)
        auth_srv.init()
        self.e1 = auth_srv.add_event("第一场", "甲大学", "2026-12-01")
        self.e2 = auth_srv.add_event("第二场", "甲大学", "2026-12-20")
        ok, err, u = auth_srv.register("stu_key", "secret1", "键同学")
        self.assertTrue(ok, err)
        self.uid = u["user_id"]

    def _restore(self):
        (repository.LIVE_DB, repository._live_ready, auth_srv.DB,
         S.PAYLOAD_DIR) = self._old

    def _patches(self):
        return (
            mock.patch.object(S.fair_bridge, "input_fingerprint",
                              lambda eid, doc: _ifp()),
            mock.patch.object(S.fair_bridge, "strict_event_context",
                              contextlib.nullcontext),
            mock.patch.object(S.roster_store, "get_names",
                              lambda eid: ["甲企业"]),
        )


class PayloadKeyCompat(_IsoBase):
    def test_own_profile_keeps_legacy_key_and_old_cache_hits(self):
        auth_srv.save_profile(self.uid, self.e1,
                              {"fair_id": self.e1, "identity": {"major": "信管"}},
                              persona="p1", completeness=80)
        p1, p2, p3 = self._patches()
        with p1, p2, p3:
            spec = S._user_payload_spec({"user_id": self.uid}, self.e1)
            self.assertFalse(spec.get("profile_inherited"))
            ifp = _ifp()
            legacy = cache_guard.key(
                "fair_payload_user", self.e1, spec["prof"]["updated_at"],
                ifp["input_fp"], ifp["roster_fp"], ifp["meta_fp"],
                ifp["archive_fp"], ifp["profile_fp"], ifp["profile_doc_fp"],
                ifp["code_fp"], ifp["match_ctx"])
            self.assertEqual(spec["key"], legacy)
            # 旧版（未含沿用参数）生成的缓存应重新命中 ready
            cached = {
                "ok": True, "rows": [{"name": "甲企业", "score": 80}],
                "roster": {"count": 1},
                "_user_meta": dict(ifp, key=legacy, user_id=self.uid,
                                   event_id=self.e1),
            }
            with open(spec["path"], "w", encoding="utf-8") as f:
                json.dump(cached, f, ensure_ascii=False)
            info = S._inspect_user_result(self.uid, self.e1)
            self.assertEqual(info["status"], "ready", info)
            # 读取命中，不触发重算
            with mock.patch.object(S.fair_bridge, "build_preview",
                                   side_effect=AssertionError("不应重算")):
                got = S._user_payload({"user_id": self.uid}, self.e1)
            self.assertEqual(got.get("rows")[0]["name"], "甲企业")

    def test_inherited_profile_key_includes_source(self):
        auth_srv.save_profile(self.uid, self.e1,
                              {"fair_id": self.e1, "identity": {"major": "信管"}},
                              persona="p1", completeness=80)
        p1, p2, p3 = self._patches()
        with p1, p2, p3:
            spec = S._user_payload_spec({"user_id": self.uid}, self.e2)
            self.assertTrue(spec["profile_inherited"])
            ifp = _ifp()
            legacy = cache_guard.key(
                "fair_payload_user", self.e2, spec["prof"]["updated_at"],
                ifp["input_fp"], ifp["roster_fp"], ifp["meta_fp"],
                ifp["archive_fp"], ifp["profile_fp"], ifp["profile_doc_fp"],
                ifp["code_fp"], ifp["match_ctx"])
            self.assertNotEqual(spec["key"], legacy)
            self.assertNotEqual(S._inspect_user_result(self.uid, self.e2)["status"],
                                "ready")


class AutoRegenCollect(unittest.TestCase):
    def setUp(self):
        self._reset()
        self.addCleanup(self._reset)

    @staticmethod
    def _reset():
        with S._AUTO_GEN_LOCK:
            S._AUTO_GEN_QUEUE.clear()
            S._AUTO_GEN_QUEUED.clear()
            S._AUTO_GEN_LAST.clear()
            S._AUTO_GEN_RUNNING["busy"] = False

    def _items(self):
        return [
            {"event_id": "E1", "roster_count": 10, "processing_count": 1,
             "stale_count": 0, "subscribers": [
                 {"user_id": "u1", "result_status": "pending", "has_profile": True},
                 {"user_id": "u2", "result_status": "ready", "has_profile": True},
                 {"user_id": "u3", "result_status": "pending", "has_profile": False},
             ]},
            {"event_id": "E2", "roster_count": 10, "stale_count": 1,
             "expired": True, "subscribers": [
                 {"user_id": "u4", "result_status": "stale", "has_profile": True},
             ]},
            {"event_id": "E3", "roster_count": 10, "stale_count": 1,
             "subscribers": [
                 {"user_id": "u5", "result_status": "stale", "has_profile": True},
             ]},
            {"event_id": "E4", "roster_count": 0, "stale_count": 1,
             "subscribers": [
                 {"user_id": "u6", "result_status": "stale", "has_profile": True},
             ]},
        ]

    def test_only_pending_stale_with_profile_not_expired(self):
        with mock.patch.object(S, "_auto_regen_worker"), \
                mock.patch.object(S.threading, "Thread") as th:
            n = S._auto_regen_collect(self._items())
        self.assertEqual(n, 2)
        self.assertEqual(list(S._AUTO_GEN_QUEUE), [("u1", "E1"), ("u5", "E3")])
        self.assertTrue(th.called)

    def test_dedupe_and_cooldown_and_force(self):
        with mock.patch.object(S, "_auto_regen_worker"), \
                mock.patch.object(S.threading, "Thread"):
            self.assertEqual(S._auto_regen_collect(self._items()), 2)
            self.assertEqual(S._AUTO_GEN_QUEUE[0], ("u1", "E1"))
            # 未消费完前重复调用不重复入队
            self.assertEqual(S._auto_regen_collect(self._items()), 0)
            # 冷却期内也不重复；force 可强制重排指定场次
            with S._AUTO_GEN_LOCK:
                S._AUTO_GEN_QUEUE.clear()
                S._AUTO_GEN_QUEUED.clear()
                S._AUTO_GEN_RUNNING["busy"] = False
            self.assertEqual(S._auto_regen_collect(self._items()), 0)
            self.assertEqual(
                S._auto_regen_collect(self._items(), event_id="E3", force=True), 1)
            self.assertEqual(list(S._AUTO_GEN_QUEUE), [("u5", "E3")])

    def test_worker_claims_and_runs_each_user(self):
        calls = []
        S._AUTO_GEN_QUEUE.append(("u1", "E1"))
        S._AUTO_GEN_QUEUED.add(("u1", "E1"))
        S._AUTO_GEN_RUNNING["busy"] = True
        with mock.patch.object(S, "_claim_user_gen", lambda uid, eid, rejudge=False: True), \
                mock.patch.object(S, "_run_user_gen",
                                  lambda uid, eid: calls.append((uid, eid))):
            S._auto_regen_worker()
        self.assertEqual(calls, [("u1", "E1")])
        self.assertFalse(S._AUTO_GEN_RUNNING["busy"])
        self.assertEqual(len(S._AUTO_GEN_QUEUE), 0)


class TestEventMatchResults(_IsoBase):
    def _fresh(self):
        return {
            "roster_count": 12,
            "subscribers": [
                {"user_id": "u1", "result_status": "ready"},
                {"user_id": "u2", "result_status": "zero_hit"},
                {"user_id": "u3", "result_status": "pending"},
                {"user_id": "u4", "result_status": "stale"},
            ],
        }

    def _rows(self, eid):
        with repository.connect() as con:
            RS._ensure(con)
            return [dict(r) for r in con.execute(
                "SELECT user_id,event_id,kind,title,body FROM fair_user_notifications"
                " WHERE event_id=? ORDER BY id ASC", (eid,)).fetchall()]

    def test_repeatable_send_only_ready_and_zero_hit(self):
        auth_srv.add_event("测试场", "甲大学", "2026-12-01")
        with mock.patch.object(RS, "is_reserve_test_event", lambda eid: True), \
                mock.patch.object(auth_srv, "get_event",
                                  lambda eid: {"event_id": eid, "name": "测试场",
                                               "held_on": "2026-12-01"}), \
                mock.patch.object(RS, "_build_event_item",
                                  lambda ev, inspector=None, now=None: self._fresh()):
            out1 = RS.notify_test_reservers(self.e1, inspector=lambda u, e: {})
            out2 = RS.notify_test_reservers(self.e1, inspector=lambda u, e: {})
        self.assertEqual(out1["notified"], 2)
        self.assertEqual(out1["recipients"], 2)
        self.assertEqual(out2["notified"], 2)
        rows = self._rows(self.e1)
        self.assertEqual([r["user_id"] for r in rows], ["u1", "u2", "u1", "u2"])
        self.assertTrue(all(r["kind"].startswith("test_match_ready:") for r in rows))
        self.assertEqual(len({r["kind"] for r in rows}), 2)  # 每次点击一批新 kind
        self.assertEqual(rows[0]["title"], rows[2]["title"])
        self.assertIn("匹配结果已就绪", rows[0]["title"])
        self.assertIn("暂未找到符合条件的岗位", rows[1]["body"])
        with repository.connect() as con:
            n = con.execute("SELECT COUNT(*) FROM fair_result_sends").fetchone()[0]
        self.assertEqual(n, 0)

    def test_test_event_overview_ignores_sent_and_stays_pending(self):
        auth_srv.add_event("测试场", "甲大学", "2026-12-01")
        with repository.connect() as con:
            RS._ensure(con)
            con.execute(
                "INSERT INTO fair_reservations(user_id,event_id,created_at,updated_at)"
                " VALUES(?,?,?,?)",
                ("u1", self.e1, "2026-12-01 10:00:00", "2026-12-01 10:00:00"))
            con.execute(
                "INSERT INTO fair_result_sends(user_id,event_id,roster_fp,result_fp,"
                "kind,title,body,zero_hit,notification_id,inbox_written,"
                "system_notified,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                ("u1", self.e1, "rf", "fp", "match_ready:rf:fp", "t", "b",
                 0, -1, 1, 1, "2026-12-01 11:00:00"))
        ev = {"event_id": self.e1, "name": "测试场", "held_on": "2026-12-01"}
        with mock.patch.object(RS, "is_reserve_test_event", lambda eid: True), \
                mock.patch.object(auth_srv, "get_event", lambda eid: ev), \
                mock.patch.object(RS.roster_store, "get_names",
                                  lambda eid: ["甲企业"]), \
                mock.patch.object(RS, "roster_fingerprint", lambda eid: "rf"):
            item = RS._build_event_item(
                ev, inspector=lambda u, e: {"status": "ready", "result_fp": "fp"})
        self.assertEqual(item["count"], 1)
        self.assertEqual(item["sent_count"], 0)
        self.assertEqual(item["pending_count"], 1)
        self.assertEqual(item["sendable_count"], 1)
        self.assertFalse(item["subscribers"][0]["sent"])
        self.assertEqual(item["state"], "sendable")

    def test_non_test_event_rejected_and_empty_targets(self):
        auth_srv.add_event("普通场", "甲大学", "2026-12-01")
        with self.assertRaises(ValueError):
            RS.notify_test_reservers(self.e1, inspector=lambda u, e: {})
        with mock.patch.object(RS, "is_reserve_test_event", lambda eid: True), \
                mock.patch.object(auth_srv, "get_event",
                                  lambda eid: {"event_id": eid, "name": "测试场",
                                               "held_on": "2026-12-01"}), \
                mock.patch.object(RS, "_build_event_item",
                                  lambda ev, inspector=None, now=None: {
                                      "roster_count": 12, "subscribers": [
                                          {"user_id": "u1", "result_status": "pending"}]}):
            out = RS.notify_test_reservers(self.e1, inspector=lambda u, e: {})
        self.assertEqual(out["notified"], 0)
        self.assertEqual(out["skipped"], "no_sendable")


class FrontendWiring(unittest.TestCase):
    def test_enterprise_has_regen_button_and_endpoint(self):
        with open(os.path.join(ROOT, "..", "demo", "enterprises.html"),
                  encoding="utf-8") as f:
            ent = f.read()
        self.assertIn("重算等待结果", ent)
        self.assertIn("/api/fair/reservations/regenerate", ent)
        self.assertIn("发送匹配结果（可重复）", ent)
        self.assertIn("/api/fair/ops/test-events/match-results", ent)
        with open(os.path.join(ROOT, "fair_server.py"), encoding="utf-8") as f:
            srv = f.read()
        self.assertIn("/api/fair/reservations/regenerate", srv)
        self.assertIn("_auto_regen_collect", srv)
        self.assertIn("/api/fair/ops/test-events/match-results", srv)


if __name__ == "__main__":
    unittest.main()
