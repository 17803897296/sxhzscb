# -*- coding: utf-8 -*-
"""维护者运营自动化：定时巡检公告/名单状态，只把「变化」变成待办。

维护者真正需要判断的只有三件事——关注哪些场次、名单定稿后导入、发提醒；
反复搜索、比对、刷新都是非增值动作。这里用两步把人工降下来：
1. 标准巡检：patrol_now() 复用 fair_notices.run_search()，把每条结果的状态
   （名单数 / 是否定稿 / 报名截止）写进快照表；首轮只建基线，不产生待办。
2. 变化即待办：只有状态迁移（如 rolling→final）、新场次、新公告、来源异常
   才写入 fair_ops_tasks；同一变化用 dedupe_key 唯一约束去重，重复巡检不会重复提醒。

服务启动时由 fair_server 起后台线程定时巡检（FAIR_OPS_PATROL_MIN 控制，设 0 关闭），
也可以直接当命令行用：
    python -X utf8 ent_tools/fair_ops.py patrol [关键词]
    python -X utf8 ent_tools/fair_ops.py list
    python -X utf8 ent_tools/fair_ops.py done <id>
    python -X utf8 ent_tools/fair_ops.py dismiss <id>
    python -X utf8 ent_tools/fair_ops.py remind <event_id> <id>
"""
from __future__ import annotations

import argparse
import datetime
import json
import time
import sys
import threading
import traceback
import urllib.parse

import auth_srv
import fair_notices
import message_store
import repository
import reservation_store
import roster_store

FAIR_WORDS = ("双选会", "招聘会", "供需见面", "校园招聘")
TITLE_MAX = 120
DETAIL_MAX = 500

STATE_LABELS = {
    "final": "名单已定稿",
    "closed": "报名已截止",
    "rolling": "名单更新中",
    "empty": "名单待公布",
}
BASIS_LABELS = {
    "announcement_list": "学生向公告已附名单",
    "deadline": "报名截止且已有名单",
}

