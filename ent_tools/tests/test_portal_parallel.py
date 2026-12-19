# -*- coding: utf-8 -*-
"""企业搜索并行大模型流程接入测试（假依赖，不联网、不读 .env、不写活库）。"""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import job_store  # noqa: E402
import portal  # noqa: E402
import portal_parallel as PP  # noqa: E402


class MemoryStore(job_store.JobStore):
    def __init__(self):
        self.data = {}
        self.saves = 0

    def lookup(self, company):
        return self.data.get(company)

    def save(self, company, item):
        self.saves += 1
        self.data[company] = item


REC = {
    "name": "南京星河科技有限公司",
    "city": "南京", "nature": "国企", "industry": "制造",
    "biz_scope": "工业机器人及智能装备的研发、制造与销售",
    "jobs": [{"title": "软件工程师", "requirements": "职责：未知；工作地点：南京",
              "headcount": "未知", "urgency": "未知", "group": "未知",
              "salary": "未知", "source_url": "https://example.com/jobs"}],
    "jobSource": "校招公告", "jobEvidence": "2026届校园招聘启动",
    "source": "https://example.com/jobs", "date": "2026-12-18",
    "mode": "model", "status": "ok",
}


class RecordMapTests(unittest.TestCase):
    def test_record_maps_to_lookup_item(self):
        item = PP.record_to_item(REC, model_name="deepseek-chat")
        self.assertEqual(item["name"], REC["name"])
        self.assertEqual(item["city"], "南京")
        self.assertEqual(item["nature"], "国企")
        self.assertEqual(item["biz_scope"], REC["biz_scope"])
        self.assertEqual(len(item["jobs"]), 1)
        self.assertEqual(item["jobs"][0]["title"], "软件工程师")
        self.assertEqual(item["jobs"][0]["source_url"], "https://example.com/jobs")
        self.assertEqual(item["jobSource"], "校招公告")
        self.assertIn("大模型并行抽取", item["note"])
        self.assertTrue(item["id"].startswith("web-"))

    def test_rule_and_no_pages_notes(self):
        rule = dict(REC, mode="rule", status="incomplete")
        self.assertIn("规则", PP.record_to_item(rule)["note"])
        empty = dict(REC, mode="rule", status="no_pages", jobs=[], city="未知",
                     nature="未知", industry="未知", biz_scope="未知")
        item = PP.record_to_item(empty)
        self.assertIn("未抓到", item["note"])
        self.assertEqual(item["jobs"], [])
        self.assertNotIn("biz_scope", item)


class LookupIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._cache = dict(portal.CACHE)
        self._lib = dict(portal.LIB)
        self._model = dict(portal.MODEL_ON)
        portal.CACHE.clear()
        portal.LIB.clear()
        portal.MODEL_ON.clear()
        self.store = MemoryStore()
        job_store.set_store(self.store)

    def tearDown(self):
        job_store.set_store(job_store.NullJobStore())
        portal.CACHE.clear()
        portal.CACHE.update(self._cache)
        portal.LIB.clear()
        portal.LIB.update(self._lib)
        portal.MODEL_ON.clear()
        portal.MODEL_ON.update(self._model)

    def _run(self, payload, parallel_return, build_return):
        portal.MODEL_ON.update({"key": "k", "base": "http://x", "model": "m"})
        with mock.patch.object(portal, "load_offline_companies", lambda *a, **k: 0), \
                mock.patch.object(portal, "save_cache", lambda: None), \
                mock.patch.object(PP, "parallel_lookup", return_value=parallel_return) as pl, \
                mock.patch.object(portal, "build", return_value=build_return) as bd:
            out = portal.api_lookup(payload)
        return out, pl, bd

    def test_parallel_path_used_and_missing_name_falls_back(self):
        a = "南京星河科技有限公司"
        b = "苏州云帆制造有限公司"
        par = {a: dict(PP.record_to_item(REC, "m"))}
        leg = {"id": "web-y", "name": b, "nature": "民企", "city": "苏州",
               "industry": "制造", "jobs": [{"title": "工艺工程师"}],
               "jobSource": "校招公告", "jobEvidence": "招聘", "source": "https://e.com",
               "date": "2026-12-18", "note": "规则抽取，未用大模型"}
        out, pl, bd = self._run({"names": [a, b], "persist": True}, par, leg)
        self.assertEqual(pl.call_count, 1)
        self.assertEqual(sorted(pl.call_args[0][0]), sorted([a, b]))
        self.assertEqual(bd.call_count, 1)
        self.assertEqual(bd.call_args[0][0], b)
        self.assertEqual(self.store.saves, 2)
        self.assertEqual({c["name"] for c in out["companies"]}, {a, b})

    def test_persist_false_does_not_save(self):
        a = "南京星河科技有限公司"
        par = {a: dict(PP.record_to_item(REC, "m"))}
        out, pl, bd = self._run({"names": [a], "persist": False}, par, None)
        self.assertEqual(pl.call_args.kwargs.get("persist"), False)
        self.assertEqual(bd.call_count, 0)
        self.assertEqual(self.store.saves, 0)
        self.assertEqual(len(out["companies"]), 1)

    def test_parallel_exception_falls_back_to_legacy(self):
        a = "南京星河科技有限公司"
        portal.MODEL_ON.update({"key": "k", "base": "http://x", "model": "m"})
        leg = {"id": "web-a", "name": a, "nature": "未知", "city": "南京",
               "industry": "未知", "jobs": [], "jobSource": "未知",
               "jobEvidence": "未知", "source": "未知", "date": "未知",
               "note": "没抓到页面"}
        with mock.patch.object(portal, "load_offline_companies", lambda *a, **k: 0), \
                mock.patch.object(portal, "save_cache", lambda: None), \
                mock.patch.object(PP, "parallel_lookup", side_effect=RuntimeError("boom")) as pl, \
                mock.patch.object(portal, "build", return_value=leg) as bd:
            out = portal.api_lookup({"names": [a], "persist": False})
        self.assertEqual(pl.call_count, 1)
        self.assertEqual(bd.call_count, 1)
        self.assertEqual(out["missed"][0]["name"], a)

    def test_no_model_keeps_legacy_path(self):
        a = "南京星河科技有限公司"
        leg = {"id": "web-a", "name": a, "nature": "未知", "city": "南京",
               "industry": "未知", "jobs": [], "jobSource": "未知",
               "jobEvidence": "未知", "source": "未知", "date": "未知",
               "note": "没抓到页面"}
        with mock.patch.object(portal, "load_offline_companies", lambda *a, **k: 0), \
                mock.patch.object(portal, "save_cache", lambda: None), \
                mock.patch.object(PP, "parallel_lookup") as pl, \
                mock.patch.object(portal, "build", return_value=leg) as bd:
            portal.api_lookup({"names": [a], "persist": False})
        self.assertEqual(pl.call_count, 0)
        self.assertEqual(bd.call_count, 1)


class ParallelRunnerBridgeTests(unittest.TestCase):
    def test_parallel_lookup_offline_fake_deps(self):
        name = "南京星河科技有限公司"
        page = (
            "南京星河科技有限公司 2026届校园招聘启动，工作地点：南京。"
            "岗位名称：软件工程师 学历：本科 专业：计算机 薪资：15-20万/年；"
            "岗位名称：算法工程师 学历：硕士 专业：计算机 薪资：25-30万/年。"
            "公司坚持创新驱动发展，提供五险一金与人才公寓。"
        )
        url = "https://www.example.com/nj-xinghe/jobs"

        def search(q, keys):
            return [{"url": url, "title": name + " 2026届校园招聘", "engine": "fake"}]

        deps = {
            "search": search,
            "fetch": lambda u: page,
            "render": lambda u: page,
            "llm": lambda n, p: {},
            "classify": lambda *a, **k: ("unknown", "none", ""),
        }
        old_model = dict(portal.MODEL_ON)
        portal.MODEL_ON.clear()
        try:
            out = PP.parallel_lookup([name], use_model=False, persist=False,
                                     deps=deps, workers=1, query_workers=1,
                                     fetch_workers=2, render_workers=1, llm_workers=1)
        finally:
            portal.MODEL_ON.clear()
            portal.MODEL_ON.update(old_model)
        self.assertIn(name, out)
        item = out[name]
        self.assertEqual(item["name"], name)
        self.assertIsInstance(item["jobs"], list)
        for j in item["jobs"]:
            self.assertEqual(j.get("source_url"), url)
        for k in ("id", "name", "nature", "city", "industry", "jobs", "jobSource",
                  "jobEvidence", "source", "date", "note"):
            self.assertIn(k, item)


if __name__ == "__main__":
    unittest.main()
