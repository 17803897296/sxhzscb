# -*- coding: utf-8 -*-
"""现场记录与跨场历史证据（2026-12-14）。

本场只写 raw：拍照 / 记一条原文，不审核、不改排名。赛后离线审核，
把确认过的字段写进 approved_facts_json。下一场构建报告时，这些事实
只作为「上一场现场记录」挂在企业详情里，**不进入打分输入**。

为什么不和 fair_feedback 合并：fair_feedback 是「招 / 不招」的结论，
本场已经停用；这里存的是可核对的字段原文（薪资、城市、作息等），
审核粒度到字段，避免一条看不清的照片把整家企业判死。
"""
from __future__ import annotations

import json
import sys
import time
import uuid

import repository

DB = ""          # 测试可指向临时库；空 = 走 repository 的活库
DDL = """
CREATE TABLE IF NOT EXISTS fair_site_records (
    record_id           TEXT PRIMARY KEY,
    fair_id             TEXT NOT NULL,
    company             TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'photo',
    photo_path          TEXT NOT NULL DEFAULT '',
    raw_text            TEXT NOT NULL DEFAULT '',
    review_status       TEXT NOT NULL DEFAULT 'raw',
    approved_facts_json TEXT NOT NULL DEFAULT '[]',
    ocr_text            TEXT NOT NULL DEFAULT '',
    ocr_status          TEXT NOT NULL DEFAULT 'none',
    created_at          TEXT NOT NULL,
    reviewed_at         TEXT NOT NULL DEFAULT '',
    reviewed_by         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_site_fair ON fair_site_records(fair_id);
CREATE INDEX IF NOT EXISTS idx_site_company ON fair_site_records(company);
"""

KEY_FIELDS = ["薪资", "住宿", "作息", "工作地", "职责"]
# 审核只放行这五项标准字段；同一含义的写法先归一，避免「城市」和「工作地」
# 在覆盖度与历史展示里各算一项。
FIELD_ALIASES = {
    "城市": "工作地", "工作城市": "工作地", "工作地点": "工作地", "地点": "工作地",
    "工资": "薪资", "待遇": "薪资", "月薪": "薪资",
}


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _warn(msg):
    """历史查询失败要留痕，不能静默当成「没有历史」。"""
    print("[历史] %s" % msg, file=sys.stderr)


def _ensure(con):
    con.executescript(DDL)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(fair_site_records)")}
    for name, ddl in (("ocr_text", "TEXT NOT NULL DEFAULT ''"),
                      ("ocr_status", "TEXT NOT NULL DEFAULT 'none'"),
                      ("reviewed_by", "TEXT NOT NULL DEFAULT ''")):
        if name not in cols:
            con.execute("ALTER TABLE fair_site_records ADD COLUMN %s %s" % (name, ddl))


def _clean_facts(facts):
    out = []
    for f in facts or []:
        if not isinstance(f, dict):
            continue
        field = str(f.get("field") or "").strip()
        value = str(f.get("value") or "").strip()
        field = FIELD_ALIASES.get(field, field)
        if field in KEY_FIELDS and value:
            out.append({"field": field, "value": value})
    return out


def save_record(fair_id, company, kind="photo", photo_path="", raw_text=""):
    """本场记录先以 raw 落库，返回 record_id。"""
    fair_id = str(fair_id or "").strip()
    company = str(company or "").strip()
    if not fair_id or not company:
        raise ValueError("fair_id 和 company 不能为空")
    rid = "SR-" + time.strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]
    with repository.connect(DB or None) as con:
        _ensure(con)
        con.execute(
            "INSERT INTO fair_site_records"
            "(record_id,fair_id,company,kind,photo_path,raw_text,review_status,"
            "approved_facts_json,created_at,reviewed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (rid, fair_id, company, str(kind or "photo"), str(photo_path or ""),
             str(raw_text or ""), "raw", "[]", _now(), ""))
    return rid


def approve(record_id, facts, reviewer=""):
    """赛后审核：字段级通过，写入 approved_facts_json。"""
    clean = _clean_facts(facts)
    if not clean:
        raise ValueError("至少需要一个可采纳的标准字段（薪资/住宿/作息/工作地/职责）")
    with repository.connect(DB or None) as con:
        _ensure(con)
        n = con.execute(
            "UPDATE fair_site_records SET review_status='approved',"
            " approved_facts_json=?, reviewed_at=?, reviewed_by=? WHERE record_id=?",
            (json.dumps(clean, ensure_ascii=False), _now(), str(reviewer or ""),
             record_id)).rowcount
    return n or 0


def reject(record_id, reviewer=""):
    with repository.connect(DB or None) as con:
        _ensure(con)
        n = con.execute(
            "UPDATE fair_site_records SET review_status='rejected', reviewed_at=?,"
            " reviewed_by=? WHERE record_id=?",
            (_now(), str(reviewer or ""), record_id)).rowcount
    return n or 0


