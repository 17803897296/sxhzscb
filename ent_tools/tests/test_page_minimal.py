# -*- coding: utf-8 -*-
"""页面极简口径门禁（2026-12-12）。

背景：12-11 的极简改造一度只落在页面产物上，源码 js 仍是旧版，
`refresh_all` 每次重建都把极简 UI 冲回旧版（「查看完整报告 + 补充信息
与出处 + 其它线索折叠」），线上被覆盖过两次。

这道测试盯住几个可判定的特征：一旦重建产物退回旧版，这里先失败，
不必等用户从手机截图里发现。
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FAIR = ROOT / "demo" / "fair.html"


@pytest.fixture(scope="module")
def html():
    if not FAIR.exists():
        pytest.skip("demo/fair.html 不存在，先跑 build_fair_page")
    return FAIR.read_text(encoding="utf-8", errors="ignore")


def test_clue_block_renamed(html):
    """线索块必须叫「网上信息」——这是 12-11 的学生口径。"""
    assert "网上信息" in html, "线索块标题退回旧版（应叫「网上信息」）"


def test_good_box_present(html):
    """首屏好评块（goodHTML）必须在；旧版没有这块。"""
    assert "function goodHTML" in html, "首屏好评块丢失（旧版源码特征）"


def test_other_clue_fold_removed(html):
    """「其它线索」折叠必须不再渲染（只剩历史注释）。"""
    assert "<summary" not in html.split("其它线索")[0][-200:], \
        "「其它线索」折叠又回到页面上了"


def test_no_legacy_clue_title(html):
    """旧标题「补充信息 · 原文与出处」不应作为块标题出现。"""
    # 允许出现在注释/说明文字里，但不能出现在渲染字符串中
    import re
    bad = re.findall(r"font-weight:700[^>]*>\s*补充信息", html)
    assert not bad, "线索块标题退回「补充信息 · 原文与出处」"


def test_fit_band_sort_present(html):
    """四档对口带排序（fitBand）必须在，否则排序回到三档旧逻辑。"""
    assert "function fitBand" in html, "四档 fitBand 排序丢失"
