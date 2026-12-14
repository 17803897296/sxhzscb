# -*- coding: utf-8 -*-
"""中文企业招聘信息检索：Bing + 360 双引擎。

为什么需要：Bing 对中小企业/研究院所的中文长名经常「查无此企」，会返回
「国（汉语文字）_百度百科」这类字词解释，导致 8 秒空跑后判定 0 岗。
360 对同一查询能稳定召回智联/猎聘/BOSS 的招聘页（结果块里带 data-mdurl
真实地址，不需要解跳转链）。

对外只有一个函数：
    search(q, n=6) -> [{"url","title","engine"}]

只在 Bing 结果与企业名对不上时才补 360，避免每家都发两倍的搜索请求。
"""
from __future__ import annotations

import html as htmllib
import re
import threading
import time
import urllib.parse

import portal

# 360 有 IP 级频控：连着查十几次就返回「访问异常页面」。全局排队 + 最小间隔，
# 连续失败 5 次直接熔断（本进程不再用 360），避免采集时把时间耗在验证页上。
_LOCK = threading.Lock()
_LAST = [0.0]
_FAIL = [0]
_COOL = [0.0]
MIN_GAP = 2.5


def _clean(text):
    return htmllib.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def bing(q, n=6):
    out = []
    for r in portal.bing(q, n=n):
        title = _clean(r.get("title", ""))
        out.append({"url": r.get("url", ""), "title": title, "engine": "bing"})
    return out


def _trip_locked():
    """记一次失败；连续 3 次进冷却。调用方必须已持有 _LOCK。"""
    _FAIL[0] += 1
    if _FAIL[0] >= 3:
        _COOL[0] = time.time() + 30
        _FAIL[0] = 0


def search360(q, n=6):
    """360 搜索结果页：h3 里的 data-mdurl 就是目标站真实地址。"""
    # 冷却与排队都在锁内判断：多个采集线程同时看到「已冷却」才不会被一起放行。
    with _LOCK:
        if time.time() < _COOL[0]:
            return []
        gap = time.time() - _LAST[0]
        if gap < MIN_GAP:
            time.sleep(MIN_GAP - gap)
        try:
            page = portal.fetch("https://www.so.com/s?q=" + urllib.parse.quote(q), timeout=12)
        except Exception:
            _LAST[0] = time.time()
            _trip_locked()
            return []
        # 失败也要推进时间戳，否则下一家线程会立刻重试被封的地址。
        _LAST[0] = time.time()
        bad = not page or "访问异常" in page or "验证" in page[:3000]
        if bad:
            _trip_locked()
            return []
        _FAIL[0] = 0
    out = []
    for m in re.finditer(r"<h3[^>]*>(.*?)</h3>", page, re.S):
        blk = m.group(1)
        real = re.search(r'data-mdurl="([^"]+)"', blk)
        if not real:
            continue
        title = _clean(blk)
        if not title or len(title) < 4:
            continue
        out.append({"url": htmllib.unescape(real.group(1)), "title": title, "engine": "360"})
        if len(out) >= n:
            break
    return out


def relevant(item, keys):
    """结果是否真的指向这家企业：标题或地址里出现全称/短名/品牌词。"""
    blob = (item.get("title", "") + " " + item.get("url", "")).replace(" ", "")
    return any(k and k.replace(" ", "") in blob for k in keys)


def search(q, n=6, keys=None, want=3):
    """先 Bing；相关结果不足 want 条时用 360 补，强结果永远排在弱结果前面。

    旧实现把 360 强结果直接 append 在 Bing 弱结果之后、再 `[:n]` 截断，
    Bing 弱结果一多就把 360 真正命中的招聘页挤掉了（评审里的 P0：抓错）。
    """
    got = bing(q, n=n)
    if keys:
        strong = [r for r in got if relevant(r, keys)]
        weak = [r for r in got if not relevant(r, keys)]
    else:
        strong, weak = got, []
    if len(strong) < want:
        extra = search360(q, n=n)
        if keys:
            strong += [r for r in extra if relevant(r, keys)]
            weak += [r for r in extra if not relevant(r, keys)]
        else:
            strong += extra
    out, seen = [], set()
    for r in strong + weak:
        url = r.get("url") or ""
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(r)
        if len(out) >= n:
            break
    return out
