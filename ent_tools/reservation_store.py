# -*- coding: utf-8 -*-
"""学生真实预约表与「匹配结果就绪」通知。

预约是一人一场一行（主键 user_id + event_id），订阅/取消幂等、取消立即生效。
名单重建完成后调用 notify_roster_ready()：按场次读取预约用户，用名单指纹去重，
只在有预约用户且名单发生变化时写一条站内消息到该场次消息中心（学生端轮询读取）。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import sqlite3

import auth_srv
import message_store
import repository
import roster_store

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
"""


def _now(now=None):
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def _ensure(con):
    con.executescript(DDL)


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
    """企业端展开预约名单用：预约人资料 + 本场画像 + 匹配结果是否已发送。"""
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
        if "user_profiles" in tables:
            for r in con.execute(
                    "SELECT user_id,persona,completeness,updated_at"
                    " FROM user_profiles WHERE event_id=?", (eid,)):
                profiles[r["user_id"]] = dict(r)
        sent = {}
        for r in con.execute(
                "SELECT user_id,created_at FROM fair_user_notifications"
                " WHERE event_id=? AND kind='match_ready'", (eid,)):
            sent[r["user_id"]] = r["created_at"]
    out = []
    for row in rows:
        uid = row["user_id"]
        u = users.get(uid) or {}
        prof = profiles.get(uid) or {}
        out.append({
            "user_id": uid,
            "account": u.get("account") or "",
            "nickname": u.get("nickname") or u.get("account") or "未命名用户",
            "school": u.get("school") or "",
            "major": u.get("major") or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "has_profile": bool(prof),
            "profile_completeness": int(prof.get("completeness") or 0),
            "profile_updated_at": prof.get("updated_at") or "",
            "sent": uid in sent,
            "sent_at": sent.get(uid) or "",
        })
    return out


def overview_for_ops(events=None):
    """企业端预约总览：按场次给出预约人数、展开名单、名单/发送状态。"""
    evs = list(events if events is not None else auth_srv.list_events())
    out = []
    for ev in evs:
        eid = str(ev.get("event_id") or "").strip()
        if not eid:
            continue
        subscribers = list_subscribers(eid)
        names = roster_store.get_names(eid)
        sent_times = [s["sent_at"] for s in subscribers if s["sent"] and s["sent_at"]]
        sent_count = sum(1 for s in subscribers if s["sent"])
        out.append({
            "event_id": eid,
            "event_name": str(ev.get("name") or ""),
            "school": str(ev.get("school") or ""),
            "held_on": str(ev.get("held_on") or ""),
            "count": len(subscribers),
            "subscribers": subscribers,
            "roster_count": len(names),
            "sent_count": sent_count,
            "pending_count": len(subscribers) - sent_count,
            "sent_at": max(sent_times) if sent_times else "",
            "can_send": bool(names and len(subscribers) > sent_count),
        })
    return out


def notify_reservers(event_id, event_name="", count=None, now=None,
                     user_ids=None):
    """名单下发后一键把匹配结果就绪通知发给本场每个预约学生（逐人幂等）。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    if not auth_srv.event_exists(eid):
        raise ValueError("场次不存在。")
    names = roster_store.get_names(eid)
    if not names:
        raise ValueError("本场企业名单尚未下发，不能发送匹配结果。")
    if count is None:
        count = len(names)
    ev = auth_srv.get_event(eid) or {}
    title = _ready_title(event_name or ev.get("name") or "")
    body = _ready_body(count)
    if user_ids is None:
        users = list_user_ids(eid)
    else:
        allow = {str(u).strip() for u in user_ids if str(u or "").strip()}
        users = [u for u in list_user_ids(eid) if u in allow]
    if not users:
        return {"notified": 0, "recipients": 0, "already": 0,
                "skipped": "no_subscribers", "title": title, "body": body}
    now_s = _now(now)
    inserted = 0
    with repository.connect() as con:
        _ensure(con)
        for uid in users:
            cur = con.execute(
                "INSERT OR IGNORE INTO fair_user_notifications"
                "(user_id,event_id,kind,title,body,created_at)"
                " VALUES(?,?,'match_ready',?,?,?)",
                (uid, eid, title, body, now_s))
            inserted += int(bool(cur.rowcount))
    return {"notified": inserted, "recipients": len(users),
            "already": len(users) - inserted,
            "skipped": "" if inserted else "already_notified",
            "title": title, "body": body}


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


def reminder_recipient_ids(event_id):
    """场次提醒收件人：本场预约者 + 全局开启「新场次提醒」的学生。"""
    eid = str(event_id or "").strip()
    ids = []
    if eid:
        ids.extend(list_user_ids(eid))
    for uid in new_event_subscriber_ids():
        if uid not in ids:
            ids.append(uid)
    return ids


def notify_reminder(event_id, title, body, message_id=0, now=None):
    """场次提醒同时写个人通知，支持按消息 id 多次发送且逐人幂等。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    title = str(title or "").strip()
    body = str(body or "").strip()
    users = reminder_recipient_ids(eid)
    if not users:
        return {"notified": 0, "recipients": 0}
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
    return {"notified": inserted, "recipients": len(users)}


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


def notify_roster_ready(event_id, event_name="", count=None, fp="", now=None):
    """名单重建完成后通知预约同学；同一名单指纹只发一次。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("缺少场次。")
    if not fp:
        fp = roster_fingerprint(eid)
    users = list_user_ids(eid)
    if not users:
        return {"notified": 0, "recipients": 0, "skipped": "no_subscribers",
                "message": None}
    with repository.connect() as con:
        _ensure(con)
        prev = con.execute(
            "SELECT fp FROM fair_reservation_notices WHERE event_id=?",
            (eid,)).fetchone()
    if prev is not None and prev["fp"] == fp:
        return {"notified": 0, "recipients": len(users),
                "skipped": "already_notified", "message": None}
    msg = message_store.create_message(
        eid, _ready_title(event_name), _ready_body(count),
        created_by="system", created_by_name="系统通知")
    now_s = _now(now)
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "INSERT INTO fair_reservation_notices(event_id,fp,message_id,notified_at)"
            " VALUES(?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET "
            "fp=excluded.fp, message_id=excluded.message_id,"
            " notified_at=excluded.notified_at",
            (eid, fp, int(msg["id"]), now_s))
    return {"notified": len(users), "recipients": len(users),
            "skipped": "", "message": msg}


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
    return title if len(title) <= message_store.TITLE_MAX         else title[:message_store.TITLE_MAX - 1] + "…"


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
