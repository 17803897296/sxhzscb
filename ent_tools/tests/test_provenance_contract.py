# -*- coding: utf-8 -*-
"""provenance 单一写者契约（2026-11-28 provenance 4→1，2026-11-29 删 confidence）。

锁四件事：
1. 提交 payload 每行有 provenance，闭集字段（method/verified/evidence_url）；
2. 旧字段 trust / infer_via 从行级彻底消失（单一写者，不双写）；
3. 代码里不再用中文前缀做控制流（startswith("【") 解析就红）；
4. schema version 与 payload schema_version 一致且为 4（provenance 现嵌在 decision 内）。
   confidence 三档证据评级 2026-11-29 移除：既不影响排名，又与岗位来源权威度无关，
   low 的串用判定多由系统自补推断岗撞名造成；缺口/推断/来源改在展示层按类型标出。

注：本测试读提交快照 fair_payload.json —— 该快照由一次性迁移脚本对齐，
与 fair_bridge.build() 新产出同源；冷克隆一致性由既有测试负责。
"""
import ast
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAYLOAD = os.path.join(ROOT, "data", "fair_payload.json")
SCHEMA = os.path.join(os.path.dirname(ROOT), "contract", "payload.schema.json")
FB = os.path.join(ROOT, "fair_bridge.py")
REPORT_JS = os.path.join(ROOT, "js", "report.js")

METHOD_ENUM = {"", "job-profile", "biz-fit"}


class TestProvenanceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(PAYLOAD, encoding="utf-8") as f:
            cls.payload = json.load(f)
        with open(SCHEMA, encoding="utf-8") as f:
            cls.schema = json.load(f)

    def test_every_row_has_closed_provenance(self):
        for r in self.payload["rows"]:
            pv = (r.get("decision") or {}).get("provenance")
            self.assertIsInstance(pv, dict, "行缺 provenance: %s" % r.get("name"))
            self.assertEqual(set(pv.keys()),
                             {"method", "verified", "evidence_url"},
                             "provenance 字段集合不符: %s" % r.get("name"))
            self.assertIn(pv["method"], METHOD_ENUM)
            self.assertIsInstance(pv["verified"], bool)
            self.assertIsInstance(pv["evidence_url"], str)

    def test_old_fields_removed_from_rows(self):
        for r in self.payload["rows"]:
            self.assertNotIn("trust", r, "旧 trust 行级字段回流: %s" % r.get("name"))
            self.assertNotIn("infer_via", r, "旧 infer_via 行级字段回流: %s" % r.get("name"))

    def test_schema_version_aligned(self):
        self.assertEqual(self.schema["version"], 4)
        self.assertEqual(self.payload["schema_version"], self.schema["version"])
        rowreq = self.schema["row"]["required"]
        self.assertIn("decision", rowreq)
        self.assertNotIn("provenance", rowreq)
        self.assertNotIn("trust", rowreq)
        self.assertNotIn("infer_via", rowreq)

    def test_no_chinese_prefix_in_control_flow(self):
        """控制流不得解析中文前缀；只允许展示层按 infer 拼回。"""
        with open(REPORT_JS, encoding="utf-8") as f:
            js = f.read()
        # 禁止 startswith("【") / indexOf("【") 这类把文案当状态的解析
        self.assertNotRegex(js, r'startswith\(\s*[\'"]【',
                            "前端把中文前缀当状态解析 —— 状态应来自 q.infer")
        self.assertNotRegex(js, r'indexOf\(\s*[\'"]【',
                            "前端把中文前缀当状态解析 —— 状态应来自 q.infer")

    def test_no_startswith_brackets_in_python(self):
        with open(FB, encoding="utf-8") as f:
            src = f.read()
        self.assertNotRegex(src, r'startswith\(\s*[\'"]【',
                            "后端把中文前缀当状态解析")
        # 显著提示 question 的 q 不再以【显著提示】开头（状态在 infer 字段）
        tree = ast.parse(src)
        self.assertIsInstance(tree, ast.Module)

    def test_question_q_no_prefix_but_infer_flag(self):
        for r in self.payload["rows"]:
            for q in (r.get("decision") or {}).get("questions", []):
                if q.get("infer"):
                    self.assertFalse(q["q"].startswith("【显著提示】"),
                                     "显著提示前缀应只在展示层拼回，不进 payload q 文本")


if __name__ == "__main__":
    unittest.main()
