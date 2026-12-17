# -*- coding: utf-8 -*-
"""并行全指标搜索采集流程离线测试（假搜索/假抓取/假模型，不联网不写库）。"""
import copy
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import collect_company_search as c  # noqa: E402
import company_metrics as M  # noqa: E402
import repository  # noqa: E402

X = "南京星河科技有限公司"
Y = "苏州云帆制造有限公司"
BAD = "无锡断网测试有限公司"


class ConcurrencyTracker:
    """记录并发峰值；enter 时等到至少两路并发（或超时），串行实现会失败。"""

    def __init__(self, timeout=2.0):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.event = threading.Event()
        self.timeout = timeout
        self.calls = []

    def enter(self, tag=""):
        with self.lock:
            self.calls.append(tag)
            self.active += 1
            if self.active > self.max_active:
                self.max_active = self.active
                if self.max_active >= 2:
                    self.event.set()
        self.event.wait(self.timeout)

    def leave(self):
        with self.lock:
            self.active -= 1


def _sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def texts_for(name, prov, city, nature_word, biz, staff, work_place,
              rank_quote, top_quote, extra_rank, growth_quote, extra_growth):
    about = (
        f"{name}成立于2008年，位于{prov}省{city}市，是一家{nature_word}企业，"
        f"专注于{biz}。公司员工{staff}人，总部设在{city}市高新区。工作地点：{city}。"
        "公司坚持创新驱动发展，拥有完善的研发、生产与质量管理体系。"
    ) * 3
    rank = (
        f"{name}{rank_quote}，并{top_quote}。{extra_rank}"
        "本次评选覆盖全国规模以上企业，榜单由行业协会公开发布。"
    ) * 3
    growth = (
        f"{name}{growth_quote}。{extra_growth}"
        "公司经营稳健，持续加大研发投入并扩大产能。"
    ) * 3
    jobs = (
        f"{name}2026届校园招聘启动，工作地点：{work_place}。简历投递截止2025年11月30日。"
        "岗位名称：研发工程师 学历：本科及以上 专业：机械电子 薪资：15-20万/年；"
        "岗位名称：算法工程师 学历：硕士 专业：计算机 薪资：25-30万/年。"
        "福利：五险一金、人才公寓、导师制、网申、笔试、面试。欢迎应届毕业生投递简历。"
    ) * 2
    social = (
        f"{name}社会招聘：岗位名称：研发工程师 工作地点：{work_place} 薪资：15-20万/年。"
        "提供五险一金与人才公寓，欢迎有经验的专业人士投递简历。"
    ) * 3
    return {"about": about, "rank": rank, "growth": growth, "jobs": jobs, "social": social}


SPEC = {
    X: {
        "cid": "x", "prov": "江苏", "city": "南京", "nature": "国企",
        "nature_word": "国有控股", "biz": "工业机器人及智能装备的研发、制造与销售",
        "segment": "工业机器人及智能装备", "scale": "大型", "staff": "3000余",
        "work_place": "南京、苏州", "work_cities": ["南京", "苏州"],
        "rank_list": "2025中国制造业500强", "rank_tier": "china500",
        "rank_quote": "荣登2025中国制造业500强第88位",
        "top_quote": "获评国家级专精特新小巨人企业",
        "extra_rank": "公司凭借工业机器人及智能装备的制造实力入选中国制造业500强。",
        "growth_quote": "2025年营业收入同比增长25%",
        "growth_value": "25%", "growth_note": "2025年营收同比增长25%",
        "extra_growth": "公司入选江苏省瞪羚企业，并持续拓展智能装备应用领域。",
        "top_evidence": "获评国家级专精特新小巨人企业",
    },
    Y: {
        "cid": "y", "prov": "江苏", "city": "苏州", "nature": "民企",
        "nature_word": "民营", "biz": "汽车零部件及精密结构件的研发、制造与销售",
        "segment": "汽车零部件及精密结构件", "scale": "大型", "staff": "1200余",
        "work_place": "苏州", "work_cities": ["苏州"],
        "rank_list": "2025中国汽车零部件百强企业", "rank_tier": "province100",
        "rank_quote": "入选2025中国汽车零部件百强企业第30位",
        "top_quote": "获评省级专精特新中小企业",
        "extra_rank": "公司凭借汽车零部件制造实力入选百强企业。",
        "growth_quote": "2023年至2025年营业收入复合增长率为18%",
        "growth_value": "18%", "growth_note": "近三年营收复合增长率18%",
        "extra_growth": "公司新的生产基地已投产，并入选苏州市瞪羚企业。",
        "top_evidence": "获评省级专精特新中小企业",
    },
}

TEXTS = {}
for _name, _s in SPEC.items():
    TEXTS[_name] = texts_for(
        _name, _s["prov"], _s["city"], _s["nature_word"], _s["biz"], _s["staff"],
        _s["work_place"], _s["rank_quote"], _s["top_quote"], _s["extra_rank"],
        _s["growth_quote"], _s["extra_growth"])


def urls_for(name, spec):
    cid = spec["cid"]
    return {
        "campus": f"https://campus.example.com/{cid}/jobs",
        "social": f"https://zhaopin.example.com/{cid}/social",
        "about": f"https://www.example.com/{cid}/about",
        "rank": f"https://news.example.com/{cid}/rank",
        "growth": f"https://news.example.com/{cid}/growth",
    }


URLS = {n: urls_for(n, SPEC[n]) for n in SPEC}


