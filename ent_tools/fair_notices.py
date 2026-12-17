# -*- coding: utf-8 -*-
"""南京高校双选会举办信息与公告检索（维护者手动触发）。

数据来源：
- 江苏24365大学生就业服务平台（91job）公开接口：双选会列表、通知公告（不保存联系人/电话字段）
- 南京大学就业网公开接口：通知公告（搜索关键词）
每条结果都带可点开的 http 来源 URL，不编造日期或结论。
"""
from __future__ import annotations

import datetime as _dt
import html
import http.client
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import repository

CACHE = os.path.join(repository.DATA, "fair_notices_cache.json")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
JOB91 = "https://www.91job.org.cn"
JOB91_FAIR = JOB91 + "/web/wsjysc/lbxq/getZphPageList"
JOB91_DETAIL = JOB91 + "/web/wsjysc/lbxq/getZphxq/"
JOB91_ROSTER = JOB91 + "/web/wsjysc/lbxq/getZphxqCzdwPageList"
JOB91_NOTICE = JOB91 + "/web/wsjysc/lbxq/getTzggPageList"
JOB91_NOTICE_DETAIL = JOB91 + "/notification/detail?xwid="
# 南京高校在江苏24365（91job）分站的通知公告栏目（host, xxdm, 学校, lmid）
JOB91_NANJING_STATIONS = (
    ("njust", "10288", "南京理工大学", "6855"),
    ("nuaa", "10287", "南京航空航天大学", "2073"),
    ("nuist", "10300", "南京信息工程大学", "3686"),
    ("nau", "11287", "南京审计大学", "2044"),
    ("njtech", "10291", "南京工业大学", "2131"),
    ("njfu", "10298", "南京林业大学", "2334"),
    ("hhu", "10294", "河海大学", "6905"),
    ("njupt", "10293", "南京邮电大学", "3602"),
    ("njucm", "10315", "南京中医药大学", "7779"),
    ("cpu", "10316", "中国药科大学", "4760"),
    ("njnu", "10319", "南京师范大学", "6739"),
    ("njau", "10307", "南京农业大学", "3658"),
)
NJU = "https://job.nju.edu.cn"
NJU_INFO = NJU + "/api/career/content/informations"
FAIR_WORDS = ("双选会", "招聘会", "供需见面", "校园招聘", "宣讲会", "招聘活动")
NANJING_SCHOOLS = (
    "南京大学", "东南大学", "南京航空航天大学", "南京理工大学",
    "河海大学", "南京农业大学", "南京师范大学", "南京邮电大学",
    "南京工业大学", "南京信息工程大学", "中国药科大学", "南京财经大学",
    "南京林业大学", "南京晓庄学院", "南京工程学院", "南京审计大学",
)
_NANJING_NOTICE_SCHOOLS = NANJING_SCHOOLS + (
    "南京医科大学", "南京中医药大学", "南京艺术学院", "南京体育学院",
    "金陵科技学院", "三江学院", "南京工业职业技术大学", "南京特殊教育师范学院",
    "南京传媒学院", "南京森林警察学院", "江苏警官学院", "南京城市职业学院",
    "南京交通职业技术学院", "南京信息职业技术学院", "南京机电职业技术学院",
    "南京科技职业学院", "江苏经贸职业技术学院", "江苏海事职业技术学院",
    "南京旅游职业学院", "南京铁道职业技术学院", "应天职业技术学院",
    "钟山职业技术学院", "正德职业技术学院", "南京理工大学紫金学院",
    "南京航空航天大学金城学院", "南京工业大学浦江学院", "南京审计大学金审学院",
    "南京师范大学中北学院", "南京财经大学红山学院", "东南大学成贤学院",
)
NOTICE_MAX_AGE_DAYS = 120
_RETRO_WORDS = (
    "活动回顾", "活动总结", "活动简讯", "就业简讯", "回顾", "总结", "简讯",
    "成功举办", "顺利举办", "顺利举行", "圆满举办", "圆满落幕", "圆满结束",
    "成功举行", "顺利开展", "圆满收官", "活动报道", "新闻报道", "现场直击", "侧记",
)
_RETRO_QUERY_WORDS = ("回顾", "总结", "简讯", "新闻", "报道", "侧记")

