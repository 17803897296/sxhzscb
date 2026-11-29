# -*- coding: utf-8 -*-
"""question.kind 单一写者契约（2026-11-28 provenance 4→1 实验第一步）。

背景：过去 question 没有 kind 字段，前端 report.js 写了个 _qKind() 函数
拿 q 文本反查 gaps[].question 来猜属于哪类（作息/薪资/城市），
才能做「补充信息已覆盖 → 不再现场问」的减法。这是模型缺字段留下的补丁。

本测试锁三件事：
1. _questions() 给每条 gap 类 question 落上 g["kind"]（单一写者）；
2. 显著提示类 question 的 kind 为空（它不对应任何 gap，不参与减法）；
3. 前端 report.js 不再有 _qKind 反查，且减法直接读 q.kind —— 防回流。

注：本测试直接调 _questions()，不读 data/fair_payload.json 提交快照，
避免旧快照（未带 kind）造成误红；快照同步由 cold_clone 测试负责。
"""
import os
import unittest

import fair_bridge as F

HERE = os.path.dirname(os.path.abspath(__file__))
REPORT_JS = os.path.join(os.path.dirname(HERE), "js", "report.js")

W = {"industry": 30, "scale": 20, "city": 25, "company_type": 15}


def _gap(kind, q, conf=0.5, why="测试"):
    return {"kind": kind, "question": q, "confidence": conf, "why": why}


class TestQuestionKind(unittest.TestCase):

    def test_gap_questions_carry_kind(self):
        gaps = [_gap("作息", "加班多吗？", 0.8),
                _gap("薪资", "薪资范围？", 0.2),
                _gap("城市", "工作城市？", 0.5)]
        qs = F._questions(gaps, W, "hit", "yes", "", "")
        gap_qs = [q for q in qs if not q.get("infer")]
        self.assertEqual(len(gap_qs), 3)
        # _questions 按 priority 重排，不能按下标对齐，按 q 文本索引
        by_text = {g["question"]: g["kind"] for g in gaps}
        for q in gap_qs:
            self.assertIn("kind", q, "question 缺 kind 字段: %r" % q)
            self.assertEqual(q["kind"], by_text[q["q"]],
                             "question.kind 与 gap.kind 不一致: %r" % q)

    def test_infer_question_has_empty_kind(self):
        qs = F._questions([], W, "inferred", "yes", "按行业推断", "是否招X？")
        self.assertEqual(len(qs), 1)
        self.assertTrue(qs[0]["infer"])
        self.assertEqual(qs[0].get("kind", ""), "",
                         "显著提示不应带 gap kind（它不参与减法覆盖）")

    def test_kind_is_gap_field_not_q_text_match(self):
        """两条 gap 问题文本相同但 kind 不同 —— 新写法必须按字段区分，不靠文本反查。"""
        gaps = [_gap("作息", "情况怎样？", 0.9),
                _gap("薪资", "情况怎样？", 0.1)]
        qs = [q for q in F._questions(gaps, W, "hit", "yes", "", "")
              if not q.get("infer")]
        self.assertEqual([q["kind"] for q in qs], ["薪资", "作息"],
                         "同文本不同 kind 必须各自独立，不能靠 q 文本反查混淆")

    def test_frontend_has_no_qkind_reverse_lookup(self):
        with open(REPORT_JS, encoding="utf-8") as f:
            js = f.read()
        self.assertNotIn("_qKind", js,
                         "前端 _qKind 反查函数回流 —— question 已带 kind，不许再猜")
        self.assertIn("q.kind", js,
                      "前端减法应直接读 q.kind")


if __name__ == "__main__":
    unittest.main()
