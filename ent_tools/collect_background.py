# -*- coding: utf-8 -*-
"""不调用大模型的企业背景补采：按企业名找官网/公开页，抽取主营、城市、性质、行业。

只写独立的补采 JSON，不改 fair_roster、不改 company_jobs；每条结果保留来源 URL、
原文片段和采集时间，抓不到就标 miss，不编造。用 --names 传名单文件，支持断点续跑。

    python -X utf8 collect_background.py --names missing.txt --limit 10
    python -X utf8 collect_background.py --names missing.txt --workers 8
"""
from __future__ import annotations

import argparse
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import portal  # noqa: E402
import repository  # noqa: E402

DEFAULT_OUT = os.path.join(repository.DATA, "company_background_supplement.json")
CITIES = portal.CITIES
CITY_RE = re.compile(r"(?:地址|位于|坐落于?|注册地|总部|公司地址)[^。\n；;]{0,40}?("
                     + "|".join(sorted(CITIES, key=len, reverse=True)) + r")")
ABOUT_WORDS = ("关于我们", "公司简介", "企业简介", "公司概况", "集团简介", "关于",
               "业务范围", "主营业务", "公司介绍", "业务领域")
DIRECTORY_HOSTS = ("2743.com", "11467.com", "qixin.com", "aiqicha", "qcc.com",
                   "tianyancha", "baike", "liepin", "zhaopin", "51job",
                   "boss", "kanzhun", "sohu", "sina", "163.com")


def _clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _names_from(path):
    out, seen = [], set()
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            s = line.strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def _load_out(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("records"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"version": 1, "method": "rule_no_llm", "updated_at": "", "records": {}}


def _save_out(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _about_links(raw_html, base_url):
    out, seen = [], set()
    for m in re.finditer(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
                         raw_html or "", re.S | re.I):
        href = htmllib.unescape(m.group(1) or "").strip()
        text = _clean(re.sub(r"<[^>]+>", "", m.group(2) or ""))
        blob = href + " " + text
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        if not any(w in blob for w in ABOUT_WORDS):
            continue
        url = urllib.parse.urljoin(base_url, href)
        if url not in seen:
            seen.add(url)
            out.append(url)
        if len(out) >= 3:
            break
    return out


def _evidence(text, scope):
    if not scope or scope == "未知":
        return ""
    i = text.find(scope[:24])
    if i < 0:
        return ""
    return text[max(0, i - 40):i + len(scope) + 40][:220]


def _source_kind(url):
    u = str(url or "").lower()
    if not u:
        return ""
    if portal.is_agg(u) or any(h in u for h in DIRECTORY_HOSTS):
        return "third_party"
    if any(h in u for h in ("91job.org.cn", "ncss.cn", ".edu.cn", "bysjy", "job.")):
        return "campus_career"
    return "official_site"


ANNOUNCE_WORDS = ("校园招聘", "校招", "招聘公告", "招聘简章", "双选会", "招聘信息",
                  "应届生", "毕业生", "招聘岗位", "岗位需求", "招聘职位", "秋季招聘",
                  "春季招聘", "招聘启事")
SALARY_CTX_RE = re.compile(
    r"(?:月薪|年薪|薪资|薪酬|待遇|工资|综合收入)[^。\n；;]{0,70}?"
    r"(?:\d+(?:\.\d+)?\s*(?:[-~—–至]\s*\d+(?:\.\d+)?)?\s*(?:k|K|千|万|元|w|W)"
    r"[^\s。\n；;，,]{0,18})")
CITY_CTX_RE = re.compile(
    r"(?:工作地点|工作城市|工作地|工作地址|办公地点|上班地点|base|Base|BASE|工作区域)"
    r"[：:\s]{0,8}([^。\n；;]{1,100})")
JD_CTX_RE = re.compile(
    r"(?:岗位职责|工作职责|任职要求|岗位要求|任职资格|招聘岗位|岗位需求|招聘专业)"
    r"[：:\s]?([^。]{8,600})")
TITLE_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9（）()/+·\-]{2,24}?"
    r"(?:工程师|经理|专员|管培生|储备干部|技术员|设计师|研究员|销售|会计|顾问|助理|"
    r"主管|教师|医生|药师|焊工|操作工|质检员|开发|算法|测试|运维|文员|业务员|代表|"
    r"主任|总监|技师|讲师|分析师|策划|编辑|客服|库管|采购|人事|行政))")