_LOCK = threading.Lock()
_STATE = {
    "busy": False, "done": False, "query": "", "items": [],
    "fetched_at": "", "started_at": "", "scanned": 0, "error": None,
    "source_errors": [],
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
    last_exc = None
    for attempt in range(2):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "ignore")
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt >= 1:
                raise
            last_exc = exc
        except (urllib.error.URLError, http.client.HTTPException,
                TimeoutError, OSError, json.JSONDecodeError) as exc:
            if attempt >= 1:
                raise
            last_exc = exc
        time.sleep(0.4)
    raise last_exc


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


def _error_text(exc):
    msg = str(exc).strip() or type(exc).__name__
    if isinstance(exc, TimeoutError) or "timed out" in msg.lower():
        return "请求超时（已自动重试仍失败）"
    return msg[:120]


def _parallel_queries(queries, fetch_one, workers=3):
    """并发执行查询，按输入顺序返回结果；单个查询失败记入 errors 并明确上报。"""
    if not queries:
        return [], []
    results = [None] * len(queries)
    errors = []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(queries)))) as ex:
        futs = {ex.submit(fetch_one, q): i for i, q in enumerate(queries)}
        for fut in as_completed(futs):
            i = futs[fut]
            try:
                results[i] = fut.result()
            except Exception as exc:
                errors.append("查询「%s」失败：%s" % (queries[i], _error_text(exc)))
    return results, errors


def _roster_count(zphid):
    """91job 场次报名单位总数（size=1 只取 total，不落联系人字段）。

    该接口是用人单位预订展位名单，展位号多为订展序号（甚至超过公告展位数），
    91job 没有“名单已定稿”字段，因此这里只取数量，不据此判定定稿。
    """
    payload = {"current": 1, "size": 1, "zphid": zphid}
    data = _http(JOB91_ROSTER, payload,
                 referer=JOB91 + "/recruitment/meetingDetail")
    result = (data or {}).get("result") or {}
    total = result.get("total")
    if total is None:
        raise RuntimeError("名单接口未返回 total")
    return int(total)


def _roster_counts(zphids):
    """并发读取多场报名单位数；返回 ({zphid: 数量}, 错误列表)，失败不编造 0。"""
    ids = [z for z in dict.fromkeys(str(z or "").strip() for z in zphids) if z]
    counts, errors = {}, []
    if not ids:
        return counts, errors

    with ThreadPoolExecutor(max_workers=min(6, len(ids))) as ex:
        futs = {ex.submit(_roster_count, zid): zid for zid in ids}
        for fut in as_completed(futs):
            zid = futs[fut]
            try:
                counts[zid] = fut.result()
            except Exception as exc:
                errors.append("场次 %s 名单查询失败：%s" % (zid, str(exc)[:120]))
    return counts, errors


_TAG_RE = re.compile(r"<[^>]+>")
_EMPLOYER_RE = re.compile(
    r"尊敬的.{0,8}用人单位|各用人单位|各校友企业|各招聘单位|用人单位\s*[：:]"
    r"|用人单位.{0,30}(?:登录|预订|报名|申请|注册|参会|展位)"
    r"|请.{0,15}用人单位.{0,30}(?:登录|预订|报名|申请|注册)"
    r"|(?:预订|预定|申请).{0,8}展位|有意.{0,10}(?:参会|参加).{0,15}单位"
    r"|欢迎.{0,12}(?:企业|用人单位).{0,20}(?:发布|报名|参会|选聘|招聘)"
)
_LIST_HEADER_RE = re.compile(r"(?:展位号|序号|排序)\s*(?:单位名称|企业名称|参会单位)")


