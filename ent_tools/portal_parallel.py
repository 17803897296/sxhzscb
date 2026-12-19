# -*- coding: utf-8 -*-
"""企业搜索（portal.api_lookup）的并行大模型补全适配层。

把 collect_company_search.CompanySearchRunner 的「查询计划并行 → 候选页并行抓取
→ 大模型并行抽取」流程接到 portal.py 原有的联网补全入口上：
输入仍是企业名单，输出仍是企业端契约条目（与 portal.build 同形），
没有模型/并行失败时由 portal 原路径（build 规则或单次模型抽取）兜底。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

import company_metrics as M
import ind_code
import portal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = Path(HERE).resolve().parent
DEFAULT_OUT_DIR = ROOT / "_company_search_runs" / "portal_lookup"

# 同一进程里并发 lookup 共用一份 evidence 缓存目录，串行跑避免 manifest/state 互相覆盖
# （runner 内部本身已经按 查询/抓取/渲染/模型 多路并行）。
_RUN_LOCK = threading.Lock()


def out_dir():
    env = os.environ.get("PORTAL_PARALLEL_DIR", "").strip()
    return Path(env) if env else DEFAULT_OUT_DIR


def _text(v, default="未知"):
    s = M.as_text(v)
    return s if s and s != "未知" else default


def record_to_item(rec, model_name=""):
    """把并行采集记录映射成 /api/lookup 的企业条目（字段与 portal.build 对齐）。"""
    rec = rec or {}
    name = str(rec.get("name") or "").strip()
    jobs = []
    for j in rec.get("jobs") or []:
        if isinstance(j, dict) and str(j.get("title") or "").strip():
            jobs.append(dict(j))
    item = {
        "id": "web-" + str(abs(hash(name)) % 10 ** 8),
        "name": name,
        "nature": _text(rec.get("nature")),
        "city": _text(rec.get("city")),
        "industry": _text(rec.get("industry")),
        "jobs": jobs,
        "jobSource": _text(rec.get("jobSource")),
        "jobEvidence": _text(rec.get("jobEvidence")),
        "source": _text(rec.get("source")),
        "date": _text(rec.get("date")),
    }
    scope = _text(rec.get("biz_scope"), "")
    if scope:
        item["biz_scope"] = scope
    if rec.get("status") == "no_pages":
        item["note"] = "并行检索未抓到有效页面"
    elif rec.get("mode") == "model":
        item["note"] = "大模型并行抽取 · " + (model_name or "model")
    else:
        item["note"] = "并行规则抽取，未用大模型"
    return item


def _read_records(path, names):
    wanted = set(names)
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if not isinstance(rec, dict):
                    continue
                nm = str(rec.get("name") or "").strip()
                if nm in wanted:
                    out[nm] = rec
    except OSError:
        pass
    return out


def parallel_lookup(names, model_cfg=None, use_model=True, persist=True,
                    deps=None, workers=4, query_workers=4, fetch_workers=8,
                    render_workers=2, llm_workers=4):
    """并行补全一批企业，返回 {企业名: 条目}；没产出的名字交给调用方兜底。"""
    names = [str(n or "").strip() for n in (names or []) if str(n or "").strip()]
    if not names:
        return {}
    cfg = dict(model_cfg or {})
    if cfg:
        portal.MODEL_ON.update(cfg)
    use_model = bool(use_model) and bool(portal.MODEL_ON)

    env_js = os.environ.get("FAIR_JS_RENDER")
    import collect_company_search as ccs
    # collect_company_search 模块顶层会给 FAIR_JS_RENDER 设默认值；portal 进程里
    # 这次只借用 runner，别改 portal 自己的渲染开关。
    if env_js is None:
        os.environ.pop("FAIR_JS_RENDER", None)
    else:
        os.environ["FAIR_JS_RENDER"] = env_js

    tmp_dir = ""
    target = out_dir() if persist else None
    if target is None:
        tmp_dir = tempfile.mkdtemp(prefix="portal_parallel_")
        target = Path(tmp_dir)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)

    try:
        with _RUN_LOCK:
            runner = ccs.CompanySearchRunner(
                str(target), names, deps=deps, workers=workers,
                query_workers=query_workers, fetch_workers=fetch_workers,
                render_workers=render_workers, llm_workers=llm_workers,
                use_model=use_model, resume=True, model_cfg=cfg,
                offline=False, override=ind_code.load_override(),
                gap_search=False)
            final_dir = runner.run().get("out_dir") or str(target)
        recs = _read_records(os.path.join(final_dir, "records.jsonl"), names)
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    name_model = (portal.MODEL_ON or {}).get("model", "")
    out = {}
    for nm in names:
        rec = recs.get(nm)
        if not isinstance(rec, dict):
            continue
        item = record_to_item(rec, model_name=name_model)
        if item.get("name"):
            out[nm] = item
    return out
