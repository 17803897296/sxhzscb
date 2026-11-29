# -*- coding: utf-8 -*-
"""MatchDecision 单一写者契约（2026-11-28）。

锁五件事：
1. 每行有且只有一个 decision 对象，键集合闭集（13 键）；
2. 11 个决策散字段从行级和 schema 彻底消失（不双写、不回流）；
3. reasons[] 是带 kind 的决策日志：primary 恰好一条、kind 闭集、text 字符串；
4. 前端在唯一入口 hydrateDecision 展开运行时视图，且两个数据入口都调了；
5. 后端 assemble 不再产出平铺决策字段（源码级防回流）。

注：DOM 逐字节不变由 scratch/_dom_before_after.py 验证，不属于单元测试。
"""
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAYLOAD = os.path.join(ROOT, "data", "fair_payload.json")
SCHEMA = os.path.join(os.path.dirname(ROOT), "contract", "payload.schema.json")
FB = os.path.join(ROOT, "fair_bridge.py")
REPORT_JS = os.path.join(ROOT, "js", "report.js")

FLAT = ["state", "original_state", "matched_jobs", "original_matched_jobs",
        "dropped_jobs", "reason", "verify_question", "check_notes",
        "guard", "questions", "provenance"]
DEC_KEYS = {"state", "original_state", "matched_jobs", "original_matched_jobs",
            "rejected_jobs", "reasons", "questions", "provenance", "action",
            "masked_jobs", "ask_job_names", "display_jobs", "state_fix"}
REASON_KINDS = {"primary", "note", "guard"}
QUESTION_KINDS = {"", "作息", "薪资", "城市", "人数", "职责", "岗位", "行业",
                  "性质", "阶段", "证据", "verify"}


class TestMatchDecisionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PAYLOAD, encoding="utf-8") as f:
            cls.payload = json.load(f)
        with open(SCHEMA, encoding="utf-8") as f:
            cls.schema = json.load(f)

    def test_every_row_has_closed_decision(self):
        for r in self.payload["rows"]:
            d = r.get("decision")
            self.assertIsInstance(d, dict, "行缺 decision: %s" % r.get("name"))
            self.assertEqual(set(d.keys()), DEC_KEYS,
                             "decision 键集合不符: %s" % r.get("name"))
            self.assertIn(d["state"], {"hit", "inferred", "miss"})
            for k in ["matched_jobs", "original_matched_jobs", "rejected_jobs",
                      "questions", "masked_jobs", "ask_job_names", "display_jobs"]:
                self.assertIsInstance(d[k], list, "%s.%s 应为数组" % (r.get("name"), k))
            self.assertIsInstance(d["state_fix"], bool)

    def test_old_flat_fields_removed(self):
        for r in self.payload["rows"]:
            for k in FLAT:
                self.assertNotIn(k, r, "旧平铺字段 %s 回流: %s" % (k, r.get("name")))
        rowreq = self.schema["row"]["required"]
        for k in FLAT:
            self.assertNotIn(k, rowreq, "schema 里旧字段 %s 回流" % k)
        self.assertIn("decision", rowreq)

    def test_reasons_are_a_decision_log(self):
        for r in self.payload["rows"]:
            reasons = r["decision"]["reasons"]
            kinds = [x.get("kind") for x in reasons]
            self.assertEqual(kinds.count("primary"), 1,
                             "primary 必须恰好一条: %s" % r.get("name"))
            for x in reasons:
                self.assertIn(x.get("kind"), REASON_KINDS)
                self.assertIsInstance(x.get("text"), str)
            self.assertTrue(x["text"] for x in reasons if x["kind"] == "primary")

    def test_verify_is_a_question_not_a_reason(self):
        """2026-11-29：verify 从 reasons 挪进 questions（不占前 2 名额）。"""
        for r in self.payload["rows"]:
            qs = r["decision"]["questions"]
            kinds = [q.get("kind") for q in qs]
            self.assertEqual(kinds.count("verify"), 1,
                             "verify 问句应恰好一条且在 questions: %s" % r.get("name"))
            vq = next(q for q in qs if q.get("kind") == "verify")
            self.assertTrue(vq.get("q"), "verify 问句文本为空: %s" % r.get("name"))
            # 不占前 2 名额：非 verify 的条目仍最多 2 条
            self.assertLessEqual(len([q for q in qs if q.get("kind") != "verify"]), 2)
            for q in qs:
                self.assertIn(q.get("kind"), QUESTION_KINDS)

    def test_schema_version_is_four(self):
        self.assertEqual(self.schema["version"], 4)
        self.assertEqual(self.payload["schema_version"], 4)

    def test_hydration_called_at_both_entry_points(self):
        with open(REPORT_JS, encoding="utf-8") as f:
            js = f.read()
        self.assertIn("function hydrateDecision", js)
        self.assertIn("hydrateDecision(D.rows);", js, "初始 payload 入口未展开")
        self.assertIn("D.rows=hydrateDecision(p.rows);", js, "服务端刷新入口未展开")
        # 展开后下游照旧读平铺字段：一个函数承担，不允许各处手写展开
        self.assertEqual(js.count("hydrateDecision("), 3,
                         "hydration 入口数异常（定义 + 两个调用）")

    def test_backend_does_not_emit_flat_fields(self):
        with open(FB, encoding="utf-8") as f:
            src = f.read()
        for frag in ['"state": prep.state_final, "priority"',
                     '"check_notes": prep.notes_final, "guard": guard',
                     '"gaps": ev["gaps"], "questions": prep.qs[:2]']:
            self.assertNotIn(frag, src, "后端又写回平铺字段: %s" % frag)
        self.assertIn('"decision": decision,', src)


if __name__ == "__main__":
    unittest.main()