def set_ocr(record_id, status, text=None):
    """OCR 结果回写。text=None 只改状态；识别失败也留状态，不写假文字。"""
    with repository.connect(DB or None) as con:
        _ensure(con)
        if text is None:
            con.execute("UPDATE fair_site_records SET ocr_status=? WHERE record_id=?",
                        (str(status), record_id))
        else:
            con.execute("UPDATE fair_site_records SET ocr_status=?, ocr_text=? WHERE record_id=?",
                        (str(status), str(text), record_id))


def get(record_id):
    with repository.connect(DB or None) as con:
        _ensure(con)
        r = con.execute(
            "SELECT * FROM fair_site_records WHERE record_id=?", (record_id,)).fetchone()
        return dict(r) if r is not None else None


def coverage(fair_id=""):
    """按已审核字段算信息覆盖。raw 永远不计入。"""
    rows = list_records(status="approved", fair_id=fair_id or None)
    items = {}
    for r in rows:
        try:
            facts = json.loads(r.get("approved_facts_json") or "[]")
        except Exception:
            continue
        facts = _clean_facts(facts)
        if not facts:
            continue
        bucket = items.setdefault(r["company"], {"company": r["company"], "fields": {},
                                                 "records": 0})
        bucket["records"] += 1
        for f in facts:
            bucket["fields"].setdefault(f["field"], f["value"])
    return {"key_fields": list(KEY_FIELDS), "items": list(items.values())}


def list_records(status=None, fair_id=None):
    """审核队列：默认只列 raw；传 status='' 列全部。"""
    sql = "SELECT * FROM fair_site_records"
    cond, args = [], []
    if status:
        cond.append("review_status=?")
        args.append(status)
    if fair_id:
        cond.append("fair_id=?")
        args.append(fair_id)
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY created_at DESC"
    try:
        with repository.connect(DB or None) as con:
            _ensure(con)
            return [dict(r) for r in con.execute(sql, tuple(args))]
    except Exception:
        return []


def history_map(exclude_fair_id=""):
    """已审核事实按企业聚合，只取目录放行的历史来源。

    来源必须同批次 + 同城 + 同学校组，且已结束、早于本场；场次日期只认目录
    held_on，绝不拿 reviewed_at 兜底。判定在 fair_search.history_sources，
    这里只负责取 approved 记录。表不存在 / 无合法来源 → 空字典。
    """
    exclude_fair_id = str(exclude_fair_id or "").strip()
    try:
        import fair_search
        src = fair_search.history_sources(exclude_fair_id)
    except Exception as exc:
        _warn("来源判定失败：%s" % exc)
        return {}
    items = {x["fair_id"]: x for x in (src.get("items") or [])}
    if not src.get("ok") or not items:
        return {}
    try:
        with repository.connect(DB or None) as con:
            _ensure(con)
            marks = ",".join("?" * len(items))
            rows = con.execute(
                "SELECT record_id,fair_id,company,kind,photo_path,raw_text,"
                "approved_facts_json"
                " FROM fair_site_records WHERE review_status='approved'"
                " AND fair_id IN (%s) ORDER BY fair_id DESC, created_at DESC" % marks,
                tuple(items)).fetchall()
    except Exception as exc:
        _warn("读取已审核记录失败：%s" % exc)
        return {}

    out = {}
    for r in rows:
        ev = items.get(r["fair_id"]) or {}
        date = str(ev.get("held_on") or "")
        if not date:
            continue
        name = str(ev.get("name") or r["fair_id"])
        try:
            facts = json.loads(r["approved_facts_json"] or "[]")
        except Exception:
            continue
        facts = _clean_facts(facts)
        if not facts:
            continue
        has_photo = r["kind"] == "photo" or bool(str(r["photo_path"] or "").strip())
        has_text = bool(str(r["raw_text"] or "").strip())
        if has_photo and has_text:
            src_label = "现场照片与文字"
        elif has_photo:
            src_label = "现场照片"
        elif has_text:
            src_label = "现场文字"
        else:
            src_label = "现场记录"
        source = date + " " + name + " · " + src_label
        bucket = out.setdefault(r["company"], [])
        for f in facts:
            bucket.append({
                "field": f["field"], "value": f["value"], "source": source,
                "event_id": r["fair_id"], "event_date": date,
                "event_name": name,
            })
    return out


def attach_history(rows, exclude_fair_id=""):
    """排序完成后挂历史证据；只动 history 键，不碰 score/rank/state。

    每次都先清掉旧 history：审核撤销、来源变更后复用同一批 rows 时，
    旧证据不能残留在页面上；重复调用也不会追加成两份。
    """
    rows = rows or []
    for r in rows:
        r.pop("history", None)
    hist = history_map(exclude_fair_id)
    if not hist:
        return 0
    n = 0
    for r in rows:
        got = hist.get(str(r.get("name") or "").strip())
        if got:
            r["history"] = got
            n += 1
    return n