def _announcement_flags(smnr, title=""):
    """判断场次公告是面向用人单位招展还是面向学生发布，以及是否内嵌名单表格。

    91job 没有“名单定稿”字段；实测面向用人单位（邀请函/预订展位/报名）的公告
    对应滚动报名名单，面向学生并附“展位号/序号 + 单位名称”表格的公告才是定稿名单。
    """
    raw = str(smnr or "")
    text = re.sub(r"\s+", " ", _TAG_RE.sub(" ", html.unescape(raw))).strip()
    if not text:
        return {"audience": "unknown", "has_list": False}
    employer = bool(_EMPLOYER_RE.search(text))
    if not employer and "邀请函" in str(title or "") and (
            "用人单位" in text or "展位" in text):
        employer = True
    has_list = "<table" in raw.lower() and bool(_LIST_HEADER_RE.search(text))
    if employer:
        audience = "employer"
    elif has_list or re.search(
            r"毕业生|同学们|各位同学|亲爱的|参会对象", text[:200]):
        audience = "student"
    else:
        audience = "unknown"
    return {"audience": audience, "has_list": has_list}


_DATE_PAT = (r"(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*日"
             r"(?:\s*[（(][^）)]{0,8}[）)])?(?:\s*(\d{1,2})\s*[:：]\s*(\d{2}))?")
_DEADLINE_RES = (
    re.compile(r"(?:展位申请|参会报名|报名|预订|预定|申请)[^。；;！!]{0,12}?"
               r"(?:截止|截至)(?:日期|时间)?(?:为|是|[:：])?\s*" + _DATE_PAT),
    re.compile(r"(?:报名|展位申请|申请展位|预订|预定|参会报名)[^。；;！!]{0,30}?"
               + _DATE_PAT + r"\s*[—\-~～至到]\s*" + _DATE_PAT),
    re.compile(r"(?:展位申请|报名|预订|预定|申请)[^。；;！!]{0,15}?"
               r"(?:时间|日期)?[：:]?\s*即日起至\s*" + _DATE_PAT),
)
_PLEASE_DATE_RE = re.compile(
    r"(?:请于|须于|需于|应于)\s*" + _DATE_PAT + r"\s*(?:前|之前|以前)")


def _mk_deadline(groups, year):
    try:
        return _dt.datetime(
            int(groups[0] or year), int(groups[1]), int(groups[2]),
            int(groups[3]) if groups[3] else 23,
            int(groups[4]) if groups[4] else 59)
    except Exception:
        return None


def _signup_deadline(smnr, event_start=None):
    """从招聘说明提取报名/预订截止时间；仅作展示与“已截止待审核”提示，不据此定稿。"""
    raw = str(smnr or "")
    text = re.sub(r"\s+", " ", _TAG_RE.sub(" ", html.unescape(raw))).strip()
    if not text:
        return None
    year = _now().year
    if isinstance(event_start, _dt.datetime):
        year = event_start.year
    elif isinstance(event_start, _dt.date):
        year = event_start.year
    cands = []
    for m in _DEADLINE_RES[0].finditer(text):
        cands.append(_mk_deadline(m.groups()[:5], year))
    for m in _DEADLINE_RES[1].finditer(text):
        cands.append(_mk_deadline(m.groups()[5:10], year))
    for m in _DEADLINE_RES[2].finditer(text):
        cands.append(_mk_deadline(m.groups()[:5], year))
    for sent in re.split(r"[。；;！!]", text):
        if not re.search(r"展位|报名|预订|预定|参会|预约", sent):
            continue
        if re.search(r"入校|进校人员|车辆", sent):
            continue
        for m in _PLEASE_DATE_RE.finditer(sent):
            cands.append(_mk_deadline(m.groups()[:5], year))
    valid = []
    lower = (event_start - _dt.timedelta(days=120)
             if isinstance(event_start, _dt.datetime) else None)
    for t in cands:
        if t is None:
            continue
        if lower is not None:
            fixed = t
            while fixed.year < event_start.year:
                try:
                    fixed = fixed.replace(year=fixed.year + 1)
                except ValueError:
                    break
            if not (lower <= fixed <= event_start):
                continue
            valid.append(fixed)
        else:
            valid.append(t)
    if not valid:
        return None
    return max(valid).strftime("%Y-%m-%d %H:%M")


