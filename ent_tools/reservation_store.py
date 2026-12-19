# -*- coding: utf-8 -*-
"""学生真实预约表、发送记录与个人通知。

预约是一人一场一行（主键 user_id + event_id），订阅/取消幂等、取消立即生效。
匹配结果只通过维护者审核后的版本化个人消息发送；名单重建/新预约不再提前发
「匹配结果已就绪」，旧公共消息与旧个人通知保留但不删除、不自动重发。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import sqlite3
import uuid

import auth_srv
import message_store
import repository
import roster_store

RESERVE_TEST_EVENT_IDS = (
    "FAIR-20261121-NJAU",
    "FAIR-64U75QJ9",
    "FAIR-20261028-NJNU",
)


def is_reserve_test_event(event_id):
    return str(event_id or "").strip() in RESERVE_TEST_EVENT_IDS


DDL = """
CREATE TABLE IF NOT EXISTS fair_reservations (
    user_id     TEXT NOT NULL,
    event_id    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_fair_reservations_event
    ON fair_reservations(event_id, created_at);
CREATE TABLE IF NOT EXISTS fair_reservation_notices (
    event_id    TEXT PRIMARY KEY,
    fp          TEXT NOT NULL,
    message_id  INTEGER NOT NULL DEFAULT 0,
    notified_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fair_notification_prefs (
    user_id     TEXT PRIMARY KEY,
    new_event   INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fair_user_notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    event_id    TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'new_event',
    title       TEXT NOT NULL,
    body        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    UNIQUE (user_id, event_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_fair_user_notifications_user
    ON fair_user_notifications(user_id, id);
CREATE TABLE IF NOT EXISTS fair_result_sends (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT NOT NULL,
    event_id        TEXT NOT NULL,
    roster_fp       TEXT NOT NULL,
    result_fp       TEXT NOT NULL,
    kind            TEXT NOT NULL,
    title           TEXT NOT NULL,
    body            TEXT NOT NULL DEFAULT '',
    zero_hit        INTEGER NOT NULL DEFAULT 0,
    notification_id INTEGER NOT NULL DEFAULT 0,
    inbox_written   INTEGER NOT NULL DEFAULT 0,
    system_notified INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    UNIQUE (user_id, event_id, roster_fp, result_fp)
);
CREATE INDEX IF NOT EXISTS idx_fair_result_sends_event
    ON fair_result_sends(event_id, created_at);
"""

READY_STATUSES = ("ready", "zero_hit")
RESULT_STATUSES = (
    "ready", "zero_hit", "profile_missing", "pending", "failed",
    "stale", "unreadable", "roster_missing",
)


class SnapshotConflict(Exception):
    """发送前核对发现名单、预约或结果版本变化。"""

    def __init__(self, message="名单或结果已变化，请核对最新状态后再发送。",
                 snapshot=None):
        super().__init__(message)
        self.snapshot = snapshot


def _now(now=None):
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def _ensure(con):
    con.executescript(DDL)


def _table_exists(con, name):
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (str(name or ""),)).fetchone()
    return row is not None


def _clean_ids(user_id, event_id):
    uid = str(user_id or "").strip()
    eid = str(event_id or "").strip()
    if not uid:
        raise ValueError("请先登录。")
    if not eid:
        raise ValueError("请选择场次。")
    return uid, eid


def subscribe(user_id, event_id, now=None):
    """幂等预约；返回 {subscribed, event_id, created}。场次不存在拒绝写入。"""
    uid, eid = _clean_ids(user_id, event_id)
    if not auth_srv.event_exists(eid):
        raise ValueError("场次不存在。")
    now_s = _now(now)
    with repository.connect() as con:
        _ensure(con)
        cur = con.execute(
            "INSERT OR IGNORE INTO fair_reservations"
            "(user_id,event_id,created_at,updated_at) VALUES(?,?,?,?)",
            (uid, eid, now_s, now_s))
        created = bool(cur.rowcount)
    return {"subscribed": True, "event_id": eid, "created": created}


def unsubscribe(user_id, event_id):
    """取消预约立即生效；返回 {subscribed, event_id, removed}。"""
    uid, eid = _clean_ids(user_id, event_id)
    with repository.connect() as con:
        _ensure(con)
        n = con.execute(
            "DELETE FROM fair_reservations WHERE user_id=? AND event_id=?",
            (uid, eid)).rowcount
    return {"subscribed": False, "event_id": eid, "removed": bool(n)}


def is_subscribed(user_id, event_id):
    uid, eid = _clean_ids(user_id, event_id)
    with repository.connect() as con:
        _ensure(con)
        return con.execute(
            "SELECT 1 FROM fair_reservations WHERE user_id=? AND event_id=?",
            (uid, eid)).fetchone() is not None


def list_for_user(user_id):
    uid = str(user_id or "").strip()
    if not uid:
        return []
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT event_id,created_at,updated_at FROM fair_reservations"
            " WHERE user_id=? ORDER BY created_at ASC, event_id ASC", (uid,)).fetchall()
    return [{"event_id": r["event_id"], "created_at": r["created_at"],
             "updated_at": r["updated_at"]} for r in rows]


def list_user_ids(event_id):
    eid = str(event_id or "").strip()
    if not eid:
        return []
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT user_id FROM fair_reservations WHERE event_id=?"
            " ORDER BY created_at ASC, user_id ASC", (eid,)).fetchall()
    return [r["user_id"] for r in rows]


def count_for_event(event_id):
    eid = str(event_id or "").strip()
    if not eid:
        return 0
    with repository.connect() as con:
        _ensure(con)
        return int(con.execute(
            "SELECT COUNT(*) FROM fair_reservations WHERE event_id=?",
            (eid,)).fetchone()[0])


def counts_by_event(event_ids=None):
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT event_id, COUNT(*) AS n FROM fair_reservations GROUP BY event_id"
        ).fetchall()
    out = {r["event_id"]: int(r["n"]) for r in rows}
    if event_ids is not None:
        return {str(e): out.get(str(e), 0) for e in event_ids}
    return out


def list_subscribers(event_id):
    """企业端展开预约名单用：预约人资料 + 本场画像 + 旧/新发送标记。"""
    eid = str(event_id or "").strip()
    if not eid:
        return []
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT user_id,created_at,updated_at FROM fair_reservations"
            " WHERE event_id=? ORDER BY created_at ASC, user_id ASC", (eid,)).fetchall()
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        users = {}
        if "users" in tables:
            for r in con.execute(
                    "SELECT user_id,account,nickname,school,major"
                    " FROM users"):
                users[r["user_id"]] = dict(r)
        profiles = {}
        inherited = {}
        if "user_profiles" in tables:
            for r in con.execute(
                    "SELECT user_id,persona,completeness,updated_at"
                    " FROM user_profiles WHERE event_id=?", (eid,)):
                profiles[r["user_id"]] = dict(r)
            # 本场没画像的人沿用其最近更新的其他场次画像（只读、不落库）
            for r in con.execute(
                    "SELECT user_id,event_id,persona,completeness,updated_at"
                    " FROM user_profiles ORDER BY updated_at DESC"):
                uid0 = r["user_id"]
                if uid0 in profiles or uid0 in inherited:
                    continue
                inherited[uid0] = dict(r)
        ev_names = {}
        if "events" in tables:
            for r in con.execute("SELECT event_id,name FROM events"):
                ev_names[r["event_id"]] = r["name"] or ""
        old_plain = set()
        for r in con.execute(
                "SELECT user_id FROM fair_user_notifications"
                " WHERE event_id=? AND kind='match_ready'", (eid,)):
            old_plain.add(r["user_id"])
        sent = {}
        for r in con.execute(
                "SELECT user_id,MAX(created_at) AS created_at"
                " FROM fair_result_sends WHERE event_id=? GROUP BY user_id",
                (eid,)):
            sent[r["user_id"]] = r["created_at"] or ""
        for r in con.execute(
                "SELECT user_id,created_at FROM fair_user_notifications"
                " WHERE event_id=? AND kind='match_ready'", (eid,)):
            if r["user_id"] not in sent:
                sent[r["user_id"]] = r["created_at"] or ""
    out = []
    for row in rows:
        uid = row["user_id"]
        u = users.get(uid) or {}
        prof = profiles.get(uid) or {}
        is_inherited = False
        from_event = ""
        if not prof and uid in inherited:
            prof = inherited[uid]
            is_inherited = True
            from_event = prof.get("event_id") or ""
        out.append({
            "user_id": uid,
            "account": u.get("account") or "",
            "nickname": u.get("nickname") or u.get("account") or "未命名用户",
            "school": u.get("school") or "",
            "major": u.get("major") or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "has_profile": bool(prof),
            "profile_inherited": is_inherited,
            "profile_from_event": from_event,
            "profile_from_event_name": ev_names.get(from_event, ""),
            "profile_completeness": int(prof.get("completeness") or 0),
            "profile_updated_at": prof.get("updated_at") or "",
            "sent": uid in sent,
            "sent_at": sent.get(uid) or "",
            "legacy_notified": uid in old_plain,
        })
    return out


def _is_expired(ev, now=None):
    if is_reserve_test_event((ev or {}).get("event_id")):
        return False
    held = str((ev or {}).get("held_on") or "").strip()[:10]
    if not held:
        return False
    try:
        held_d = datetime.datetime.strptime(held, "%Y-%m-%d").date()
    except ValueError:
        return False
    ref = now if isinstance(now, datetime.datetime) else datetime.datetime.now()
    return held_d < ref.date()


def _legacy_markers(eid):
    old_plain = set()
    public_ready = False
    with repository.connect() as con:
        _ensure(con)
        for r in con.execute(
                "SELECT user_id,kind FROM fair_user_notifications"
                " WHERE event_id=?", (eid,)):
            if r["kind"] == "match_ready":
                old_plain.add(r["user_id"])
        if con.execute(
                "SELECT 1 FROM fair_reservation_notices WHERE event_id=? LIMIT 1",
                (eid,)).fetchone() is not None:
            public_ready = True
        if not public_ready and _table_exists(con, "fair_messages"):
            row = con.execute(
                "SELECT 1 FROM fair_messages WHERE event_id=?"
                " AND (title LIKE '%匹配结果已就绪%' OR title LIKE '%匹配已就绪%'"
                " OR body LIKE '%匹配结果已生成%') LIMIT 1", (eid,)).fetchone()
            public_ready = row is not None
    return old_plain, public_ready


def _snapshot_token(eid, roster_fp, expired, subscribers):
    users = []
    for s in sorted(subscribers or [], key=lambda x: str(x.get("user_id") or "")):
        users.append([
            str(s.get("user_id") or ""),
            str(s.get("result_status") or ""),
            str(s.get("result_fp") or ""),
            1 if s.get("sent") else 0,
            1 if s.get("legacy") else 0,
        ])
    blob = {
        "event_id": str(eid or ""),
        "roster_fp": str(roster_fp or ""),
        "expired": bool(expired),
        "users": users,
    }
    raw = json.dumps(blob, ensure_ascii=False, separators=(",", ":"))
    return hashlib.blake2b(raw.encode("utf-8"), digest_size=12).hexdigest()


def _build_event_item(ev, inspector=None, now=None):
    eid = str((ev or {}).get("event_id") or "").strip()
    if not eid:
        return None
    subscribers = list_subscribers(eid)
    names = roster_store.get_names(eid)
    roster_count = len(names)
    roster_fp = roster_fingerprint(eid)
    expired = _is_expired(ev, now)
    old_plain, public_ready = _legacy_markers(eid)
    with repository.connect() as con:
        _ensure(con)
        records = {}
        for r in con.execute(
                "SELECT * FROM fair_result_sends WHERE event_id=?", (eid,)):
            records[(r["user_id"], r["roster_fp"], r["result_fp"])] = dict(r)
        read_keys = {}
        if _table_exists(con, "fair_message_reads"):
            for r in con.execute(
                    "SELECT user_id,item_key FROM fair_message_reads"):
                read_keys.setdefault(r["user_id"], set()).add(r["item_key"])
    updated = []
    for s in subscribers:
        uid = s["user_id"]
        try:
            if inspector is None:
                res = {"status": "pending", "reason": "not_inspected"}
            else:
                res = inspector(uid, eid) or {}
        except Exception as exc:                       # noqa: BLE001
            res = {"status": "failed", "reason": str(exc)[:120]}
        status = str((res or {}).get("status") or "pending").strip()
        if status not in RESULT_STATUSES:
            status = "unreadable"
        fp = str((res or {}).get("result_fp") or "") if status in READY_STATUSES else ""
        rec = records.get((uid, roster_fp, fp)) if fp else None
        sent_current = rec is not None
        had_legacy = uid in old_plain or public_ready
        legacy = bool(not sent_current and had_legacy)
        if is_reserve_test_event(eid):
            # 固定测试场次允许重复发送匹配结果：历史发送记录不算“已发”，
            # 状态始终保持“N 人未发 / M 人可发送”，与其他场次展示口径一致。
            rec = None
            sent_current = False
            had_legacy = False
            legacy = False
        if sent_current:
            send_status = "sent"
        elif status in READY_STATUSES:
            if expired:
                send_status = "expired"
            elif legacy:
                send_status = "legacy"
            else:
                send_status = "sendable"
        else:
            send_status = status
        sent_at = str(rec.get("created_at") or "") if rec else ""
        nid = int(rec.get("notification_id") or 0) if rec else 0
        read = bool(nid and ("n:%d" % abs(nid)) in read_keys.get(uid, set()))
        item = dict(s)
        item.update({
            "result_status": status,
            "result_reason": str((res or {}).get("reason") or ""),
            "result_fp": fp,
            "result_version": fp[:12],
            "send_status": send_status,
            "sent": sent_current,
            "sent_at": sent_at,
            "legacy": legacy,
            "legacy_counted": bool(had_legacy),
            "zero_hit": status == "zero_hit",
            "inbox_written": int(rec.get("inbox_written") or 0) if rec else 0,
            "system_notified": int(rec.get("system_notified") or 0) if rec else 0,
            "read": read,
            "notification_id": nid,
        })
        updated.append(item)

    count = len(updated)
    sent_count = sum(1 for s in updated if s["sent"])
    pending_count = count - sent_count
    sendable_count = sum(
        1 for s in updated
        if s["result_status"] in READY_STATUSES and not s["sent"]) if not expired else 0
    profile_missing_count = sum(
        1 for s in updated if s["result_status"] == "profile_missing")
    processing_count = sum(1 for s in updated if s["result_status"] == "pending")
    failed_count = sum(1 for s in updated if s["result_status"] == "failed")
    stale_count = sum(1 for s in updated if s["result_status"] == "stale")
    unreadable_count = sum(1 for s in updated if s["result_status"] == "unreadable")
    roster_missing_count = sum(
        1 for s in updated if s["result_status"] == "roster_missing")
    legacy_count = sum(1 for s in updated if s["legacy"])
    zero_hit_sendable = sum(
        1 for s in updated
        if s["result_status"] == "zero_hit" and not s["sent"]) if not expired else 0
    expired_pending = bool(expired and pending_count > 0)
    if expired_pending or failed_count > 0 or unreadable_count > 0:
        priority = 0
    elif sendable_count > 0:
        priority = 1
    elif legacy_count > 0:
        priority = 2
    elif processing_count > 0 or stale_count > 0:
        priority = 3
    elif roster_count <= 0:
        priority = 4
    elif profile_missing_count > 0:
        priority = 5
    elif pending_count == 0:
        priority = 6
    else:
        priority = 5
    if expired_pending:
        state = "expired"
    elif failed_count > 0 or unreadable_count > 0:
        state = "error"
    elif legacy_count > 0:
        state = "review"
    elif sendable_count > 0:
        state = "sendable"
    elif processing_count > 0 or stale_count > 0:
        state = "processing"
    elif roster_count <= 0:
        state = "waiting_roster"
    elif profile_missing_count > 0:
        state = "profile_missing"
    elif pending_count == 0:
        state = "done"
    else:
        state = "waiting"

    metrics = {
        "inbox_written": sum(int(s.get("inbox_written") or 0) for s in updated if s["sent"]),
        "system_notified": sum(int(s.get("system_notified") or 0) for s in updated if s["sent"]),
        "read": sum(1 for s in updated if s["sent"] and s["read"]),
        "unread": sum(1 for s in updated if s["sent"] and not s["read"]),
    }
    subscribers_sorted = sorted(
        updated, key=lambda s: (str(s["created_at"]), str(s["user_id"])))
    token = _snapshot_token(eid, roster_fp, expired, updated)
    ev_name = str(ev.get("name") or "")
    return {
        "event_id": eid,
        "event_name": ev_name,
        "school": str(ev.get("school") or ""),
        "held_on": str(ev.get("held_on") or ""),
        "count": count,
        "subscribers": subscribers_sorted,
        "roster_count": roster_count,
        "roster_fp": roster_fp,
        "sent_count": sent_count,
        "pending_count": pending_count,
        "sendable_count": sendable_count,
        "zero_hit_sendable_count": zero_hit_sendable,
        "profile_missing_count": profile_missing_count,
        "processing_count": processing_count,
        "failed_count": failed_count,
        "stale_count": stale_count,
        "unreadable_count": unreadable_count,
        "roster_missing_count": roster_missing_count,
        "legacy_count": legacy_count,
        "expired": bool(expired),
        "expired_pending": expired_pending,
        "state": state,
        "priority": priority,
        "review_needed": bool(legacy_count > 0),
        "can_send": bool(sendable_count > 0 and not expired),
        "sent_at": max([s["sent_at"] for s in updated if s["sent"] and s["sent_at"]]
                       or [""]),
        "metrics": metrics,
        "snapshot": token,
        "ready_title": _ready_title(ev_name),
        "ready_body": _ready_body(roster_count),
        "zero_hit_body": _zero_hit_body(),
    }


def _sort_items(items):
    return sorted(items, key=lambda it: (
        int(it.get("priority") or 0),
        str(it.get("held_on") or "9999-99-99"),
        -int(it.get("pending_count") or 0),
        str(it.get("event_id") or ""),
    ))


def overview_for_ops(events=None, inspector=None, now=None, include_empty=False):
    """企业端预约总览：按有效预约逐人核对结果版本、画像与发送状态。"""
    evs = list(events if events is not None else auth_srv.list_events())
    out = []
    for ev in evs:
        eid = str((ev or {}).get("event_id") or "").strip()
        if not eid:
            continue
        item = _build_event_item(ev, inspector=inspector, now=now)
        if not item:
            continue
        if int(item.get("count") or 0) <= 0 and not include_empty:
            continue
        out.append(item)
    return _sort_items(out)


def overview_for_event(event_id, inspector=None, now=None, include_empty=True):
    eid = str(event_id or "").strip()
    if not eid:
        return None
    ev = auth_srv.get_event(eid)
    if not ev:
        return None
    item = _build_event_item(ev, inspector=inspector, now=now)
    if item and int(item.get("count") or 0) <= 0 and not include_empty:
        return None
    return item


def summary_for_ops(items):
    active = [it for it in (items or []) if int(it.get("pending_count") or 0) > 0]
    return {
        "pending_events": len(active),
        "pending_people": sum(int(it.get("pending_count") or 0) for it in active),
        "review_events": sum(1 for it in active if it.get("review_needed")),
        "processing_events": sum(
            1 for it in active
            if int(it.get("processing_count") or 0) > 0
            or int(it.get("stale_count") or 0) > 0),
        "waiting_events": sum(
            1 for it in active
            if int(it.get("roster_count") or 0) <= 0
            or int(it.get("profile_missing_count") or 0) > 0),
        "sendable_events": sum(
            1 for it in active if int(it.get("sendable_count") or 0) > 0),
        "blocked_events": sum(1 for it in active if int(it.get("priority") or 0) == 0),
        "expired_events": sum(1 for it in active if it.get("expired_pending")),
    }


class _AbortConflict(Exception):
    pass


def notify_reservers(event_id, event_name="", count=None, now=None,
                     user_ids=None, inspector=None, snapshot=None):
    """服务端复核快照后，把当前版本匹配结果写为个人消息并记录发送版本。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    ev = auth_srv.get_event(eid)
    if not ev:
        raise ValueError("场次不存在。")
    if inspector is None:
        raise ValueError("缺少结果核对逻辑，不能发送匹配结果。")
    token_in = str(snapshot or "").strip()
    if not token_in:
        raise ValueError("缺少发送前核对快照，请刷新后重试。")
    fresh = _build_event_item(ev, inspector=inspector, now=now)
    if token_in != fresh.get("snapshot"):
        raise SnapshotConflict(snapshot=fresh)
    if fresh.get("expired"):
        raise ValueError("该场次已过期，不能发送匹配结果。")
    allow = None
    if user_ids is not None:
        allow = {str(u).strip() for u in user_ids if str(u or "").strip()}
    targets = [
        s for s in fresh["subscribers"]
        if s["result_status"] in READY_STATUSES and not s["sent"]
        and (allow is None or s["user_id"] in allow)
    ]
    already = sum(1 for s in fresh["subscribers"] if s["sent"])
    roster_fp = fresh["roster_fp"]
    now_s = _now(now)
    title = _ready_title(event_name or ev.get("name") or "")
    body = _ready_body(count if count is not None else fresh["roster_count"])
    expected = {
        s["user_id"]: (s["result_status"], s["result_fp"])
        for s in fresh["subscribers"]
    }
    inserted = 0
    skipped_already = 0
    try:
        with repository.connect() as con:
            _ensure(con)
            con.execute("BEGIN IMMEDIATE")
            rows = con.execute(
                "SELECT user_id FROM fair_reservations WHERE event_id=?"
                " ORDER BY created_at ASC, user_id ASC", (eid,)).fetchall()
            cur_uids = [r["user_id"] for r in rows]
            if sorted(cur_uids) != sorted(expected.keys()):
                raise _AbortConflict()
            if roster_fingerprint(eid) != roster_fp:
                raise _AbortConflict()
            if len(roster_store.get_names(eid)) != int(fresh["roster_count"] or 0):
                raise _AbortConflict()
            if _is_expired(ev, now):
                raise _AbortConflict()
            for uid in cur_uids:
                try:
                    res = inspector(uid, eid) or {}
                except Exception as exc:               # noqa: BLE001
                    res = {"status": "failed", "reason": str(exc)[:120]}
                st = str(res.get("status") or "pending").strip()
                if st not in RESULT_STATUSES:
                    st = "unreadable"
                fp = str(res.get("result_fp") or "") if st in READY_STATUSES else ""
                if expected.get(uid) != (st, fp):
                    raise _AbortConflict()
            for s in targets:
                uid = s["user_id"]
                st, fp = expected.get(uid, ("", ""))
                if st not in READY_STATUSES or not fp:
                    raise _AbortConflict()
                exists = con.execute(
                    "SELECT 1 FROM fair_result_sends WHERE user_id=? AND event_id=?"
                    " AND roster_fp=? AND result_fp=?",
                    (uid, eid, roster_fp, fp)).fetchone()
                if exists is not None:
                    skipped_already += 1
                    continue
                zero_hit = st == "zero_hit"
                body_i = _zero_hit_body() if zero_hit else body
                kind = "match_ready:%s:%s" % (roster_fp, fp)
                cur = con.execute(
                    "INSERT OR IGNORE INTO fair_user_notifications"
                    "(user_id,event_id,kind,title,body,created_at)"
                    " VALUES(?,?,?,?,?,?)",
                    (uid, eid, kind, title, body_i, now_s))
                if cur.rowcount:
                    nid = int(cur.lastrowid or 0)
                    wrote = 1
                else:
                    row = con.execute(
                        "SELECT id FROM fair_user_notifications"
                        " WHERE user_id=? AND event_id=? AND kind=?",
                        (uid, eid, kind)).fetchone()
                    nid = int(row["id"]) if row else 0
                    wrote = 0
                sres = con.execute(
                    "INSERT OR IGNORE INTO fair_result_sends"
                    "(user_id,event_id,roster_fp,result_fp,kind,title,body,"
                    " zero_hit,notification_id,inbox_written,system_notified,"
                    " created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (uid, eid, roster_fp, fp, kind, title, body_i,
                     1 if zero_hit else 0, nid, wrote, wrote, now_s))
                if sres.rowcount:
                    inserted += 1
    except _AbortConflict:
        latest = overview_for_event(eid, inspector=inspector, now=now,
                                    include_empty=True)
        raise SnapshotConflict(snapshot=latest)
    latest = overview_for_event(eid, inspector=inspector, now=now,
                                include_empty=True)
    already += skipped_already
    if not targets:
        skipped = ("already_notified"
                   if fresh.get("pending_count") == 0 else "no_sendable")
    elif inserted == 0:
        skipped = "already_notified"
    else:
        skipped = ""
    latest_metrics = (latest or {}).get("metrics") or {}
    return {
        "notified": inserted,
        "recipients": len(targets),
        "already": already,
        "skipped": skipped,
        "title": title,
        "body": body,
        "zero_hit_body": _zero_hit_body(),
        "inbox_written": inserted,
        "system_notified": inserted,
        "read_count": int(latest_metrics.get("read") or 0),
        "metrics": {
            "inbox_written": inserted,
            "system_notified": inserted,
            "read": int(latest_metrics.get("read") or 0),
            "unread": int(latest_metrics.get("unread") or 0),
        },
        "snapshot": latest,
    }


def notify_test_reservers(event_id, inspector=None, now=None):
    """固定测试场次：给已预约且结果就绪的学生发送匹配结果，可重复发送不限次数。

    与 notify_reservers 口径一致（只发给 result_status 为 ready/zero_hit 的预约者），
    区别是不按 fair_result_sends 去重：每次点击都生成一批新的个人通知。
    """
    eid = str(event_id or "").strip()
    if not is_reserve_test_event(eid):
        raise ValueError("仅固定测试场次支持重复发送匹配结果。")
    ev = auth_srv.get_event(eid)
    if not ev:
        raise ValueError("场次不存在。")
    if inspector is None:
        raise ValueError("缺少结果核对逻辑，不能发送匹配结果。")
    fresh = _build_event_item(ev, inspector=inspector, now=now)
    targets = [s for s in fresh["subscribers"]
               if s["result_status"] in READY_STATUSES]
    title = _ready_title(ev.get("name") or "")
    body = _ready_body(fresh.get("roster_count") or 0)
    zero_body = _zero_hit_body()
    now_s = _now(now)
    kind = "test_match_ready:%s" % uuid.uuid4().hex[:12]
    inserted = 0
    with repository.connect() as con:
        _ensure(con)
        for s in targets:
            uid = s["user_id"]
            body_i = zero_body if s["result_status"] == "zero_hit" else body
            cur = con.execute(
                "INSERT OR IGNORE INTO fair_user_notifications"
                "(user_id,event_id,kind,title,body,created_at)"
                " VALUES(?,?,?,?,?,?)",
                (uid, eid, kind, title, body_i, now_s))
            inserted += int(bool(cur.rowcount))
    skipped = ""
    if not targets:
        skipped = "no_sendable"
    elif inserted == 0:
        skipped = "already_notified"
    return {"notified": inserted, "recipients": len(targets),
            "skipped": skipped, "title": title, "body": body,
            "event_id": eid}


def notify_reserved(event_id, user_id, event_name="", now=None):
    """预约成功即时通知：名单未出时也让学生手机端立刻收到一条系统通知。"""
    eid = str(event_id or "").strip()
    uid = str(user_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    if not uid:
        raise ValueError("缺少用户。")
    if not auth_srv.event_exists(eid):
        raise ValueError("场次不存在。")
    ev = auth_srv.get_event(eid) or {}
    name = str(event_name or ev.get("name") or "").strip() or "本场双选会"
    title = "已预约：%s" % name
    if len(title) > message_store.TITLE_MAX:
        title = title[:message_store.TITLE_MAX - 1] + "…"
    body = "名单公布或匹配结果出来后，会通知你。"
    now_s = _now(now)
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "DELETE FROM fair_user_notifications"
            " WHERE user_id=? AND event_id=? AND kind='reserve_ack'",
            (uid, eid))
        cur = con.execute(
            "INSERT INTO fair_user_notifications"
            "(user_id,event_id,kind,title,body,created_at)"
            " VALUES(?,?,'reserve_ack',?,?,?)",
            (uid, eid, title, body, now_s))
        nid = int(cur.lastrowid or 0)
    return {"notified": 1, "id": nid, "title": title, "body": body}


def reminder_recipient_ids(event_id, audience="reserved"):
    """场次提醒收件人：默认仅本场有效预约者；新场预约提醒可显式含新场订阅者。"""
    eid = str(event_id or "").strip()
    ids = []
    if eid:
        ids.extend(list_user_ids(eid))
    if audience == "new_event":
        for uid in new_event_subscriber_ids():
            if uid not in ids:
                ids.append(uid)
    elif audience != "reserved":
        raise ValueError("未知提醒受众。")
    return ids


def notify_reminder(event_id, title, body, message_id=0, now=None,
                    audience="reserved"):
    """场次提醒写个人通知；支持按消息 id 多次发送且逐人幂等。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    title = str(title or "").strip()
    body = str(body or "").strip()
    users = reminder_recipient_ids(eid, audience=audience)
    if not users:
        return {"notified": 0, "recipients": 0, "audience": audience}
    kind = "reminder:%d" % int(message_id or 0)
    now_s = _now(now)
    inserted = 0
    with repository.connect() as con:
        _ensure(con)
        for uid in users:
            cur = con.execute(
                "INSERT OR IGNORE INTO fair_user_notifications"
                "(user_id,event_id,kind,title,body,created_at)"
                " VALUES(?,?,?,?,?,?)",
                (uid, eid, kind, title, body, now_s))
            inserted += int(bool(cur.rowcount))
    return {"notified": inserted, "recipients": len(users),
            "audience": audience}


def roster_fingerprint(fair_id):
    """本场名单内容指纹：企业名顺序 + 岗位 + 展位/人数/投递方式。"""
    fid = str(fair_id or "").strip()
    if not fid:
        return ""
    payload = [roster_store.get_names(fid),
               roster_store.positions_fp(fid),
               roster_store.meta_fp(fid)]
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.blake2b(raw.encode("utf-8"), digest_size=12).hexdigest()


def _ready_title(event_name):
    name = str(event_name or "").strip() or "本场双选会"
    title = "匹配结果已就绪：%s" % name
    return title if len(title) <= message_store.TITLE_MAX \
        else title[:message_store.TITLE_MAX - 1] + "…"


def _ready_body(count):
    if count and count > 0:
        return ("本场参会企业名单已就绪（共 %d 家），匹配结果已生成。"
                "请打开本场查看你的岗位匹配排行。" % count)
    return "本场参会企业名单已就绪，匹配结果已生成。请打开本场查看你的岗位匹配排行。"


def _zero_hit_body():
    return "本场已匹配完，暂未找到符合条件的岗位。请打开本场查看企业名单与后续安排。"


def notify_roster_ready(event_id, event_name="", count=None, fp="", now=None):
    """已废弃：名单重建不再自动发公共「匹配结果已就绪」消息。"""
    return {"notified": 0, "recipients": 0, "skipped": "deprecated",
            "message": None}


def _clean_uid(user_id):
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("请先登录。")
    return uid


def get_new_event_pref(user_id):
    uid = _clean_uid(user_id)
    with repository.connect() as con:
        _ensure(con)
        row = con.execute(
            "SELECT new_event,updated_at FROM fair_notification_prefs"
            " WHERE user_id=?", (uid,)).fetchone()
    return {"new_event": bool(row["new_event"]) if row else False,
            "updated_at": row["updated_at"] if row else ""}


def set_new_event_pref(user_id, enabled, now=None):
    uid = _clean_uid(user_id)
    now_s = _now(now)
    val = 1 if enabled else 0
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "INSERT INTO fair_notification_prefs(user_id,new_event,updated_at)"
            " VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
            "new_event=excluded.new_event, updated_at=excluded.updated_at",
            (uid, val, now_s))
    return {"new_event": bool(val), "updated_at": now_s}


def new_event_subscriber_ids():
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT user_id FROM fair_notification_prefs WHERE new_event=1"
            " ORDER BY user_id ASC").fetchall()
    return [r["user_id"] for r in rows]


def _new_event_title(event_name):
    name = str(event_name or "").strip() or "新双选会"
    title = "新增双选会：%s" % name
    return title if len(title) <= message_store.TITLE_MAX \
        else title[:message_store.TITLE_MAX - 1] + "…"


def _new_event_body(event_name, school="", held_on=""):
    parts = []
    if held_on:
        parts.append("时间：%s" % held_on)
    if school:
        parts.append("学校：%s" % school)
    line = "新增一场双选会" + ("（%s）" % " · ".join(parts) if parts else "")
    name = str(event_name or "").strip()
    if name and name not in line:
        line += "：%s" % name
    return (line + "。可打开匹配端查看场次状态；有名单后可直接匹配，暂无名单可先预约。")[:message_store.BODY_MAX]


def notify_new_event(event_id, event_name="", school="", held_on="", now=None):
    """新增双选会时，只给主动开启「新增双选会信息通知我」的用户写站内通知。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    users = new_event_subscriber_ids()
    if not users:
        return {"notified": 0, "recipients": 0, "skipped": "no_subscribers",
                "title": ""}
    title = _new_event_title(event_name)
    body = _new_event_body(event_name, school=school, held_on=held_on)
    now_s = _now(now)
    inserted = 0
    with repository.connect() as con:
        _ensure(con)
        for uid in users:
            cur = con.execute(
                "INSERT OR IGNORE INTO fair_user_notifications"
                "(user_id,event_id,kind,title,body,created_at)"
                " VALUES(?,?,'new_event',?,?,?)",
                (uid, eid, title, body, now_s))
            inserted += int(bool(cur.rowcount))
    return {"notified": inserted, "recipients": len(users),
            "skipped": "" if inserted else "already_notified",
            "title": title}


def list_user_notifications(user_id, limit=50):
    uid = str(user_id or "").strip()
    if not uid:
        return []
    try:
        limit = max(1, min(100, int(limit or 50)))
    except (TypeError, ValueError):
        limit = 50
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT * FROM (SELECT * FROM fair_user_notifications"
            " WHERE user_id=? ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
            (uid, limit)).fetchall()
    return [{"id": r["id"], "event_id": r["event_id"], "kind": r["kind"],
             "title": r["title"], "body": r["body"],
             "sender": "系统通知", "created_at": r["created_at"]}
            for r in rows]