def raw_for(name, spec):
    t = TEXTS[name]
    u = URLS[name]
    wc = spec["work_cities"]
    city_quote = f"位于{spec['prov']}省{spec['city']}市"
    biz_quote = f"专注于{spec['biz']}"
    return {
        "unit_type": "企业", "nature": spec["nature"], "city": spec["city"],
        "province": spec["prov"], "industry": "制造", "scale_tier": spec["scale"],
        "is_listed": None, "work_cities": wc,
        "biz_scope": spec["biz"], "ind_code": "mech",
        "jobSource": "校招公告",
        "jobs": [
            {"title": "研发工程师", "duty": "负责产品研发", "place": spec["work_place"],
             "stage": "校招", "requirements": "本科及以上，机械电子专业",
             "headcount": 5, "urgency": "高", "group": "研发中心", "salary": "15-20万/年"},
            {"title": "算法工程师", "duty": "负责算法开发", "place": spec["work_place"],
             "stage": "校招", "requirements": "硕士，计算机专业",
             "headcount": "未知", "urgency": "中", "group": "算法部", "salary": "25-30万/年"},
        ],
        "jobEvidence": f"2026届校园招聘启动，工作地点：{spec['work_place']}。",
        "rank": {"hits": [{
            "list": spec["rank_list"], "year": "2025", "rank": "30",
            "rank_dim": "scale", "rank_tier": spec["rank_tier"],
            "confidence": "high", "group_scope": "本主体",
            "quote": spec["rank_quote"],
        }]},
        "segment": spec["segment"], "segment_evidence": biz_quote,
        "segment_leader": "third_party_top", "segment_leader_evidence": spec["top_evidence"],
        "growth_tier": "rising_star", "growth_note": spec["growth_note"],
        "growth_evidence": spec["growth_quote"],
        "growth_hits": [{
            "report": "2025年度经营数据", "year": "2025",
            "metric": "营业收入增速", "value": spec["growth_value"], "rank": "",
            "confidence": "high", "cls": "A", "quote": spec["growth_quote"],
        }],
        "clues": [{"field": "福利待遇", "value": "五险一金、人才公寓",
                   "quote": "五险一金、人才公寓、导师制、网申、笔试、面试。"}],
        "evidence": {
            "city": city_quote, "province": city_quote,
            "nature": f"是一家{spec['nature_word']}企业",
            "industry": biz_quote, "scale_tier": f"公司员工{spec['staff']}人",
            "work_cities": f"工作地点：{spec['work_place']}。",
            "biz_scope": biz_quote, "segment": biz_quote,
        },
    }


RAW = {n: raw_for(n, SPEC[n]) for n in SPEC}


class FakeWeb:
    """假搜索/抓取/渲染/模型；记录调用、并发峰值与 URL。"""

    def __init__(self, names=(X, Y), raise_search_for=None, fetch_delays=None):
        self.names = names
        self.raise_search_for = raise_search_for or ()
        self.fetch_delays = fetch_delays or {}
        self.search_tracker = ConcurrencyTracker()
        self.fetch_tracker = ConcurrencyTracker()
        self.render_tracker = ConcurrencyTracker()
        self.llm_calls = []
        self.lock = threading.Lock()

    def _name_for_text(self, text):
        for n in self.names:
            if n in text:
                return n
        return None

    def search(self, q, keys):
        token = self._name_for_text(q) or self._name_for_text(" ".join(keys or []))
        self.search_tracker.enter(q)
        try:
            if token in self.raise_search_for:
                raise RuntimeError("模拟搜索失败 " + token)
            spec = SPEC[token]
            u = URLS[token]
            if "校园招聘" in q:
                url, title = u["campus"], token + " 2026届校园招聘"
            elif "招聘" in q:
                url, title = u["social"], token + " 社会招聘"
            elif "500强" in q or "百强" in q:
                url, title = u["rank"], token + " 荣登行业榜单"
            elif "营收" in q:
                url, title = u["growth"], token + " 经营增长"
            else:
                url, title = u["about"], token + " 公司简介"
            time.sleep(0.01)
            return [{"url": url, "title": title, "engine": "fake"}]
        finally:
            self.search_tracker.leave()

    def fetch(self, url):
        self.fetch_tracker.enter(url)
        try:
            delay = 0.0
            for key in ("about", "rank", "growth", "jobs", "social"):
                if f"/{key}" in url:
                    delay = self.fetch_delays.get(key, 0.0)
                    break
            if delay:
                time.sleep(delay)
            for name, u in URLS.items():
                if url == u["campus"]:
                    return "正在加载招聘页面，请稍候……"
                if url == u["social"]:
                    return "正在加载社会招聘页面，请稍候……"
                if url == u["about"]:
                    return TEXTS[name]["about"]
                if url == u["rank"]:
                    return TEXTS[name]["rank"]
                if url == u["growth"]:
                    return TEXTS[name]["growth"]
            raise RuntimeError("未知 URL: " + url)
        finally:
            self.fetch_tracker.leave()

    def render(self, url):
        self.render_tracker.enter(url)
        try:
            for name, u in URLS.items():
                if url == u["campus"]:
                    return TEXTS[name]["jobs"]
                if url == u["social"]:
                    return TEXTS[name]["social"]
            raise RuntimeError("未知渲染 URL: " + url)
        finally:
            self.render_tracker.leave()

    def llm(self, name, prompt):
        with self.lock:
            self.llm_calls.append((name, prompt))
        if name not in RAW:
            raise RuntimeError("未知企业 " + name)
        time.sleep(0.01)
        return copy.deepcopy(RAW[name])


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_record(out_dir, name):
    return read_json(os.path.join(out_dir, "records", _sha1(name)[:16] + ".json"))