_ABS_REVIEW_RES = (
    re.compile(r"(?:于|在)?\s*" + _DATE_PAT
               + r"\s*(?:前|之前|以前)\s*(?:完成|结束)?[^。；;！!]{0,10}审核"),
    re.compile(r"(?:于|在)?\s*" + _DATE_PAT
               + r"\s*(?:完成|结束)[^。；;！!]{0,10}审核"),
    re.compile(r"审核[^。；;！!]{0,10}?(?:于|在)\s*" + _DATE_PAT
               + r"\s*(?:前|之前|以前)?\s*(?:完成|结束)"),
    re.compile(r"(?:名单|结果|展位号|参会单位|审核结果|预定结果)[^。；;！!]{0,12}?"
               r"(?:于|在)?\s*" + _DATE_PAT + r"\s*(?:前|之前|以前)?\s*(?:公布|发布)"),
)
_BDAY_TOKEN = r"(\d+|[一二两三四五六七八九十]{1,3})"
_REL_BDAY_RES = (
    re.compile(r"(?:截止|申请结束|报名结束|提交申请|申请|审核完毕|审核结束|审核通过|报名)"
               r"[^。；;！!]{0,8}?(?:后|之后)[^。；;！!]{0,12}?(?:将|在|于)?\s*"
               + _BDAY_TOKEN
               + r"\s*个工作日(?:内|后)?[^。；;！!]{0,20}?(?:审核|确认|公布|发布|通知|完成)"),
    re.compile(r"(?:将|在|于)?\s*" + _BDAY_TOKEN
               + r"\s*个工作日(?:内|后)?[^。；;！!]{0,12}?(?:完成|进行)[^。；;！!]{0,6}审核"),
)
_AHEAD_PUBLISH_RE = re.compile(
    r"(?:预定结果|报名结果|审核结果|参会名单|名单|展位|结果)"
    r"[^。；;！!]{0,10}?提前\s*(\d+)\s*天\s*(?:公布|发布)")
_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_int(token):
    t = str(token or "").strip()
    if t.isdigit():
        return int(t)
    if t in _CN_DIGITS:
        return _CN_DIGITS[t]
    if t == "十":
        return 10
    if "十" in t:
        a, b = t.split("十", 1)
        return (_CN_DIGITS.get(a, 1) if a else 1) * 10 + (
            _CN_DIGITS.get(b, 0) if b else 0)
    return None


def _add_business_days(base, n):
    if base is None or not n or n < 0:
        return None
    d, left = base.date(), max(1, int(n))
    while left > 0:
        d = d + _dt.timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return _dt.datetime(d.year, d.month, d.day, 23, 59)


def _fix_event_year(t, event_start):
    fixed = t
    while fixed.year < event_start.year:
        try:
            fixed = fixed.replace(year=fixed.year + 1)
        except ValueError:
            break
    return fixed


def _review_due(smnr, event_start=None, deadline=None):
    """从公告提取“审核完成 / 名单公布”的预计时间，作为定稿后可发匹配的信号。

    支持：明确日期前完成审核/公布；报名截止后 N 个工作日内审核确认；
    结果提前 N 天公布。返回 (YYYY-MM-DD HH:MM 或 None, 依据)。
    """
    if not isinstance(event_start, _dt.datetime):
        return None, ""
    raw = str(smnr or "")
    text = re.sub(r"\s+", " ", _TAG_RE.sub(" ", html.unescape(raw))).strip()
    if not text:
        return None, ""
    year = event_start.year
    deadline_dt = None
    if deadline:
        try:
            deadline_dt = _dt.datetime.strptime(deadline, "%Y-%m-%d %H:%M")
        except ValueError:
            deadline_dt = None
    abs_times, rel_ns, ahead_ns = [], [], []
    for rx in _ABS_REVIEW_RES:
        for m in rx.finditer(text):
            t = _mk_deadline(m.groups()[:5], year)
            if t is not None:
                abs_times.append(_fix_event_year(t, event_start))
    for rx in _REL_BDAY_RES:
        for m in rx.finditer(text):
            n = _cn_int(m.group(1))
            if n is not None and 0 < n <= 15:
                rel_ns.append(n)
    for m in _AHEAD_PUBLISH_RE.finditer(text):
        n = int(m.group(1))
        if 0 < n <= 30:
            ahead_ns.append(n)
    lower = event_start - _dt.timedelta(days=120)
    cands = [("review_date", t) for t in abs_times]
    if deadline_dt is not None:
        for n in rel_ns:
            t = _add_business_days(deadline_dt, n)
            if t is not None:
                cands.append(("deadline_bday", t))
    for n in ahead_ns:
        cands.append(("ahead_days", event_start - _dt.timedelta(days=n)))
    valid = [(basis, t) for basis, t in cands
             if t is not None and lower <= t <= event_start]
    for basis in ("review_date", "deadline_bday", "ahead_days"):
        hits = [t for b, t in valid if b == basis]
        if hits:
            return min(hits).strftime("%Y-%m-%d %H:%M"), basis
    return None, ""


