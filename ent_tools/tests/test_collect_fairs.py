# -*- coding: utf-8 -*-
"""91job 场次采集与导入辅助（离线、不联网、不碰活库）。"""
import importlib.util
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import collect_fairs as F


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_import_module():
    path = os.path.join(ROOT, "reference", "import_real_fairs.py")
    spec = importlib.util.spec_from_file_location("import_real_fairs_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CleanAndMergeTests(unittest.TestCase):
    def test_clean_row_whitelists_and_drops_contacts(self):
        row = F._clean_row({
            "dwmc": " 南京甲科技有限公司 ", "zwh": "A01", "zprs": 3, "zws": "5",
            "zwxx": "研发工程师,分析员", "lxdh": "13800000000", "zplxr": "王老师",
        })
        self.assertEqual(set(row), set(F.ROW_FIELDS))
        self.assertEqual(row["name"], "南京甲科技有限公司")
        self.assertEqual(row["headcount"], "3")
        self.assertEqual(row["zws"], "5")
        self.assertNotIn("13800000000", json.dumps(row, ensure_ascii=False))
        self.assertIsNone(F._clean_row({"dwmc": "  ", "lxdh": "138"}))

    def test_merge_rows_dedupes_and_counts(self):
        pages = [
            {"records": [{"dwmc": "甲", "zwh": "1"}, {"dwmc": "乙", "zwh": "2"}]},
            {"records": [{"dwmc": "甲", "zwh": "1"}, {"dwmc": "丙", "zwh": "3"}]},
        ]
        rows, dup = F._merge_rows(pages)
        self.assertEqual([r["name"] for r in rows], ["甲", "乙", "丙"])
        self.assertEqual(dup, 1)

    def test_pick_candidates_filters_school_online_type_and_date(self):
        args = SimpleNamespace(include_online=False, since="2026-09-01",
                               until="2026-10-31")
        base = {"zphid": "1", "zphmc": "2027届秋季双选会",
                "jbzd": "南京工业大学", "jbcd": "南京", "zphlbdm": "1",
                "jbkssj": "2026-09-16 09:00:00"}
        records = [
            base,
            dict(base, zphid="2", zphmc="网络双选会"),
            dict(base, zphid="3", zphlbdm="2"),
            dict(base, zphid="4", zphmc="某公司宣讲会"),
            dict(base, zphid="5", jbzd="河海大学"),
            dict(base, zphid="6", jbkssj="2026-11-20 09:00:00"),
        ]
        picked = F._pick_candidates(records, "南京工业大学", args)
        self.assertEqual([r["zphid"] for r in picked], ["1"])

    def test_legacy_slug_and_fair_id_stay_stable(self):
        self.assertEqual(F._slug("南京理工大学", "2026-10-10 09:00:00",
                                 "1000000000080911"), "njust_1010")
        self.assertEqual(F._fair_id_of("1000000000081137", "南京航空航天大学",
                                       "2026-10-16 09:00:00"), "FAIR-20261016")
        self.assertEqual(F._slug("南京工业大学", "2026-09-16 09:00:00", "763"),
                         "njtech_0916")
        self.assertEqual(F._fair_id_of("763", "南京工业大学", "2026-09-16"),
                         "FAIR-20260916-NJTECH")


class CollectConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.detail = {
            "zphid": "1000000000080763", "zphmc": "南京工业大学2027届双选会",
            "jbkssj": "2026-09-16 09:00:00", "jbjssj": "2026-09-16 12:00:00",
            "jbcd": "南京工业大学江浦校区", "xxdm": "10291",
        }

    def test_collect_fetches_pages_and_reports_failed_detail(self):
        def fake_detail(zid):
            if zid == "bad":
                raise F.FairError("详情接口失败")
            return self.detail

        def fake_roster(zid, page, size=200):
            if page == 1:
                return {"pages": 2, "records": [
                    {"dwmc": "甲", "zwh": "1", "zprs": 2, "zwxx": "工程师",
                     "lxdh": "138", "zplxr": "老师"},
                    {"dwmc": "乙", "zwh": "2", "zprs": "", "zwxx": "分析员"},
                ]}
            return {"pages": 2, "records": [
                {"dwmc": "甲", "zwh": "1"}, {"dwmc": "丙", "zwh": "3"},
            ]}

        with mock.patch.object(F, "_fetch_detail", side_effect=fake_detail), \
                mock.patch.object(F, "_fetch_roster_page", side_effect=fake_roster):
            entries, stats, errors = F.collect(
                ["1000000000080763", "bad"],
                {"1000000000080763": {"jbzd": "南京工业大学"}}, workers=2)
        self.assertEqual(list(entries), ["njtech_0916"])
        entry = entries["njtech_0916"]
        self.assertEqual(entry["fair_id"], "FAIR-20260916-NJTECH")
        self.assertEqual(entry["total"], 3)
        self.assertEqual([r["name"] for r in entry["rows"]], ["甲", "乙", "丙"])
        self.assertTrue(all(set(r) == set(F.ROW_FIELDS) for r in entry["rows"]))
        blob = json.dumps(entry, ensure_ascii=False)
        self.assertNotIn("lxdh", blob)
        self.assertNotIn("zplxr", blob)
        self.assertNotIn("138", blob)
        self.assertEqual(stats[0]["duplicates"], 1)
        self.assertTrue(any("bad" in e and "详情失败" in e for e in errors))

    def test_missing_second_page_is_reported_not_silently_dropped(self):
        def fake_detail(zid):
            return self.detail

        def fake_roster(zid, page, size=200):
            if page == 1:
                return {"pages": 2, "records": [{"dwmc": "甲"}]}
            raise F.FairError("第2页超时")

        with mock.patch.object(F, "_fetch_detail", side_effect=fake_detail), \
                mock.patch.object(F, "_fetch_roster_page", side_effect=fake_roster):
            entries, stats, errors = F.collect(
                ["1000000000080763"], {"1000000000080763": {"jbzd": "南京工业大学"}},
                workers=1)
        self.assertEqual(entries["njtech_0916"]["total"], 1)
        self.assertEqual(stats[0]["missing_pages"], [2])
        self.assertTrue(any("缺页" in e and "2" in e for e in errors))
        self.assertTrue(any("第2页失败" in e for e in errors))


class SnapshotMergeTests(unittest.TestCase):
    def test_merge_snapshot_preserves_and_matches_by_zphid(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        path = os.path.join(td.name, "fairs.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "keep": {"zphid": "1", "name": "旧名", "starts_at": "2026-01-01",
                         "rows": []},
                "legacy": {"zphid": "2", "name": "旧二", "starts_at": "2026-01-02",
                           "rows": []},
            }, f, ensure_ascii=False)
        entries = {
            "renamed": {"zphid": "1", "name": "新名", "starts_at": "2026-01-03",
                        "rows": []},
            "new_key": {"zphid": "3", "name": "新场", "starts_at": "2026-09-16",
                        "rows": []},
        }
        with mock.patch.object(F, "_dump_atomic") as dump:
            merged = F._merge_snapshot(path, entries)
        self.assertNotIn("renamed", merged)
        self.assertEqual(merged["keep"]["name"], "新名")
        self.assertIn("new_key", merged)
        self.assertIn("legacy", merged)
        dump.assert_called_once()
        # 同名键 zphid 冲突不覆盖别人的旧快照，改用后缀键
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"dup": {"zphid": "9", "name": "别的场", "rows": []}}, f)
        with mock.patch.object(F, "_dump_atomic"):
            merged2 = F._merge_snapshot(path, {
                "dup": {"zphid": "8", "name": "新场", "starts_at": "2026-09-16"}})
        self.assertEqual(merged2["dup"]["zphid"], "9")
        self.assertIn("dup_8", merged2)

    def test_merge_catalog_updates_by_fair_id_and_keeps_others(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        path = os.path.join(td.name, "catalog.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump([
                {"fair_id": "FAIR-20260916-NJTECH", "name": "旧名", "school": "旧校"},
                {"fair_id": "OTHER", "name": "保留", "school": "某校"},
            ], f, ensure_ascii=False)
        entries = {"njtech_0916": {
            "fair_id": "FAIR-20260916-NJTECH", "name": "新名",
            "school": "南京工业大学", "starts_at": "2026-09-16 09:00:00",
            "ends_at": "2026-09-16 12:00:00", "place": "江浦校区",
        }}
        F._merge_catalog(path, entries)
        got = json.load(open(path, encoding="utf-8"))
        self.assertEqual([x["fair_id"] for x in got],
                         ["FAIR-20260916-NJTECH", "OTHER"])
        self.assertEqual(got[0]["name"], "新名")
        self.assertEqual(got[0]["held_on"], "2026-09-16")


class ImportHelpersTests(unittest.TestCase):
    def setUp(self):
        self.mod = _load_import_module()

    def test_event_meta_keeps_legacy_fair_id(self):
        meta = self.mod._event_meta("njust_1010", {
            "zphid": "1000000000080911", "name": "南理工双选会",
            "xxdm": "10288", "starts_at": "2026-10-10 09:00:00",
        })
        self.assertEqual(meta["fair_id"], "FAIR-20261010")
        self.assertEqual(meta["school"], "南京理工大学")
        self.assertEqual(meta["held_on"], "2026-10-10")

    def test_rows_dedupe_and_trim(self):
        rows = self.mod._rows({"rows": [
            {"name": " 甲 ", "booth": "1", "headcount": "2", "positions": "工程师"},
            {"name": "甲", "booth": "1"},
            {"name": "", "booth": "9"},
            "not-a-dict",
            {"name": "乙", "booth": 2, "zws": 4},
        ]})
        self.assertEqual([r["name"] for r in rows], ["甲", "乙"])
        self.assertEqual(rows[0]["positions"], "工程师")
        self.assertEqual(rows[1]["booth"], "2")


if __name__ == "__main__":
    unittest.main()