class QueryPlanTests(unittest.TestCase):
    def test_plan_covers_all_metrics_and_dedupes_queries(self):
        plan = c.build_query_plan(X)
        kinds = {p["kind"] for p in plan}
        for need in ("jobs_campus", "jobs_social", "profile", "profile_full", "rank", "growth",
                     "profile_official", "listing", "jobs_campus_source",
                     "jobs_social_source", "rank_auth", "growth_report"):
            self.assertIn(need, kinds)
        qs = [p["q"] for p in plan]
        self.assertEqual(len(qs), len(set(qs)))
        for p in plan:
            self.assertIn(X, p["keys"])
            self.assertIn("南京星河科技", p["keys"])

    def test_gap_query_plan_is_bounded_targeted_and_deduped(self):
        seen = {p["q"] for p in c.build_query_plan(X)}
        gaps = ["growth", "rank", "jobs_campus", "listing"]
        items = c.build_gap_query_plan(X, gaps, seen, limit=3)
        self.assertEqual(len(items), 3)
        self.assertEqual([it["gap_metric"] for it in items],
                         ["listing", "jobs_campus", "rank"])
        for it in items:
            self.assertEqual(it["round"], 2)
            self.assertNotIn(it["q"], seen)
            self.assertIn(X, it["keys"])

    def test_candidates_dedupe_and_order_follow_plan(self):
        plan = [
            {"kind": "a", "results": [
                {"url": "https://e.com/1", "title": "t1"},
                {"url": "https://e.com/2", "title": "t2"},
                {"url": "https://e.com/3", "title": "t3"}]},
            {"kind": "b", "results": [
                {"url": "https://e.com/2", "title": "t2"},
                {"url": "https://e.com/4", "title": "t4"},
                {"url": "https://zhihu.com/question/1", "title": "skip"}]},
        ]
        got = c.candidates_from_plan(plan, per_query=2, max_candidates=10)
        self.assertEqual([x["url"] for x in got],
                         ["https://e.com/1", "https://e.com/2", "https://e.com/4"])
        self.assertEqual(got[0]["kind"], "a")
        self.assertEqual(got[2]["kind"], "b")