def _announcement_detail(zphid):
    url = JOB91_DETAIL + urllib.parse.quote(str(zphid))
    data = _http(url, referer=JOB91 + "/recruitment/meetingDetail")
    result = (data or {}).get("result") or {}
    return str(result.get("zphsmnr") or ""), str(result.get("zphmc") or "")


def _announcement_infos(zphids, starts=None):
    """并发读取场次公告并分类；返回 ({zphid: 分类}, 错误列表)，失败不当作定稿。"""
    ids = [z for z in dict.fromkeys(str(z or "").strip() for z in zphids) if z]
    infos, errors = {}, []
    if not ids:
        return infos, errors

    with ThreadPoolExecutor(max_workers=min(6, len(ids))) as ex:
        futs = {ex.submit(_announcement_detail, zid): zid for zid in ids}
        for fut in as_completed(futs):
            zid = futs[fut]
            try:
                smnr, title = fut.result()
                infos[zid] = _announcement_flags(smnr, title)
                if starts is not None:
                    st = starts.get(zid)
                    dl = _signup_deadline(smnr, st)
                    due, basis = _review_due(smnr, st, dl)
                    infos[zid]["deadline"] = dl
                    infos[zid]["review_due"] = due
                    infos[zid]["review_basis"] = basis
            except Exception as exc:
                errors.append("场次 %s 公告查询失败：%s" % (zid, str(exc)[:120]))
    return infos, errors


def _job91_fairs(keyword, scanned):
    queries = [keyword] if keyword else ["南京", "双选会"]
    errors = []

    def _one(q):
        payload = {
            "current": 1, "xxxs": "", "fbsj": "", "ssxx": "",
            "keyword": q, "size": 40, "xxdm": "00000",
        }
        return _http(JOB91_FAIR, payload, referer=JOB91 + "/recruitment/meetingList")

    batches, errs = _parallel_queries(queries, _one)
    errors.extend(errs)
    rows, seen = [], set()
    for data in batches:
        if data is None:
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
    return rows, scanned, errors


def _is_retro_title(title):
    text = str(title or "")
    return any(word in text for word in _RETRO_WORDS)


def _allow_retro(keyword):
    text = str(keyword or "")
    return any(word in text for word in _RETRO_QUERY_WORDS)


def _is_fair_title(title):
    text = str(title or "")
    return any(word in text for word in (
        "双选会", "招聘会", "供需见面", "供需洽谈", "招聘活动", "招聘月",
        "联合招聘", "专场招聘", "洽谈会", "招聘安排", "招聘工作安排",
        "生源信息",
    ))


def _is_nanjing_notice(row, title):
    blob = " ".join([str(title or "")] + [
        str(row.get(key) or "") for key in
        ("xxmc", "xxdm", "jbdd", "jbzd", "fbxx", "ly", "zphmc")
    ])
    if "南京" in blob:
        return True
    return any(name in blob for name in _NANJING_NOTICE_SCHOOLS)