_CITY_ALT = "|".join(sorted(CITIES, key=len, reverse=True))


def _bing_snippets(q, n=6):
    """带摘要的必应结果（只在公告检索里用）；失败不抛。"""
    out = []
    lock = getattr(portal, "_BING_LOCK", None)
    gap = getattr(portal, "_BING_GAP", 1.2)
    last = getattr(portal, "_BING_LAST", [0.0])

    def _run():
        try:
            html = portal.fetch("https://cn.bing.com/search?q=" + urllib.parse.quote(q))
        except Exception:
            return ""
        return html
    if lock is not None:
        with lock:
            wait = time.time() - last[0]
            if wait < gap:
                time.sleep(gap - wait)
            html = _run()
            last[0] = time.time()
    else:
        html = _run()
    for m in re.finditer(r'<li class="b_algo".*?</li>', html or "", re.S):
        block = m.group(0)
        link = re.search(r'<h2>\s*<a[^>]+href="([^"]+)"', block)
        title = re.search(r"<h2>(.*?)</h2>", block, re.S)
        if not link:
            continue
        title_t = _clean(re.sub(r"<[^>]+>", "", title.group(1))) if title else ""
        rest = re.sub(r"<h2>.*?</h2>", "", block, flags=re.S)
        snippet = _clean(re.sub(r"<[^>]+>", " ", rest))
        out.append({"url": htmllib.unescape(link.group(1)),
                    "title": title_t, "snippet": snippet})
        if len(out) >= n:
            break
    return out


def _announcement_fields(text):
    text = _clean(text)
    out = {}
    salaries = []
    for m in SALARY_CTX_RE.finditer(text):
        s = _clean(m.group(0))
        if s and s not in salaries:
            salaries.append(s[:90])
    if salaries:
        out["salary"] = "；".join(salaries[:3])
    cities = []
    for m in CITY_CTX_RE.finditer(text):
        seg = m.group(1)
        for c in re.findall(_CITY_ALT, seg):
            if c not in cities:
                cities.append(c)
    if cities:
        out["work_cities"] = cities[:8]
    jd = []
    for m in JD_CTX_RE.finditer(text):
        seg = _clean(m.group(0))
        if seg and seg not in jd:
            jd.append(seg[:300])
    if jd:
        out["jd_excerpt"] = "；".join(jd[:3])[:700]
    titles = []
    for m in TITLE_RE.finditer(text):
        t = m.group(1).strip("、，,：:；;（）() ")
        if 2 <= len(t) <= 24 and t not in titles and not t.startswith(("招聘", "公司", "岗位")):
            titles.append(t)
    if titles:
        out["job_titles"] = titles[:20]
    return out