class ParallelSearchTests(unittest.TestCase):
    def test_parallel_collect_full_metrics_outputs_and_deterministic_order(self):
        db_before = {}
        for p in (repository.LIVE_DB, repository.ENRICH_DB):
            try:
                st = os.stat(p)
                db_before[p] = (st.st_size, st.st_mtime_ns)
            except OSError:
                db_before[p] = None
        fake = FakeWeb(fetch_delays={"about": 0.05, "rank": 0.01, "growth": 0.03})
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "run")
            runner = c.CompanySearchRunner(
                out, [X, Y], deps={
                    "search": fake.search, "fetch": fake.fetch,
                    "render": fake.render, "llm": fake.llm, "override": {}},
                workers=2, query_workers=4, fetch_workers=4, render_workers=2,
                llm_workers=2, use_model=True, resume=True)
            summary = runner.run()
            self.assertEqual(summary["status_counts"], {"ok": 2}, summary)
            self.assertEqual(summary["records_written"], 2)
            self.assertEqual(summary["failures_count"], 0)
            self.assertEqual(summary["incomplete_count"], 0)
            self.assertEqual(summary["invalid_count"], 0)

            # 并发与去重：搜索/抓取/JS 渲染都真的并行了，且每个唯一查询/URL 只跑一次
            self.assertGreaterEqual(fake.search_tracker.max_active, 2)
            self.assertGreaterEqual(fake.fetch_tracker.max_active, 2)
            self.assertGreaterEqual(fake.render_tracker.max_active, 2)
            self.assertEqual(len(fake.search_tracker.calls),
                             len(set(fake.search_tracker.calls)))
            self.assertEqual(len(fake.search_tracker.calls),
                             summary["stats"]["queries_unique"])
            self.assertEqual(len(fake.fetch_tracker.calls), 10)
            self.assertEqual(len(set(fake.fetch_tracker.calls)), 10)
            self.assertEqual(len(fake.render_tracker.calls), 4)
            self.assertEqual(len(fake.llm_calls), 2)
            self.assertEqual({n for n, _ in fake.llm_calls}, {X, Y})
            for _n, prompt in fake.llm_calls:
                self.assertIn("rank", prompt)
                self.assertIn("growth_tier", prompt)
                self.assertIn("工作地点", prompt)

            # 原始证据包：并发抓取后页面顺序仍按候选顺序，先落盘
            for name in (X, Y):
                pack = read_json(os.path.join(
                    out, "raw_packs", _sha1(name)[:16] + ".json"))
                u = URLS[name]
                self.assertEqual([p["url"] for p in pack["pages"]],
                                 [u["campus"], u["social"], u["about"], u["rank"], u["growth"]])
                self.assertEqual([p["fetch"] for p in pack["pages"]],
                                 ["js", "js", "http", "http", "http"])
                self.assertTrue(len(pack["queries"]) >= 6)
                self.assertEqual(len(pack["candidates"]), 5)

            # 全指标落地
            rx = read_record(out, X)
            ry = read_record(out, Y)
            self.assertEqual(rx["mode"], "model")
            self.assertEqual(rx["validation_errors"], [])
            self.assertEqual(rx["validation_warnings"], [])
            self.assertEqual(rx["missing"], [])
            self.assertEqual((rx["city"], rx["province"], rx["nature"], rx["industry"]),
                             ("南京", "江苏", "国企", "制造"))
            self.assertEqual(rx["scale_tier"], "大型")
            self.assertEqual(rx["work_cities"], ["南京", "苏州"])
            self.assertEqual(rx["biz_scope"], SPEC[X]["biz"])
            self.assertEqual(rx["ind_code"], "mech")
            self.assertEqual(rx["ind_conf"], "model")
            self.assertEqual(rx["industry_rank_label"], "榜单在列")
            self.assertEqual(rx["rank_checked"], "1")
            self.assertEqual(rx["rank_tier"], "national_leader")
            self.assertEqual(rx["rank_dim"], "merged")
            self.assertEqual(rx["rank_hits"][0]["list"], "2025中国制造业500强")
            self.assertEqual(rx["rank_hits"][0]["source_url"], URLS[X]["rank"])
            self.assertEqual(rx["rank_hits"][0]["group_scope"], "本主体")
            self.assertEqual(rx["segment"], SPEC[X]["segment"])
            self.assertEqual(rx["segment_source_url"], URLS[X]["about"])
            self.assertEqual(rx["segment_leader"], "third_party_top")
            self.assertEqual(rx["segment_leader_url"], URLS[X]["rank"])
            self.assertEqual(rx["growth_tier"], "rising_star")
            self.assertEqual(rx["growth_evidence_url"], URLS[X]["growth"])
            self.assertEqual(rx["growth_hits"][0]["value"], "25%")
            self.assertEqual(rx["growth_hits"][0]["source_url"], URLS[X]["growth"])
            self.assertEqual(rx["jobSource"], "校招公告")
            self.assertEqual(rx["jobEvidence"], "2026届校园招聘启动，工作地点：南京、苏州。")
            self.assertEqual([j["title"] for j in rx["jobs"]], ["研发工程师", "算法工程师"])
            self.assertEqual(rx["jobs"][0]["salary"], "15-20万/年")
            self.assertEqual(rx["jobs"][0]["salary_source_url"], URLS[X]["campus"])
            self.assertEqual(rx["jobs"][0]["source_url"], URLS[X]["campus"])
            self.assertIn("工作地点：南京、苏州", rx["jobs"][0]["requirements"])
            self.assertIn("福利待遇", [cl["field"] for cl in rx["clues"]])
            for cl in rx["clues"]:
                self.assertIn(cl["source_url"], {p["url"] for p in read_json(os.path.join(
                    out, "raw_packs", _sha1(X)[:16] + ".json"))["pages"]})

            self.assertEqual(ry["validation_errors"], [])
            self.assertEqual((ry["city"], ry["province"], ry["nature"], ry["industry"]),
                             ("苏州", "江苏", "民企", "制造"))
            self.assertEqual(ry["work_cities"], ["苏州"])
            self.assertEqual(ry["rank_tier"], "niche")
            self.assertEqual(ry["growth_tier"], "rising_star")
            self.assertEqual(ry["growth_hits"][0]["value"], "18%")
            self.assertEqual(ry["jobs"][0]["salary"], "15-20万/年")
            self.assertEqual(ry["jobs"][0]["salary_source_url"], URLS[Y]["campus"])
            self.assertEqual(ry["validation_errors"], [])
            self.assertEqual(ry["missing"], [])

            # 输出文件与覆盖率
            cov = read_json(os.path.join(out, "coverage_report.json"))["coverage"]
            self.assertEqual(cov["metrics"]["rank"]["榜单在列"], 2)
            self.assertEqual(cov["metrics"]["segment"]["third_party_top"], 2)
            self.assertEqual(cov["metrics"]["growth"]["rising_star"], 2)
            self.assertEqual(cov["metrics"]["ind_code"]["known"], 2)
            self.assertEqual(cov["metrics"]["jobs"]["total_jobs"], 4)
            self.assertEqual(cov["metrics"]["jobs"]["jobs_with_salary_url"], 4)
            self.assertEqual(cov["fields"]["city"]["rate"], 1.0)
            self.assertEqual(cov["fields"]["industry_rank_label"]["rate"], 1.0)
            self.assertEqual(cov["fields"]["growth_tier"]["rate"], 1.0)
            self.assertEqual(cov["fields"]["clues"]["filled"], 2)
            for fn in ("records.jsonl", "state.json", "summary.json", "failures.json",
                       "incomplete.json", "coverage_report.md"):
                self.assertTrue(os.path.exists(os.path.join(out, fn)), fn)
            with open(os.path.join(out, "records.jsonl"), encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(rows), 2)
            # 隔离环境：输出目录里没有 sqlite 文件
            for root, _dirs, files in os.walk(out):
                for fn in files:
                    self.assertFalse(fn.endswith((".db", ".sqlite", ".sqlite3")), fn)
        for p, before in db_before.items():
            try:
                st = os.stat(p)
                now = (st.st_size, st.st_mtime_ns)
            except OSError:
                now = None
            self.assertEqual(now, before, "不应触碰活库 %s" % p)

    def test_resume_reuses_records_and_raw_pack_without_network(self):
        fake = FakeWeb()
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "run")
            kwargs = dict(workers=2, query_workers=4, fetch_workers=4, render_workers=2,
                          llm_workers=2, use_model=True, resume=True, override={})
            first = c.CompanySearchRunner(out, [X, Y], deps={
                "search": fake.search, "fetch": fake.fetch, "render": fake.render,
                "llm": fake.llm}, **kwargs).run()
            self.assertEqual(first["status_counts"], {"ok": 2})

            # 第二次：记录都在，网络/模型一次都不应调用
            calls = {"search": 0, "fetch": 0, "render": 0, "llm": 0}

            def boom(name):
                def fn(*_a, **_kw):
                    calls[name] += 1
                    raise AssertionError("resume 不应调用 " + name)
                return fn

            second = c.CompanySearchRunner(out, [X, Y], deps={
                "search": boom("search"), "fetch": boom("fetch"),
                "render": boom("render"), "llm": boom("llm")}, **kwargs).run()
            self.assertEqual(second["status_counts"], {"ok": 2})
            self.assertEqual(calls, {"search": 0, "fetch": 0, "render": 0, "llm": 0})

            # 删掉一家记录：应只用已落盘 raw_pack 重新抽取，绝不重新搜索/抓取
            os.remove(os.path.join(out, "records", _sha1(X)[:16] + ".json"))
            llm_calls = []
            third = c.CompanySearchRunner(out, [X, Y], deps={
                "search": boom("search"), "fetch": boom("fetch"),
                "render": boom("render"),
                "llm": lambda name, prompt: (llm_calls.append(name) or copy.deepcopy(RAW[name])),
            }, **kwargs).run()
            self.assertEqual(third["status_counts"], {"ok": 2})
            self.assertEqual(calls, {"search": 0, "fetch": 0, "render": 0, "llm": 0})
            self.assertEqual(llm_calls, [X])
            again = read_record(out, X)
            self.assertEqual(again["mode"], "model")
            self.assertEqual(again["city"], "南京")
            self.assertEqual(again["validation_errors"], [])

    def test_parallel_failure_isolated_and_reported(self):
        fake = FakeWeb(names=(X, BAD), raise_search_for=(BAD,))
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "run")
            summary = c.CompanySearchRunner(
                out, [X, BAD], deps={
                    "search": fake.search, "fetch": fake.fetch,
                    "render": fake.render, "llm": fake.llm, "override": {}},
                workers=2, query_workers=4, fetch_workers=4, render_workers=2,
                use_model=True, resume=True).run()
            self.assertEqual(summary["status_counts"].get("ok"), 1)
            self.assertEqual(summary["status_counts"].get("no_pages"), 1)
            self.assertEqual(summary["failures_count"], 1)
            self.assertEqual(summary["stats"]["query_errors"] > 0, True)
            ok_rec = read_record(out, X)
            self.assertEqual(ok_rec["validation_errors"], [])
            bad_rec = read_record(out, BAD)
            self.assertEqual(bad_rec["status"], "no_pages")
            self.assertEqual(bad_rec["jobs"], [])
            self.assertEqual(bad_rec["industry_rank_label"], "")
            failures = read_json(os.path.join(out, "failures.json"))
            self.assertEqual(failures["count"], 1)
            self.assertEqual(failures["items"][0]["name"], BAD)
            self.assertEqual(failures["items"][0]["status"], "no_pages")
            state = read_json(os.path.join(out, "state.json"))
            self.assertEqual(set(state["receipts"]), {X, BAD})
            self.assertEqual(state["receipts"][BAD]["status"], "no_pages")
            # 坏企业的记录不应被算作有档案企业
            cov = read_json(os.path.join(out, "coverage_report.json"))["coverage"]
            self.assertEqual(cov["total_rows"], 2)
            self.assertEqual(cov["profiled_rows"], 1)