def _job91_notice_url(row):
    host = str(row.get("_station_host") or "").strip()
    base = ("https://%s.91job.org.cn" % host) if host else JOB91
    link = str(row.get("tzljdz") or "").strip()
    if link.startswith(("http://", "https://")):
        return link
    if link:
        return base + (link if link.startswith("/") else "/" + link)
    xid = str(row.get("xwid") or "").strip()
    if not xid:
        return ""
    if host:
        xxdm = str(row.get("_station_xxdm") or "").strip()
        return "%s/sub-station/detail?xwid=%s&xxdm=%s" % (
            base, urllib.parse.quote(xid), urllib.parse.quote(xxdm))
    return JOB91_NOTICE_DETAIL + urllib.parse.quote(xid)


def _job91_notices(keyword, scanned):
    queries = [keyword] if keyword else ["招聘会", "双选会"]
    errors = []

    def _one_main(q):
        payload = {
            "current": 1, "jbdd": "", "jssj": "", "keyword": q,
            "kssj": "", "lmid": "", "size": 30,
        }
        return _http(JOB91_NOTICE, payload,
                     referer=JOB91 + "/notification/announcementList")

    stations = JOB91_NANJING_STATIONS
    station_key = [row[2] for row in stations]
    station_by_school = {row[2]: row for row in stations}
    station_kw = keyword

    def _one_station(school):
        host, xxdm, _, lmid = station_by_school[school]
        payload = {
            "current": 1, "jbdd": "", "jssj": "", "keyword": station_kw,
            "kssj": "", "lmid": lmid, "size": 40,
        }
        return _http(
            "https://%s.91job.org.cn/web/wsjysc/lbxq/getTzggPageList" % host,
            payload,
            referer="https://%s.91job.org.cn/sub-station/notificationList?lmid=%s&xxdm=%s" % (
                host, lmid, xxdm),
            timeout=8,
        )

    batches, errs = _parallel_queries(
        queries + station_key,
        lambda label: _one_main(label) if label in queries else _one_station(label),
        workers=6,
    )
    main_count = len(queries)
    station_errs = []
    for err in errs:
        if any(err.startswith("查询「%s」失败" % name) for name in station_key):
            station_errs.append(err)
        else:
            errors.append(err)
    if station_errs:
        errors.append("南京高校分站公告查询失败 %d/%d 所：%s" % (
            len(station_errs), len(stations), "；".join(station_errs[:3])))

    allow_retro = _allow_retro(keyword)
    out, seen, raw_seen = [], set(), set()
    order = list(range(main_count, len(batches))) + list(range(main_count))
    for idx in order:
        data = batches[idx]
        if data is None:
            continue
        is_station = idx >= main_count
        school = station_key[idx - main_count] if is_station else ""
        records = ((data or {}).get("result") or {}).get("records") or []
        for r in records:
            xid = str(r.get("xwid") or "").strip()
            title = str(r.get("xwbt") or "").strip()
            if not title:
                continue
            url = _job91_notice_url(r)
            key = xid or url
            if not key or key in raw_seen:
                continue
            raw_seen.add(key)
            scanned += 1
            if key in seen:
                continue
            if not allow_retro and _is_retro_title(title):
                continue
            if is_station:
                row = dict(r)
                host, xxdm, _, _ = station_by_school[school]
                row["_station_host"] = host
                row["_station_xxdm"] = xxdm
                row["_station_school"] = school
                if not keyword and not _is_fair_title(title):
                    continue
                out.append(row)
                seen.add(key)
                continue
            if not keyword and not _is_nanjing_notice(r, title):
                continue
            seen.add(key)
            out.append(r)
    return out, scanned, errors


def _nju_notices(keyword, scanned):
    queries = [keyword] if keyword else ["双选会", "招聘会"]
    if keyword and not any(w in keyword for w in ("双选", "招聘", "宣讲", "公告")):
        queries.append(keyword + " 双选会")
    errors = []

    def _one(q):
        url = NJU_INFO + "?" + urllib.parse.urlencode(
            {"page": 0, "size": 30, "keywords": q})
        return _http(url, referer=NJU + "/career/info")

    batches, errs = _parallel_queries(queries, _one, workers=2)
    errors.extend(errs)
    allow_retro = _allow_retro(keyword)
    out, seen = [], set()
    for data in batches:
        if data is None:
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
            if not keyword and not _is_fair_title(title):
                continue
            if not allow_retro and _is_retro_title(title):
                continue
            seen.add(xid)
            out.append(r)
    return out, scanned, errors


