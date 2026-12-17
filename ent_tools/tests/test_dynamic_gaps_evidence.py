# -*- coding: utf-8 -*-
"""dynamic_gaps 的数据驱动问句（2026-12-12）。

锁五件事：
1. JD 里有的数字/原文（薪资、专业、双休条数、展位人数、学历门槛）要念进问句；
2. 取不到时退回 ASK 模板，问句里不出现「未知 / None / 0 年经验」这类空缺；
3. 画像缺专业时不生成专业问句；
4. 经验年限、万金油专业、意向城市已知由 advice_q 覆盖，dynamic_gaps 不重复问；
5. 新缺口 kind（学历 / 专业）能被 _questions 正常排序。
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fair_bridge as F  # noqa: E402

W = {"industry": 30, "scale": 20, "city": 25, "company_type": 15}


def _job(title, req="", salary="未知", headcount="未知"):
    return {"title": title, "requirements": req,
            "salary": salary, "headcount": headcount}


def _company(jobs, **kw):
    c = {"name": "测试医药有限公司", "nature": "民企", "city": "南京",
         "industry": "医药", "jobs": jobs}
    c.update(kw)
    return c


def _row(titles, state="hit", salary_titles=None):
    return {"state": state, "matched_jobs": list(titles),
            "salary_titles": list(salary_titles or titles)}


def _gaps(c, row, booth=None, profile=None):
    return F.dynamic_gaps(c, row, booth, profile)


def _by_kind(gaps, kind):
    return [g for g in gaps if g["kind"] == kind]


class TestJDEvidence(unittest.TestCase):

    def test_experience_is_left_to_advice_q(self):
        """经验年限卡边由 advice_q 的 C2 问，dynamic_gaps 不再出「经验」缺口。"""
        req = "职责：研发；招聘阶段：校招；要求：3-5年 本科"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]),
                     profile={"major": "化学", "target_stage": "校招"})
        self.assertEqual(_by_kind(gaps, "经验"), [])

    def test_major_gap_when_not_covered(self):
        req = "要求：应用物理、材料科学等相关专业，本科及以上"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]), profile={"major": "化学"})
        g = _by_kind(gaps, "专业")
        self.assertEqual(len(g), 1)
        self.assertIn("应用物理", g[0]["question"])
        self.assertIn("化学", g[0]["question"])
        self.assertTrue("也收" in g[0]["question"] or "考虑" in g[0]["question"])

    def test_major_gap_when_covered_asks_about_line(self):
        req = "要求：应用化学、材料化学等相关专业"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]), profile={"major": "化学"})
        q = _by_kind(gaps, "专业")[0]["question"]
        self.assertIn("应用化学", q)
        self.assertIn("单列", q)
        self.assertNotIn("也收", q)

    def test_major_gap_skipped_without_profile_major(self):
        req = "要求：应用物理、材料科学等相关专业"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]), profile={})
        self.assertEqual(_by_kind(gaps, "专业"), [])

    def test_major_gap_skipped_for_unlimited(self):
        req = "要求：专业不限，本科"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]), profile={"major": "化学"})
        self.assertEqual(_by_kind(gaps, "专业"), [])

    def test_major_gap_skipped_for_single_covered_major(self):
        """专业栏只写你这一类：公告已答，不问「单列吗」（常识门）。"""
        req = "要求：应用化学等相关专业"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]), profile={"major": "化学"})
        self.assertEqual(_by_kind(gaps, "专业"), [])

    def test_salary_detail_when_student_prioritizes_salary(self):
        jobs = [_job("研发工程师", salary="7000-14000元")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                     profile={"major": "化学", "field_priorities": ["salary"]})
        g = _by_kind(gaps, "薪资")
        self.assertEqual(len(g), 1)
        self.assertIn("7000-14000元", g[0]["question"])
        self.assertTrue("税前" in g[0]["question"] or "绩效" in g[0]["question"])
        self.assertNotIn("薪资范围大概是多少", g[0]["question"])

    def test_salary_detail_skipped_without_priority(self):
        jobs = [_job("研发工程师", salary="7000-14000元")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                     profile={"major": "化学"})
        self.assertEqual(_by_kind(gaps, "薪资"), [])

    def test_salary_detail_skipped_without_matched_jobs(self):
        """miss 企业不能拿别的岗薪资问「这个数含不含绩效」（常识门）。"""
        jobs = [_job("设备安装技师", salary="6000-8000元")]
        gaps = _gaps(_company(jobs), _row([], state="miss"),
                     profile={"major": "化学", "field_priorities": ["salary"]})
        self.assertEqual(_by_kind(gaps, "薪资"), [])

    def test_salary_quote_matches_student_degree_tier(self):
        s = "本科：综合年收入10.6万—13万；硕士：15.8万—19万"
        jobs = [_job("合成研究员", salary=s)]
        gaps = _gaps(_company(jobs), _row(["合成研究员"]),
                     profile={"major": "化学", "degree": "本科",
                              "field_priorities": ["salary"]})
        q = _by_kind(gaps, "薪资")[0]["question"]
        self.assertIn("本科", q)
        self.assertNotIn("硕士", q)

    def test_salary_detail_skipped_when_text_already_clear(self):
        for s in ("税前7000-9000元", "8000元（到手）", "1-1.5万·含绩效"):
            jobs = [_job("研发工程师", salary=s)]
            gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                         profile={"major": "化学", "field_priorities": ["salary"]})
            self.assertEqual(_by_kind(gaps, "薪资"), [], s)

    def test_field_priorities_boost_questions(self):
        jobs = [_job("研发工程师", "职责：研发")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                     profile={"major": "化学", "field_priorities": ["schedule"]})
        qs = F._questions(gaps, W, "hit", "yes", "", "",
                          field_priorities=("schedule",))
        q = next(x for x in qs if x["kind"] == "作息")
        self.assertGreaterEqual(q["priority"], 20)
        plain = F._questions(gaps, W, "hit", "yes", "", "")
        q2 = next(x for x in plain if x["kind"] == "作息")
        self.assertLess(q2["priority"], q["priority"])

    def test_salary_quotes_available_number(self):
        jobs = [_job("研发工程师", salary="1.8-2万·15薪"),
                _job("质量研究员", salary="未知")]
        gaps = _gaps(_company(jobs), _row(["研发工程师", "质量研究员"]),
                     profile={"major": "化学"})
        q = _by_kind(gaps, "薪资")[0]["question"]
        self.assertIn("1.8-2万·15薪", q)
        self.assertNotIn("未知", q)

    def test_salary_falls_back_to_template(self):
        jobs = [_job("研发工程师", salary="面议")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]), profile={"major": "化学"})
        q = _by_kind(gaps, "薪资")[0]["question"]
        self.assertEqual(q, F.ASK["薪资"].format(
            company="测试医药有限公司", job="研发工程师",
            city="南京", industry="医药"))

    def test_headcount_quotes_booth_number(self):
        jobs = [_job("研发工程师")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                     booth={"booth": "001", "headcount": 26},
                     profile={"major": "化学"})
        q = _by_kind(gaps, "人数")[0]["question"]
        self.assertIn("26 人", q)

    def test_headcount_falls_back_without_booth(self):
        jobs = [_job("研发工程师")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]), booth=None,
                     profile={"major": "化学"})
        q = _by_kind(gaps, "人数")[0]["question"]
        self.assertIn("计划招几个人", q)
        self.assertNotIn("None", q)

    def test_headcount_zero_is_treated_as_missing(self):
        """展位人数 0 是占位，不能念成「写招 0 人」。"""
        jobs = [_job("研发工程师")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                     booth={"booth": "001", "headcount": 0},
                     profile={"major": "化学"})
        q = _by_kind(gaps, "人数")[0]["question"]
        self.assertIn("计划招几个人", q)
        self.assertNotIn("0 人", q)

    def test_schedule_counts(self):
        jobs = [_job("研发工程师", "职责：研发；双休"),
                _job("质量研究员", "职责：检验")]
        gaps = _gaps(_company(jobs), _row(["研发工程师", "质量研究员"]),
                     profile={"major": "化学"})
        q = _by_kind(gaps, "作息")[0]["question"]
        self.assertIn("1/2", q)

    def test_schedule_zero_is_phrased_as_none_found(self):
        jobs = [_job("研发工程师", "职责：研发"), _job("质量研究员", "职责：检验")]
        gaps = _gaps(_company(jobs), _row(["研发工程师"]),
                     profile={"major": "化学"})
        q = _by_kind(gaps, "作息")[0]["question"]
        self.assertIn("2 个岗都没写双休", q)

    def test_city_uses_work_cities_when_city_missing(self):
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="未知", work_cities=["上海", "苏州"])
        gaps = _gaps(c, _row(["研发工程师"]), profile={"major": "化学"})
        q = _by_kind(gaps, "城市")[0]["question"]
        self.assertIn("上海", q)
        self.assertIn("苏州", q)

    def test_no_jobs_never_leaks_placeholders(self):
        gaps = _gaps(_company([]), _row(["对口岗位"], state="inferred"),
                     profile={"major": "化学"})
        self.assertTrue(gaps)
        for g in gaps:
            self.assertIsInstance(g["question"], str)
            self.assertTrue(g["question"].strip())
            for bad in ("None", "未知", "{", "}"):
                self.assertNotIn(bad, g["question"], g)

    def test_missing_fields_do_not_leak(self):
        """字段为空/未知时，所有问句都不许把空缺念出来。"""
        c = _company([_job("研发工程师", "职责：未知；招聘阶段：未知")],
                     city="未知", nature="未知", industry="未知")
        gaps = _gaps(c, _row(["研发工程师"]), booth={"headcount": "未知"},
                     profile={"major": ""})
        for g in gaps:
            self.assertNotIn("None", g["question"])
            self.assertNotIn("未知", g["question"])
            self.assertNotIn("{", g["question"])

    def test_degree_gap_when_jd_requires_higher(self):
        req = "要求：硕士及以上，化学相关"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]),
                     profile={"major": "化学", "degree": "本科"})
        g = _by_kind(gaps, "学历")
        self.assertEqual(len(g), 1)
        self.assertIn("硕士", g[0]["question"])
        self.assertIn("本科", g[0]["question"])

    def test_degree_gap_skipped_when_enough_or_unknown(self):
        req = "要求：硕士及以上"
        for prof in ({"major": "化学", "degree": "硕士"}, {"major": "化学"}):
            gaps = _gaps(_company([_job("研发工程师", req)]),
                         _row(["研发工程师"]), profile=prof)
            self.assertEqual(_by_kind(gaps, "学历"), [], prof)

    def test_social_stage_gap(self):
        req = "职责：研发；招聘阶段：社招；要求：本科 化学相关"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]),
                     profile={"major": "化学", "target_stage": "校招"})
        q = _by_kind(gaps, "阶段")[0]["question"]
        self.assertIn("社招", q)
        self.assertIn("应届", q)

    def test_social_stage_skipped_when_years_listed(self):
        """写了年限的社招由 advice_q 的 C2 问，避免同屏两条经验问句。"""
        req = "职责：研发；招聘阶段：社招；要求：3-5年 本科"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]), profile={"major": "化学"})
        self.assertEqual(_by_kind(gaps, "阶段"), [])

    def test_major_gap_skipped_for_generic_major(self):
        """万金油专业 × JD 写了别的专业由 advice_q 的 A2 负责，这里不重复。"""
        req = "要求：应用物理、材料科学等相关专业"
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]),
                     profile={"major": "工商管理"})
        self.assertEqual(_by_kind(gaps, "专业"), [])

    def test_city_abnormal_quotes_work_cities(self):
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="金华", work_cities=["金华", "杭州", "衢州"])
        gaps = _gaps(c, _row(["研发工程师"]), profile={"major": "化学"})
        g = _by_kind(gaps, "城市")[0]
        self.assertIn("金华", g["question"])
        self.assertIn("杭州", g["question"])
        self.assertTrue("分到" in g["question"] or "常驻" in g["question"])

    def test_city_abnormal_single_work_city_asks_about_relocation(self):
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="淮安", work_cities=["淮安"])
        gaps = _gaps(c, _row(["研发工程师"]), profile={"major": "化学"})
        q = _by_kind(gaps, "城市")[0]["question"]
        self.assertIn("淮安", q)
        self.assertTrue("常驻" in q or "外派" in q)

    def test_city_profile_link_when_home_in_work_cities(self):
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="上海", work_cities=["上海", "南京", "苏州"])
        gaps = _gaps(c, _row(["研发工程师"]),
                     profile={"major": "化学", "home_city": "南京",
                              "tri_weights": {"city": 34, "home": 22}})
        q = _by_kind(gaps, "城市")[0]["question"]
        self.assertIn("南京", q)
        self.assertTrue("定到" in q or "分到" in q)
        self.assertNotIn("轮岗", q)
        self.assertNotIn("外派", q)

    def test_city_profile_link_when_home_not_in_work_cities(self):
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="上海", work_cities=["上海", "苏州"])
        gaps = _gaps(c, _row(["研发工程师"]),
                     profile={"major": "化学", "home_city": "南京",
                              "tri_weights": {"city": 34, "home": 22}})
        q = _by_kind(gaps, "城市")[0]["question"]
        self.assertIn("南京", q)
        self.assertTrue("调配" in q or "外派" in q)
        for bad in ("没有岗位", "不招", "保证", "承诺"):
            self.assertNotIn(bad, q)

    def test_city_profile_link_requires_explicit_preference(self):
        """没填家乡、region 只是默认值时不硬凑城市定向问句；多城只问在哪些城市招。"""
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="上海", work_cities=["上海", "苏州"])
        for prof in ({"major": "化学"},
                     {"major": "化学", "region": "南京",
                      "region_explicit": False, "values": {"city": 17}}):
            gaps = _gaps(c, _row(["研发工程师"]), profile=prof)
            city = _by_kind(gaps, "城市")
            self.assertEqual(len(city), 1, prof)
            q = city[0]["question"]
            self.assertTrue(any(w in q for w in ("哪些城市", "哪几个城市")), q)
            for bad in ("南京", "上海", "苏州", "定到", "分到"):
                self.assertNotIn(bad, q)

    def test_city_profile_link_skipped_for_single_city(self):
        jobs = [_job("研发工程师")]
        c = _company(jobs, city="上海", work_cities=["上海"])
        gaps = _gaps(c, _row(["研发工程师"]),
                     profile={"major": "化学", "home_city": "南京"})
        self.assertEqual(_by_kind(gaps, "城市"), [])

    def test_duty_gap_asks_two_jobs_division(self):
        jobs = [_job("研发工程师", "职责：未知；招聘阶段：校招"),
                _job("质量研究员", "职责：未知；招聘阶段：校招")]
        gaps = _gaps(_company(jobs), _row(["研发工程师", "质量研究员"]),
                     profile={"major": "化学"})
        q = _by_kind(gaps, "职责")[0]["question"]
        self.assertIn("研发工程师", q)
        self.assertIn("质量研究员", q)
        self.assertIn("分工", q)

    def test_inferred_job_question_quotes_industry(self):
        c = _company([], industry="医药")
        gaps = _gaps(c, _row(["合成研究员"], state="inferred"),
                     profile={"major": "化学"})
        g = _by_kind(gaps, "岗位")
        self.assertEqual(len(g), 1)
        self.assertIn("医药", g[0]["question"])
        self.assertIn("合成研究员", g[0]["question"])

    def test_new_kinds_ranked_by_questions(self):
        req = ("职责：研发；招聘阶段：校招；要求：硕士及以上 应用物理等相关专业")
        gaps = _gaps(_company([_job("研发工程师", req)]),
                     _row(["研发工程师"]),
                     profile={"major": "化学", "degree": "本科"})
        kinds = {g["kind"] for g in gaps}
        self.assertIn("学历", kinds)
        self.assertIn("专业", kinds)
        qs = F._questions(gaps, W, "hit", "yes", "", "")
        gap_qs = [q for q in qs if not q.get("infer")]
        self.assertEqual(len(gap_qs), len(gaps))
        for q in gap_qs:
            self.assertTrue(q["q"].strip())
            self.assertFalse(math.isnan(q["priority"]))
            self.assertIn(q["kind"], {g["kind"] for g in gaps})


if __name__ == "__main__":
    unittest.main()