class GapFake(FakeWeb):
    """首轮搜不到榜单/成长来源；只有第二轮缺口补搜才返回新来源页。"""

    def __init__(self):
        super().__init__(names=(X,))
        self.gap_calls = []
        self.rank_url = "https://rank.example.org/x"
        self.growth_url = "https://growth.example.org/x"

    def search(self, q, keys):
        if "行业排名" in q:
            self.gap_calls.append(("rank", q))
            return [{"url": self.rank_url, "title": X + " 荣登行业榜单", "engine": "fake"}]
        if "年度报告" in q:
            self.gap_calls.append(("growth", q))
            return [{"url": self.growth_url, "title": X + " 经营增长", "engine": "fake"}]
        if any(k in q for k in ("500强", "百强", "营收", "营业收入", "年报")):
            return []
        return super().search(q, keys)

    def fetch(self, url):
        if url == self.rank_url:
            return TEXTS[X]["rank"]
        if url == self.growth_url:
            return TEXTS[X]["growth"]
        if url == URLS[X]["about"]:
            return TEXTS[X]["about"] + "本公司未上市。"
        return super().fetch(url)


class SourceCoverageTests(unittest.TestCase):
    def test_gap_round_adds_targeted_sources_and_is_recorded(self):
        fake = GapFake()
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "run")
            summary = c.CompanySearchRunner(
                out, [X], deps={
                    "search": fake.search, "fetch": fake.fetch,
                    "render": fake.render, "llm": fake.llm, "override": {}},
                workers=1, query_workers=4, fetch_workers=4, render_workers=2,
                use_model=False, resume=True).run()
            self.assertEqual(summary["status_counts"], {"ok": 1}, summary)
            self.assertEqual(summary["failures_count"], 0)
            self.assertEqual({m for m, _q in fake.gap_calls}, {"rank", "growth"})
            self.assertGreaterEqual(summary["stats"]["gap_queries"], len(fake.gap_calls))

            pack = read_json(os.path.join(
                out, "raw_packs", _sha1(X)[:16] + ".json"))
            urls = [p["url"] for p in pack["pages"]]
            self.assertIn(fake.rank_url, urls)
            self.assertIn(fake.growth_url, urls)
            self.assertEqual(len(urls), len(set(urls)))
            self.assertTrue(any(q.get("round") == 2 for q in pack["queries"]))

            sc = pack["source_coverage"]
            self.assertEqual(sc["rounds"], 2)
            self.assertTrue({"rank", "growth"}.issubset(
                {q["metric"] for q in sc["gap_queries"]}))
            for metric, url in (("rank", fake.rank_url), ("growth", fake.growth_url)):
                m = sc["metrics"][metric]
                self.assertEqual(m["status"], "covered", m)
                self.assertTrue(m["extracted"])
                self.assertFalse(m["gap"])
                self.assertIn(url, m["source_urls"])
                self.assertTrue(m["gap_query"])
                self.assertTrue(m["supplemented"])

            rec = read_record(out, X)
            self.assertEqual(rec["rank_hits"][0]["source_url"], fake.rank_url)
            self.assertEqual(rec["growth_hits"][0]["source_url"], fake.growth_url)
            self.assertEqual(rec["validation_errors"], [])

            src = read_json(os.path.join(out, "source_coverage.json"))
            self.assertEqual(src["count"], 1)
            self.assertEqual(src["companies"][X]["rounds"], 2)
            agg = summary["source_coverage"]
            self.assertEqual(agg["rank"]["covered"], 1)
            self.assertEqual(agg["growth"]["covered"], 1)
            self.assertEqual(agg["rank"]["supplemented_companies"], 1)
            self.assertEqual(agg["growth"]["supplemented_companies"], 1)
            with open(os.path.join(out, "coverage_report.md"), encoding="utf-8") as f:
                md = f.read()
            self.assertIn("来源覆盖（按指标）", md)

    def test_gap_search_disabled_records_missing_sources(self):
        fake = GapFake()
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "run")
            summary = c.CompanySearchRunner(
                out, [X], deps={
                    "search": fake.search, "fetch": fake.fetch,
                    "render": fake.render, "llm": fake.llm, "override": {}},
                workers=1, query_workers=4, fetch_workers=4, render_workers=2,
                use_model=False, resume=True, gap_search=False).run()
            self.assertEqual(summary["status_counts"], {"ok": 1}, summary)
            self.assertEqual(fake.gap_calls, [])
            self.assertEqual(summary["stats"]["gap_queries"], 0)
            pack = read_json(os.path.join(
                out, "raw_packs", _sha1(X)[:16] + ".json"))
            sc = pack["source_coverage"]
            self.assertEqual(sc["rounds"], 1)
            self.assertEqual(sc["metrics"]["growth"]["status"], "missing")
            self.assertTrue(sc["metrics"]["growth"]["gap"])
            self.assertEqual(summary["source_coverage"]["growth"]["missing"], 1)