def _collect_announcement(name, variants, strong):
    """查校招/招聘公告，抽岗位名、薪资、工作城市、职责片段；保留原页证据。"""
    portal.MODEL_ON.clear()
    short = portal.short_name(name)
    qn_list = []
    for qn in (short, name):
        qn = (qn or "").strip()
        if qn and qn not in qn_list:
            qn_list.append(qn)
    queries = []
    if qn_list:
        queries.append('"%s" 校园招聘 岗位 薪资 工作地点' % qn_list[0])
        queries.append('"%s" 招聘公告 岗位 任职要求' % qn_list[-1])
        variants_txt = " ".join((variants or [])[:1])
        if variants_txt:
            queries.append('"%s" 校招 招聘简章' % variants_txt)
    seen, candidates = set(), []
    for q in queries[:3]:
        for h in _bing_snippets(q, 6):
            url = h.get("url") or ""
            if not url or url in seen or any(s in url for s in portal.SKIP):
                continue
            blob = " ".join([h.get("title") or "", h.get("snippet") or "", url])
            if not any(w in blob for w in ANNOUNCE_WORDS):
                continue
            if not any(s in blob for s in strong):
                continue
            seen.add(url)
            h["official"] = not portal.is_agg(url)
            h["campus"] = any(h_k in url.lower() for h_k in
                              ("91job.org.cn", ".edu.cn", "ncss.cn", "bysjy"))
            candidates.append(h)
    candidates.sort(key=lambda x: (0 if x["campus"] else (1 if x["official"] else 2)))
    best = None
    checked, notes = [], []
    for cand in candidates[:6]:
        raw, text, why = _fetch_page(cand["url"], name, strong, variants)
        checked.append({"url": cand["url"], "ok": bool(text), "why": why})
        if text:
            fields = _announcement_fields(text)
            if any(fields.get(k) for k in ("salary", "work_cities", "jd_excerpt", "job_titles")):
                best = {
                    "status": "ok", "url": cand["url"], "title": cand["title"],
                    "source_kind": _source_kind(cand["url"]),
                    "via": "page", "evidence_text": _clean(text)[:400],
                    "checked_pages": len(checked),
                    "notes": "；".join(dict.fromkeys(notes))[:200], **fields}
                break
            if not best:
                best = {"status": "partial", "url": cand["url"], "title": cand["title"],
                        "source_kind": _source_kind(cand["url"]), "via": "page",
                        "evidence_text": _clean(text)[:400],
                        "checked_pages": len(checked),
                        "notes": "；".join(dict.fromkeys(notes))[:200], **fields}
        else:
            if why:
                notes.append(why)
            snip = _clean((cand.get("title") or "") + " " + (cand.get("snippet") or ""))
            fields = _announcement_fields(snip)
            if any(fields.get(k) for k in ("salary", "work_cities", "jd_excerpt", "job_titles")):
                item = {"status": "partial", "url": cand["url"],
                        "title": cand["title"], "source_kind": "search_snippet",
                        "via": "search_snippet", "evidence_text": snip[:400],
                        "checked_pages": len(checked),
                        "notes": "页面抓取失败，仅用搜索摘要：" + "；".join(dict.fromkeys(notes))[:160],
                        **fields}
                if not best or (best.get("status") != "ok"):
                    best = item
    if not best:
        return {"status": "miss", "url": "", "title": "", "source_kind": "",
                "via": "", "evidence_text": "", "checked_pages": len(checked),
                "notes": "；".join(dict.fromkeys(notes))[:200]}
    return best


def _precise_city(name, text, url):
    by_name = portal.name_city(name)
    if by_name:
        return by_name, "企业名前缀"
    if _source_kind(url) == "official_site":
        m = CITY_RE.search(text or "")
        if m:
            return m.group(1), "官网地址/所在地"
    return "", ""


def _fetch_page(url, name, strong, variants):
    try:
        raw = portal.fetch(url, timeout=12)
    except Exception as exc:
        return None, "", "fetch失败:%s" % str(exc)[:50]
    if not raw or len(raw) < 200:
        return None, "", "页面过短"
    text = portal.strip_html(raw)
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    if m:
        title = _clean(re.sub(r"<[^>]+>", "", m.group(1)))
    if len(text) < 200:
        return None, "", "正文过短"
    if not portal.page_matches(text, title, url, strong, variants):
        return None, "", "页面与企业名不匹配"
    return raw, text, ""


