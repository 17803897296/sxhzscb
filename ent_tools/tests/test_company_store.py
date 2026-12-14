# -*- coding: utf-8 -*-
"""统一写入口的岗位身份：同名跨城不合并，缺城市不瞎认。"""
import os
import sqlite3
import tempfile
import unittest

import company_store as S


def job(city, url=""):
    return {"title": "结构工程师", "requirements": "工作地点：%s；学历：本科" % city,
            "source_url": url}


class MergeJobsTests(unittest.TestCase):
    def test_same_title_different_city_kept_apart(self):
        got = S.merge_jobs([job("南京", "https://nj")], [job("苏州", "https://sz")])
        self.assertEqual(len(got), 2)
        self.assertEqual({j["source_url"] for j in got}, {"https://nj", "https://sz"})

    def test_same_title_same_city_merges_with_new_url(self):
        got = S.merge_jobs([job("南京", "https://old")], [job("南京市", "https://new")])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["source_url"], "https://new")

    def test_missing_city_merges_only_when_unique(self):
        got = S.merge_jobs([job("南京", "https://nj")],
                           [{"title": "结构工程师", "source_url": "https://x"}])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["source_url"], "https://x")

    def test_missing_city_with_multiple_candidates_appends(self):
        old = [job("南京", "https://nj"), job("苏州", "https://sz")]
        got = S.merge_jobs(old, [{"title": "结构工程师", "source_url": "https://x"}])
        self.assertEqual(len(got), 3)

    def test_unknown_new_value_does_not_erase_known(self):
        old = [dict(job("南京", "https://nj"), salary="10k")]
        got = S.merge_jobs(old, [dict(job("南京", "https://new"), salary="未知")])
        self.assertEqual(got[0]["salary"], "10k")
        self.assertEqual(got[0]["source_url"], "https://new")


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE company_jobs(name TEXT PRIMARY KEY, item_json TEXT, updated_at TEXT)")
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_failure_raises(self):
        con = sqlite3.connect(self.db)
        con.execute("DROP TABLE company_jobs")
        con.commit()
        con.close()
        with self.assertRaises(Exception):
            S.save(self.db, "甲公司", {"jobs": [job("南京")]})

    def test_second_save_preserves_first_jobs(self):
        S.save(self.db, "甲公司", {"jobs": [job("南京", "https://nj")]})
        S.save(self.db, "甲公司", {"jobs": [job("苏州", "https://sz")]})
        con = sqlite3.connect(self.db)
        row = con.execute("SELECT item_json FROM company_jobs WHERE name='甲公司'").fetchone()
        con.close()
        import json
        got = json.loads(row[0])
        self.assertEqual(len(got["jobs"]), 2)


if __name__ == "__main__":
    unittest.main()
