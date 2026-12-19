# -*- coding: utf-8 -*-
"""企业端名单审批 → 企业资料补全 → 预约学生匹配 的后台流水线。

设计边界：
  · 巡检只发现变化；来源完整名单只在公告明确给出名单时才可用。来源内容先
    生成绑定 (event_id, zphid, 当前名单版本, 内容摘要) 的草稿，相同输入不重
    复创建审核；审批时重新拉取来源并复核页数/合计/重复/增删，任何变化都让
    旧草稿失效，待核对期间保留上一个可用名单。
  · 审批通过后由服务端后台线程按场次串行、跨场限并发地跑：企业档案补全只补
    背景（复用 portal.api_lookup，零岗企业显示资料不足，不算补全成功），匹配
    逐人复用 fair_server 既有生成与产物核对（_inspect_user_result），未产出
    ready/zero_hit 一律不算成功。
  · 任务表与逐人表记录场次版本、阶段、进度、重试与错误；重复点击返回同一
    任务，重启可续跑，旧版本任务/回包不能覆盖新版本。
  · 全部数据库访问只走 repository.connect()，不新增裸 sqlite3.connect。
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
import time
import traceback

import auth_srv
import fair_ops
import repository
import reservation_store
import roster_store

DDL = """
CREATE TABLE IF NOT EXISTS fair_roster_drafts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key          TEXT NOT NULL UNIQUE,
    event_id            TEXT NOT NULL,
    zphid               TEXT NOT NULL DEFAULT '',
    source_key          TEXT NOT NULL DEFAULT '',
    content_fp          TEXT NOT NULL DEFAULT '',
    roster_fp_before    TEXT NOT NULL DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'pending',
    names_json          TEXT NOT NULL DEFAULT '[]',
    rows_json           TEXT NOT NULL DEFAULT '[]',
    meta_json           TEXT NOT NULL DEFAULT '{}',
    notes_json          TEXT NOT NULL DEFAULT '{}',
    source_meta_json    TEXT NOT NULL DEFAULT '{}',
    preview_json        TEXT NOT NULL DEFAULT '{}',
    errors_json         TEXT NOT NULL DEFAULT '[]',
    warnings_json       TEXT NOT NULL DEFAULT '[]',
    blockers_json       TEXT NOT NULL DEFAULT '[]',
    confirm_json        TEXT NOT NULL DEFAULT '[]',
    task_id             INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    reviewed_at         TEXT NOT NULL DEFAULT '',
    reviewed_by         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_rdraft_event ON fair_roster_drafts(event_id,status);

CREATE TABLE IF NOT EXISTS fair_pipeline_tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key      TEXT NOT NULL UNIQUE,
    event_id        TEXT NOT NULL,
    event_version   TEXT NOT NULL DEFAULT '',
    draft_id        INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'queued',
    stage           TEXT NOT NULL DEFAULT 'queued',
    progress_json   TEXT NOT NULL DEFAULT '{}',
    stats_json      TEXT NOT NULL DEFAULT '{}',
    error           TEXT NOT NULL DEFAULT '',
    retry_count     INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    started_at      TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL,
    finished_at     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ptask_event ON fair_pipeline_tasks(event_id,id);