def run_search(keyword=""):
    """并发执行三类来源检索，按固定来源顺序合并；返回结果、扫描计数与来源错误。"""
    kw = str(keyword or "").strip()[:40]
    now = _now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff_past = today - _dt.timedelta(days=45)
    errors = []

    with ThreadPoolExecutor(max_workers=3) as ex:
        f_fair = ex.submit(_job91_fairs, kw, 0)
        f_jnotice = ex.submit(_job91_notices, kw, 0)
        f_nju = ex.submit(_nju_notices, kw, 0)

        def _safe(fut, label):
            try:
                return fut.result()
            except Exception as exc:
                errors.append("%s失败：%s" % (label, str(exc)[:120]))
                return [], 0, []

        fair_rows, scanned_f, errs_f = _safe(f_fair, "91job双选会")
        job_rows, scanned_j, errs_j = _safe(f_jnotice, "91job公告")
        nju_rows, scanned_n, errs_n = _safe(f_nju, "南大就业网公告")
    for errs in (errs_f, errs_j, errs_n):
        errors.extend(errs)
    scanned = scanned_f + scanned_j + scanned_n

    events, upcoming, recent = [], [], []
    start_by_zid = {}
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
            "zphid": str(r.get("zphid") or "").strip(),
        }
        start_by_zid[item["zphid"]] = st
        (upcoming if st >= today else recent).append((st, item))
    upcoming.sort(key=lambda x: x[0])
    recent.sort(key=lambda x: x[0], reverse=True)
    picked = (upcoming if upcoming else recent[:10])[:24]
    events = [x[1] for x in picked]
    if events:
        counts, errs_r = _roster_counts([it.get("zphid") for it in events])
        errors.extend(errs_r)
        infos, errs_a = _announcement_infos(
            [it.get("zphid") for it in events], start_by_zid)
        errors.extend(errs_a)
        for it in events:
            n = counts.get(it.get("zphid"))
            info = infos.get(it.get("zphid")) or {}
            audience = info.get("audience") or "unknown"
            has_list = bool(info.get("has_list"))
            deadline = info.get("deadline") or ""
            passed = False
            if deadline:
                try:
                    passed = _dt.datetime.strptime(
                        deadline, "%Y-%m-%d %H:%M") <= now
                except Exception:
                    passed = False
            review_due = info.get("review_due") or ""
            due_passed = False
            if review_due:
                try:
                    due_passed = _dt.datetime.strptime(
                        review_due, "%Y-%m-%d %H:%M") <= now
                except Exception:
                    due_passed = False
            it["roster_count"] = n
            it["announcement_to"] = audience
            it["announcement_has_list"] = has_list
            it["signup_deadline"] = deadline
            it["deadline_passed"] = passed
            it["review_due"] = review_due
            it["review_basis"] = info.get("review_basis") or ""
            it["review_due_passed"] = due_passed
            it["final_basis"] = ""
            # 报名截止只是关闭信号，不是“名单已定稿”：仅公告明确给出名单
            # （公告附件/学生端公示）才认定完整；截止后即使有人报名也只能算 closed。
            if audience == "student" and (has_list or (n or 0) > 0):
                it["roster_state"] = "final"
                it["final_basis"] = "announcement_list"
            elif passed:
                it["roster_state"] = "closed"
            elif n is None:
                it["roster_state"] = None
            elif n == 0:
                it["roster_state"] = "empty"
            else:
                it["roster_state"] = "rolling"
            it["roster_complete"] = (it["final_basis"] == "announcement_list")
            if it["roster_complete"]:
                it["roster_incomplete_reason"] = ""
            elif passed:
                it["roster_incomplete_reason"] = "deadline_passed_no_list"
            elif (n or 0) > 0:
                it["roster_incomplete_reason"] = "deadline_only"
            elif n is None:
                it["roster_incomplete_reason"] = "roster_unknown"
            else:
                it["roster_incomplete_reason"] = "no_roster"

    allow_retro = _allow_retro(kw)
    notice_floor = today - _dt.timedelta(days=NOTICE_MAX_AGE_DAYS)
    notices = []
    for r in job_rows:
        title = str(r.get("xwbt") or "").strip()[:160]
        url = _job91_notice_url(r)
        if not title or not url.startswith(("http://", "https://")):
            continue
        if not allow_retro and _is_retro_title(title):
            continue
        pubs = str(r.get("fbsj") or "").strip()[:10]
        pub_dt = _parse_dt(pubs)
        if not kw and pub_dt and pub_dt < notice_floor:
            continue
        school = str(r.get("_station_school") or "").strip()
        notices.append({
            "title": title,
            "url": url,
            "source": "江苏91job",
            "meta": " · ".join(x for x in (pubs, school, "公告") if x),
            "kind": "notice",
            "date": pubs,
        })
    for r in nju_rows:
        title = str(r.get("title") or "").strip()[:160]
        xid = str(r.get("id") or "").strip()
        if not title or not xid:
            continue
        if not allow_retro and _is_retro_title(title):
            continue
        pubs = str(r.get("publishedAt") or "").strip()[:10]
        pub_dt = _parse_dt(pubs)
        if not kw and pub_dt and pub_dt < notice_floor:
            continue
        notices.append({
            "title": title,
            "url": "%s/career/info/%s" % (NJU, urllib.parse.quote(xid)),
            "source": "南京大学就业网",
            "meta": " · ".join(x for x in (pubs, "公告") if x),
            "kind": "notice",
            "date": pubs,
        })
    notices.sort(key=lambda x: x.get("date") or "", reverse=True)

    seen_urls = set()
    items = []
    for it in events + notices[:22]:
        u = it.get("url") or ""
        if not u or u in seen_urls:
            continue
        seen_urls.add(u)
        items.append(it)
        if len(items) >= 36:
            break
    return {"items": items, "scanned": scanned, "errors": errors}


