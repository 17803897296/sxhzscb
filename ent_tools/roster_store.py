# -*- coding: utf-8 -*-
"""参会企业名单的落库（2026-11-18）。

**为什么需要它**：企业端导入名单后，那 132 个名字一直只活在浏览器的
`localStorage` 里（`match.js` 只 `setItem`、从来不读回来），服务端一无所知。
于是点「去匹配端看排行」，匹配端读的仍是上一份 payload（145 家全库的排行），
而不是「这场双选会名单里的企业」——「现在匹配池里共 132 家」那句话是许空头支票。

落库后：`fair_bridge.build()` 按名单过滤榜单，匹配端与报告页看到的就是
「这场会的企业」。没抓到岗位 / 没进榜的名单企业不凭空消失，进 payload 的
`roster.missing` 里逐条给原因。

表按 `fair_id` 存，不同画像/场次互不覆盖；空名单 = 不按名单过滤（回到全库口径），
所以冷克隆、CI 构建（种子里没有这张表）行为与改动前逐字节一致。
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time

import repository

DDL = """
CREATE TABLE IF NOT EXISTS fair_roster (
    fair_id        TEXT NOT NULL,
    name           TEXT NOT NULL,
    note           TEXT,
    created_at     TEXT,
    booth          TEXT,
    headcount      INTEGER,
    application    TEXT,
    positions_json TEXT,
    PRIMARY KEY (fair_id, name)
)
"""

POSITIONS_SCHEMA = 1
_PLACEHOLDER_MARKS = ("详见", "简章")
_GENERIC_WORDS = ("管培", "培训生", "储备干部", "储干", "储备生", "轮岗",
                  "校招生", "见习")
_BASE_COLS = ("fair_id", "name", "note", "created_at")
_META_COLS = ("booth", "headcount", "application")


def schema_status():
    """只读探测 fair_roster 结构能力；不建表、不改表。"""
    cols = repository.columns(repository.LIVE_DB, "fair_roster") \
        if repository.table_exists(repository.LIVE_DB, "fair_roster") else []
    if not cols:
        return {"state": "missing_table", "columns": [], "positions": False,
                "meta": False, "base": False}
    colset = set(cols)
    base = all(c in colset for c in _BASE_COLS)
    positions = "positions_json" in colset
    meta = all(c in colset for c in _META_COLS)
    if not base:
        state = "unexpected_schema"
    elif not positions:
        state = "legacy_table"
    else:
        state = "ready"
    return {"state": state, "columns": cols, "positions": positions,
            "meta": meta, "base": base}


def migrate_schema():
    """显式迁移入口：仅授权写路径调用；返回迁移后的只读结构快照。"""
    with repository.connect() as con:
        _ensure(con)
    return schema_status()


def event_status(fair_id):
    """显式场次身份判定：unregistered / no_roster / roster_no_positions / ready。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return {"fair_id": "", "registered": False, "names": 0,
                "positions": 0, "state": "unregistered"}
    registered = has_event(fair_id)
    names = get_names(fair_id)
    pos = get_positions(fair_id) if names else {}
    if not registered:
        state = "unregistered"
    elif not names:
        state = "no_roster"
    elif not pos:
        state = "roster_no_positions"
    else:
        state = "ready"
    mode = job_mode(fair_id) if state == "ready" else ""
    return {"fair_id": fair_id, "registered": registered, "names": len(names),
            "positions": len(pos), "state": state,
            "job_mode": mode, "allow_infer": mode == "archive_infer",
            "schema": schema_status()["state"]}


def _ensure(con):
    con.execute(DDL)
    cols = {r[1] for r in con.execute("PRAGMA table_info(fair_roster)")}
    for name, ddl in (("booth", "TEXT"), ("headcount", "INTEGER"),
                      ("application", "TEXT"), ("positions_json", "TEXT")):
        if name not in cols:
            con.execute("ALTER TABLE fair_roster ADD COLUMN %s %s" % (name, ddl))


def _paired_brackets(text):
    """返回成对括号的位置集合；未闭合的左括号视为普通字符，不吞掉后续岗位。"""
    stack, paired = [], set()
    for i, ch in enumerate(text):
        if ch in "（(":
            stack.append(i)
        elif ch in "）)" and stack:
            oi = stack.pop()
            paired.add(oi)
            paired.add(i)
    return paired


