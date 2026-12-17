# -*- coding: utf-8 -*-
"""公告检索与背景补采的并发/错误上报/落盘节流（离线单测）。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock

import collect_background as CB
import fair_notices as N
import portal


class FairNoticesTests(unittest.TestCase):
    def setUp(self):
        self.old_state = dict(N._STATE)
        self.old_cache = N.CACHE
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        N.CACHE = os.path.join(self.td.name, "fair_notices_cache.json")
        N._STATE.update({"busy": False, "done": False, "query": "", "items": [],
                         "fetched_at": "", "started_at": "", "scanned": 0,
                         "error": None, "source_errors": []})

    def tearDown(self):
        N.CACHE = self.old_cache
        N._STATE.clear()
        N._STATE.update(self.old_state)

    def test_three_sources_run_concurrently_and_merge_in_order(self):
        barrier = threading.Barrier(3)

        def fair(kw, scanned):
            barrier.wait(timeout=2)
            return ([{"zphid": "z1", "zphmc": "2099双选会",
                      "jbkssj": "2099-01-01 09:00:00",
                      "jbjssj": "2099-01-01 12:00:00",
                      "jbzd": "南京工业大学", "jbcd": "南京"}], 1, [])

        def notices(kw, scanned):
            barrier.wait(timeout=2)
            return ([{"xwid": "n1", "xwbt": "南京招聘会公告",
                      "tzljdz": "https://example.com/n1", "fbsj": "2099-01-02"}], 1, [])

        def nju(kw, scanned):
            barrier.wait(timeout=2)
            return ([{"id": "u1", "title": "南京大学双选会公告",
                      "publishedAt": "2099-01-03", "status": "PUBLISHED"}], 1, [])

        with mock.patch.object(N, "_job91_fairs", side_effect=fair), \
                mock.patch.object(N, "_job91_notices", side_effect=notices), \
                mock.patch.object(N, "_nju_notices", side_effect=nju), \
                mock.patch.object(N, "_roster_counts",
                                  return_value=({"z1": 5}, [])), \
                mock.patch.object(N, "_announcement_infos",
                                  return_value=({"z1": {"audience": "employer",
                                                        "has_list": False}}, [])):
            got = N.run_search("")
        self.assertEqual(got["errors"], [])
        self.assertEqual(got["scanned"], 3)
        sources = [it["source"] for it in got["items"]]
        self.assertEqual(sources[0], "江苏91job")
        self.assertIn("南京大学就业网", sources)
        self.assertEqual(len(got["items"]), 3)
        event = got["items"][0]
        self.assertEqual(event["zphid"], "z1")
        self.assertEqual(event["roster_count"], 5)
        self.assertEqual(event["roster_state"], "rolling")
        self.assertEqual(event["announcement_to"], "employer")
        self.assertFalse(event["announcement_has_list"])

    def test_roster_counts_distinguish_empty_and_report_failures(self):
        def fake_http(url, payload=None, referer=None, timeout=12):
            if url != N.JOB91_ROSTER:
                raise RuntimeError("unexpected url")
            if payload.get("zphid") == "z1":
                return {"result": {"total": 0}}
            if payload.get("zphid") == "z2":
                return {"result": {"total": 111}}
            if payload.get("zphid") == "z3":
                return {"result": {}}
            raise RuntimeError("roster down")

        with mock.patch.object(N, "_http", side_effect=fake_http):
            counts, errors = N._roster_counts(["z1", "z2", "z3", "z4"])
        self.assertEqual(counts, {"z1": 0, "z2": 111})
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("z3" in e and "total" in e for e in errors))
        self.assertTrue(any("z4" in e and "roster down" in e for e in errors))

    def test_run_search_marks_empty_rolling_and_unknown_roster(self):
        rows = [
            {"zphid": "z1", "zphmc": "甲大学双选会", "jbkssj": "2099-01-01 09:00:00",
             "jbjssj": "2099-01-01 12:00:00", "jbzd": "甲大学", "jbcd": "南京"},
            {"zphid": "z2", "zphmc": "乙大学双选会", "jbkssj": "2099-01-02 09:00:00",
             "jbjssj": "2099-01-02 12:00:00", "jbzd": "乙大学", "jbcd": "南京"},
            {"zphid": "z3", "zphmc": "丙大学双选会", "jbkssj": "2099-01-03 09:00:00",
             "jbjssj": "2099-01-03 12:00:00", "jbzd": "丙大学", "jbcd": "南京"},
        ]
        with mock.patch.object(N, "_job91_fairs", return_value=(rows, 3, [])), \
                mock.patch.object(N, "_job91_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_roster_counts",
                                  return_value=({"z1": 0, "z2": 7}, ["z3 失败"])), \
                mock.patch.object(N, "_announcement_infos", return_value=({
                    "z1": {"audience": "employer", "has_list": False},
                    "z2": {"audience": "employer", "has_list": False},
                    "z3": {"audience": "unknown", "has_list": False},
                }, [])):
            got = N.run_search("")
        by_title = {it["title"]: it for it in got["items"]}
        self.assertEqual(by_title["甲大学双选会"]["roster_state"], "empty")
        self.assertIs(by_title["甲大学双选会"]["roster_count"], 0)
        self.assertEqual(by_title["乙大学双选会"]["roster_state"], "rolling")
        self.assertEqual(by_title["乙大学双选会"]["roster_count"], 7)
        self.assertIsNone(by_title["丙大学双选会"]["roster_state"])
        self.assertIsNone(by_title["丙大学双选会"]["roster_count"])
        self.assertEqual(by_title["丙大学双选会"]["announcement_to"], "unknown")
        self.assertIn("z3 失败", got["errors"])

    def test_announcement_flags_distinguish_employer_and_student_list(self):
        employer = N._announcement_flags(
            "<p>尊敬的用人单位：</p><p>请登录就业网预订展位，报名截止12月20日。</p>",
            "南京某大学冬季双选会邀请函")
        self.assertEqual(employer, {"audience": "employer", "has_list": False})

        employer_call = N._announcement_flags(
            "<p>一、招聘会安排</p><p>请有意向的用人单位及时登录就业信息网预订展位。</p>")
        self.assertEqual(employer_call["audience"], "employer")

        network_call = N._announcement_flags(
            "<p>欢迎社会各界企业在线发布招聘信息选聘我校毕业生。</p>")
        self.assertEqual(network_call["audience"], "employer")

        student_list = N._announcement_flags(
            "<p>一、招聘会时间</p><p>三、企业信息</p>"
            "<table><tr><th>展位号</th><th>单位名称</th></tr>"
            "<tr><td>1</td><td>甲公司</td></tr></table>")
        self.assertEqual(student_list, {"audience": "student", "has_list": True})

        student_notice = N._announcement_flags(
            "<p>时间：12月20日</p><p>地点：体育馆</p><p>参会对象：2027届毕业生。</p>")
        self.assertEqual(student_notice, {"audience": "student", "has_list": False})

        self.assertEqual(N._announcement_flags(""),
                         {"audience": "unknown", "has_list": False})

    def test_run_search_uses_student_announcement_as_final_signal(self):
        rows = [
            {"zphid": "z1", "zphmc": "甲大学双选会", "jbkssj": "2099-01-01 09:00:00",
             "jbjssj": "2099-01-01 12:00:00", "jbzd": "甲大学", "jbcd": "南京"},
            {"zphid": "z2", "zphmc": "乙大学引才活动", "jbkssj": "2099-01-02 09:00:00",
             "jbjssj": "2099-01-02 12:00:00", "jbzd": "乙大学", "jbcd": "南京"},
            {"zphid": "z3", "zphmc": "丙大学双选会", "jbkssj": "2099-01-03 09:00:00",
             "jbjssj": "2099-01-03 12:00:00", "jbzd": "丙大学", "jbcd": "南京"},
            {"zphid": "z4", "zphmc": "丁大学宣讲会", "jbkssj": "2099-01-04 09:00:00",
             "jbjssj": "2099-01-04 12:00:00", "jbzd": "丁大学", "jbcd": "南京"},
            {"zphid": "z5", "zphmc": "戊大学双选会", "jbkssj": "2099-01-05 09:00:00",
             "jbjssj": "2099-01-05 12:00:00", "jbzd": "戊大学", "jbcd": "南京"},
        ]
        infos = {
            "z1": {"audience": "student", "has_list": True},
            "z2": {"audience": "student", "has_list": True},
            "z3": {"audience": "employer", "has_list": False},
            "z4": {"audience": "student", "has_list": False},
            "z5": {"audience": "employer", "has_list": False},
        }
        counts = {"z1": 22, "z2": 0, "z3": 5, "z4": 0}
        with mock.patch.object(N, "_job91_fairs", return_value=(rows, 5, [])), \
                mock.patch.object(N, "_job91_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_roster_counts", return_value=(counts, [])), \
                mock.patch.object(N, "_announcement_infos", return_value=(infos, [])):
            got = N.run_search("")
        by_title = {it["title"]: it for it in got["items"]}
        self.assertEqual(by_title["甲大学双选会"]["roster_state"], "final")
        self.assertEqual(by_title["甲大学双选会"]["roster_count"], 22)
        self.assertEqual(by_title["乙大学引才活动"]["roster_state"], "final")
        self.assertEqual(by_title["乙大学引才活动"]["roster_count"], 0)
        self.assertEqual(by_title["丙大学双选会"]["roster_state"], "rolling")
        self.assertEqual(by_title["丙大学双选会"]["announcement_to"], "employer")
        self.assertEqual(by_title["丁大学宣讲会"]["roster_state"], "empty")
        self.assertIsNone(by_title["戊大学双选会"]["roster_state"])

    def test_announcement_fetch_errors_are_reported(self):
        def fake_http(url, payload=None, referer=None, timeout=12):
            zid = url.rstrip("/").rsplit("/", 1)[-1]
            if zid == "z1":
                return {"result": {"zphsmnr": "<p>尊敬的用人单位：请报名参会</p>",
                                   "zphmc": "甲大学双选会"}}
            raise RuntimeError("detail down")

        with mock.patch.object(N, "_http", side_effect=fake_http):
            infos, errors = N._announcement_infos(["z1", "z2"])
        self.assertEqual(infos["z1"], {"audience": "employer", "has_list": False})
        self.assertNotIn("z2", infos)
        self.assertEqual(len(errors), 1)
        self.assertIn("z2", errors[0])
        self.assertIn("detail down", errors[0])

    def test_announcement_error_does_not_mark_final(self):
        rows = [{"zphid": "z1", "zphmc": "甲大学双选会",
                 "jbkssj": "2099-01-01 09:00:00", "jbjssj": "2099-01-01 12:00:00",
                 "jbzd": "甲大学", "jbcd": "南京"}]
        with mock.patch.object(N, "_job91_fairs", return_value=(rows, 1, [])), \
                mock.patch.object(N, "_job91_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_roster_counts",
                                  return_value=({"z1": 9}, [])), \
                mock.patch.object(N, "_announcement_infos",
                                  return_value=({}, ["场次 z1 公告查询失败：timeout"])):
            got = N.run_search("")
        event = got["items"][0]
        self.assertEqual(event["roster_state"], "rolling")
        self.assertEqual(event["announcement_to"], "unknown")
        self.assertIn("场次 z1 公告查询失败：timeout", got["errors"])

    def test_signup_deadline_extracts_registration_cutoffs(self):
        dl = N._signup_deadline
        self.assertEqual(
            dl("<p>展位申请时间：即日起至12月14日17:30。</p>", datetime(2026, 12, 16)),
            "2026-12-14 17:30")
        self.assertEqual(
            dl("<p>预订截止时间为12月15日15:00。因故需取消展位的请在12月16日10:00前电话联系。</p>",
               datetime(2026, 12, 21)),
            "2026-12-15 15:00")
        self.assertEqual(
            dl("<p>展位申请截止日期为2026年12月15日12:00。</p>", datetime(2026, 12, 22)),
            "2026-12-15 12:00")
        self.assertEqual(
            dl("<p>报名时间：2026年11月27日—12月18日15:00。</p>", datetime(2026, 12, 23)),
            "2026-12-18 15:00")
        self.assertEqual(
            dl("<p>请于12月14日前登录就业网申请预约。主办方将于12月14日前审核。</p>",
               datetime(2026, 12, 21)),
            "2026-12-14 23:59")
        self.assertEqual(
            dl("<p>展位申请截止时间为2025年11月15日。</p>", datetime(2026, 11, 17)),
            "2026-11-15 23:59")
        self.assertIsNone(
            dl("<p>展位号将在主办方统一审核分配后公布。</p>", datetime(2026, 12, 21)))
        self.assertIsNone(
            dl("<p>请于12月17日16:00前提交入校人员信息。</p>", datetime(2026, 12, 21)))
        self.assertIsNone(
            dl("<p>报名截止：10月31日。</p>", datetime(2026, 10, 10)))
        self.assertIsNone(dl("", datetime(2026, 12, 21)))

    def test_announcement_infos_adds_deadline_only_when_starts_given(self):
        def fake_http(url, payload=None, referer=None, timeout=12):
            return {"result": {
                "zphsmnr": ("<p>尊敬的用人单位：预订截止时间为12月15日15:00。"
                            "学校将于12月17日前完成审核。</p>"),
                "zphmc": "甲大学双选会"}}

        with mock.patch.object(N, "_http", side_effect=fake_http):
            plain, errors = N._announcement_infos(["z1"])
            with_starts, errors2 = N._announcement_infos(
                ["z1"], {"z1": datetime(2026, 12, 21, 14)})
        self.assertEqual(errors, [])
        self.assertEqual(errors2, [])
        self.assertEqual(plain["z1"], {"audience": "employer", "has_list": False})
        self.assertEqual(with_starts["z1"]["deadline"], "2026-12-15 15:00")
        self.assertEqual(with_starts["z1"]["review_due"], "2026-12-17 23:59")
        self.assertEqual(with_starts["z1"]["review_basis"], "review_date")
        self.assertEqual(with_starts["z1"]["audience"], "employer")

    def test_review_due_extracts_absolute_relative_and_ahead(self):
        rd = N._review_due
        self.assertEqual(
            rd("<p>请在报名截止前提交展位申请，主办方将于12月14日前完成展位审核，"
               "并向用人单位后台发放《参会通知》。</p>",
               datetime(2026, 12, 16, 14), "2026-12-14 17:30"),
            ("2026-12-14 23:59", "review_date"))
        self.assertEqual(
            rd("<p>用人单位展位申请截止日期为2026年12月15日12:00。待申请结束审核完毕后，"
               "我院工作人员将在两个工作日内以电话形式与用人单位确认，并通过邮箱发布参会须知。</p>",
               datetime(2026, 12, 22, 9, 30), "2026-12-15 12:00"),
            ("2026-12-17 23:59", "deadline_bday"))
        self.assertEqual(
            rd("<p>单位提交申请后，学校将于2个工作日内完成审核。</p>",
               datetime(2026, 12, 23, 9), "2026-12-13 17:00"),
            ("2026-12-15 23:59", "deadline_bday"))
        self.assertEqual(
            rd("<p>报名时间：2026年11月27日—12月18日15:00。审核将在报名截止后2个工作日内完成。</p>",
               datetime(2026, 12, 23, 14, 30), "2026-12-18 15:00"),
            ("2026-12-22 23:59", "deadline_bday"))
        self.assertEqual(
            rd("<p>会议规模：限200家用人单位，预定结果将提前3天公布。</p>",
               datetime(2026, 12, 23, 14, 30), None),
            ("2026-12-20 14:30", "ahead_days"))
        self.assertEqual(
            rd("<p>主办方将于2025年12月14日前完成展位审核。</p>",
               datetime(2026, 12, 16, 14), "2026-12-14 17:30"),
            ("2026-12-14 23:59", "review_date"))
        self.assertEqual(
            rd("<p>展位号将在主办方统一审核分配后公布。</p>",
               datetime(2026, 12, 21), None), (None, ""))
        self.assertEqual(
            rd("<p>如参会单位遇特殊情况不能按时参会，请至少提前3个工作日告知学校。</p>",
               datetime(2026, 12, 22), "2026-12-15 12:00"), (None, ""))
        self.assertEqual(
            rd("<p>审核通过后至少提前五个工作日在“招聘会”板块预订展位。</p>",
               datetime(2026, 12, 23), None), (None, ""))

    def test_run_search_marks_final_after_deadline_with_roster(self):
        rows = [
            {"zphid": "z1", "zphmc": "甲大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "甲大学", "jbcd": "南京"},
            {"zphid": "z2", "zphmc": "乙大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "乙大学", "jbcd": "南京"},
            {"zphid": "z3", "zphmc": "丙大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "丙大学", "jbcd": "南京"},
            {"zphid": "z4", "zphmc": "丁大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "丁大学", "jbcd": "南京"},
        ]
        infos = {
            "z1": {"audience": "employer", "has_list": False,
                   "deadline": "2026-12-15 15:00",
                   "review_due": "2026-12-15 23:59", "review_basis": "review_date"},
            "z2": {"audience": "employer", "has_list": False,
                   "deadline": "2026-12-15 15:00",
                   "review_due": "2026-12-18 23:59", "review_basis": "review_date"},
            "z3": {"audience": "employer", "has_list": False,
                   "deadline": "2026-12-15 15:00",
                   "review_due": "2026-12-15 23:59", "review_basis": "review_date"},
            "z4": {"audience": "employer", "has_list": False,
                   "deadline": "2026-12-15 15:00",
                   "review_due": "2026-12-15 23:59", "review_basis": "review_date"},
        }
        counts = {"z1": 111, "z2": 30, "z3": 0}
        with mock.patch.object(N, "_now", return_value=datetime(2026, 12, 16, 10, 0)), \
                mock.patch.object(N, "_job91_fairs", return_value=(rows, 4, [])), \
                mock.patch.object(N, "_job91_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_roster_counts", return_value=(counts, ["z4 失败"])), \
                mock.patch.object(N, "_announcement_infos", return_value=(infos, [])):
            got = N.run_search("")
        by_title = {it["title"]: it for it in got["items"]}
        z1 = by_title["甲大学双选会"]
        self.assertEqual(z1["roster_state"], "closed")
        self.assertEqual(z1["final_basis"], "")
        self.assertFalse(z1["roster_complete"])
        self.assertEqual(z1["roster_incomplete_reason"], "deadline_passed_no_list")
        self.assertEqual(z1["review_due"], "2026-12-15 23:59")
        self.assertTrue(z1["review_due_passed"])
        z2 = by_title["乙大学双选会"]
        self.assertEqual(z2["roster_state"], "closed")
        self.assertEqual(z2["final_basis"], "")
        self.assertFalse(z2["roster_complete"])
        self.assertFalse(z2["review_due_passed"])
        z3 = by_title["丙大学双选会"]
        self.assertEqual(z3["roster_state"], "closed")
        self.assertTrue(z3["review_due_passed"])
        z4 = by_title["丁大学双选会"]
        self.assertEqual(z4["roster_state"], "closed")
        self.assertEqual(z4["final_basis"], "")

    def test_run_search_marks_final_after_deadline_but_never_over_final(self):
        rows = [
            {"zphid": "z1", "zphmc": "甲大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "甲大学", "jbcd": "南京"},
            {"zphid": "z2", "zphmc": "乙大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "乙大学", "jbcd": "南京"},
            {"zphid": "z3", "zphmc": "丙大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "丙大学", "jbcd": "南京"},
        ]
        infos = {
            "z1": {"audience": "employer", "has_list": False,
                   "deadline": "2026-12-15 15:00"},
            "z2": {"audience": "employer", "has_list": False,
                   "deadline": "2026-12-20 12:00"},
            "z3": {"audience": "student", "has_list": True,
                   "deadline": "2026-12-15 15:00"},
        }
        with mock.patch.object(N, "_now", return_value=datetime(2026, 12, 16, 10, 0)), \
                mock.patch.object(N, "_job91_fairs", return_value=(rows, 3, [])), \
                mock.patch.object(N, "_job91_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_roster_counts",
                                  return_value=({"z1": 53, "z2": 8, "z3": 22}, [])), \
                mock.patch.object(N, "_announcement_infos", return_value=(infos, [])):
            got = N.run_search("")
        by_title = {it["title"]: it for it in got["items"]}
        final_dl = by_title["甲大学双选会"]
        self.assertEqual(final_dl["roster_state"], "closed")
        self.assertEqual(final_dl["final_basis"], "")
        self.assertFalse(final_dl["roster_complete"])
        self.assertEqual(final_dl["roster_incomplete_reason"], "deadline_passed_no_list")
        self.assertEqual(final_dl["signup_deadline"], "2026-12-15 15:00")
        self.assertTrue(final_dl["deadline_passed"])
        rolling = by_title["乙大学双选会"]
        self.assertEqual(rolling["roster_state"], "rolling")
        self.assertEqual(rolling["signup_deadline"], "2026-12-20 12:00")
        self.assertFalse(rolling["deadline_passed"])
        final = by_title["丙大学双选会"]
        self.assertEqual(final["roster_state"], "final")
        self.assertEqual(final["final_basis"], "announcement_list")
        self.assertTrue(final["roster_complete"])
        self.assertEqual(final["roster_incomplete_reason"], "")
        self.assertTrue(final["deadline_passed"])

    def test_run_search_deadline_passed_without_roster_stays_closed(self):
        rows = [
            {"zphid": "z1", "zphmc": "甲大学双选会", "jbkssj": "2026-12-21 14:00:00",
             "jbjssj": "2026-12-21 17:00:00", "jbzd": "甲大学", "jbcd": "南京"},
        ]
        infos = {"z1": {"audience": "employer", "has_list": False,
                        "deadline": "2026-12-15 15:00"}}
        with mock.patch.object(N, "_now", return_value=datetime(2026, 12, 16, 10, 0)), \
                mock.patch.object(N, "_job91_fairs", return_value=(rows, 1, [])), \
                mock.patch.object(N, "_job91_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])), \
                mock.patch.object(N, "_roster_counts", return_value=({"z1": 0}, [])), \
                mock.patch.object(N, "_announcement_infos", return_value=(infos, [])):
            got = N.run_search("")
        it = {x["title"]: x for x in got["items"]}["甲大学双选会"]
        self.assertEqual(it["roster_state"], "closed")
        self.assertEqual(it["final_basis"], "")
        self.assertTrue(it["deadline_passed"])

    def test_source_failure_is_collected_not_swallowed(self):
        with mock.patch.object(N, "_job91_fairs", return_value=([], 0, [])), \
                mock.patch.object(N, "_job91_notices",
                                  side_effect=RuntimeError("net down")), \
                mock.patch.object(N, "_nju_notices", return_value=([], 0, [])):
            got = N.run_search("x")
        self.assertEqual(got["items"], [])
        self.assertTrue(any("91job公告失败" in e and "net down" in e
                            for e in got["errors"]))

    def test_parallel_queries_keep_order_and_report_errors(self):
        def fetch(q):
            if q == "bad":
                raise RuntimeError("boom")
            return q.upper()
        results, errors = N._parallel_queries(["a", "bad", "c"], fetch)
        self.assertEqual(results, ["A", None, "C"])
        self.assertEqual(len(errors), 1)
        self.assertIn("bad", errors[0])
        self.assertIn("boom", errors[0])

    def test_inner_query_error_surfaces_from_notices(self):
        def fake_http(url, payload=None, referer=None, timeout=12):
            if payload and payload.get("keyword") == "招聘会":
                raise RuntimeError("timeout")
            return {"result": {"records": [{
                "xwid": "1", "xwbt": "南京双选会公告",
                "tzljdz": "https://example.com/n1", "fbsj": "2026-12-01"}]}}
        with mock.patch.object(N, "_http", side_effect=fake_http):
            rows, scanned, errors = N._job91_notices("", 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(scanned, 1)
        self.assertTrue(any("招聘会" in e and "timeout" in e for e in errors))

    def test_worker_records_source_errors_and_cache(self):
        with mock.patch.object(N, "run_search", return_value={
                "items": [], "scanned": 2, "errors": ["91job公告失败：x"]}):
            N._worker("")
        st = N.status()
        self.assertTrue(st["done"])
        self.assertFalse(st["busy"])
        self.assertEqual(st["source_errors"], ["91job公告失败：x"])
        self.assertIn("部分来源查询失败", st["error"])
        self.assertTrue(os.path.isfile(N.CACHE))
        saved = json.load(open(N.CACHE, encoding="utf-8"))
        self.assertEqual(saved["scanned"], 2)

    def test_worker_exception_sets_explicit_error(self):
        with mock.patch.object(N, "run_search", side_effect=RuntimeError("boom")):
            N._worker("x")
        st = N.status()
        self.assertFalse(st["busy"])
        self.assertIn("查询失败", st["error"])
        self.assertTrue(any("boom" in e for e in st["source_errors"]))


class CollectBackgroundTests(unittest.TestCase):
    def test_site_and_announcement_run_concurrently(self):
        site_started = threading.Event()
        ann_started = threading.Event()

        def fake_ann(name, variants, strong):
            ann_started.set()
            if not site_started.wait(timeout=2):
                raise AssertionError("site branch did not start concurrently")
            return {"status": "ok", "url": "https://example.com/a",
                    "title": "招聘公告", "source_kind": "official_site",
                    "via": "page", "evidence_text": "薪资 8000 元",
                    "checked_pages": 1, "notes": "", "salary": "月薪8000元",
                    "work_cities": ["南京"], "job_titles": ["研发工程师"]}

        def fake_bing(q, n=6):
            site_started.set()
            if not ann_started.wait(timeout=2):
                raise AssertionError("announcement branch did not start")
            return []

        with mock.patch.object(portal, "MODEL_ON", {}), \
                mock.patch.object(portal, "brand_names", return_value=[]), \
                mock.patch.object(portal, "short_name", return_value="南京测试科技"), \
                mock.patch.object(portal, "bing", side_effect=fake_bing), \
                mock.patch.object(CB, "_collect_announcement", side_effect=fake_ann):
            name, rec = CB._collect_one("南京测试科技有限公司", ["FAIR-1"])
        self.assertEqual(name, "南京测试科技有限公司")
        self.assertEqual(rec["announcement"]["status"], "ok")
        self.assertEqual(rec["city"], "南京")
        self.assertEqual(rec["city_source"], "校招公告工作地")
        self.assertEqual(rec["status"], "partial")

    def test_announcement_exception_is_recorded_not_silent(self):
        with mock.patch.object(portal, "MODEL_ON", {}), \
                mock.patch.object(portal, "brand_names", return_value=[]), \
                mock.patch.object(portal, "short_name", return_value="南京测试科技"), \
                mock.patch.object(portal, "bing", return_value=[]), \
                mock.patch.object(CB, "_collect_announcement",
                                  side_effect=RuntimeError("boom")):
            _, rec = CB._collect_one("南京测试科技有限公司", [])
        self.assertEqual(rec["announcement"]["status"], "miss")
        self.assertIn("公告异常:boom", rec["announcement"]["notes"])

    def test_main_throttles_saves_and_flushes_at_end(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        names = os.path.join(td.name, "names.txt")
        out = os.path.join(td.name, "out.json")
        with open(names, "w", encoding="utf-8") as f:
            f.write("\n".join("测试企业%d" % i for i in range(12)))

        def fake_collect(name, fair_ids, include_announce=True):
            return name, {"name": name, "status": "miss",
                          "announcement": {"status": "miss"}}

        real_save = CB._save_out
        calls = []

        def counting_save(path, data):
            calls.append(len(data.get("records") or {}))
            real_save(path, data)

        argv = ["collect_background.py", "--names", names, "--out", out,
                "--workers", "4"]
        with mock.patch.object(portal, "MODEL_ON", {}), \
                mock.patch.object(CB, "_collect_one", side_effect=fake_collect), \
                mock.patch.object(CB, "_save_out", side_effect=counting_save), \
                mock.patch.object(sys, "argv", argv):
            code = CB.main()
        self.assertEqual(code, 0)
        saved = json.load(open(out, encoding="utf-8"))
        self.assertEqual(len(saved["records"]), 12)
        self.assertLess(len(calls), 12)
        self.assertEqual(calls[-1], 12)


if __name__ == "__main__":
    unittest.main()