def _worker(keyword):
    try:
        got = run_search(keyword)
        items = got["items"]
        source_errors = list(got.get("errors") or [])
        for err in source_errors:
            print("[fair_notices] %s" % err, file=sys.stderr)
        with _LOCK:
            _STATE["items"] = items
            _STATE["scanned"] = got["scanned"]
            _STATE["source_errors"] = source_errors
            _STATE["fetched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if items:
                _STATE["error"] = None
            elif source_errors:
                _STATE["error"] = "部分来源查询失败：%s" % source_errors[0][:80]
            else:
                _STATE["error"] = "未检索到相关结果，可换关键词重试。"
            _STATE["done"] = True
        _save_cache()
    except Exception as exc:
        print("[fair_notices] 检索失败：%s" % exc, file=sys.stderr)
        with _LOCK:
            _STATE["source_errors"] = ["检索失败：%s" % str(exc)[:120]]
            _STATE["error"] = "查询失败，请稍后重试。%s" % str(exc)[:80]
            _STATE["done"] = True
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
                       "source_errors": [],
                       "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "fetched_at": ""})
    threading.Thread(target=_worker, args=(kw,), daemon=True).start()
    return True


def status():
    with _LOCK:
        return dict(_STATE, items=list(_STATE["items"]),
                    source_errors=list(_STATE.get("source_errors") or []))


_load_cache()


def main():
    kw = " ".join(sys.argv[1:]).strip()
    got = run_search(kw)
    print("扫描 %d 条，保留 %d 条" % (got["scanned"], len(got["items"])))
    for it in got["items"]:
        print("-", it["kind"], "|", it["title"], "|", it.get("meta"), "|", it["url"])
    errors = got.get("errors") or []
    for err in errors:
        print("[错误] " + err, file=sys.stderr)
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