CREATE TABLE IF NOT EXISTS fair_pipeline_users (
    task_id         INTEGER NOT NULL,
    event_id        TEXT NOT NULL,
    event_version   TEXT NOT NULL DEFAULT '',
    user_id         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    error           TEXT NOT NULL DEFAULT '',
    error_kind      TEXT NOT NULL DEFAULT '',
    result_fp       TEXT NOT NULL DEFAULT '',
    result_status   TEXT NOT NULL DEFAULT '',
    retry_count     INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (task_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_puser_event ON fair_pipeline_users(event_id,user_id);
"""


class PipelineError(ValueError):
    def __init__(self, message, code="pipeline_error", extra=None):
        super().__init__(message)
        self.code = code
        self.extra = dict(extra or {})


class Conflict(PipelineError):
    pass


class ConfirmRequired(PipelineError):
    pass


_APPROVE_LOCK = threading.RLock()
_DB_WRITE_LOCK = threading.RLock()
_LOCK_MAP_GUARD = threading.Lock()
_EVENT_LOCKS = {}
_QUEUE = queue.Queue()
_WORKERS = []
_WORKERS_LOCK = threading.Lock()
_WAKE = threading.Event()


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _loads(raw, default):
    try:
        val = json.loads(raw) if raw else default
        return val if isinstance(val, type(default)) else default
    except Exception:
        return default


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def _ensure(con):
    con.executescript(DDL)


def _clean(s):
    return str(s or "").strip()


def _event_lock(event_id):
    with _LOCK_MAP_GUARD:
        lock = _EVENT_LOCKS.get(event_id)
        if lock is None:
            lock = threading.Lock()
            _EVENT_LOCKS[event_id] = lock
        return lock


# ---------------------------------------------------------------- 指纹/版本
def roster_version(event_id):
    """当前场次名单版本：名单顺序 + 岗位内容 + 元数据 + 备注。"""
    eid = _clean(event_id)
    if not eid:
        return ""
    try:
        names = roster_store.get_names(eid)
        notes = roster_store.get_notes(eid)
        pos_fp = roster_store.positions_fp(eid)
        m_fp = roster_store.meta_fp(eid)
    except Exception:
        names, notes, pos_fp, m_fp = [], {}, "", ""
    blob = {
        "event_id": eid,
        "names": names,
        "notes": sorted((notes or {}).items()),
        "positions_fp": pos_fp,
        "meta_fp": m_fp,
    }
    return "rv-" + hashlib.blake2b(_dumps(blob).encode("utf-8"),
                                   digest_size=12).hexdigest()


def _content_fp(rows):
    """来源内容摘要：只看来源结构化字段（不含抓取时间）。"""
    norm = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        norm.append({
            "name": _clean(r.get("name")),
            "booth": _clean(r.get("booth")),
            "headcount": r.get("headcount"),
            "zws": r.get("zws"),
            "positions": "" if r.get("positions") is None else str(r.get("positions")),
            "application": _clean(r.get("application")),
            "source_row": r.get("source_row"),
        })
    return "cf-" + hashlib.blake2b(_dumps(norm).encode("utf-8"),
                                   digest_size=12).hexdigest()


def _source_record(event_id, zphid, meta):
    return {
        "event_id": event_id,
        "fair_id": event_id,
        "zphid": zphid,
        "origin": "event_jobs",
        "source": "江苏91job",
        "source_url": meta.get("source_url") or "",
        "fetched_at": meta.get("fetched_at") or _now(),
    }


# ---------------------------------------------------------------- 来源解析
def resolve_source(event_id="", task_id="", zphid=""):
    """来源编号必须与已登记场次通过 fair_event_links 明确绑定，不猜名称。"""
    tid = _clean(task_id)
    eid = _clean(event_id)
    zid = _clean(zphid)
    task = None
    item_key = ""
    if tid:
        task = fair_ops.get_task(tid)
        if task is None:
            raise LookupError("待办不存在。")
        payload = dict(task.get("payload") or {})
        zid = zid or _clean(payload.get("zphid"))
        item_key = _clean(payload.get("item_key") or task.get("event_ref"))
        if not zid and item_key.startswith("z:"):
            zid = item_key[2:]
        task_eid = _clean(payload.get("event_id"))
        if not eid and task_eid:
            eid = task_eid
        if not eid:
            with repository.connect() as con:
                fair_ops._ensure(con)
                rows = con.execute(
                    "SELECT event_id FROM fair_event_links"
                    " WHERE item_key=? OR (zphid<>'' AND zphid=?)",
                    (item_key, zid)).fetchall()
                ids = [r["event_id"] for r in rows
                       if auth_srv.event_exists(r["event_id"])]
            if len(set(ids)) == 1:
                eid = ids[0]
            elif len(set(ids)) > 1:
                raise PipelineError("同一来源编号关联了多个已登记场次，无法自动确定目标场次。",
                                    code="source_ambiguous", extra={"event_ids": sorted(set(ids))})
        if not eid:
            raise PipelineError("请先登记为场次（或指定目标场次），再审批来源名单。",
                                code="event_required")
        if task_eid and task_eid != eid:
            raise PipelineError("来源待办归属场次与目标场次不一致，拒绝错场审批。",
                                code="source_mismatch",
                                extra={"event_id": eid, "task_event_id": task_eid})
    if not eid:
        raise PipelineError("缺少目标场次 event_id。", code="event_required")
    ev = auth_srv.get_event(eid)
    if ev is None:
        raise PipelineError("场次不存在：%s" % eid, code="event_not_found")
    with repository.connect() as con:
        fair_ops._ensure(con)
        link = fair_ops._link_for_event(con, eid)
        other = []
        if zid:
            other = [r for r in con.execute(
                "SELECT event_id,item_key,zphid FROM fair_event_links"
                " WHERE zphid=? AND event_id<>?", (zid, eid)).fetchall()]
    if link is None:
        if zid:
            raise PipelineError(
                "来源编号 %s 未绑定到目标场次 %s（可能属于其他场次），不能按名称或当前选择猜测；"
                "请先登记场次来源或人工补充名单。" % (zid, eid),
                code="source_mismatch")
        raise PipelineError("该场次未绑定 91job 来源编号，无法自动拉取名单；请人工补充一次。",
                            code="manual_required")
    link_zid = _clean(link.get("zphid"))
    if zid and link_zid and zid != link_zid:
        raise PipelineError("来源编号 %s 与场次绑定的来源 %s 不一致，拒绝错场审批。"
                            % (zid, link_zid), code="source_mismatch")
    if zid and not link_zid:
        raise PipelineError("来源编号与场次绑定不一致，拒绝错场审批。",
                            code="source_mismatch")
    if other:
        raise PipelineError("来源编号 %s 同时关联了其他已登记场次，无法安全确定归属。"
                            % zid, code="source_ambiguous")
    if not link_zid:
        raise PipelineError("该来源没有可自动解析的 91job 编号，请人工补充名单一次。",
                            code="manual_required")
    return {"event_id": eid, "event": ev, "zphid": link_zid,
            "item_key": _clean(link.get("item_key")), "task": task, "link": link}


# ---------------------------------------------------------------- 草稿/预览
def _meta_map(rows):
    out = {}
    for r in rows or []:
        nm = _clean(r.get("name"))
        if nm and nm not in out:
            out[nm] = {
                "booth": _clean(r.get("booth")),
                "headcount": r.get("headcount"),
                "application": _clean(r.get("application")),
            }
    return out


def _build_preview(res, rows, meta):
    eid = res["event_id"]
    ev = res["event"] or {}
    zid = res["zphid"]
    source = _source_record(eid, zid, meta)
    names = []
    seen = set()
    for r in rows or []:
        nm = _clean(r.get("name"))
        if nm and nm not in seen:
            seen.add(nm)
            names.append(nm)
    existing = roster_store.get_names(eid)
    val = roster_store.validate_import(eid, rows, source=source)
    blockers = list(val.get("errors") or [])
    if meta.get("truncated"):
        blockers.append("来源名单未取完：已取 %s/%s 页，不能当作完整名单"
                        % (meta.get("done_pages"), meta.get("pages")))
    if meta.get("total_mismatch"):
        blockers.append("来源声明合计 %s 与取到行数 %s 不一致"
                        % (meta.get("reported_total"), meta.get("raw_records")))
    if not names:
        blockers.append("来源名单为空")
    blockers = list(dict.fromkeys(blockers))

    confirm_reasons = []
    dupes = meta.get("duplicates") or val.get("duplicates") or []
    if dupes:
        confirm_reasons.append("来源名单有 %d 家重复企业，将按来源合并去重" % len(dupes))
    conflicts = val.get("conflicts") or []
    if conflicts:
        confirm_reasons.append("展位/人数存在 %d 家冲突，将保留核对记录" % len(conflicts))
    added = val.get("added") or []
    removed = val.get("removed") or []
    if existing and removed:
        confirm_reasons.append("相较当前名单将移出 %d 家：%s"
                               % (len(removed), "、".join(removed[:5])))
    if existing and len(added) > max(3, len(existing)):
        confirm_reasons.append("相较当前名单新增 %d 家，增删幅度异常，请复核"
                               % len(added))
    warnings = list(val.get("warnings") or [])
    warnings.extend(confirm_reasons)
    warnings = list(dict.fromkeys(warnings))

    src_url = meta.get("source_url") or (
        fair_ops.fair_notices.JOB91
        + "/recruitment/meetingDetail?xxdm=00000&zphid=" + zid)
    preview = {
        "ok": not blockers,
        "event_id": eid,
        "event": {"event_id": eid, "name": str(ev.get("name") or ""),
                  "school": str(ev.get("school") or ""),
                  "held_on": str(ev.get("held_on") or "")},
        "event_name": str(ev.get("name") or ""),
        "event_held_on": str(ev.get("held_on") or ""),
        "zphid": zid,
        "source": "江苏91job",
        "source_url": src_url,
        "fetched_at": meta.get("fetched_at") or "",
        "names": names,
        "count": len(names),
        "raw_rows": len(rows or []),
        "raw_records": meta.get("raw_records"),
        "existing_count": len(existing),
        "added": added,
        "removed": removed,
        "kept": max(0, len(names) - len(added)),
        "same": (not added and not removed),
        "pages": meta.get("pages"),
        "done_pages": meta.get("done_pages"),
        "truncated": bool(meta.get("truncated")),
        "reported_total": meta.get("reported_total"),
        "complete": bool(meta.get("complete")),
        "duplicates": dupes,
        "conflicts": conflicts,
        "with_positions": val.get("with_positions"),
        "with_jobs": val.get("with_jobs"),
        "with_placeholders": val.get("with_placeholders"),
        "empty_positions": val.get("empty_positions") or [],
        "placeholders": val.get("placeholders") or [],
        "warnings": warnings,
        "blockers": blockers,
        "confirm_reasons": confirm_reasons,
        "needs_confirm": bool(confirm_reasons),
        "fields": {
            "booth": "保留 zwh",
            "headcount": "保留 zprs",
            "positions": "保留 zwxx（岗位原文）",
            "application": "接口未提供时留空",
        },
    }
    return preview, blockers, warnings, confirm_reasons, source


def _draft_view(row):
    if not row:
        return None
    d = dict(row)
    return {
        "id": d["id"],
        "event_id": d["event_id"],
        "zphid": d["zphid"],
        "source_key": d["source_key"],
        "content_fp": d["content_fp"],
        "roster_fp_before": d["roster_fp_before"],
        "status": d["status"],
        "content_fp": d["content_fp"],
        "preview": _loads(d.get("preview_json"), {}),
        "errors": _loads(d.get("errors_json"), []),
        "warnings": _loads(d.get("warnings_json"), []),
        "blockers": _loads(d.get("blockers_json"), []),
        "confirm_reasons": _loads(d.get("confirm_json"), []),
        "task_id": d.get("task_id") or 0,
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
        "reviewed_at": d["reviewed_at"],
        "reviewed_by": d["reviewed_by"],
        "needs_confirm": bool(_loads(d.get("confirm_json"), [])),
    }


def _get_draft_row(draft_id):
    try:
        did = int(draft_id or 0)
    except (TypeError, ValueError):
        did = 0
    if did <= 0:
        return None
    with repository.connect() as con:
        _ensure(con)
        return con.execute("SELECT * FROM fair_roster_drafts WHERE id=?",
                           (did,)).fetchone()


def get_draft(draft_id):
    return _draft_view(_get_draft_row(draft_id))


def create_draft(task_id="", event_id="", zphid="", fetcher=None, fetched_at=None):
    """从来源抓结构化名单并生成绑定场次/版本/内容摘要的审核草稿。"""
    res = resolve_source(event_id=event_id, task_id=task_id, zphid=zphid)
    eid, zid = res["event_id"], res["zphid"]
    try:
        rows, meta = fair_ops.fetch_source_roster_rows(zid, fetcher=fetcher,
                                                       fetched_at=fetched_at)
    except ValueError as exc:
        raise PipelineError(str(exc), code="fetch_failed")
    preview, blockers, warnings, confirm_reasons, source = _build_preview(res, rows, meta)
    content_fp = _content_fp(rows)
    rv_before = roster_version(eid)
    source_key = "91job:" + zid
    dedupe_key = "draft:%s:%s:%s:%s" % (eid, zid, rv_before, content_fp)
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        existing = con.execute(
            "SELECT * FROM fair_roster_drafts WHERE dedupe_key=?",
            (dedupe_key,)).fetchone()
        # 相同来源内容已经审批并写入当前名单版本 → 直接返回已批准草稿，
        # 不创建第二次审核；残留 pending 草稿一并失效。
        if existing is None or existing["status"] not in ("pending", "approved"):
            applied = con.execute(
                "SELECT d.* FROM fair_roster_drafts d"
                " JOIN fair_pipeline_tasks t ON t.id=d.task_id"
                " WHERE d.event_id=? AND d.zphid=? AND d.content_fp=?"
                " AND d.status='approved' AND t.event_version=?"
                " ORDER BY d.id DESC LIMIT 1",
                (eid, zid, content_fp, rv_before)).fetchone()
            if applied is not None:
                con.execute(
                    "UPDATE fair_roster_drafts SET status='invalid', updated_at=?"
                    " WHERE event_id=? AND zphid=? AND status='pending'"
                    " AND id<>?", (now_s, eid, zid, applied["id"]))
                return _draft_view(applied)
        # 同场同来源换了内容/版本：旧 pending 草稿立即失效，不再可审批。
        con.execute(
            "UPDATE fair_roster_drafts SET status='invalid', updated_at=?"
            " WHERE event_id=? AND zphid=? AND status='pending'"
            " AND dedupe_key<>?", (now_s, eid, zid, dedupe_key))
        common = (preview["names"], rows, _meta_map(rows), warnings,
                  meta, source, preview, blockers)
        if existing is not None:
            if existing["status"] in ("pending", "approved"):
                return _draft_view(existing)
            con.execute(
                "UPDATE fair_roster_drafts SET status='pending',"
                " names_json=?, rows_json=?, meta_json=?, notes_json='{}',"
                " source_meta_json=?, errors_json=?, warnings_json=?,"
                " preview_json=?, blockers_json=?, confirm_json=?,"
                " task_id=0, reviewed_at='', reviewed_by='', updated_at=?"
                " WHERE id=?",
                (_dumps(common[0]), _dumps(common[1]), _dumps(common[2]),
                 _dumps(common[4]), _dumps(common[7]), _dumps(common[3]),
                 _dumps(common[6]), _dumps(common[7]), _dumps(confirm_reasons),
                 now_s, existing["id"]))
            did = existing["id"]
        else:
            cur = con.execute(
                "INSERT INTO fair_roster_drafts(dedupe_key,event_id,zphid,"
                "source_key,content_fp,roster_fp_before,status,names_json,"
                "rows_json,meta_json,notes_json,source_meta_json,preview_json,"
                "errors_json,warnings_json,blockers_json,confirm_json,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,'pending',?,?,?,?,?,?,?,?,?,?,?,?)",
                (dedupe_key, eid, zid, source_key, content_fp, rv_before,
                 _dumps(common[0]), _dumps(common[1]), _dumps(common[2]),
                 "{}", _dumps(common[4]), _dumps(common[6]),
                 _dumps(common[7]), _dumps(common[3]),
                 _dumps(common[7]), _dumps(confirm_reasons),
                 now_s, now_s))
            did = cur.lastrowid
        row = con.execute("SELECT * FROM fair_roster_drafts WHERE id=?",
                          (did,)).fetchone()
    return _draft_view(row)


# ---------------------------------------------------------------- 任务视图
def _task_row(task_id):
    try:
        tid = int(task_id or 0)
    except (TypeError, ValueError):
        tid = 0
    if tid <= 0:
        return None
    with repository.connect() as con:
        _ensure(con)
        return con.execute("SELECT * FROM fair_pipeline_tasks WHERE id=?",
                           (tid,)).fetchone()


def _task_users(task_id):
    with repository.connect() as con:
        _ensure(con)
        return [dict(r) for r in con.execute(
            "SELECT * FROM fair_pipeline_users WHERE task_id=?"
            " ORDER BY user_id", (task_id,)).fetchall()]


def _counts(users):
    out = {"pending": 0, "matching": 0, "ready": 0, "zero_hit": 0,
           "failed": 0, "profile_missing": 0, "skipped": 0}
    for u in users:
        st = str(u.get("status") or "")
        if st in out:
            out[st] += 1
    out["total"] = len(users)
    out["done"] = out["ready"] + out["zero_hit"] + out["failed"] + out["profile_missing"]
    return out


def task_view(task_id, include_users=True):
    row = _task_row(task_id)
    if row is None:
        return None
    d = dict(row)
    users = _task_users(d["id"])
    counts = _counts(users)
    stats = _loads(d.get("stats_json"), {})
    progress = _loads(d.get("progress_json"), {})
    version_now = roster_version(d["event_id"])
    is_current = bool(d["event_version"]) and d["event_version"] == version_now
    status = d["status"]
    if status == "superseded" or not is_current:
        result_state = "superseded"
    elif status in ("queued", "running"):
        result_state = "incomplete"
    elif status == "failed":
        result_state = "failed"
    else:
        if counts["ready"] > 0:
            result_state = "ready"
        elif counts["zero_hit"] > 0:
            result_state = "zero"
        else:
            result_state = "incomplete"
    stats_out = dict(stats)
    stats_out.update({
        "users_total": counts["total"],
        "users_ready": counts["ready"],
        "users_zero_hit": counts["zero_hit"],
        "users_profile_missing": counts["profile_missing"],
        "users_failed": counts["failed"],
        "users_skipped": counts["skipped"],
        "users_pending": counts["pending"],
        "enrich_hit": int(stats.get("enrich_hit") or 0),
        "enrich_missed": int(stats.get("enrich_missed") or 0),
        "enrich_network_failed": int(stats.get("enrich_network_failed") or 0),
        "enrich_data_insufficient": int(stats.get("enrich_data_insufficient") or 0),
        "event_jobs_present": int(stats.get("event_jobs_present") or 0),
        "event_jobs_missing": int(stats.get("event_jobs_missing") or 0),
    })
    completed = (status == "done")
    notify_ready = bool(completed and is_current
                        and result_state in ("ready", "zero"))
    out = {
        "id": d["id"],
        "event_id": d["event_id"],
        "event_version": d["event_version"],
        "draft_id": d["draft_id"],
        "status": status,
        "stage": d["stage"],
        "progress": progress,
        "stats": stats_out,
        "enrich": stats.get("enrich") or {},
        "error": d["error"],
        "retry_count": d["retry_count"],
        "created_at": d["created_at"],
        "started_at": d["started_at"],
        "updated_at": d["updated_at"],
        "finished_at": d["finished_at"],
        "is_current": is_current,
        "current_version": version_now,
        "completed": completed,
        "result_state": result_state,
        "notify_ready": notify_ready,
        "counts": counts,
    }
    if include_users:
        out["users"] = [{
            "user_id": u["user_id"],
            "status": u["status"],
            "error": u["error"],
            "error_kind": u["error_kind"],
            "result_fp": u["result_fp"],
            "result_status": u["result_status"],
            "retry_count": u["retry_count"],
            "updated_at": u["updated_at"],
        } for u in users]
    return out


def list_tasks(event_id="", limit=20):
    eid = _clean(event_id)
    try:
        limit = max(1, min(100, int(limit or 20)))
    except (TypeError, ValueError):
        limit = 20
    with repository.connect() as con:
        _ensure(con)
        if eid:
            rows = con.execute(
                "SELECT id FROM fair_pipeline_tasks WHERE event_id=?"
                " ORDER BY id DESC LIMIT ?", (eid, limit)).fetchall()
        else:
            rows = con.execute(
                "SELECT id FROM fair_pipeline_tasks ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
    return [v for v in (task_view(r["id"]) for r in rows) if v]


def pipeline_overview(event_id="", task_id="", limit=20):
    if task_id:
        v = task_view(task_id)
        if v is None:
            raise LookupError("任务不存在。")
        return {"ok": True, "task_id": v["id"], "event_id": v["event_id"],
                "roster_version": roster_version(v["event_id"]),
                "latest": v, "tasks": [v], "active": v["status"] in ("queued", "running")}
    eid = _clean(event_id)
    tasks = list_tasks(eid, limit=limit or 20)
    active = any(t["status"] in ("queued", "running") for t in tasks)
    return {"ok": True, "event_id": eid,
            "roster_version": roster_version(eid) if eid else "",
            "latest": tasks[0] if tasks else None,
            "tasks": tasks, "active": active}


def _patch_task(task_id, **fields):
    cols, vals = [], []
    for k, v in fields.items():
        if k in ("progress", "stats"):
            cols.append("%s_json=?" % k)
            vals.append(_dumps(v))
        else:
            cols.append("%s=?" % k)
            vals.append(v)
    if not cols:
        return
    cols.append("updated_at=?")
    vals.append(_now())
    vals.append(int(task_id))
    with repository.connect() as con:
        _ensure(con)
        con.execute("UPDATE fair_pipeline_tasks SET %s WHERE id=?"
                    % ",".join(cols), vals)


def _supersede_old_tasks(event_id, keep_task_id=0):
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT id FROM fair_pipeline_tasks WHERE event_id=?"
            " AND status IN ('queued','running') AND id<>?",
            (event_id, int(keep_task_id or 0))).fetchall()
        ids = [r["id"] for r in rows]
        for tid in ids:
            con.execute(
                "UPDATE fair_pipeline_tasks SET status='superseded',"
                " stage='done', error=?, finished_at=?, updated_at=? WHERE id=?",
                ("名单版本已更新", now_s, now_s, tid))
            con.execute(
                "UPDATE fair_pipeline_users SET status='skipped',"
                " error_kind='superseded', error=?, updated_at=?"
                " WHERE task_id=? AND status IN ('pending','matching')",
                ("名单版本已更新", now_s, tid))
    return ids


def _mark_superseded(task_id, reason="名单版本已更新"):
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "UPDATE fair_pipeline_tasks SET status='superseded',"
            " stage='done', error=?, finished_at=?, updated_at=?"
            " WHERE id=? AND status IN ('queued','running')",
            (reason, now_s, now_s, int(task_id)))
        con.execute(
            "UPDATE fair_pipeline_users SET status='skipped',"
            " error_kind='superseded', error=?, updated_at=?"
            " WHERE task_id=? AND status IN ('pending','matching')",
            (reason, now_s, int(task_id)))


# ---------------------------------------------------------------- 审批
def approve_draft(draft_id="", task_id="", event_id="", zphid="",
                  confirm_anomalies=False, reviewer="", fetcher=None,
                  fetched_at=None):
    """一次审批：复核来源/版本/完整性与增删异常，写名单并创建（或复用）任务。"""
    with _APPROVE_LOCK:
        if draft_id:
            row = _get_draft_row(draft_id)
            if row is None:
                raise LookupError("审核草稿不存在。")
            if row["status"] == "approved" and row["task_id"]:
                v = task_view(row["task_id"])
                if v is not None and v.get("is_current"):
                    return {"ok": True, "duplicate": True,
                            "draft": _draft_view(row), "task": v,
                            "draft_id": row["id"], "task_id": v["id"],
                            "preview": _loads(row["preview_json"], {}),
                            "roster_version": v.get("event_version") or "",
                            "count": len(_loads(row["names_json"], [])),
                            "job_mode": roster_store.job_mode(row["event_id"])}
            if row["status"] in ("invalid", "superseded"):
                raise Conflict("这份审核草稿已失效，请重新核对来源。",
                               code="draft_invalid",
                               extra={"draft": _draft_view(row)})
            did = row["id"]
            res = resolve_source(event_id=row["event_id"], zphid=row["zphid"])
        else:
            dv = create_draft(task_id=task_id, event_id=event_id, zphid=zphid,
                              fetcher=fetcher, fetched_at=fetched_at)
            row = _get_draft_row(dv["id"])
            if row["status"] == "approved" and row["task_id"]:
                v = task_view(row["task_id"])
                if v is not None and v.get("is_current"):
                    return {"ok": True, "duplicate": True,
                            "draft": _draft_view(row), "task": v,
                            "draft_id": row["id"], "task_id": v["id"],
                            "preview": _loads(row["preview_json"], {}),
                            "roster_version": v.get("event_version") or "",
                            "count": len(_loads(row["names_json"], [])),
                            "job_mode": roster_store.job_mode(row["event_id"])}
            did = row["id"]
            res = resolve_source(event_id=row["event_id"], zphid=row["zphid"])

        eid, zid = row["event_id"], row["zphid"]
        # 审批时重新拉取来源：内容变了旧审核立即失效，名单保持上一个可用版本。
        try:
            rows, meta = fair_ops.fetch_source_roster_rows(
                zid, fetcher=fetcher, fetched_at=fetched_at)
        except ValueError as exc:
            raise PipelineError(str(exc), code="fetch_failed")
        content_fp = _content_fp(rows)
        if content_fp != row["content_fp"]:
            _invalidate_draft(did, "来源名单内容已变化，旧审核已失效")
            raise Conflict("来源名单内容已变化，旧审核已失效，请重新核对。",
                           code="source_changed",
                           extra={"draft_id": did, "draft": _draft_view(_get_draft_row(did))})
        current_version = roster_version(eid)
        if current_version != row["roster_fp_before"]:
            _invalidate_draft(did, "本场名单版本已变化，旧审核已失效")
            raise Conflict("本场名单版本已变化（可能已改版或已审批），请重新核对。",
                           code="roster_changed",
                           extra={"draft_id": did, "draft": _draft_view(_get_draft_row(did)),
                                  "current_version": current_version})
        preview, blockers, warnings, confirm_reasons, source = _build_preview(
            res, rows, meta)
        if blockers:
            _invalidate_draft(did, "；".join(blockers)[:240])
            raise Conflict("名单不完整或不一致，不能审批：" + "；".join(blockers),
                           code="source_incomplete",
                           extra={"draft_id": did, "preview": preview})
        if confirm_reasons and not confirm_anomalies:
            raise ConfirmRequired(
                "名单存在需要确认的异常：" + "；".join(confirm_reasons),
                code="confirm_required",
                extra={"draft_id": did, "preview": preview,
                       "confirm_reasons": confirm_reasons,
                       "warnings": warnings})
        names = preview["names"]
        meta_map = _meta_map(rows)
        try:
            written = roster_store.set_names(
                eid, names, notes={}, meta=meta_map,
                positions=rows, source=source)
        except ValueError as exc:
            raise PipelineError(str(exc), code="write_failed")
        if roster_store.job_mode(eid) != "event_jobs":
            raise PipelineError("本场岗位来源未写成本场公布岗位，拒绝继续匹配。",
                                code="job_mode_invalid")
        new_version = roster_version(eid)
        now_s = _now()
        task_id_out = 0
        with repository.connect() as con:
            _ensure(con)
            con.execute(
                "UPDATE fair_roster_drafts SET status='approved',"
                " preview_json=?, errors_json='[]', warnings_json=?,"
                " blockers_json='[]', confirm_json=?,"
                " reviewed_at=?, reviewed_by=?, updated_at=?"
                " WHERE id=?",
                (_dumps(preview), _dumps(warnings), _dumps(confirm_reasons),
                 now_s, str(reviewer or "")[:80], now_s, did))
            dedupe_key = "ev:%s:%s" % (eid, new_version)
            existing = con.execute(
                "SELECT * FROM fair_pipeline_tasks WHERE dedupe_key=?",
                (dedupe_key,)).fetchone()
            if existing is not None:
                task_id_out = existing["id"]
            else:
                progress = {"stage": "queued", "enrich_done": 0,
                            "enrich_total": len(names), "users_done": 0,
                            "users_total": 0}
                cur = con.execute(
                    "INSERT INTO fair_pipeline_tasks(dedupe_key,event_id,"
                    "event_version,draft_id,status,stage,progress_json,"
                    "stats_json,error,retry_count,created_at,updated_at)"
                    " VALUES(?,?,?,?,'queued','queued',?,'{}','',0,?,?)",
                    (dedupe_key, eid, new_version, did, _dumps(progress),
                     now_s, now_s))
                task_id_out = cur.lastrowid
            con.execute(
                "UPDATE fair_roster_drafts SET task_id=? WHERE id=?",
                (task_id_out, did))
        superseded = _supersede_old_tasks(eid, keep_task_id=task_id_out)
        try:
            fair_ops.close_roster_tasks(eid, len(names))
        except Exception:
            traceback.print_exc()
        wake()
        draft_out = _draft_view(_get_draft_row(did))
        task_out = task_view(task_id_out)
        return {
            "ok": True,
            "duplicate": False,
            "draft_id": did,
            "draft": draft_out,
            "task_id": task_id_out,
            "task": task_out,
            "preview": preview,
            "roster_version": new_version,
            "count": written,
            "job_mode": "event_jobs",
            "superseded_tasks": superseded,
        }


def _invalidate_draft(draft_id, reason):
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "UPDATE fair_roster_drafts SET status='invalid',"
            " errors_json=?, updated_at=? WHERE id=? AND status='pending'",
            (_dumps([reason]), now_s, int(draft_id)))


# ---------------------------------------------------------------- 补全/匹配执行
def api_lookup(payload):
    import portal
    return portal.api_lookup(payload)


def inspect_user_result(uid, event_id):
    import fair_server
    return fair_server._inspect_user_result(uid, event_id)


def run_user_match(uid, event_id):
    import fair_server
    return fair_server._gen_user_for_pipeline(uid, event_id)


_NET_HINTS = ("timeout", "timed out", "connection", "refused", "reset",
              "ssl", "proxy", "network", "dns", "http error", "http",
              "502", "503", "504", "max retries", "urlopen", "unreachable",
              "超时", "网络", "连接失败", "连接", "请求失败", "远程主机")


def _net_like(note):
    low = str(note or "").lower()
    return any(h in low for h in _NET_HINTS)


def _classify_enrich(names, res):
    companies = (res or {}).get("companies") or []
    missed = (res or {}).get("missed") or []
    by_comp = {}
    for it in companies:
        if isinstance(it, dict) and _clean(it.get("name")):
            by_comp[_clean(it.get("name"))] = it
    by_miss = {}
    for it in missed:
        if isinstance(it, dict) and _clean(it.get("name")):
            by_miss[_clean(it.get("name"))] = it
    items = []
    counts = {"hit": 0, "missed": 0, "network_failed": 0,
              "data_insufficient": 0}
    for nm in names:
        c = by_comp.get(nm)
        if c and c.get("jobs"):
            counts["hit"] += 1
            items.append({
                "name": nm, "status": "hit",
                "note": _clean(c.get("note") or "已补全"),
                "jobs_count": len(c.get("jobs") or []),
                "background_only": True,
            })
            continue
        m = by_miss.get(nm) or c or {}
        note = _clean(m.get("note"))
        if "库内已收录" in note or "资料不足" in note:
            st = "data_insufficient"
        elif _net_like(note):
            st = "network_failed"
        else:
            st = "missed"
        counts[st] += 1
        items.append({
            "name": nm, "status": st, "note": note,
            "jobs_count": len(m.get("jobs") or []),
            "background_only": True,
        })
    return counts, items


def _event_job_stats(event_id, names):
    try:
        recs = roster_store.get_positions(event_id) or {}
    except Exception:
        recs = {}
    present = 0
    missing = []
    for nm in names:
        rec = recs.get(nm) or {}
        jobs = rec.get("jobs") if isinstance(rec, dict) else None
        if jobs:
            present += 1
        else:
            missing.append(nm)
    return {"total": len(names), "present": present,
            "missing": len(missing), "missing_names": missing[:50]}


def _sync_task_users(task_id, event_id, version):
    """把当前有效预约者同步进任务；只动 pending/matching/skipped，不覆盖成功结果。"""
    reserved = reservation_store.list_user_ids(event_id)
    reserved_set = set(reserved)
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        existing = {r["user_id"]: dict(r) for r in con.execute(
            "SELECT * FROM fair_pipeline_users WHERE task_id=?",
            (task_id,)).fetchall()}
        for uid in reserved:
            row = existing.get(uid)
            if row is None:
                con.execute(
                    "INSERT OR REPLACE INTO fair_pipeline_users(task_id,event_id,"
                    "event_version,user_id,status,error,error_kind,result_fp,"
                    "result_status,retry_count,updated_at)"
                    " VALUES(?,?,?,?,'pending','','','','',0,?)",
                    (task_id, event_id, version, uid, now_s))
            elif row["status"] == "skipped":
                con.execute(
                    "UPDATE fair_pipeline_users SET status='pending',"
                    " error='', error_kind='', updated_at=?"
                    " WHERE task_id=? AND user_id=?", (now_s, task_id, uid))
        for uid, row in existing.items():
            if uid not in reserved_set and row["status"] in ("pending", "matching"):
                con.execute(
                    "UPDATE fair_pipeline_users SET status='skipped',"
                    " error_kind='unsubscribed', error='已取消预约', updated_at=?"
                    " WHERE task_id=? AND user_id=?", (now_s, task_id, uid))


def _progress_for(task_id, stage=None, enrich_done=None, enrich_total=None):
    raw = _task_row(task_id)
    if raw is None:
        return {}
    prog = _loads(raw["progress_json"], {})
    users = _task_users(task_id)
    counts = _counts(users)
    if stage:
        prog["stage"] = stage
    if enrich_done is not None:
        prog["enrich_done"] = int(enrich_done)
    if enrich_total is not None:
        prog["enrich_total"] = int(enrich_total)
    prog["users_total"] = counts["total"]
    prog["users_done"] = counts["done"]
    prog["ready"] = counts["ready"]
    prog["zero_hit"] = counts["zero_hit"]
    prog["failed"] = counts["failed"]
    prog["profile_missing"] = counts["profile_missing"]
    return prog


def _set_user(task_id, uid, status, error="", error_kind="",
              result_fp="", result_status=""):
    with repository.connect() as con:
        _ensure(con)
        con.execute(
            "UPDATE fair_pipeline_users SET status=?, error=?, error_kind=?,"
            " result_fp=?, result_status=?, updated_at=?"
            " WHERE task_id=? AND user_id=?",
            (status, str(error or "")[:240], str(error_kind or ""),
             str(result_fp or ""), str(result_status or ""), _now(),
             task_id, uid))


def _version_changed(task_row):
    return roster_version(task_row["event_id"]) != task_row["event_version"]


def _run_enrich(task, task_id, names):
    stats = _loads(task["stats_json"], {})
    progress = _loads(task["progress_json"], {})
    progress.update({"stage": "enrich", "enrich_done": 0,
                     "enrich_total": len(names)})
    _patch_task(task_id, stage="enrich", progress=progress)
    err = None
    try:
        res = api_lookup({"names": list(names), "persist": True})
        if not isinstance(res, dict):
            raise RuntimeError("补全接口返回格式异常")
    except Exception as exc:                           # noqa: BLE001
        err = "%s: %s" % (type(exc).__name__, str(exc)[:200])
        res = {"companies": [], "missed": [{"name": nm, "note": err[:80]}
                                           for nm in names]}
    counts, items = _classify_enrich(names, res)
    if err:
        # 接口整体异常：全部按网络失败统计，不冒充未命中/成功。
        counts = {"hit": 0, "missed": 0,
                  "network_failed": len(names), "data_insufficient": 0}
        items = [{"name": nm, "status": "network_failed", "note": err[:80],
                  "jobs_count": 0, "background_only": True} for nm in names]
    ev_jobs = _event_job_stats(task["event_id"], names)
    enrich = {
        "total": len(names),
        "hit": counts["hit"],
        "missed": counts["missed"],
        "network_failed": counts["network_failed"],
        "data_insufficient": counts["data_insufficient"],
        "error": err or "",
        "items": items,
        "fetched_at": _now(),
    }
    stats.update({
        "enrich": enrich,
        "enrich_hit": counts["hit"],
        "enrich_missed": counts["missed"],
        "enrich_network_failed": counts["network_failed"],
        "enrich_data_insufficient": counts["data_insufficient"],
        "enrich_completed": True,
        "enrich_retry": False,
        "event_jobs_total": ev_jobs["total"],
        "event_jobs_present": ev_jobs["present"],
        "event_jobs_missing": ev_jobs["missing"],
        "event_jobs_missing_names": ev_jobs["missing_names"],
    })
    row_now = _task_row(task_id)
    progress = _loads(row_now["progress_json"] if row_now else "", {})
    progress.update({
        "stage": "matching", "enrich_done": len(names),
        "enrich_total": len(names),
        "enrich_hit": counts["hit"],
        "enrich_missed": counts["missed"],
        "enrich_network_failed": counts["network_failed"],
        "enrich_data_insufficient": counts["data_insufficient"],
        "event_jobs_missing": ev_jobs["missing"],
    })
    _patch_task(task_id, stage="matching", stats=stats, progress=progress)
    return stats


def _run_task(task_id):
    task = _task_row(task_id)
    if task is None:
        return
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        cur = con.execute(
            "UPDATE fair_pipeline_tasks SET status='running', stage='enrich',"
            " started_at=CASE WHEN started_at='' THEN ? ELSE started_at END,"
            " updated_at=? WHERE id=? AND status='queued'",
            (now_s, now_s, int(task_id)))
        if not cur.rowcount:
            return
    task = _task_row(task_id)
    eid = task["event_id"]
    version = task["event_version"]
    try:
        if _version_changed(task):
            _mark_superseded(task_id)
            return
        _sync_task_users(task_id, eid, version)
        names = roster_store.get_names(eid)
        if not names:
            _patch_task(task_id, status="failed", stage="failed",
                        error="本场名单为空，无法匹配", finished_at=_now())
            return
        stats = _loads(task["stats_json"], {})
        need_enrich = (not stats.get("enrich_completed")) or bool(stats.get("enrich_retry"))
        if need_enrich:
            if _version_changed(task):
                _mark_superseded(task_id)
                return
            stats = _run_enrich(task, task_id, names)
            if _version_changed(task):
                _mark_superseded(task_id)
                return
        else:
            progress = _loads(_task_row(task_id)["progress_json"], {})
            progress.update({"stage": "matching",
                             "enrich_done": len(names), "enrich_total": len(names)})
            _patch_task(task_id, stage="matching", progress=progress)
            _sync_task_users(task_id, eid, version)

        # 逐人匹配：先核对画像，再复用既有生成，最后核对真实产物。
        while True:
            if _version_changed(task):
                _mark_superseded(task_id)
                return
            _sync_task_users(task_id, eid, version)
            pending = [u for u in _task_users(task_id)
                       if u["status"] == "pending"]
            if not pending:
                break
            for u in pending:
                if _version_changed(task):
                    _mark_superseded(task_id)
                    return
                uid = u["user_id"]
                prof = None
                try:
                    prof = auth_srv.effective_profile(uid, eid)
                except Exception as exc:               # noqa: BLE001
                    _set_user(task_id, uid, "failed", error=str(exc)[:200],
                              error_kind="profile_error")
                    continue
                if not prof:
                    _set_user(task_id, uid, "profile_missing")
                    _patch_task(task_id, progress=_progress_for(task_id))
                    continue
                _set_user(task_id, uid, "matching")
                _patch_task(task_id, progress=_progress_for(task_id))
                try:
                    run_user_match(uid, eid)
                except Exception as exc:               # noqa: BLE001
                    _set_user(task_id, uid, "failed",
                              error="%s: %s" % (type(exc).__name__, str(exc)[:180]),
                              error_kind="exception")
                    _patch_task(task_id, progress=_progress_for(task_id))
                    continue
                try:
                    info = inspect_user_result(uid, eid) or {}
                except Exception as exc:               # noqa: BLE001
                    info = {"status": "unreadable",
                            "reason": "%s: %s" % (type(exc).__name__, str(exc)[:120])}
                st = str(info.get("status") or "")
                if st in ("ready", "zero_hit"):
                    if _version_changed(task):
                        _mark_superseded(task_id)
                        return
                    _set_user(task_id, uid, st,
                              result_fp=str(info.get("result_fp") or ""),
                              result_status=st)
                elif st == "profile_missing":
                    _set_user(task_id, uid, "profile_missing")
                else:
                    _set_user(task_id, uid, "failed",
                              error=str(info.get("reason") or st or "结果未就绪")[:200],
                              error_kind=st or "not_ready",
                              result_status=st)
                _patch_task(task_id, progress=_progress_for(task_id))

        # 收尾：用写事务复核版本与是否又有新 pending，避免覆盖新版/漏掉晚预约。
        with repository.connect() as con:
            _ensure(con)
            try:
                con.execute("BEGIN IMMEDIATE")
            except Exception:
                pass
            cur_version = roster_version(eid)
            row = con.execute(
                "SELECT * FROM fair_pipeline_tasks WHERE id=?",
                (int(task_id),)).fetchone()
            if row is None:
                return
            if cur_version != version or row["status"] == "superseded":
                con.execute(
                    "UPDATE fair_pipeline_tasks SET status='superseded',"
                    " stage='done', error=?, finished_at=?, updated_at=?"
                    " WHERE id=?",
                    ("名单版本已更新", _now(), _now(), int(task_id)))
                return
            pend = con.execute(
                "SELECT COUNT(*) FROM fair_pipeline_users"
                " WHERE task_id=? AND status IN ('pending','matching')",
                (int(task_id),)).fetchone()[0]
            if pend:
                con.execute(
                    "UPDATE fair_pipeline_tasks SET status='queued',"
                    " stage='matching', updated_at=? WHERE id=?",
                    (_now(), int(task_id)))
                requeue = True
            else:
                failed = con.execute(
                    "SELECT COUNT(*) FROM fair_pipeline_users"
                    " WHERE task_id=? AND status='failed'",
                    (int(task_id),)).fetchone()[0]
                ready = con.execute(
                    "SELECT COUNT(*) FROM fair_pipeline_users"
                    " WHERE task_id=? AND status IN ('ready','zero_hit')",
                    (int(task_id),)).fetchone()[0]
                stats2 = _loads(row["stats_json"], {})
                if failed:
                    status, stage, error = "failed", "failed", "%d 人匹配失败，可重试" % failed
                else:
                    status, stage, error = "done", "done", ""
                    if ready == 0:
                        pm = con.execute(
                            "SELECT COUNT(*) FROM fair_pipeline_users"
                            " WHERE task_id=? AND status='profile_missing'",
                            (int(task_id),)).fetchone()[0]
                        if pm:
                            stats2["pending_profile"] = pm
                stats2["failed_users"] = failed
                stats2["success_users"] = ready
                con.execute(
                    "UPDATE fair_pipeline_tasks SET status=?, stage=?,"
                    " stats_json=?, error=?, finished_at=?, updated_at=?"
                    " WHERE id=?",
                    (status, stage, _dumps(stats2), error, _now(), _now(),
                     int(task_id)))
                stats2.update({
                    "users_ready": con.execute(
                        "SELECT COUNT(*) FROM fair_pipeline_users WHERE task_id=? AND status='ready'",
                        (int(task_id),)).fetchone()[0],
                    "users_zero_hit": con.execute(
                        "SELECT COUNT(*) FROM fair_pipeline_users WHERE task_id=? AND status='zero_hit'",
                        (int(task_id),)).fetchone()[0],
                    "users_profile_missing": con.execute(
                        "SELECT COUNT(*) FROM fair_pipeline_users WHERE task_id=? AND status='profile_missing'",
                        (int(task_id),)).fetchone()[0],
                    "users_failed": failed,
                })
                con.execute("UPDATE fair_pipeline_tasks SET stats_json=? WHERE id=?",
                            (_dumps(stats2), int(task_id)))
                requeue = False
        if requeue:
            _QUEUE.put(int(task_id))
    except Exception as exc:                           # noqa: BLE001
        traceback.print_exc()
        _patch_task(task_id, status="failed", stage="failed",
                    error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                    finished_at=_now())


def _worker_loop():
    while True:
        task_id = _QUEUE.get()
        if task_id is None:
            _QUEUE.task_done()
            continue
        row = _task_row(task_id)
        if row is None:
            _QUEUE.task_done()
            continue
        eid = row["event_id"]
        with _event_lock(eid):
            try:
                _run_task(task_id)
            except Exception:                         # noqa: BLE001
                traceback.print_exc()
        _QUEUE.task_done()


def _worker_count():
    try:
        n = int(os.environ.get("FAIR_PIPELINE_WORKERS") or 2)
    except (TypeError, ValueError):
        n = 2
    return max(1, min(8, n))


def _ensure_workers():
    with _WORKERS_LOCK:
        alive = [t for t in _WORKERS if t.is_alive()]
        _WORKERS[:] = alive
        want = _worker_count()
        while len(_WORKERS) < want:
            t = threading.Thread(target=_worker_loop, daemon=True,
                                 name="fair-pipeline-%d" % len(_WORKERS))
            t.start()
            _WORKERS.append(t)


def wake():
    """确保后台线程在跑；把数据库里 queued 的任务补入内存队列（幂等）。"""
    _ensure_workers()
    if _QUEUE.empty():
        enqueue_queued()
    _WAKE.set()


def enqueue_queued():
    with repository.connect() as con:
        _ensure(con)
        ids = [r["id"] for r in con.execute(
            "SELECT id FROM fair_pipeline_tasks WHERE status='queued'"
            " ORDER BY id ASC").fetchall()]
    for tid in ids:
        _QUEUE.put(int(tid))
    return ids


def resume_all():
    """服务启动/重启恢复：running 回到 queued，中断的逐人匹配回到 pending。"""
    now_s = _now()
    with repository.connect() as con:
        _ensure(con)
        rows = con.execute(
            "SELECT id FROM fair_pipeline_tasks WHERE status IN ('queued','running')"
        ).fetchall()
        ids = [r["id"] for r in rows]
        con.execute(
            "UPDATE fair_pipeline_tasks SET status='queued', stage='queued',"
            " error='', updated_at=? WHERE status='running'", (now_s,))
        for tid in ids:
            con.execute(
                "UPDATE fair_pipeline_users SET status='pending', updated_at=?"
                " WHERE task_id=? AND status IN ('matching','pending')",
                (now_s, tid))
    _ensure_workers()
    for tid in ids:
        row = _task_row(tid)
        if row is not None and row["status"] == "queued":
            _QUEUE.put(tid)
    return ids


def wait_task(task_id, timeout=15.0, until_terminal=True):
    deadline = time.time() + float(timeout or 15.0)
    last = None
    while time.time() < deadline:
        last = task_view(task_id)
        if last is None:
            return None
        if not until_terminal or last["status"] in ("done", "failed", "superseded"):
            return last
        time.sleep(0.03)
    return last


# ---------------------------------------------------------------- 同一入口
def submit_users(event_id, user_ids=None, trigger="late", reset_statuses=None):
    """待补画像 / 晚预约 / 失败重试共用的任务入口（仅作用于当前版本任务）。"""
    eid = _clean(event_id)
    if not eid:
        return {"ok": False, "queued": False, "reason": "missing_event"}
    if user_ids is None:
        uids = []
        for u in _task_users_for_current(eid):
            uids.append(u)
    else:
        uids = [ _clean(u) for u in user_ids if _clean(u)]
    if reset_statuses is None:
        reset_statuses = ("profile_missing", "failed", "pending")
    reset_set = set(reset_statuses)
    version = roster_version(eid)
    now_s = _now()
    need_enqueue = False
    task_id = 0
    with repository.connect() as con:
        _ensure(con)
        try:
            con.execute("BEGIN IMMEDIATE")
        except Exception:
            pass
        row = con.execute(
            "SELECT * FROM fair_pipeline_tasks WHERE event_id=?"
            " AND event_version=? AND status<>'superseded'"
            " ORDER BY id DESC LIMIT 1", (eid, version)).fetchone()
        if row is None:
            return {"ok": True, "queued": False, "reason": "no_current_task"}
        task_id = row["id"]
        status = row["status"]
        target_uids = uids
        if not target_uids and trigger in ("profile", "late", "reservation", "retry"):
            target_uids = reservation_store.list_user_ids(eid)
        changed = False
        for uid in target_uids:
            urow = con.execute(
                "SELECT * FROM fair_pipeline_users WHERE task_id=? AND user_id=?",
                (task_id, uid)).fetchone()
            if urow is None:
                con.execute(
                    "INSERT OR REPLACE INTO fair_pipeline_users(task_id,event_id,"
                    "event_version,user_id,status,error,error_kind,result_fp,"
                    "result_status,retry_count,updated_at)"
                    " VALUES(?,?,?,?,'pending','','','','',0,?)",
                    (task_id, eid, version, uid, now_s))
                changed = True
            elif urow["status"] in reset_set or (urow["status"] == "skipped"
                                                 and trigger in ("late", "reservation")):
                con.execute(
                    "UPDATE fair_pipeline_users SET status='pending',"
                    " error='', error_kind='', updated_at=?"
                    " WHERE task_id=? AND user_id=?",
                    (now_s, task_id, uid))
                changed = True
        pending_any = con.execute(
            "SELECT 1 FROM fair_pipeline_users WHERE task_id=?"
            " AND status IN ('pending','matching') LIMIT 1", (task_id,)).fetchone()
        if status in ("done", "failed") and (changed or pending_any):
            con.execute(
                "UPDATE fair_pipeline_tasks SET status='queued', stage='queued',"
                " error='', finished_at='', updated_at=? WHERE id=?",
                (now_s, task_id))
            need_enqueue = True
        elif status in ("queued", "running") and changed:
            need_enqueue = status == "queued"
    if need_enqueue:
        _ensure_workers()
        _QUEUE.put(int(task_id))
    return {"ok": True, "queued": bool(need_enqueue), "task_id": task_id,
            "changed": changed, "trigger": trigger}


def _task_users_for_current(event_id):
    version = roster_version(event_id)
    with repository.connect() as con:
        _ensure(con)
        row = con.execute(
            "SELECT id FROM fair_pipeline_tasks WHERE event_id=?"
            " AND event_version=? AND status<>'superseded'"
            " ORDER BY id DESC LIMIT 1", (event_id, version)).fetchone()
        if row is None:
            return []
        return [r["user_id"] for r in con.execute(
            "SELECT user_id FROM fair_pipeline_users WHERE task_id=?"
            " ORDER BY user_id", (row["id"],)).fetchall()]


def on_profile_saved(user_id, event_id):
    uid = _clean(user_id)
    if not uid:
        return {"ok": False, "queued": False, "reason": "missing_user"}
    return submit_users(event_id, [uid], trigger="profile",
                        reset_statuses=("profile_missing", "failed", "pending"))


def on_reservation(user_id, event_id):
    uid = _clean(user_id)
    if not uid:
        return {"ok": False, "queued": False, "reason": "missing_user"}
    return submit_users(event_id, [uid], trigger="reservation",
                        reset_statuses=("skipped", "pending"))


def retry_task(task_id, user_ids=None):
    """失败重试：旧版本拒绝；只重置失败者（或指定用户），复用同一任务。"""
    try:
        tid = int(task_id or 0)
    except (TypeError, ValueError):
        tid = 0
    row = _task_row(tid)
    if row is None:
        raise LookupError("任务不存在。")
    eid = row["event_id"]
    version = roster_version(eid)
    if row["status"] == "superseded" or row["event_version"] != version:
        _mark_superseded(tid)
        raise Conflict("名单版本已变化，旧任务已失效，请重新审批名单。",
                       code="roster_changed",
                       extra={"task_id": tid, "current_version": version})
    if row["status"] in ("queued", "running"):
        return task_view(tid)
    wanted = None
    if user_ids is not None:
        wanted = set(_clean(u) for u in user_ids if _clean(u))
    now_s = _now()
    need = False
    stats = _loads(row["stats_json"], {})
    with repository.connect() as con:
        _ensure(con)
        try:
            con.execute("BEGIN IMMEDIATE")
        except Exception:
            pass
        users = [dict(r) for r in con.execute(
            "SELECT * FROM fair_pipeline_users WHERE task_id=?", (tid,)).fetchall()]
        for u in users:
            uid = u["user_id"]
            if wanted is not None and uid not in wanted:
                continue
            if u["status"] == "failed" or (
                    wanted is not None and u["status"] in ("profile_missing", "pending")):
                con.execute(
                    "UPDATE fair_pipeline_users SET status='pending', error='',"
                    " error_kind='', retry_count=retry_count+1, updated_at=?"
                    " WHERE task_id=? AND user_id=?", (now_s, tid, uid))
                need = True
        if (int(stats.get("enrich_network_failed") or 0) > 0
                and (wanted is None or not need)):
            stats["enrich_retry"] = True
            need = True
        if row["status"] == "failed" and not need:
            need = True
        if not need:
            return task_view(tid)
        con.execute(
            "UPDATE fair_pipeline_tasks SET status='queued', stage='queued',"
            " stats_json=?, error='', finished_at='',"
            " retry_count=retry_count+1, updated_at=? WHERE id=?",
            (_dumps(stats), now_s, tid))
    _ensure_workers()
    _QUEUE.put(tid)
    return task_view(tid)
