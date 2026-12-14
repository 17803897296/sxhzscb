# -*- coding: utf-8 -*-
"""现场海报照片 -> 文字与候选字段（2026-12-14）。

只做识别和候选：识别结果写进 fair_site_records.ocr_text，候选字段在审核页
作为预填建议，**绝不自动通过**。默认只跑本地 RapidOCR（onnxruntime，离线、
图片不外发）；本地没认出来且显式设置 `SITE_OCR_CLOUD=1` 时，才把图片发到
resume_parse 的视觉接口（VISION_*）。两者都没有就返回空文本，不编造。本地 OCR
对密集小字的准确率有限，只当预填。

用法（调试）：
    python -X utf8 ent_tools/site_ocr.py path/to/poster.jpg
"""
from __future__ import annotations

import os
import re
import sys
import threading

SITE_PROMPT = (
    "这是一张双选会展位海报或招聘单页的照片。请把图中**所有文字**原样转写出来：\n"
    "1. 保持原有分行，一行对应一行；\n"
    "2. 不要总结、不要翻译、不要补充图里没有的内容；\n"
    "3. 薪资、住宿、作息、工作地点、岗位职责等信息照原文写，不要换算；\n"
    "4. 模糊字用「□」代替，不要猜；\n"
    "5. 只输出转写结果，不要任何说明文字。"
)

_KEYWORDS = {
    "薪资": ("薪", "工资", "待遇", "元/月", "月薪", "年薪"),
    "住宿": ("宿舍", "住宿", "包住", "公寓", "房补"),
    "作息": ("双休", "单休", "大小周", "倒班", "排班", "工时", "加班", "周末"),
    "工作地": ("工作地", "工作地点", "地址", "城市", "base"),
    "职责": ("职责", "工作内容"),
}

_SALARY_RE = re.compile(r"(\d[\d,\.]*\s*[-~至—–]\s*\d[\d,\.]*|\d[\d,\.]{2,})"
                        r"\s*(?:元|k|K|万)?(?:/月|每月|·\d+薪)?")
_DIGIT_RE = re.compile(r"\d")


def candidates(text):
    """从转写文字里挑候选字段。返回 [{'field','value'}]，只取每项第一处。"""
    out, seen = [], set()
    for raw in (text or "").splitlines():
        line = raw.strip(" \t-·•")
        if not line:
            continue
        for field, words in _KEYWORDS.items():
            if field in seen:
                continue
            low = line.lower()
            if not any(w.lower() in low for w in words):
                continue
            value = line
            if field == "薪资":
                m = _SALARY_RE.search(line)
                if not m or not _DIGIT_RE.search(m.group(0)):
                    continue
                value = m.group(0).strip()
            value = value[:60].strip()
            if value:
                out.append({"field": field, "value": value})
                seen.add(field)
    return out


_LOCAL_LOCK = threading.Lock()
_LOCAL_ENGINE = None
# 手机原图常有 3000×4000；整图缩到 1280 会把海报表格的小字抹掉。
# 这里保留原分辨率，大图切成 1600 的块、块间留重叠，识别后再按行列合并。
_LOCAL_TILE = 1600
_LOCAL_OVERLAP = 240
_LOCAL_MAX_EDGE = 4800


def _local_engine():
    global _LOCAL_ENGINE
    if _LOCAL_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        # det_model_path="" 走 1.2.x 的默认模型路径；检测边长按分块尺寸给，
        # 默认 736 会把块再缩小，反而丢字。
        _LOCAL_ENGINE = RapidOCR(det_limit_side_len=_LOCAL_TILE, det_model_path="")
    return _LOCAL_ENGINE


def _tiles(w, h):
    if max(w, h) <= _LOCAL_TILE + _LOCAL_OVERLAP:
        return [(0, 0, w, h)]
    step = _LOCAL_TILE - _LOCAL_OVERLAP

    def spans(total):
        if total <= _LOCAL_TILE:
            return [0]
        out = list(range(0, total - _LOCAL_TILE + 1, step))
        if out[-1] + _LOCAL_TILE < total:
            out.append(total - _LOCAL_TILE)
        return out

    return [(x, y, min(x + _LOCAL_TILE, w), min(y + _LOCAL_TILE, h))
            for y in spans(h) for x in spans(w)]


def _near_same(a, b):
    if a == b or a in b or b in a:
        return True
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio() >= 0.8


