# -*- coding: utf-8 -*-
"""并发采集 91job（江苏 24365）真实双选会场次与参会企业名单。

只调用公开接口，不读取 `.env`；联系人、电话等字段一律不落盘：
参会记录只保留企业名、展位、招聘人数、岗位数、岗位名称。
采集结果按场次合并写入参考快照，可选同步场次目录（fair_catalog）。

用法：
    python -X utf8 ent_tools/collect_fairs.py --zphids 1000000000080763,1000000000080829 \
        --out reference/demo_real_fairs_24365.json
    python -X utf8 ent_tools/collect_fairs.py --schools 南京工业大学,南京信息工程大学 \
        --since 2026-09-01 --until 2026-11-30 --min-rows 60
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_OUT = os.path.join(ROOT, "reference", "demo_real_fairs_24365.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BASE = "https://www.91job.org.cn"
LIST_URL = BASE + "/web/wsjysc/lbxq/getZphPageList"
DETAIL_URL = BASE + "/web/wsjysc/lbxq/getZphxq/%s"
ROSTER_URL = BASE + "/web/wsjysc/lbxq/getZphxqCzdwPageList"
FAIR_TITLE_WORDS = ("双选会", "招聘会", "供需", "洽谈", "集市", "校园招聘")
ONLINE_WORDS = ("网络", "线上", "空中")
ROW_FIELDS = ("name", "booth", "headcount", "zws", "positions")

# 已有场次的键名与 fair_id 保持稳定，避免演示数据/目录引用漂移。
LEGACY = {
    "1000000000080911": ("njust_1010", "FAIR-20261010"),
    "1000000000081137": ("nuaa_1016", "FAIR-20261016"),
}
SCHOOL_CODES = {
    "10284": "南京大学", "10286": "东南大学", "10287": "南京航空航天大学",
    "10288": "南京理工大学", "10289": "江苏科技大学", "10291": "南京工业大学",
    "10293": "南京邮电大学", "10294": "河海大学", "10298": "南京林业大学",
    "10300": "南京信息工程大学", "10307": "南京农业大学", "10315": "南京中医药大学",
    "10316": "中国药科大学", "10319": "南京师范大学", "10327": "南京财经大学",
    "11276": "南京工程学院", "11287": "南京审计大学", "11460": "南京晓庄学院",
    "12689": "东南大学成贤学院", "12804": "南京交通职业技术学院",
    "12922": "钟山职业技术学院", "13100": "金肯职业技术学院",
    "13112": "南京信息职业技术学院", "13687": "南京传媒学院",
    "13842": "南京理工大学泰州科技学院", "13843": "南京师范大学泰州学院",
    "13905": "南京工业大学浦江学院", "13906": "南京师范大学中北学院",
    "13964": "南京视觉艺术职业学院", "13980": "南京医科大学康达学院",
    "13989": "南京邮电大学通达学院", "13990": "南京财经大学红山学院",
}
SCHOOL_GROUPS = {
    "南京大学": "NJU", "东南大学": "SEU", "南京航空航天大学": "NUAA",
    "南京理工大学": "NJUST", "南京工业大学": "NJTECH", "南京邮电大学": "NJUPT",
    "河海大学": "HHU", "南京林业大学": "NJFU", "南京信息工程大学": "NUIST",
    "南京农业大学": "NJAU", "南京中医药大学": "NJUCM", "中国药科大学": "CPU",
    "南京师范大学": "NJNU", "南京财经大学": "NUFE", "南京工程学院": "NJIT",
    "南京审计大学": "NAU", "南京晓庄学院": "NJXZ",
}


class FairError(Exception):
    """单个场次/接口失败：要带上下文报告，不能静默跳过。"""


def _http_json(url, payload=None, timeout=20):
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": BASE + "/recruitment/meetingList",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Origin"] = BASE
    last = None
    for attempt in (1, 2):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "ignore")
            return json.loads(raw)
        except Exception as exc:  # 网络/JSON 瞬时错误重试一次，最终抛出
            last = exc
            if attempt == 1:
                time.sleep(0.4)
    raise FairError("接口请求失败 %s：%s" % (url, str(last)[:120]))


def _fetch_list_pages(school, max_pages=5):
    rows, page, pages = [], 1, 1
    while page <= pages and page <= max_pages:
        payload = {
            "current": page, "xxxs": "", "fbsj": "", "ssxx": "",
            "keyword": school, "size": 50, "xxdm": "00000",
        }
        got = _http_json(LIST_URL, payload)
        result = (got or {}).get("result") or {}
        recs = result.get("records") or []
        rows.extend(recs)
        pages = int(result.get("pages") or 1)
        if not recs:
            break
        page += 1
    return rows


def _fetch_detail(zphid):
    got = _http_json(DETAIL_URL % urllib.parse.quote(str(zphid)))
    result = (got or {}).get("result")
    if not isinstance(result, dict) or not result.get("zphid"):
        raise FairError("场次详情为空：%s" % zphid)
    return result


def _fetch_roster_page(zphid, page, size=200):
    payload = {"current": page, "size": size, "zphid": zphid}
    got = _http_json(ROSTER_URL, payload)
    result = (got or {}).get("result") or {}
    return result


def _clean_row(rec):
    name = str(rec.get("dwmc") or "").strip()
    if not name:
        return None
    return {
        "name": name,
        "booth": str(rec.get("zwh") or "").strip(),
        "headcount": "" if rec.get("zprs") is None else str(rec.get("zprs")).strip(),
        "zws": "" if rec.get("zws") is None else str(rec.get("zws")).strip(),
        "positions": str(rec.get("zwxx") or "").strip(),
    }


def _merge_rows(pages):
    rows, seen, dup = [], set(), 0
    for result in pages:
        for rec in (result or {}).get("records") or []:
            row = _clean_row(rec)
            if not row:
                continue
            if row["name"] in seen:
                dup += 1
                continue
            seen.add(row["name"])
            rows.append(row)
    return rows, dup


def _pick_candidates(records, school, args):
    out = []
    for r in records:
        zid = str(r.get("zphid") or "").strip()
        title = str(r.get("zphmc") or "").strip()
        if not zid or not title:
            continue
        jbzd = str(r.get("jbzd") or "").strip()
        if school and jbzd != school:
            continue
        place = str(r.get("jbcd") or "")
        if not args.include_online:
            if str(r.get("zphlbdm") or "") != "1":
                continue
            if any(w in place or w in title for w in ONLINE_WORDS):
                continue
        if any(w in title for w in ("宣讲会", "宣讲")) and "双选会" not in title:
            continue
        if not any(w in title for w in FAIR_TITLE_WORDS):
            continue
        day = str(r.get("jbkssj") or "")[:10]
        if args.since and day and day < args.since:
            continue
        if args.until and day and day > args.until:
            continue
        out.append(r)
    return out


def _batch_of(starts_at):
    text = str(starts_at or "")
    try:
        year, month = int(text[:4]), int(text[5:7])
    except ValueError:
        return ""
    season = "秋季" if month >= 8 else "春季"
    return "%d%s" % (year, season)


def _slug(school, starts_at, zphid):
    if zphid in LEGACY:
        return LEGACY[zphid][0]
    group = SCHOOL_GROUPS.get(school, "")
    mmdd = str(starts_at or "")[5:10].replace("-", "")
    base = (group.lower() or str(zphid)[-6:]) + "_" + (mmdd or "0000")
    return base


def _fair_id_of(zphid, school, starts_at):
    if zphid in LEGACY:
        return LEGACY[zphid][1]
    day = str(starts_at or "")[:10].replace("-", "")
    group = SCHOOL_GROUPS.get(school, "")
    return "FAIR-%s-%s" % (day, group or "XX")


def _iso_dt(text):
    s = str(text or "").strip()
    if len(s) >= 16 and s[10] == " ":
        return s[:10] + "T" + s[11:19] + "+08:00"
    return s


def collect(zphids, hints, workers=6):
    """并发抓取场次详情与名单，返回 {key: entry} 及错误列表。"""
    errors = []
    details = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        futs = {pool.submit(_fetch_detail, zid): zid for zid in zphids}
        for fut in as_completed(futs):
            zid = futs[fut]
            try:
                details[zid] = fut.result()
            except Exception as exc:
                errors.append("场次 %s 详情失败：%s" % (zid, exc))

    first_pages, page_counts = {}, {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        futs = {}
        for zid in zphids:
            if zid in details:
                futs[pool.submit(_fetch_roster_page, zid, 1)] = zid
        for fut in as_completed(futs):
            zid = futs[fut]
            try:
                got = fut.result()
                first_pages[zid] = [got]
                page_counts[zid] = int(got.get("pages") or 1)
            except Exception as exc:
                errors.append("场次 %s 名单第1页失败：%s" % (zid, exc))

    rest_pages = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        futs = {}
        for zid in zphids:
            total = page_counts.get(zid) or 1
            for page in range(2, min(total, 50) + 1):
                futs[pool.submit(_fetch_roster_page, zid, page)] = (zid, page)
        for fut in as_completed(futs):
            zid, page = futs[fut]
            try:
                rest_pages.setdefault(zid, {})[page] = fut.result()
            except Exception as exc:
                errors.append("场次 %s 名单第%d页失败：%s" % (zid, page, exc))

    entries, stats = {}, []
    for zid in zphids:
        detail = details.get(zid)
        if not detail or zid not in first_pages:
            continue
        total_pages = min(page_counts.get(zid) or 1, 50)
        pages = list(first_pages[zid])
        missing_pages = []
        for page in range(2, total_pages + 1):
            got = (rest_pages.get(zid) or {}).get(page)
            if got is None:
                missing_pages.append(page)
                continue
            pages.append(got)
        hint = hints.get(zid) or {}
        school = str(hint.get("jbzd") or "").strip() or SCHOOL_CODES.get(
            str(detail.get("xxdm") or ""), "")
        starts_at = str(detail.get("jbkssj") or hint.get("jbkssj") or "").strip()
        ends_at = str(detail.get("jbjssj") or hint.get("jbjssj") or "").strip()
        rows, dup = _merge_rows(pages)
        key = _slug(school, starts_at, zid)
        entry = {
            "fair_id": _fair_id_of(zid, school, starts_at),
            "zphid": zid,
            "url": "%s/recruitment/meetingDetail?xxdm=00000&zphid=%s" % (
                BASE, urllib.parse.quote(zid)),
            "name": str(detail.get("zphmc") or hint.get("zphmc") or "").strip(),
            "starts_at": starts_at,
            "ends_at": ends_at,
            "place": str(detail.get("jbcd") or hint.get("jbcd") or "").strip(),
            "school": school or None,
            "school_group": SCHOOL_GROUPS.get(school, ""),
            "batch": _batch_of(starts_at),
            "city": "南京" if ("南京" in str(detail.get("jbcd") or "") or
                               school in SCHOOL_GROUPS) else "",
            "xxdm": str(detail.get("xxdm") or hint.get("xxdm") or ""),
            "total": len(rows),
            "rows": rows,
        }
        entries[key] = entry
        if missing_pages:
            errors.append("场次 %s 缺页：%s" % (zid, "、".join(map(str, missing_pages))))
        stats.append({"key": key, "zphid": zid, "name": entry["name"],
                      "school": school, "rows": len(rows),
                      "duplicates": dup, "pages": total_pages,
                      "missing_pages": missing_pages})
    return entries, stats, errors


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _dump_atomic(path, obj, indent=1):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
    os.replace(tmp, path)


def _merge_snapshot(path, entries):
    old = _load_json(path, {})
    if not isinstance(old, dict):
        old = {}
    by_zphid = {str(v.get("zphid") or ""): k for k, v in old.items()
                if isinstance(v, dict)}
    merged = dict(old)
    for key in sorted(entries, key=lambda k: (entries[k]["starts_at"], k)):
        entry = entries[key]
        target = key
        if target in merged and str(merged[target].get("zphid") or "") not in (
                "", entry["zphid"]):
            target = key + "_" + str(entry["zphid"])[-4:]
        elif target not in merged and entry["zphid"] in by_zphid:
            target = by_zphid[entry["zphid"]]
        merged[target] = entry
    _dump_atomic(path, merged)
    return merged


def _catalog_entry(entry):
    return {
        "fair_id": entry.get("fair_id") or "",
        "name": entry.get("name") or "",
        "school": entry.get("school") or "",
        "school_group": entry.get("school_group") or "",
        "city": entry.get("city") or "南京",
        "venue": entry.get("place") or "",
        "batch": entry.get("batch") or "",
        "held_on": str(entry.get("starts_at") or "")[:10],
        "starts_at": _iso_dt(entry.get("starts_at")),
        "ends_at": _iso_dt(entry.get("ends_at")),
    }


def _merge_catalog(path, entries):
    catalog = _load_json(path, [])
    if not isinstance(catalog, list):
        catalog = []
    by_id = {str(x.get("fair_id") or ""): i for i, x in enumerate(catalog)
             if isinstance(x, dict)}
    for key in sorted(entries, key=lambda k: (entries[k]["starts_at"], k)):
        item = _catalog_entry(entries[key])
        if not item["fair_id"]:
            continue
        if item["fair_id"] in by_id:
            catalog[by_id[item["fair_id"]]] = item
        else:
            catalog.append(item)
    _dump_atomic(path, catalog, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zphids", default="", help="逗号分隔 91job zphid，直接抓取")
    ap.add_argument("--schools", default="", help="逗号分隔学校全名，先从列表筛选")
    ap.add_argument("--since", default="", help="起始日期 YYYY-MM-DD（列表筛选）")
    ap.add_argument("--until", default="", help="截止日期 YYYY-MM-DD（列表筛选）")
    ap.add_argument("--include-online", action="store_true", help="也列出网络招聘会")
    ap.add_argument("--min-rows", type=int, default=0, help="名单企业数不足则跳过")
    ap.add_argument("--limit", type=int, default=0, help="最多处理多少个场次")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--catalog-out", default="",
                    help="可选：把场次同步写入目录 JSON（如 data/fair_catalog_mock.json）")
    args = ap.parse_args()

    hints, zphids = {}, []
    errors = []
    explicit = [x.strip() for x in args.zphids.replace(" ", ",").split(",") if x.strip()]
    schools = [x.strip() for x in args.schools.replace(" ", ",").split(",") if x.strip()]
    for zid in explicit:
        if zid not in zphids:
            zphids.append(zid)
    if schools:
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as pool:
            futs = {pool.submit(_fetch_list_pages, school): school for school in schools}
            for fut in as_completed(futs):
                school = futs[fut]
                try:
                    records = fut.result()
                except Exception as exc:
                    errors.append("学校 %s 列表失败：%s" % (school, exc))
                    continue
                picked = _pick_candidates(records, school, args)
                for r in sorted(picked, key=lambda x: (str(x.get("jbkssj") or ""),
                                                       str(x.get("zphid") or ""))):
                    zid = str(r.get("zphid") or "").strip()
                    if zid and zid not in zphids:
                        zphids.append(zid)
                    if zid:
                        hints[zid] = r

    if args.limit:
        zphids = zphids[:args.limit]
    if not zphids:
        for err in errors:
            print(err, file=sys.stderr)
        print("没有待采集场次：请用 --zphids 或 --schools 指定")
        return 2

    t0 = time.time()
    entries, stats, fetch_errors = collect(zphids, hints, workers=args.workers)
    errors.extend(fetch_errors)
    skipped = []
    if args.min_rows > 0:
        kept = {}
        for key, entry in entries.items():
            if int(entry.get("total") or 0) < args.min_rows:
                skipped.append((key, entry.get("total") or 0))
            else:
                kept[key] = entry
        entries = kept
        stats = [s for s in stats if s["key"] in entries]

    if entries:
        _merge_snapshot(args.out, entries)
    if args.catalog_out and entries:
        _merge_catalog(args.catalog_out, entries)

    elapsed = time.time() - t0
    print("采集完成：%d 个场次，%d 家企业，%d 并发，用时 %.1fs"
          % (len(entries), sum(s["rows"] for s in stats), args.workers, elapsed))
    for s in sorted(stats, key=lambda x: (x["key"])):
        print("- %-16s %-34s %4d 家（%d 页，重复 %d）%s" % (
            s["key"], (s["name"] or "")[:32], s["rows"], s["pages"],
            s["duplicates"], (" 缺页:%s" % s["missing_pages"]) if s["missing_pages"] else ""))
    for key, count in skipped:
        print("- 跳过 %s：仅 %d 家，低于 --min-rows %d" % (key, count, args.min_rows))
    for err in errors:
        print("[错误] " + err, file=sys.stderr)
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