def _collect_one(name, fair_ids, include_announce=True):
    portal.MODEL_ON.clear()
    variants = portal.brand_names(name)
    short = portal.short_name(name)
    strong = []
    for v in (name, short):
        v = re.sub(r"\s+", "", v or "")
        if len(v) >= 4 and v not in strong:
            strong.append(v)
    queries = []
    for qn in [short, name] + variants[:2]:
        qn = (qn or "").strip()
        if not qn:
            continue
        q = '"%s"' % qn
        if q not in queries:
            queries.append(q)
    seen_urls, candidates = set(), []
    # 官网检索与校招公告互不依赖：并发跑，官网候选页仍按原顺序串行选优。
    ann, ann_pool, ann_fut = None, None, None
    if include_announce:
        ann_pool = ThreadPoolExecutor(max_workers=1)
        ann_fut = ann_pool.submit(_collect_announcement, name, variants, strong)
    try:
        for q in queries[:3]:
            try:
                hits = portal.bing(q, 6)
            except Exception:
                hits = []
            for h in hits:
                url = h.get("url") or ""
                if not url or url in seen_urls:
                    continue
                if any(s in url for s in portal.SKIP):
                    continue
                seen_urls.add(url)
                candidates.append({"url": url, "title": h.get("title") or "",
                                   "official": not portal.is_agg(url)})
        candidates.sort(key=lambda x: (0 if x["official"] else 1))
        checked, miss_notes = [], []
        best_scope = ""
        best_url = ""
        best_text = ""
        best_city = ""
        best_city_src = ""
        best_nature = "未知"
        best_industry = "未知"
        for cand in candidates[:8]:
            raw, text, why = _fetch_page(cand["url"], name, strong, variants)
            checked.append({"url": cand["url"], "ok": bool(text), "why": why})
            if not text:
                if why:
                    miss_notes.append(why)
                continue
            scope = portal.guess_scope(text)
            pages = [(cand["url"], text)]
            if scope == "未知" and cand["official"]:
                for link in _about_links(raw, cand["url"])[:2]:
                    raw2, text2, _ = _fetch_page(link, name, strong, variants)
                    if text2:
                        pages.append((link, text2))
                        scope = portal.guess_scope(text2)
                        if scope != "未知":
                            break
            for url, txt in pages:
                sc = portal.guess_scope(txt)
                if sc != "未知":
                    city, city_src = _precise_city(name, txt, url)
                    best_scope, best_url, best_text = sc, url, txt
                    best_city, best_city_src = city, city_src
                    best_nature = portal.guess_nature(txt)
                    best_industry = portal.guess_industry((sc + " " + txt[:2500]))
                    break
            else:
                city, city_src = _precise_city(name, text, cand["url"])
                if not best_url and cand["official"]:
                    best_url, best_text = cand["url"], text
                    best_city, best_city_src = city, city_src
                    best_nature = portal.guess_nature(text)
                    best_industry = portal.guess_industry(text)
            if best_scope:
                break
        status = "ok" if best_scope else ("partial" if best_url else "miss")
    finally:
        if ann_fut is not None:
            try:
                ann = ann_fut.result()
            except Exception as exc:
                ann = {"status": "miss", "url": "", "title": "", "source_kind": "",
                       "via": "", "evidence_text": "", "checked_pages": 0,
                       "notes": "公告异常:%s" % str(exc)[:120]}
            ann_pool.shutdown(wait=True)
    rec = {
        "name": name,
        "fair_ids": sorted(fair_ids),
        "status": status,
        "biz_scope": best_scope or "",
        "city": best_city or "",
        "city_source": best_city_src,
        "nature": best_nature if best_scope or best_url else "未知",
        "industry": best_industry if best_scope or best_url else "未知",
        "industry_is_guess": True,
        "source_url": best_url,
        "source_kind": _source_kind(best_url),
        "evidence_text": _evidence(best_text, best_scope) if best_scope else "",
        "method": "rule_no_llm",
        "collected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "checked_pages": len(checked),
        "notes": "；".join(dict.fromkeys(miss_notes))[:200],
    }
    if ann:
        rec["announcement"] = ann
        rec["work_cities"] = ann.get("work_cities") or []
        rec["salary"] = ann.get("salary") or ""
        rec["job_titles"] = ann.get("job_titles") or []
        if not rec["city"] and rec["work_cities"]:
            rec["city"] = rec["work_cities"][0]
            rec["city_source"] = "校招公告工作地"
        if rec["status"] == "miss" and ann.get("status") in ("ok", "partial"):
            rec["status"] = "partial"
            rec["notes"] = (rec["notes"] + "；" +
                            (ann.get("notes") or "公告补充")).strip("；")[:200]
    return name, rec


