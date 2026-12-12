# -*- coding: utf-8 -*-
"""方向判定 V2：硬约束走规则，方向走一次模型判定，结论落库。

**为什么重写（2026-12-10 用户拍板 C）**

旧判定是四层互相豁免的结构：
    pair_verdict（词表 750 条）→ biz_recheck（行业码一票否决）
    → hit_verify（模型复核）→ biz_fit（业务推断）
每层都带「豁免上一层」的例外，每修一个误判就多一条补丁。实测：为救 5 家企业
新增 166 行；pair_verdict 一个函数 95 行、19 个 return；「研发」一词散在 4 个文件
共 124 次。加一个新专业方向要改 11 处，规模化的维护成本会吃掉边际成本优势。

V2 只留两层：

1. **硬约束（规则）**：只处理封闭集合的事实——空值、轮岗词、层级档位。
   这三类的词表是有限的、不会因为行业变化而增长，适合规则。
2. **方向判定（模型一次）**：岗位名 × 意向 × 企业主营 → ok / ask / no + 依据。
   词表、行业码、复核、业务推断四层全部退役，不再参与判定。

判定粒度是 `(岗位名, 意向, 企业主营指纹)`，不是「企业 × 学生」：
同一家企业的同一个岗位名，对一个学生判过，换个专业的学生直接复用结论。
所以换画像 0 次模型调用。

结论落到 `data/job_verdicts.db`，带 prompt 版本（`PV`）、模型名、时间戳。
**判定只跑一次、结果进库、页面只读库**——首次判定可扩展，之后完全可复现。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import llm as _llm

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "job_verdicts.db")

# prompt 版本：改 PROMPT 必须改这个值，否则旧结论会被当成新结论复用。
PV = "jv2-2"

# 轮岗词：先轮岗后定岗，岗位名本身不能证明「招进来就干这个」。
# 封闭集合，不会因为行业增加而增长，留在规则层。
ROTATION = ("管培", "培训生", "储备干部", "储干", "校招生", "轮岗", "管培生")

# 层级词：应届投不进的高档位。同样是封闭集合。
SENIOR = ("总监", "经理", "主管", "主任", "总工", "首席", "资深", "专家", "总师")
JUNIOR = ("助理", "实习", "见习", "学徒")

PROMPT = """判断这个岗位对这位学生是否对口。只输出 JSON，不要解释。

企业：__NAME__
主营：__BIZ__
岗位名：__TITLE__
学生专业：__MAJOR__
学生意向：__INTENT__

标准（四条）：
1. 先定岗位方向：这个岗位具体做的事属于哪个领域。岗位名不带方向时（工艺工程师、研发工程师、技术员、工程师），用企业主营判断。
2. 再定学生方向：意向是「研发工程师、工程师、技术员」这类泛职能词时，学生方向由**专业**决定（化学专业即化学化工方向，不是笼统的「研发」）。软件研发不是化学研发。
3. 两条线同向 → ok。同一大类里方向不同 → no（软件研发与化学研发、机械工艺与化工工艺、电气与电子、结构设计与外观设计、财务与审计）。
4. 行业不同、但学生学的专业在这个岗位上用得上（半导体工艺、食品检测、药物分析、材料表征、电池材料）→ ask，交给现场问一句，不要判 no；专业完全用不上（纯前端、纯财会、纯法务）→ no。

verdict 只能是 ok / ask / no。
why 不超过 25 个字，写具体依据（哪个方向对上或对不上），不要写「行业不相关」这类空话。
c 是你的把握，0 到 1 之间。

输出示例：{"v":"ok","why":"岗位是催化剂配方研发，与化工方向一致","c":0.86}
"""

VERDICTS_OK = ("ok", "ask", "no")

_lock = threading.Lock()


# ---------------------------------------------------------------- 落库

def _conn():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.execute("""CREATE TABLE IF NOT EXISTS verdicts (
        key TEXT PRIMARY KEY,
        title TEXT, intent TEXT, biz_fp TEXT,
        verdict TEXT, why TEXT, conf REAL,
        model TEXT, pv TEXT, ts TEXT
    )""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_pair ON verdicts(title, intent)")
    return c


def _fp(*parts):
    blob = "\x1f".join(str(p or "") for p in parts)
    return hashlib.md5(blob.encode("utf-8")).hexdigest()[:16]


