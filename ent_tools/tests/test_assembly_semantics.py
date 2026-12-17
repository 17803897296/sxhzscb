# -*- coding: utf-8 -*-
"""装配调试类技术员不得凭通用后缀「技术」命中无关专业意向。

根因是两层叠加：
  1. `_share_core` 把「装配调试技术员」与「实验室技术员」共有的「技术」
     当成方向核（与 DIR_NEUTRAL 的口径矛盾）；
  2. 族表认不出「装配调试技术员」时，`pair_verdict` 兜底默认返回 ok。
这里钉住通用规则，不针对任何企业 / 场次 / 单岗位写特判。
"""
import unittest

import intent_semantics as S
import job_family as F


class AssemblyTechnicianNotChemHit(unittest.TestCase):
    CHEM_INTENTS = (
        "工艺工程师", "实验室技术员", "研发工程师", "合成研究员",
        "分析测试岗", "化验/质检岗", "化学分析工程师", "化工工艺工程师",
    )

    def test_align_drops_assembly_for_chem_intents(self):
        for intent in self.CHEM_INTENTS:
            with self.subTest(intent=intent):
                kept, dropped, _, _ = S.align_jobs_detail(
                    [intent], ["装配调试技术员"],
                    biz="生物技术 体外诊断试剂 医药与医疗器械")
                self.assertEqual(kept, [])
                self.assertIn("装配调试技术员", dropped)

    def test_generic_technician_suffix_is_not_shared_core(self):
        for intent in ("实验室技术员", "化学分析技术员", "质检技术员",
                       "化验技术员", "研发技术员", "化学技术员"):
            with self.subTest(intent=intent):
                self.assertFalse(
                    S._share_core(intent, "装配调试技术员"))
        self.assertFalse(S._share_core("化学技术员", "机械技术员"))

    def test_exact_same_title_still_passes_share_core(self):
        # 去掉通用 2-gram 后不能把同名岗一并挡掉。
        self.assertTrue(S._share_core("技术员", "技术员"))
        self.assertTrue(S._share_core("装配调试技术员", "装配调试技术员"))

    def test_assembly_family_and_pair_verdict_do_not_default_to_ok(self):
        self.assertEqual(F.family_of("装配调试技术员"), "mech")
        self.assertEqual(S.pair_verdict("装配调试技术员", "化学分析工程师"), "no")
        self.assertEqual(S.pair_verdict("装配调试技术员", "化工工艺工程师"), "no")
        self.assertEqual(S.pair_verdict("装配调试技术员", "合成研究员"), "no")
        self.assertEqual(S.pair_verdict("装配调试技术员", "分析测试岗"), "no")
        self.assertEqual(S.pair_verdict("装配调试技术员", "化验/质检岗"), "no")
        # 未能归族的实验室技术员不制造硬命中，转现场问一句。
        self.assertEqual(S.pair_verdict("装配调试技术员", "实验室技术员"), "ask")

    def test_same_family_true_matches_preserved(self):
        # 同职能族仍可命中：结构工程师 × 机械设计工程师。
        self.assertEqual(S.pair_verdict("结构工程师", "机械设计工程师"), "ok")
        self.assertIn(("装配调试技术员", "装配技术员"),
                      S.align_jobs_detail(["装配技术员"], ["装配调试技术员"])[0])
        self.assertIn(("装配调试技术员", "调试技术员"),
                      S.align_jobs_detail(["调试技术员"], ["装配调试技术员"])[0])
        self.assertIn(("设备调试技术员", "设备工程师"),
                      S.align_jobs_detail(["设备工程师"], ["设备调试技术员"])[0])


if __name__ == "__main__":
    unittest.main()
