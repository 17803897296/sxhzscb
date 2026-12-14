# -*- coding: utf-8 -*-
"""现场记录周边：OCR 候选、审核事实解析、覆盖统计、同批次检索。"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import fair_search
import site_ocr
import site_records
import site_review


@pytest.fixture()
def temp_db(tmp_path):
    old = site_records.DB
    site_records.DB = str(tmp_path / "site.db")
    try:
        yield site_records.DB
    finally:
        site_records.DB = old


def test_ocr_candidates_only_near_keywords():
    text = "\n".join([
        "普洛药业 · 展位 035",
        "薪资：税前 9000-11000 元/月",
        "住宿：提供 4 人间宿舍",
        "作息：双休，旺季单休",
        "联系电话：13800000000",
    ])
    got = site_ocr.candidates(text)
    fields = {c["field"]: c["value"] for c in got}
    assert "薪资" in fields and "9000-11000" in fields["薪资"]
    assert "宿舍" in fields["住宿"]
    assert "双休" in fields["作息"]
    assert all(c["field"] != "职责" for c in got)


def test_ocr_candidates_salary_requires_digits():
    got = site_ocr.candidates("薪资面议\n住宿：面议")
    assert all(c["field"] != "薪资" for c in got)


def test_local_ocr_orders_lines_top_down_then_left():
    items = [
        {"x1": 120, "y1": 10, "y2": 30, "cy": 20, "t": "第二列"},
        {"x1": 10, "y1": 12, "y2": 32, "cy": 22, "t": "第一列"},
        {"x1": 10, "y1": 80, "y2": 100, "cy": 90, "t": "下一行"},
    ]
    assert [it["t"] for it in site_ocr._order_lines(items)] == ["第一列", "第二列", "下一行"]


def test_local_ocr_tiles_cover_edges():
    tiles = site_ocr._tiles(3200, 4000)
    assert len(tiles) > 1
    assert max(t[2] for t in tiles) == 3200
    assert max(t[3] for t in tiles) == 4000


def test_local_ocr_merge_overlap_drops_near_duplicates():
    items = [
        {"x1": 10, "x2": 200, "y1": 10, "y2": 40, "cy": 25, "score": 0.9,
         "t": "算法类岗位需求较去年再增加"},
        {"x1": 12, "x2": 198, "y1": 11, "y2": 41, "cy": 26, "score": 0.7,
         "t": "简法类岗位需求较去年再增加"},
        {"x1": 10, "x2": 200, "y1": 80, "y2": 110, "cy": 95, "score": 0.8,
         "t": "非研发类岗位"},
    ]
    got = site_ocr._merge_overlap(items)
    assert [it["t"] for it in got] == ["算法类岗位需求较去年再增加", "非研发类岗位"]


def test_parse_facts_accepts_equals_and_colon():
    facts = site_review.parse_facts("薪资=税前 9000–11000；住宿：提供宿舍")
    assert [f["field"] for f in facts] == ["薪资", "住宿"]
    with pytest.raises(ValueError):
        site_review.parse_facts("只有一句话")


def test_coverage_counts_only_approved(temp_db):
    raw = site_records.save_record("EV-A", "甲", kind="note", raw_text="薪资一万一")
    site_records.save_record("EV-A", "甲", kind="note", raw_text="住宿：宿舍")
    site_records.approve(raw, [{"field": "薪资", "value": "11000"}])
    cov = site_records.coverage("EV-A")
    item = cov["items"][0]
    assert item["company"] == "甲"
    assert item["fields"] == {"薪资": "11000"}
    assert item["records"] == 1


def test_ocr_columns_migrate_on_old_table(temp_db):
    import sqlite3
    con = sqlite3.connect(temp_db)
    con.execute("""CREATE TABLE fair_site_records (
        record_id TEXT PRIMARY KEY, fair_id TEXT NOT NULL, company TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'photo', photo_path TEXT NOT NULL DEFAULT '',
        raw_text TEXT NOT NULL DEFAULT '', review_status TEXT NOT NULL DEFAULT 'raw',
        approved_facts_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
        reviewed_at TEXT NOT NULL DEFAULT '')""")
    con.execute("INSERT INTO fair_site_records(record_id,fair_id,company,created_at)"
                " VALUES ('SR-OLD','EV-A','乙','2026-12-01 10:00:00')")
    con.commit()
    con.close()
    got = site_records.get("SR-OLD")
    assert got["ocr_text"] == "" and got["ocr_status"] == "none"
    site_records.set_ocr("SR-OLD", "done", "薪资 9000")
    assert site_records.get("SR-OLD")["ocr_text"] == "薪资 9000"


def test_similar_events_same_batch_city(temp_db):
    got = fair_search.similar_events("EV-06E38FF7")
    assert got["ok"] is True
    ids = [x["fair_id"] for x in got["items"]]
    assert "EV-06E38FF7" not in ids
    assert "EV-43EAA960" in ids
    assert ids.index("EV-43EAA960") < ids.index("MOCK-NJUST-1122")


def test_similar_events_unknown_fair(temp_db):
    got = fair_search.similar_events("NOPE")
    assert got["ok"] is False and got["items"] == []
