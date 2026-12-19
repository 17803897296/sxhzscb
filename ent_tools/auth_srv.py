# -*- coding: utf-8 -*-
"""
v8 · 账号与会话（学生登录 / 画像归属 / 场次）

为什么单独一个模块：fair_ingest / fair_bridge 现在只用「全局一份生效画像」，
多用户之后不能动那套语义（现场演示仍要能匿名跑），所以身份、会话、
「谁的画像」全部放在这里，用独立表承载，主键与老表零冲突：

  users          账号（学号/手机号/邮箱）+ pbkdf2 口令哈希
  auth_sessions  cookie token（HttpOnly），默认 30 天
  events         双选会场次；一场次一份企业名单 = 一份 sqlite 库文件
  user_profiles  (user_id, event_id) → 画像文档。一人多份，按场次各存一份

老表 fair_profiles / fair_active 保持原样：它们仍是「全局当前生效画像」，
只在未登录访问时用。登录用户走 user_profiles，互不覆盖。

CLI：
    python -X utf8 auth_srv.py --init            建表（幂等）
    python -X utf8 auth_srv.py --stats           看账号与会话数
    python -X utf8 auth_srv.py --add 20230101 密码 张三
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import uuid

import repository
import cache_guard

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = repository.DATA
DB = repository.LIVE_DB

PBKDF2_ITERS = 120_000
TOKEN_TTL = 30 * 24 * 3600
MIN_PWD = 6
COOKIE_NAME = "fair_uid"

DDL = """
CREATE TABLE IF NOT EXISTS users (
    user_id     TEXT PRIMARY KEY,
    account     TEXT NOT NULL UNIQUE,
    pwd_hash    TEXT NOT NULL,
    nickname    TEXT NOT NULL DEFAULT '',
    school      TEXT NOT NULL DEFAULT '',
    major       TEXT NOT NULL DEFAULT '',
    role        TEXT NOT NULL DEFAULT 'student',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token       TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    ip          TEXT NOT NULL DEFAULT '',
    ua          TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sess_user ON auth_sessions(user_id);
CREATE TABLE IF NOT EXISTS events (
    event_id    TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    school      TEXT NOT NULL DEFAULT '',
    held_on     TEXT NOT NULL DEFAULT '',
    db_path     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'open',
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_profiles (
    user_id         TEXT NOT NULL,
    event_id        TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    persona         TEXT NOT NULL DEFAULT '',
    completeness    INTEGER NOT NULL DEFAULT 0,
    document_json   TEXT NOT NULL,
    PRIMARY KEY (user_id, event_id)
);
"""


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def connect(db=None):
    con = sqlite3.connect(db or DB, timeout=10)
    con.row_factory = sqlite3.Row
    # 多用户并发写：不给 busy_timeout 会偶发 database is locked
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init(db=None):
    con = connect(db)
    try:
        con.executescript(DDL)
        # 默认场次：库内已有的 fair_active 指向哪场，就把哪场登记进来
        if not con.execute("SELECT 1 FROM events LIMIT 1").fetchone():
            fid = ""
            try:
                row = con.execute(
                    "SELECT fair_id FROM fair_active WHERE id='current'").fetchone()
                fid = row[0] if row else ""
            except sqlite3.Error:
                pass
            con.execute(
                "INSERT INTO events(event_id,name,school,held_on,db_path,status,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (fid or "FAIR-DEFAULT", "2026 秋季双选会", "", "",
                 "", "open", _now()))
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------- password
def hash_password(pwd: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"), salt, PBKDF2_ITERS)
    return "pbkdf2_sha256$%d$%s$%s" % (
        PBKDF2_ITERS,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode())


def verify_password(pwd: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"),
                                 base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except Exception:
        return False


# ---------------------------------------------------------------- accounts
def norm_account(a: str) -> str:
    return re.sub(r"\s+", "", (a or "")).lower()


def register(account, password, nickname="", school="", major="", db=None):
    acc = norm_account(account)
    if not (4 <= len(acc) <= 32):
        return False, "账号需 4-32 位（学号 / 手机号 / 邮箱）", None
    if len(password or "") < MIN_PWD:
        return False, "密码至少 %d 位" % MIN_PWD, None
    con = connect(db)
    try:
        exists = con.execute("SELECT 1 FROM users WHERE account=?", (acc,)).fetchone()
        if exists:
            return False, "这个账号已经注册过了，直接登录", None
        uid = "u_" + uuid.uuid4().hex[:12]
        con.execute(
            "INSERT INTO users(user_id,account,pwd_hash,nickname,school,major,role,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,'student',?,?)",
            (uid, acc, hash_password(password), nickname or acc, school, major,
             _now(), _now()))
        con.commit()
        return True, "", user_by_id(uid, con)
    finally:
        con.close()


def _row_user(r):
    if not r:
        return None
    return {"user_id": r["user_id"], "account": r["account"],
            "nickname": r["nickname"], "school": r["school"],
            "major": r["major"], "role": r["role"]}


REVIEWER_ROLES = ("reviewer", "maintainer", "admin")
MAINTAINER_ROLES = ("maintainer", "admin")
ROLES = ("student",) + REVIEWER_ROLES


def is_reviewer(user):
    return bool(user) and user.get("role") in REVIEWER_ROLES


def is_maintainer(user):
    return bool(user) and user.get("role") in MAINTAINER_ROLES


def set_role(account, role, db=None):
    """设置账号角色（student / reviewer / maintainer / admin）；返回改动行数。"""
    acc = norm_account(account)
    if not acc or role not in ROLES:
        return 0
    con = connect(db)
    try:
        n = con.execute("UPDATE users SET role=?, updated_at=? WHERE account=?",
                        (role, _now(), acc)).rowcount
        con.commit()
        return n or 0
    finally:
        con.close()


def user_by_id(uid, con=None):
    own = con is None
    con = con or connect()
    try:
        return _row_user(con.execute(
            "SELECT * FROM users WHERE user_id=?", (uid,)).fetchone())
    finally:
        if own:
            con.close()


def user_by_account(account, con=None):
    acc = norm_account(account)
    if not acc:
        return None
    own = con is None
    con = con or connect()
    try:
        return _row_user(con.execute(
            "SELECT * FROM users WHERE account=?", (acc,)).fetchone())
    finally:
        if own:
            con.close()


def login(account, password, ip="", ua="", db=None):
    acc = norm_account(account)
    con = connect(db)
    try:
        r = con.execute("SELECT * FROM users WHERE account=?", (acc,)).fetchone()
        if not r or not verify_password(password or "", r["pwd_hash"]):
            return False, "账号或密码不对", None, ""
        token = secrets.token_urlsafe(32)
        exp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + TOKEN_TTL))
        con.execute(
            "INSERT INTO auth_sessions(token,user_id,created_at,expires_at,ip,ua)"
            " VALUES(?,?,?,?,?,?)",
            (token, r["user_id"], _now(), exp, ip, (ua or "")[:200]))
        # 顺手清掉这个人的过期会话，表才不会越滚越大
        con.execute("DELETE FROM auth_sessions WHERE user_id=? AND expires_at<?",
                    (r["user_id"], _now()))
        con.commit()
        return True, "", _row_user(r), token
    finally:
        con.close()


def logout(token, db=None):
    if not token:
        return
    con = connect(db)
    try:
        con.execute("DELETE FROM auth_sessions WHERE token=?", (token,))
        con.commit()
    finally:
        con.close()


def user_of(token, db=None):
    if not token:
        return None
    con = connect(db)
    try:
        r = con.execute(
            "SELECT u.* FROM auth_sessions s JOIN users u ON u.user_id=s.user_id"
            " WHERE s.token=? AND s.expires_at>?", (token, _now())).fetchone()
        return _row_user(r)
    finally:
        con.close()


def parse_cookie(header_value, name=COOKIE_NAME):
    for part in (header_value or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v.strip()
    return ""


def cookie_header(token, max_age=TOKEN_TTL, secure=True):
    """会话 cookie。

    2026-12-06：原来固定 SameSite=Lax。线上跑在宿主域名下（页面可能被内嵌），
    Lax 的 cookie 在跨站上下文里根本不会发送，表现就是「登录成功了，可再点账号
    又说没登录」。改成 SameSite=None; Secure，和沙箱自己的 __wb_rsc 保持一致。
    None 必须配 Secure（线上是 https）；本地 http 调试时由调用方传 secure=False，
    退回 Lax，避免浏览器直接丢弃 cookie。
    """
    if secure:
        return "%s=%s; Path=/; HttpOnly; SameSite=None; Secure; Max-Age=%d" % (
            COOKIE_NAME, token, max_age)
    return "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (
        COOKIE_NAME, token, max_age)


def clear_cookie_header(secure=True):
    """清 cookie，属性必须与设置时一致，否则浏览器不会覆盖。"""
    if secure:
        return "%s=; Path=/; HttpOnly; SameSite=None; Secure; Max-Age=0" % COOKIE_NAME
    return "%s=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" % COOKIE_NAME


# ---------------------------------------------------------------- profiles
def save_profile(user_id, event_id, doc, persona="", completeness=0, db=None):
    event_id = event_id or default_event_id(db)
    doc = cache_guard.normalize_profile_doc(doc)
    con = connect(db)
    try:
        con.execute(
            "INSERT OR REPLACE INTO user_profiles"
            "(user_id,event_id,updated_at,persona,completeness,document_json)"
            " VALUES(?,?,?,?,?,?)",
            (user_id, event_id, _now(), persona or "", int(completeness or 0),
             json.dumps(doc, ensure_ascii=False)))
        con.commit()
        return event_id
    finally:
        con.close()


def get_profile(user_id, event_id=None, db=None, inherit=True):
    """按场次取画像。本场没有时默认沿用最近更新的其他场次（只读兜底）。

    沿用不改 user_profiles、不覆盖原场；返回文档把 fair_id 投影到请求场次，
    并带 inherited / from_event_id / from_event_name。inherit=False 仅查本场。
    """
    con = connect(db)
    try:
        if event_id:
            r = con.execute(
                "SELECT * FROM user_profiles WHERE user_id=? AND event_id=?",
                (user_id, event_id)).fetchone()
        else:
            r = con.execute(
                "SELECT * FROM user_profiles WHERE user_id=?"
                " ORDER BY updated_at DESC LIMIT 1", (user_id,)).fetchone()
        if r:
            return {"event_id": r["event_id"], "updated_at": r["updated_at"],
                    "persona": r["persona"], "completeness": r["completeness"],
                    "document": cache_guard.normalize_profile_doc(
                        json.loads(r["document_json"])),
                    "inherited": False, "from_event_id": "", "from_event_name": ""}
        if not event_id or not inherit:
            return None
        r = con.execute(
            "SELECT * FROM user_profiles WHERE user_id=? AND event_id<>?"
            " ORDER BY updated_at DESC, rowid DESC LIMIT 1",
            (user_id, event_id)).fetchone()
        if not r:
            return None
        ev = con.execute("SELECT name FROM events WHERE event_id=?",
                         (r["event_id"],)).fetchone()
    finally:
        con.close()
    try:
        doc = json.loads(r["document_json"])
    except Exception:
        doc = {}
    doc = cache_guard.normalize_profile_doc(doc)
    doc["fair_id"] = event_id
    return {"event_id": event_id, "updated_at": r["updated_at"],
            "persona": r["persona"], "completeness": r["completeness"],
            "document": doc, "inherited": True,
            "from_event_id": r["event_id"],
            "from_event_name": ev["name"] if ev else ""}


def effective_profile(user_id, event_id=None, db=None):
    """匹配/发送用的有效画像（与 get_profile 同一套沿用规则）。"""
    prof = (get_profile(user_id, event_id, db) if db is not None
            else get_profile(user_id, event_id))
    if not prof:
        return None
    out = dict(prof)
    out["inherited"] = bool(out.get("inherited"))
    out.setdefault("from_event_id", "")
    out.setdefault("from_event_name", "")
    return out


def list_profiles(user_id, db=None):
    con = connect(db)
    try:
        return [{"event_id": r["event_id"], "updated_at": r["updated_at"],
                 "persona": r["persona"], "completeness": r["completeness"]}
                for r in con.execute(
                    "SELECT * FROM user_profiles WHERE user_id=?"
                    " ORDER BY updated_at DESC", (user_id,))]
    finally:
        con.close()


def list_users(db=None):
    """维护者用户数据库视图：账号、角色、场次画像与会话概况（不含口令/令牌）。"""
    con = connect(db)
    try:
        events = {r["event_id"]: dict(r) for r in con.execute(
            "SELECT event_id,name,school,held_on FROM events")}
        sess = {r["user_id"]: {"active_sessions": r["n"], "last_login": r["last"]}
                for r in con.execute(
                    "SELECT user_id, COUNT(*) n, MAX(created_at) last"
                    " FROM auth_sessions WHERE expires_at>? GROUP BY user_id",
                    (_now(),))}
        profiles = {}
        for r in con.execute(
                "SELECT user_id,event_id,persona,completeness,updated_at"
                " FROM user_profiles ORDER BY updated_at DESC"):
            ev = events.get(r["event_id"]) or {}
            profiles.setdefault(r["user_id"], []).append({
                "event_id": r["event_id"],
                "event_name": ev.get("name", ""),
                "school": ev.get("school", ""),
                "held_on": ev.get("held_on", ""),
                "persona": r["persona"],
                "completeness": r["completeness"],
                "updated_at": r["updated_at"],
            })
        out = []
        for r in con.execute(
                "SELECT user_id,account,nickname,school,major,role,"
                "created_at,updated_at FROM users ORDER BY created_at DESC"):
            item = dict(r)
            item["profiles"] = profiles.get(r["user_id"], [])
            item.update(sess.get(r["user_id"], {
                "active_sessions": 0, "last_login": ""}))
            out.append(item)
        return out
    finally:
        con.close()


# ---------------------------------------------------------------- events
def default_event_id(db=None):
    con = connect(db)
    try:
        r = con.execute(
            "SELECT event_id FROM events WHERE status='open'"
            " ORDER BY created_at DESC LIMIT 1").fetchone()
        if r:
            return r[0]
        r = con.execute("SELECT event_id FROM events LIMIT 1").fetchone()
        return r[0] if r else ""
    finally:
        con.close()


def list_events(db=None):
    con = connect(db)
    try:
        return [dict(r) for r in con.execute(
            "SELECT event_id,name,school,held_on,status FROM events"
            " ORDER BY created_at DESC")]
    finally:
        con.close()


def get_event(event_id, db=None):
    event_id = str(event_id or "").strip()
    if not event_id:
        return None
    con = connect(db)
    try:
        r = con.execute(
            "SELECT event_id,name,school,held_on,db_path,status,created_at"
            " FROM events WHERE event_id=?", (event_id,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def event_exists(event_id, db=None):
    event_id = str(event_id or "").strip()
    if not event_id:
        return False
    con = connect(db)
    try:
        return con.execute(
            "SELECT 1 FROM events WHERE event_id=? LIMIT 1",
            (event_id,)).fetchone() is not None
    finally:
        con.close()


def add_event(name, school="", held_on="", db_path="", db=None):
    eid = "EV-" + uuid.uuid4().hex[:8].upper()
    con = connect(db)
    try:
        con.execute(
            "INSERT INTO events(event_id,name,school,held_on,db_path,status,created_at)"
            " VALUES(?,?,?,?,?,'open',?)",
            (eid, name, school, held_on, db_path, _now()))
        con.commit()
        return eid
    finally:
        con.close()


def stats(db=None):
    con = connect(db)
    try:
        q = lambda s, p=(): con.execute(s, p).fetchone()[0]
        return {"users": q("SELECT COUNT(*) FROM users"),
                "sessions": q("SELECT COUNT(*) FROM auth_sessions WHERE expires_at>?",
                              (_now(),)),
                "events": q("SELECT COUNT(*) FROM events"),
                "user_profiles": q("SELECT COUNT(*) FROM user_profiles")}
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--add", nargs=3, metavar=("账号", "密码", "昵称"))
    a = ap.parse_args()
    if a.init:
        init()
        print("已建表：users / auth_sessions / events / user_profiles")
    if a.add:
        ok, err, u = register(a.add[0], a.add[1], a.add[2])
        print("OK" if ok else "失败：" + err, u or "")
    if a.stats or not any([a.init, a.add]):
        print(json.dumps(stats(), ensure_ascii=False))


if __name__ == "__main__":
    main()
