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
