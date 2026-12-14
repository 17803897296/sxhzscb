# -*- coding: utf-8 -*-
"""南京高校双选会举办信息与公告检索（维护者手动触发）。

数据来源：
- 江苏 91job 公开接口：双选会列表、通知公告（不保存联系人/电话字段）
- 南京大学就业网公开接口：通知公告（搜索关键词）
每条结果都带可点开的 http 来源 URL，不编造日期或结论。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import time
import urllib.parse
import urllib.request

import repository

CACHE = os.path.join(repository.DATA, "fair_notices_cache.json")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
JOB91 = "https://www.91job.org.cn"
JOB91_FAIR = JOB91 + "/web/wsjysc/lbxq/getZphPageList"
JOB91_NOTICE = JOB91 + "/web/wsjysc/lbxq/getTzggPageList"
JOB91_NOTICE_COLUMN = "BFC9AE63A14746D2E0534B13470A34E4"
NJU = "https://job.nju.edu.cn"
NJU_INFO = NJU + "/api/career/content/informations"
FAIR_WORDS = ("双选会", "招聘会", "供需见面", "校园招聘", "宣讲会", "招聘活动")
NANJING_SCHOOLS = (
    "南京大学", "东南大学", "南京航空航天大学", "南京理工大学",
    "河海大学", "南京农业大学", "南京师范大学", "南京邮电大学",
    "南京工业大学", "南京信息工程大学", "中国药科大学", "南京财经大学",
    "南京林业大学", "南京晓庄学院", "南京工程学院", "南京审计大学",
)

_LOCK = threading.Lock()
_STATE = {
    "busy": False, "done": False, "query": "", "items": [],
    "fetched_at": "", "started_at": "", "scanned": 0, "error": None,
}


def _load_cache():
    try:
        with open(CACHE, encoding="utf-8") as f:
            got = json.load(f)
    except Exception:
        return
    if isinstance(got, dict) and isinstance(got.get("items"), list):
        with _LOCK:
            _STATE.update({
                "query": str(got.get("query") or ""),
                "items": got["items"],
                "fetched_at": str(got.get("fetched_at") or ""),
                "scanned": int(got.get("scanned") or 0),
                "done": bool(got.get("fetched_at")),
            })


def _save_cache():
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        tmp = CACHE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({
                "query": _STATE["query"], "items": _STATE["items"],
                "fetched_at": _STATE["fetched_at"], "scanned": _STATE["scanned"],
            }, f, ensure_ascii=False, indent=1)
        os.replace(tmp, CACHE)
    except Exception:
        pass


def _http(url, payload=None, referer=None, timeout=12):
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if referer:
        headers["Referer"] = referer
        parsed = urllib.parse.urlparse(url)
        headers["Origin"] = "%s://%s" % (parsed.scheme, parsed.netloc)
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "ignore")
    return json.loads(raw)


def _now():
    return _dt.datetime.now()


def _parse_dt(text):
    s = str(text or "").strip()[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return _dt.datetime.strptime(s, fmt)
        except Exception:
            continue
    return None


def _fmt_dt(dt):
    return dt.strftime("%m-%d %H:%M") if dt else ""


def _is_nanjing(row):
    city = str(row.get("jbcs") or "")
    host = str(row.get("jbzd") or "")
    blob = host + " " + str(row.get("zphmc") or "") + " " + str(row.get("jbcd") or "")
    return city.startswith("3201") or "南京" in blob


def _job91_fairs(keyword, scanned):
    queries = [keyword] if keyword else ["南京", "双选会"]
    rows, seen = [], set()
    for qi, q in enumerate(queries):
        if qi:
            time.sleep(0.4)
        payload = {
            "current": 1, "xxxs": "", "fbsj": "", "ssxx": "",
            "keyword": q, "size": 40, "xxdm": "00000",
        }
        try:
            data = _http(JOB91_FAIR, payload, referer=JOB91 + "/recruitment/meetingList")
        except Exception:
            continue
        records = ((data or {}).get("result") or {}).get("records") or []
        scanned += len(records)
        for r in records:
            zid = str(r.get("zphid") or "").strip()
            title = str(r.get("zphmc") or "").strip()
            if not zid or not title:
                continue
            if keyword:
                if keyword not in (title + " " + str(r.get("jbzd") or "") + " " + str(r.get("jbcd") or "")):
                    continue
            elif not _is_nanjing(r):
                continue
            if zid in seen:
                continue
            seen.add(zid)
            rows.append(r)
    return rows, scanned


def _job91_notices(keyword, scanned):
    queries = [keyword] if keyword else ["招聘会", "双选会"]
    out, seen = [], set()
    for qi, q in enumerate(queries):
        if qi:
            time.sleep(0.4)
        payload = {
            "current": 1, "jbdd": "", "jssj": "", "keyword": q,
            "kssj": "", "lmid": JOB91_NOTICE_COLUMN, "size": 15,
        }
        try:
            data = _http(JOB91_NOTICE, payload, referer=JOB91 + "/notification/announcementList")
        except Exception:
            continue
        records = ((data or {}).get("result") or {}).get("records") or []
        scanned += len(records)
        for r in records:
            xid = str(r.get("xwid") or "").strip()
            title = str(r.get("xwbt") or "").strip()
            if not xid or not title or xid in seen:
                continue
            link = str(r.get("tzljdz") or "").strip()
            if "/meetingDetail" in link:
                continue
            if not keyword and not any(
                    s in title for s in ("南京",) + NANJING_SCHOOLS):
                continue
            seen.add(xid)
            out.append(r)
    return out, scanned


def _nju_notices(keyword, scanned):
    queries = [keyword] if keyword else ["双选会"]
    if keyword and not any(w in keyword for w in ("双选", "招聘", "宣讲", "公告")):
        queries.append(keyword + " 双选会")
    out, seen = [], set()
    for qi, q in enumerate(queries):
        if qi:
            time.sleep(0.2)
        url = NJU_INFO + "?" + urllib.parse.urlencode(
            {"page": 0, "size": 20, "keywords": q})
        try:
            data = _http(url, referer=NJU + "/career/info")
        except Exception:
            continue
        records = (data or {}).get("content") or []
        scanned += len(records)
        for r in records:
            xid = str(r.get("id") or "").strip()
            title = str(r.get("title") or "").strip()
            if not xid or not title or xid in seen:
                continue
            if str(r.get("status") or "PUBLISHED") != "PUBLISHED":
                continue
            if keyword and keyword not in title:
                continue
            seen.add(xid)
            out.append(r)
    return out, scanned


def run_search(keyword=""):
    """同步执行检索，返回结果列表与扫描计数。"""
    kw = str(keyword or "").strip()[:40]
    scanned = 0
    now = _now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff_past = today - _dt.timedelta(days=45)

    events, upcoming, recent = [], [], []
    fair_rows, scanned = _job91_fairs(kw, 0)
    for r in fair_rows:
        st = _parse_dt(r.get("jbkssj"))
        en = _parse_dt(r.get("jbjssj"))
        if not st:
            continue
        if en and en < now:
            continue
        if st < cutoff_past:
            continue
        title = str(r.get("zphmc") or "").strip()[:160]
        host = str(r.get("jbzd") or "").strip()
        place = str(r.get("jbcd") or "").strip()
        meta = " · ".join(x for x in (
            _fmt_dt(st), host, place[:26]) if x)
        item = {
            "title": title,
            "url": "%s/recruitment/meetingDetail?xxdm=00000&zphid=%s" % (
                JOB91, urllib.parse.quote(str(r.get("zphid") or ""))),
            "source": "江苏91job",
            "meta": meta,
            "kind": "event",
            "date": st.strftime("%Y-%m-%d"),
        }
        (upcoming if st >= today else recent).append((st, item))
    upcoming.sort(key=lambda x: x[0])
    recent.sort(key=lambda x: x[0], reverse=True)
    events = ([x[1] for x in upcoming] if upcoming
              else [x[1] for x in recent[:10]])[:24]

    notices = []
    try:
        rows, s1 = _job91_notices(kw, 0)
        scanned += s1
        for r in rows:
            title = str(r.get("xwbt") or "").strip()[:160]
            url = str(r.get("tzljdz") or "").strip()
            if not title or not url.startswith(("http://", "https://")):
                continue
            pubs = str(r.get("fbsj") or "").strip()[:10]
            notices.append({
                "title": title,
                "url": url,
                "source": "江苏91job",
                "meta": " · ".join(x for x in (pubs, "公告") if x),
                "kind": "notice",
                "date": pubs,
            })
    except Exception:
        pass
    try:
        rows, s2 = _nju_notices(kw, 0)
        scanned += s2
        for r in rows:
            title = str(r.get("title") or "").strip()[:160]
            xid = str(r.get("id") or "").strip()
            if not title or not xid:
                continue
            pubs = str(r.get("publishedAt") or "").strip()[:10]
            notices.append({
                "title": title,
                "url": "%s/career/info/%s" % (NJU, urllib.parse.quote(xid)),
                "source": "南京大学就业网",
                "meta": " · ".join(x for x in (pubs, "公告") if x),
                "kind": "notice",
                "date": pubs,
            })
    except Exception:
        pass
    notices.sort(key=lambda x: x.get("date") or "", reverse=True)

    seen_urls = set()
    items = []
    for it in events + notices[:14]:
        u = it.get("url") or ""
        if not u or u in seen_urls:
            continue
        seen_urls.add(u)
        items.append(it)
        if len(items) >= 36:
            break
    return {"items": items, "scanned": scanned}


def _worker(keyword):
    try:
        got = run_search(keyword)
        items = got["items"]
        with _LOCK:
            _STATE["items"] = items
            _STATE["scanned"] = got["scanned"]
            _STATE["fetched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _STATE["error"] = None if items else "未检索到相关结果，可换关键词重试。"
            _STATE["done"] = True
        _save_cache()
    except Exception:
        with _LOCK:
            _STATE["error"] = "查询失败，请稍后重试。"
    finally:
        with _LOCK:
            _STATE["busy"] = False


def trigger(keyword=""):
    kw = str(keyword or "").strip()[:40]
    with _LOCK:
        if _STATE["busy"]:
            return False
        _STATE.update({"busy": True, "done": False, "query": kw,
                       "error": None, "items": [], "scanned": 0,
                       "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "fetched_at": ""})
    threading.Thread(target=_worker, args=(kw,), daemon=True).start()
    return True


def status():
    with _LOCK:
        return dict(_STATE, items=list(_STATE["items"]))


_load_cache()


def main():
    import sys
    kw = " ".join(sys.argv[1:]).strip()
    got = run_search(kw)
    print("扫描 %d 条，保留 %d 条" % (got["scanned"], len(got["items"])))
    for it in got["items"]:
        print("-", it["kind"], "|", it["title"], "|", it.get("meta"), "|", it["url"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
