# -*- coding: utf-8 -*-
"""补充信息线索注入：把 fair2026_enrich.db.evidence 按公司名旁挂到 payload 行。

唯一写者（2026-11-29）：页面构建（build_fair_page）与在线 API（fair_server
的 /api/fair/payload）共用本模块。此前只有构建时注入到页面内嵌 payload，
API 出口读磁盘那份不带 clues，而报告页版本轮询会用 API 覆盖页面 →
在线访问的完整报告里线索块消失（file:// 打开看不到这问题）。

只展示、不打分：calcOne 不读 clues，名次逐位不变。契约「加字段不违约」。
"""
import json
import os

import repository                               # 连接唯一出口（裸 sqlite 会锁库/漏 close）

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "fair2026_enrich.db")


def clue_map(db_path=None):
    """evidence 表按公司名分桶；只收带 http 出处的条目（真实来源铁律）。"""
    out = {}
    db = db_path or DB
    if not os.path.exists(db):
        return out
    try:
        for ev in repository.rows(
                db,
                "SELECT company,field,value,source_url,source_type FROM evidence "
                "WHERE source_url LIKE 'http%' ORDER BY id"):
            out.setdefault(ev["company"], []).append({
                "field": ev["field"], "value": ev["value"],
                "url": ev["source_url"], "type": ev["source_type"]})
    except Exception as exc:                      # 缺表 / 锁库都不该打断主流程
        print("  [!] 线索注入跳过：%s" % exc)
    return out


def inject(payload, cmap=None, verbose=False):
    """把 clues 旁挂到 payload 每行（就地改 dict，返回同一个对象）。"""
    if not payload:
        return payload
    cmap = cmap if cmap is not None else clue_map()
    if not cmap:
        return payload
    rows = payload.get("rows") or []
    hit = 0
    for row in rows:
        cs = cmap.get(row.get("name") or "")
        if cs:
            row["clues"] = cs
            hit += 1
    if verbose and hit:
        print("  线索注入：%d/%d 行带 clues（只展示，不参与打分）" % (hit, len(rows)))
    return payload


def inject_json(tri_json, cmap=None, verbose=False):
    """JSON 字符串版（构建期用）；解析失败原样返回，不让构建挂掉。"""
    if not tri_json or tri_json.strip() in ("", "{}"):
        return tri_json
    try:
        data = json.loads(tri_json)
    except Exception:
        return tri_json
    inject(data, cmap, verbose)
    # 与 fair_bridge 写盘同格式（indent=1），构建才能把注入后的文本原样写回磁盘、
    # 再原样内嵌进页面 —— 三处字节一致（此前紧凑 dumps 会让磁盘与页面永远不等）。
    return json.dumps(data, ensure_ascii=False, indent=1)
