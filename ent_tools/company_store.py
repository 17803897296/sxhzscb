# -*- coding: utf-8 -*-
"""企业档案的唯一写入与合并入口（2026-12-14）。

夜批 collect_roster 与企业端 portal 原先各有一套写库：一个读-合并-写，一个
整条 INSERT OR REPLACE。同一家企业在两条路径同时更新时，后写的会把前者刚
补好的岗位整条覆盖。这里把规则收成一份：

    save(path, name, item)  = 短事务内 SELECT -> merge_item -> REPLACE

合并原则（与旧 collect_roster 保持一致，并补上岗位身份）：
  · 本次没抓到岗位，不抹掉旧岗位、来源与证据；
  · 同名岗位按「岗位 ID → 名称+城市+阶段」判重；同城才合并，
    跨城保留两条，绝不把南京的薪资复制给苏州；
  · 新值未知/为空时保留旧值；真查到新值才覆盖。
"""
from __future__ import annotations

import json
import re
import time

import repository

ENRICH_KEYS = ("city", "province", "nature", "industry", "scale_tier", "is_listed",
               "confidence", "enriched", "city_raw", "nature_raw", "industry_raw")
_UNKNOWN = ("", "未知", "none", "null")


def _known(value):
    return value is not None and str(value).strip().lower() not in _UNKNOWN


def _norm_title(job):
    if not isinstance(job, dict):
        return ""
    return (re.sub(r"\s+", "", str(job.get("title") or ""))
            .replace("（", "(").replace("）", ")"))


def _norm_city(value):
    text = re.sub(r"\s+", "", str(value or ""))
    return text[:-1] if text.endswith("市") else text


def _job_city(job):
    for key in ("city", "location", "work_city", "工作地", "工作地点"):
        if _known(job.get(key)):
            return _norm_city(job.get(key))
    m = re.search(r"工作地点[:：]\s*([^；;，,。/\s]+)",
                  str(job.get("requirements") or ""))
    return _norm_city(m.group(1)) if m else ""


def _job_stage(job):
    for key in ("recruit_stage", "stage", "batch", "招聘阶段"):
        if _known(job.get(key)):
            return str(job.get(key)).strip()
    m = re.search(r"招聘阶段[:：]\s*([^；;，,。/\s]+)",
                  str(job.get("requirements") or ""))
    return m.group(1) if m else ""


def _job_id(job):
    for key in ("job_id", "position_id", "source_job_id"):
        if _known(job.get(key)):
            return str(job.get(key)).strip()
    return ""


def _merge_job(old, new):
    """同一岗位补字段：新值未知不覆盖旧值；旧有而新无的字段保留。"""
    out = dict(old)
    for key, value in new.items():
        if _known(value) or key not in out:
            out[key] = value
    return out


def merge_jobs(old_jobs, new_jobs):
    """增量合并岗位；只增不删，跨城同名岗分开保留。"""
    merged, by_id, by_key, key_of = [], {}, {}, {}

    def index(idx, key):
        key_of[idx] = key
        by_key[key] = idx

    def absorb(idx, job):
        """把 job 补进 merged[idx]，并同步可能变化的身份键。"""
        merged[idx] = _merge_job(merged[idx], job)
        new_key = (_norm_title(merged[idx]), _job_city(merged[idx]),
                   _job_stage(merged[idx]))
        old_key = key_of.get(idx)
        if old_key is not None and old_key != new_key:
            by_key.pop(old_key, None)
        index(idx, new_key)
        jid = _job_id(job) or _job_id(merged[idx])
        if jid:
            by_id[jid] = idx

    for job in old_jobs or []:
        if not isinstance(job, dict):
            continue
        title = _norm_title(job)
        if not title:
            continue
        jid = _job_id(job)
        key = (title, _job_city(job), _job_stage(job))
        if jid and jid in by_id:
            absorb(by_id[jid], job)
            continue
        if key in by_key:
            absorb(by_key[key], job)
            continue
        idx = len(merged)
        merged.append(job)
        index(idx, key)
        if jid:
            by_id[jid] = idx

    for job in new_jobs or []:
        if not isinstance(job, dict):
            continue
        title = _norm_title(job)
        if not title:
            continue
        jid = _job_id(job)
        city, stage = _job_city(job), _job_stage(job)
        hit = by_id.get(jid) if jid else None
        if hit is None:
            hit = by_key.get((title, city, stage))
        if hit is None:
            # 新岗缺城市时，只有旧库里同名同阶段唯一一条才敢认作同一岗；
            # 多条（如南京/苏州各一条）说明证据不足，宁可新增待核查。
            same = [i for i, j in enumerate(merged)
                    if _norm_title(j) == title and _job_stage(j) == stage]
            if len(same) == 1 and (not city or not _job_city(merged[same[0]])):
                hit = same[0]
        if hit is not None:
            absorb(hit, job)
            continue
        idx = len(merged)
        merged.append(job)
        index(idx, (title, city, stage))
        if jid:
            by_id[jid] = idx
    return merged


def merge_item(old, item):
    """企业级合并：属性与主营「未知不覆盖有值」，岗位走 merge_jobs。"""
    old = old if isinstance(old, dict) else {}
    merged = dict(old)
    patch = dict(item)
    if old.get("enriched") and not patch.get("enriched"):
        for key in ENRICH_KEYS:
            patch.pop(key, None)
    if str(patch.get("biz_scope") or "").strip() in ("", "未知") and old.get("biz_scope"):
        patch.pop("biz_scope", None)
    for key in ("industry", "nature", "city", "province", "segment", "job_brief"):
        if str(patch.get(key) or "").strip() in ("", "未知") \
                and str(old.get(key) or "").strip() not in ("", "未知"):
            patch.pop(key, None)
    if "jobs" in patch:
        old_jobs = old.get("jobs") if isinstance(old.get("jobs"), list) else []
        new_jobs = patch.get("jobs") if isinstance(patch.get("jobs"), list) else []
        if not new_jobs and old_jobs:
            for key in ("jobs", "jobSource", "jobEvidence", "source"):
                patch.pop(key, None)
        elif new_jobs and old_jobs:
            patch["jobs"] = merge_jobs(old_jobs, new_jobs)
    merged.update(patch)
    merged.pop("roster_only", None)
    return merged


def save(path, name, item):
    """短事务读改写。失败向上抛，调用方负责记录，不得把落库失败算成功。"""
    name = str(name or "").strip()
    if not name or not isinstance(item, dict):
        raise ValueError("name 和 item 不能为空")
    with repository.connect(path) as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT item_json FROM company_jobs WHERE name=?",
                          (name,)).fetchone()
        try:
            old = json.loads(row[0]) if row else {}
        except (TypeError, ValueError):
            old = {}
        merged = merge_item(old, item)
        con.execute(
            "INSERT OR REPLACE INTO company_jobs(name,item_json,updated_at) VALUES (?,?,?)",
            (name, json.dumps(merged, ensure_ascii=False),
             time.strftime("%Y-%m-%d %H:%M:%S")))
    return merged