DDL = """
CREATE TABLE IF NOT EXISTS fair_ops_snapshots (
    item_key       TEXT PRIMARY KEY,
    kind           TEXT NOT NULL DEFAULT 'event',
    zphid          TEXT NOT NULL DEFAULT '',
    title          TEXT NOT NULL DEFAULT '',
    url            TEXT NOT NULL DEFAULT '',
    meta           TEXT NOT NULL DEFAULT '',
    source         TEXT NOT NULL DEFAULT '',
    held_date      TEXT NOT NULL DEFAULT '',
    roster_state   TEXT NOT NULL DEFAULT '',
    final_basis    TEXT NOT NULL DEFAULT '',
    roster_count   INTEGER,
    deadline       TEXT NOT NULL DEFAULT '',
    audience       TEXT NOT NULL DEFAULT '',
    first_seen_at  TEXT NOT NULL,
    last_seen_at   TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fair_ops_tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key   TEXT NOT NULL UNIQUE,
    kind         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'open',
    title        TEXT NOT NULL,
    detail       TEXT NOT NULL DEFAULT '',
    event_ref    TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    closed_at    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_fair_ops_tasks_status
    ON fair_ops_tasks(status, id);
CREATE TABLE IF NOT EXISTS fair_ops_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fair_event_links (
    event_id   TEXT PRIMARY KEY,
    item_key   TEXT NOT NULL UNIQUE,
    zphid      TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL DEFAULT '',
    url        TEXT NOT NULL DEFAULT '',
    held_on    TEXT NOT NULL DEFAULT '',
    school     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_PATROL_LOCK = threading.Lock()
_PATROL = {"busy": False, "started_at": "", "done_at": "", "last": None,
           "error": None}
_SCHED = {"thread": None, "stop": None}


def _now_s(now=None):
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def _ensure(con):
    con.executescript(DDL)


def _to_int(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _item_key(it):
    if str(it.get("kind") or "") == "event":
        z = str(it.get("zphid") or "").strip()
        if z:
            return "z:" + z
    url = str(it.get("url") or "").strip()
    return ("u:" + url) if url else ""


def _draft_reminder(it):
    title = str(it.get("title") or "双选会提醒").strip()
    n = _to_int(it.get("roster_count"))
    meta = str(it.get("meta") or "").strip()
    t = "名单已定稿：%s" % title
    if len(t) > 80:
        t = t[:79] + "…"
    line = "本场参会企业名单已定稿"
    if n is not None and n > 0:
        line += "（共 %d 家）" % n
    line += "，匹配结果正在生成，将陆续送达预约同学。"
    body = "\n".join(p for p in (meta, line) if p)[:500]
    return {"title": t, "body": body}


def _task_out(row):
    d = dict(row)
    try:
        payload = json.loads(d.get("payload_json") or "{}")
    except Exception:
        payload = {}
    return {
        "id": d["id"],
        "kind": d["kind"],
        "status": d["status"],
        "title": d["title"],
        "detail": d["detail"],
        "event_ref": d["event_ref"],
        "payload": payload,
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
        "closed_at": d["closed_at"],
    }


def _snapshot_out(row):
    d = dict(row)
    state = d.get("roster_state") or ""
    return {
        "key": d["item_key"],
        "kind": d["kind"],
        "zphid": d["zphid"],
        "title": d["title"],
        "url": d["url"],
        "meta": d["meta"],
        "source": d["source"],
        "date": d["held_date"],
        "roster_state": state,
        "state_label": STATE_LABELS.get(state, ""),
        "final_basis": d["final_basis"],
        "roster_count": d["roster_count"],
        "deadline": d["deadline"],
        "first_seen_at": d["first_seen_at"],
        "last_seen_at": d["last_seen_at"],
        "updated_at": d["updated_at"],
    }


def _meta_get(con):
    return {r["key"]: r["value"]
            for r in con.execute("SELECT key,value FROM fair_ops_meta").fetchall()}


def _meta_set(con, key, value):
    con.execute("INSERT OR REPLACE INTO fair_ops_meta(key,value) VALUES(?,?)",
                (key, str(value)))


def apply_results(got, now=None, baseline=None):
    """把一次检索结果落成快照并生成待办（纯逻辑，不联网，便于单测/重放）。"""
    now = now or datetime.datetime.now()
    now_s = _now_s(now)
    today = now.strftime("%Y-%m-%d")
    items = list(got.get("items") or [])
    errors = [str(e) for e in (got.get("errors") or []) if e]
    created = []
    closed_alerts = 0
    with repository.connect() as con:
        _ensure(con)
        snaps = {r["item_key"]: dict(r)
                 for r in con.execute("SELECT * FROM fair_ops_snapshots").fetchall()}
        if baseline is None:
            baseline = len(snaps) == 0

        def add_task(dedupe_key, kind, title, detail="", event_ref="",
                     payload=None):
            cur = con.execute(
                "INSERT OR IGNORE INTO fair_ops_tasks(dedupe_key,kind,status,"
                "title,detail,event_ref,payload_json,created_at,updated_at)"
                " VALUES(?,?,'open',?,?,?,?,?,?)",
                (dedupe_key, kind, str(title)[:TITLE_MAX], str(detail)[:DETAIL_MAX],
                 str(event_ref)[:80], json.dumps(payload or {}, ensure_ascii=False),
                 now_s, now_s))
            if cur.rowcount:
                created.append(_task_out(con.execute(
                    "SELECT * FROM fair_ops_tasks WHERE id=?",
                    (cur.lastrowid,)).fetchone()))
            return cur.rowcount

        for it in items:
            key = _item_key(it)
            if not key:
                continue
            kind = str(it.get("kind") or "event")
            title = str(it.get("title") or "").strip()
            url = str(it.get("url") or "").strip()
            state = str(it.get("roster_state") or "") if kind == "event" else ""
            n = _to_int(it.get("roster_count")) if kind == "event" else None
            basis = str(it.get("final_basis") or "") if kind == "event" else ""
            deadline = str(it.get("signup_deadline") or "") if kind == "event" else ""
            # 名单完整性防线：只有公告明确给出名单（announcement_list）才算定稿。
            # 报名截止/旧数据声称 final 的，一律降级为 closed（已截止）或 rolling，
            # 不据此创建“名单已定稿”待办，也不覆盖已登记的完整版本。
            if kind == "event" and state == "final" and basis != "announcement_list":
                passed_hint = bool(it.get("deadline_passed")) or basis == "deadline"
                state = "closed" if passed_hint else "rolling"
                basis = ""
            date = str(it.get("date") or "").strip()
            meta = str(it.get("meta") or "").strip()
            source = str(it.get("source") or "").strip()
            future = bool(date) and date >= today
            prev = snaps.get(key)
            prev_state = str(prev.get("roster_state") or "") if prev else ""

            if kind == "event":
                if prev is None:
                    if state == "final" and future:
                        dkey = "roster_final:%s:%s" % (key, deadline or date or today)
                        detail = " · ".join(x for x in (
                            STATE_LABELS["final"], BASIS_LABELS.get(basis, basis),
                            ("名单 %d 家" % n) if n is not None else "名单数未知",
                            ("报名截止 " + deadline) if deadline else "",
                            date, meta) if x)
                        add_task(dkey, "roster_final", "名单已定稿：%s" % title,
                                 detail, key, {
                                     "item_key": key, "zphid": it.get("zphid") or "",
                                     "title": title, "url": url, "date": date,
                                     "meta": meta, "roster_count": n,
                                     "roster_state": state, "final_basis": basis,
                                     "deadline": deadline,
                                     "reminder": _draft_reminder(it),
                                 })
                    elif not baseline and future:
                        add_task("new_event:" + key, "new_event",
                                 "发现新场次：%s" % title,
                                 " · ".join(x for x in (date, meta, source) if x),
                                 key, {
                                     "item_key": key, "zphid": it.get("zphid") or "",
                                     "title": title, "url": url, "date": date,
                                     "meta": meta,
                                 })
                elif prev_state != "final" and state == "final":
                    dkey = "roster_final:%s:%s" % (key, deadline or date or today)
                    detail = " · ".join(x for x in (
                        "%s → %s" % (STATE_LABELS.get(prev_state, prev_state or "此前未知"),
                                     STATE_LABELS["final"]),
                        BASIS_LABELS.get(basis, basis),
                        ("名单 %d 家" % n) if n is not None else "名单数未知",
                        ("报名截止 " + deadline) if deadline else "",
                        date, meta) if x)
                    add_task(dkey, "roster_final", "名单已定稿：%s" % title,
                             detail, key, {
                                 "item_key": key, "zphid": it.get("zphid") or "",
                                 "title": title, "url": url, "date": date,
                                 "meta": meta, "roster_count": n,
                                 "roster_state": state, "final_basis": basis,
                                 "deadline": deadline,
                                 "reminder": _draft_reminder(it),
                             })
            elif prev is None and not baseline and any(w in title for w in FAIR_WORDS):
                add_task("new_notice:" + key, "new_notice", "新公告：%s" % title,
                         " · ".join(x for x in (source, date) if x), "", {
                             "item_key": key, "title": title, "url": url,
                             "date": date, "source": source,
                         })

            vals = (kind, str(it.get("zphid") or ""), title[:200], url,
                    meta[:200], source[:80], date[:20], state[:20], basis[:40],
                    n, deadline[:20],
                    str(it.get("announcement_to") or "")[:20], now_s, now_s)
            if prev:
                con.execute(
                    "UPDATE fair_ops_snapshots SET kind=?,zphid=?,title=?,url=?,"
                    "meta=?,source=?,held_date=?,roster_state=?,final_basis=?,"
                    "roster_count=?,deadline=?,audience=?,last_seen_at=?,"
                    "updated_at=? WHERE item_key=?", vals + (key,))
            else:
                con.execute(
                    "INSERT INTO fair_ops_snapshots(item_key,kind,zphid,title,url,"
                    "meta,source,held_date,roster_state,final_basis,roster_count,"
                    "deadline,audience,first_seen_at,last_seen_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (key,) + vals[:12] + (now_s, now_s, now_s))

        if errors:
            dkey = "source_alert:%s" % today
            title = "公告检索来源异常（%s）" % today
            detail = "；".join(errors)[:DETAIL_MAX]
            payload_json = json.dumps({"errors": errors}, ensure_ascii=False)
            old = con.execute("SELECT * FROM fair_ops_tasks WHERE dedupe_key=?",
                              (dkey,)).fetchone()
            if old:
                if old["status"] == "done":
                    con.execute(
                        "UPDATE fair_ops_tasks SET status='open', title=?,"
                        "detail=?, payload_json=?, closed_at='', updated_at=?"
                        " WHERE id=?",
                        (title, detail, payload_json, now_s, old["id"]))
                else:
                    con.execute(
                        "UPDATE fair_ops_tasks SET detail=?, payload_json=?,"
                        " updated_at=? WHERE id=?",
                        (detail, payload_json, now_s, old["id"]))
                keep_id = old["id"]
            else:
                add_task(dkey, "source_alert", title, detail, "",
                         {"errors": errors})
                keep_id = con.execute(
                    "SELECT id FROM fair_ops_tasks WHERE dedupe_key=?",
                    (dkey,)).fetchone()["id"]
            stale = con.execute(
                "SELECT id FROM fair_ops_tasks WHERE kind='source_alert'"
                " AND status='open' AND id<>?", (keep_id,)).fetchall()
            for r in stale:
                con.execute(
                    "UPDATE fair_ops_tasks SET status='done', closed_at=?,"
                    " updated_at=? WHERE id=?", (now_s, now_s, r["id"]))
                closed_alerts += 1
        else:
            rows = con.execute(
                "SELECT id FROM fair_ops_tasks WHERE kind='source_alert'"
                " AND status='open'").fetchall()
            for r in rows:
                con.execute(
                    "UPDATE fair_ops_tasks SET status='done', closed_at=?,"
                    " updated_at=? WHERE id=?", (now_s, now_s, r["id"]))
                closed_alerts += 1

        _meta_set(con, "last_patrol_at", now_s)
        _meta_set(con, "last_ok", "0" if errors else "1")
        _meta_set(con, "last_errors",
                  json.dumps(errors, ensure_ascii=False))
        _meta_set(con, "last_scanned", _to_int(got.get("scanned")) or 0)
        _meta_set(con, "last_items", len(items))
        _meta_set(con, "baseline", "1" if baseline else "0")
        open_count = con.execute(
            "SELECT COUNT(*) FROM fair_ops_tasks WHERE status='open'"
        ).fetchone()[0]

    return {
        "ok": True,
        "baseline": bool(baseline),
        "scanned": _to_int(got.get("scanned")) or 0,
        "items": len(items),
        "errors": errors,
        "tasks_created": created,
        "alerts_closed": closed_alerts,
        "open_tasks": open_count,
    }


def patrol_now(keyword="", now=None, searcher=None):
    """同步巡检一次；检索异常也落成来源告警，不让失败静默消失。"""
    searcher = searcher or fair_notices.run_search
    now = now or datetime.datetime.now()
    try:
        got = searcher(keyword)
    except Exception as exc:
        traceback.print_exc()
        err = "检索失败：%s: %s" % (type(exc).__name__, str(exc)[:160])
        res = apply_results({"items": [], "scanned": 0, "errors": [err]}, now=now)
        res["ok"] = False
        return res
    return apply_results(got, now=now)


def _patrol_worker(keyword):
    try:
        res = patrol_now(keyword)
        with _PATROL_LOCK:
            _PATROL["last"] = res
            _PATROL["error"] = (
                None if res.get("ok")
                else "；".join(res.get("errors") or [])[:160])
            _PATROL["done_at"] = _now_s()
    except Exception as exc:
        traceback.print_exc()
        with _PATROL_LOCK:
            _PATROL["error"] = "%s: %s" % (type(exc).__name__, str(exc)[:160])
    finally:
        with _PATROL_LOCK:
            _PATROL["busy"] = False


def trigger_patrol(keyword=""):
    kw = str(keyword or "").strip()[:40]
    with _PATROL_LOCK:
        if _PATROL["busy"]:
            return False
        _PATROL.update({"busy": True, "started_at": _now_s(),
                        "done_at": "", "error": None})
    threading.Thread(target=_patrol_worker, args=(kw,), daemon=True).start()
    return True


def patrol_status():
    with _PATROL_LOCK:
        return dict(_PATROL)


def start_scheduler(interval_sec, initial_delay=60):
    """服务内定时巡检线程（daemon）；interval_sec<=0 关闭。"""
    interval_sec = int(interval_sec or 0)
    if interval_sec <= 0:
        return None
    with _PATROL_LOCK:
        old = _SCHED.get("thread")
        if old is not None and old.is_alive():
            return old
        stop = threading.Event()
        _SCHED["stop"] = stop

    def loop():
        if stop.wait(max(0.0, float(initial_delay or 0))):
            return
        while not stop.is_set():
            try:
                if fair_notices.status().get("busy"):
                    print("[fair_ops] 公告检索正忙，跳过本轮巡检")
                else:
                    res = patrol_now("")
                    print("[fair_ops] 自动巡检：扫描 %d 条，新增待办 %d 条%s"
                          % (res.get("scanned") or 0,
                             len(res.get("tasks_created") or []),
                             ("，来源异常：%s" % res["errors"][0])
                             if res.get("errors") else ""))
            except Exception as exc:
                traceback.print_exc()
                print("[fair_ops] 自动巡检异常：%s" % exc)
            if stop.wait(interval_sec):
                break

    t = threading.Thread(target=loop, name="fair-ops-patrol", daemon=True)
    _SCHED["thread"] = t
    t.start()
    return t


def list_tasks(status="open", limit=50):
    status = str(status or "open").strip().lower()
    if status not in ("open", "done", "dismissed", "all"):
        status = "open"
    try:
        limit = max(1, min(200, int(limit or 50)))
    except (TypeError, ValueError):
        limit = 50
    with repository.connect() as con:
        _ensure(con)
        if status == "all":
            rows = con.execute(
                "SELECT * FROM fair_ops_tasks ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
            rows = list(reversed(rows))
        else:
            rows = con.execute(
                "SELECT * FROM fair_ops_tasks WHERE status=? ORDER BY id ASC LIMIT ?",
                (status, limit)).fetchall()
    return [_task_out(r) for r in rows]


def get_task(task_id):
    try:
        tid = int(task_id or 0)
    except (TypeError, ValueError):
        tid = 0
    if tid <= 0:
        return None
    with repository.connect() as con:
        _ensure(con)
        r = con.execute("SELECT * FROM fair_ops_tasks WHERE id=?",
                        (tid,)).fetchone()
    return _task_out(r) if r else None


def close_task(task_id, status="done"):
    status = str(status or "done").strip().lower()
    if status not in ("done", "dismissed"):
        raise ValueError("状态不合法（只接受 done / dismissed）。")
    try:
        tid = int(task_id or 0)
    except (TypeError, ValueError):
        tid = 0
    if tid <= 0:
        return None
    now_s = _now_s()
    with repository.connect() as con:
        _ensure(con)
        row = con.execute("SELECT * FROM fair_ops_tasks WHERE id=?",
                          (tid,)).fetchone()
        if not row:
            return None
        if row["status"] != "open":
            return {"task": _task_out(row), "changed": False}
        con.execute(
            "UPDATE fair_ops_tasks SET status=?, closed_at=?, updated_at=?"
            " WHERE id=? AND status='open'", (status, now_s, now_s, tid))
        row = con.execute("SELECT * FROM fair_ops_tasks WHERE id=?",
                          (tid,)).fetchone()
        return {"task": _task_out(row), "changed": True}


def send_task_reminder(task_id, event_id, created_by="", created_by_name=""):
    """把待办里的提醒草稿发到指定场次，并把待办标为完成。"""
    eid = str(event_id or "").strip()
    if not eid:
        raise ValueError("请选择场次。")
    if not auth_srv.event_exists(eid):
        raise ValueError("场次不存在。")
    task = get_task(task_id)
    if task is None:
        raise LookupError("待办不存在。")
    if task["status"] != "open":
        raise ValueError("待办已处理。")
    draft = (task.get("payload") or {}).get("reminder") or {}
    title = str(draft.get("title") or "").strip()
    body = str(draft.get("body") or "").strip()
    if not title:
        raise ValueError("这条待办没有可发送的提醒草稿。")
    item = message_store.create_message(
        eid, title, body, created_by=str(created_by or ""),
        created_by_name=str(created_by_name or ""))
    try:
        reservation_store.notify_reminder(
            eid, title, body, message_id=item["id"])
    except Exception:                              # noqa: BLE001
        traceback.print_exc()
    close_task(task["id"], "done")
    return item


def _reservation_reminder_draft(task, payload):
    title = _event_title(task, payload) or "双选会"
    t = "预约提醒：%s" % title
    if len(t) > 80:
        t = t[:79] + "…"
    meta = str(payload.get("meta") or "").strip()
    date = str(payload.get("date") or "").strip()
    school = _guess_school(title, meta)
    info = meta or " · ".join(x for x in (date, school) if x)
    line = ("企业名单尚未公布，点击「预约提醒」预约本场；"
            "名单更新并生成匹配结果后会第一时间通知你。")
    return {"title": t, "body": "\n".join(p for p in (info, line) if p)[:500]}


def send_reservation_reminder(task_id, created_by="", created_by_name="",
                              now=None):
    """把新场次待办自动登记为正式场次，并发送「预约提醒」给订阅学生。"""
    task = get_task(task_id)
    if task is None:
        raise LookupError("待办不存在。")
    if task["kind"] not in ("new_event", "roster_final"):
        raise ValueError("这条待办不是场次类待办，不能发送预约提醒。")
    if task["status"] != "open":
        raise ValueError("待办已处理。")
    payload = dict(task.get("payload") or {})
    eid = str(payload.get("event_id") or "").strip()
    created = False
    if not eid or not auth_srv.event_exists(eid):
        reg = register_event(task["id"], now=now, notify=False)
        eid = reg["event_id"]
        created = bool(reg.get("created"))
        payload = dict(reg.get("link") or {})
        payload = dict((get_task(task["id"]) or {}).get("payload") or {})
    draft = _reservation_reminder_draft(task, payload)
    item = message_store.create_message(
        eid, draft["title"], draft["body"],
        created_by=str(created_by or ""),
        created_by_name=str(created_by_name or ""))
    out = reservation_store.notify_reminder(
        eid, draft["title"], draft["body"],
        message_id=item["id"], now=now, audience="new_event")
    cur_task = get_task(task["id"])
    if cur_task and cur_task.get("status") == "open":
        close_task(task["id"], "done")
    return {"item": item, "event_id": eid, "event_created": created,
            "notified": out["notified"], "recipients": out["recipients"],
            "task": get_task(task["id"])}


def send_test_reservation_reminder(event_id, created_by="",
                                   created_by_name="", now=None):
    """固定测试场次可重复发送预约提醒：不关联待办，不限制发送次数。"""
    eid = str(event_id or "").strip()
    if not reservation_store.is_reserve_test_event(eid):
        raise ValueError("仅固定测试场次支持重复发送预约提醒。")
    ev = auth_srv.get_event(eid)
    if not ev:
        raise ValueError("场次不存在。")
    name = str(ev.get("name") or "双选会").strip() or "双选会"
    title = "预约提醒：%s" % name
    if len(title) > 80:
        title = title[:79] + "…"
    body = ("本场为固定测试场次，参会企业名单已就绪。"
            "点击「预约提醒」预约本场；预约后由企业端发送匹配结果。")
    item = message_store.create_message(
        eid, title, body, created_by=str(created_by or ""),
        created_by_name=str(created_by_name or ""))
    out = reservation_store.notify_reminder(
        eid, title, body, message_id=item["id"], now=now, audience="new_event")
    return {"item": item, "event_id": eid, "notified": out["notified"],
            "recipients": out["recipients"], "audience": out["audience"]}


def _link_out(row):
    return {
        "event_id": row["event_id"], "item_key": row["item_key"],
        "zphid": row["zphid"], "title": row["title"], "url": row["url"],
        "held_on": row["held_on"], "school": row["school"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def _link_for_event(con, event_id):
    row = con.execute("SELECT * FROM fair_event_links WHERE event_id=?",
                      (str(event_id or "").strip(),)).fetchone()
    return dict(row) if row else None


def _guess_school(title, meta=""):
    blob = "%s %s" % (title or "", meta or "")
    for name in sorted(fair_notices.NANJING_SCHOOLS, key=len, reverse=True):
        if name in blob:
            return name
    for part in str(meta or "").split("·"):
        part = part.strip()
        if 2 <= len(part) <= 20 and ("大学" in part or "学院" in part):
            return part
    return ""


def _event_title(task, payload):
    title = str(payload.get("title") or "").strip()
    if not title:
        raw = str(task.get("title") or "").strip()
        for prefix in ("发现新场次：", "名单已定稿："):
            if raw.startswith(prefix):
                raw = raw[len(prefix):].strip()
                break
        title = raw
    return title


def _attach_event(con, item_key, event_id, event_name, now_s, close_new_event=False):
    """把已登记场次写回同一来源的未关闭待办；返回改动条数。"""
    key = str(item_key or "").strip()
    changed = 0
    rows = con.execute(
        "SELECT * FROM fair_ops_tasks WHERE status='open'"
        " AND kind IN ('roster_final','new_event')").fetchall()
    for r in rows:
        try:
            payload = json.loads(r["payload_json"] or "{}")
        except Exception:
            payload = {}
        pkey = str(payload.get("item_key") or r["event_ref"] or "").strip()
        if pkey != key:
            continue
        do_close = close_new_event and r["kind"] == "new_event"
        if (payload.get("event_id") == event_id and not do_close):
            continue
        payload["event_id"] = event_id
        payload["event_name"] = str(event_name or "")[:120]
        cur = con.execute(
            "UPDATE fair_ops_tasks SET payload_json=?, updated_at=?,"
            " status=CASE WHEN ? THEN 'done' ELSE status END,"
            " closed_at=CASE WHEN ? THEN ? ELSE closed_at END WHERE id=?",
            (json.dumps(payload, ensure_ascii=False), now_s,
             bool(do_close), bool(do_close), now_s, r["id"]))
        changed += int(bool(cur.rowcount))
    return changed


def register_event(task_id, now=None, notify=True):
    """把场次类待办（roster_final / new_event）一键登记为正式场次；按来源幂等。"""
    task = get_task(task_id)
    if task is None:
        raise LookupError("待办不存在。")
    if task["kind"] not in ("roster_final", "new_event"):
        raise ValueError("只有场次类待办可以登记为场次。")
    payload = dict(task.get("payload") or {})
    zphid = str(payload.get("zphid") or "").strip()
    item_key = str(payload.get("item_key") or task.get("event_ref") or "").strip()
    if not item_key and zphid:
        item_key = "z:" + zphid
    if not zphid and item_key.startswith("z:"):
        zphid = item_key[2:]
    if not item_key:
        raise ValueError("这条待办没有可关联的场次来源，无法登记。")
    now_s = _now_s(now)
    close_new = task["kind"] == "new_event" and task["status"] == "open"

    existing = None
    with repository.connect() as con:
        _ensure(con)
        link = con.execute(
            "SELECT * FROM fair_event_links WHERE item_key=?",
            (item_key,)).fetchone()
        if link is None and zphid:
            link = con.execute(
                "SELECT * FROM fair_event_links WHERE zphid=?"
                " ORDER BY created_at ASC LIMIT 1", (zphid,)).fetchone()
        if link is not None:
            if auth_srv.event_exists(link["event_id"]):
                existing = link
            else:
                con.execute("DELETE FROM fair_event_links WHERE event_id=?",
                            (link["event_id"],))
        if existing is not None:
            changed = _attach_event(con, item_key, existing["event_id"],
                                    existing["title"], now_s,
                                    close_new_event=close_new)
            link_out = _link_out(existing)
            eid = existing["event_id"]
    if existing is not None:
        return {"event_id": eid, "created": False, "changed": bool(changed),
                "task": get_task(task["id"]), "link": link_out,
                "notify": None, "notify_error": None}

    if task["status"] != "open":
        raise ValueError("待办已处理。")
    title = _event_title(task, payload) or "双选会"
    meta = str(payload.get("meta") or "").strip()
    school = _guess_school(title, meta)
    held_on = str(payload.get("date") or "").strip()
    eid = auth_srv.add_event(title[:120], school=school[:80],
                             held_on=held_on[:40])
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "INSERT INTO fair_event_links(event_id,item_key,zphid,title,url,"
            "held_on,school,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (eid, item_key, zphid[:80], title[:120],
             str(payload.get("url") or "")[:300], held_on[:40], school[:80],
             now_s, now_s))
        link = con.execute(
            "SELECT * FROM fair_event_links WHERE event_id=?", (eid,)).fetchone()
        link_out = _link_out(link)
        _attach_event(con, item_key, eid, title, now_s,
                      close_new_event=close_new)
    notify_out = None
    notify_error = None
    if not notify:
        return {"event_id": eid, "created": True, "changed": True,
                "task": get_task(task["id"]), "link": link_out,
                "notify": None, "notify_error": None}
    try:
        notify_out = reservation_store.notify_new_event(
            eid, event_name=title, school=school, held_on=held_on, now=now)
    except Exception as exc:                       # noqa: BLE001
        notify_error = "%s: %s" % (type(exc).__name__, exc)
        traceback.print_exc()
    return {"event_id": eid, "created": True, "changed": True,
            "task": get_task(task["id"]), "link": link_out,
            "notify": notify_out, "notify_error": notify_error}


def close_roster_tasks(event_id, count=0, now=None):
    """导入名单成功后自动关闭关联的 roster_final / new_event 待办；返回关闭的 id。"""
    eid = str(event_id or "").strip()
    if not eid:
        return []
    now_s = _now_s(now)
    closed = []
    with repository.connect() as con:
        _ensure(con)
        link = _link_for_event(con, eid)
        keys = set()
        if link and link.get("item_key"):
            keys.add(link["item_key"])
        rows = con.execute(
            "SELECT * FROM fair_ops_tasks WHERE status='open'"
            " AND kind IN ('roster_final','new_event')").fetchall()
        for r in rows:
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                payload = {}
            pkey = str(payload.get("item_key") or r["event_ref"] or "").strip()
            matched = bool(pkey and pkey in keys) \
                or str(payload.get("event_id") or "").strip() == eid
            if not matched:
                continue
            payload["event_id"] = eid
            payload["imported_at"] = now_s
            payload["imported_count"] = int(count or 0)
            cur = con.execute(
                "UPDATE fair_ops_tasks SET status='done', closed_at=?,"
                " updated_at=?, payload_json=? WHERE id=? AND status='open'",
                (now_s, now_s, json.dumps(payload, ensure_ascii=False),
                 r["id"]))
            if cur.rowcount:
                closed.append(r["id"])
    return closed


def fetch_source_roster_rows(zphid, max_pages=10, fetcher=None, fetched_at=None):
    """从 91job 拉取该场次名单的结构化原文；返回 (rows, meta)，只读。

    保留能取得的字段：企业名 dwmc、展位 zwh、人数 zprs、展位数 zws、岗位原文
    zwxx；投递方式接口未提供时留空，不臆造。meta 记录页数/截断/声明合计/重复，
    缺页或与声明合计不符都不算完整名单。
    """
    zid = str(zphid or "").strip()
    if not zid:
        raise ValueError("缺少 91job 来源编号（zphid），无法自动拉取名单。")
    fetcher = fetcher or fair_notices._http
    try:
        max_pages = max(1, min(30, int(max_pages or 10)))
    except (TypeError, ValueError):
        max_pages = 10
    referer = fair_notices.JOB91 + "/recruitment/meetingList"
    rows = []
    names = []
    seen = set()
    pages = 1
    done_pages = 0
    reported_total = None
    raw_records = 0
    for page in range(1, max_pages + 1):
        got = fetcher(fair_notices.JOB91_ROSTER,
                      payload={"current": page, "size": 200, "zphid": zid},
                      referer=referer, timeout=15)
        if not isinstance(got, dict):
            raise ValueError("来源名单返回格式异常。")
        if got.get("success") is False:
            raise ValueError("来源名单接口报错：%s"
                             % str(got.get("message") or got.get("error") or "")[:120])
        result = got.get("result") or {}
        recs = result.get("records") or []
        if page == 1:
            pages = max(1, _to_int(result.get("pages")) or 1)
            tot = result.get("total")
            reported_total = _to_int(tot) if tot not in (None, "") else None
        done_pages = page
        for rec in recs:
            if not isinstance(rec, dict):
                continue
            name = str(rec.get("dwmc") or rec.get("name") or "").strip()
            if not name:
                continue
            raw_records += 1
            head = _to_int(rec.get("zprs"))
            rows.append({
                "name": name,
                "booth": str(rec.get("zwh") or "").strip(),
                "headcount": head,
                "zws": rec.get("zws"),
                "positions": "" if rec.get("zwxx") is None else str(rec.get("zwxx") or ""),
                "application": str(rec.get("application") or rec.get("tdfs")
                                   or rec.get("apply_way") or "").strip(),
                "source_row": raw_records,
                "source": "江苏91job",
            })
            if name not in seen:
                seen.add(name)
                names.append(name)
        if not recs or page >= pages:
            break
    if not names:
        raise ValueError("来源名单为空（91job 暂未公布该场企业名单）。")
    counts = {}
    for r in rows:
        counts[r["name"]] = counts.get(r["name"], 0) + 1
    duplicates = [{"name": n, "rows": c} for n, c in counts.items() if c > 1]
    truncated = pages > done_pages
    total_mismatch = (reported_total is not None
                      and int(reported_total) != raw_records)
    complete = (not truncated) and (not total_mismatch) and bool(names)
    return rows, {
        "pages": pages,
        "done_pages": done_pages,
        "truncated": truncated,
        "reported_total": reported_total,
        "raw_records": raw_records,
        "unique_companies": len(names),
        "duplicates": duplicates,
        "duplicate_count": sum(d["rows"] - 1 for d in duplicates),
        "total_mismatch": total_mismatch,
        "complete": complete,
        "fetched_at": str(fetched_at or time.strftime("%Y-%m-%d %H:%M:%S")),
        "source_url": (fair_notices.JOB91 + "/recruitment/meetingDetail?xxdm=00000&zphid="
                       + urllib.parse.quote(zid)),
    }


def fetch_source_roster_names(zphid, max_pages=10, fetcher=None):
    """兼容旧接口：企业名列表（按出现顺序去重）+ 页数/截断元信息；只读。"""
    rows, meta = fetch_source_roster_rows(zphid, max_pages=max_pages, fetcher=fetcher)
    names = []
    seen = set()
    for r in rows:
        nm = r["name"]
        if nm not in seen:
            seen.add(nm)
            names.append(nm)
    return names, {
        "pages": meta["pages"],
        "done_pages": meta["done_pages"],
        "truncated": meta["truncated"],
        "reported_total": meta["reported_total"],
        "raw_records": meta["raw_records"],
        "complete": meta["complete"],
    }


def prefill_roster(task_id="", event_id="", fetcher=None):
    """拉取来源名单并与本场现有名单做差异对比（只读，不写库）。"""
    tid = str(task_id or "").strip()
    task = None
    payload = {}
    zphid = ""
    item_key = ""
    if tid:
        task = get_task(tid)
        if task is None:
            raise LookupError("待办不存在。")
        payload = dict(task.get("payload") or {})
        zphid = str(payload.get("zphid") or "").strip()
        item_key = str(payload.get("item_key") or task.get("event_ref") or "").strip()
        if not zphid and item_key.startswith("z:"):
            zphid = item_key[2:]
    eid = str(event_id or payload.get("event_id") or "").strip()
    if not tid and eid:
        # 学生预约里按场次直接拉来源名单：即使登记待办已关闭，仍可从场次来源关联取到 zphid。
        with repository.connect() as con:
            _ensure(con)
            link = _link_for_event(con, eid)
        if link:
            zphid = str(link.get("zphid") or "").strip()
            item_key = str(link.get("item_key") or "").strip()
    if not eid and item_key:
        with repository.connect() as con:
            _ensure(con)
            for r in con.execute(
                    "SELECT * FROM fair_event_links WHERE item_key=? OR zphid=?",
                    (item_key, zphid)).fetchall():
                if auth_srv.event_exists(r["event_id"]):
                    eid = r["event_id"]
                    break
    if not eid:
        raise ValueError("请先登记为场次（或指定目标场次），再预填来源名单。")
    ev = auth_srv.get_event(eid)
    if ev is None:
        raise ValueError("场次不存在。")
    if not zphid:
        if tid:
            raise ValueError("这条待办没有 91job 来源编号（zphid），无法自动拉取名单，请手动导入。")
        raise ValueError("该场次没有关联 91job 来源编号（zphid），无法自动拉取名单，请手动导入。")
    names, meta = fetch_source_roster_names(zphid, fetcher=fetcher)
    existing = roster_store.get_names(eid)
    have = set(existing)
    src = set(names)
    added = [n for n in names if n not in have]
    removed = [n for n in existing if n not in src]
    source_url = fair_notices.JOB91 + "/recruitment/meetingDetail?xxdm=00000&zphid=" \
        + urllib.parse.quote(zphid)
    return {
        "ok": True,
        "task_id": task["id"] if task else None,
        "event_id": eid,
        "event_name": str(ev.get("name") or ""),
        "zphid": zphid,
        "source": "江苏91job",
        "source_url": source_url,
        "names": names,
        "count": len(names),
        "existing_count": len(existing),
        "added": added,
        "removed": removed,
        "kept": len(names) - len(added),
        "same": (not added and not removed),
        "pages": meta.get("pages"),
        "truncated": bool(meta.get("truncated")),
    }


def get_overview(limit=50):
    try:
        limit = max(1, min(200, int(limit or 50)))
    except (TypeError, ValueError):
        limit = 50
    with repository.connect() as con:
        _ensure(con)
        meta = _meta_get(con)
        tasks = [_task_out(r) for r in con.execute(
            "SELECT * FROM fair_ops_tasks WHERE status='open'"
            " ORDER BY id ASC LIMIT ?", (limit,)).fetchall()]
        open_count = con.execute(
            "SELECT COUNT(*) FROM fair_ops_tasks WHERE status='open'"
        ).fetchone()[0]
        snaps = [_snapshot_out(r) for r in con.execute(
            "SELECT * FROM fair_ops_snapshots WHERE kind='event'"
            " ORDER BY held_date ASC, title ASC").fetchall()]
        links = [_link_out(r) for r in con.execute(
            "SELECT * FROM fair_event_links ORDER BY created_at ASC").fetchall()]
    try:
        last_errors = json.loads(meta.get("last_errors") or "[]")
    except Exception:
        last_errors = []
    health = {
        "last_patrol_at": meta.get("last_patrol_at") or "",
        "last_ok": meta.get("last_ok") == "1",
        "last_errors": last_errors,
        "last_scanned": _to_int(meta.get("last_scanned")) or 0,
        "last_items": _to_int(meta.get("last_items")) or 0,
        "baseline": meta.get("baseline") == "1",
        "has_patrol": bool(meta.get("last_patrol_at")),
    }
    return {
        "ok": True,
        "health": health,
        "tasks": tasks,
        "events": snaps,
        "links": links,
        "reservation_counts": reservation_store.counts_by_event(),
        "open_count": open_count,
        "patrol": patrol_status(),
    }


def event_catalog(events=None, today=None):
    """学生端场次目录：只读汇总本地名单与巡检快照，给出状态与主按钮动作。"""
    evs = list(events if events is not None else auth_srv.list_events())
    today_s = str(today or datetime.date.today().strftime("%Y-%m-%d"))
    with repository.connect() as con:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        counts = {}
        if "fair_roster" in tables:
            for r in con.execute(
                    "SELECT fair_id, COUNT(*) AS n FROM fair_roster GROUP BY fair_id"):
                counts[str(r["fair_id"])] = int(r["n"] or 0)
        snaps = {}
        if "fair_ops_snapshots" in tables:
            for r in con.execute(
                    "SELECT item_key,roster_state FROM fair_ops_snapshots"):
                snaps[str(r["item_key"])] = str(r["roster_state"] or "")
        links = {}
        if "fair_event_links" in tables:
            for r in con.execute(
                    "SELECT event_id,item_key FROM fair_event_links"):
                links[str(r["event_id"])] = str(r["item_key"] or "")
    out = []
    for ev in evs:
        eid = str(ev.get("event_id") or "").strip()
        if not eid:
            continue
        count = counts.get(eid, 0)
        item_key = links.get(eid, "")
        raw_state = snaps.get(item_key, "") if item_key else ""
        held_on = str(ev.get("held_on") or "").strip()
        if count > 0:
            state, label, action = "ready", "有名单", "match"
        else:
            action = "reserve"
            if raw_state == "final":
                state, label = "final", "名单已定稿，待发布"
            elif raw_state == "closed":
                state, label = "closed", "报名已截止"
            elif raw_state == "rolling":
                state, label = "rolling", "名单更新中"
            elif raw_state == "empty":
                state, label = "empty", "未开始 · 名单待公布"
            elif held_on and held_on >= today_s:
                state, label = "upcoming", "未开始 · 名单更新中"
            elif held_on:
                state, label = "pending", "名单待公布"
            else:
                state, label = "rolling", "名单更新中"
        out.append({
            "event_id": eid,
            "name": str(ev.get("name") or ""),
            "school": str(ev.get("school") or ""),
            "held_on": held_on,
            "status": str(ev.get("status") or ""),
            "roster_count": count,
            "has_roster": count > 0,
            "roster_state": state,
            "state_label": label,
            "action": action,
            "action_label": "匹配" if action == "match" else "预约",
        })
    return out


def format_report(overview=None):
    ov = overview or get_overview()
    h = ov["health"]
    lines = []
    if not h["has_patrol"]:
        lines.append("尚未巡检过（运行 `fair_ops.py patrol` 或等后台定时任务）。")
    else:
        if h["last_ok"]:
            lines.append("最近巡检：%s · 正常（扫描 %d 条 / 保留 %d 条）"
                         % (h["last_patrol_at"], h["last_scanned"], h["last_items"]))
        else:
            lines.append("最近巡检：%s · 来源异常：%s"
                         % (h["last_patrol_at"], "；".join(h["last_errors"]) or "未知"))
    lines.append("待办（%d）：" % ov["open_count"])
    if not ov["tasks"]:
        lines.append("  无")
    for t in ov["tasks"]:
        lines.append("  #%d [%s] %s" % (t["id"], t["kind"], t["title"]))
        if t["detail"]:
            lines.append("      %s" % t["detail"])
    if ov["events"]:
        lines.append("场次状态（%d）：" % len(ov["events"]))
        for e in ov["events"]:
            cnt = ("%d 家" % e["roster_count"]) if e["roster_count"] is not None else "未知"
            lines.append("  [%s] %s · %s（%s）"
                         % (e["roster_state"] or "-", e["date"] or "-",
                            e["title"], cnt))
    p = ov.get("patrol") or {}
    if p.get("busy"):
        lines.append("（后台巡检进行中…）")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="维护者运营自动化：巡检并按变化生成待办")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("patrol", help="立即巡检一次公告/名单状态")
    p.add_argument("keyword", nargs="?", default="")
    p = sub.add_parser("list", help="查看健康状态与待办")
    p.add_argument("--all", action="store_true", help="含已处理待办")
    sub.add_parser("report", help="同 list")
    p = sub.add_parser("done")
    p.add_argument("id", type=int)
    p = sub.add_parser("dismiss")
    p.add_argument("id", type=int)
    p = sub.add_parser("remind", help="把待办提醒草稿发到指定场次")
    p.add_argument("event_id")
    p.add_argument("id", type=int)
    a = ap.parse_args(argv)

    if a.cmd == "patrol":
        res = patrol_now(a.keyword or "")
        print("巡检完成：扫描 %d 条 / 保留 %d 条 / 新增待办 %d 条%s"
              % (res.get("scanned") or 0, res.get("items") or 0,
                 len(res.get("tasks_created") or []),
                 " / 首轮建基线" if res.get("baseline") else ""))
        for t in res.get("tasks_created") or []:
            print("  + #%d [%s] %s" % (t["id"], t["kind"], t["title"]))
            if t["detail"]:
                print("      %s" % t["detail"])
        for e in res.get("errors") or []:
            print("[来源异常] " + e, file=sys.stderr)
        return 2 if (res.get("errors") or not res.get("ok")) else 0
    if a.cmd in ("done", "dismiss"):
        out = close_task(a.id, "done" if a.cmd == "done" else "dismissed")
        if out is None:
            print("待办不存在：#%d" % a.id, file=sys.stderr)
            return 1
        t = out["task"]
        print("%s #%d [%s] %s" % ("已完成" if out["changed"] else "此前已处理",
                                  t["id"], t["kind"], t["title"]))
        return 0
    if a.cmd == "remind":
        try:
            item = send_task_reminder(a.id, a.event_id)
        except (ValueError, LookupError) as exc:
            print("发送失败：%s" % exc, file=sys.stderr)
            return 1
        print("已发送提醒 #%d 到 %s：%s" % (item["id"], item["event_id"], item["title"]))
        return 0
    if a.cmd in (None, "list", "report"):
        ov = get_overview()
        print(format_report(ov))
        if a.cmd == "list" and getattr(a, "all", False):
            print("已处理（最近）：")
            for t in list_tasks("all", 20):
                if t["status"] != "open":
                    print("  #%d [%s/%s] %s" % (t["id"], t["kind"], t["status"], t["title"]))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
