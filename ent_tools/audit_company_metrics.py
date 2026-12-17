# -*- coding: utf-8 -*-
"""企业搜索全指标只读审计：覆盖率 + 口径一致性 + 缺口清单。

只读 sqlite（经 repository.connect），不写库、不联网、不生成页面。

用法：
    python -X utf8 audit_company_metrics.py --enrich-db path/to/fair2026_enrich.db \
        --out report.json --md report.md
    python -X utf8 audit_company_metrics.py --enrich-db ... --jobs-db .../careersafari.db
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import company_metrics as M  # noqa: E402
import repository  # noqa: E402

CORE_EVIDENCE_FIELDS = frozenset((
    "city", "province", "nature", "industry", "scale_tier", "work_cities",
    "segment", "segment_leader", "segment_source_url", "segment_leader_url",
    "rank_hits", "rank_tier", "rank_dim", "industry_rank_label", "industry_recheck",
    "growth_tier", "growth_hits", "growth_note", "growth_evidence_url",
    "ind_code", "ind_conf", "ind_why", "intro", "tags", "biz_scope", "bizEvidence",
    "matched_jobs", "inferred_jobs",
))

CHECK_EVIDENCE_FIELDS = ("industry_rank_label", "segment_leader", "growth_tier",
                         "rank_tier", "rank_checked", "non_enterprise")


def _require_file(path, label):
    p = os.path.abspath(path)
    if not os.path.isfile(p):
        raise SystemExit("%s 不存在：%s" % (label, p))
    return p


def load_enrich_rows(path):
    try:
        with repository.connect_ro(path) as con:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "companies" not in tables:
                raise SystemExit("companies 表不存在：%s" % path)
            cols = [r[1] for r in con.execute("PRAGMA table_info(companies)")]
            companies = [dict(r) for r in con.execute("SELECT * FROM companies")]
            evidence = []
            if "evidence" in tables:
                ev_cols = {r[1] for r in con.execute("PRAGMA table_info(evidence)")}
                if {"company", "field", "value"}.issubset(ev_cols):
                    evidence = [dict(r) for r in con.execute("SELECT * FROM evidence")]
    except SystemExit:
        raise
    except Exception as exc:
        raise SystemExit("无法只读打开 enrich DB（不存在/空文件/损坏）：%s：%s"
                         % (path, str(exc)[:160]))
    return cols, companies, evidence


def load_jobs(path):
    parse_errors = []
    try:
        with repository.connect_ro(path) as con:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "company_jobs" not in tables:
                raise SystemExit("company_jobs 表不存在：%s" % path)
            rows = [dict(r) for r in con.execute(
                "SELECT name, item_json FROM company_jobs ORDER BY name")]
    except SystemExit:
        raise
    except Exception as exc:
        raise SystemExit("无法只读打开 jobs DB（不存在/空文件/损坏）：%s：%s"
                         % (path, str(exc)[:160]))
    out = {}
    for row in rows:
        nm = str(row.get("name") or "").strip()
        raw = row.get("item_json")
        try:
            item = json.loads(raw or "{}")
        except Exception as exc:
            parse_errors.append({"name": nm, "error": str(exc)[:120]})
            continue
        if not isinstance(item, dict):
            parse_errors.append({"name": nm, "error": "item_json 不是对象"})
            continue
        out[str(nm or item.get("name") or "").strip()] = item
    return out, parse_errors


def load_sessions(roster_db, profiled_names, all_names):
    """分场名单覆盖：只读 events/fair_roster，缺表则明确标不可用。"""
    if not roster_db:
        return {"available": False, "reason": "未提供场次名单库", "sessions": []}
    try:
        with repository.connect_ro(roster_db) as con:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "events" not in tables:
                return {"available": False, "reason": "events 表不存在", "sessions": []}
            if "fair_roster" not in tables:
                return {"available": False, "reason": "fair_roster 表不存在", "sessions": []}
            event_ids = [r[0] for r in con.execute(
                "SELECT event_id FROM events ORDER BY event_id")]
            sessions = []
            for eid in event_ids:
                names = [r[0] for r in con.execute(
                    "SELECT name FROM fair_roster WHERE fair_id=? ORDER BY rowid", (eid,))]
                total = len(names)
                prof = [n for n in names if n in profiled_names]
                known = [n for n in names if n in all_names]
                not_profiled = [n for n in names if n not in profiled_names]
                sessions.append({
                    "event_id": eid,
                    "roster_names": total,
                    "in_audit_db": len(known),
                    "profiled_rows": len(prof),
                    "profiled_rate": round(len(prof) / total, 4) if total else 0.0,
                    "not_profiled": not_profiled[:50],
                    "not_profiled_count": len(not_profiled),
                })
    except Exception as exc:
        return {"available": False, "reason": "只读打开失败：%s" % str(exc)[:120],
                "sessions": []}
    return {"available": True, "reason": "", "sessions": sessions}


def _evidence_summary(evidence):
    from urllib.parse import urlsplit
    fields, hosts, types = {}, {}, {}
    bad_url, empty_url = 0, 0
    for ev in evidence:
        f = str(ev.get("field") or "").strip() or "(空)"
        fields[f] = fields.get(f, 0) + 1
        st = str(ev.get("source_type") or "").strip() or "(空)"
        types[st] = types.get(st, 0) + 1
        u = str(ev.get("source_url") or "").strip()
        if not u:
            empty_url += 1
        elif not M.is_http_url(u):
            bad_url += 1
        else:
            try:
                h = urlsplit(u).hostname or "(空)"
            except Exception:
                h = "(解析失败)"
            hosts[h] = hosts.get(h, 0) + 1
    return {
        "rows": len(evidence),
        "http_ok": len(evidence) - bad_url - empty_url,
        "http_bad": bad_url,
        "http_empty": empty_url,
        "top_fields": sorted(fields.items(), key=lambda kv: (-kv[1], kv[0]))[:30],
        "top_hosts": sorted(hosts.items(), key=lambda kv: (-kv[1], kv[0]))[:20],
        "source_types": sorted(types.items(), key=lambda kv: (-kv[1], kv[0]))[:20],
        "clue_rows": sum(1 for ev in evidence
                         if str(ev.get("field") or "") not in CORE_EVIDENCE_FIELDS),
    }


def _evidence_mismatches(companies, evidence):
    by_key = {}
    for ev in evidence:
        f = str(ev.get("field") or "")
        if f not in CHECK_EVIDENCE_FIELDS:
            continue
        key = (str(ev.get("company") or ""), f)
        val = str(ev.get("value") or "").strip()
        if val:
            by_key.setdefault(key, set()).add(val)
    mismatches = []
    company_by_name = {str(c.get("name") or ""): c for c in companies}
    for (name, field), vals in sorted(by_key.items()):
        c = company_by_name.get(name)
        if not c:
            continue
        have = str(c.get(field) or "").strip()
        if have and (len(vals) > 1 or have not in vals):
            mismatches.append({"company": name, "field": field,
                               "company_value": have, "evidence_values": sorted(vals)})
    return mismatches


def build_report(enrich_db, jobs_db=None, roster_db=None):
    enrich_cols, companies, evidence = load_enrich_rows(enrich_db)
    jobs_audited = bool(jobs_db)
    jobs_map, jobs_parse_errors = load_jobs(jobs_db) if jobs_db else ({}, [])

    clues_by_company = {}
    for ev in evidence:
        field = str(ev.get("field") or "").strip()
        if not field or field in CORE_EVIDENCE_FIELDS:
            continue
        clues_by_company.setdefault(str(ev.get("company") or ""), []).append({
            "field": field,
            "value": ev.get("value"),
            "claim": ev.get("claim") or ev.get("value"),
            "source_url": ev.get("source_url"),
            "source_type": ev.get("source_type") or "",
            "confidence": ev.get("confidence") or "",
        })

    records, seen = [], set()
    for c in companies:
        rec = dict(c)
        if "biz_scope" not in enrich_cols:
            rec["biz_scope"] = rec.get("segment") or ""
        rec["clues"] = clues_by_company.get(str(c.get("name") or ""), [])
        rec["_source"] = "enrich"
        records.append(rec)
        seen.add(str(c.get("name") or "").strip())

    if jobs_audited:
        enrich_by_name = {str(r.get("name") or "").strip(): r for r in records}
        for name, item in jobs_map.items():
            rec = enrich_by_name.get(name)
            if rec is None:
                rec = {"name": name, "clues": clues_by_company.get(name, []),
                       "_source": "jobs"}
                records.append(rec)
            for k in ("jobs", "jobSource", "jobEvidence", "source", "date",
                      "biz_scope", "bizEvidence", "city", "province", "nature",
                      "industry", "scale_tier", "work_cities", "ind_code",
                      "ind_conf", "ind_why", "is_listed", "unit_type", "notes"):
                if k in item and item.get(k) not in (None, "", "未知", []):
                    if k in ("city", "province", "nature", "industry", "scale_tier",
                             "work_cities", "ind_code") and not M.is_unknown(rec.get(k)):
                        continue
                    rec[k] = item.get(k)

    profiled = [r for r in records if M.is_profiled(r)]
    cov = M.coverage(profiled, jobs_audited=jobs_audited)
    ignore_missing = () if jobs_audited else ("jobSource", "jobs", "jobEvidence", "source", "date")
    summary = M.summarize_issues(profiled, limit=100, ignore_missing=ignore_missing)
    ev_summary = _evidence_summary(evidence)
    mismatches = _evidence_mismatches(companies, evidence)
    profiled_names = {str(r.get("name") or "").strip() for r in profiled}
    all_names = {str(r.get("name") or "").strip() for r in records}
    sessions = load_sessions(roster_db or jobs_db or "", profiled_names, all_names)
    m = cov["metrics"]
    g = m["growth"]
    r = m["rank"]
    s = m["segment"]
    ind = m["ind_code"]
    unknown_gaps = {
        "行业地位未核实_企业": r["未核实_企业"],
        "细分资质_unknown": s["unknown"],
        "成长性_unknown": g["unknown"],
        "成长性_空白": g["blank"],
        "行业码_unknown或空": ind["unknown"],
        "非企业主体_不适用": r["不适用（非企业主体）"],
    }
    jobs_unparsed = list(jobs_parse_errors)
    jobs_audited_missing = []
    if jobs_audited:
        for rec in profiled:
            nm = str(rec.get("name") or "").strip()
            if nm not in jobs_map and not any(
                    e.get("name") == nm for e in jobs_parse_errors):
                jobs_audited_missing.append(nm)

    required_cols = ("city", "province", "nature", "industry", "scale_tier",
                     "work_cities", "industry_rank_label", "rank_checked", "rank_hits",
                     "segment", "segment_leader", "growth_tier", "ind_code")
    missing_cols = [c for c in required_cols if c not in enrich_cols]
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "enrich_db": enrich_db,
        "jobs_db": jobs_db,
        "enrich_columns": len(enrich_cols),
        "missing_schema_columns": missing_cols,
        "coverage": cov,
        "validation": summary,
        "evidence": ev_summary,
        "evidence_mismatches": {"count": len(mismatches), "examples": mismatches[:50]},
        "sections": {
            "denominator": {
                "total_rows": cov["total_rows"],
                "profiled_rows": cov["profiled_rows"],
                "blank_placeholder_rows": cov["blank_placeholder_rows"],
            },
            "invalid": {"count": len(summary["invalid"]),
                        "names": [x.get("name") for x in summary["invalid"][:100]]},
            "incomplete": {"count": len(summary["incomplete"]),
                           "names": [x.get("name") for x in summary["incomplete"][:100]]},
            "unknown_gaps": unknown_gaps,
            "jobs": {
                "audited": jobs_audited,
                "unparsed_count": len(jobs_unparsed),
                "unparsed": jobs_unparsed[:50],
                "unlisted_in_jobs_db_count": len(jobs_audited_missing),
                "unlisted_in_jobs_db": jobs_audited_missing[:50],
                "not_audited_reason": "" if jobs_audited else "未提供 jobs_db",
            },
            "evidence": {
                "http_ok": ev_summary["http_ok"],
                "http_bad": ev_summary["http_bad"],
                "http_empty": ev_summary["http_empty"],
                "clue_rows": ev_summary["clue_rows"],
                "top_hosts": ev_summary["top_hosts"],
                "mismatch_count": len(mismatches),
            },
        },
        "sessions": sessions,
        "notes": [
            "空档案占位行（无城市/行业/主营等任何档案字段）不计入覆盖率分母。",
            ("enrich DB 缺列（按缺口计）：%s" % "、".join(missing_cols)) if missing_cols else "enrich DB 关键列齐全。",
            "明确结论（普通公司/无资质/无成长性/不适用）计为已采集；未知/空白才算缺口。",
            "未提供 jobs_db 时，岗位字段不参与覆盖率与缺口判定。",
            "只读打开（mode=ro）；库不存在/为空立即退出，不建库、不写库。",
        ],
    }
    return report


def render_markdown(report, max_rows=80):
    cov = report["coverage"]
    lines = []
    lines.append("# 企业搜索全指标审计报告")
    lines.append("")
    lines.append("- 生成时间：%s" % report["generated_at"])
    lines.append("- 增补档案库：`%s`" % report["enrich_db"])
    lines.append("- 岗位库：`%s`" % (report["jobs_db"] or "未提供"))
    if report.get("missing_schema_columns"):
        lines.append("- 库内缺列（按缺口计）：%s" % "、".join(report["missing_schema_columns"]))
    lines.append("- 总行数：%d；有档案：%d；空占位行：%d" % (
        cov["total_rows"], cov["profiled_rows"], cov["blank_placeholder_rows"]))
    lines.append("")
    lines.append("## 一、指标结论分布（有档案企业为分母）")
    lines.append("")
    m = cov["metrics"]
    r = m["rank"]
    s = m["segment"]
    g = m["growth"]
    ind = m["ind_code"]
    lines.append("- 行业地位：榜单在列 %d；普通公司 %d；不适用 %d；**企业未核实 %d**；有 rank_hits %d" % (
        r["榜单在列"], r["普通公司"], r["不适用（非企业主体）"], r["未核实_企业"], r["rank_hits_rows"]))
    lines.append("- 细分资质：third_party_top %d；self_claim %d；none %d；**unknown %d**；细分主营已填 %d" % (
        s["third_party_top"], s["self_claim"], s["none"], s["unknown"], s["segment_filled"]))
    lines.append("- 成长性：rising_star %d；note_only %d；none %d；unknown %d；**空白 %d**；有说明 %d；来源URL %d" % (
        g["rising_star"], g["note_only"], g["none"], g["unknown"], g["blank"],
        g["note_filled"], g["evidence_url_ok"]))
    lines.append("- 行业码：已知 %d；unknown/空 %d（%s）" % (
        ind["known"], ind["unknown"], "，".join("%s=%d" % (k, v) for k, v in ind["conf"].items())))
    if cov["jobs_audited"] and m.get("jobs"):
        j = m["jobs"]
        lines.append("- 岗位：有岗位企业 %d；岗位总数 %d；带来源URL %d；带薪资 %d；岗位来源分布 %s" % (
            j["companies_with_jobs"], j["total_jobs"], j["jobs_with_source_url"],
            j["jobs_with_salary"], "，".join("%s=%d" % (k, v) for k, v in j["jobSource"].items())))
    lines.append("")
    lines.append("## 二、字段覆盖率")
    lines.append("")
    lines.append("| 字段 | 已填 | 未知/空 | 覆盖率 | 备注 |")
    lines.append("| --- | ---: | ---: | ---: | --- |")
    for f in ("city", "province", "nature", "industry", "scale_tier", "work_cities",
              "industry_rank_label", "rank_checked", "rank_tier", "rank_hits",
              "segment", "segment_leader", "segment_leader_url",
              "growth_tier", "growth_note", "growth_evidence_url",
              "biz_scope", "ind_code", "ind_conf", "ind_why", "jobSource", "jobs",
              "city_url", "nature_url", "industry_url", "scale_tier_url",
              "segment_source_url", "growth_evidence_url", "clues"):
        item = cov["fields"].get(f)
        if not item:
            continue
        note = ""
        if "http_ok" in item:
            note = "http %d / 非法 %d" % (item["http_ok"], item["http_bad"])
        if f == "clues":
            note = "线索行数 %d" % item.get("clue_rows", 0)
        lines.append("| %s | %d | %d | %.0f%% | %s |" % (
            f, item["filled"], item["unknown"], item["rate"] * 100, note))
    lines.append("")
    lines.append("## 三、一致性问题统计")
    lines.append("")
    v = report["validation"]
    if v["issue_counts"]:
        for code, n in sorted(v["issue_counts"].items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append("- `%s`：%d" % (code, n))
    else:
        lines.append("- 无")
    lines.append("")
    lines.append("- 硬伤（invalid）：%d 家" % len(v["invalid"]))
    lines.append("- 有缺口（incomplete）：%d 家" % len(v["incomplete"]))
    lines.append("")
    ev = report["evidence"]
    lines.append("## 四、证据表")
    lines.append("")
    lines.append("- evidence 行数：%d；http 合法 %d；非法 %d；空 URL %d；线索行 %d" % (
        ev["rows"], ev["http_ok"], ev["http_bad"], ev["http_empty"], ev["clue_rows"]))
    lines.append("- evidence 与 companies 字段不一致：%d" % report["evidence_mismatches"]["count"])
    lines.append("")
    sec = report.get("sections") or {}
    if sec:
        den = sec.get("denominator") or {}
        lines.append("## 四之二、分栏口径（分母 / invalid / incomplete / unknown / 未审）")
        lines.append("")
        lines.append("- 分母：总行 %s；有档案 %s；空占位 %s" % (
            den.get("total_rows"), den.get("profiled_rows"), den.get("blank_placeholder_rows")))
        lines.append("- invalid（硬伤）：%d；incomplete（缺口）：%d" % (
            (sec.get("invalid") or {}).get("count", 0),
            (sec.get("incomplete") or {}).get("count", 0)))
        gaps = sec.get("unknown_gaps") or {}
        if gaps:
            lines.append("- 未知/空心缺口：" + "；".join(
                "%s=%s" % (k, v) for k, v in gaps.items()))
        jobs_sec = sec.get("jobs") or {}
        lines.append("- 岗位审计：%s；解析失败 %d；未覆盖 %d%s" % (
            "已审" if jobs_sec.get("audited") else "未审（%s）" % (jobs_sec.get("not_audited_reason") or "未提供"),
            jobs_sec.get("unparsed_count", 0), jobs_sec.get("unlisted_in_jobs_db_count", 0),
            "" if jobs_sec.get("audited") else "（岗位字段不计入分母判定）"))
        lines.append("")
    sess = report.get("sessions") or {}
    lines.append("## 四之三、分场名单覆盖")
    lines.append("")
    if not sess.get("available"):
        lines.append("- 不可用：%s" % (sess.get("reason") or "未提供场次名单库"))
    else:
        for s in sess.get("sessions") or []:
            lines.append("- %s：名单 %d；库内命中 %d；有档案 %d（%.0f%%）；未建档 %d" % (
                s["event_id"], s["roster_names"], s["in_audit_db"],
                s["profiled_rows"], s["profiled_rate"] * 100, s["not_profiled_count"]))
    lines.append("")
    if v["incomplete"]:
        lines.append("## 五、缺口样例（前 %d 家）" % min(max_rows, len(v["incomplete"])))
        lines.append("")
        for row in v["incomplete"][:max_rows]:
            lines.append("- %s：缺 %s" % (row["name"], "、".join(row["missing"])))
        lines.append("")
    if v["invalid"]:
        lines.append("## 六、硬伤样例（前 %d 家）" % min(max_rows, len(v["invalid"])))
        lines.append("")
        for row in v["invalid"][:max_rows]:
            errs = "；".join("%s(%s)" % (e["code"], e["field"]) for e in row["errors"])
            lines.append("- %s：%s" % (row["name"], errs))
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="企业搜索全指标只读审计")
    ap.add_argument("--enrich-db", required=True)
    ap.add_argument("--jobs-db", default="")
    ap.add_argument("--roster-db", default="", help="场次名单库（默认复用 --jobs-db）")
    ap.add_argument("--out", default="company_metrics_audit.json")
    ap.add_argument("--md", default="")
    ap.add_argument("--max-rows", type=int, default=80)
    args = ap.parse_args(argv)
    enrich_db = _require_file(args.enrich_db, "enrich DB")
    jobs_db = _require_file(args.jobs_db, "jobs DB") if args.jobs_db else None
    roster_db = _require_file(args.roster_db, "roster DB") if args.roster_db else None
    report = build_report(enrich_db, jobs_db, roster_db)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(render_markdown(report, max_rows=args.max_rows))
    cov = report["coverage"]
    v = report["validation"]
    print("审计完成：有档案 %d 家；硬伤 %d；缺口 %d；输出 %s%s" % (
        cov["profiled_rows"], len(v["invalid"]), len(v["incomplete"]), args.out,
        " / " + args.md if args.md else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
