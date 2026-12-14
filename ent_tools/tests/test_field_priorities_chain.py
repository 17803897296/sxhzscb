# -*- coding: utf-8 -*-
"""现场关注项（薪酬 / 作息）的三段链路（2026-12-13）。

2026-12-13 修复的断链：报告页把关注项写进 localStorage，采集端提交画像时
`shim._buildDocument` 却没把 `answers.field_priorities` 带出去，服务端 payload
重建后偏好丢失，问句顺序退回默认。这里锁三段：

1. 采集文档 → 服务端 profile：只保留 salary / schedule；
2. shim.js 确实把 answers 里的关注项写进文档；
3. report.js 把 D 暴露给采集端，采集端按 window.D.active_fair_id 读同一作用域。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import fair_bridge as F  # noqa: E402


def _read_js(name):
    path = os.path.join(ROOT, "js", name)
    with open(path, "rb") as f:
        return f.read().decode("utf-8")


class FieldPrioritiesChain(unittest.TestCase):
    def test_profile_from_keeps_only_salary_and_schedule(self):
        doc = {"fair_id": "FAIR-TEST-FP",
               "identity": {}, "fair": {}, "profile": {},
               "answers": {"intended_jobs": ["数据分析师"],
                           "field_priorities": ["salary", "bogus", "schedule"]}}
        prof = F.profile_from(doc)
        self.assertEqual(prof["field_priorities"], ["salary", "schedule"])

    def test_shim_document_carries_answers_field_priorities(self):
        src = _read_js("shim.js")
        self.assertIn("field_priorities: Array.isArray(a.field_priorities)", src)
        self.assertIn("a.field_priorities.filter(k => k === \"salary\"", src)
        self.assertIn("k === \"schedule\"", src)

    def test_report_and_collector_share_active_fair_id(self):
        report = _read_js("report.js")
        fair = _read_js("fair.js")
        self.assertIn("window.D = D", report)
        self.assertIn("window.D.active_fair_id", fair)
        # 报告页按本地画像 fair_id 存；采集端也必须优先读同一作用域。
        self.assertIn("localStorage.getItem('fair_profile')", fair)


if __name__ == "__main__":
    unittest.main()