def split_positions(raw):
    """按顶层逗号拆分岗位原文；括号内的逗号/顿号/斜杠/英文缩写原样保留。"""
    text = "" if raw is None else str(raw)
    paired = _paired_brackets(text)
    out, buf, depth = [], [], 0
    for i, ch in enumerate(text):
        if ch in "（(" and i in paired:
            depth += 1
            buf.append(ch)
        elif ch in "）)" and i in paired:
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch in ",，" and depth == 0:
            item = "".join(buf).strip(" \t\r\n,，;；")
            if item:
                out.append(item)
            buf = []
        else:
            buf.append(ch)
    item = "".join(buf).strip(" \t\r\n,，;；")
    if item:
        out.append(item)
    return out


def _job_title(raw):
    s = html.unescape(str(raw or ""))
    s = re.sub(r"[\u3000\s]+", " ", s).strip()
    return s.strip(" \t\r\n,，;；")


def is_placeholder_title(title):
    t = str(title or "")
    return bool(t) and any(k in t for k in _PLACEHOLDER_MARKS)


def is_generic_title(title):
    t = str(title or "")
    return bool(t) and any(k in t for k in _GENERIC_WORDS)


def _source_tag(source, fair_id):
    src = source if isinstance(source, dict) else {}
    z = str(src.get("zphid") or "").strip()
    return ("24365:%s" % z) if z else ("roster:%s" % (fair_id or src.get("event_id") or ""))


def _clean_num(v):
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s in ("-", "—", "无") else s


_ID_KEYS = ("event_id", "fair_id", "source_event_id")


def _source_identity_errors(src, fair_id, label=""):
    if not isinstance(src, dict):
        return []
    errs, vals = [], {}
    for k in ("event_id", "fair_id"):
        v = str(src.get(k) or "").strip()
        if v:
            vals[k] = v
            if fair_id and v != fair_id:
                errs.append("%s来源 %s=%s 与目标场次 %s 不一致"
                            % (label, k, v, fair_id))
    if len(set(vals.values())) > 1:
        errs.append("%s来源内部场次标识不一致：%s" % (label, vals))
    return errs


def _direct_identity_errors(obj, fair_id, label=""):
    if not isinstance(obj, dict):
        return []
    return _source_identity_errors(
        {k: obj.get(k) for k in _ID_KEYS if obj.get(k) not in (None, "")},
        fair_id, label)


def record_identity_errors(fair_id, rec):
    """读取侧复用写入口同一套场次身份校验。"""
    fair_id = str(fair_id or "").strip()
    return _record_identity_errors(rec, fair_id, require_source=False)


def _row_identity_errors(row, fair_id, label=""):
    errs = []
    if isinstance(row, dict):
        errs.extend(_source_identity_errors(row.get("source"), fair_id, label))
        errs.extend(_direct_identity_errors(row, fair_id, label))
    return errs


def _record_identity_errors(rec, fair_id, label="", require_source=False):
    errs = []
    if not isinstance(rec, dict):
        return ["%s预制岗位记录不是对象" % label]
    src = rec.get("source")
    src_ok = False
    if isinstance(src, dict):
        errs.extend(_source_identity_errors(src, fair_id, label))
        svals = [str(src.get(k) or "").strip()
                 for k in ("event_id", "fair_id")
                 if str(src.get(k) or "").strip()]
        src_ok = bool(svals) and all(v == fair_id for v in svals)
    elif src is not None:
        errs.append("%s预制岗位记录 source 不是对象" % label)
    if require_source and not src_ok:
        errs.append("%s预制岗位记录缺少可验证的同场来源（source.event_id/fair_id）"
                    % label)
    for k in _ID_KEYS:
        v = str(rec.get(k) or "").strip()
        if v and v != fair_id:
            errs.append("%s预制岗位记录 %s=%s 与目标场次 %s 不一致"
                        % (label, k, v, fair_id))
    for field in ("jobs", "placeholders"):
        for item in rec.get(field) or []:
            if not isinstance(item, dict):
                continue
            errs.extend(_source_identity_errors(item.get("source"), fair_id,
                                                label + field + " "))
            errs.extend(_direct_identity_errors(item, fair_id,
                                                label + field + " "))
    for ln in rec.get("raw_lines") or []:
        if isinstance(ln, dict):
            errs.extend(_row_identity_errors(ln, fair_id, label + "raw_lines "))
    return errs


