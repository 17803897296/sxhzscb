# -*- coding: utf-8 -*-
"""赛后离线审核现场记录（2026-12-14）。

本场三小时不做审核；赛后在这里把确认过的字段写进 fair_site_records。
下一场构建报告时，审核通过的事实才会以「上一场现场记录」出现在企业详情里。

用法：
    python -X utf8 ent_tools/site_review.py --list
    python -X utf8 ent_tools/site_review.py --list --event EV-43EAA960
    python -X utf8 ent_tools/site_review.py --approve SR-20261214004505-f63f58 \
        --facts "薪资=税前 9000–11000;住宿=提供宿舍"
    python -X utf8 ent_tools/site_review.py --reject SR-...
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fair_search   # noqa: E402
import site_records  # noqa: E402


def review_guard(record):
    """赛后审核窗口：记录存在且所属场次已结束。HTTP 与 CLI 共用。"""
    if not record:
        return False, "记录不存在"
    return fair_search.can_review(record.get("fair_id"))


def parse_facts(text):
    out = []
    for chunk in (text or "").replace("\n", ";").replace("；", ";").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" in chunk:
            field, value = chunk.split("=", 1)
        elif "：" in chunk:
            field, value = chunk.split("：", 1)
        elif ":" in chunk:
            field, value = chunk.split(":", 1)
        else:
            raise ValueError("事实格式应为 字段=值：%s" % chunk)
        out.append({"field": field.strip(), "value": value.strip()})
    if not out:
        raise ValueError("--facts 不能为空")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="列出待审核记录")
    ap.add_argument("--event", default="", help="只看某个场次")
    ap.add_argument("--approve", default="", help="通过某条记录（record_id）")
    ap.add_argument("--reject", default="", help="驳回某条记录（record_id）")
    ap.add_argument("--facts", default="", help="通过时写入的字段：字段=值;字段=值")
    a = ap.parse_args()

    if a.approve or a.reject:
        rid = a.approve or a.reject
        ok, why = review_guard(site_records.get(rid))
        if not ok:
            print(json.dumps({"ok": False, "record_id": rid, "error": why},
                             ensure_ascii=False))
            return
        if a.approve:
            facts = parse_facts(a.facts)
            n = site_records.approve(a.approve, facts)
            print(json.dumps({"ok": bool(n), "record_id": a.approve,
                              "fields": [f["field"] for f in facts]},
                             ensure_ascii=False, indent=1))
        else:
            n = site_records.reject(a.reject)
            print(json.dumps({"ok": bool(n), "record_id": a.reject}, ensure_ascii=False))
        return

    records = site_records.list_records(status="raw", fair_id=a.event or None)
    if not records:
        print("没有待审核记录。")
        return
    print("待审核 %d 条：" % len(records))
    for r in records:
        print("\n%s  %s  %s" % (r["record_id"], r["fair_id"], r["company"]))
        print("  时间：%s" % r["created_at"])
        if r.get("photo_path"):
            print("  照片：%s" % r["photo_path"])
        if r.get("raw_text"):
            print("  原文：%s" % r["raw_text"])
        if r.get("ocr_status") and r.get("ocr_status") != "none":
            print("  OCR（%s）：%s" % (r["ocr_status"],
                                      (r.get("ocr_text") or "无文字").replace("\n", " / ")[:160]))


if __name__ == "__main__":
    main()
