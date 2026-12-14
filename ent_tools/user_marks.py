# -*- coding: utf-8 -*-
"""用户级企业标记「已去 / 已投递」，跨场沿用（2026-12-14）。

为什么单独一张表：这是学生个人进度，不改企业档案、不改画像、不参与打分。
主键 (user_id, company, mark) 不绑定场次——上一场标了「已去 / 已投递」，
下一场同一家企业仍能记住；event_id 只记录最近一次标记发生在哪一场。
"""
from __future__ import annotations

import time

import repository

DB = ""          # 测试可指向临时库；空 = 走 repository 的活库
MARK_TYPES = ("visited", "applied")
MARK_LABELS = {"visited": "已去", "applied": "已投递"}
MAX_COMPANY = 120
MAX_EVENT = 64

DDL = """
CREATE TABLE IF NOT EXISTS fair_user_marks (
    user_id     TEXT NOT NULL,
    company     TEXT NOT NULL,
    mark        TEXT NOT NULL,
    event_id    TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, company, mark)
);
CREATE INDEX IF NOT EXISTS idx_user_marks_user ON fair_user_marks(user_id);
"""


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ensure(con):
    con.executescript(DDL)


def _clean_company(company):
    c = " ".join(str(company or "").split())
    if not c:
        raise ValueError("公司名不能为空")
    if len(c) > MAX_COMPANY:
        raise ValueError("公司名过长")
    return c


def _clean_mark(mark):
    m = str(mark or "").strip()
    if m not in MARK_TYPES:
        raise ValueError("标记类型只能是 visited / applied")
    return m


def _item(r):
    return {"company": r["company"], "mark": r["mark"],
            "event_id": r["event_id"], "updated_at": r["updated_at"]}


def set_mark(user_id, company, mark, event_id="", on=True):
    """打开/取消一个标记，返回当前行（取消返回 None）。"""
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("缺少用户")
    company = _clean_company(company)
    mark = _clean_mark(mark)
    eid = str(event_id or "").strip()[:MAX_EVENT]
    with repository.connect(DB or None) as con:
        _ensure(con)
        if not on:
            con.execute(
                "DELETE FROM fair_user_marks WHERE user_id=? AND company=? AND mark=?",
                (uid, company, mark))
            return None
        con.execute(
            "INSERT INTO fair_user_marks(user_id,company,mark,event_id,updated_at)"
            " VALUES(?,?,?,?,?)"
            " ON CONFLICT(user_id,company,mark) DO UPDATE SET"
            " event_id=excluded.event_id, updated_at=excluded.updated_at",
            (uid, company, mark, eid, _now()))
        r = con.execute(
            "SELECT * FROM fair_user_marks WHERE user_id=? AND company=? AND mark=?",
            (uid, company, mark)).fetchone()
        return _item(r)


def list_marks(user_id, event_id=None):
    """列出某个用户的全部标记；不传 event_id 即跨场全部返回。"""
    uid = str(user_id or "").strip()
    if not uid:
        return []
    eid = str(event_id or "").strip()
    with repository.connect(DB or None) as con:
        _ensure(con)
        if eid:
            rows = con.execute(
                "SELECT * FROM fair_user_marks WHERE user_id=? AND event_id=?"
                " ORDER BY updated_at DESC, company", (uid, eid)).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM fair_user_marks WHERE user_id=?"
                " ORDER BY updated_at DESC, company", (uid,)).fetchall()
        return [_item(r) for r in rows]
