# -*- coding: utf-8 -*-
"""画像文档异常类型的兼容回归（2026-12-18）。

线上现象：学生端「暂时没拿到匹配结果 · 原因：AttributeError: 'str' object has
no attribute 'get'」。历史/异常画像文档里 identity / answers / resume / values
等字段可能是字符串（或重复 JSON 编码），链路中的 .get 直接崩。本测试钉住：

- normalize_profile_doc 把异常子字段降级/恢复成正确类型；
- 画像读取入口 auth_srv.get_profile 与保存入口 save_profile 落库/读出的文档
  都是归一后的结构（不修改匹配核心文件的指纹，不引发全站缓存失效）；
- cache_guard.profile_fp 对任何形态的文档都不抛错，且与归一后一致；
- 正常画像的指纹与解析结果不变。
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "ent_tools"))

import auth_srv  # noqa: E402
import cache_guard  # noqa: E402
import fair_bridge  # noqa: E402
import hard_filter  # noqa: E402


GOOD_DOC = {
    "fair_id": "FAIR-64U75QJ9",
    "identity": {"major": "化学", "degree": "本科", "grade": "2027届"},
    "answers": {
        "intended_jobs": ["质检", "化验"],
        "tri_weights": {"city": 30, "home": 20, "industry": 50},
        "values": {"city": 50, "home": 30},
        "city_rank": {"新一线": 2},
        "internships": [{"company": "某化工", "post": "质检员"}],
        "region": "南京",
        "hard_filter": "",
        "accept_no_major": False,
    },
    "fair": {"home_city": "济南", "target_stage": "校招"},
    "resume": {"uploaded": False, "extraction": {}},
    "profile": {"values": {}},
}

BAD_DOCS = {
    "identity=字符串": {"fair_id": "FAIR-X", "identity": "化学 本科",
                        "answers": {"intended_jobs": ["质检"]}},
    "answers=字符串": {"fair_id": "FAIR-X", "identity": {"major": "化学"},
                       "answers": "{\"intended_jobs\": [\"质检\"]}"},
    "resume=字符串": {"fair_id": "FAIR-X", "identity": {"major": "化学"},
                      "answers": {"intended_jobs": ["质检"]}, "resume": "简历全文"},
    "values=字符串": {"fair_id": "FAIR-X", "identity": {"major": "化学"},
                      "answers": {"intended_jobs": ["质检"], "values": "x"}},
    "experiences=字符串数组": {
        "fair_id": "FAIR-X", "identity": {"major": "化学"},
        "answers": {"intended_jobs": ["质检"]},
        "resume": {"uploaded": True, "extraction": {
            "experiences": ["某化工 质检实习", "竞赛：数学建模"]}}},
    "experiences=字符串": {
        "fair_id": "FAIR-X", "identity": {"major": "化学"},
        "answers": {"intended_jobs": ["质检"]},
        "resume": {"uploaded": True, "extraction": {"experiences": "一段实习"}}},
}


class NormalizeProfileDocTest(unittest.TestCase):
    def test_good_doc_kept(self):
        n = cache_guard.normalize_profile_doc(GOOD_DOC)
        self.assertEqual(n["identity"]["major"], "化学")
        self.assertEqual(n["answers"]["intended_jobs"], ["质检", "化验"])
        self.assertEqual(n["answers"]["values"], {"city": 50, "home": 30})
        self.assertEqual(n["fair"]["home_city"], "济南")
        self.assertIsInstance(n["resume"], dict)

    def test_identity_and_answers_strings_downgrade(self):
        bad = {"fair_id": "FAIR-X", "identity": "化学 本科",
               "answers": "不是 JSON", "resume": "简历全文", "fair": "x"}
        n = cache_guard.normalize_profile_doc(bad)
        self.assertEqual(n["identity"], {})
        self.assertEqual(n["answers"]["intended_jobs"], [])
        self.assertEqual(n["resume"]["extraction"], {})
        self.assertEqual(n["fair"], {})

    def test_json_string_answers_recovered(self):
        bad = {"fair_id": "FAIR-X", "identity": '{"major": "化学"}',
               "answers": '{"intended_jobs": ["质检"], "values": {"city": 40}}'}
        n = cache_guard.normalize_profile_doc(bad)
        self.assertEqual(n["identity"]["major"], "化学")
        self.assertEqual(n["answers"]["intended_jobs"], ["质检"])
        self.assertEqual(n["answers"]["values"], {"city": 40})

    def test_plain_string_intended_jobs_split(self):
        bad = {"fair_id": "FAIR-X",
               "answers": {"intended_jobs": "质检、化验，分析"}}
        n = cache_guard.normalize_profile_doc(bad)
        self.assertEqual(n["answers"]["intended_jobs"], ["质检", "化验", "分析"])

    def test_values_string_downgrade(self):
        bad = {"fair_id": "FAIR-X",
               "answers": {"intended_jobs": ["质检"], "values": "不是字典",
                           "tri_weights": "x", "city_rank": "y"}}
        n = cache_guard.normalize_profile_doc(bad)
        self.assertEqual(n["answers"]["values"], {})
        self.assertEqual(n["answers"]["tri_weights"], {})
        self.assertEqual(n["answers"]["city_rank"], {})

    def test_experiences_string_list_normalized(self):
        raw = {"fair_id": "FAIR-X", "identity": {"major": "化学"},
               "answers": {"intended_jobs": ["质检"]},
               "resume": {"uploaded": True, "extraction": {
                   "experiences": ["某化工 质检实习", "竞赛：数学建模"]}}}
        n = cache_guard.normalize_profile_doc(raw)
        exps = n["resume"]["extraction"]["experiences"]
        self.assertEqual(exps, [{"text": "某化工 质检实习"},
                                {"text": "竞赛：数学建模"}])
        # 归一后走真实匹配链路不再抛 str.get
        prof = fair_bridge.profile_from(n)
        self.assertEqual(prof["experiences"], ["某化工 质检实习", "竞赛：数学建模"])

    def test_experiences_single_string_normalized(self):
        raw = {"fair_id": "FAIR-X",
               "resume": {"extraction": {"experiences": "一段实习"}}}
        n = cache_guard.normalize_profile_doc(raw)
        self.assertEqual(n["resume"]["extraction"]["experiences"],
                         [{"text": "一段实习"}])
        self.assertIsInstance(fair_bridge.profile_from(n), dict)

    def test_does_not_mutate_input(self):
        raw = {"fair_id": "FAIR-X", "identity": "化学", "answers": "x"}
        cache_guard.normalize_profile_doc(raw)
        self.assertEqual(raw["identity"], "化学")
        self.assertEqual(raw["answers"], "x")


class AuthProfileBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = self.tmp.name
        auth_srv.init(db=self.db)

    def tearDown(self):
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(self.db + suffix)
            except OSError:
                pass

    def test_get_profile_normalizes_abnormal_doc(self):
        raw = {"fair_id": "FAIR-64U75QJ9", "identity": "化学 本科",
               "answers": "{\"intended_jobs\": [\"质检\"], \"values\": \"x\"}",
               "resume": "简历全文"}
        con = sqlite3.connect(self.db)
        try:
            con.execute(
                "INSERT INTO user_profiles(user_id,event_id,updated_at,persona,"
                "completeness,document_json) VALUES(?,?,?,?,?,?)",
                ("u_bad", "FAIR-64U75QJ9", "2026-12-18 23:00:00", "", 0,
                 json.dumps(raw, ensure_ascii=False)))
            con.commit()
        finally:
            con.close()
        prof = auth_srv.get_profile("u_bad", "FAIR-64U75QJ9", db=self.db)
        self.assertIsNotNone(prof)
        doc = prof["document"]
        self.assertEqual(doc["identity"], {})
        self.assertEqual(doc["answers"]["intended_jobs"], ["质检"])
        self.assertEqual(doc["answers"]["values"], {})
        self.assertEqual(doc["resume"]["extraction"], {})
        # 下游匹配核心拿归一后的 doc 不再抛 AttributeError
        self.assertEqual(len(cache_guard.profile_fp(doc)), 16)
        self.assertIsInstance(fair_bridge.profile_from(doc), dict)
        self.assertIsInstance(fair_bridge.weights_from(doc), dict)
        self.assertIsInstance(hard_filter.build_conditions(doc, []), dict)

    def test_save_profile_normalizes_before_store(self):
        auth_srv.save_profile(
            "u_save", "FAIR-64U75QJ9",
            {"fair_id": "FAIR-64U75QJ9", "identity": "化学 本科",
             "answers": {"intended_jobs": "质检、化验"},
             "resume": "简历全文"},
            persona="", completeness=0, db=self.db)
        con = sqlite3.connect(self.db)
        try:
            row = con.execute(
                "SELECT document_json FROM user_profiles WHERE user_id=?",
                ("u_save",)).fetchone()
        finally:
            con.close()
        doc = json.loads(row[0])
        self.assertEqual(doc["identity"], {})
        self.assertEqual(doc["answers"]["intended_jobs"], ["质检", "化验"])
        self.assertEqual(doc["resume"]["extraction"], {})


class ProfileFpSafetyTest(unittest.TestCase):
    def test_all_bad_docs_safe_downstream(self):
        for name, doc in BAD_DOCS.items():
            with self.subTest(name):
                n = cache_guard.normalize_profile_doc(doc)
                self.assertEqual(len(cache_guard.profile_fp(doc)), 16)
                prof = fair_bridge.profile_from(n)
                self.assertIsInstance(prof, dict)
                self.assertIsInstance(fair_bridge.weights_from(n), dict)
                self.assertIsInstance(hard_filter.build_conditions(n, []), dict)

    def test_profile_fp_no_crash_and_stable(self):
        for name, doc in BAD_DOCS.items():
            with self.subTest(name):
                fp1 = cache_guard.profile_fp(doc)
                fp2 = cache_guard.profile_fp(cache_guard.normalize_profile_doc(doc))
                self.assertEqual(len(fp1), 16)
                self.assertEqual(fp1, fp2)

    def test_profile_fp_accepts_non_dict(self):
        self.assertEqual(len(cache_guard.profile_fp("乱写")), 16)
        self.assertEqual(len(cache_guard.profile_fp(None)), 16)

    def test_good_doc_fp_unchanged_formula(self):
        # 正常画像的指纹仍只由 专业+意向岗位 决定，保证存量 llm_match 缓存不整体失效
        a = dict(GOOD_DOC)
        b = dict(GOOD_DOC, fair={"home_city": "上海"})
        self.assertEqual(cache_guard.profile_fp(a), cache_guard.profile_fp(b))
        c = dict(GOOD_DOC, answers=dict(GOOD_DOC["answers"],
                                        intended_jobs=["质检"]))
        self.assertNotEqual(cache_guard.profile_fp(a), cache_guard.profile_fp(c))


if __name__ == "__main__":
    unittest.main()
