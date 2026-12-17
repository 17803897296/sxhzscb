# -*- coding: utf-8 -*-
"""场次提醒消息：维护者按场次发送，学生在页面内按序接收。"""
from __future__ import annotations

import time

import repository

DDL = """
CREATE TABLE IF NOT EXISTS fair_messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        TEXT NOT NULL,
    title           TEXT NOT NULL,
    body            TEXT NOT NULL DEFAULT '',
    created_by      TEXT NOT NULL DEFAULT '',
    created_by_name TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fair_messages_event
    ON fair_messages(event_id, id);
"""

TITLE_MAX = 80
BODY_MAX = 500


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ensure(con):
    con.executescript(DDL)


def _out(row):
    return {
        "id": row["id"],
        "seq": row["id"],
        "event_id": row["event_id"],
        "title": row["title"],
        "body": row["body"],
        "sender": row["created_by_name"] or "维护者",
        "created_at": row["created_at"],
    }


def list_messages(event_id, after=0, limit=50):
    """after>0 取增量；after<=0 取该场最近 limit 条（按时间正序返回）。"""
    event_id = str(event_id or "").strip()
    if not event_id:
        return []
    try:
        after = max(0, int(after or 0))
    except (TypeError, ValueError):
        after = 0
    try:
        limit = max(1, min(100, int(limit or 50)))
    except (TypeError, ValueError):
        limit = 50
    with repository.connect() as con:
        _ensure(con)
        if after > 0:
            rows = con.execute(
                "SELECT * FROM fair_messages WHERE event_id=? AND id>?"
                " ORDER BY id ASC LIMIT ?", (event_id, after, limit)).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM (SELECT * FROM fair_messages WHERE event_id=?"
                " ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                (event_id, limit)).fetchall()
        return [_out(r) for r in rows]


def list_messages_any(event_ids, after=0, limit=50):
    """跨场次读取公共消息：after>0 取增量；after<=0 取这些场次最近 limit 条。"""
    ids = []
    for e in (event_ids or []):
        s = str(e or "").strip()
        if s and s not in ids:
            ids.append(s)
    if not ids:
        return []
    try:
        after = max(0, int(after or 0))
    except (TypeError, ValueError):
        after = 0
    try:
        limit = max(1, min(100, int(limit or 50)))
    except (TypeError, ValueError):
        limit = 50
    marks = ",".join("?" for _ in ids)
    with repository.connect() as con:
        _ensure(con)
        if after > 0:
            rows = con.execute(
                "SELECT * FROM fair_messages WHERE event_id IN (%s) AND id>?"
                " ORDER BY id ASC LIMIT ?" % marks,
                tuple(ids) + (after, limit)).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM (SELECT * FROM fair_messages WHERE event_id IN (%s)"
                " ORDER BY id DESC LIMIT ?) ORDER BY id ASC" % marks,
                tuple(ids) + (limit,)).fetchall()
        return [_out(r) for r in rows]


def create_message(event_id, title, body, created_by="", created_by_name=""):
    event_id = str(event_id or "").strip()
    title = str(title or "").strip()
    body = str(body or "").strip()
    if not event_id:
        raise ValueError("缺少场次。")
    if not title:
        raise ValueError("请填写提醒标题。")
    if len(title) > TITLE_MAX:
        raise ValueError("标题最多 %d 个字符。" % TITLE_MAX)
    if len(body) > BODY_MAX:
        raise ValueError("内容最多 %d 个字符。" % BODY_MAX)
    with repository.connect() as con:
        _ensure(con)
        cur = con.execute(
            "INSERT INTO fair_messages(event_id,title,body,created_by,"
            "created_by_name,created_at) VALUES(?,?,?,?,?,?)",
            (event_id, title, body, str(created_by or ""),
             str(created_by_name or ""), _now()))
        row = con.execute("SELECT * FROM fair_messages WHERE id=?",
                          (cur.lastrowid,)).fetchone()
        return _out(row)


READS_DDL = """
CREATE TABLE IF NOT EXISTS fair_message_reads (
    user_id  TEXT NOT NULL,
    item_key TEXT NOT NULL,
    read_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, item_key)
);
"""


def list_read_keys(user_id):
    """该用户已读的消息键集合（公共消息 m:<id> / 个人通知 n:<id>）。"""
    uid = str(user_id or "").strip()
    if not uid:
        return set()
    with repository.connect() as con:
        con.executescript(READS_DDL)
        rows = con.execute(
            "SELECT item_key FROM fair_message_reads WHERE user_id=?",
            (uid,)).fetchall()
    return {str(r["item_key"]) for r in rows}


def mark_read(user_id, keys):
    """幂等标记已读；keys 只接受规范格式，返回实际写入条数。"""
    uid = str(user_id or "").strip()
    if not uid:
        return 0
    clean = []
    for k in (keys or []):
        s = str(k or "").strip()
        if len(s) >= 3 and s[0] in ("m", "n") and s[1] == ":" and s[2:].isdigit():
            if s not in clean:
                clean.append(s)
    if not clean:
        return 0
    now = _now()
    inserted = 0
    with repository.connect() as con:
        con.executescript(READS_DDL)
        for k in clean:
            cur = con.execute(
                "INSERT OR IGNORE INTO fair_message_reads(user_id,item_key,read_at)"
                " VALUES(?,?,?)", (uid, k, now))
            inserted += int(bool(cur.rowcount))
    return inserted