def biz_fp(name, biz_text=""):
    """企业维度指纹：**只用企业名**。

    踩过的坑：一开始把主营文本算进 key，结果采集端拼的是 `biz_scope + industry`，
    页面端拼的是 `name + industry + segment + biz_scope + job_brief`，同一条判定在
    两处算出两个指纹，缓存全部未命中，榜单直接变成 0 家。
    企业名天然唯一且稳定；主营若被修改，改 `PV` 重判即可，不必让 key 随文本漂移。
    """
    return _fp(re.sub(r"\s+", "", str(name or "")))


def key_of(title, intent, fp):
    return _fp(re.sub(r"\s+", "", str(title or "")), str(intent or ""), fp)


def load_all():
    """一次读全表进内存：145 家 × 十几个岗名，量级几千条，读全表最快。"""
    try:
        c = _conn()
        rows = c.execute(
            "SELECT key, verdict, why, conf FROM verdicts WHERE pv=?", (PV,)).fetchall()
        c.close()
    except Exception:
        return {}
    return {k: {"v": v, "why": w, "c": c0} for k, v, w, c0 in rows}


def save_many(items, model_tag=""):
    """主线程一次写盘。并发只算不写，避免读改写同一份库丢结论。"""
    if not items:
        return 0
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    rows = [(it["key"], it["title"], it["intent"], it["biz_fp"],
             it["v"], it["why"], it["c"], model_tag, PV, ts) for it in items]
    with _lock:
        c = _conn()
        c.executemany(
            "INSERT OR REPLACE INTO verdicts "
            "(key,title,intent,biz_fp,verdict,why,conf,model,pv,ts) VALUES (?,?,?,?,?,?,?,?,?,?)",
            rows)
        c.commit()
        c.close()
    return len(rows)


# ---------------------------------------------------------------- 硬约束（规则）

def hard(title, intent):
    """封闭集合上的确定性判断。返回 (verdict, kind) 或 (None, "") 表示交给模型。

    kind 用于上层分类：rotation（轮岗，问一句）、level（档位高，现场问是否按应届招）。
    """
    t = str(title or "").strip()
    i = str(intent or "").strip()
    if not t or not i:
        return "no", "empty"
    # 更高档的岗位名：含层级词且不含「助理/实习」——「副总经理」不算助理性岗位
    core = t
    for j in JUNIOR:
        core = core.replace(j, "")
    if any(s in core for s in SENIOR):
        return "level", "level"
    if any(r in t for r in ROTATION):
        return "ask", "rotation"
    return None, ""


# ---------------------------------------------------------------- 语义判定（模型）

def _model_tag(cfg=None):
    _k, base, model = _llm.resolve(cfg)
    return "%s|%s|%s" % (base, model, PV)


def _build(name, biz, title, intent, major):
    return (PROMPT.replace("__NAME__", str(name or "（未查到）")[:40])
            .replace("__BIZ__", str(biz or "（未查到主营）")[:240])
            .replace("__TITLE__", str(title or "")[:40])
            .replace("__INTENT__", str(intent or "")[:40])
            .replace("__MAJOR__", str(major or "（未填）")))