class RunnerSafetyTests(unittest.TestCase):
    def test_offline_never_calls_external_services(self):
        calls = {"search": 0, "fetch": 0, "render": 0, "llm": 0}

        def boom(kind):
            def fn(*_a, **_kw):
                calls[kind] += 1
                raise AssertionError("offline 不应调用 " + kind)
            return fn

        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "offline_run")
            summary = c.CompanySearchRunner(
                out, [X], deps={"search": boom("search"), "fetch": boom("fetch"),
                                "render": boom("render"), "llm": boom("llm"),
                                "override": {}},
                use_model=True, resume=True, offline=True).run()
            self.assertEqual(summary["status_counts"], {"failed": 1})
            self.assertEqual(summary["failures_count"], 1)
            self.assertEqual(calls, {"search": 0, "fetch": 0, "render": 0, "llm": 0})
            failures = read_json(os.path.join(out, "failures.json"))
            self.assertIn("offline_missing_material", failures["items"][0]["error"])

    def test_fresh_refuses_nonempty_out_dir(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "run")
            os.makedirs(out)
            with open(os.path.join(out, "old.txt"), "w", encoding="utf-8") as f:
                f.write("keep")
            runner = c.CompanySearchRunner(out, [X], deps={"override": {}},
                                           use_model=False, resume=False)
            with self.assertRaises(ValueError):
                runner.run()
            with open(os.path.join(out, "old.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep")

    def test_out_dir_cannot_be_data_or_db(self):
        for p in (repository.DATA, repository.LIVE_DB, repository.ENRICH_DB):
            runner = c.CompanySearchRunner(p, [X], deps={"override": {}},
                                           use_model=False, resume=True)
            with self.assertRaises(ValueError):
                runner.run()


class RegressionBindingTests(unittest.TestCase):
    def test_rule_customer_honors_growth_and_all_cities(self):
        name = "无锡远帆材料有限公司"
        text = (
            f"{name}为多家世界500强客户服务。其客户营收同比增长35%。"
            "本公司目前未上市。员工人数20人。"
            "工作地点：南京、苏州、无锡、广州、上海、北京、深圳、济南。"
        )
        pack = {"name": name, "pages": [
            {"url": "https://www.example.com/about", "title": name + " 简介",
             "text": text}]}
        rec = c.rule_record(name, pack, today="2026-12-18", override={})
        self.assertNotEqual(rec["industry_rank_label"], "榜单在列")
        self.assertNotEqual(rec["segment_leader"], "third_party_top")
        self.assertNotEqual(rec["growth_tier"], "rising_star")
        self.assertEqual(rec["work_cities"],
                         ["南京", "苏州", "无锡", "广州", "上海", "北京", "深圳", "济南"])
        self.assertIs(rec["is_listed"], False)
        self.assertEqual(rec["listing_status"], "未上市")

    def test_model_job_salary_headcount_scale_listing_clue_binding(self):
        name = "合肥启明装备有限公司"
        text = (
            f"{name}校园招聘。研发工程师薪资面议。销售经理月薪20000元。"
            "员工共20人。本公司未上市。提供五险一金。"
        )
        pack = {"name": name, "pages": [
            {"url": "https://www.example.com/jobs", "title": name + " 招聘",
             "text": text}]}
        raw = {
            "unit_type": "企业", "city": "合肥", "province": "安徽", "nature": "民企",
            "industry": "制造", "scale_tier": "龙头特大", "is_listed": True,
            "work_cities": ["合肥"],
            "biz_scope": "装备制造", "segment": "装备制造", "ind_code": "mech",
            "jobSource": "校招公告",
            "jobs": [{"title": "研发工程师", "salary": "20000元", "headcount": 998,
                      "stage": "校招", "place": "合肥"}],
            "rank": {"hits": []}, "segment_leader": "none",
            "growth_tier": "none", "growth_note": "未见成长性证据",
            "clues": [{"field": "福利待遇", "value": "提供三年免费住房",
                       "quote": "提供五险一金"}],
            "evidence": {"scale_tier": "员工共20人", "is_listed": "本公司未上市",
                         "jobSource": "校园招聘"},
        }
        rec = c.normalize_model_record(name, raw, pack, today="2026-12-18", override={})
        self.assertNotEqual(rec["jobs"][0]["salary"], "20000元")
        self.assertNotEqual(rec["jobs"][0]["headcount"], 998)
        self.assertNotEqual(rec["scale_tier"], "龙头特大")
        self.assertIsNot(rec["is_listed"], True)
        self.assertFalse(any(cl.get("value") == "提供三年免费住房"
                             for cl in rec["clues"]))


class NormalizeGuardTests(unittest.TestCase):
    def _fake_pack(self, name):
        text = (
            f"{name}成立于2010年，位于南京市，主要从事技术咨询服务。"
            "公司坚持规范经营，为客户提供专业支持。"
        ) * 5
        return {"name": name, "pages": [
            {"url": "https://www.example.com/test/about",
             "title": name + " 公司简介", "text": text}]}

    def test_invented_quotes_fields_and_rank_are_rejected(self):
        name = "南京测试有限公司"
        pack = self._fake_pack(name)
        raw = {
            "unit_type": "企业", "city": "上海", "province": "上海", "nature": "国企",
            "industry": "金融", "scale_tier": "龙头特大", "work_cities": ["上海"],
            "biz_scope": "造火箭", "ind_code": "unknown",
            "jobSource": "校招公告",
            "jobs": [{"title": "芯片架构师", "duty": "负责芯片设计", "place": "上海",
                      "stage": "校招", "requirements": "博士", "salary": "100万/年"}],
            "jobEvidence": name + "2026届校园招聘启动",
            "rank": {"hits": [{"list": "世界500强", "year": "2025", "rank": "1",
                               "rank_dim": "scale", "rank_tier": "global_leader",
                               "confidence": "high", "group_scope": "本主体",
                               "quote": "荣登2025世界500强第1位"}]},
            "segment": "火箭", "segment_evidence": "造火箭",
            "segment_leader": "third_party_top", "segment_leader_evidence": "全球领先",
            "growth_tier": "rising_star", "growth_note": "营收增长100%",
            "growth_evidence": "营收增长100%",
            "growth_hits": [{"report": "年报", "year": "2025", "metric": "营收增速",
                             "value": "100%", "rank": "", "confidence": "high",
                             "cls": "A", "quote": "营收增长100%"}],
            "clues": [{"field": "福利待遇", "value": "送房子",
                       "quote": "提供北京四合院"}],
            "evidence": {
                "city": "位于上海市", "province": "位于上海市", "nature": "国有企业",
                "industry": "金融", "scale_tier": "世界500强", "work_cities": "工作地点上海",
                "biz_scope": "造火箭", "segment": "造火箭",
            },
        }
        rec = c.normalize_model_record(name, raw, pack, today="2026-12-18", override={})
        raw_text = pack["pages"][0]["text"]
        raw_urls = {pack["pages"][0]["url"]}
        res = M.validate_record(rec, raw_text=raw_text, raw_urls=raw_urls)
        self.assertEqual(res["errors"], [])
        self.assertEqual(rec["city"], "南京")
        self.assertEqual(rec["province"], "江苏")
        self.assertNotEqual(rec["city"], "上海")
        self.assertNotIn(rec["nature"], ("国企", "外企", "央企"))
        self.assertNotEqual(rec["industry"], "金融")
        self.assertNotEqual(rec["scale_tier"], "龙头特大")
        self.assertEqual(rec["work_cities"], [])
        self.assertNotEqual(rec["biz_scope"], "造火箭")
        if not M.is_unknown(rec["biz_scope"]):
            self.assertIn(rec["bizEvidence"], raw_text)
        self.assertEqual(rec["jobs"], [])
        self.assertEqual(rec["jobSource"], "未知")
        self.assertEqual(rec["industry_rank_label"], "普通公司")
        self.assertEqual(rec["rank_checked"], "1")
        self.assertEqual(rec["rank_hits"], [])
        self.assertNotEqual(rec["segment"], "火箭")
        self.assertNotEqual(rec["segment_leader"], "third_party_top")
        self.assertNotEqual(rec["growth_tier"], "rising_star")
        self.assertEqual(rec["growth_tier"], "none")
        self.assertEqual(rec["growth_hits"], [])
        self.assertFalse(any(cl["value"] == "送房子" for cl in rec["clues"]))

    def test_nonent_rank_hits_ignored_and_rank_fields_not_applicable(self):
        name = "南京测试大学"
        text = (
            f"{name}位于江苏省南京市，是一所公办高校。{name}位列2025中国大学排名第10位。"
            "学校坚持立德树人，拥有多个重点实验室与优秀师资队伍。"
        ) * 4
        pack = {"name": name, "pages": [
            {"url": "https://www.example.edu.cn/about", "title": name,
             "text": text}]}
        raw = {
            "unit_type": "高校", "city": "南京", "province": "江苏",
            "nature": "事业单位", "industry": "教育", "scale_tier": "未知",
            "work_cities": ["南京"], "biz_scope": "未知", "ind_code": "unknown",
            "jobSource": "未知", "jobs": [],
            "rank": {"hits": [{"list": "2025中国大学排名", "year": "2025", "rank": "10",
                               "rank_dim": "industry", "rank_tier": "china500",
                               "confidence": "medium", "group_scope": "本主体",
                               "quote": "位列2025中国大学排名第10位"}]},
            "segment": "高等教育", "segment_evidence": "是一所公办高校",
            "segment_leader": "third_party_top", "segment_leader_evidence": "重点实验室",
            "growth_tier": "rising_star", "growth_note": "快速发展",
            "growth_evidence": "优秀师资队伍",
            "evidence": {"city": "位于江苏省南京市", "province": "位于江苏省南京市",
                         "nature": "是一所公办高校", "segment": "是一所公办高校"},
        }
        rec = c.normalize_model_record(name, raw, pack, today="2026-12-18", override={})
        res = M.validate_record(rec, raw_text=text,
                                raw_urls={"https://www.example.edu.cn/about"})
        self.assertEqual(res["errors"], [])
        self.assertEqual(rec["non_enterprise"], "1")
        self.assertEqual(rec["industry_rank_label"], "不适用（非企业主体）")
        self.assertEqual(rec["rank_checked"], "0")
        self.assertEqual(rec["rank_hits"], [])
        self.assertEqual(rec["rank_tier"], "")
        self.assertEqual(rec["segment_leader"], "unknown")
        self.assertEqual(rec["growth_tier"], "none")
        self.assertEqual(rec["jobs"], [])

    def test_branch_rank_hit_marked_group_not_self(self):
        name = "杭州银行股份有限公司上海分行"
        text = (
            f"{name}位于上海市，是杭州银行在长三角的重要分支机构。"
            "杭州银行位列2025中国500强第98位，持续服务实体经济与科技创新。"
        ) * 5
        pack = {"name": name, "pages": [
            {"url": "https://www.example.com/branch", "title": name + " 简介",
             "text": text}]}
        raw = {
            "unit_type": "企业", "city": "上海", "province": "上海", "nature": "国企",
            "industry": "金融", "scale_tier": "大型", "work_cities": ["上海"],
            "biz_scope": "银行金融服务", "ind_code": "fin",
            "jobSource": "未知", "jobs": [],
            "rank": {"hits": [{"list": "2025中国500强", "year": "2025", "rank": "98",
                               "rank_dim": "scale", "rank_tier": "china500",
                               "confidence": "medium", "group_scope": "本主体",
                               "quote": "位列2025中国500强第98位"}]},
            "segment": "银行金融服务", "segment_evidence": "银行金融服务",
            "segment_leader": "third_party_top", "segment_leader_evidence": "2025中国500强",
            "growth_tier": "unknown", "growth_note": "",
            "evidence": {"city": "位于上海市", "province": "位于上海市",
                         "nature": "银行", "industry": "银行金融服务",
                         "biz_scope": "银行金融服务", "segment": "银行金融服务"},
        }
        # 让 biz_scope 引用的原文真实存在
        text2 = text + "分行主要提供公司金融、零售金融与财富管理等银行金融服务。"
        pack["pages"][0]["text"] = text2
        raw["biz_scope"] = "银行金融服务"
        raw["segment"] = "银行金融服务"
        raw["segment_evidence"] = "银行金融服务"
        raw["evidence"]["industry"] = "银行金融服务"
        rec = c.normalize_model_record(name, raw, pack, today="2026-12-18", override={})
        self.assertEqual(len(rec["rank_hits"]), 1)
        self.assertEqual(rec["rank_hits"][0]["group_scope"], "集团·非本主体")
        # 集团/母公司命中保留在 rank_hits 备查，但不得抬升分公司自身结论
        self.assertEqual(rec["industry_rank_label"], "普通公司")
        self.assertEqual(rec["rank_tier"], "")
        self.assertEqual(rec["rank_dim"], "")


if __name__ == "__main__":
    unittest.main()
