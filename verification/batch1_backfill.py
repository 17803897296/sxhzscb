# -*- coding: utf-8 -*-
"""第 1 批隔离验证：真实两场只读校验、预览、回填、幂等；脱敏保存。"""
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "verification", "work_data")
DB = os.path.join(WORK, "careersafari.db")
OUT = os.path.join(ROOT, "verification", "batch1")
os.makedirs(OUT, exist_ok=True)
os.environ["FAIR_DATA_DIR"] = WORK
os.environ["FAIR_DB"] = DB
os.environ["DEEPSEEK_API_KEY"] = ""
sys.path.insert(0, os.path.join(ROOT, "ent_tools"))

import roster_store as RS  # noqa: E402

EVENTS = {
    "njust_1010": {
        "fair_id": "FAIR-20261010", "label": "南理工",
        "zphid": "1000000000080911", "school": "南京理工大学",
        "starts_at": "2026-10-10 09:00:00", "ends_at": "2026-10-10 12:00:00",
        "xxdm": "10288", "total": 301,
    },
    "nuaa_1016": {
        "fair_id": "FAIR-20261016", "label": "南航",
        "zphid": "1000000000081137", "school": "南京航空航天大学",
        "starts_at": "2026-10-16 10:00:00", "ends_at": "2026-10-16 15:00:00",
        "xxdm": "10287", "total": 342,
    },
}


def snapshot_other():
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        out = {}
        for fid in ("FAIR-20261010", "FAIR-20261016"):
            out[fid] = [list(r) for r in con.execute(
                "SELECT name,note,created_at,booth,headcount,application"
                " FROM fair_roster WHERE fair_id=? ORDER BY rowid", (fid,))]
        out["events"] = [list(r) for r in con.execute(
            "SELECT event_id,name,school,held_on,status FROM events ORDER BY event_id")]
        out["profiles"] = [list(r) for r in con.execute(
            "SELECT user_id,event_id,updated_at FROM user_profiles ORDER BY user_id,event_id")]
        return out
    finally:
        con.close()


def verify_raw_identity(key, raw, exp):
    """用原始公告实际文本核对独立映射；不一致立即报错停止。"""
    errs = []
    if str(raw.get("zphid") or "") != str(exp["zphid"]):
        errs.append("zphid 不一致：raw=%s exp=%s" % (raw.get("zphid"), exp["zphid"]))
    if str(raw.get("xxdm") or "") != str(exp["xxdm"]):
        errs.append("xxdm 不一致：raw=%s exp=%s" % (raw.get("xxdm"), exp["xxdm"]))
    for k in ("starts_at", "ends_at"):
        if str(raw.get(k) or "") != str(exp[k]):
            errs.append("%s 不一致：raw=%s exp=%s" % (k, raw.get(k), exp[k]))
    if int(raw.get("total") or 0) != int(exp["total"]):
        errs.append("total 不一致：raw=%s exp=%s" % (raw.get("total"), exp["total"]))
    text = " ".join(str(raw.get(k) or "") for k in ("name", "place", "school"))
    if exp["school"] not in text:
        errs.append("原文未出现学校名：%s" % exp["school"])
    if "南京" not in str(raw.get("place") or ""):
        errs.append("原公告地点不含南京：%s" % raw.get("place"))
    if len(raw.get("rows") or []) != int(raw.get("total") or 0):
        errs.append("原始行数 %d 与公告总数 %s 不一致"
                    % (len(raw.get("rows") or []), raw.get("total")))
    if errs:
        raise RuntimeError("%s 原始身份核验失败：%s" % (key, "；".join(errs)))


