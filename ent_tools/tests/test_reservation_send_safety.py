# -*- coding: utf-8 -*-
"""第一批「预约总览与发送安全」隔离集成测试：不触碰活库、真实账号或真实消息。"""
import contextlib
import datetime
import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import auth_srv  # noqa: E402
import fair_server as S  # noqa: E402
import message_store  # noqa: E402
import repository  # noqa: E402
import reservation_store as RS  # noqa: E402
import roster_store  # noqa: E402


class _IsoHttpBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.db = os.path.join(self.td.name, "isolated.db")
        self.payload_dir = os.path.join(self.td.name, "payloads")
        os.makedirs(self.payload_dir, exist_ok=True)
        self._old = (repository.LIVE_DB, repository._live_ready, auth_srv.DB)
        repository.LIVE_DB = self.db
        repository._live_ready = True
        auth_srv.DB = self.db
        self.addCleanup(self._restore)
        auth_srv.init()

        self.code_fp = "code-1"
        self.build_calls = 0

        def fake_ifp(eid, doc):
            raw = json.dumps(doc or {}, sort_keys=True, ensure_ascii=False,
                             default=str)
            h = hashlib.blake2b(raw.encode("utf-8"), digest_size=8).hexdigest()
            return {
                "input_fp": "in-" + str(eid),
                "roster_fp": roster_store.positions_fp(eid),
                "meta_fp": roster_store.meta_fp(eid),
                "archive_fp": "archive",
                "profile_fp": "pf:" + h,
                "profile_doc_fp": "pdoc:" + h,
                "code_fp": self.code_fp,
                "match_ctx": "ctx-" + str(eid),
            }

        def fake_build(doc):
            self.build_calls += 1
            doc = doc or {}
            mode = str(doc.get("mode") or "ready")
            if mode == "pending_roster":
                return {"ok": True, "rows": [],
                        "roster": {"count": 2, "pending": True}}
            if mode == "not_ok":
                return {"ok": False, "rows": [],
                        "roster": {"count": 2, "pending": False}}
            rows = []
            if mode == "zero":
                rows = []
            else:
                rows = [{
                    "name": doc.get("company") or "甲企业",
                    "booth": "A01",
                    "score": doc.get("score", 86),
                    "state": "hit",
                    "hits": ["开发工程师"],
                    "decision": {"state": "hit",
                                 "matched_jobs": ["开发工程师"]},
                    "biz_fit": {"fit": "yes"},
                    "note": doc.get("note") or "备注",
                    "generated_at": doc.get("generated_at") or "2026-12-17",
                }]
            return {
                "ok": True,
                "rows": rows,
                "roster": {"count": 2, "pending": False},
                "generated_at": doc.get("generated_at") or "2026-12-17",
                "code_fp": self.code_fp,
            }

        patchers = [
            mock.patch.object(S.Handler, "log_message",
                              lambda *a, **k: None),
            mock.patch.object(S, "PAYLOAD_DIR", self.payload_dir),
            mock.patch.object(S.fair_bridge, "strict_event_context",
                              lambda: contextlib.nullcontext()),
            mock.patch.object(S.fair_bridge, "legacy_event_context",
                              lambda: contextlib.nullcontext()),
            mock.patch.object(S.fair_bridge, "input_fingerprint",
                              side_effect=fake_ifp),
            mock.patch.object(S.fair_bridge, "build_preview",
                              side_effect=fake_build),
            mock.patch.object(S.clue_inject, "inject", lambda payload: None),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()
        self.addCleanup(self._clear_gen)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.cookies = {}
        self.uids = {}
        self._acc_seq = 0
        self.maint = self.make_user("maint", "maintainer")
        self.reviewer = self.make_user("reviewer", "reviewer")

    def _restore(self):
        repository.LIVE_DB, repository._live_ready, auth_srv.DB = self._old

    def _clear_gen(self):
        with S._USER_GEN_LOCK:
            S._USER_GEN.clear()

    def _req(self, method, path, body=None, cookie=""):
        data = (json.dumps(body, ensure_ascii=False).encode("utf-8")
                if body is not None else None)
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.port, path), data=data,
            method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
                return (resp.status, json.loads(raw) if raw else {},
                        resp.headers.get_all("Set-Cookie") or [])
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            return e.code, (json.loads(raw) if raw else {}), []

    def make_user(self, prefix, role="student"):
        self._acc_seq += 1
        acc = "%s_%d" % (prefix, self._acc_seq)
        ok, err, user = auth_srv.register(
            acc, "IsoPass123", acc, "测试大学", "测试专业")
        self.assertTrue(ok, err)
        if role != "student":
            self.assertEqual(auth_srv.set_role(acc, role), 1)
        uid = user["user_id"]
        ok, err, _u, token = auth_srv.login(acc, "IsoPass123")
        self.assertTrue(ok, err)
        self.uids[acc] = uid
        self.cookies[acc] = "%s=%s" % (auth_srv.COOKIE_NAME, token)
        return {"acc": acc, "uid": uid, "cookie": self.cookies[acc]}

    def add_event(self, name="隔离双选会", held_on="2099-12-22"):
        return auth_srv.add_event(name, "测试大学", held_on)

    def prepare(self, uid, eid, mode="ready", **doc_extra):
        doc = {"fair_id": eid, "mode": mode}
        doc.update(doc_extra)
        auth_srv.save_profile(uid, eid, doc, persona="", completeness=100)
        return S._user_payload({"user_id": uid}, eid, build=True)

    def overview(self, cookie=None):
        code, d, _c = self._req(
            "GET", "/api/fair/reservations",
            cookie=cookie if cookie is not None else self.maint["cookie"])
        return code, d

    def item_for(self, eid, cookie=None):
        code, d = self.overview(cookie)
        if code != 200:
            return code, d, None
        item = next((it for it in d.get("items", [])
                     if it.get("event_id") == eid), None)
        return code, d, item

    def send(self, eid, snapshot, cookie=None):
        return self._req(
            "POST", "/api/fair/reservations/notify",
            {"event_id": eid, "snapshot": snapshot},
            cookie=cookie if cookie is not None else self.maint["cookie"])

    def notifications_for(self, uid, eid=None):
        notes = RS.list_user_notifications(uid, limit=100)
        if eid:
            notes = [n for n in notes if n.get("event_id") == eid]
        return notes

    def send_records(self, eid):
        with repository.connect() as con:
            RS._ensure(con)
            rows = con.execute(
                "SELECT * FROM fair_result_sends WHERE event_id=?"
                " ORDER BY id ASC", (eid,)).fetchall()
        return [dict(r) for r in rows]