def _row_no(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _merge_lines(name, lines, source, fair_id):
    src = dict(source or {})
    if fair_id and not src.get("event_id"):
        src["event_id"] = fair_id
    if fair_id and not src.get("fair_id"):
        src["fair_id"] = fair_id
    tag = _source_tag(src, fair_id)
    ordered = sorted(lines, key=lambda x: (_row_no(x.get("source_row")),
                                           str(x.get("raw") or "")))
    raw_lines, jobs, placeholders = [], [], []
    generic = []
    by_title = {}
    for line in ordered:
        raw = str(line.get("raw") or "")
        srow = _row_no(line.get("source_row"))
        raw_lines.append({"source_row": srow, "raw": raw,
                          "booth": line.get("booth") or "",
                          "headcount": line.get("headcount") or "",
                          "zws": line.get("zws") or ""})
        for idx, item in enumerate(split_positions(raw), 1):
            title = _job_title(item)
            if not title:
                continue
            if is_placeholder_title(title):
                placeholders.append({"title": title, "raw": item,
                                     "source": tag, "source_row": srow,
                                     "source_line": idx})
                continue
            kind = "generic" if is_generic_title(title) else "named"
            key = title.casefold()
            if key in by_title:
                rec = by_title[key]
                if srow not in rec["source_rows"]:
                    rec["source_rows"].append(srow)
                continue
            rec = {"title": title, "raw": item, "kind": kind,
                   "source": tag, "source_row": srow, "source_rows": [srow],
                   "source_line": idx}
            by_title[key] = rec
            jobs.append(rec)
            if kind == "generic" and title not in generic:
                generic.append(title)
    conflicts = []
    for field in ("booth", "headcount", "zws"):
        vals, srows = [], []
        for line in ordered:
            v = _clean_num(line.get(field))
            if not v:
                continue
            if v not in vals:
                vals.append(v)
            srows.append(_row_no(line.get("source_row")))
        if len(vals) > 1:
            conflicts.append({"field": field, "values": vals,
                              "source_rows": srows})
    raw_join, seen_raw = [], set()
    for line in ordered:
        r = str(line.get("raw") or "")
        if r not in seen_raw:
            seen_raw.add(r)
            raw_join.append(r)
    meta = {}
    for field in ("booth", "headcount", "zws"):
        meta[field] = next((_clean_num(l.get(field)) for l in ordered
                            if _clean_num(l.get(field))), "")
    return {
        "schema": POSITIONS_SCHEMA,
        "name": name,
        "source": src,
        "raw": "\n".join(raw_join),
        "raw_lines": raw_lines,
        "jobs": jobs,
        "placeholders": placeholders,
        "generic": generic,
        "conflicts": conflicts,
        "meta": meta,
        "line_count": len(raw_lines),
    }


def _canon_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _row_as_position_line(row, idx):
    raw = row.get("positions") if "positions" in row else row.get("raw", "")
    srow = row.get("source_row")
    return {
        "name": str(row.get("name") or row.get("company") or "").strip(),
        "source_row": _row_no(srow, idx + 1) if srow not in (None, "") else idx + 1,
        "raw": "" if raw is None else str(raw),
        "booth": str(row.get("booth") or "").strip(),
        "headcount": row.get("headcount"),
        "zws": row.get("zws"),
    }


def build_fair_positions(fair_id, rows, source=None):
    """把原始导入行按企业全名合并成 positions_json 记录（只处理带岗位字段的行）。"""
    fair_id = str(fair_id or "").strip()
    errs = _source_identity_errors(source, fair_id, "顶层")
    for idx, row in enumerate(rows or []):
        errs.extend(_row_identity_errors(row, fair_id, "第%d行 " % (idx + 1)))
    if errs:
        raise ValueError("；".join(dict.fromkeys(errs)))
    grouped = {}
    order = []
    for idx, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        if "positions" not in row and "raw" not in row:
            continue
        line = _row_as_position_line(row, idx)
        name = line.pop("name")
        if not name:
            continue
        if name not in grouped:
            grouped[name] = []
            order.append(name)
        grouped[name].append(line)
    return {name: _merge_lines(name, grouped[name], source, fair_id)
            for name in order}


def _batch_identity_errors(fair_id, positions, source=None):
    errs = _source_identity_errors(source, fair_id, "顶层")
    if isinstance(positions, (list, tuple)):
        for idx, row in enumerate(positions):
            if isinstance(row, dict) and "jobs" in row and "schema" in row:
                errs.extend(_record_identity_errors(
                    row, fair_id, "第%d行 " % (idx + 1), require_source=True))
            else:
                errs.extend(_row_identity_errors(
                    row, fair_id, "第%d行 " % (idx + 1)))
    elif isinstance(positions, dict):
        for name, val in positions.items():
            nm = str(name or "").strip()
            label = "企业[%s] " % nm
            if isinstance(val, list):
                for idx, item in enumerate(val):
                    errs.extend(_row_identity_errors(
                        item, fair_id, label + "第%d项 " % (idx + 1)))
            elif isinstance(val, dict):
                if isinstance(val.get("jobs"), list) and val.get("schema"):
                    errs.extend(_record_identity_errors(
                        val, fair_id, label, require_source=True))
                elif isinstance(val.get("raw_lines"), list):
                    for idx, ln in enumerate(val["raw_lines"]):
                        errs.extend(_row_identity_errors(
                            ln, fair_id, label + "raw_lines第%d项 " % (idx + 1)))
                else:
                    errs.extend(_row_identity_errors(val, fair_id, label))
    return errs


def normalize_positions_input(fair_id, positions, source=None):
    """接受行数组、{企业名: 原文}、{企业名: 记录} 三种输入，统一成记录字典。"""
    if positions is None:
        return {}
    fair_id = str(fair_id or "").strip()
    if not isinstance(positions, (list, tuple, dict)):
        return {}
    errs = _batch_identity_errors(fair_id, positions, source)
    if errs:
        raise ValueError("；".join(dict.fromkeys(errs)))
    if isinstance(positions, (list, tuple)):
        return build_fair_positions(fair_id, list(positions), source)
    out = {}
    rows = []
    for name, val in positions.items():
        nm = str(name or "").strip()
        if not nm:
            continue
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    d = dict(item)
                    d["name"] = nm
                    rows.append(d)
        elif isinstance(val, dict):
            if isinstance(val.get("jobs"), list) and val.get("schema"):
                rec = dict(val)
                src = dict(rec.get("source") or {})
                if fair_id:
                    src.setdefault("event_id", fair_id)
                    src.setdefault("fair_id", fair_id)
                rec["source"] = src
                rec["name"] = nm
                out[nm] = rec
            elif isinstance(val.get("raw_lines"), list):
                for ln in val["raw_lines"]:
                    if isinstance(ln, dict):
                        d = dict(ln)
                        d["name"] = nm
                        d.setdefault("raw", d.get("positions", ""))
                        rows.append(d)
            elif "positions" in val or "raw" in val:
                d = dict(val)
                d["name"] = nm
                rows.append(d)
            else:
                rows.append({"name": nm, "positions": ""})
        else:
            rows.append({"name": nm, "positions": "" if val is None else str(val)})
    out.update(build_fair_positions(fair_id, rows, source))
    return out


def set_names(fair_id, names, notes=None, meta=None, positions=None,
              source=None, preserve_positions=None):
    """整表替换某场名单；返回写入条数。

    meta 按企业名给本场口径：booth / headcount / application。正式场次缺哪项
    就留空，不从别的场次或全局表兜底。演示种子与正式导入都走这一个函数。

    岗位字段语义：
      · positions/source 都不给：保存备注/名单时保留同场同名企业原有岗位；
      · 给了 positions：按提供内容写入（缺项为空，不静默带上旧岗位）；
      · 只给 source（整场正式换版）：旧岗位一律清空，等待新来源补录。
    """
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return 0
    notes = notes or {}
    meta = meta or {}
    clean, seen = [], set()
    for n in names or []:
        s = str(n or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        m = meta.get(s) or {}
        head = m.get("headcount")
        try:
            head = int(head) if head not in (None, "") else None
        except (TypeError, ValueError):
            head = None
        clean.append((fair_id, s, str(notes.get(s) or ""),
                      time.strftime("%Y-%m-%d %H:%M:%S"),
                      str(m.get("booth") or ""), head,
                      str(m.get("application") or "")))
    pos_map = None
    if source is not None:
        serrs = _source_identity_errors(source, fair_id, "顶层")
        if serrs:
            raise ValueError("；".join(dict.fromkeys(serrs)))
    if positions is not None:
        pos_map = normalize_positions_input(fair_id, positions, source)
    elif source is not None:
        pos_map = {}
    preserve = (positions is None and source is None) if preserve_positions is None \
        else bool(preserve_positions) and positions is None
    with repository.connect() as con:
        _ensure(con)
        existing = {}
        if preserve:
            for r in con.execute(
                    "SELECT name,positions_json FROM fair_roster WHERE fair_id=?",
                    (fair_id,)):
                if r[1]:
                    existing[r[0]] = r[1]
        con.execute("DELETE FROM fair_roster WHERE fair_id=?", (fair_id,))
        if clean:
            rows = []
            for item in clean:
                s = item[1]
                pj = None
                if positions is not None:
                    rec = pos_map.get(s)
                    pj = _canon_json(rec) if rec else None
                elif source is not None:
                    pj = None
                elif preserve:
                    pj = existing.get(s)
                rows.append(tuple(item) + (pj,))
            con.executemany(
                "INSERT OR REPLACE INTO fair_roster(fair_id,name,note,created_at,"
                "booth,headcount,application,positions_json) VALUES (?,?,?,?,?,?,?,?)",
                rows)
    return len(clean)


def _safe_positions_rows(fair_id):
    schema = schema_status()
    if not schema["positions"] or not schema["base"]:
        return []
    with repository.connect() as con:
        return [(r[0], r[1]) for r in con.execute(
            "SELECT name,positions_json FROM fair_roster WHERE fair_id=?"
            " ORDER BY rowid", (fair_id,))]


def positions_read(fair_id):
    """只读读取本场岗位记录及坏行清单；不建表、不改表。"""
    fair_id = str(fair_id or "").strip()
    schema = schema_status()
    out, corrupt = {}, []
    if not fair_id or not schema["positions"] or not schema["base"]:
        return {"state": schema["state"], "records": out, "corrupt": corrupt}
    for name, pj in _safe_positions_rows(fair_id):
        if not pj:
            continue
        try:
            obj = json.loads(pj)
        except Exception as exc:
            print("[roster] positions_json 解析失败：%s/%s：%s"
                  % (fair_id, name, str(exc)[:80]))
            corrupt.append(name)
            continue
        if isinstance(obj, dict):
            out[name] = obj
        else:
            corrupt.append(name)
    return {"state": schema["state"], "records": out, "corrupt": corrupt}


def get_positions(fair_id):
    """本场名单岗位记录：{企业全名: positions_json 对象}。"""
    return positions_read(fair_id)["records"]


def job_mode(fair_id):
    """本场岗位来源模式：有合法岗位记录时按来源 origin 区分。

    - archive_infer：合法记录全部来自企业档案（source.origin=company_jobs），
      本场没有公布岗位原文，允许档案岗位与推断岗位参与推荐并标来源；
    - event_jobs：其余有岗位记录的情形（本场公布岗位原文），推断新增岗位为 0；
    - ""：无合法岗位记录，由调用方按旧规则/资料待补处理。
    """
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return ""
    read = positions_read(fair_id)
    records = read.get("records") or {}
    if not records:
        return ""
    origins = []
    for _name, rec in records.items():
        if record_identity_errors(fair_id, rec):
            continue
        src = rec.get("source") if isinstance(rec.get("source"), dict) else {}
        origins.append(str(src.get("origin") or "").strip())
    if not origins:
        return ""
    return "archive_infer" if all(o == "company_jobs" for o in origins) else "event_jobs"


def positions_fp(fair_id):
    """本场名单岗位内容指纹（只看企业名与岗位记录，不看纯备注）。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return ""
    schema = schema_status()
    items = []
    for name, pj in _safe_positions_rows(fair_id):
        if not pj:
            continue
        try:
            obj = json.loads(pj)
            canon = _canon_json(obj)
        except Exception:
            canon = str(pj)
        items.append([name, canon])
    payload = {"schema": schema["state"], "items": items}
    return hashlib.blake2b(_canon_json(payload).encode("utf-8"),
                           digest_size=12).hexdigest()


def meta_fp(fair_id):
    """本场展位/人数/投递方式指纹（参与排序同分档，变动也应重算）。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return ""
    schema = schema_status()
    if not schema["meta"] or not schema["base"]:
        items = []
    else:
        with repository.connect() as con:
            rows = con.execute(
                "SELECT name,booth,headcount,application FROM fair_roster"
                " WHERE fair_id=? ORDER BY rowid", (fair_id,)).fetchall()
        items = [[r[0], r[1] or "", r[2], r[3] or ""] for r in rows]
    payload = {"schema": schema["state"], "items": items}
    return hashlib.blake2b(_canon_json(payload).encode("utf-8"),
                           digest_size=12).hexdigest()


def _event_check(fair_id):
    """已登记场次表存在时，拒绝把未登记场次当成有效场次回填/校验。"""
    if not repository.table_exists(repository.LIVE_DB, "events"):
        return ""
    if has_event(fair_id):
        return ""
    return "场次未登记：%s" % fair_id


def _prepared_backfill(fair_id, rows, source):
    if source is not None:
        serrs = _source_identity_errors(source, fair_id, "顶层")
        if serrs:
            raise ValueError("；".join(dict.fromkeys(serrs)))
    ev_err = _event_check(fair_id)
    if ev_err:
        raise ValueError(ev_err)
    pos_map = normalize_positions_input(fair_id, rows, source)
    if isinstance(source, dict):
        src = dict(source)
        if not src.get("event_id"):
            src["event_id"] = fair_id
        if not src.get("fair_id"):
            src["fair_id"] = fair_id
        for rec in pos_map.values():
            if isinstance(rec.get("source"), dict):
                rec["source"].setdefault("event_id", fair_id)
                rec["source"].setdefault("fair_id", fair_id)
    return pos_map


def backfill_positions(fair_id, rows, source=None, strict=False):
    """补录本场岗位：只按 fair_id + 企业全名更新已匹配名单行，不动其他列/其他表。"""
    fair_id = str(fair_id or "").strip()
    summary = {"ok": True, "fair_id": fair_id, "updated": 0, "unchanged": 0,
               "updated_names": [], "unmatched": [], "conflicts": [],
               "source": dict(source) if isinstance(source, dict) else {}}
    if not fair_id:
        raise ValueError("缺 fair_id")
    pos_map = _prepared_backfill(fair_id, rows, source)
    with repository.connect() as con:
        _ensure(con)
        cur_rows = {r[0]: r[1] for r in con.execute(
            "SELECT name,positions_json FROM fair_roster WHERE fair_id=?",
            (fair_id,))}
        unmatched = [n for n in pos_map if n not in cur_rows]
        if strict and unmatched:
            raise ValueError("有 %d 家企业不在本场名单中：%s"
                             % (len(unmatched), "、".join(unmatched[:5])))
        summary["unmatched"] = unmatched
        for name, rec in pos_map.items():
            if rec.get("conflicts"):
                summary["conflicts"].append({"name": name,
                                             "conflicts": rec["conflicts"]})
            if name not in cur_rows:
                continue
            new_json = _canon_json(rec)
            old_raw = cur_rows[name]
            same = False
            if old_raw:
                try:
                    same = _canon_json(json.loads(old_raw)) == new_json
                except Exception:
                    same = False
            if same:
                summary["unchanged"] += 1
                continue
            cur = con.execute(
                "UPDATE fair_roster SET positions_json=?"
                " WHERE fair_id=? AND name=?", (new_json, fair_id, name))
            if cur.rowcount:
                summary["updated"] += 1
                summary["updated_names"].append(name)
    return summary


def preview_backfill(fair_id, rows, source=None):
    """只读补录差异预览：不建表、不写库。"""
    fair_id = str(fair_id or "").strip()
    out = {"ok": True, "fair_id": fair_id, "errors": [],
           "updates": [], "unchanged": [], "unmatched": [],
           "missing_in_import": [], "conflicts": [], "duplicates": []}
    if not fair_id:
        out["errors"].append("缺 fair_id")
        out["ok"] = False
        return out
    try:
        pos_map = _prepared_backfill(fair_id, rows, source)
    except Exception as exc:
        out["errors"].append(str(exc))
        out["ok"] = False
        return out
    cur_rows = dict(_safe_positions_rows(fair_id))
    cur_names = list(cur_rows.keys())
    if rows is None:
        out["errors"].append("缺导入行")
    out["unmatched"] = [n for n in pos_map if n not in cur_rows]
    out["missing_in_import"] = [n for n in cur_names if n not in pos_map]
    if isinstance(rows, list):
        counts = {}
        for r in rows:
            if isinstance(r, dict):
                nm = str(r.get("name") or r.get("company") or "").strip()
                if nm:
                    counts[nm] = counts.get(nm, 0) + 1
        out["duplicates"] = [{"name": n, "rows": c}
                             for n, c in counts.items() if c > 1]
    for name, rec in pos_map.items():
        if rec.get("conflicts"):
            out["conflicts"].append({"name": name, "conflicts": rec["conflicts"]})
        if name not in cur_rows:
            continue
        old_raw = cur_rows[name]
        new_json = _canon_json(rec)
        same = False
        if old_raw:
            try:
                same = _canon_json(json.loads(old_raw)) == new_json
            except Exception:
                same = False
        if same:
            out["unchanged"].append(name)
        else:
            old_jobs = []
            if old_raw:
                try:
                    old_jobs = [j.get("title") for j in
                                (json.loads(old_raw).get("jobs") or [])]
                except Exception:
                    old_jobs = []
            out["updates"].append({
                "name": name,
                "old_jobs": old_jobs,
                "new_jobs": [j.get("title") for j in rec.get("jobs") or []],
                "placeholders": [p.get("title") for p in rec.get("placeholders") or []],
                "conflicts": rec.get("conflicts") or [],
            })
    return out


def validate_import(fair_id, rows, source=None, expected=None,
                    current_names=None):
    """只读校验+差异预览：核对场次来源、企业集合、岗位覆盖，绝不写库。"""
    fair_id = str(fair_id or "").strip()
    errors, warnings = [], []
    exp = expected if isinstance(expected, dict) else {}
    src = source if isinstance(source, dict) else {}
    if not fair_id:
        errors.append("缺 fair_id")
    else:
        ev_err = _event_check(fair_id)
        if ev_err:
            errors.append(ev_err)
    ev = str(src.get("event_id") or src.get("fair_id") or "").strip()
    if ev and ev != fair_id:
        errors.append("来源场次 %s 与目标场次 %s 不一致" % (ev, fair_id))
    identity_errors = _batch_identity_errors(fair_id, rows, source)
    errors.extend(identity_errors)
    for k in ("zphid", "name", "starts_at", "ends_at", "school", "xxdm"):
        sv = src.get(k)
        xv = exp.get(k)
        if xv not in (None, ""):
            if sv in (None, ""):
                errors.append("来源缺少字段 %s，无法核对场次映射" % k)
            elif str(sv) != str(xv):
                errors.append("来源字段 %s 与场次映射不一致：%s ≠ %s"
                              % (k, str(sv)[:40], str(xv)[:40]))
    if rows is None or not isinstance(rows, (list, tuple)):
        errors.append("导入行必须是数组")
        rows = []
    if not rows:
        errors.append("导入行为空")
    bad_rows = [i + 1 for i, r in enumerate(rows)
                if not isinstance(r, dict) or not str(r.get("name") or "").strip()]
    if bad_rows:
        errors.append("以下行缺企业名：%s" % bad_rows[:10])
    pos_map = {}
    if not identity_errors:
        try:
            pos_map = build_fair_positions(fair_id, rows, source)
        except ValueError as exc:
            errors.append(str(exc))
    total = exp.get("total")
    if total not in (None, ""):
        try:
            if len(rows) != int(total):
                warnings.append("原始行数 %d ≠ 场次声明 total %s" % (len(rows), total))
        except (TypeError, ValueError):
            warnings.append("场次声明 total 不是数字：%s" % str(total)[:20])
    names = list(pos_map.keys())
    if current_names is None:
        cur_list = get_names(fair_id)
    else:
        cur_list = [str(x).strip() for x in current_names
                    if str(x or "").strip()]
    cur = set(cur_list)
    added = [n for n in names if n not in cur]
    removed = [n for n in cur_list if n not in set(names)]
    counts = {}
    for r in rows:
        if isinstance(r, dict):
            nm = str(r.get("name") or "").strip()
            if nm:
                counts[nm] = counts.get(nm, 0) + 1
    duplicates = [{"name": n, "rows": c} for n, c in counts.items() if c > 1]
    conflicts = [{"name": n, "conflicts": rec["conflicts"]}
                 for n, rec in pos_map.items() if rec.get("conflicts")]
    placeholders = [{"name": n, "placeholders": [p.get("title") for p in rec["placeholders"]]}
                    for n, rec in pos_map.items() if rec.get("placeholders")]
    with_positions = sum(1 for rec in pos_map.values()
                         if rec.get("jobs") or rec.get("placeholders"))
    empty_names = [n for n, rec in pos_map.items()
                   if not str(rec.get("raw") or "").strip()]
    if duplicates:
        warnings.append("同企业多行已按来源合并去重：%d 家" % len(duplicates))
    if conflicts:
        warnings.append("展位/人数冲突已留核对记录（未相加）：%d 家" % len(conflicts))
    if empty_names:
        warnings.append("无岗位文本企业：%d 家" % len(empty_names))
    return {
        "ok": not errors, "fair_id": fair_id,
        "raw_rows": len(rows), "unique_companies": len(names),
        "with_positions": with_positions,
        "with_jobs": sum(1 for rec in pos_map.values() if rec.get("jobs")),
        "with_placeholders": len(placeholders),
        "empty_positions": empty_names,
        "duplicates": duplicates,
        "conflicts": conflicts,
        "placeholders": placeholders,
        "added": added, "removed": removed,
        "errors": errors, "warnings": warnings,
    }


def get_names(fair_id):
    """名单里的企业名（按写入顺序）。表不存在 → 空列表；结构异常如实报错。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return []
    schema = schema_status()
    if schema["state"] == "missing_table":
        return []
    if not schema["base"]:
        raise RuntimeError("fair_roster 表缺少基础列：%s" % schema["columns"])
    with repository.connect() as con:
        rows = con.execute(
            "SELECT name FROM fair_roster WHERE fair_id=? ORDER BY rowid",
            (fair_id,)).fetchall()
    return [r[0] for r in rows]


def has_event(fair_id):
    """fair_id 是否是已登记的正式场次（events 表里有这一行）。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return False
    if not repository.table_exists(repository.LIVE_DB, "events"):
        return False
    with repository.connect() as con:
        return con.execute(
            "SELECT 1 FROM events WHERE event_id=? LIMIT 1", (fair_id,)
        ).fetchone() is not None


def get_meta(fair_id):
    """本场名单携带的展位/人数/投递方式：{name: {booth,headcount,application}}。只读。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return {}
    schema = schema_status()
    if not schema["meta"] or not schema["base"]:
        return {}
    out = {}
    with repository.connect() as con:
        for name, booth, head, app in con.execute(
                "SELECT name,booth,headcount,application FROM fair_roster"
                " WHERE fair_id=?", (fair_id,)):
            if booth or head is not None or app:
                out[name] = {"booth": booth or "", "headcount": head,
                             "application": app or ""}
    return out


def get_notes(fair_id):
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return {}
    schema = schema_status()
    if schema["state"] == "missing_table":
        return {}
    if not schema["base"]:
        raise RuntimeError("fair_roster 表缺少基础列：%s" % schema["columns"])
    with repository.connect() as con:
        return {n: (note or "") for n, note in con.execute(
            "SELECT name, note FROM fair_roster WHERE fair_id=?", (fair_id,))}


def clear(fair_id):
    """显式写路径：允许建立/迁移表后清空本场。"""
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return 0
    with repository.connect() as con:
        _ensure(con)
        n = con.execute("DELETE FROM fair_roster WHERE fair_id=?", (fair_id,)).rowcount
    return n or 0
