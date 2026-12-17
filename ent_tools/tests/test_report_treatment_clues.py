# -*- coding: utf-8 -*-
"""报告页「待遇与口碑」线索过滤 + 离家近展示回归（2026-12-17）。

截图问题：山东亿嘉农化的「培养与晋升」显示了一整段公司简介，
「作息」显示了「员工评价中提及次数（非好评/差评判断）：压力1/双休1/忙1」，
而 backend 已算出的离家近（潍坊/济南）在页面被判成「缺少评分数据」。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_JS = ROOT / "ent_tools" / "js" / "report.js"
FAIR = ROOT / "demo" / "fair.html"


def _treatment_fn(src):
    start = src.index("function _treatmentData(")
    end = src.index("\nfunction ", start + 10)
    return src[start:end]


def _part_has_data_fn(src):
    start = src.index("function _partHasData(")
    end = src.index("\nfunction ", start + 10)
    return src[start:end]


def test_treatment_filters_count_clues_and_intro_excerpt():
    src = REPORT_JS.read_text(encoding="utf-8")
    body = _treatment_fn(src)
    assert "_isJunkClue" in body and "_isJunkClue(f, v)" in body
    assert "function _clueIsCountOnly" in src
    assert "function _clueIsIntroExcerpt" in src
    assert "^口碑" in src
    assert "员工评价中提及次数" in src
    assert "简介原文摘录" in src
    clues_fn = src[src.index("function cluesHTML("):src.index("\nfunction ", src.index("function cluesHTML(")+10)]
    assert "_isJunkClue(c.field, c.value)" in clues_fn


def test_part_has_data_keeps_home_dimension():
    body = _part_has_data_fn(REPORT_JS.read_text(encoding="utf-8"))
    assert "id==='home'" not in body.replace(" ", ""), \
        "_partHasData 不能再排除 home，否则离家近有分也显示缺数据"
    assert "if(!p)" in body


def test_built_page_contains_fixes():
    html = FAIR.read_text(encoding="utf-8", errors="ignore")
    assert "function _clueIsCountOnly" in html and "function _clueIsIntroExcerpt" in html
    assert "_isJunkClue(c.field, c.value)" in html
    assert "if(!p || p.id==='home') return false;" not in html
