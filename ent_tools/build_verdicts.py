# -*- coding: utf-8 -*-
"""跑判定 V2 全量 → 落库 → 与旧规则对拍。

用法：
    python build_verdicts.py --limit 8            # 小样本试跑，只看分布与差异
    python build_verdicts.py                      # 全量
    python build_verdicts.py --intents 化学:工艺工程师,研发工程师

产物：
    data/job_verdicts.db      判定结论（带 pv 版本与模型名）
    data/_diff_v1v2.json      新旧判定差异明细，供人工抽检
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sqlite3
import sys
import time

import intent_semantics as IS
import judge_v2 as J

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "careersafari.db")
PAYLOAD = os.path.join(HERE, "data", "fair_payload.json")
DIFF = os.path.join(HERE, "data", "_diff_v1v2.json")


def companies(limit=0):
    c = sqlite3.connect(DB)
    rows = c.execute("SELECT name, item_json FROM company_jobs").fetchall()
    c.close()
    out = []
    for name, js in rows:
        d = json.loads(js)
        titles = []
        for j in (d.get("jobs") or []):
            t = str(j.get("title") or "").strip()
            if t and t not in titles:
                titles.append(t)
        if not titles:
            continue
        biz = "；".join(x for x in (
            str(d.get("biz_scope") or "").strip(),
            str(d.get("industry") or "").strip()) if x)
        out.append({"name": name, "biz": biz, "titles": titles,
                    "fp": J.biz_fp(name, biz)})
    out.sort(key=lambda x: -len(x["titles"]))
    return out[:limit] if limit else out


def profile_intents():
    try:
        p = json.load(open(PAYLOAD, encoding="utf-8"))
        prof = p.get("profile") or {}
        return [str(x) for x in (prof.get("intended_jobs") or []) if x], \
               str(prof.get("major") or "")
    except Exception:
        return [], ""


def old_hit(title, intent, biz=""):
    """旧三门槛：pair_verdict=ok 且 role_ok 且 share_core。"""
    try:
        if IS.is_bare_generic(title) or IS.is_rotation_job(title):
            return False
        pv = IS.pair_verdict(title, intent)
        if pv != "ok":
            return False
        return bool(IS._role_ok(intent, title) and IS._share_core(intent, title))
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 家企业")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--chunk", type=int, default=25,
                    help="每批企业数，跑完一批立刻落库（中断不必从头再来）")
    ap.add_argument("--intents", default="", help="逗号分隔；留空用当前画像")
    ap.add_argument("--dry", action="store_true", help="只打印，不落库")
    a = ap.parse_args()

    intents, major = profile_intents()
    if a.intents:
        intents = [x.strip() for x in a.intents.split(",") if x.strip()]
    cos = companies(a.limit)
    if not intents:
        print("没有意向，退出")
        return

    rows = []
    for co in cos:
        for t in co["titles"]:
            for it in intents:
                rows.append({"name": co["name"], "biz": co["biz"], "title": t,
                             "intent": it, "major": major, "fp": co["fp"]})

    print("企业 %d 家，岗位名 %d 个，意向 %d 个 → 候选对 %d"
          % (len(cos), sum(len(c["titles"]) for c in cos), len(intents), len(rows)))
    cache = J.load_all()
    print("已有缓存 %d 条（pv=%s）" % (len(cache), J.PV))

    t0 = time.time()
    # 分批跑：按企业切块，每块跑完立刻落库。
    # 一次跑完再写的问题：12-10 那次全量跑到一半遇到 502，整批白跑（库还是空的）。
    # 判定是幂等的（key 唯一 + INSERT OR REPLACE），分批写不会产生重复或半条结论。
    groups = {}
    for r in rows:
        groups.setdefault(r["name"], []).append(r)
    names = list(groups)
    out, n_new = {}, 0
    for i in range(0, len(names), max(1, a.chunk)):
        part = [r for n in names[i:i + a.chunk] for r in groups[n]]
        o, done = J.judge_many(part, workers=a.workers, cache=cache)
        out.update(o)
        n_new += len(done)
        for rec in done:      # 本批结论进内存缓存，后面的批不必重复问模型
            cache[rec["key"]] = {"v": rec["v"], "why": rec["why"], "c": rec["c"]}
        if not a.dry and done:
            J.save_many(done)
        print("  批次 %d/%d：本批 %d 对，累计新调用 %d，已落库 %d"
              % (i // max(1, a.chunk) + 1,
                 (len(names) + a.chunk - 1) // max(1, a.chunk),
                 len(part), n_new, J.stats().get("total", 0)))
    cost = time.time() - t0
    print("判定完成：新调用 %d 条，用时 %.0fs" % (n_new, cost))

    dist = collections.Counter(v["v"] for v in out.values())
    kinds = collections.Counter(v.get("kind") for v in out.values())
    print("结论分布", dict(dist))
    print("来源分布", dict(kinds))

    # 与旧规则对拍
    diff, agree, both_ok, old_only, new_only = [], 0, 0, [], []
    seen = set()
    for r in rows:
        k = J.key_of(r["title"], r["intent"], r["fp"])
        if k in seen:
            continue
        seen.add(k)
        new = out.get(k, {}).get("v")
        old = old_hit(r["title"], r["intent"], r["biz"])
        if (new == "ok") == old:
            agree += 1
            if new == "ok":
                both_ok += 1
            continue
        rec = {"company": r["name"], "title": r["title"], "intent": r["intent"],
               "old_hit": old, "new": new, "why": out.get(k, {}).get("why"),
               "conf": out.get(k, {}).get("c")}
        (old_only if old else new_only).append(rec)
        diff.append(rec)

    total = agree + len(diff)
    print("\n对拍：共 %d 对，一致 %d（%.1f%%），不一致 %d"
          % (total, agree, agree * 100.0 / max(1, total), len(diff)))
    print("  两边都判对口 %d" % both_ok)
    print("  旧命中 / 新不命中（疑似旧规则误报） %d" % len(old_only))
    print("  旧不命中 / 新命中（疑似旧规则漏判） %d" % len(new_only))

    if old_only[:8]:
        print("\n-- 旧命中、新不命中 例：")
        for x in old_only[:8]:
            print("   %s | %s × %s → %s（%s）"
                  % (x["company"][:12], x["title"], x["intent"], x["new"], x["why"]))
    if new_only[:8]:
        print("\n-- 旧不命中、新命中 例：")
        for x in new_only[:8]:
            print("   %s | %s × %s → ok（%s）"
                  % (x["company"][:12], x["title"], x["intent"], x["why"]))

    if not a.dry:
        json.dump({"pv": J.PV, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "total": total, "agree": agree,
                   "old_only": old_only, "new_only": new_only},
                  open(DIFF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\n差异明细 → %s" % DIFF)


if __name__ == "__main__":
    main()
