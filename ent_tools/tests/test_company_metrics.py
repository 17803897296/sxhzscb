# -*- coding: utf-8 -*-
"""company_metrics 口径与校验测试（纯离线，不联网不写库）。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import company_metrics as M  # noqa: E402

RAW_TEXT = (
    "南京测试科技有限公司位于江苏省南京市，是一家民营企业，专注于工业机器人研发制造，员工800人。"
    "公司提供五险一金，2026届校园招聘研发工程师，工作地点南京。"
)
RAW_URLS = {"https://example.com/about", "https://example.com/jobs"}


def full_record(**over):
    rec = {
        "name": "南京测试科技有限公司", "unit_type": "企业", "non_enterprise": "0",
        "city": "南京", "province": "江苏", "nature": "民企", "industry": "制造",
        "scale_tier": "中型", "is_listed": False, "work_cities": ["南京"],
        "biz_scope": "工业机器人研发制造", "bizEvidence": "专注于工业机器人研发制造",
        "ind_code": "mech", "ind_conf": "model", "ind_why": "主营匹配机械装备",
        "industry_rank_label": "普通公司", "rank_checked": "1",
        "rank_tier": "", "rank_dim": "", "rank_hits": [],
        "segment": "工业机器人", "segment_source_url": "https://example.com/about",
        "segment_leader": "none", "segment_leader_url": "", "segment_leader_conf": "medium",
        "growth_tier": "none", "growth_note": "未见成长性证据",
        "growth_hits": [], "growth_evidence_url": "",
        "jobSource": "校招公告",
        "jobs": [{"title": "研发工程师",
                  "requirements": "职责：研发；工作地点：南京；招聘阶段：校招；要求：本科",
                  "salary": "未知", "source_url": "https://example.com/jobs"}],
        "jobEvidence": "2026届校园招聘研发工程师", "source": "https://example.com/jobs",
        "city_url": "https://example.com/about", "nature_url": "https://example.com/about",
        "industry_url": "https://example.com/about",
        "scale_tier_url": "https://example.com/about",
        "work_cities_url": "https://example.com/jobs",
        "clues": [{"field": "福利待遇", "value": "五险一金", "claim": "提供五险一金",
                   "source_url": "https://example.com/jobs"}],
    }
    rec.update(over)
    return rec


def nonent_record(**over):
    rec = full_record(
        name="南京测试大学", unit_type="高校", non_enterprise="1",
        nature="事业单位", industry="教育", ind_code="unknown", ind_conf="none",
        ind_why="非企业不判码",
        industry_rank_label="不适用（非企业主体）", rank_checked="0",
        rank_tier="", rank_dim="", rank_hits=[],
        segment_leader="unknown", segment_leader_url="", segment_leader_conf="",
        growth_tier="none", growth_note="非企业主体，不适用成长性评价",
        jobSource="未知", jobs=[], jobEvidence="未知", source="https://example.com/about",
        jobSource_url="", work_cities=["南京"], clues=[],
    )
    rec.update(over)
    return rec


class MetricVocabTests(unittest.TestCase):
    def test_derive_rank_fields_three_states(self):
        ent = M.derive_rank_fields(False, [])
        self.assertEqual((ent["industry_rank_label"], ent["rank_checked"]), ("普通公司", "1"))
        self.assertEqual(ent["rank_hits"], [])
        hit = {"list": "2025中国制造业500强", "year": "2025", "rank": "88",
               "rank_dim": "scale", "rank_tier": "china500",
               "source_url": "https://example.com/rank", "confidence": "high",
               "group_scope": "本主体"}
        got = M.derive_rank_fields(False, [hit])
        self.assertEqual(got["industry_rank_label"], "榜单在列")
        self.assertEqual(got["rank_tier"], "national_leader")
        self.assertEqual(got["rank_dim"], "merged")
        ne = M.derive_rank_fields(True, [hit])
        self.assertEqual(ne["industry_rank_label"], "不适用（非企业主体）")
        self.assertEqual(ne["rank_checked"], "0")
        self.assertEqual(ne["rank_hits"], [])

    def test_top_rank_tier_precedence(self):
        hits = [{"rank_tier": "niche"}, {"rank_tier": "china500"}, {"rank_tier": "province100"}]
        self.assertEqual(M.top_rank_tier(hits), "national_leader")
        hits.append({"rank_tier": "global_leader"})
        self.assertEqual(M.top_rank_tier(hits), "global_leader")

    def test_clean_rank_hits_drops_bad_url_and_keeps_group_scope(self):
        raw = [
            {"list": "世界500强", "rank_tier": "global_leader", "rank_dim": "scale",
             "source_url": "ftp://bad", "group_scope": "本主体"},
            {"list": "中国500强", "rank_tier": "china500", "rank_dim": "scale",
             "source_url": "https://example.com/rank", "group_scope": "集团·非本主体",
             "confidence": "weird"},
        ]
        got = M.clean_rank_hits(raw)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["group_scope"], "集团·非本主体")
        self.assertEqual(got[0]["confidence"], "medium")

    def test_unit_type_and_nonenterprise_expected(self):
        self.assertTrue(M.expected_non_enterprise({"unit_type": "高校"}))
        self.assertTrue(M.expected_non_enterprise({"unit_type": "事业单位/科研院所"}))
        self.assertFalse(M.expected_non_enterprise({"unit_type": "企业"}))
        self.assertFalse(M.expected_non_enterprise({"unit_type": "教培"}))
        self.assertFalse(M.expected_non_enterprise({"unit_type": "其他"}))

    def test_url_must_be_strict_http_with_host(self):
        for bad in ("https://", "https://bad host/a", "https:///x", "ftp://example.com/a",
                    "https://user:pw@example.com/a", "https://example.com:99999/a",
                    "https://example..com/a", "javascript:alert(1)"):
            self.assertFalse(M.is_http_url(bad), bad)
        for good in ("https://example.com/a", "http://sub.example.com.cn/a?b=1",
                     "http://127.0.0.1:8000/x"):
            self.assertTrue(M.is_http_url(good), good)

    def test_group_only_rank_hit_kept_but_not_self(self):
        hits = [{"list": "2025世界500强", "year": "2025", "rank": "1",
                 "rank_dim": "scale", "rank_tier": "global_leader",
                 "source_url": "https://example.com/rank", "confidence": "medium",
                 "group_scope": "集团·非本主体"}]
        got = M.derive_rank_fields(False, hits)
        self.assertEqual(got["industry_rank_label"], "普通公司")
        self.assertEqual(got["rank_checked"], "1")
        self.assertEqual(got["rank_tier"], "")
        self.assertEqual(got["rank_dim"], "")
        self.assertEqual(len(got["rank_hits"]), 1)

    def test_value_supported_by_quote(self):
        self.assertTrue(M.value_supported_by_quote("五险一金、人才公寓",
                                                   "提供五险一金、人才公寓、导师制。"))
        self.assertTrue(M.value_supported_by_quote("提供五险一金", "五险一金、人才公寓"))
        self.assertFalse(M.value_supported_by_quote("提供三年免费住房", "提供五险一金。"))


class ValidateRecordTests(unittest.TestCase):
    def test_complete_enterprise_record_ok(self):
        res = M.validate_record(full_record(), raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["status"], "ok")

    def test_missing_fields_are_incomplete_not_invalid(self):
        res = M.validate_record(full_record(biz_scope="未知", bizEvidence="未知",
                                           jobs=[], jobSource="未知", jobEvidence="未知"),
                                raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["status"], "incomplete")
        self.assertIn("biz_scope", res["missing"])
        self.assertIn("jobs", res["missing"])
        self.assertIn("jobSource", res["missing"])

    def test_rank_checked_mismatch_is_hard_error(self):
        res = M.validate_record(full_record(rank_checked="0"),
                                raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertEqual(res["status"], "invalid")
        self.assertIn("rank_checked_mismatch", [e["code"] for e in res["errors"]])

    def test_rank_on_list_requires_hits(self):
        res = M.validate_record(full_record(industry_rank_label="榜单在列"),
                                raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        codes = [e["code"] for e in res["errors"]]
        self.assertIn("rank_on_list_without_hits", codes)

    def test_nonent_must_not_have_rank_hits(self):
        hit = {"list": "中国500强", "year": "2025", "rank": "",
               "rank_dim": "scale", "rank_tier": "china500",
               "source_url": "https://example.com/about",
               "confidence": "low", "group_scope": "本主体"}
        rec = nonent_record(rank_hits=[hit], industry_rank_label="榜单在列",
                            rank_checked="1", rank_tier="national_leader",
                            rank_dim="merged")
        res = M.validate_record(rec, raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        codes = [e["code"] for e in res["errors"]]
        self.assertIn("non_enterprise_has_hits", codes)
        self.assertIn("rank_label_mismatch", codes)

    def test_nonent_clean_record_has_no_errors(self):
        rec = nonent_record(jobSource="未知", jobs=[], jobEvidence="未知",
                            unit_type="高校", non_enterprise="1",
                            industry_rank_label="不适用（非企业主体）",
                            rank_checked="0", segment_leader="unknown",
                            growth_tier="none", growth_note="非企业主体")
        res = M.validate_record(rec, raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertEqual(res["errors"], [])

    def test_fabricated_evidence_is_error(self):
        res = M.validate_record(full_record(bizEvidence="这句话原文里没有"),
                                raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        codes = [e["code"] for e in res["errors"]]
        self.assertIn("biz_evidence_invalid", codes)
        res2 = M.validate_record(full_record(jobEvidence="编造的岗位证据"),
                                 raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("job_evidence_invalid", [e["code"] for e in res2["errors"]])
        res3 = M.validate_record(
            full_record(clues=[{"field": "福利待遇", "value": "包吃",
                                "claim": "原文没有这句",
                                "source_url": "https://example.com/jobs"}]),
            raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("clue_claim_invalid", [e["code"] for e in res3["errors"]])

    def test_url_outside_pack_is_error(self):
        res = M.validate_record(full_record(city_url="https://other.example/x"),
                                raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("url_not_in_pack", [e["code"] for e in res["errors"]])
        self.assertIn("url_invalid", [
            e["code"] for e in M.validate_record(
                full_record(city_url="见 docs/x.md"),
                raw_text=RAW_TEXT, raw_urls=RAW_URLS)["errors"]])

    def test_rank_hit_url_and_scope_checked_against_pack(self):
        good = {"list": "2025中国制造业500强", "year": "2025", "rank": "88",
                "rank_dim": "scale", "rank_tier": "china500",
                "source_url": "https://example.com/outside",
                "confidence": "high", "group_scope": "本主体"}
        res = M.validate_record(
            full_record(industry_rank_label="榜单在列", rank_checked="1",
                        rank_tier="national_leader", rank_dim="merged", rank_hits=[good]),
            raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("rank_hit_url_not_in_pack", [e["code"] for e in res["errors"]])
        bad_scope = dict(good, source_url="https://example.com/about", group_scope="随便写")
        res2 = M.validate_record(
            full_record(industry_rank_label="榜单在列", rank_checked="1",
                        rank_tier="national_leader", rank_dim="merged", rank_hits=[bad_scope]),
            raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("rank_hit_scope_invalid", [e["code"] for e in res2["errors"]])

    def test_growth_requires_note_and_url(self):
        res = M.validate_record(
            full_record(growth_tier="rising_star", growth_note="",
                        growth_evidence_url="", growth_hits=[]),
            raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        codes = [e["code"] for e in res["errors"]]
        self.assertIn("growth_note_missing", codes)
        self.assertIn("growth_url_missing", codes)

    def test_segment_leader_requires_http_source(self):
        res = M.validate_record(
            full_record(segment_leader="third_party_top", segment_leader_url=""),
            raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("segment_leader_url_missing", [e["code"] for e in res["errors"]])

    def test_jobs_require_evidence_and_source(self):
        res = M.validate_record(
            full_record(jobSource="未知"), raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("jobs_without_source", [e["code"] for e in res["errors"]])
        res2 = M.validate_record(
            full_record(jobEvidence="未知"), raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("job_evidence_missing", [e["code"] for e in res2["errors"]])
        res3 = M.validate_record(
            full_record(jobSource="校招公告", jobs=[], jobEvidence="2026届校园招聘研发工程师"),
            raw_text=RAW_TEXT, raw_urls=RAW_URLS)
        self.assertIn("jobs_empty_with_source", [e["code"] for e in res3["errors"]])


class CoverageTests(unittest.TestCase):
    def test_coverage_separates_profiled_and_placeholder(self):
        records = [full_record(), nonent_record(), {"name": "空白占位"}]
        cov = M.coverage(records)
        self.assertEqual(cov["total_rows"], 3)
        self.assertEqual(cov["profiled_rows"], 2)
        self.assertEqual(cov["blank_placeholder_rows"], 1)
        self.assertEqual(cov["coverage_base"], 2)
        m = cov["metrics"]
        self.assertEqual(m["rank"]["普通公司"], 1)
        self.assertEqual(m["rank"]["不适用（非企业主体）"], 1)
        self.assertEqual(m["rank"]["未核实_企业"], 0)
        self.assertEqual(m["segment"]["none"], 1)
        self.assertEqual(m["segment"]["unknown"], 1)
        self.assertEqual(m["growth"]["none"], 2)
        self.assertEqual(m["growth"]["blank"], 0)
        self.assertEqual(m["ind_code"]["known"], 1)
        self.assertEqual(m["ind_code"]["unknown"], 1)
        self.assertEqual(cov["fields"]["clues"]["filled"], 1)
        self.assertEqual(cov["fields"]["clues"]["clue_rows"], 1)
        self.assertEqual(cov["fields"]["city"]["filled"], 2)
        self.assertEqual(cov["fields"]["jobs"]["filled"], 1)
        self.assertEqual(cov["fields"]["biz_scope"]["rate"], 1.0)

    def test_blank_growth_and_unknown_rank_are_gaps(self):
        rec = full_record(growth_tier="", industry_rank_label="", rank_checked="0",
                          rank_hits=[], segment_leader="unknown")
        cov = M.coverage([rec])
        self.assertEqual(cov["profiled_rows"], 1)
        self.assertEqual(cov["metrics"]["growth"]["blank"], 1)
        self.assertEqual(cov["metrics"]["rank"]["未核实_企业"], 1)
        self.assertEqual(cov["fields"]["growth_tier"]["unknown"], 1)
        self.assertEqual(cov["fields"]["industry_rank_label"]["unknown"], 1)
        self.assertEqual(cov["fields"]["rank_checked"]["filled"], 1)

    def test_unknown_string_not_filled(self):
        rec = {"name": "测试未知", "city": "南京", "ind_code": "unknown",
               "growth_tier": "unknown", "industry": ""}
        cov = M.coverage([rec])
        self.assertEqual(cov["fields"]["ind_code"]["filled"], 0)
        self.assertEqual(cov["fields"]["ind_code"]["unknown"], 1)
        self.assertEqual(cov["fields"]["growth_tier"]["filled"], 0)
        self.assertEqual(cov["fields"]["industry"]["filled"], 0)

    def test_jobs_not_audited_hides_job_fields(self):
        cov = M.coverage([full_record()], jobs_audited=False)
        self.assertNotIn("jobs", cov["fields"])
        self.assertNotIn("jobSource", cov["fields"])
        self.assertEqual(cov["metrics"]["jobs"], {})

    def test_summarize_issues_counts_and_lists(self):
        bad = full_record(rank_checked="0")
        good = full_record()
        got = M.summarize_issues([bad, good])
        self.assertIn("rank_checked_mismatch", got["issue_counts"])
        self.assertEqual(len(got["invalid"]), 1)
        self.assertEqual(got["invalid"][0]["name"], bad["name"])


if __name__ == "__main__":
    unittest.main()
