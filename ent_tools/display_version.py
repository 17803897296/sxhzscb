# -*- coding: utf-8 -*-
"""报告展示版本指纹（2026-12-14）。

缓存原来只认画像 updated_at + 代码指纹：赛后审核通过新证据、改名单，
缓存键都不变，登录用户继续看到旧报告。这里把「这次报告长什么样」的输入
压成短哈希——场次元数据、名单、合法历史来源及其已审核记录——由缓存键和
全局 payload 的过期判断带上。
"""
from __future__ import annotations

import hashlib
import json

import fair_search
import roster_store
import site_records


def for_event(fair_id):
    fair_id = str(fair_id or "").strip()
    if not fair_id:
        return "none"
    src = fair_search.history_sources(fair_id)
    items = (src.get("items") or []) if src.get("ok") else []
    approved = []
    if items:
        wanted = {x["fair_id"] for x in items}
        for r in site_records.list_records(status="approved"):
            if r.get("fair_id") in wanted:
                approved.append([r.get("record_id"), r.get("reviewed_at"),
                                 r.get("reviewed_by"), r.get("approved_facts_json")])
        approved.sort(key=lambda z: z[0] or "")
    blob = {"fair_id": fair_id, "catalog": items,
            "roster": roster_store.get_names(fair_id), "approved": approved}
    return hashlib.sha1(
        json.dumps(blob, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
