# -*- coding: utf-8 -*-
"""简历意向岗位跳过与测试记录入口可见性（2026-12-15）。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_bridge as F  # noqa: E402
import resume_parse as R  # noqa: E402


def _read_text(*parts):
    with open(os.path.join(ROOT, *parts), "rb") as f:
        return f.read().decode("utf-8")


class IntendedJobsParse(unittest.TestCase):
    def test_inline_and_separators(self):
        self.assertEqual(
            R.parse_intended_jobs("求职意向：工艺工程师、实验室技术员、研发工程师"),
            ["工艺工程师", "实验室技术员", "研发工程师"])
        self.assertEqual(
            R.parse_intended_jobs("意向岗位：化验/质检岗 | 期望城市：南京"),
            ["化验/质检岗"])

    def test_heading_next_line_stops_at_next_field(self):
        text = "求职意向\n工艺工程师、分析测试岗\n期望城市：南京\n电话：000"
        self.assertEqual(R.parse_intended_jobs(text), ["工艺工程师", "分析测试岗"])

    def test_bracket_slash_is_not_separator(self):
        self.assertEqual(
            R.parse_intended_jobs("求职意向：研发工程师（化工/医药）、分析测试岗"),
            ["研发工程师（化工/医药）", "分析测试岗"])

    def test_no_intent_returns_empty(self):
        self.assertEqual(R.parse_intended_jobs("姓名：张三\n学校：南京大学\n"), [])
        self.assertEqual(R.parse_intended_jobs("求职意向：无"), [])

    def test_parse_resume_outputs_intended_jobs(self):
        data = "姓名：张三\n求职意向：工艺工程师、化验/质检岗\n".encode("utf-8")
        res = R.parse_resume("resume.txt", data)
        self.assertTrue(res.get("ok"))
        self.assertEqual(res.get("intended_jobs"), ["工艺工程师", "化验/质检岗"])

    def test_non_system_jobs_survive_profile_from(self):
        doc = {"fair_id": "FAIR-TEST", "identity": {}, "fair": {}, "profile": {},
               "answers": {"intended_jobs": ["火星土壤分析工程师", "量子纠错算法架构师"]}}
        prof = F.profile_from(doc)
        self.assertEqual(prof["intended_jobs"],
                         ["火星土壤分析工程师", "量子纠错算法架构师"])
        self.assertFalse(prof.get("intents_defaulted"))


class FrontendSkipAndRoles(unittest.TestCase):
    def test_fair_flow_skips_job_recommend_when_resume_has_intents(self):
        src = _read_text("js", "fair.js")
        self.assertIn("const _resumeJobs = resumeIntendedJobs(state.resume);", src)
        self.assertIn("if (_resumeJobs.length) {", src)
        self.assertIn("flow.push(jobRecommendStep());", src)
        self.assertIn("意向岗位直接用简历里的", src)
        self.assertIn("state.answers.intended_jobs = _jobs;", src)

    def test_resume_experiences_count_toward_profile_quality(self):
        src = _read_text("js", "shim.js")
        self.assertIn("const _resumeExps = Array.isArray(r.experiences)", src)
        self.assertIn("const _hasExp = !!(a.direction_interest", src)
        self.assertIn('traits.push("经历：简历 " + _resumeExps.length + " 段")', src)
        self.assertIn('if (!_hasExp) missing.push({ why: "没填实习经历" });', src)

    def test_report_hides_test_record_links_for_non_maintainer(self):
        src = _read_text("js", "report.js")
        self.assertIn("window.__fairMaint = false;", src)
        self.assertIn("window.__fairMaint=!!j.maintainer;", src)
        self.assertIn("function canSeeTestRecords()", src)
        self.assertIn("var testLink = canSeeTestRecords()", src)
        self.assertIn("var maint = canSeeTestRecords();", src)
        self.assertIn("canSeeTestRecords() ? ' · <a href=\"/tests.html\"", src)


if __name__ == "__main__":
    unittest.main()