def main():
    raw_ref = json.load(open(os.path.join(ROOT, "reference", "demo_real_fairs_24365.json"),
                             encoding="utf-8"))
    before = snapshot_other()
    report = {"events": {}}
    for key, exp in EVENTS.items():
        fid = exp["fair_id"]
        raw = raw_ref[key]
        try:
            verify_raw_identity(key, raw, exp)
        except RuntimeError as exc:
            print("[STOP]", exc, file=sys.stderr)
            raise SystemExit(1)
        rows = raw["rows"]
        source = {
            "event_id": fid, "fair_id": fid, "zphid": raw.get("zphid"),
            "name": raw.get("name"), "url": raw.get("url"),
            "starts_at": raw.get("starts_at"), "ends_at": raw.get("ends_at"),
            "school": exp["school"], "xxdm": raw.get("xxdm"),
        }
        expected = dict(exp, name=raw.get("name"))
        cur_names = RS.get_names(fid)
        val = RS.validate_import(fid, rows, source=source, expected=expected,
                                 current_names=cur_names)
        if not val.get("ok"):
            print("[STOP]", fid, "validate_import 失败：",
                  json.dumps(val.get("errors") or val, ensure_ascii=False)[:1600],
                  file=sys.stderr)
            raise SystemExit(1)
        prev = RS.preview_backfill(fid, rows, source=source)
        # 只读检查：preview/validate 后不应有任何写入
        mid = snapshot_other()
        b1 = RS.backfill_positions(fid, rows, source=source, strict=True)
        prev2 = RS.preview_backfill(fid, rows, source=source)
        b2 = RS.backfill_positions(fid, rows, source=source, strict=True)
        after = snapshot_other()
        rec_map = RS.get_positions(fid)
        no_rec = [n for n in cur_names if n not in rec_map]
        report["events"][fid] = {
            "label": exp["label"],
            "validate": val,
            "preview_before": {
                "ok": prev["ok"], "errors": prev["errors"],
                "updates": len(prev["updates"]), "unchanged": len(prev["unchanged"]),
                "unmatched": prev["unmatched"],
                "missing_in_import": prev["missing_in_import"][:20],
                "missing_in_import_count": len(prev["missing_in_import"]),
                "conflicts": prev["conflicts"],
                "duplicates": prev["duplicates"],
            },
            "preview_before_sample": prev["updates"][:3],
            "readonly_ok": mid == before,
            "backfill_first": b1,
            "preview_after": {
                "updates": len(prev2["updates"]), "unchanged": len(prev2["unchanged"]),
                "unmatched": prev2["unmatched"],
            },
            "backfill_second": b2,
            "idempotent": (b2["updated"] == 0
                           and b2["unchanged"] == len(rec_map)),
            "metadata_unchanged": after == before,
            "roster_count": len(cur_names),
            "positions_record_count": len(rec_map),
            "no_positions_record": no_rec,
            "records_sample": {
                n: {"raw": rec_map.get(n, {}).get("raw", ""),
                    "jobs": [j.get("title") for j in (rec_map.get(n, {}).get("jobs") or [])],
                    "generic": rec_map.get(n, {}).get("generic"),
                    "placeholders": [p.get("title") for p in
                                     (rec_map.get(n, {}).get("placeholders") or [])],
                    "conflicts": rec_map.get(n, {}).get("conflicts")}
                for n in (
                    "南京诺尔曼生物技术股份有限公司",
                    "先进半导体材料（安徽）有限公司",
                    "南通星球石墨股份有限公司",
                    "苏州艾科瑞思智能装备股份有限公司",
                )
            },
        }
        print(fid, "validate.ok=", val["ok"], "raw=", val["raw_rows"],
              "unique=", val["unique_companies"], "with_jobs=", val["with_jobs"],
              "backfill1=", b1["updated"], "unchanged=", b1["unchanged"],
              "backfill2=", b2["updated"], "idempotent=", report["events"][fid]["idempotent"],
              "readonly_ok=", report["events"][fid]["readonly_ok"],
              "meta_unchanged=", report["events"][fid]["metadata_unchanged"])
        for n, s in report["events"][fid]["records_sample"].items():
            if s["raw"] or s["jobs"]:
                print("  ", n, s)
    with open(os.path.join(OUT, "backfill_report.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