def _merge_overlap(items):
    """重叠区同一行会被识别两次（甚至一字之差）：同位置近似文本只留分数高的。"""
    out = []
    for it in sorted(items, key=lambda d: -d["score"]):
        key = re.sub(r"\s+", "", it["t"])
        dup = False
        for o in out:
            hh = max(12.0, 0.6 * (it["y2"] - it["y1"]))
            if abs(o["cy"] - it["cy"]) > hh:
                continue
            if min(o["x2"], it["x2"]) - max(o["x1"], it["x1"]) <= 0:
                continue
            if _near_same(o["_key"], key):
                dup = True
                break
        if not dup:
            it["_key"] = key
            out.append(it)
    return out


def _order_lines(items):
    """按 y 中心分行、行内按 x 排序。items: [{x1,y1,y2,cy,t}]。"""
    if not items:
        return []
    hs = sorted(it["y2"] - it["y1"] for it in items)
    tol = max(8.0, hs[len(hs) // 2] * 0.6)
    rows = []
    for it in sorted(items, key=lambda d: d["cy"]):
        if rows and abs(it["cy"] - rows[-1][0]) <= tol:
            rows[-1][1].append(it)
        else:
            rows.append([it["cy"], [it]])
    out = []
    for _, row in rows:
        out.extend(sorted(row, key=lambda d: d["x1"]))
    return out


def _local_text(data):
    """本地离线 OCR。返回 (text, warnings)，任何异常都转成 warnings。"""
    try:
        import io

        import numpy as np
        from PIL import Image, ImageOps
        from rapidocr_onnxruntime import RapidOCR  # noqa: F401
    except Exception as exc:                     # noqa: BLE001
        return "", ["本地 OCR 不可用：%s" % exc]
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = im.size
        if max(w, h) > _LOCAL_MAX_EDGE:
            s = float(_LOCAL_MAX_EDGE) / max(w, h)
            im = im.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
            w, h = im.size
        eng = _local_engine()
    except Exception as exc:                     # noqa: BLE001
        return "", ["本地 OCR 初始化失败：%s" % exc]
    items = []
    try:
        for ox, oy, x2, y2 in _tiles(w, h):
            crop = im.crop((ox, oy, x2, y2))
            with _LOCAL_LOCK:
                got, _ = eng(np.array(crop), box_thresh=0.3, text_score=0.3)
            for box, txt, score in got or []:
                txt = (txt or "").strip()
                if not txt:
                    continue
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                items.append({
                    "x1": min(xs) + ox, "x2": max(xs) + ox,
                    "y1": min(ys) + oy, "y2": max(ys) + oy,
                    "cy": (min(ys) + max(ys)) / 2.0 + oy,
                    "score": float(score or 0), "t": txt,
                })
    except Exception as exc:                     # noqa: BLE001
        return "", ["本地 OCR 识别失败：%s" % exc]
    if not items:
        return "", ["本地 OCR 没检出文字（照片可能过暗、过远或倾斜）"]
    items = _merge_overlap(items)
    return "\n".join(it["t"] for it in _order_lines(items)), []


def _cloud_enabled():
    return str(os.environ.get("SITE_OCR_CLOUD") or "").strip() == "1"


def recognize(data):
    """图片 bytes -> {text, candidates, warnings, method}。任何异常都不抛。

    默认只跑本地 OCR，图片不出本机；本地失败且 SITE_OCR_CLOUD=1 时才走云端。
    """
    text, warns, method = "", [], ""
    ltext, lwarns = _local_text(data)
    if ltext:
        text, method = ltext, "rapidocr-local"
        warns = ["本地离线识别，密集小字可能出错，请对照原图核对"]
    elif _cloud_enabled():
        try:
            import resume_parse
            text, cwarns, method = resume_parse.ocr_image(data, prompt=SITE_PROMPT)
            warns = list(lwarns) + list(cwarns or [])
        except Exception as exc:                 # noqa: BLE001
            warns = lwarns + ["云端识别失败：%s: %s" % (type(exc).__name__, exc)]
            method = "error"
    else:
        warns = lwarns
        method = "unavailable"
    return {"text": text or "", "candidates": candidates(text),
            "warnings": warns or [], "method": method}


def main():
    if len(sys.argv) < 2:
        print("用法: python -X utf8 ent_tools/site_ocr.py <图片路径>")
        return
    with open(sys.argv[1], "rb") as f:
        got = recognize(f.read())
    print("method:", got["method"])
    for w in got["warnings"]:
        print("warn:", w)
    print("---- text ----")
    print(got["text"])
    print("---- candidates ----")
    for c in got["candidates"]:
        print("%s = %s" % (c["field"], c["value"]))


if __name__ == "__main__":
    main()
