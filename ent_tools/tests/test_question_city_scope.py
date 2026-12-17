# -*- coding: utf-8 -*-
"""多城问句的数据口径回归守卫（2026-12-16 核查批次）。

只验证当前成立、且修复缺陷时也不能退化的口径：
- 完整列表判定（第 5/末位城市属于在列，不误落入未列分支）；
- 没有意向时不替学生挑城市、不用家乡替代显式意向；
- 意向未列时不冒称没有岗位、不承诺调配；
- 岗位原文明确多城且目标在列时问选定/确定，不问招不招；
- 企业所在地、企业多城列表、简称不等于岗位城市已确认；
- 规范化保留原文、不泄露空值。

已知待修缺陷的严格期望断言在修复前存放于独立验证目录：
verification/multicity_audit_20261216/test_question_city_scope_expected.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fair_bridge as F  # noqa: E402


def _rawprof(region="", home="", vals=None, tri=None, intended=None, major="化学"):
    return {
        "identity": {"major": major, "degree": "本科", "grade": "2027届"},
        "fair": {"home_city": home, "fair_id": "FAIR-20261010", "target_stage": "校招"},
        "answers": {
            "intended_jobs": intended or ["高中化学教师"],
            "region": region,
            "values": vals if vals is not None else {"city": 34},
            "tri_weights": tri if tri is not None else {"city": 34, "home": 0},
            "city_rank": {"一线": 1, "新一线": 2, "其他省会": 3, "经济发达": 4,
                          "交通发达": 5, "生态友好": 6, "其他": 7},
        },
    }


def _job(title, req="", kind="双选会名单"):
    return {"title": title, "requirements": req, "salary": "未知",
            "headcount": "未知", "job_source_kind": kind}


def _city_q(c, rawprof, titles):
    prof = F.profile_from(rawprof)
    row = {"state": "hit", "matched_jobs": list(titles),
           "salary_titles": list(titles)}
    hits = [g["question"] for g in F.dynamic_gaps(
        c, row, {"booth": "体育中心-284", "headcount": "265"}, prof)
        if g.get("kind") == "城市"]
    return hits[0] if hits else None


XDF_NAME = "南京新东方文化艺术发展有限公司"
XDF_TITLE = "新东方江苏省域校招-高中化学教师"
XDF_JOBS = [_job(XDF_TITLE)]
XDF_11 = ["南京", "苏州", "无锡", "镇江", "徐州", "淮安", "泰州", "盐城", "扬州", "南通", "常州"]


def _xdf(work_cities=None, **kw):
    c = {"name": XDF_NAME, "nature": "民企", "industry": "教育", "city": "南京",
         "work_cities": list(work_cities if work_cities is not None else XDF_11),
         "jobs": list(XDF_JOBS)}
    c.update(kw)
    return c


class TestCityScopeGuards(unittest.TestCase):

    def test_fifth_and_last_city_are_recognized_in_full_list(self):
        """第 5 位徐州和末位常州都在完整列表内，不能被当成「未列城市」分支。"""
        for target in ("徐州", "常州"):
            q = _city_q(_xdf(), _rawprof(region=target), [XDF_TITLE])
            self.assertIsNotNone(q, target)
            self.assertIn(target, q)
            self.assertNotIn("轮岗", q, target)
            self.assertNotIn("外派", q, target)

    def test_shi_suffix_still_matches_target_in_list(self):
        """列表写「徐州市」、画像写「徐州」仍算在列，不误判为未列。"""
        q = _city_q(_xdf(["南京", "苏州", "徐州市"]), _rawprof(region="徐州"), [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("徐州", q)
        self.assertNotIn("轮岗", q)
        self.assertNotIn("外派", q)

    def test_explicitly_selected_home_may_join_followup(self):
        """明确选择了离家近且填了家乡：允许结合家乡追问。"""
        q = _city_q(_xdf(["南京", "苏州", "无锡"]),
                    _rawprof(region="", home="苏州",
                             vals={"city": 34}, tri={"city": 34, "home": 22}),
                    [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("苏州", q)

    def test_no_preference_never_assigns_a_target_city(self):
        """没填意向/家乡时不代填城市，也不出现「分到某城」的定向承诺式问法。"""
        q = _city_q(_xdf(["南京", "苏州", "无锡"]),
                    _rawprof(region="", home="", vals={"city": 0},
                             tri={"city": 0, "home": 0}),
                    [XDF_TITLE])
        if q is not None:
            for bad in ("（你的意向城市）", "（离家近）", "分到", "定到"):
                self.assertNotIn(bad, q)

    def test_intent_not_listed_no_negative_assertion_or_promise(self):
        """意向合肥不在企业城市列表：不冒称没有岗位，不承诺调配。"""
        q = _city_q(_xdf(["南京", "苏州", "无锡", "徐州"]), _rawprof(region="合肥"),
                    [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("合肥", q)
        for bad in ("没有岗位", "不招", "一定可以", "保证", "承诺"):
            self.assertNotIn(bad, q)

    def test_job_explicit_multicity_target_in_job_asks_selection(self):
        """海星研发工程师原文多地含南通：问选定/确定，不问招不招，不扯企业列表里的东莞。"""
        c = {"name": "南通海星电子股份有限公司", "nature": "民企", "industry": "制造",
             "city": "南通", "work_cities": ["南通", "雅安", "石嘴山", "霍尔果斯", "东莞"],
             "jobs": [_job("研发工程师",
                           "2027届本科/硕士；工作地点：南通、霍尔果斯、石嘴山、雅安",
                           kind="校招公告")]}
        q = _city_q(c, _rawprof(region="南通", intended=["研发工程师"]), ["研发工程师"])
        self.assertIsNotNone(q)
        self.assertIn("南通", q)
        self.assertTrue(any(w in q for w in ("确定", "选定", "分到", "名额", "何时", "什么时候")), q)
        for bad in ("招不招", "招吗", "有没有岗", "东莞"):
            self.assertNotIn(bad, q)

    def test_company_location_never_spoken_as_confirmed_job_city(self):
        """只有企业所在地南京、没有招聘公告城市时，不能念成岗位已确认在南京。"""
        c = {"name": "某公司", "nature": "民企", "industry": "制造", "city": "南京",
             "jobs": [_job("研发工程师")]}
        q = _city_q(c, _rawprof(region="徐州", intended=["研发工程师"]), ["研发工程师"])
        if q is not None:
            self.assertNotIn("公告写工作地「南京」", q)
            self.assertNotIn("就在南京", q)

    def test_work_cities_input_not_mutated_and_no_placeholder_leak(self):
        """问句生成不改写原始城市列表，不把 None/nan 念进问句。"""
        raw = ["南京", "南京市", "", None, "南京"]
        c = _xdf(list(raw))
        prof = F.profile_from(_rawprof(region="南京"))
        row = {"state": "hit", "matched_jobs": [XDF_TITLE], "salary_titles": [XDF_TITLE]}
        gaps = F.dynamic_gaps(c, row, {"booth": "体育中心-284", "headcount": "265"}, prof)
        self.assertEqual(c["work_cities"], raw)
        for g in gaps:
            self.assertNotIn("None", g.get("question") or "")
            self.assertNotIn("nan", g.get("question") or "")

    def test_abbreviation_never_treated_as_same_city(self):
        """简称「南大」不等于「南京」，不能据此称可确定分到南京。"""
        q = _city_q(_xdf(["南大"], city="未知"), _rawprof(region="南京"), [XDF_TITLE])
        if q is not None:
            self.assertNotIn("确定分到南京", q)

    def test_roster_view_does_not_copy_archive_work_cities(self):
        """本场名单视图只借背景字段，不应把共享档案的 work_cities 拷进来当本场岗位城市。"""
        self.assertNotIn("work_cities", F._ROSTER_BG_FIELDS)

    def test_roster_jobs_carry_title_only_without_city_or_requirements(self):
        """本场名单岗位对象不带外部档案城市/要求，岗位工作地只能来自本场原文。"""
        rec = {"jobs": [{"title": "高中化学教师", "raw": "高中化学教师,",
                         "source": {"fair_id": "FAIR-20261010"}, "source_row": 283}]}
        jobs = F._fair_roster_jobs(rec, "FAIR-20261010")
        self.assertEqual([j["title"] for j in jobs], ["高中化学教师"])
        for bad in ("city", "work_cities", "work_city", "location", "requirements"):
            self.assertNotIn(bad, jobs[0])


def _gaps(c, rawprof, titles):
    prof = F.profile_from(rawprof)
    row = {"state": "hit", "matched_jobs": list(titles),
           "salary_titles": list(titles)}
    return F.dynamic_gaps(c, row, {"booth": "体育中心-284", "headcount": "265"}, prof)


def _city_q(c, rawprof, titles):
    hits = [g["question"] for g in _gaps(c, rawprof, titles)
            if g.get("kind") == "城市"]
    return hits[0] if hits else None


def _hs_jobs():
    return [_job("研发工程师",
                 "2027届本科/硕士；专业：化学（电化学优先）、材料学等相关专业；"
                 "工作地点：南通、霍尔果斯、石嘴山、雅安", kind="校招公告")]


HS_BASE = {"name": "南通海星电子股份有限公司", "nature": "民企", "industry": "制造",
           "city": "南通", "work_cities": ["南通", "雅安", "石嘴山", "霍尔果斯", "东莞"]}


class TestCityListScope(unittest.TestCase):

    def test_fifth_city_target_uses_full_list_and_does_not_enumerate_first_four(self):
        """意向徐州排第 5：按完整列表判定，短问不把前四个城市罗列出来。"""
        q = _city_q(_xdf(), _rawprof(region="徐州"), [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("徐州", q)
        self.assertNotIn("南京、苏州、无锡、镇江", q)
        self.assertNotIn("「南京、苏州、无锡」", q)

    def test_last_city_target_is_in_list_not_opportunity(self):
        """常州排 11 城末位：按完整列表判定为目标在列，不落入「没列、求调配」分支。"""
        q = _city_q(_xdf(), _rawprof(region="常州"), [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("常州", q)
        self.assertNotIn("轮岗", q)
        self.assertNotIn("外派", q)
        self.assertNotIn("南京、苏州、无锡、镇江", q)

    def test_explicit_region_beats_hometown_even_when_city_weight_zero(self):
        """家乡苏州、明确意向徐州：问徐州，城市权重为 0 也不能被家乡替代。"""
        q = _city_q(_xdf(), _rawprof(region="徐州", home="苏州",
                                     vals={"city": 0}, tri={"city": 0, "home": 22}),
                    [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("徐州", q)
        self.assertNotIn("「苏州」", q)
        self.assertNotIn("（离家近）", q)

    def test_explicit_region_still_asked_when_city_weight_zero(self):
        """只明确填了意向徐州、城市维度权重为 0：仍应追问徐州机会。"""
        q = _city_q(_xdf(), _rawprof(region="徐州", home="",
                                     vals={"city": 0}, tri={"city": 0, "home": 0}),
                    [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("徐州", q)

    def test_hometown_without_home_selected_is_not_inferred(self):
        """只填家乡、没选离家近：不推定想回家，更不把家乡当目标城市。"""
        c = _xdf(["南京", "苏州", "无锡"])
        q = _city_q(c, _rawprof(region="", home="苏州",
                                vals={"city": 34}, tri={"city": 34, "home": 0}),
                    [XDF_TITLE])
        if q is not None:
            self.assertNotIn("「苏州」", q)
            self.assertNotIn("（离家近）", q)

    def test_no_intent_company_multicity_asks_which_cities_without_filling_city(self):
        """无意向、企业多城：只问该岗在哪些城市招，不替学生挑一个城市。"""
        q = _city_q(_xdf(["南京", "苏州", "无锡"]),
                    _rawprof(region="", home="", vals={"city": 0},
                             tri={"city": 0, "home": 0}),
                    [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertTrue(any(w in q for w in ("哪些城市", "哪几个城市", "什么城市",
                                             "工作地", "城市")), q)
        for city in ("南京", "苏州", "无锡"):
            self.assertNotIn(city, q)

    def test_intent_not_listed_does_not_assert_none_or_promise_transfer(self):
        """意向未列：可问机会，断言「没有」和承诺「一定调配」都不允许。"""
        q = _city_q(_xdf(["南京", "苏州", "无锡", "徐州"]),
                    _rawprof(region="合肥"), [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("合肥", q)
        for bad in ("没有岗位", "不招", "一定可以", "保证", "承诺"):
            self.assertNotIn(bad, q)


class TestJobLevelCityScope(unittest.TestCase):

    def test_job_explicit_single_city_matching_preference_is_not_reasked(self):
        """本场该岗原文明确南京且偏好南京：不再重复问在哪，不因企业多城覆盖。"""
        c = {"name": "某制造有限公司", "nature": "民企", "industry": "制造",
             "city": "南京", "work_cities": ["南京", "苏州", "无锡"],
             "jobs": [_job("研发工程师", "职责：研发；工作地点：南京；招聘阶段：校招")]}
        q = _city_q(c, _rawprof(region="南京", home="南京", intended=["研发工程师"]),
                    ["研发工程师"])
        self.assertIsNone(q)

    def test_job_explicit_single_city_conflict_keeps_location_without_other_city_implication(self):
        """本场岗位明确单城南京与意向徐州冲突：保留南京，不暗示苏州等有岗、不改排名。"""
        c = {"name": "某制造有限公司", "nature": "民企", "industry": "制造",
             "city": "南京", "work_cities": ["南京", "苏州", "无锡"],
             "jobs": [_job("研发工程师", "职责：研发；工作地点：南京；招聘阶段：校招")]}
        q = _city_q(c, _rawprof(region="徐州", home="徐州", intended=["研发工程师"]),
                    ["研发工程师"])
        if q is not None:
            self.assertIn("南京", q)
            for bad in ("苏州", "无锡", "分到徐州", "调配", "外派", "轮岗"):
                self.assertNotIn(bad, q)

    def test_job_explicit_multicity_target_in_job_asks_selection_not_recruit(self):
        """本场该岗明确多城且目标南通在岗内：问能否选定/何时确定，不问招不招。"""
        c = dict(HS_BASE, jobs=_hs_jobs())
        q = _city_q(c, _rawprof(region="南通", intended=["研发工程师"]), ["研发工程师"])
        self.assertIsNotNone(q)
        self.assertIn("南通", q)
        self.assertTrue(any(w in q for w in ("确定", "选定", "分到", "名额", "什么时候", "何时")), q)
        for bad in ("招不招", "招吗", "有没有岗"):
            self.assertNotIn(bad, q)
        self.assertNotIn("东莞", q)

    def test_company_multicity_not_assigned_to_job_with_explicit_other_cities(self):
        """海星企业资料含东莞，但研发工程师原文工作地不含东莞：不能称可确定分到东莞。"""
        c = dict(HS_BASE, jobs=_hs_jobs())
        q = _city_q(c, _rawprof(region="东莞", intended=["研发工程师"]), ["研发工程师"])
        if q is not None:
            self.assertNotIn("分到东莞", q)
            self.assertNotIn("名额", q)

    def test_company_location_not_confirmed_job_city(self):
        """企业所在地只是公司页信息，不能被念成公告确认的岗位工作地。"""
        c = {"name": "某公司", "nature": "民企", "industry": "制造",
             "city": "南京", "jobs": [_job("研发工程师")]}
        q = _city_q(c, _rawprof(region="徐州", intended=["研发工程师"]), ["研发工程师"])
        if q is not None:
            self.assertNotIn("公告写工作地「南京」", q)
            self.assertNotIn("就在南京", q)

    def test_placeholders_province_trip_nationwide_not_confirmed_job_city(self):
        """全国、省份、出差地都不能当具体岗位城市已确认的依据。"""
        for wc in (["全国"], ["河南"], ["出差：上海"], ["上海（出差）"]):
            c = {"name": "某公司", "nature": "民企", "industry": "制造",
                 "city": "未知", "work_cities": list(wc),
                 "jobs": [_job("研发工程师")]}
            q = _city_q(c, _rawprof(region="", home="", vals={"city": 0},
                                    tri={"city": 0, "home": 0},
                                    intended=["研发工程师"]), ["研发工程师"])
            if q is not None:
                self.assertNotIn("公告写工作地", q, (wc, q))
                self.assertNotIn("常驻", q, (wc, q))
                for bad in ("全国", "河南", "出差"):
                    self.assertNotIn(bad, q, (wc, q))

    def test_roster_only_current_event_asks_opportunity_not_archive_assignment(self):
        """南理工名单岗位没有城市原文：目标徐州时应问这次招不招，不说可定到徐州。"""
        jobs = list(XDF_JOBS)
        c = {"name": XDF_NAME, "nature": "民企", "industry": "教育", "city": "南京",
             "work_cities": list(XDF_11), "jobs": jobs,
             "_fair_roster": {"fair_id": "FAIR-20261010", "jobs": jobs}}
        q = _city_q(c, _rawprof(region="徐州"), [XDF_TITLE])
        self.assertIsNotNone(q)
        self.assertIn("徐州", q)
        self.assertTrue("招" in q or "吗" in q or "机会" in q, q)
        for bad in ("确定分到", "公告列了", "多地都在招", "名额单列"):
            self.assertNotIn(bad, q)


class TestCityNormalization(unittest.TestCase):

    def test_duplicates_empty_null_and_shi_suffix_normalized(self):
        """南京/南京市/空/None/南京 去重为一个城市，不当作多城来问。"""
        c = _xdf(["南京", "南京市", "", None, "南京"])
        q = _city_q(c, _rawprof(region="南京"), [XDF_TITLE])
        if q is not None:
            self.assertNotIn("多地", q)
            self.assertNotIn("几个工作地", q)
            self.assertNotIn("「南京、南京市、南京」", q)

    def test_original_list_not_mutated_and_placeholders_not_leaked(self):
        """规范化不改写原始列表，原文保留；问句不泄露 None/空值。"""
        raw = ["南京", "南京市", "", None, "南京"]
        c = _xdf(list(raw))
        gaps = _gaps(c, _rawprof(region="南京"), [XDF_TITLE])
        self.assertEqual(c["work_cities"], raw)
        for g in gaps:
            q = g.get("question") or ""
            self.assertNotIn("None", q)
            self.assertNotIn("nan", q)

    def test_abbreviation_not_treated_as_same_city(self):
        """不凭简称认定同城：南大 ≠ 南京，不能据此说确定分到南京。"""
        c = _xdf(["南大"], city="未知")
        q = _city_q(c, _rawprof(region="南京"), [XDF_TITLE])
        if q is not None:
            self.assertNotIn("确定分到南京", q)


if __name__ == "__main__":
    unittest.main()
