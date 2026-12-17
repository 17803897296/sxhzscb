# -*- coding: utf-8 -*-
"""下一场信息收集：先搜同批次、同地点、同学校组的双选会（2026-12-14）。

目录数据是演示用的模拟清单（data/fair_catalog_mock.json），只解决“搜哪些场”
这个问题；真实上线要接学校就业网/主办方名单。搜索结果只给线索和已审核记录
数量，不给出“这场还招”的结论。

用法：
    python -X utf8 ent_tools/fair_search.py --for EV-06E38FF7
"""
from __future__ import annotations

import datetime
import json
import os
import sys

import repository
import site_records

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG = os.path.join(HERE, "data", "fair_catalog_mock.json")


def _load_catalog():
    try:
        with open(CATALOG, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, list) else []
    except Exception:
        return []


def _reuse_counts():
    """每个场次已审核记录数 + 覆盖企业名（只读 approved）。"""
    out = {}
    for r in site_records.list_records(status="approved"):
        bucket = out.setdefault(r["fair_id"], {"records": 0, "companies": []})
        bucket["records"] += 1
        if r["company"] not in bucket["companies"]:
            bucket["companies"].append(r["company"])
    return out


def _parse_dt(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.datetime.strptime(text[:10], "%Y-%m-%d").replace(
                hour=23, minute=59, second=59)
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.astimezone()


def _now():
    """当前时间。只有 FAIR_DEMO=1 才读 data/demo_clock.json（演示时间轴）。"""
    if os.environ.get("FAIR_DEMO") == "1":
        try:
            with open(os.path.join(os.path.dirname(CATALOG), "demo_clock.json"),
                      encoding="utf-8") as f:
                got = _parse_dt((json.load(f) or {}).get("now"))
            if got:
                return got
        except Exception:
            pass
    return datetime.datetime.now().astimezone()


def event_window(fair_id):
    """场次起止（带时区）。缺任何一项都不放行。"""
    fid = str(fair_id or "").strip()
    cur = next((x for x in _load_catalog() if x.get("fair_id") == fid), None)
    if not cur:
        return {"ok": False, "error": "目录里没有这个场次：%s" % (fid or "空")}
    start = _parse_dt(cur.get("starts_at"))
    end = _parse_dt(cur.get("ends_at"))
    if not start or not end:
        return {"ok": False, "error": "场次未登记完整起止时间：%s" % fid}
    if end <= start:
        return {"ok": False, "error": "场次结束时间不晚于开始时间：%s" % fid}
    return {"ok": True, "for": cur, "starts_at": start, "ends_at": end}


def can_review(fair_id, now=None):
    """审核窗口：场次必须已结束。HTTP 与 CLI 共用这一条。"""
    got = event_window(fair_id)
    if not got.get("ok"):
        return False, got.get("error") or "场次时间不可用"
    now = now or _now()
    if now < got["ends_at"]:
        return False, "场次尚未结束（%s 结束），赛后才能审核。" % got["ends_at"].isoformat()
    return True, ""


def history_sources(target_fair_id, now=None):
    """可作为历史来源的场次：同批次 + 同城 + 同学校组，且已结束、早于目标场。

    目标场缺 batch/city/school_group 或起止时间 → 一个来源都不给；来源场缺
    起止时间也不挂。场次时间只认目录，绝不拿 reviewed_at 兜底。
    """
    target_fair_id = str(target_fair_id or "").strip()
    empty = {"ok": False, "fair_ids": [], "items": []}
    target = event_window(target_fair_id)
    if not target.get("ok"):
        return dict(empty, error=target.get("error") or "目标场次时间不可用")
    cur = target["for"]
    batch, city, group = (cur.get("batch") or "", cur.get("city") or "",
                          cur.get("school_group") or "")
    missing = [k for k, v in (("batch", batch), ("city", city),
                              ("school_group", group)) if not v]
    if missing:
        return dict(empty, error="目标场目录缺字段：" + "、".join(missing))
    now = now or _now()
    items = []
    for x in _load_catalog():
        if x.get("fair_id") == target_fair_id:
            continue
        if (x.get("batch") or "") != batch or (x.get("city") or "") != city:
            continue
        if (x.get("school_group") or "") != group:
            continue
        win = event_window(x.get("fair_id"))
        if not win.get("ok"):
            continue
        if win["ends_at"] >= target["starts_at"] or win["ends_at"] > now:
            continue
        items.append({"fair_id": x.get("fair_id"), "name": x.get("name") or "",
                      "school": x.get("school") or "", "city": city,
                      "batch": batch, "school_group": group,
                      "held_on": x.get("held_on") or "",
                      "starts_at": x.get("starts_at"), "ends_at": x.get("ends_at")})
    items.sort(key=lambda z: z["ends_at"], reverse=True)
    return {"ok": True, "for": cur, "fair_ids": [x["fair_id"] for x in items],
            "items": items}


def similar_events(fair_id, limit=8, now=None, today=""):
    fair_id = str(fair_id or "").strip()
    catalog = _load_catalog()
    cur = next((x for x in catalog if x.get("fair_id") == fair_id), None)
    if not cur:
        return {"ok": False, "error": "目录里没有这个场次：%s" % (fair_id or "空"),
                "items": []}
    batch, city, school = (cur.get("batch") or "", cur.get("city") or "",
                           cur.get("school") or "")
    held = cur.get("held_on") or ""
    reuse = _reuse_counts()
    legal = set(history_sources(
        fair_id, now=now or (_parse_dt(today) if today else None)
    ).get("fair_ids") or [])
    items = []
    for x in catalog:
        if x.get("fair_id") == fair_id:
            continue
        score, why = 0, []
        if batch and x.get("batch") == batch:
            score += 3
            why.append("同批次")
        if city and x.get("city") == city:
            score += 2
            why.append("同城")
        if school and x.get("school") == school:
            score += 2
            why.append("同校")
        if not score:
            continue
        xh = x.get("held_on") or ""
        if held and xh and xh < held:
            score += 1
            why.append("已办")
        rr = reuse.get(x.get("fair_id")) or {}
        items.append({
            "fair_id": x.get("fair_id"), "name": x.get("name"),
            "school": x.get("school"), "city": x.get("city"),
            "batch": x.get("batch"), "held_on": xh,
            "score": score, "why": why,
            "history_ok": x.get("fair_id") in legal,
            "approved_records": rr.get("records", 0),
            "approved_companies": rr.get("companies", []),
        })
    # 同分时近期场次在前，避免新增历史场次把原有场次挤出前 8。
    items.sort(key=lambda z: (z["held_on"] or "", z["fair_id"]), reverse=True)
    items.sort(key=lambda z: -z["score"])
    return {"ok": True, "for": cur, "items": items[:limit]}


def main():
    fid = ""
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--for" and i + 1 < len(argv):
            fid = argv[i + 1]
        elif a.startswith("--for="):
            fid = a.split("=", 1)[1]
    if not fid:
        print("用法: python -X utf8 ent_tools/fair_search.py --for EV-...")
        return
    got = similar_events(fid)
    if not got.get("ok"):
        print(got.get("error"))
        return
    cur = got["for"]
    print("当前场次：%s %s %s %s" % (cur.get("name"), cur.get("school"),
                                    cur.get("city"), cur.get("held_on")))
    for x in got["items"]:
        print("- %s %s %s/%s/%s %s 已审核 %d 条%s"
              % (x["fair_id"], x["name"], x["school"], x["city"], x["held_on"],
                 "/".join(x["why"]), x["approved_records"],
                 ("（%s）" % "、".join(x["approved_companies"][:3])) if x["approved_companies"] else ""))


if __name__ == "__main__":
    main()
