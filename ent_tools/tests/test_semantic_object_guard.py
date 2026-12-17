# -*- coding: utf-8 -*-
"""语义规则回归：共享动作核「测试」对象不同、业务「开发」冒充研发。

两条根因：
  1. 软件测试 × 分析测试岗：两边都被 DIR_NEUTRAL/族表归到测试，`b in a` 判成
     「岗位更细」直接放行；实际测试对象一个是代码、一个是化学分析。
  2. 国际市场开发 / 采购开发 / 客户开发 × 研发工程师：泛研发分支里只要岗位名
     带「开发」就豁免 NON_RD_FAMILIES，随后无方向兜底 ok；业务开发不是研发。
"""
import unittest

import intent_semantics as S


class TestObjectGuard(unittest.TestCase):
    def test_software_test_not_hit_by_lab_analysis_intent(self):
        self.assertEqual(S.pair_verdict("软件测试", "分析测试岗"), "no")
        self.assertEqual(S.pair_verdict("软件测试工程师", "分析测试岗"), "no")
        self.assertEqual(S.pair_verdict("硬件测试工程师", "分析测试岗"), "no")
        self.assertEqual(S.pair_verdict("分析测试岗", "软件测试"), "no")
        self.assertEqual(S.pair_verdict("软件测试", "硬件测试工程师"), "no")

    def test_same_or_generic_test_intents_still_match(self):
        self.assertEqual(S.pair_verdict("化学测试", "分析测试岗"), "ok")
        self.assertEqual(S.pair_verdict("化学分析工程师", "分析测试岗"), "ok")
        self.assertEqual(S.pair_verdict("测试工程师", "分析测试岗"), "ok")
        self.assertEqual(S.pair_verdict("器件测试", "测试工程师"), "ok")
        self.assertEqual(S.pair_verdict("软件测试", "测试工程师"), "ok")
        self.assertEqual(S.pair_verdict("软件测试", "软件测试工程师"), "ok")
        self.assertEqual(S.pair_verdict("自动化测试工程师", "软件测试"), "ok")

    def test_genuine_rd_development_kept(self):
        for title in ("产品开发工程师", "技术开发工程师", "材料开发工程师",
                      "工艺开发工程师"):
            with self.subTest(title=title):
                self.assertEqual(S.pair_verdict(title, "研发工程师"), "ok")
                self.assertTrue(S._share_core("研发工程师", title))
        self.assertEqual(S.pair_verdict("软件开发工程师", "研发工程师"), "ask")


class TestBizDevGuard(unittest.TestCase):
    BIZ_DEV = ("国际市场开发", "采购开发管培生", "市场开发", "客户开发",
               "业务开发", "渠道开发", "供应商开发专员")

    def test_biz_dev_not_rd(self):
        for title in self.BIZ_DEV:
            with self.subTest(title=title):
                self.assertEqual(S.pair_verdict(title, "研发工程师"), "no")
                self.assertFalse(S._share_core("研发工程师", title))
                self.assertEqual(S.pair_verdict(title, "开发工程师"), "no")

    def test_align_and_dir_filter_drop_biz_dev(self):
        kept, dropped, _, _ = S.align_jobs_detail(
            ["研发工程师"], ["国际市场开发", "采购开发管培生", "产品开发工程师"],
            biz="制造业")
        self.assertEqual(kept, [("产品开发工程师", "研发工程师")])
        self.assertEqual(set(dropped), {"国际市场开发", "采购开发管培生"})
        kept2, dropped2, _, _ = S.align_jobs_detail(
            ["分析测试岗"], ["软件测试", "化学测试"], biz="化学检测")
        self.assertEqual(kept2, [("化学测试", "分析测试岗")])
        self.assertEqual(dropped2, ["软件测试"])
        self.assertEqual(
            S._dir_filter("分析测试岗",
                          ["软件测试", "化学测试", "测试工程师"], {}),
            ["化学测试", "测试工程师"])
        self.assertEqual(
            S._dir_filter("研发工程师",
                          ["国际市场开发", "采购开发管培生", "产品开发工程师"], {}),
            ["产品开发工程师"])


if __name__ == "__main__":
    unittest.main()