def _parse(txt):
    """模型输出解析。宽松：接受 ```json 包裹、前后废话、单引号。"""
    s = str(txt or "").strip()
    m = re.search(r"\{[^{}]*\}", s, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        try:
            d = json.loads(m.group(0).replace("'", '"'))
        except Exception:
            return None
    v = str(d.get("v") or d.get("verdict") or "").strip().lower()
    if v not in VERDICTS_OK:
        return None
    try:
        c = float(d.get("c", d.get("conf", 0.6)))
    except Exception:
        c = 0.6
    return {"v": v, "why": str(d.get("why") or "")[:60], "c": max(0.0, min(1.0, c))}


def _ask_model(name, biz, title, intent, major, cfg=None, timeout=45):
    prompt = _build(name, biz, title, intent, major)
    for attempt in (1, 2):
        try:
            raw = _llm.chat(prompt, cfg=cfg, timeout=timeout, temperature=0)
            got = _parse(raw)
            if got:
                return got
        except Exception:
            if attempt == 2:
                break
            time.sleep(1.2)
    # 失败不静默：标 ask，理由写明「模型未给出结论」，不冒充 ok。
    return {"v": "ask", "why": "模型未给出结论，现场问一句", "c": 0.0}


def judge_one(name, biz, title, intent, major="", cfg=None):
    hv, kind = hard(title, intent)
    if hv == "no":
        return {"v": "no", "why": "岗位名或意向为空", "c": 1.0, "kind": kind}
    if hv == "level":
        return {"v": "no", "why": "岗位档位高于应届", "c": 0.95, "kind": "level"}
    if hv == "ask":
        return {"v": "ask", "why": "先轮岗后定岗，岗位名没写方向", "c": 0.9, "kind": kind}
    got = _ask_model(name, biz, title, intent, major, cfg=cfg)
    got["kind"] = "semantic"
    return got


def judge_many(rows, cfg=None, workers=8, cache=None, log_every=200):
    """rows: [{"name","biz","title","intent","major","fp"}]。

    返回 {key: {"v","why","c","kind"}}；新判的另存一批供落盘。
    并发只做网络调用，写库由调用方主线程一次完成。
    """
    cache = load_all() if cache is None else cache
    out, todo, seen = {}, {}, set()
    for r in rows:
        k = key_of(r["title"], r["intent"], r["fp"])
        if k in cache:
            out[k] = dict(cache[k], kind="cache")
            continue
        if k in seen:
            continue
        seen.add(k)
        todo[k] = r

    if not todo:
        return out, []

    model_tag = _model_tag(cfg)
    done, lock = [], threading.Lock()
    total, t0 = len(todo), time.time()

    def work(item):
        k, r = item
        got = judge_one(r["name"], r["biz"], r["title"], r["intent"],
                        r.get("major", ""), cfg=cfg)
        rec = {"key": k, "title": r["title"], "intent": r["intent"],
               "biz_fp": r["fp"], "v": got["v"], "why": got["why"],
               "c": got["c"], "kind": got["kind"]}
        with lock:
            done.append(rec)
            if log_every and len(done) % log_every == 0:
                print("  [judge_v2] %d/%d  %.0fs" % (len(done), total, time.time() - t0))

    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
        list(ex.map(work, todo.items()))

    for rec in done:
        out[rec["key"]] = {"v": rec["v"], "why": rec["why"], "c": rec["c"],
                           "kind": rec["kind"]}
    return out, done


def stats():
    try:
        c = _conn()
        rows = c.execute(
            "SELECT verdict, COUNT(*) FROM verdicts WHERE pv=? GROUP BY verdict",
            (PV,)).fetchall()
        n = c.execute("SELECT COUNT(*) FROM verdicts WHERE pv=?", (PV,)).fetchone()[0]
        c.close()
        return {"pv": PV, "total": n, "by_verdict": dict(rows)}
    except Exception as e:
        return {"pv": PV, "total": 0, "error": str(e)}


# ---------------------------------------------------------------- 企业级入口

def judge_company(name, biz, titles, intents, major="", cache=None):
    """一家企业 × 一组意向 → 命中 / 待问 / 档位过高。

    返回 {"hits": [(title, intent)], "asks": [{"job","intent","kind","why"}],
          "levels": [(title, intent)], "unjudged": [title]}

    一个岗位名对多个意向时只保留**最可信的那个 ok**，避免同一岗位在清单里
    重复出现；都不 ok 时按 level > ask 的顺序降级，与旧口径一致。
    """
    cache = load_all() if cache is None else cache
    fp = biz_fp(name, biz)
    hits, asks, levels, unjudged = [], [], [], []
    for t in titles:
        recs = []
        for it in intents:
            got = cache.get(key_of(t, it, fp))
            if got:
                recs.append(dict(got, intent=it))
        if not recs:
            unjudged.append(t)
            continue
        oks = [r for r in recs if r["v"] == "ok"]
        if oks:
            best = max(oks, key=lambda r: r.get("c") or 0)
            hits.append((t, best["intent"]))
            continue
        lv = [r for r in recs if r.get("kind") == "level"]
        if lv:
            levels.append((t, lv[0]["intent"]))
            continue
        aks = [r for r in recs if r["v"] == "ask"]
        if aks:
            best = max(aks, key=lambda r: r.get("c") or 0)
            asks.append({"job": t, "intent": best["intent"],
                         "kind": "rotation" if best.get("kind") == "rotation" else "semantic",
                         "why": best.get("why") or "方向待确认，现场问一句"})
    return {"hits": hits, "asks": asks, "levels": levels, "unjudged": unjudged}