class ReservationOverviewAndSendTests(_IsoHttpBase):
    def test_10_users_only_six_sendable_snapshot_conflict_and_student_open(self):
        eid = self.add_event("南京大学冬季双选会")
        self.add_event("无人预约场次")
        roster_store.set_names(eid, ["甲企业", "乙企业"], {}, {})
        users = [self.make_user("stu", "student") for _ in range(10)]
        for u in users:
            RS.subscribe(u["uid"], eid)
        for u in users[:6]:
            self.prepare(u["uid"], eid, "ready", score=86)
        # users[6], users[7] 缺本场画像
        auth_srv.save_profile(users[8]["uid"], eid,
                              {"fair_id": eid, "mode": "ready"},
                              persona="", completeness=100)
        with S._USER_GEN_LOCK:
            S._USER_GEN[S._ugen_key(users[8]["uid"], eid)] = {
                "busy": False, "pending": False, "error": "生成失败：boom"}
        self.prepare(users[9]["uid"], eid, "ready", score=86)
        fp9 = S._inspect_user_result(users[9]["uid"], eid)["result_fp"]
        rfp = RS.roster_fingerprint(eid)
        with repository.connect() as con:
            RS._ensure(con)
            cur = con.execute(
                "INSERT INTO fair_user_notifications"
                "(user_id,event_id,kind,title,body,created_at)"
                " VALUES(?,?,?,?,?,?)",
                (users[9]["uid"], eid,
                 "match_ready:%s:%s" % (rfp, fp9),
                 "匹配结果已就绪：南京大学冬季双选会", "历史已发送",
                 "2026-12-16 10:00:00"))
            nid = int(cur.lastrowid)
            con.execute(
                "INSERT INTO fair_result_sends"
                "(user_id,event_id,roster_fp,result_fp,kind,title,body,"
                " zero_hit,notification_id,inbox_written,system_notified,"
                " created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (users[9]["uid"], eid, rfp, fp9,
                 "match_ready:%s:%s" % (rfp, fp9),
                 "匹配结果已就绪：南京大学冬季双选会", "历史已发送",
                 0, nid, 1, 1, "2026-12-16 10:00:00"))

        code, d, item = self.item_for(eid)
        self.assertEqual(code, 200, d)
        self.assertEqual([it["event_id"] for it in d["items"]], [eid],
                         "不展示无人预约场次")
        self.assertEqual(item["count"], 10)
        self.assertEqual(item["sent_count"], 1, "当前版本已发送 1 人")
        self.assertEqual(item["pending_count"], 9, "已发送不计入未发人次")
        self.assertEqual(item["sendable_count"], 6, "本次按钮人数应为 6")
        self.assertEqual(item["profile_missing_count"], 2)
        self.assertEqual(item["failed_count"], 1)
        self.assertEqual(d["summary"]["pending_events"], 1)
        self.assertEqual(d["summary"]["pending_people"], 9)
        self.assertEqual(d["summary"]["sendable_events"], 1)
        snap1 = item["snapshot"]
        self.assertTrue(snap1)

        code, out, _c = self.send(eid, snap1)
        self.assertEqual(code, 200, out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["notified"], 6)
        self.assertEqual(out["recipients"], 6)
        self.assertEqual(out["skipped"], "")
        self.assertEqual(out["inbox_written"], 6)
        self.assertEqual(out["system_notified"], 6)
        self.assertEqual(out["snapshot"]["pending_count"], 3)

        for u in users[:6]:
            notes = self.notifications_for(u["uid"], eid)
            self.assertEqual(len(notes), 1, u["acc"])
            self.assertTrue(notes[0]["kind"].startswith("match_ready:"))
            self.assertIn("匹配结果已就绪", notes[0]["title"])
        for u in users[6:8]:
            self.assertEqual(self.notifications_for(u["uid"], eid), [])
        self.assertEqual(self.notifications_for(users[8]["uid"], eid), [])
        self.assertEqual(len(self.notifications_for(users[9]["uid"], eid)), 1,
                         "已发送学生不重复收到")
        self.assertEqual(len(self.send_records(eid)), 7)
        self.assertEqual(message_store.list_messages(eid), [],
                         "匹配结果不走公共消息/群发")
        with repository.connect() as con:
            RS._ensure(con)
            n_notices = con.execute(
                "SELECT COUNT(*) FROM fair_reservation_notices"
                " WHERE event_id=?", (eid,)).fetchone()[0]
        self.assertEqual(n_notices, 0)

        # 旧快照再点：返回最新快照，不向新增/未核对对象发送
        code, conflict, _c = self.send(eid, snap1)
        self.assertEqual(code, 409, conflict)
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["code"], "snapshot_changed")
        latest = conflict["snapshot"]
        self.assertEqual(latest["pending_count"], 3)
        self.assertEqual(latest["sendable_count"], 0)
        self.assertEqual(len(self.send_records(eid)), 7)
        self.assertEqual(len(self.notifications_for(users[0]["uid"], eid)), 1)

        # 用最新快照重试：只剩余待办，不重复写入
        code, again, _c = self.send(eid, latest["snapshot"])
        self.assertEqual(code, 200, again)
        self.assertEqual(again["notified"], 0)
        self.assertEqual(again["skipped"], "no_sendable")
        self.assertEqual(len(self.send_records(eid)), 7)

        # 学生端打开：消息中心识别 match_ready 类别，结果读取只读缓存不现场重算
        stu = users[0]
        code, m, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + eid,
            cookie=stu["cookie"])
        self.assertEqual(code, 200, m)
        ready = [it for it in m["items"]
                 if str(it.get("kind") or "").startswith("match_ready:")]
        self.assertEqual(len(ready), 1)
        self.assertLess(int(ready[0]["id"]), 0)
        self.assertEqual(ready[0]["category"], "ready")
        self.assertFalse(ready[0]["read"])
        before_build = self.build_calls
        code, payload, _c = self._req(
            "GET", "/api/fair/payload?event_id=" + eid, cookie=stu["cookie"])
        self.assertEqual(code, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertTrue(payload.get("rows"))
        self.assertEqual(self.build_calls, before_build,
                         "学生打开结果不得触发现场重算")

        # 学生详情/发送接口仅维护者可访问
        code, _d, _c = self._req(
            "GET", "/api/fair/reservations", cookie=self.reviewer["cookie"])
        self.assertEqual(code, 403)
        code, _d, _c = self._req(
            "POST", "/api/fair/reservations/notify",
            {"event_id": eid, "snapshot": latest["snapshot"]},
            cookie=stu["cookie"])
        self.assertEqual(code, 403)

        # 已读单独计量
        code, rd, _c = self._req(
            "POST", "/api/fair/messages/read",
            {"event_id": eid, "id": ready[0]["id"]}, cookie=stu["cookie"])
        self.assertEqual(code, 200, rd)
        self.assertEqual(rd["marked"], 1)
        code, _d, item2 = self.item_for(eid)
        self.assertEqual(code, 200)
        self.assertEqual(item2["metrics"]["inbox_written"], 7)
        self.assertEqual(item2["metrics"]["system_notified"], 7)
        self.assertEqual(item2["metrics"]["read"], 1)
        self.assertEqual(item2["metrics"]["unread"], 6)

    def test_overview_order_expired_and_empty_filter(self):
        e_block = self.add_event("阻塞异常场", "2099-01-01")
        e_send = self.add_event("可发送场", "2099-02-01")
        e_missing = self.add_event("待补画像场", "2099-03-01")
        e_empty = self.add_event("无人预约场", "2099-04-01")
        e_expired = self.add_event("过期未发场", "2020-01-01")
        for eid in (e_block, e_send, e_missing, e_expired):
            roster_store.set_names(eid, ["甲企业", "乙企业"], {}, {})
        # 阻塞异常：无缓存且后台标记失败
        u_block = self.make_user("blk")
        RS.subscribe(u_block["uid"], e_block)
        auth_srv.save_profile(u_block["uid"], e_block,
                              {"fair_id": e_block, "mode": "ready"},
                              persona="", completeness=100)
        with S._USER_GEN_LOCK:
            S._USER_GEN[S._ugen_key(u_block["uid"], e_block)] = {
                "busy": False, "pending": False, "error": "boom"}
        u_send = self.make_user("snd")
        RS.subscribe(u_send["uid"], e_send)
        self.prepare(u_send["uid"], e_send, "ready")
        u_miss = self.make_user("mis")
        RS.subscribe(u_miss["uid"], e_missing)
        u_exp = self.make_user("exp")
        RS.subscribe(u_exp["uid"], e_expired)
        self.prepare(u_exp["uid"], e_expired, "ready")
        self.assertEqual(RS.count_for_event(e_empty), 0)

        code, d = self.overview()
        self.assertEqual(code, 200, d)
        ids = [it["event_id"] for it in d["items"]]
        self.assertNotIn(e_empty, ids)
        self.assertEqual(ids, [e_expired, e_block, e_send, e_missing],
                         "阻塞异常（含过期未发）→可发送→待补画像；同级先开场时间")
        by_id = {it["event_id"]: it for it in d["items"]}
        self.assertEqual(by_id[e_block]["priority"], 0)
        self.assertTrue(by_id[e_block]["failed_count"])
        self.assertEqual(by_id[e_send]["priority"], 1)
        self.assertEqual(by_id[e_send]["state"], "sendable")
        self.assertEqual(by_id[e_missing]["priority"], 5)
        self.assertEqual(by_id[e_missing]["profile_missing_count"], 1)
        self.assertTrue(by_id[e_expired]["expired"])
        self.assertTrue(by_id[e_expired]["expired_pending"])
        self.assertEqual(by_id[e_expired]["sendable_count"], 0)
        self.assertFalse(by_id[e_expired]["can_send"])
        self.assertEqual(by_id[e_expired]["state"], "expired")

        # 过期场即使拿到快照也拒绝发送
        code, out, _c = self.send(e_expired, by_id[e_expired]["snapshot"])
        self.assertEqual(code, 400, out)
        self.assertIn("过期", out.get("error", ""))
        self.assertEqual(self.send_records(e_expired), [])
        self.assertEqual(self.notifications_for(u_exp["uid"], e_expired), [])

    def test_legacy_notification_marked_review_and_not_deleted(self):
        eid = self.add_event("旧通知核对场")
        roster_store.set_names(eid, ["甲企业"], {}, {})
        stu = self.make_user("old")
        RS.subscribe(stu["uid"], eid)
        self.prepare(stu["uid"], eid, "ready", score=88)
        old_public = message_store.create_message(
            eid, "匹配结果已就绪：旧通知核对场",
            "历史公共就绪消息", created_by="system",
            created_by_name="系统通知")
        with repository.connect() as con:
            RS._ensure(con)
            cur = con.execute(
                "INSERT INTO fair_user_notifications"
                "(user_id,event_id,kind,title,body,created_at)"
                " VALUES(?,?,?,?,?,?)",
                (stu["uid"], eid, "match_ready",
                 "匹配结果已就绪：旧通知核对场", "旧版个人通知",
                 "2026-12-15 09:00:00"))
            old_nid = int(cur.lastrowid)

        code, _d, item = self.item_for(eid)
        self.assertEqual(code, 200)
        self.assertEqual(item["legacy_count"], 1)
        self.assertTrue(item["review_needed"])
        self.assertEqual(item["state"], "review")
        sub = item["subscribers"][0]
        self.assertTrue(sub["legacy"])
        self.assertEqual(sub["send_status"], "legacy")
        old_fp = sub["result_fp"]

        code, out, _c = self.send(eid, item["snapshot"])
        self.assertEqual(code, 200, out)
        self.assertEqual(out["notified"], 1)
        notes = self.notifications_for(stu["uid"], eid)
        self.assertEqual(len(notes), 2, "旧通知保留，新版本另写一条")
        kinds = [n["kind"] for n in notes]
        self.assertIn("match_ready", kinds)
        self.assertIn("match_ready:%s:%s" % (
            RS.roster_fingerprint(eid), old_fp), kinds)
        old_note = [n for n in notes if n["kind"] == "match_ready"][0]
        self.assertEqual(old_note["id"], old_nid)
        msgs = message_store.list_messages(eid)
        self.assertEqual([m["id"] for m in msgs], [old_public["id"]],
                         "旧公共消息不删也不新增")
        code, _d, latest = self.item_for(eid)
        self.assertEqual(latest["pending_count"], 0)
        self.assertFalse(latest["subscribers"][0]["legacy"])

    def test_zero_hit_copy_vs_pending_and_unreadable(self):
        eid = self.add_event("零命中与异常场")
        roster_store.set_names(eid, ["甲企业", "乙企业"], {}, {})
        u_zero = self.make_user("zero")
        u_pending = self.make_user("pend")
        u_bad = self.make_user("bad")
        for u in (u_zero, u_pending, u_bad):
            RS.subscribe(u["uid"], eid)
        self.prepare(u_zero["uid"], eid, "zero")
        self.prepare(u_pending["uid"], eid, "pending_roster")
        self.prepare(u_bad["uid"], eid, "not_ok")

        code, _d, item = self.item_for(eid)
        self.assertEqual(code, 200)
        subs = {s["user_id"]: s for s in item["subscribers"]}
        self.assertEqual(subs[u_zero["uid"]]["result_status"], "zero_hit")
        self.assertEqual(subs[u_pending["uid"]]["result_status"], "pending")
        self.assertEqual(subs[u_bad["uid"]]["result_status"], "unreadable")
        self.assertEqual(item["sendable_count"], 1)
        self.assertEqual(item["zero_hit_sendable_count"], 1)
        self.assertEqual(item["processing_count"], 1)
        self.assertEqual(item["unreadable_count"], 1)
        self.assertEqual(item["state"], "error")

        code, out, _c = self.send(eid, item["snapshot"])
        self.assertEqual(code, 200, out)
        self.assertEqual(out["notified"], 1)
        self.assertEqual(out["recipients"], 1)
        notes = self.notifications_for(u_zero["uid"], eid)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["kind"].split(":")[0], "match_ready")
        self.assertIn("本场已匹配完，暂未找到符合条件的岗位",
                      notes[0]["body"])
        recs = self.send_records(eid)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["user_id"], u_zero["uid"])
        self.assertEqual(recs[0]["zero_hit"], 1)
        self.assertEqual(self.notifications_for(u_pending["uid"], eid), [])
        self.assertEqual(self.notifications_for(u_bad["uid"], eid), [])
        self.assertEqual(message_store.list_messages(eid), [])

        code, _d, latest = self.item_for(eid)
        self.assertEqual(latest["pending_count"], 2)
        self.assertEqual(latest["sendable_count"], 0)
        self.assertEqual(latest["zero_hit_sendable_count"], 0)

    def test_result_fp_stable_for_non_result_changes_and_review_gates_new_version(self):
        eid = self.add_event("版本稳定场")
        roster_store.set_names(eid, ["甲企业"], {}, {})
        stu = self.make_user("ver")
        RS.subscribe(stu["uid"], eid)
        self.prepare(stu["uid"], eid, "ready", score=80,
                     note="旧备注", generated_at="2026-12-17")
        fp1 = S._inspect_user_result(stu["uid"], eid)["result_fp"]
        code, _d, item = self.item_for(eid)
        code, out, _c = self.send(eid, item["snapshot"])
        self.assertEqual(code, 200, out)
        self.assertEqual(out["notified"], 1)

        # 代码部署/备注/生成时间变化：缓存 key 变了会重建，但结果指纹不变
        self.code_fp = "code-2"
        self.prepare(stu["uid"], eid, "ready", score=80,
                     note="新备注", generated_at="2026-12-18")
        info = S._inspect_user_result(stu["uid"], eid)
        self.assertEqual(info["status"], "ready")
        self.assertEqual(info["result_fp"], fp1)
        code, _d, item2 = self.item_for(eid)
        self.assertEqual(item2["sent_count"], 1)
        self.assertEqual(item2["pending_count"], 0)
        self.assertEqual(item2["sendable_count"], 0)
        self.assertEqual(len(self.notifications_for(stu["uid"], eid)), 1,
                         "非显著变化不自动重复通知")

        # 结果显著变化：需要审核后显式发送，发送前不自动通知
        self.prepare(stu["uid"], eid, "ready", score=95,
                     note="新备注", generated_at="2026-12-18")
        fp2 = S._inspect_user_result(stu["uid"], eid)["result_fp"]
        self.assertNotEqual(fp2, fp1)
        code, _d, item3 = self.item_for(eid)
        self.assertEqual(item3["pending_count"], 1)
        self.assertEqual(item3["sendable_count"], 1)
        self.assertEqual(len(self.notifications_for(stu["uid"], eid)), 1,
                         "新版本未审核发送前不得自动发")
        code, out2, _c = self.send(eid, item3["snapshot"])
        self.assertEqual(code, 200, out2)
        self.assertEqual(out2["notified"], 1)
        self.assertEqual(len(self.notifications_for(stu["uid"], eid)), 2)
        self.assertEqual(len(self.send_records(eid)), 2)
        code, _d, item4 = self.item_for(eid)
        self.assertEqual(item4["pending_count"], 0)
        self.assertEqual(item4["sent_count"], 1)

    def test_snapshot_conflicts_on_late_reservation_roster_result_and_expiry(self):
        eid = self.add_event("快照冲突场")
        roster_store.set_names(eid, ["甲企业"], {}, {})
        u1 = self.make_user("snap")
        RS.subscribe(u1["uid"], eid)
        self.prepare(u1["uid"], eid, "ready", score=80)
        code, _d, item = self.item_for(eid)
        snap = item["snapshot"]

        # 1) 晚预约加入
        u2 = self.make_user("late")
        self.prepare(u2["uid"], eid, "ready", score=80)
        RS.subscribe(u2["uid"], eid)
        code, out, _c = self.send(eid, snap)
        self.assertEqual(code, 409, out)
        self.assertEqual(out["code"], "snapshot_changed")
        self.assertEqual(out["snapshot"]["count"], 2)
        self.assertEqual(self.send_records(eid), [])

        # 2) 名单改版
        snap = out["snapshot"]["snapshot"]
        roster_store.set_names(eid, ["甲企业", "乙企业", "丙企业"], {}, {})
        code, out, _c = self.send(eid, snap)
        self.assertEqual(code, 409, out)
        self.assertEqual(out["snapshot"]["roster_count"], 3)
        self.assertEqual(self.send_records(eid), [])

        # 3) 个人结果版本变化
        snap = out["snapshot"]["snapshot"]
        self.prepare(u1["uid"], eid, "ready", score=99)
        code, out, _c = self.send(eid, snap)
        self.assertEqual(code, 409, out)
        changed = [s for s in out["snapshot"]["subscribers"]
                   if s["user_id"] == u1["uid"]][0]
        self.assertEqual(changed["result_status"], "ready")
        self.assertEqual(self.send_records(eid), [])

        # 4) 跨过场次日期：旧快照冲突并返回过期最新状态，任何情况下不发
        e_exp = self.add_event("即将过期场", "2026-12-20")
        roster_store.set_names(e_exp, ["甲企业"], {}, {})
        ue = self.make_user("expd")
        RS.subscribe(ue["uid"], e_exp)
        self.prepare(ue["uid"], e_exp, "ready")
        before = RS.overview_for_event(
            e_exp, inspector=S._inspect_user_result,
            now=datetime.datetime(2026, 12, 19, 10, 0))
        self.assertFalse(before["expired"])
        with self.assertRaises(RS.SnapshotConflict) as cm:
            RS.notify_reservers(
                e_exp, snapshot=before["snapshot"],
                inspector=S._inspect_user_result,
                now=datetime.datetime(2026, 12, 21, 10, 0))
        latest = cm.exception.snapshot
        self.assertTrue(latest["expired"])
        self.assertTrue(latest["expired_pending"])
        self.assertEqual(self.send_records(e_exp), [])
        with self.assertRaises(ValueError):
            RS.notify_reservers(
                e_exp, snapshot=latest["snapshot"],
                inspector=S._inspect_user_result,
                now=datetime.datetime(2026, 12, 21, 10, 0))
        self.assertEqual(self.send_records(e_exp), [])

    def test_double_send_same_snapshot_writes_once_and_metrics(self):
        eid = self.add_event("双击幂等场")
        roster_store.set_names(eid, ["甲企业", "乙企业"], {}, {})
        u1 = self.make_user("dbl1")
        u2 = self.make_user("dbl2")
        for u in (u1, u2):
            RS.subscribe(u["uid"], eid)
            self.prepare(u["uid"], eid, "ready", score=84)
        code, _d, item = self.item_for(eid)
        snap = item["snapshot"]
        barrier = threading.Barrier(2)
        tl = threading.local()

        def wrapped(uid, event_id):
            if not getattr(tl, "synced", False):
                tl.synced = True
                barrier.wait(timeout=5)
            return S._inspect_user_result(uid, event_id)

        def worker():
            try:
                return RS.notify_reservers(
                    eid, snapshot=snap, inspector=wrapped)
            except RS.SnapshotConflict as exc:
                return {"conflict": True, "snapshot": exc.snapshot}

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [f.result(timeout=15)
                       for f in (pool.submit(worker), pool.submit(worker))]
        self.assertFalse(any(r.get("conflict") for r in results),
                         "同事务幂等，不应重复发送")
        self.assertEqual(sum(int(r.get("notified") or 0) for r in results), 2)
        recs = self.send_records(eid)
        self.assertEqual(len(recs), 2)
        self.assertEqual(len(self.notifications_for(u1["uid"], eid)), 1)
        self.assertEqual(len(self.notifications_for(u2["uid"], eid)), 1)
        for rec in recs:
            self.assertEqual(rec["inbox_written"], 1)
            self.assertEqual(rec["system_notified"], 1)
            notes = self.notifications_for(rec["user_id"], eid)
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0]["id"], rec["notification_id"])
            self.assertEqual(notes[0]["kind"], rec["kind"])
            self.assertTrue(rec["kind"].startswith("match_ready:"))
            self.assertIn("匹配结果已就绪", rec["title"])

        code, _d, latest = self.item_for(eid)
        self.assertEqual(latest["metrics"],
                         {"inbox_written": 2, "system_notified": 2,
                          "read": 0, "unread": 2})
        # 标记一名学生已读，再核对计量互不混淆
        code, m, _c = self._req(
            "GET", "/api/fair/messages?event_id=" + eid,
            cookie=u1["cookie"])
        code, rd, _c = self._req(
            "POST", "/api/fair/messages/read",
            {"event_id": eid, "all": True}, cookie=u1["cookie"])
        self.assertEqual(code, 200, rd)
        code, _d, after = self.item_for(eid)
        self.assertEqual(after["metrics"],
                         {"inbox_written": 2, "system_notified": 2,
                          "read": 1, "unread": 1})
        sub1 = [s for s in after["subscribers"]
                if s["user_id"] == u1["uid"]][0]
        self.assertTrue(sub1["read"])
        sub2 = [s for s in after["subscribers"]
                if s["user_id"] == u2["uid"]][0]
        self.assertFalse(sub2["read"])


if __name__ == "__main__":
    unittest.main()