def _announce_task(name, fair_ids, old):
    portal.MODEL_ON.clear()
    variants = portal.brand_names(name)
    short = portal.short_name(name)
    strong = [re.sub(r"\s+", "", x) for x in (name, short)
              if len(re.sub(r"\s+", "", x or "")) >= 4]
    ann = _collect_announcement(name, variants, strong)
    rec = dict(old or {"name": name, "fair_ids": fair_ids,
                       "method": "rule_no_llm"})
    rec["announcement"] = ann
    rec["work_cities"] = ann.get("work_cities") or []
    rec["salary"] = ann.get("salary") or ""
    rec["job_titles"] = ann.get("job_titles") or []
    if not rec.get("city") and rec["work_cities"]:
        rec["city"] = rec["work_cities"][0]
        rec["city_source"] = "校招公告工作地"
    if (rec.get("status") in (None, "miss")
            and ann.get("status") in ("ok", "partial")):
        rec["status"] = "partial"
    return name, rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", required=True, help="每行一个企业名")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--force", action="store_true", help="已采过的也重跑")
    ap.add_argument("--fair-map", default="", help="JSON: {企业名: [场次...]}")
    ap.add_argument("--announce-only", action="store_true",
                    help="只补校招公告（岗位/薪资/工作城市），保留已有官网资料")
    ap.add_argument("--no-announce", action="store_true", help="不查校招公告")
    ap.add_argument("--force-announce", action="store_true",
                    help="公告已 ok 的也重查")
    args = ap.parse_args()

    portal.MODEL_ON.clear()
    names = _names_from(args.names)
    fair_map = {}
    if args.fair_map and os.path.isfile(args.fair_map):
        with open(args.fair_map, encoding="utf-8") as f:
            fair_map = json.load(f) or {}
    data = _load_out(args.out)
    recs = data["records"]
    todo = []
    if args.announce_only:
        for n in names:
            old = recs.get(n) or {}
            ann = old.get("announcement") or {}
            if not args.force_announce and ann.get("status") == "ok":
                continue
            todo.append(n)
    else:
        for n in names:
            if not args.force and (recs.get(n) or {}).get("status") == "ok":
                continue
            todo.append(n)
    if args.limit:
        todo = todo[: args.limit]
    print("待补采 %d 家（已有记录 %d，跳过已完成，公告模式=%s）"
          % (len(todo), len(recs), bool(args.announce_only)), flush=True)
    if not todo:
        return 0
    done = 0
    saved_at = time.time()
    unsaved = 0

    def _checkpoint():
        nonlocal unsaved, saved_at
        unsaved += 1
        if unsaved >= 10 or (time.time() - saved_at) >= 2.0:
            _save_out(args.out, data)
            saved_at = time.time()
            unsaved = 0

    try:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            if args.announce_only:
                futs = {pool.submit(_announce_task, n, fair_map.get(n) or [],
                                    recs.get(n)): n for n in todo}
            else:
                futs = {pool.submit(_collect_one, n, fair_map.get(n) or [],
                                    not args.no_announce): n for n in todo}
            for fut in as_completed(futs):
                n = futs[fut]
                try:
                    _, rec = fut.result()
                except Exception as exc:
                    rec = {
                        "name": n, "fair_ids": fair_map.get(n) or [],
                        "status": "miss", "biz_scope": "", "city": "",
                        "city_source": "", "nature": "未知", "industry": "未知",
                        "source_url": "", "evidence_text": "",
                        "method": "rule_no_llm",
                        "collected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "checked_pages": 0,
                        "notes": "采集异常:%s" % str(exc)[:120],
                    }
                recs[n] = rec
                done += 1
                _checkpoint()
                ann = rec.get("announcement") or {}
                print("[%d/%d] %-4s %-34s scope=%s city=%s ann=%s" % (
                    done, len(todo), rec.get("status", ""), n[:32],
                    ("有" if rec.get("biz_scope") else "无"),
                    rec.get("city") or "?",
                    ann.get("status") or "-"), flush=True)
    finally:
        if unsaved:
            _save_out(args.out, data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
