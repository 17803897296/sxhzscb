# -*- coding: utf-8 -*-
"""
三端协调数据中台：采集端 + 企业端 + 匹配端 -> 一份可直接渲染的 payload。

数据源统一走 ent_tools/data/careersafari.db：
  fair_profiles  （采集端：学生画像）
  company_jobs / jd_records / positions（企业端：118 家、277 条岗位）
  llm_match      （匹配端：模型判定的 hit / inferred / miss）

输出 ent_tools/data/fair_payload.json，被 build_fair_page.py 内联进原 fair.html。
页面形式（聊天式采集端、卡片、CSS 类）一律不动，只换内容。

重点解决上一轮实测暴露的短板：
  - 模型结果里 gaps 只有 6 种取值（模板化）-> 按每家企业真实缺失字段动态生成；
  - 分数不可比（54/118 家生效权重 < 60%）-> 报告显示「生效权重」并逐项列算分依据；
  - priority 只有 5 档 -> 粗排靠它，细排靠 reason / matched_jobs / verify_question。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import collections
from collections import Counter
from dataclasses import dataclass, field
from dataclasses import dataclass, field, fields
import payload_contract
import repository            # sqlite 连接的唯一出口（库路径随 FAIR_DB 切换）
import display_version       # 展示版本指纹（审核/目录变化只刷新展示）
from decimal import Decimal, ROUND_HALF_UP
import contextvars
import contextlib


INFER_JOB_KIND = "大模型推断"
_MATCH_CTX = contextvars.ContextVar("fair_match_ctx", default="legacy")


@contextlib.contextmanager
def strict_event_context():
    """显式场次入口：严格校验场次与名单身份，不因缺岗位/坏记录回退旧模式。"""
    token = _MATCH_CTX.set("strict")
    try:
        yield
    finally:
        _MATCH_CTX.reset(token)


@contextlib.contextmanager
def legacy_event_context():
    """旧构建/旧本地画像的兼容上下文：保留原有档案匹配口径。"""
    token = _MATCH_CTX.set("legacy")
    try:
        yield
    finally:
        _MATCH_CTX.reset(token)


def match_context():
    return _MATCH_CTX.get()


def _roster_name_only(c):
    """是否为本场双选会名单岗位（仅岗位名称，无 JD 要求/薪资等原文）。"""
    fr = (c or {}).get("_fair_roster")
    if not isinstance(fr, dict):
        return False
    jobs = [j for j in (c.get("jobs") or []) if isinstance(j, dict)]
    return bool(jobs) and all(
        str(j.get("job_source_kind") or "") == "双选会名单" for j in jobs)


def _clean_jobs(jobs):
    """只留真实岗位名：招聘批次名 / 专业类目名 / 招考名目不是岗位。

    真实数据里混进来的噪声：「2027 届校园招聘」（批次名）、「机械类」「材化类」
    （专业类目）、「公务员」「科学研究人员」（事业单位招考名目）。它们既不该
    出现在「本家岗位」里，也不该算进 N 岗，更不该被当成对口证据。

    画像补进来的岗位带 job_source_kind="大模型推断"，是"这类单位通常的编制"，
    不是这家企业今年的招聘计划。它们同样不进真实岗序列——否则 audit 的
    has_jd 会为真、模型给的岗位落进库里就从 inferred 升成明确命中，等于拿
    模型猜的岗位冒充真实 JD（详见 docs/采集流水线与并行调度.md 第 8 节）。
    """
    out = []
    for j in (jobs or []):
        if not isinstance(j, dict) or str(j.get("job_source_kind") or "") == INFER_JOB_KIND:
            continue
        t = str(j.get("title") or "").strip()
        if t and job_level.is_job_title(t):
            out.append(j)
    return out


def _inferred_jobs(jobs):
    """画像补进来的推断岗，单独给页面标注来源用，不参与任何命中判定。"""
    return [j for j in (jobs or []) if isinstance(j, dict)
            and str(j.get("job_source_kind") or "") == INFER_JOB_KIND]


def _round(x, n=1):
    """四舍五入（半上），与前端 JS toFixed 同口径。

    Python 内置 round() 是银行家舍入：round(6.25, 1) = 6.2，而 JS (6.25).toFixed(1)
    = "6.3"。分项贡献正好落在 .25/.75 上时两端会差 0.1 分，排序又按分数比较，
    必须统一，否则「前后端分数一致」这类校验会周期性冒红。
    """
    q = Decimal(1).scaleb(-n)
    return float(Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP))

HERE = os.path.dirname(os.path.abspath(__file__))


def _extra_intents():
    """内置测试画像里勾过的意向岗位，用于把语义映射一次跑全。

    只读 data/test_users/*.json 的 answers.intended_jobs；文件缺失或损坏就返回空，
    不影响构建（大不了运行时再补判）。
    """
    out = []
    d = os.path.join(HERE, "data", "test_users")
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json") or fn == "index.json":
            continue
        try:
            with open(os.path.join(d, fn), encoding="utf-8") as f:
                u = json.load(f)
            out += [str(x).strip() for x in
                    ((u.get("answers") or {}).get("intended_jobs") or []) if str(x).strip()]
        except Exception:
            continue
    return out
DATA = repository.DATA
DB = repository.LIVE_DB
OUT = os.environ.get("FAIR_PAYLOAD_PATH") or os.path.join(DATA, "fair_payload.json")
# 校招来源二次核实规则已彻底删除（2026-11-18 停用，2026-11-23 移除全部残留）。
# 被删除的规则原文："按 source_url 真实域名判校招渠道；校招岗≥3 才认校招，
# 1-2 岗降级 websearch；岗位只取带 URL 的真实证据，无证据的推断补全岗不收录"。
# 旧链路曾用 data/campus_recheck.db 覆盖岗位与来源标签，副作用是：
#   · 90 家里 51 家的岗位被核实库整表替换，江苏东成 60 个岗页面只剩 7 个；
#   · 有真校招 URL 但仅 1-2 条的企业被降级 websearch（按 ≥3 阈值一刀切）；
#   · 于是绕过「校招没命中直接排除」，睿创微纳 63 个岗还挂着现场提问。
# 现在一律以活库 company_jobs 的 jobSource 为准：核实库与其 meta 判据字段、
# repository.CAMPUS_DB 常量均已删除，这条规则不再以任何形式参与构建或判定。

sys.path.insert(0, os.path.join(HERE, "demo_v2"))
import roster_store         # noqa: E402  参会企业名单（企业端导入后落库，榜单按名单收口）
import core as V2            # noqa: E402  复用五项权重 / 维度取值口径
import rules as R            # noqa: E402
import intent_semantics      # noqa: E402  岗位语义符合度（大模型推断）
import hit_verify            # noqa: E402  本地规则候选命中的大模型批量复核
import biz_recheck           # noqa: E402  画像×主营复检（2026-11-17 用户定口径）
import sector_fit            # noqa: E402  医药细分产业带（生物药 / 化学药 / 非医药）
import unknown_infer         # noqa: E402  无具体岗企业按意向岗位判定（未知1 / 未知2）
import biz_fit               # noqa: E402  按主营业务判企业与学生方向是否交叉（yes/ask/no）
import job_profile           # noqa: E402  方案一：先建企业岗位画像，再和意向比对
import job_direction         # noqa: E402  岗位方向：按主营推定「工艺工程师」是哪个方向
import advice_q              # noqa: E402  交流建议问句（规则+填空，不调模型）
import hard_filter           # noqa: E402  v12 硬约束解析与教培类判定
import job_level             # noqa: E402  岗位层级：主管/资深 vs 管培生/专员
import cache_guard           # noqa: E402  缓存卫生：代码指纹 / 失效告警
import judge_v2              # noqa: E402  方向判定 V2：硬约束+一次模型判定（FAIR_JUDGE=v2 启用）

# 判定开关：默认仍走旧四层（词表+行业码+复核+业务推断），设 FAIR_JUDGE=v2 走新两层。
_USE_JUDGE_V2 = (os.environ.get("FAIR_JUDGE") or "").strip().lower() == "v2"

# ── v4.2 最新数据源（hy3 工作区产出）────────────────────────────
# 采集流程（校招官网 → 招聘软件 → 联网兜底 / 4 列库）保持原样，一步不改。
# 这里只在 build 时按企业名把 v4.2 数据"合并"进既有 payload 骨架：
#   覆盖 4 个打分字段；其余字段全部作为展示层追加；booth/state/evidence 等保留。
V42_DB = os.path.join(DATA, "v42_company_match.db")
V42_JSON_FIELDS = (
    "rank_hits", "growth_hits", "jobs_total", "jobs_official", "jobs_platform",
    "jobs_websearch", "work_cities", "source_urls", "field_confidence", "industry_rank",
)
V42_DISPLAY_FIELDS = (
    "industry_rank_label", "rank_dim", "rank_tier", "rank_hits", "industry_rank",
    "growth_tier", "growth_hits", "growth_evidence_url", "growth_note",
    "segment", "segment_source_url", "segment_leader",
    "segment_leader_source_url", "segment_leader_confidence",
    "work_cities", "job_coverage", "has_job_info", "non_enterprise",
    # 2026-11-23：公司档案每个字段的证据URL，只展示不进 calcOne。
    "city_url", "nature_url", "industry_url", "scale_tier_url", "work_cities_url",
)
# 2026-11-23：线索层（福利/薪资/口碑/经营健康度）逐条带URL，只展示不排序。
# evidence 表在 fair2026_enrich.db，字段：company/field/value/source_url/source_type。
CLUE_EVIDENCE_FIELDS = (
    "福利", "福利与背景", "福利与发展", "福利与落户", "福利与政策补贴",
    "逐岗薪资", "逐岗月薪", "逐岗年薪", "按岗年薪", "按岗类年薪", "按学历年薪",
    "管培生月薪", "经营健康度(正面)", "经营健康度(风险提示)",
    "经营健康度(负面/预警)", "经营健康度(规模/订单)", "裁员信号", "加班/补贴",
)
# v4.2 采集层保留细分性质，打分层仍是 国央企 / 民企 / 外企 三桶：
# 只归一"打分读取值"，原值存 *_raw 供展示，绝不丢数据。
NATURE_TO_BUCKET = {"民办非企业": "民企", "合伙制": "民企", "合资": "民企",
                    "党政机关": "事业单位"}

# ── 145 家「按参会名单」v4 增补档案（2026-11-15 01:5x 交接包）────────────
# 这是目前唯一一份**按本次参会 145 家逐家重采**的榜单/成长/细分数据，
# 与 company_jobs.name 逐字同名 145/145；v4.2 那份 118 家只与参会名单重叠 22 家，
# 因此这里优先于 v4.2，缺失时才回退。
# 接入口径（照交接说明，勿自行加戏）：
#   · 打分仍读 city / nature / industry / scale_tier，公式一行不改；
#   · 行业地位只读**合并后**的 rank_tier（global_leader / national_leader / niche），
#     **不读 rank_dim**（已统一写成 merged，分族只是回溯用）；
#   · rank_hits / segment / evidence 只展示，绝不进 calcOne；
#   · 17 家非企业主体（学校/党政/事业单位）industry_rank_label=不适用、rank_checked=0，
#     既不能当「普通公司」压低分，也不能当 0 分参与行业地位排序 → 打分层直接跳过该维；
#   · scale_tier=未知 是采集口径选择（不硬凑），不拿 classify_scale 反推。
ENRICH_DB = os.path.join(DATA, "fair2026_enrich.db")
ENRICH_JSON_FIELDS = ("rank_hits", "growth_hits", "work_cities", "jobs_total",
                      "jobs_official", "jobs_platform", "jobs_websearch",
                      "matched_jobs", "inferred_jobs")
ENRICH_ALIAS = {"segment_leader_url": "segment_leader_source_url",
                "segment_leader_conf": "segment_leader_confidence"}


def _no_job_lead(jobs, js):
    """库里没有岗位公告时的引子；有公告就返回空串。"""
    if jobs:
        return ""
    if js == "企业档案":
        return "企业档案未列出具体岗位原文；"
    return ("库里没有具体岗位公告，仅有粗略业务描述；" if js == "未知1"
            else "联网检索未取得该单位的具体岗位公告；")


def _fit_mode():
    """业务判定走哪条链路。默认方案一（企业岗位画像）。

    FAIR_FIT_MODE=bizfit 可切回旧链路（模型直接判这家接不接得住学生意向），
    用于对照与回滚 —— 两条链路的返回结构一致，调用方不用改。
    """
    return (os.environ.get("FAIR_FIT_MODE") or "profile").strip().lower()


def fit_all(rows, intended):
    if _fit_mode() == "bizfit":
        return biz_fit.judge_many(rows)
    return job_profile.fit_many(rows, intended)


def fit_one(name, industry="", nature="", segment="", scope="", job_src="",
            titles=None, intended=None):
    if _fit_mode() == "bizfit":
        return biz_fit.judge(name=name, industry=industry, nature=nature,
                             segment=segment, scope=scope, job_src=job_src,
                             titles=titles, intended=intended)
    return job_profile.judge(name=name, industry=industry, nature=nature,
                             segment=segment, scope=scope, job_src=job_src,
                             titles=titles, intended=intended)


def load_enrich():
    """读 145 家增补档案；文件缺失或空库时静默跳过，旧链路照常可跑。

    空库这一支是补的：某个只做探测的 sqlite3.connect() 会在路径上留下 0 字节文件，
    之后 `SELECT * FROM companies` 就抛 no such table，整条构建链在第一步崩掉，
    报错还指向这里而不是那个空文件。文件在但没表 = 等同于文件缺失。
    """
    if not os.path.exists(ENRICH_DB) or os.path.getsize(ENRICH_DB) == 0:
        return {}
    with repository.connect(ENRICH_DB) as con:
        out = {}
        try:
            rows = list(con.execute("SELECT * FROM companies"))
        except sqlite3.OperationalError:
            print("[fair_bridge] %s 里没有 companies 表，按无增补档案处理"
                  % os.path.basename(ENRICH_DB))
            return {}
        for row in rows:
            d = dict(row)
            for k in ENRICH_JSON_FIELDS:
                v = d.get(k)
                if isinstance(v, str) and v[:1] in "[{":
                    try:
                        d[k] = json.loads(v)
                    except Exception:
                        pass
            for a, b in ENRICH_ALIAS.items():
                if a in d and not d.get(b):
                    d[b] = d[a]
            raw = {}
            n = (d.get("nature") or "").strip()
            if n in NATURE_TO_BUCKET:
                raw["nature"] = n
                d["nature"] = NATURE_TO_BUCKET[n]
            d.setdefault("non_enterprise", 0)
            d["_raw"] = raw
            d["_src"] = "v4-enrich-20261115"
            # 2026-11-23：挂该公司线索层证据（福利/薪资/口碑/经营健康度），逐条带URL。
            # 只展示，绝不进打分。
            try:
                clues = []
                for ev in con.execute(
                    "SELECT field,value,source_url,source_type FROM evidence "
                    "WHERE company=? AND source_url LIKE 'http%' ORDER BY id", (d["name"],)):
                    clues.append({"field": ev["field"], "value": ev["value"],
                                  "url": ev["source_url"], "type": ev["source_type"]})
                d["_clues"] = clues
            except sqlite3.OperationalError:
                d["_clues"] = []
            out[d["name"]] = d
        return out


def load_v42():
    """读 v4.2 companies 表；文件缺失时静默跳过，保证旧链路可回滚。"""
    if not os.path.exists(V42_DB):
        return {}
    with repository.connect(V42_DB) as con:
        out = {}
        for row in con.execute("SELECT * FROM companies"):
            d = dict(row)
            for k in V42_JSON_FIELDS:
                v = d.get(k)
                if isinstance(v, str) and v[:1] in "[{":
                    try:
                        d[k] = json.loads(v)
                    except Exception:
                        pass
            raw = {}
            n = (d.get("nature") or "").strip()
            if n in NATURE_TO_BUCKET:
                raw["nature"] = n
                d["nature"] = NATURE_TO_BUCKET[n]
            st = (d.get("scale_tier") or "").strip()
            if st in ("", "未知"):
                raw["scale_tier"] = st or "(空)"
                d["scale_tier"] = R.classify_scale(
                    d.get("nature"), d.get("name", ""), d.get("industry"))
            d["_raw"] = raw
            out[d["name"]] = d
        return out


def v42_view(d):
    """报告层展示字段。4 列岗位来源结构原样保留（某源为空也留键，布局不变）。"""
    if not d:
        return {}
    v = {k: d.get(k) for k in V42_DISPLAY_FIELDS}
    sources = {}
    for col, key in (("jobs_official", "official"), ("jobs_platform", "platform"),
                     ("jobs_websearch", "websearch"), ("jobs_total", "total")):
        arr = d.get(col) or []
        if isinstance(arr, str):
            try:
                arr = json.loads(arr)
            except Exception:
                arr = []
        sources[key] = [x.get("title", "") for x in arr
                        if isinstance(x, dict) and x.get("title")]
    v["job_sources"] = sources
    v["raw"] = d.get("_raw") or {}
    # 2026-11-23：线索层证据（逐条带URL），按 field 归类，只展示不排序。
    clues = d.get("_clues") or []
    v["clues"] = clues
    v["field_urls"] = {}
    for c in clues:
        v["field_urls"].setdefault(c["field"], []).append(
            {"value": c["value"], "url": c["url"], "type": c["type"]})
    return v


DEFAULT_PROFILE = {
    # 2026-11-17：major / experiences 不再有默认值。原来空专业补成「管理科学与工程」、
    # 空经历补成「某电商平台供应链实习」，等于替学生答题：报告按一个他没填过的专业
    # 判对口，采集端 tier0 还会因为这段假经历推「供应链/计划岗」。缺就是缺。
    "intended_jobs": ["供应链计划", "数据分析师", "商业分析"],
    "home_city": "南京", "region": "南京",
}

# 现场提问库：按缺口类型给一句能问出结果的话。
# 这是**兜底模板**：JD 里有可引用的数字/原文片段时，dynamic_gaps 会生成
# 更具体的数据驱动问句；证据缺失时一律回退到这里——宁可知之甚少，也不
# 把「未知 / None / 0 年经验」念给学生（2026-12-12）。
ASK = {
    "岗位": "请问贵司今年是不是招 {job} 岗位？",
    "薪资": "请问 {company} 这个岗位的薪资范围大概是多少？",
    "作息": "请问 {company} 这边是双休吗？加班多不多？",
    "人数": "请问 {company} 这个岗位今年计划招几个人？",
    "城市": "请问 {company} 的工作地点具体在哪个城市？",
    "性质": "请问 {company} 是央企 / 国企 / 民企 / 外企？",
    "行业": "请问 {company} 这个岗位属于哪条业务线？",
    "职责": "请问 {company} 的 {job} 日常主要做什么？",
    "阶段": "请问 {company} 的 {job} 是校招还是社招？接受应届生吗？",
    "证据": "请问 {company} 有今年的招聘公告或岗位说明可以看一眼吗？",
}


def read_db():
    with repository.connect(DB) as con:
        companies = {}
        for r in con.execute("SELECT name,item_json FROM company_jobs"):
            companies[r["name"]] = json.loads(r["item_json"])
        llm = {}
        for r in con.execute("SELECT * FROM llm_match"):
            llm[r["name"]] = {
                "state": r["state"], "priority": r["priority"],
                "matched_jobs": json.loads(r["matched_jobs"]),
                "reason": r["reason"], "gaps": json.loads(r["gaps"]),
                "verify_question": r["verify_question"], "has_jd": bool(r["has_jd"]),
                # 2026-12-09：这条判定是对哪份画像算的。换专业后靠它判断能不能沿用。
                "profile_fp": (r["profile_fp"] if "profile_fp" in r.keys() else None),
            }
        # v6：优先读 fair_ingest 标记的「当前生效画像」；没有则退回时间最新一条。
        # 这样采集端写库后，匹配端读到的确实是学生刚提交的那份，而不是冻结快照。
        prof = None
        has_active = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fair_active'").fetchone()
        if has_active:
            act = con.execute(
                "SELECT fair_id FROM fair_active WHERE id='current'").fetchone()
            if act:
                prof = con.execute(
                    "SELECT document_json FROM fair_profiles WHERE fair_id=?",
                    (act[0],)).fetchone()
        if prof is None:
            prof = con.execute(
                "SELECT document_json FROM fair_profiles ORDER BY created_at DESC LIMIT 1").fetchone()
        profile = json.loads(prof["document_json"]) if prof else {}
        return companies, llm, profile


def booths():
    return {b["name"]: b for b in json.load(
        open(os.path.join(DATA, "booths.json"), encoding="utf-8"))}


def roster_booths(bm, fair_id):
    """本场名单口径覆盖展位/计划人数/申请方式。

    名单里没写就留空，不从全局 booths.json 或上一场继承；因此同一家企业在
    不同场次可以分别是 A01 / B01，互不串号。
    """
    fid = str(fair_id or "").strip()
    meta = roster_store.get_meta(fid)
    if not meta:
        return bm
    out = {k: dict(v) for k, v in bm.items()}
    for name in set(roster_store.get_names(fid)):
        m = meta.get(name) or {}
        base = dict(out.get(name) or {})
        base["booth"] = m.get("booth") or ""
        base["headcount"] = m.get("headcount")
        base["application"] = m.get("application") or ""
        out[name] = base
    return out


def read_feedback():
    """2026-12-14：本场反馈不再参与本场排名/状态，赛后审核后再进证据。

    表和历史数据保留；这里返回空字典，让下游的 state/rank/notes 自然不再
    读取现场“招/不招”。以后要恢复实时回流，改这一处即可。
    """
    return {}


def exp_job_titles(experiences):
    """实习 / 竞赛 → 校招岗名（复用 job_recommend 的映射，不另写一张表）。

    用途只有一个：这类岗**与专业无关是正常的**（文科生做供应链实习、生物做
    数据分析、机械做 PLC），复检要放行——不能拿专业去判「有限对口」再把它
    沉到队尾（2026-11-18 用户拍板：经历岗一律放行，不然一个都通不过）。
    """
    exps = [str(e or "").strip() for e in (experiences or []) if str(e or "").strip()]
    if not exps:
        return []
    try:
        import job_recommend
        # 同一批文本两路都过：实习走职能表，竞赛走竞赛表（数学建模 → 数据分析岗）。
        got = job_recommend.experience_jobs(
            {"internships": exps, "competitions": exps})
        return list(dict.fromkeys(g["title"] for g in got if g.get("title")))
    except Exception:
        # 映射表出问题不该拖垮整张榜：退回「没有经历岗」，行为与本改动前一致。
        return []


def exp_recheck_meta(experiences):
    """每条经历 → 经历岗复检元数据 {岗名: {...}}（2026-11-18 用户二次拍板）。

    经历岗的复检轴是「实习企业行业 × 本家企业行业」，前提是知道实习公司属什么
    行业：拿经历原文跑 ind_code.classify，只收 high/medium 置信度——low/none
    = 看不出企业细分行业，复检不刷（放行）。采集端已提示学生把实习写成
    「公司名（主营或细分行业）+ 岗位」；竞赛本来没有企业，判不出就放行。
    """
    out = {}
    exps = [str(e or "").strip() for e in (experiences or []) if str(e or "").strip()]
    if not exps:
        return out
    try:
        import ind_code
        import job_recommend
        got = job_recommend.experience_jobs(
            {"internships": exps, "competitions": exps})
    except Exception:
        # 映射/判码出问题不该拖垮整张榜：退回空表 = 全部按「判不出」放行。
        return out
    for g in got:
        t, src = g.get("title"), str(g.get("from") or "")
        if not t or t in out:
            continue
        try:
            code, conf, _why = ind_code.classify(scope=src, brief=src)
        except Exception:
            code, conf = ind_code.UNKNOWN, "none"
        out[t] = {"code": code if conf in ("high", "medium") else None,
                  "conf": conf, "from": src,
                  "generic": bool(biz_recheck._GENERIC_JOB.search(t))}
    return out


def structured_exp_lines(answers):
    """采集端表格式经历（2026-11-29）→ 匹配端能读的经历文本行。

    与前端 js/fair.js 的 expLine 逐字同口径，否则「表里填了、匹配端不认」：
      实习   企业 · 岗位 · 做了什么
      竞赛   赛事（等级） · 作品/赛题 · 奖项
      论文   《题目》 · 期刊/会议 · 作者位次
    每行整行空着（采集端已丢掉）就不产生记录。为什么三类都要：经历岗映射
    exp_job_titles 同时吃 internships 与 competitions（数学建模 → 数据分析岗），
    论文走 SIGNALS 的研究口径；少一类就少一批可放行的经历岗。
    """
    a = answers or {}
    out = []
    for sec in ("internships", "competitions", "papers"):
        for o in (a.get(sec) or []):
            if not isinstance(o, dict):
                continue
            g = lambda k: str(o.get(k) or "").strip()
            if sec == "competitions":
                head = g("name") + ("（%s）" % g("level") if g("level") else "")
                parts = [head, g("work"), g("award")]
            elif sec == "papers":
                t = g("title")
                if t and not t.startswith("《"):
                    t = "《%s》" % t
                parts = [t, g("venue"), g("author")]
            else:
                parts = [g("company"), g("post"), g("work")]
            line = " · ".join(x for x in parts if x)
            if line:
                out.append(line)
    return out


def profile_from(profile):
    """采集端画像 -> 匹配端用的字段；缺的用默认补全。"""
    ans = profile.get("answers") or {}
    ident = profile.get("identity") or {}
    fair = profile.get("fair") or {}
    # 简历抽取经历在前，采集端表格经历在后：两份都留，不去重（同一段经历
    # 写成两种粒度时，一行来自简历、一行来自表，各自都能命中不同的岗名）。
    _exps = [e.get("text", "") for e in (profile.get("resume", {})
             .get("extraction", {}).get("experiences") or []) if str(e.get("text", "")).strip()]
    _exps += structured_exp_lines(ans)
    return {
        # 专业/经历缺就是缺，不再用默认值顶上（2026-11-17）。下游按空值降级：
        # 专业空 → 行业码判不了对口、报告写「专业未填」；经历空 → 只按专业算。
        "major": str(ident.get("major") or "").strip(),
        # 应届判断用：target_stage 是采集端填的「校招 / 社招」，grade 形如「2027届」。
        # 两个都没有时不臆断应届身份，问句里退成中性表述（2026-12-12）。
        "degree": str(ident.get("degree") or "").strip(),
        "grade": str(ident.get("grade") or "").strip(),
        "target_stage": str(fair.get("target_stage") or "").strip(),
        "experiences": _exps,
        # 经历岗（实习/竞赛 → 校招岗名）：复检对这类岗一律放行，不按专业判。
        "exp_jobs": exp_job_titles(_exps),
        # 经历岗复检元数据（2026-11-18 二次拍板）：{岗名: {code, conf, from,
        # generic}}。code 是实习企业行业码（判不出为 None → 复检不刷）。
        "exp_meta": exp_recheck_meta(_exps),
        "experiences_missing": not _exps,
        "major_missing": not str(ident.get("major") or "").strip(),
        "intended_jobs": ans.get("intended_jobs") or DEFAULT_PROFILE["intended_jobs"],
        # 学生一个意向都没勾时会回退到 DEFAULT_PROFILE 的意向（让 demo 能跑）。
        # 但那不是学生选的：命中判定必须知道这件事，否则「数据分析师 / 供应链计划」
        # 这些默认岗会被当成学生亲口勾的，判出「明确命中」——学生根本没填过它们。
        "intents_defaulted": not any(str(x).strip() for x in (ans.get("intended_jobs") or [])),
        # 2026-11-29：家乡空就是空，不回退 DEFAULT_PROFILE 的「南京」。
        # 回退会让没勾「离家近」的学生白拿 21 家南京企业的 +8（rank.py:153
        # 硬编码 bonus，不受权重控制），理由栏还写「就在家乡」。下游两个消费点
        # 都已能处理空：fair_bridge 离家近维度 `if home and wcs` 跳过记 0；
        # rank.py `home != UNKNOWN` 才加分。
        "home_city": str(fair.get("home_city") or "").strip(),
        "region": ans.get("region") or DEFAULT_PROFILE["region"],
        # region 的回退值（南京）不是学生说的；只有显式填过才算「意向城市」。
        "region_explicit": bool(str(ans.get("region") or "").strip()),
        "values": ans.get("values") or {},
        # 仅用于问句排序与「离家近是否被明确选中」判断，绝不进算分权重。
        "tri_weights": dict(ans.get("tri_weights") or {})
        if isinstance(ans.get("tri_weights"), dict) else {},
        "home_selected": bool(ans.get("home_selected")),
        # 现场想重点确认的项（薪酬 / 作息）。只用于展示与提问排序，
        # 绝不进 calcOne 的权重——与「线索只展示不打分」同一条纪律。
        "field_priorities": [k for k in ("salary", "schedule")
                             if isinstance(ans.get("field_priorities"), list)
                             and k in ans["field_priorities"]],
        # v10：城市/企业类型/行业的排名（采集端追问得到；缺则用默认排名）
        "city_rank": ans.get("city_rank") or dict(R.CITY_RANK_DEFAULT),
        "company_type_rank": ans.get("company_type_rank") or dict(R.COMPANY_TYPE_RANK_DEFAULT),
        "industry_rank": ans.get("industry_rank") or dict(R.INDUSTRY_RANK_DEFAULT),
        "fair_id": profile.get("fair_id", "FAIR-DEMO-0001"),
    }


def weights_from(profile):
    """七项 100：优先用采集端显式传来的 tri_weights，其次兼容旧字段，最后用默认。"""
    # 起始全部置 0：未显式选中的维度（含新增的行业地位/成长性）默认 0，
    # 不参与权重，避免旧 5 维画像被凭空加上默认分导致合计 > 100。
    w = {d["id"]: 0.0 for d in R.DIMENSIONS}
    ans = profile.get("answers") or {}
    tri = ans.get("tri_weights") or {}
    # 用户传来的权重字典里，0 表示「明确不选」，必须保留为 0，不能回退到默认分。
    picked = {k: float(v) for k, v in tri.items() if k in w}
    if picked and sum(picked.values()) > 0:
        total = sum(picked.values())
        w.update({k: round(v / total * 100, 1) for k, v in picked.items()})
        # 成长性按用户口径「没数据就记 0」，不关停、不回填权重；
        # rebalance_weights 在 GROWTH_ENABLED=True 时是空操作，保留只为应急开关。
        return R.rebalance_weights(w)
    # 无任何显式权重（空画像/旧格式）：用 DIMENSIONS 默认 7 维（合计 100），
    # 保证「没填完整」也能正常出一份默认权重的匹配报告。
    w = {d["id"]: float(d["default"]) for d in R.DIMENSIONS}
    vals = profile.get("values") or ans.get("values") or {}
    mapped = {
        "city": vals.get("city") if vals.get("city") is not None else vals.get("salary"),
        "home": vals.get("home") if vals.get("home") is not None else vals.get("stability"),
        "company_type": vals.get("company_type") if vals.get("company_type") is not None else vals.get("growth"),
        "industry": vals.get("industry") if vals.get("industry") is not None else vals.get("autonomy"),
        "scale": vals.get("scale") if vals.get("scale") is not None else vals.get("impact"),
    }
    picked = {k: float(v) for k, v in mapped.items() if k in w and v is not None}
    if picked and sum(picked.values()) > 0:
        total = sum(picked.values())
        w.update({k: round(v / total * 100, 1) for k, v in picked.items()})
    return R.rebalance_weights(w)


def _has_salary(job):
    """岗位原文里有没有可用薪酬。面议/未披露一类的占位词一律算没有。"""
    return str(job.get("salary") or "").strip() not in (
        "", "未知", "面议", "薪资面议", "未披露", "None", "-", "—")


def _ok(v):
    """可展示的原文值：空、未知、占位词一律视为没有。"""
    s = str(v if v is not None else "").strip()
    return "" if s in ("", "未知", "无", "None", "none", "-", "—", "nan") else s


def _pick_jobs(jobs, titles, limit=2):
    """按命中岗位名取 Job 原文；一个都对不上就按 JD 顺序兜底。"""
    ts = {str(t).strip() for t in (titles or []) if _ok(t)}
    out = [j for j in jobs if str(j.get("title") or "").strip() in ts]
    return (out or list(jobs))[:limit]


_CITY_NON_RE = re.compile(
    r"全国|不限|多地|多城|各城市|多个城市|若干|出差|外派|驻场|派驻|短期|临时|"
    r"远程|线上|面议|面谈|待定|见公告|各地")
_PROVINCE_ONLY = (
    {v for v in R.CITY_PROVINCE.values() if v not in R.CITY_PROVINCE}
    | {"香港", "澳门", "台湾"})
_CITY_BAD_TOKENS = {"", "无", "未知", "公司", "总部", "其他", "待定", "面议", "-", "—"}


def _norm_city_token(raw):
    """把单个城市词规范化用于比较；占位词/省份/出差地返回空串。"""
    s = str(raw or "").strip()
    if not s or not _ok(s):
        return ""
    s = re.sub(r"^(?:工作地点|工作城市|地点|城市)[：:]\s*", "", s).strip()
    if not s or _CITY_NON_RE.search(s):
        return ""
    s = re.sub(r"[（(][^（）()]*[）)]", "", s).strip()
    if not s or _CITY_NON_RE.search(s) or s in _CITY_BAD_TOKENS:
        return ""
    if s in _PROVINCE_ONLY:
        return ""
    if len(s) >= 3 and s.endswith("市"):
        s = s[:-1]
    if not s or s in _CITY_BAD_TOKENS or s in _PROVINCE_ONLY:
        return ""
    return s


def _norm_city_list(values):
    """规范化城市列表：去空/占位/省份/出差地，按首次出现去重；不改原列表。"""
    out, seen = [], set()
    for raw in (values or []):
        if raw is None:
            continue
        for part in re.split(r"[、,，/／|｜;；\s]+", str(raw)):
            city = _norm_city_token(part)
            if city and city not in seen:
                seen.add(city)
                out.append(city)
    return out


def _job_city_list(job):
    """从本场岗位原文「工作地点：」取该岗工作城市；没有原文返回空表。"""
    req = str((job or {}).get("requirements") or "")
    if not req:
        return []
    out, seen = [], set()
    for m in advice_q.PLACE.finditer(req):
        for city in _norm_city_list([m.group(1)]):
            if city not in seen:
                seen.add(city)
                out.append(city)
    return out


def _q_topic(item):
    """问句主题：合并排序时同主题只留最该问的一条。"""
    kind = str(item.get("kind") or "")
    tag = str(item.get("tag") or "")
    if item.get("infer"):
        return "direction"
    if kind == "edge":
        return "edge"
    if kind == "verify":
        return "verify"
    if kind in ("岗位", "行业"):
        return "direction"
    if kind in ("职责",):
        return "duty"
    if kind in ("薪资",):
        return "salary"
    if kind in ("作息",):
        return "schedule"
    if kind in ("城市",):
        return "city"
    if kind in ("人数",):
        return "headcount"
    if kind in ("学历",):
        return "degree"
    if kind in ("专业",):
        return "major"
    if kind in ("性质",):
        return "nature"
    if kind in ("阶段",):
        return "stage"
    if kind in ("证据",):
        return "evidence"
    return {
        "专业卡边": "major", "经历卡边": "experience", "经验卡边": "experience",
        "方向选择": "direction", "岗位泛化": "duty", "培养路径": "path",
        "招聘量": "headcount", "用工形式": "employment",
    }.get(tag, kind or tag or "other")


def _q_tier(item, field_priorities=()):
    """问句档位：方向待核实/硬门槛 > 显式偏好 > 一般信息 > 职责名额 > verify。"""
    kind = str(item.get("kind") or "")
    tag = str(item.get("tag") or "")
    fps = set(field_priorities or ())
    if item.get("infer") or kind == "edge":
        return 0
    if kind in ("学历", "专业") or tag in (
            "专业卡边", "经历卡边", "经验卡边", "方向选择", "用工形式"):
        return 0
    if (kind == "薪资" and "salary" in fps) or (kind == "作息" and "schedule" in fps):
        return 1
    if kind == "城市":
        return 2
    if kind in ("职责", "人数") or tag == "招聘量":
        return 3
    if kind == "verify":
        return 9
    return 2


def _merge_questions(candidates, field_priorities=()):
    """按主题/实际决策去重后排序取前三；同档保留原 priority 次序。

    具体名额缺口（kind=人数）存在时，丢掉 advice_q 的泛化招聘量问句；
    同一主题只保留排序最靠前的一条，避免重复问句挤占前三名额。
    """
    cands = [q for q in (candidates or []) if isinstance(q, dict)
             and str(q.get("q") or "").strip()]
    has_headcount_gap = any(q.get("kind") == "人数" for q in cands)
    seen_topic, seen_text, out = set(), set(), []
    ordered = list(enumerate(cands))
    ordered.sort(key=lambda iv: (
        _q_tier(iv[1], field_priorities),
        -float(iv[1].get("priority") or 0), iv[0]))
    for _, q in ordered:
        tag = str(q.get("tag") or "")
        if has_headcount_gap and tag == "招聘量":
            continue
        topic = _q_topic(q)
        norm = re.sub(r"[\s，。、；：！？「」『』（）()\"'“”‘’]+", "",
                      str(q.get("q") or ""))
        if topic in seen_topic or (norm and norm in seen_text):
            continue
        seen_topic.add(topic)
        if norm:
            seen_text.add(norm)
        out.append(q)
        if len(out) >= 3:
            break
    return out


def _clean_term(x):
    x = str(x or "").strip()
    for suf in ("等相关", "等", "相关"):
        if x.endswith(suf):
            x = x[:-len(suf)].strip()
    return x


def _jd_majors(req):
    """从 JD 专业栏提专业词；「专业不限 / 见原文」返回空表。"""
    t = str(req or "")
    if not t or "专业不限" in t or "不限专业" in t or "见原文" in t:
        return []
    out = []
    for m in re.finditer(
            r"([\u4e00-\u9fffA-Za-z（）()＋+/]{2,24}"
            r"(?:、[\u4e00-\u9fffA-Za-z（）()＋+/]{2,24}){0,8})"
            r"(?:等相关|等|相关)?专业", t):
        for x in re.split(r"[、，,]", m.group(1)):
            x = _clean_term(x)
            if x:
                out.append(x)
    # 过滤「要求 / 学历 / 本科 / 语言类」这类被顺带捕进来的非具体专业词
    bad = ("要求", "学历", "本科", "硕士", "博士", "大专", "优先", "相关", "以上")
    out = [x for x in out if x and not x.endswith("类")
           and not any(b in x for b in bad)]
    return list(dict.fromkeys(out))[:4]


_DEG = {"大专": 1, "本科": 2, "硕士": 3, "博士": 4}
_DEG_NAME = {v: k for k, v in _DEG.items()}


def _deg_level(v):
    s = str(v or "")
    for k, n in _DEG.items():
        if k in s:
            return n
    return 0


def _jd_degree(req):
    """JD 里的最低学历门槛；「优先」只是加分项，不算门槛。"""
    t = str(req or "")
    m = re.search(r"(大专|本科|硕士|博士)(?:研究生)?(?:及以上|以上)", t)
    if not m:
        return ""
    if "优先" in t[m.end():m.end() + 4]:
        return ""
    return m.group(1)


def _sal_quote(s, degree=""):
    """薪资字段按学历分档写着「本科…；硕士…」时，只念学生自己那一档。"""
    raw = str(s or "").strip()
    parts = [p.strip() for p in re.split(r"[；;]", raw) if p.strip()]
    if len(parts) <= 1:
        return raw
    d = str(degree or "")
    if d:
        for p in parts:
            if d in p:
                return p
        # 学生学历不在任何一档里：宁可不念数字，也不拿别的学历档冒充。
        return ""
    return parts[0]


def _hc_missing(v):
    """招聘人数缺失：未知/空/None，以及数字 0（0 人等于没写）。"""
    s = str(v if v is not None else "").strip()
    if s in ("未知", "", "None"):
        return True
    try:
        return float(s.replace(",", "").rstrip("人").strip()) <= 0
    except ValueError:
        return False


def _confirmed_shuangxiu(req):
    """只把肯定式「双休」算已确认；「非双休 / 不双休 / 无双休」不算。"""
    s = str(req or "")
    return "双休" in s and not re.search(r"(?:非|不|无)\s*双休", s)


def _pick(seed, options):
    """按企业名稳定挑一种说法：同一家企业每次构建都得到同一句。"""
    if not options:
        return ""
    s = str(seed or "")
    return options[sum(ord(ch) for ch in s) % len(options)]


def dynamic_gaps(c, llm_row, booth, profile=None):
    """按这家企业真实缺什么生成 gaps，取代模型那 6 种模板。

    问句优先引用 JD 原文里的具体证据：薪资数字、经验年限、学历门槛、专业栏、
    双休条数、展位人数、意向城市。任何一项取不到（字段为「未知」/占位词/
    没采到）就退回 ASK 模板，绝不把空缺念成「0 年经验」「薪资未知」；
    用户没填专业/学历时不臆断，问句里也不出现「你是应届」以外的身份假设。
    每条问句还要过常识门：公告已经写明的事（单城、唯一专业、写着税前）
    不再问；画像和企业只有一边有值时，不硬凑联动问句。
    """
    profile = profile or {}
    g = []
    jobs = _clean_jobs(c.get("jobs"))
    _roster_only = _roster_name_only(c)
    _titles = [str(t).strip() for t in (llm_row.get("matched_jobs") or []) if _ok(t)]
    _rel = _pick_jobs(jobs, _titles)
    _job = ("、".join(_titles[:2])
            or "、".join(x for x in (_ok(j.get("title")) for j in _rel) if x))
    _major = str(profile.get("major") or "").strip()
    _name_key = c.get("name") or ""

    def put(kind, why, conf, q=None):
        ctx = {"job": _job or "对口",
               "company": c.get("name", "贵司"),
               "city": c.get("city", "未知"), "industry": c.get("industry", "未知")}
        g.append({"kind": kind, "why": why, "confidence": conf,
                  "question": q if q else ASK[kind].format(**ctx)})

    if not jobs:
        # 推断企业的问句由下面 inferred 分支生成（带行业/岗位名），这里不重复占位
        if llm_row.get("state") != "inferred":
            put("岗位", "网上未查到岗位记录", 0.3)
        put("证据", "没有今年的招聘公告可核对", 0.3)
    if c.get("nature") in ("未知", "", None):
        put("性质", "nature 字段未采到", 0.2)
    _bg_wcs = _norm_city_list(c.get("work_cities"))
    _wcs = [] if _roster_only else list(_bg_wcs)
    _job_scope_title, _job_cities = "", []
    for _j in _rel:
        _jcs = _job_city_list(_j)
        if _jcs:
            _job_scope_title = _ok(_j.get("title"))
            _job_cities = _jcs
            break
    if c.get("city") in ("未知", "", None):
        q = None
        if len(_wcs) == 1:
            q = ("公告写工作地「%s」；问是不是就在这常驻、"
                 "会不会外派或驻场？" % _wcs[0])
        elif _wcs:
            q = _pick(_name_key, [
                "公告写工作地「%s」；问「%s」具体在哪个城市？"
                % ("、".join(_wcs[:3]), _job or "这个岗"),
                "公告列了 %d 个城市（%s）；问「%s」这岗定在哪个？"
                % (len(_wcs), "、".join(_wcs[:3]), _job or "这个岗"),
            ])
        if not _job_cities:
            put("城市", "city 字段未采到", 0.2, q=q)
    elif not V2.normalize_city(c.get("city"))[0]:
        q = None
        if len(_wcs) == 1:
            q = "公告写工作地「%s」；问是不是就在这常驻、会不会外派或驻场？" % _wcs[0]
        elif _wcs:
            q = _pick(_name_key, [
                "公告列了「%s」几个工作地；问主要在哪、会被分到哪个？"
                % "、".join(_wcs[:4]),
                "公告的工作地是「%s」；问实际常驻哪个城市？" % "、".join(_wcs[:3]),
            ])
        if not _job_cities:
            put("城市", "city 抽取异常（%s）" % str(c.get("city"))[:18], 0.2, q=q)
    if c.get("industry") in ("未知", "", None):
        put("行业", "industry 字段未采到", 0.2)
    if jobs:
        # 2026-12-04：只看「关注岗位」有没有薪资，不再要求全公司全岗都缺。
        # 学生关心的是他去问的那两个岗，不是这家企业所有岗的覆盖率。
        salary_titles = llm_row.get("salary_titles") or llm_row.get("matched_jobs") or []
        relevant_jobs = [j for j in jobs if j.get("title") in salary_titles]
        if ((salary_titles and not relevant_jobs) or
                (relevant_jobs and any(not _has_salary(j) for j in relevant_jobs)) or
                (not relevant_jobs and all(not _has_salary(j) for j in jobs))):
            _paid = next((j for j in (relevant_jobs or jobs) if _has_salary(j)), None)
            q = None
            if _paid and _job:
                _t, _s = _ok(_paid.get("title")), _sal_quote(_paid.get("salary"), profile.get("degree"))
                q = _pick(_name_key, [
                    "公告里「%s」写「%s」；问「%s」是不是同一档？" % (_t, _s, _job),
                    "「%s」公告给到「%s」；问同批其他对口岗是不是也这个水平？"
                    % (_t, _s),
                ])
            put("薪资", ("本场名单仅列岗位名称，未提供招聘薪酬，需现场核实"
                         if _roster_only else "关注岗位的招聘薪酬仍需核实"),
                0.2, q=q)
        # 画像 × 公告：你把薪酬列为现场重点，公告也已经给出了数字 → 别再问
        # 「多少」（公告已答），改问这个数的口径。原文自己写了「税前/到手/
        # 含绩效」就不问了，免得问一句公告已写明的话（常识门，2026-12-12）。
        if (llm_row.get("state") != "inferred"
                and "salary" in (profile.get("field_priorities") or ())
                and _titles and not any(x["kind"] == "薪资" for x in g)):
            # 只引用「命中岗」自己的薪资；miss 企业拿来别的岗数字，学生去问
            # 「这个数含不含绩效」是不成立的（常识门）。
            _paid_js = [j for j in relevant_jobs if _has_salary(j)]
            if _paid_js:
                _t, _s = _ok(_paid_js[0].get("title")), _sal_quote(
                    _paid_js[0].get("salary"), profile.get("degree"))
                if _t and _s and not re.search(r"税前|税后|到手|含绩效|不含绩效", _s):
                    q = _pick(_name_key, [
                        "公告里「%s」写「%s」；问是税前还是到手、绩效/加班费怎么算？"
                        % (_t, _s),
                        "「%s」给到「%s」；问这个数含不含绩效、试用期打几折？"
                        % (_t, _s),
                    ])
                    put("薪资", "公告已披露薪资，你在意的是口径", 0.15, q=q)
                elif _t and not _s:
                    q = ("公告按学历分档写了薪资；问%s学历按哪一档、范围怎么定？"
                         % (str(profile.get("degree") or "").strip() or "你的"))
                    put("薪资", "公告薪资按学历分档，你的学历未列明", 0.15, q=q)
        if all(_hc_missing(j.get("headcount", "未知")) for j in jobs):
            _hc = _ok((booth or {}).get("headcount"))
            try:
                # 「0 人」等于没写，别念给学生
                if float(str(_hc).replace(",", "").rstrip("人")) <= 0:
                    _hc = ""
            except ValueError:
                pass  # 非数字（如「若干」）按原文引用
            _hc_show = re.sub(r"\s*人\s*$", "", str(_hc or "")).strip()
            q = None
            if _hc_show and _job:
                q = _pick(_name_key, [
                    "展位信息写招 %s 人；问「%s」这个岗分几个名额？" % (_hc_show, _job),
                    "展位写总招 %s 人；问「%s」占其中几个？" % (_hc_show, _job),
                ])
            put("人数", "岗位记录里招聘人数全为未知", 0.3, q=q)
        _duty_pool = _rel or jobs
        if _roster_only:
            q = None
            if len(_titles) >= 2:
                q = ("本场名单只列了「%s」和「%s」两个岗名、没写职责；"
                     "问这两个岗具体做什么、怎么分工？" % (_titles[0], _titles[1]))
            put("职责", "本场名单仅列岗位名称，未提供岗位职责", 0.4, q=q)
        elif _duty_pool and all("职责：未知" in str(j.get("requirements", ""))
                                for j in _duty_pool):
            q = None
            if len(_titles) >= 2:
                q = ("公告只列了「%s」和「%s」两个岗名、没写职责；"
                     "问这两个岗具体做什么、怎么分工？" % (_titles[0], _titles[1]))
            put("职责", "岗位描述缺职责原文", 0.4, q=q)
        if all("招聘阶段：未知" in str(j.get("requirements", "")) for j in jobs):
            put("阶段", "未标注校招 / 社招", 0.4)
    # 作息：数本家岗位原文里「双休」的出现次数，别再写死 0/277（换名单后就不成立了）
    _rest = sum(1 for j in jobs if _confirmed_shuangxiu(j.get("requirements")))
    q = None
    if _roster_only:
        q = _pick(_name_key, [
            "本场名单只列了 %d 个岗名、没写作息；问是不是全岗双休、周末要不要加班？"
            % len(jobs),
            "本场名单未提供作息信息；问是双休还是大小周、加班费怎么算？",
        ])
        put("作息", "本场名单仅列岗位名称，未提供作息/双休信息", 0.2, q=q)
    elif jobs:
        if not _rest:
            q = _pick(_name_key, [
                "公告里 %d 个岗都没写双休；问是不是全岗双休、周末要不要加班？"
                % len(jobs),
                "公告里 %d 个岗都没写双休；问是双休还是大小周、加班费怎么算？"
                % len(jobs),
            ])
        elif _rest >= len(jobs):
            q = _pick(_name_key, [
                "公告里 %d 个岗都写了双休；问旺季周末要不要加班、加班费怎么算？"
                % _rest,
                "公告写双休；问转正后是否一直双休、周末加班多不多？",
            ])
        else:
            q = _pick(_name_key, [
                "公告里 %d/%d 个岗写了双休；问没写的岗是不是也双休？"
                % (_rest, len(jobs)),
                "公告里 %d/%d 个岗写了双休；问是不是全岗双休、周末要不要加班？"
                % (_rest, len(jobs)),
            ])
        put("作息", "公开 JD 中「双休」出现 %d/%d" % (_rest, len(jobs)), 0.2, q=q)
    else:
        put("作息", "无岗位原文可核对作息/双休信息", 0.2, q=None)
    if llm_row.get("state") == "inferred":
        _ind = _ok(c.get("industry"))
        q = None
        if _roster_only:
            q = _pick(_name_key, [
                "本场名单列有「%s」岗；问具体做什么、今年招几个、有什么要求？"
                % (_job or "相关"),
                "本场名单只列岗位名称；问「%s」是否招应届、方向和名额怎么定？"
                % (_job or "相关岗位"),
            ])
            put("岗位", "本场名单仅列岗位名称，方向与要求需现场确认", 0.3, q=q)
        else:
            if _ind:
                q = _pick(_name_key, [
                    "网上没查到公告；按「%s」行业推断可能招「%s」，问今年实际招哪些岗、招几个？"
                    % (_ind, _job or "对口岗位"),
                    "公告只到行业层（%s），没看到具体岗位；问「%s」今年招不招、几个名额？"
                    % (_ind, _job or "对口岗位"),
                ])
            put("岗位", "岗位为模型推断，需现场确认", 0.3, q=q)
    # —— JD 证据驱动的缺口：只在 hit 且素材齐全时出现 ——
    if llm_row.get("state") == "hit" and _rel:
        # 经验年限卡边由 advice_q 的 C2 负责（同一场景不留两套入口），这里不重复。
        _edu = _deg_level(profile.get("degree") or profile.get("grade"))
        if _edu:
            for j in _rel:
                _need = _jd_degree(j.get("requirements"))
                if _need and _DEG.get(_need, 0) > _edu:
                    _name = _ok(j.get("title")) or "这份公告"
                    _me = _DEG_NAME.get(_edu, "")
                    q = _pick(_name_key, [
                        "公告里「%s」写「%s及以上」；你是%s，问这个岗是否接受%s、有没有%s岗？"
                        % (_name, _need, _me, _me, _me),
                        "「%s」公告要求「%s及以上」；问%s背景是否也考虑、能否放宽？"
                        % (_name, _need, _me),
                    ])
                    put("学历", "公告学历门槛高于你的学历", 0.4, q=q)
                    break
        # 写了年限的社招由 advice_q 的 C2 问；这里只补「标了社招、没写年限」的缺口。
        _social = [j for j in _rel
                   if "招聘阶段：社招" in str(j.get("requirements") or "")
                   and not advice_q.EXP_YEARS.search(str(j.get("requirements") or ""))]
        _campus = [j for j in _rel
                   if "招聘阶段：校招" in str(j.get("requirements") or "")]
        if _social and not _campus:
            _name = _ok(_social[0].get("title")) or "这份公告"
            q = _pick(_name_key, [
                "公告里「%s」标的是社招；问应届生是否也能投、有没有校招名额？" % _name,
                "「%s」公告写社招；问应届能不能投、今年校招有没有同方向岗位？" % _name,
            ])
            put("阶段", "公告标注社招", 0.4, q=q)
        for j in _rel:
            _ms = _jd_majors(j.get("requirements"))
            if not _ms or not _major:
                continue
            _name = _ok(j.get("title")) or "这份公告"
            _shown = "、".join(_ms[:3])
            if _major in "、".join(_ms):
                # 专业栏只写了你这一类、且没别的专业：公告已经答了，不用再问。
                # 列了多种专业才值得问「单列还是并到研发大类」（常识门）。
                if len(_ms) < 2:
                    continue
                q = _pick(_name_key, [
                    "公告里「%s」专业栏写「%s」；问这条线今年是否单列、招几个？"
                    % (_name, _shown),
                    "「%s」专业栏含你的方向（%s）；问是单列招聘还是并到研发大类？"
                    % (_name, _shown),
                ])
                put("专业", "公告专业栏已含你的方向，确认招聘线颗粒", 0.25, q=q)
            else:
                if any(g in _major for g in advice_q.GENERIC_MAJORS):
                    continue  # 万金油专业 × JD 专业由 advice_q 的 A2 负责
                q = _pick(_name_key, [
                    "公告里「%s」专业栏写「%s」，你是%s；问这个岗是否也收%s？"
                    % (_name, _shown, _major, _major),
                    "「%s」公告专业写「%s」；问%s方向是否也考虑、有无相近岗？"
                    % (_name, _shown, _major),
                ])
                put("专业", "公告专业栏未含你的专业", 0.45, q=q)
            break
    # —— 城市问句：岗位原文 > 企业招聘资料；企业所在地只作背景 ——
    # 多城短问不再罗列前四个城市：按完整规范化列表判断目标是否在列，没填意向
    # 只问该岗实际在哪些城市招；企业所在地不能念成岗位已确认城市。
    _vals = profile.get("values") if isinstance(profile.get("values"), dict) else {}
    _tri = profile.get("tri_weights") if isinstance(profile.get("tri_weights"), dict) else {}

    def _weight_on(k):
        if k in _tri:
            try:
                return float(_tri.get(k) or 0) > 0
            except (TypeError, ValueError):
                return False
        try:
            return float(_vals.get(k) or 0) > 0
        except (TypeError, ValueError):
            return False

    _region = (_norm_city_token(profile.get("region"))
               if profile.get("region_explicit") else "")
    _home = (_norm_city_token(profile.get("home_city"))
             if _ok(profile.get("home_city")) else "")
    _home_selected = bool(profile.get("home_selected")) or _weight_on("home")
    if _region:
        _want, _tag = _region, "你的意向城市"
    elif _home and _home_selected:
        _want, _tag = _home, "离家近"
    else:
        _want, _tag = "", ""
    _anchor = _ok(_job_scope_title) or _job or "对口岗"
    _prev = next((x for x in g if x["kind"] == "城市"), None)
    _q_city, _why_city, _city_answered = None, "", False
    if _job_cities:
        _shown = "、".join(_job_cities)
        if len(_job_cities) == 1:
            _jc = _job_cities[0]
            if not _want or _want == _jc:
                _city_answered = True
            else:
                _q_city = ("岗位原文写的工作地点是「%s」；你意向%s，"
                           "问这个岗是否只面向%s？" % (_jc, _want, _jc))
                _why_city = "岗位原文写明单城，与画像意向城市不同"
        elif _want and _want in _job_cities:
            _q_city = _pick(_name_key, [
                "岗位原文写的工作地点包括「%s」；问签约时能不能直接确定在%s？"
                % (_shown, _want),
                "「%s」这个岗在几个城市都有工作地；问%s这边名额单列吗、"
                "什么时候能确定分到%s？" % (_anchor, _want, _want),
            ])
            _why_city = "岗位原文多城且含意向城市，问能否确定"
        elif _want:
            _q_city = _pick(_name_key, [
                "岗位原文写的工作地点是「%s」；你意向%s，问「%s」在%s有机会吗？"
                % (_shown, _want, _anchor, _want),
                "这个岗原文写的工作地是「%s」；问想去%s的话有没有机会？"
                % (_shown, _want),
            ])
            _why_city = "岗位原文多城但未列意向城市，问机会不断言"
        else:
            _q_city = _pick(_name_key, [
                "岗位原文写了多个工作地；问「%s」这次在哪些城市招、怎么分配？" % _anchor,
                "岗位原文列了 %d 个工作地；问「%s」最终怎么分配城市？"
                % (len(_job_cities), _anchor),
            ])
            _why_city = "岗位原文多城，问实际招聘城市与分配"
    elif _roster_only:
        if _want:
            if _want in _bg_wcs:
                _q_city = _pick(_name_key, [
                    "企业招聘资料提到%s；问这次「%s」在%s招吗？" % (_want, _anchor, _want),
                    "这次「%s」在%s有机会吗？" % (_anchor, _want),
                ])
                _why_city = "本场名单仅列岗名，问目标城市本次是否招聘"
            else:
                _q_city = _pick(_name_key, [
                    "这次「%s」在%s有机会吗？" % (_anchor, _want),
                    "本场名单只列了「%s」；问这次在%s有没有招聘机会？" % (_anchor, _want),
                ])
                _why_city = "本场名单仅列岗名，问意向城市机会"
        elif len(_bg_wcs) >= 2:
            _q_city = "本场名单未写工作城市；问「%s」这次在哪些城市招？" % _anchor
            _why_city = "本场名单仅列岗名，企业招聘资料含多城"
    elif _wcs and _want:
        if _want in _wcs:
            if len(_wcs) >= 2:
                _q_city = _pick(_name_key, [
                    "企业招聘资料提到%s；问这次「%s」在%s有没有名额、能不能定到%s？"
                    % (_want, _anchor, _want, _want),
                    "这次「%s」在%s招吗？问能不能直接定到%s（%s）？"
                    % (_anchor, _want, _want, _tag),
                ])
                _why_city = "企业招聘资料多城且含意向城市，问本次名额与确定"
            else:
                _city_answered = True
        else:
            _q_city = _pick(_name_key, [
                "企业招聘资料未列%s；想去%s（%s）的话，「%s」有没有调配或外派机会？"
                % (_want, _want, _tag, _anchor),
                "企业招聘资料提到的城市没写%s；想去%s（%s）的话，"
                "「%s」有没有调配机会？" % (_want, _want, _tag, _anchor),
            ])
            _why_city = "企业招聘资料未列意向城市，问机会不承诺调配"
    elif _wcs and len(_wcs) >= 2 and _prev is None:
        _q_city = _pick(_name_key, [
            "企业招聘资料提到多个工作城市；问「%s」这次在哪些城市招、城市怎么分配？"
            % _anchor,
            "企业招聘资料列了 %d 个工作城市；问「%s」具体在哪些城市招？"
            % (len(_wcs), _anchor),
        ])
        _why_city = "企业招聘资料多城，未填意向只问实际城市"
    if _city_answered:
        if _prev:
            g.remove(_prev)
    elif _q_city:
        if _prev:
            # 城市字段本身有缺口时，用这条更具体的短问替换兜底模板
            _prev["question"] = _q_city
            _prev["why"] += "；" + _why_city
        else:
            put("城市", _why_city, 0.35, q=_q_city)
    # 去重（同 kind 保留置信度更低的，因为更该问）
    seen = {}
    for x in g:
        if x["kind"] not in seen or x["confidence"] < seen[x["kind"]]["confidence"]:
            seen[x["kind"]] = x
    return list(seen.values())


def score_parts(c, W, profile):
    """v10：五项逐项算分；未知不计入分母，绝不填最低档。
    城市/企业类型/行业按用户排名给值；命中多类取用户最看重的那类（最高值）。
    规模与行业地位客观分档，不问用户；离家近含邻省 0.6。"""
    vals = {}

    # —— 城市 / 离家近：都按「全部工作城市」取最优，与页面 calcOne 的 workCities 一致 ——
    # 校招公告常写多个工作地（如 上海/天津/南京），只认主城市会把同一家企业算低。
    # 「未知」不能当城市用：以前它被带进 wcs，导致 city 维算不出（被移出分母），
    # 而 home 维又拿「未知」算出个 0.3 —— 同一份缺失数据两套处理，属于 bug。
    wcs = [x for x in (c.get("work_cities") or [])
           if x and str(x).strip() not in ("", "未知")]
    _c0 = str(c.get("city") or "").strip()
    if not wcs and _c0 and _c0 != "未知":
        wcs = [_c0]
    cr = profile.get("city_rank") or dict(R.CITY_RANK_DEFAULT)
    best = None
    for cc in wcs:
        for cat in R.city_categories(cc):
            if cat in cr and (best is None or cr[cat] < best[1]):
                best = (cat, cr[cat], cc)
    if best:
        best_cat, best_rank, best_city = best
        v = R.rank_value(best_rank, len(R.CITY_CATS))
        vals["city"] = (v, "工作城市 %s 命中「%s」(你的第%d优先)" % (best_city, best_cat, best_rank))
    else:
        vals["city"] = (0.0, "工作城市未查到，本项记 0")

    # —— 离家近：同城 / 同省 / 邻省 / 其他，多城市取最近 ——
    home = profile.get("home_city")
    if home and wcs:
        best_h = None
        for cc in wcs:
            hp = R.CITY_PROVINCE.get(cc)
            hhp = R.CITY_PROVINCE.get(home)
            if cc == home:
                v = 1.0
            elif hp and hhp and hp == hhp:
                v = 0.8
            elif hhp and hp and hp in R.ADJ_PROVINCES.get(hhp, []):
                v = 0.6
            else:
                v = 0.3
            if best_h is None or v > best_h[0]:
                best_h = (v, cc)
        vals["home"] = (best_h[0], "离家最近的工作地 %s / 家乡 %s" % (best_h[1], home))
    else:
        vals["home"] = (0.0, "无有效工作城市，离家无法计算，本项记 0")

    # —— 企业类型：直接用画像对「央企/国企/民企/外企/事业单位」的真实排序 ——
    # 2026-11-15 修 bug：以前把 nature 归一成「国央企」三桶再去查画像键，
    # 而画像键是央企/国企/事业单位 5 档 → 桶名查不到，24 家国企央企事业单位整维丢失；
    # 民企则按 3 档算（rank 3 of 3 = 0.4），实际是 5 档第 3（0.7）→ 全体低估 4.5 分。
    ctr = profile.get("company_type_rank") or dict(R.COMPANY_TYPE_RANK_DEFAULT)
    nat = str(c.get("nature") or "").strip()
    if nat in ctr:
        v = R.rank_value(ctr[nat], len(ctr))
        vals["company_type"] = (v, "性质 %s（你的第%d优先）" % (nat, ctr[nat]))
    elif nat and nat != "未知":
        # 混合所有制等未进排序的写法：按末档，不臆造优先
        vals["company_type"] = (R.rank_value(len(ctr) + 1, len(ctr) + 1),
                                "性质 %s（不在你的排序内，按末档）" % nat)
    else:
        vals["company_type"] = (0.0, "企业性质未查到，本项记 0")

    # —— 行业：对口是硬约束，这里只做排序偏好（不在列表内给中性地板分）——
    ind = c.get("industry")
    ir = profile.get("industry_rank") or dict(R.INDUSTRY_RANK_DEFAULT)
    n_ind = len([k for k in R.INDUSTRY_RANK_DEFAULT])
    if ind and ind in ir:
        v = R.rank_value(ir[ind], n_ind)
        vals["industry"] = (v, "行业 %s(你的第%d优先)" % (ind, ir[ind]))
    else:
        vals["industry"] = (0.4, "行业 %s（不在你的偏好排序内）" % ind)

    # —— 规模 / 行业地位：客观分档，不问用户 ——
    # '未知' 以前会被 or 短路掉、根本不走推断（14 家非企业主体就这样丢了一整维）
    st = str(c.get("scale_tier") or "").strip()
    if st not in R.SCALE_TIERS:
        st = R.classify_scale(c.get("nature"), c.get("name", ""), c.get("industry"))
    if st in R.SCALE_TIERS:
        vals["scale"] = (R.SCALE_TIERS[st], "规模档 %s（体制/上市/集团客观判定）" % st)
    else:
        vals["scale"] = (0.0, "规模档无法判定，本项记 0")

    # —— 行业地位 / 成长性：读增补档案合并后的档位 ——
    # 用户口径：**榜单里没有的就是 0**，不给中性底板分。
    # 2026-11-15 修 bug：以前非企业主体「跳过该维 → pool 不含其权重 → 按其余维度归一」，
    # 结果只有 2~3 维的企业（#85/#86）用 25 分池归一，34 分其实等于「两维平均 34」，
    # 与 7 维满池的企业分数不可比。现在一律记 0、留在分母，只在依据里写明原因。
    _ne = int(c.get("non_enterprise") or 0)
    rt = str(c.get("rank_tier") or "").strip()
    if rt in R.INDUSTRY_STATUS_TIERS:
        vals["industry_status"] = (R.INDUSTRY_STATUS_TIERS[rt],
                                   "行业地位 %s（第三方榜单 / 500强）" % rt)
    elif _ne:
        vals["industry_status"] = (R.INDUSTRY_STATUS_FLOOR,
                                   "非企业主体（学校/党政/事业单位），无第三方榜单，本项记 0")
    else:
        vals["industry_status"] = (R.INDUSTRY_STATUS_FLOOR, "无公开榜单数据，本项记 0")

    gt = str(c.get("growth_tier") or "none").strip()
    if gt in R.GROWTH_TIERS:
        vals["growth"] = (R.GROWTH_TIERS[gt], "成长性 %s" % gt)
    elif gt == "unknown":
        vals["growth"] = (R.GROWTH_FLOOR, "成长性未查到（记 0，不臆造）")
    elif _ne:
        vals["growth"] = (R.GROWTH_FLOOR,
                          "非企业主体，无成长类榜单，本项记 0")
    elif R.GROWTH_ENABLED:
        vals["growth"] = (R.GROWTH_FLOOR, "无成长性数据，本项记 0")
    else:
        vals["growth"] = (0.0, "无成长性数据（本项不计分，权重已回填其他维度）")

    # 分母恒为画像权重总和：漏掉的维度按 0 分计入，**不再归一放大**。
    total = sum(W.values()) or 100
    out = []
    for k, w in ((d["id"], W.get(d["id"], 0)) for d in R.DIMENSIONS):
        v, basis = vals.get(k, (0.0, "本项无数据，记 0"))
        out.append({"id": k,
                    "name": next(x["name"] for x in R.DIMENSIONS if x["id"] == k),
                    "value": _round(v, 2), "weight": w,
                    "contribution": _round(w / total * v * 100, 1), "basis": basis})
    return {"score": _round(sum(x["contribution"] for x in out), 1),
            "effective_weight": _round(total, 1),
            "parts": out, "pool": _round(total, 1)}


INDUSTRY_OK = {
    "金融": ["研究", "量化", "投行", "风控", "财富", "理财", "交易", "证券", "基金",
             "金融", "顾问", "结算", "稽核", "数据", "分析"],
    "IT": ["研发", "算法", "开发", "数据", "软件", "硬件", "测试", "产品", "工程师",
           "系统", "AI", "运维", "分析"],
    "制造": ["供应链", "工艺", "生产", "质量", "设备", "采购", "物流", "计划",
             "制造", "机械", "电气", "项目", "分析"],
    "建筑": ["工程", "造价", "项目", "设计", "施工", "监理", "建筑", "管理"],
    "教育": ["教研", "教师", "教务", "培训", "编辑", "课程", "学术", "运营"],
    "医药": ["研发", "临床", "注册", "医药", "生物", "质量", "数据", "医学", "分析"],
    "能源": ["工程", "运行", "项目", "技术", "储能", "电力", "安全"],
    "消费": ["销售", "市场", "运营", "品牌", "产品", "供应链", "零售"],
    "未知": [],
}


# 工商信息页（爱企查 / 企查查 / 天眼查 / 启信宝 / 国家企业信用公示）。
# 这些页面能查到企业名称、经营范围、注册地址，但**不是招聘公告**：
# 从上面抓来的「岗位名」只是经营范围或简介里的词，不等于这家在招这个岗。
# 中建一局曾凭 aiqicha 工商页拿到 state=hit / trust=high，页面显示「真实 JD 命中」，
# 实际没有任何招聘原文。这里统一按来源域名挡一次，不删企业、不清岗位，
# 只降证据等级、改成推断待核实，让「有真实 JD」这组名副其实。
_NON_JD_HOSTS = ("aiqicha.baidu.com", "qcc.com", "tianyancha.com",
                 "qixin.com", "11315.com", "gsxt.gov.cn")


def _is_non_jd_source(c):
    """证据 URL 指向工商信息页（不是招聘公告）时为真。"""
    u = str(c.get("source") or "").lower()
    return any(h in u for h in _NON_JD_HOSTS)


def audit(c, m, all_titles=None, by_title=None):
    """企业端事实校验：把模型结论与企业真实 JD / 行业 / 全库岗位名对一遍。"""
    notes, trust = [], "high"
    all_titles = all_titles or {}
    jobs = _clean_jobs(c.get("jobs"))
    titles = {j.get("title", "") for j in jobs}
    ind = c.get("industry", "未知")
    _roster_only = _roster_name_only(c)
    _source_name = "本场名单岗位" if _roster_only else "真实 JD"

    if _is_non_jd_source(c) and titles:
        notes.append("岗位记录来自工商信息页（非招聘公告），只作线索，请现场核实是否真招")
        if trust == "high":
            trust = "medium"

    if jobs and m["matched_jobs"]:
        hit = [t for t in m["matched_jobs"] if t in titles]
        if not hit:
            notes.append("模型给出的岗位均不在该企业 %d 个%s中（疑似串批次）"
                         % (len(titles), _source_name))
            trust = "low"
        elif len(hit) < len(m["matched_jobs"]):
            notes.append("部分岗位名不在该企业%s中" % _source_name)
            trust = "medium"
        # 串批次检测：岗位名出现在别家 JD、却不在本家
        for t in m["matched_jobs"]:
            if t and t not in titles and t in all_titles:
                owners = (by_title or {}).get(t, set())
                if owners and c.get("name") not in owners:
                    notes.append("岗位名「%s」出现在其他企业%s中，疑似串用"
                                 % (t[:16], "名单" if _roster_only else " JD "))
                    trust = "low"
                    break

    if ind not in ("未知", "") and m["reason"]:
        for other, key in (("IT行业", "IT"), ("互联网行业", "IT"),
                           ("金融行业", "金融"), ("制造业", "制造"),
                           ("教育行业", "教育")):
            if other in m["reason"] and key != ind:
                notes.append("模型理由提到「%s」，但企业端 industry=%s" % (other, ind))
                trust = "low"
                break

    if m["state"] == "inferred":
        ok = INDUSTRY_OK.get(ind, [])
        if ok and m["matched_jobs"] and not any(any(k in t for k in ok) for t in m["matched_jobs"]):
            notes.append("推断岗位与 %s 行业常见岗位不太吻合，请优先现场确认" % ind)
            if trust != "low":
                trust = "medium"
        if not jobs and not _roster_only:
            notes.append("岗位为按行业推断，不是企业公开事实")
            if trust == "high":
                trust = "medium"

    return trust, notes


_TITLE_NOISE = ("实习生", "岗位", "职位", "岗", "校招", "春招", "秋招", "招聘")
_TITLE_RE_MJ = re.compile(r"mj\d+")
_TITLE_RE_GRAD = re.compile(r"(?:20\d{2})?届")


def _norm_title(s):
    """岗位名归一化，用于判断「模型给的叫法」与「企业 JD 原文」是否同一个岗。"""
    t = str(s or "").lower()
    t = _TITLE_RE_MJ.sub("", t)
    t = re.sub(r"[^0-9a-z\u4e00-\u9fa5]", "", t)
    for w in _TITLE_NOISE:
        t = t.replace(w, "")
    t = _TITLE_RE_GRAD.sub("", t)
    t = re.sub(r"\d+", "", t)
    return t


def _dedup(seq):
    """保序去重。企业岗位表里同名岗位常有重复行（金田「工艺工程师/主管/经理」两条），
    同一岗位可能同时命中多个意向（睿创「品质」），展示前必须去重。"""
    out, seen = [], set()
    for x in seq or []:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _same_title(a, b):
    """同一岗位的不同写法（业务运营岗（代销方向） vs 业务运营（代销方向）-27届秋招(MJ003064)）。

    只放宽「写法差异」，不放宽「凭空编造」：要求归一化后完全相等，或一方包含另一方
    且长度比 ≥0.6、较短一方至少 4 字。
    """
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if len(na) < 4 or len(nb) < 4:
        return False
    if na in nb or nb in na:
        return min(len(na), len(nb)) / max(len(na), len(nb)) >= 0.6
    return False


def _limit_to_kept(jobs, real):
    """「命中岗位」只列主营复核后仍有效的对（2026-11-17 用户要求）。

    matched_jobs 里可能还留着已被撤下的岗位名——琥崧那行就是「命中岗位：材料研发
    工程师、工艺工程师」，复核行却写「撤下 1 对」，两栏自相矛盾。real 是复检
    kept 之后的岗位名，以它为白名单收敛；用 _same_title 比，避免脱敏名
    （「（待现场确认：xxx）」）或写法差异把有效岗误删。
    收敛后为空说明一个都没留下，原样返回、交给调用方的降级分支处理，不在这里
    硬清空（否则 hit 行会没有命中岗位却仍留在 hit 组）。
    """
    if not real:
        return list(jobs)
    kept = [x for x in jobs if x and any(_same_title(x, t) for t in real)]
    return kept or list(jobs)


def hallucination_guard(c, m, trust, by_title):
    """v6 幻觉拦截：拦「岗位名」和「证据等级」，不拦「企业」。

    用户明确要求推断企业照常排序、现场一句话核实。所以这里绝不删企业、
    不降 priority，只做两件事：
      ① 岗位名：有 JD 却给了非本家岗位名、无 JD 却抄了别家岗位名、
         或推断岗位与该行业完全不吻合 -> 改成「待现场确认」，不念给 HR；
      ② 证据等级：无 JD 却被模型标成 hit（明确命中）-> 下调为 inferred，
         让「有真实岗位证据」这组名副其实。企业仍在队列里，只是换组。
    原文全部保留在 original_matched_jobs / original_state 供追溯。
    """
    # 只认真实岗位：大模型推断岗（job_source_kind=大模型推断）不是 JD 证据，
    # 否则补过推断岗的 0 真实岗企业会被误判「有 JD」，hit 不降级（2026-11-16）。
    titles = {j.get("title", "") for j in _clean_jobs(c.get("jobs"))}
    # 工商信息页不是招聘公告：即便上面挂着几条「岗位」，也不算真实 JD，
    # 否则 hit 组会混进「标成明确命中、点开却是工商页」的企业（中建一局那类）。
    has_jd = bool(titles) and not _is_non_jd_source(c)
    ind = c.get("industry", "未知")
    ok_words = INDUSTRY_OK.get(ind, [])
    bad, reasons, industry_warn = [], [], False
    for t in m["matched_jobs"]:
        if not t or any(_same_title(t, x) for x in titles):
            continue
        if has_jd:
            bad.append(t)
            reasons.append("有 JD 却给了不在本家 %d 条岗位记录里的岗位名" % len(titles))
        elif t in by_title and c.get("name") not in by_title[t]:
            bad.append(t)
            reasons.append("无 JD 却抄了其他企业 JD 里的岗位名")
        elif ok_words and not any(k in t for k in ok_words):
            industry_warn = True          # 只提示，不屏蔽：推断岗位正是要拿去现场问的
    bad = list(dict.fromkeys(bad))
    display = [("（待现场确认：%s）" % t[:14]) if t in bad else t
              for t in m["matched_jobs"]]
    ask = [t for t in m["matched_jobs"] if t not in bad] or ["对口岗位"]

    parts = []
    if bad:
        parts.append("已拦截 %d 个硬事实错误岗位名（%s）：%s" %
                     (len(bad), "、".join(x[:12] for x in bad[:3]),
                      "；".join(dict.fromkeys(reasons))[:110]))
    if industry_warn:
        parts.append("推断岗位与 %s 行业常见岗位不太吻合，现场优先确认即可" % ind)
    if trust == "low" and not bad:
        parts.append("模型结论与企业端事实对不上，请以现场问句为准")
    if not has_jd and m["state"] == "hit":
        if titles and _is_non_jd_source(c):
            parts.append("岗位记录只来自工商信息页、不是招聘公告，模型标「明确命中」依据不足，已下调为推断待核实")
        else:
            parts.append("企业端没有岗位记录，模型却标「明确命中」，已下调为推断待核实")
    if bad or trust == "low" or industry_warn or (not has_jd and m["state"] == "hit"):
        parts.append("本企业仍照常参与排序，现场问一句即可确认；没有就顺延")
    return {
        "action": "masked" if bad else ("flagged" if (trust == "low" or industry_warn) else "none"),
        "bad_jobs": bad, "display_jobs": display, "ask_jobs": ask,
        "note": "；".join(parts),
        "state_fix": (m["state"] == "hit" and not has_jd),
        "original_state": m["state"],
    }


_SOURCE_LABEL = {
    "社招信息": "社招信息（招聘平台）",
    # v17：联网搜到的岗位记录统一标 websearch（不再是「未知」）；
    # 早期「主营业务推测」已按用户口径在库里降为「未知」并清空岗位。
    "websearch": "websearch",
    # v18 两类「无具体岗」：走大模型按意向岗位判断的推断分支，不进有岗位文案
    "未知1": "未知1（有粗略业务描述）",
    "未知2": "未知2（联网检索无岗位）",
    "双选会名单": "本场双选会名单",
    "企业档案": "企业档案",
}


def source_class(company, jobs):
    """岗位信息来源分类，返回 (kind, 可读来源名)。

    kind='campus'：校招公告，岗位列表视为齐全 —— 里面没有对口岗位就判定不对口。
    kind='other' ：websearch / 社招 / 平台转载等，不保证齐全 —— 保留并提示现场确认。
    「未知」表示岗位信息已按未知处理（jobs 为空）；此时走 0 岗推断分支。
    没有整级来源标注时，用首条岗位的 source_url 域名给出可读来源名。
    """
    js = str(company.get("jobSource") or "").strip()
    if js == "校招公告":
        return "campus", "校招公告"
    if js == "双选会名单":
        return "roster", "本场双选会名单"
    if js == "企业档案":
        return "archive", "企业档案"
    if js and js != "未知":
        return "other", _SOURCE_LABEL.get(js, js)
    for j in (jobs or [])[:5]:
        u = str((j or {}).get("source_url") or "").lower()
        if not u:
            continue
        if "mp.weixin.qq.com" in u:
            return "other", "微信公众号推文"
        if any(k in u for k in ("51job", "zhaopin", "liepin", "zhipin", "boss")):
            return "other", "招聘平台"
        if any(k in u for k in (".edu.cn", "91job", "iguopin", "wllm", "bys")):
            return "other", "高校就业网 / 就业平台"
        return "other", "企业官网或公开页面"
    if "交付库" in str(company.get("jobEvidence") or ""):
        return "other", "交付库的官方 / 转载页面"
    return "other", "公开渠道汇总"


def load_dir_hint():
    """读 job_dir_hint 表 → {企业名: {岗位名: {"dirs": [簇], "cn": 中文}}}。

    这张表由 `_dir_fill.py` 预先算好（岗位方向按主营业务推定），好处是**学生打开
    页面时方向已经在那儿**，不需要现场问模型，也就没机会被模型的迎合倾向污染。
    表不存在 / 没跑过时返回 {}，调用方会退回按 `c.biz_scope` 现算（同一套词表，
    结果一致，只是多花几毫秒）。
    """
    out = {}
    try:
        con = sqlite3.connect(DB)
        for name, title, d, cn, alts in con.execute(
                "SELECT name,title,dir,dir_cn,alts FROM job_dir_hint"):
            if not d:
                continue
            out.setdefault(name, {})[title] = {
                "dirs": [d] + [x for x in str(alts or "").split("、") if x],
                "cn": cn or "", "src": "biz"}
        con.close()
    except Exception:
        return {}
    return out


def dir_hints_for(name, titles, biz_text, book=None):
    """给一家企业的岗位名准备方向表；表里没有的现算（同一套 job_direction）。"""
    book = book or {}
    per = book.get(name) or {}
    out = {}
    for t in titles or []:
        t = str(t or "").strip()
        if not t:
            continue
        h = per.get(t)
        if h:
            out[t] = h
            continue
        r = job_direction.resolve(t, biz_text)
        if r["dirs"]:
            out[t] = {"dirs": [c for c, _k in r["dirs"]], "cn": r["cn"],
                      "src": r["src"]}
    return out


# ----------------------------------------------------------- build() 的零件
#
# build() 原来 736 行，其中最大的一个 for 循环占 418 行。它是这个项目里
# 最典型的「改一行不知道会坏在哪」——但拆它也是风险最高的活：任何一点语义
# 变化，页面上的分数 / 命中 / 问句都会跟着变，而这类错误**不会报错**。
#
# 所以拆的规则只有一条：**整段搬进函数，一行逻辑都不改**。
# 唯一允许的改动是去掉 `_c` `_v` 这类下划线前缀（它们本来就是函数内私有的）。
# 注释原样跟着搬 —— 那些注释记的是踩过的坑，比代码本身值钱。
#
# 验收方式固定（`docs/改动守则.md` 第 5 条）：
#     PYTHONHASHSEED=0 python fair_bridge.py
# 连跑两遍、抹掉时间戳后 payload 逐字相同，才算搬对了：
#     python -X utf8 scratch/_payload_diff.py 旧.json 新.json


def _merge_sources(companies, enrich, v42):
    """把 145 家增补档案 / v4.2 的字段并进活库企业对象（原地改），返回来源计数。

    数据来源优先级：145 家增补档案（同名单、逐字同名）> v4.2（22 家重叠）。
    覆盖 4 个打分字段 + 两维档位 + 多城市；其余字段只作展示追加。
    被覆盖的旧值留在 _enrich_diff 里，页面/日志可逐条核对，改错能看见。
    """
    src_count = {"enrich": 0, "v42": 0}
    for name, c in companies.items():
        e = enrich.get(name)
        v = e or v42.get(name)
        if not v:
            continue
        src_count["enrich" if e else "v42"] += 1
        diff = {}
        for k in ("city", "nature", "scale_tier",
                  # 榜单/成长档位也是打分字段（无值即 0），必须带进 c
                  "rank_tier", "growth_tier",
                  # 多城市招聘：页面按 work_cities 取最优，后端必须同口径
                  "work_cities"):
            new = v.get(k)
            # 「未知」不是值：档案里 city/scale 的「未知」只是没查到，不能覆盖
            # 活库已查到的旧值（电科55所「贵阳」曾被档案「未知」冲掉 → 城市维
            # 全 0）。与 save_item 的「未知不覆盖有值」同一原则。
            if not new or str(new).strip() in ("", "未知"):
                continue
            old = c.get(k)
            if old and str(old) != str(new):
                diff[k] = [old, new]
            c[k] = new
        # 行业**不整表覆盖**：增补档案走工商门类口径（风电/光伏→制造、地产→建筑），
        # 本项目的 industry 是招聘/业务口径，整表覆盖会重演「华为 IT→制造」的错判。
        # 只补空值，原值保留；档案口径原样存 industry_raw 供展示与回溯。
        ind_new = (v.get("industry") or "").strip()
        if ind_new:
            c["industry_raw"] = ind_new
            if not (c.get("industry") or "").strip() or c.get("industry") == "未知":
                c["industry"] = ind_new
            elif c.get("industry") != ind_new:
                diff["industry(工商口径,仅展示)"] = [c.get("industry"), ind_new]
        # 行业码跟着企业走：匹配端查表要用它，页面「为什么对/不对口」也念它。
        # 只补空值，不覆盖活库里已有的码（人工确认优先）。
        for k in ("ind_code", "ind_conf", "ind_why"):
            if v.get(k) and not c.get(k):
                c[k] = v[k]
        c["non_enterprise"] = int(v.get("non_enterprise") or 0)
        c["data_src"] = v.get("_src") or ("v4.2" if not e else "v4-enrich-20261115")
        if diff:
            c["_enrich_diff"] = diff
    return src_count


def _apply_hard_constraints(companies, raw_profile):
    """v12（2026-11-13 用户要求）：硬约束过滤，返回 (企业, 被删清单, 解析结果)。

      ① 学生那句自由填空（「只要南京」「只看互联网」）由大模型解析成条件，
         不满足的企业**直接从名单里删除**，不是降权。
      ② 教培类企业默认剔除，学生明确表示「愿意考虑」才保留。
    过滤发生在后续所有计算之前，被删的企业不会出现在 rows 里。
    """
    conds = hard_filter.build_conditions(raw_profile, list(companies.values()))
    dropped = []
    if conds["hard"].get("mode") not in (None, "none") or conds["drop_training"]:
        keep = {}
        for name, c in companies.items():
            if conds["drop_training"] and hard_filter.is_training_biz(c):
                dropped.append({"name": name, "why": "教培类（学生未选择接受）",
                                "category": "hard_conflict"})
                continue
            if not hard_filter.match(c, conds["hard"]):
                dropped.append({"name": name,
                                "why": "不满足硬约束：" + (conds["raw_text"] or ""),
                                "category": "hard_conflict"})
                continue
            keep[name] = c
        companies = keep
    return companies, dropped, conds


def _drop_miss(companies, llm):
    """v15：岗位不对口的企业不进入榜单（不是降权，是直接删除）。

    只排除 llm_match 明确判定 state=miss 的；0 岗（没查到）与 inferred（推断待核实）
    一律保留，且**不降权、不顺延**：score 只衡量城市 / 性质 / 规模 / 行业地位等
    硬件条件，与「今年招什么岗」无关。0 岗只是没抓到岗位信息，不等于不招；
    只要按行业推断出了可能的岗位，高分就说明客观条件高度适配，应该优先去展位
    问一句碰运气，而不是先去找分数更低的企业（「没查到 ≠ 不招」是既有红线）。
    前提：这类企业的报告必须带「显著提示 + 现场提问」，把不确定性讲清楚。
    """
    miss_names = []
    keep_matched = {}
    for name, c in companies.items():
        # 未知1 / 未知2 一律不被旧画像的 miss 结论排除：它们没有具体岗位，
        # 「没查到 ≠ 不招」，必须交给匹配端大模型按当前意向岗位判断。
        if str(c.get("jobSource") or "") in ("未知1", "未知2"):
            keep_matched[name] = c
            continue
        if (llm.get(name) or {}).get("state") == "miss":
            miss_names.append(name)
            continue
        keep_matched[name] = c
    return keep_matched, miss_names


def _has_directed_jobs(jobs):
    """真实岗里有没有一个带方向的（管培生 / 储备干部 / 见习不算方向）。

    「校招公告里没有对口岗 → 这家不招这个方向」这条判断，前提是公告里
    **确实列了方向性岗位**。只有「管培生」的公告不构成证据：清单里根本没有
    方向可判，按这条整家排除等于把「信息缺失」当成「不招」。这种企业要留给
    推断岗去比 —— 2026-11-18 用户实测古茗（9 个岗全是管培）补了推断岗之后
    仍被 `campus_no_fit` 排掉，补库白做。
    """
    for j in (jobs or []):
        t = str(j.get("title") or "").strip()
        if t and not _is_generic_role(t):
            return True
    return False


def _drop_campus_unfit(companies, llm):
    """v17：来源是完整校招公告、却没查到对口岗位的企业 → 判定不对口，直接排除。

    校招公告的岗位列表视为齐全，里面都没有对口岗位就不用再去现场碰运气；
    其他来源（websearch / 社招 / 平台转载）不保证齐全，保留并在报告里如实说明。
    早期「主营业务推测」的岗位已在库里统一降为「未知」并清空，这类企业走 0 岗推断。
    """
    campus_names = []
    keep_src = {}
    for name, c in companies.items():
        # 只认真实岗位：推断岗不能当「校招公告岗位齐全」的证据，否则补过推断岗的
        # 企业会被误判「公告里没有对口岗」而整家排除（2026-11-16）。
        jobs = _clean_jobs(c.get("jobs"))
        if ((llm.get(name) or {}).get("state") == "inferred" and jobs
                and _has_directed_jobs(jobs)
                and source_class(c, jobs)[0] == "campus"):
            campus_names.append(name)
            continue
        keep_src[name] = c
    return keep_src, campus_names


def _index_titles(companies):
    """岗位名 → 有这个名字的企业集合。证据归属、幻觉校验都靠它。

    只索引真实岗位：推断岗进了索引，幻觉校验就会把模型编的岗位名
    「核对」成推断岗的名字，等于自己给自己作保（2026-11-16）。
    """
    by_title = {}
    for c in companies.values():
        for j in _clean_jobs(c.get("jobs")):
            by_title.setdefault(j.get("title", ""), set()).add(c.get("name", ""))
    return by_title


def _prefetch_fit(companies, llm, enrich, v42, profile):
    """业务判定预取（并发），返回 {企业名: fit_info}。

    原先是循环里逐家同步调模型：31 家 × 0.7~1.0s ≈ 30s，全压在首屏。
    这里先粗筛出「可能判 inferred」的企业，一次性并发判完；循环里改为查表。
    粗筛只多不少（宁可多算几家进缓存），最终是否采用仍由循环里的
    m_eff["state"] 决定，判定结果与串行逐家完全一致。
    """
    fit_rows = []
    for name, c in companies.items():
        if ((c.get("_fair_roster") or {}).get("allow_infer") is False):
            continue
        m0 = llm.get(name) or {}
        st0 = m0.get("state", "miss")
        if (st0 == "miss" and str(c.get("jobSource") or "") in ("未知1", "未知2")
                and not c.get("jobs")):
            st0 = "inferred"
        if st0 != "inferred":
            continue
        fit_rows.append({
            "name": name,
            "industry": c.get("industry", ""),
            "nature": c.get("nature", ""),
            "segment": (v42_view(enrich.get(name) or v42.get(name)) or {}).get("segment", ""),
            "scope": c.get("biz_scope", ""),
            "job_src": str(c.get("jobSource") or ""),
            "titles": [j.get("title", "") for j in _clean_jobs(c.get("jobs"))],
            "intended": list(profile.get("intended_jobs") or []),
        })
    if not fit_rows:
        return {}
    return fit_all(fit_rows, list(profile.get("intended_jobs") or []))


def _inferred_text(state, fit, fit_info, basis, fj, evsuf, jobs, js, src_label,
                   intended_ask):
    """推断企业那句「显著提示」正文。纯格式化，不碰任何数据。

    分三种口径：
      - 库里有岗位相关记录（websearch / 社招 / 平台转载）：如实说有 N 条
        记录、未查到对口证据、来源不保证齐全 → 按意向岗位建议现场确认。
      - 未知1 / 未知2（两类「无具体岗」）：匹配端一视同仁，由大模型按
        学生当前勾选的意向岗位挑出可能招的 X；判空就如实说关联较弱，
        绝不把假岗位或别的画像结论当成事实。
      - 其他 0 岗：中性兜底。
    校招公告来源且无对口岗位的企业已在过滤阶段直接排除。
    """
    # 「这家行业里对应的是哪类岗」——判 yes/ask 的依据都摊开给学生看。
    if state != "inferred":
        return ""
    if fit == "no":
        # 只说「这次别排队」，不说「人家不招」——0 岗 ≠ 不招仍是红线
        return ("%s。这个展位建议跳过——不是不招人，是方向与你不交叉。"
                % (basis or "主营在另一个领域"))
    if fit == "yes":
        # 方案一的结论来自「这类单位的岗位构成」，不是这家单位今年的招聘公告 ——
        # 必须写明来源，否则等于把模型的行业常识摆成企业的话。
        src = ("（岗位构成为模型按行业惯例所列，非该单位招聘公告）"
               if fit_info.get("mode") == "profile" else "")
        return ("%s%s%s%s。建议现场确认是否招%s。"
                % (_no_job_lead(jobs, js), basis or ("主营与「%s」方向有交叉" % fj),
                   evsuf, src, fj))
    if fit_info.get("mode") == "profile":
        # 方案一的 ask 只有一种原因：画像没列全（岗位数不够或写不出链条），
        # 不是「业务沾边但方向不明」。旧句「可能与 X 沾边」在党政机关上尤其
        # 别扭（组织部不会招自动化工程师），换成中性说法。
        return ("%s%s。建议现场问一句是否招%s。"
                % (_no_job_lead(jobs, js),
                   basis or "主营与意向是否交叉不好判断", fj))
    if jobs:
        return ("库里有 %d 条岗位相关记录（其中部分来自%s），"
                "没有与%s明确对得上的；%s%s。方向不确定，值得问一句。"
                % (len(jobs), src_label, intended_ask,
                   basis or "主营与意向只是沾边", evsuf))
    lead = ("企业档案未列出具体岗位原文；" if js == "企业档案" else
            "库里没有具体岗位公告，仅有粗略业务描述；" if js == "未知1"
            else "联网检索未取得该单位的具体岗位公告；")
    return ("%s%s%s。可能与%s沾边，建议问一句是否招。"
            % (lead, basis or "主营与意向只是沾边", evsuf, fj))


def _questions(gaps, W, state, fit, infer_text, ask_question, field_priorities=()):
    """现场提问列表：权重 × (1 - 证据可信度)，推断岗位固定排第一。
    field_priorities 是采集端问过的「现场想重点确认（薪酬/作息）」——学生点名
    要问的两项直接抬到前排，否则权重为 0 的维度会让这两条沉底（2026-12-12）。"""
    qs = []
    if state == "inferred":
        # 判 no 时不能还跟一句「现场问是否招 X」——前面刚说「建议跳过」，
        # 后面又问「招不招」，学生照问就等于把 no 又当成不确定。
        ask_suffix = (("（这个展位已按方向不交叉折叠；若还想确认，可问：" + ask_question + "）")
                      if fit == "no" else ("（现场问一句：" + ask_question + "）"))
        qs.append({"q": infer_text + ask_suffix,
                   "priority": 999, "infer": True, "kind": ""})
    _boost = {"薪资" if "salary" in field_priorities else "",
              "作息" if "schedule" in field_priorities else ""}
    for g in gaps:
        wmap = {"岗位": W["industry"], "行业": W["industry"], "职责": W["scale"],
                "阶段": W["scale"], "薪资": W["scale"], "人数": W["scale"],
                "城市": W["city"], "性质": W["company_type"], "作息": W["city"],
                "证据": W["scale"], "学历": W["scale"], "专业": W["scale"]}
        w = wmap.get(g["kind"], 10)
        if g["kind"] in _boost:
            w = max(w, 30)
        qs.append({"q": g["question"], "priority": round(w *
                   (1 - g["confidence"]), 1), "infer": False,
                   "kind": g["kind"], "why": g["why"]})
    qs.sort(key=lambda x: -x["priority"])
    return qs


def _hits_and_misses(matched_jobs, jobs):
    """命中 / 未对口两栏的展示清单（截断）+ 去重后的真实条数。

    命中岗位：以判定结果 matched_jobs 为准。
    旧写法是「在 JD 前 6 条里取交集」——排到第 7 位之后的命中会被整段吞掉，
    于是出现「对口理由写了 2 个岗位、命中岗位只显示 1 个」，两栏加起来也不等于
    判定结果（睿创微纳的「测试」排第 12 位就这样消失）。列表只做数量截断，
    并如实记录总数，页面据此标「等 N 个」，不再是悄悄少显示。
    """
    seen_h, hits_all = set(), []
    for t in matched_jobs:
        t = (t or "").strip()
        if t and t not in seen_h:
            seen_h.add(t)
            hits_all.append(t)
    hits = hits_all[:6]
    # 未对口：只作「这家还招别的什么方向」的示例，按 JD 原序取前 5 条，
    # 与命中互斥（同一岗位名不会同时出现在两栏）。
    seen_m, misses_all = set(), []
    for j in jobs:
        t = (j.get("title") or "").strip()
        if not t or t in seen_h or t in seen_m:
            continue
        seen_m.add(t)
        misses_all.append(t)
    misses = misses_all[:5]
    title_total = len({(j.get("title") or "").strip()
                       for j in jobs if (j.get("title") or "").strip()})
    return hits, hits_all, misses, misses_all, title_total


def _final_state_notes(m, m_eff, trust, check_notes, fbrow, dropped_jobs, dir_notes,
                       real, asks, level_blocked=None):
    """v7 现场核实回流 + 证据说明，返回 (最终状态, 可信度, 说明清单, 是否现场确认招)。

    「现场确认招了」要同时做三件事：状态从推断升为明确命中、可信度抬一档、
    把「显著提示」那条问句撤掉（那是在问「招不招」，已经知道答案了）。
    撤问句这一步交给调用方，这里只回一个标记。
    """
    state_final = m_eff["state"]
    trust_final, notes_final = trust, list(check_notes)

    # 对齐剔除的岗位名要在页面上说清楚，否则学生看到「明确命中」却少了几个岗位会以为丢数据。
    # 剔除清单里混着两类：「不同职能」和「同职能但档位太高（主管/资深）」。
    # 旧版一律说成「不同职能」，学生看到「结构工程师（资深）被剔」会以为专业不对口，
    # 实则是校招投不进那一档 —— 分开说，档位那类直接引用 job_level 的原文理由。
    _lvl_jobs = {a.get("job") for a in (level_blocked or [])}
    # 部分职级岗在 align_jobs 阶段就被剔了，没走到 job_level（level_blocked 为空），
    # 于是「高级药物分析研究员」「资深有机合成研究员」「项目主管工程师」被算进
    # 「不同职能」——学生看到会以为自己专业不对口，实则是校招投不进那一档。
    # 岗名里带明确职级前缀的，从「不同职能」清单里摘出来，按档位说。
    _LV_STRICT = re.compile(r"高级|资深|主管|副经理")
    _lvl_named = {t for t in dropped_jobs if _LV_STRICT.search(t)}
    _lvl_dropped = [t for t in dropped_jobs if t in _lvl_jobs or t in _lvl_named]
    _func_dropped = [t for t in dropped_jobs if t not in _lvl_jobs and t not in _lvl_named]
    if _func_dropped:
        notes_final.append(
            "已按你选的意向剔除 %d 个不同职能的岗位名（%s）；企业仍照常参与排序"
            % (len(_func_dropped), "、".join(_func_dropped[:3])))
    if _lvl_dropped:
        _why = next((a.get("why") for a in (level_blocked or [])
                     if a.get("job") in _lvl_dropped and a.get("why")), "")
        notes_final.append(
            "另有 %d 个同职能岗位属资深/主管档、校招一般投不进（%s）%s；企业仍照常参与排序"
            % (len(_lvl_dropped), "、".join(_lvl_dropped[:3]),
               "：" + _why if _why else ""))
    # 命中的岗位名里，有些本身不带方向（「工艺工程师」「质量工程师」）。方向是按
    # 这家主营推定的，必须写明，否则学生会以为企业自己写了「化工工艺」。
    dir_hit = [d for d in dir_notes if d["job"] in real]
    if dir_hit:
        exact = [d for d in dir_hit if d.get("exact")]
        coarse = [d for d in dir_hit if not d.get("exact")]
        if exact:
            jobs_seen, cn_seen = [], []
            for d in exact:
                if d["job"] not in jobs_seen:
                    jobs_seen.append(d["job"])
                if d["cn"] and d["cn"] not in cn_seen:
                    cn_seen.append(d["cn"])
            notes_final.append(
                "「%s」这个岗位名本身不带方向，方向按这家主营业务推定为%s"
                % ("、".join(jobs_seen[:3]), "、".join(cn_seen[:2])))
        if coarse:
            cr_jobs = []
            for d in coarse:
                if d["job"] not in cr_jobs:
                    cr_jobs.append(d["job"])
            notes_final.append(
                "「%s」不带方向，这家主营是%s方向；这一支的工艺岗也收相邻专业，"
                "算可投，但方向不完全一致，投递前问清具体做什么"
                % ("、".join(cr_jobs[:3]), coarse[0]["cn"]))
    abstain_ask = [a for a in asks if a.get("kind") == "abstain"]
    if m["state"] == "hit" and m["matched_jobs"] and not real:
        if abstain_ask:
            _names = "、".join("「%s」" % a.get("job") for a in abstain_ask[:3])
            notes_final.append(
                "原「明确命中」的岗位名与你的意向是相邻说法，复核未下结论，"
                "已改为推断待核实；%s留作现场问一句（不是不同职能、也没说这家不招）" % _names)
        elif _lvl_dropped:
            # 降级原因是「同职能但档位太高」，不是职能不对口 —— 别再误称不同职能。
            notes_final.append(
                "原「明确命中」的岗位是资深/主管档、校招一般投不进，"
                "已改为推断待核实（不是职能不对口）")
        elif _func_dropped:
            notes_final.append("原「明确命中」的岗位名与你的意向不同职能，已改为推断待核实")
        else:
            # 对齐后没剩任何对口证据，但也说不清是职能/职级/弃权哪一类
            # （例如只是同名跨方向），用中性话术，不硬扣「不同职能」的帽子。
            notes_final.append("原「明确命中」的岗位对齐后没有留下对口证据，已改为推断待核实")
    # 岗位名不带方向、这家按主营是别的方向：不假装对口，把方向差异写出来。
    # （align_jobs_detail 的 dir 类 ask，与「管培生轮岗」那类 ask 分开说）
    dir_ask = [a for a in asks if a.get("kind") == "dir"]
    if dir_ask and state_final != "hit" and len(notes_final) < 6:
        notes_final.append(dir_ask[0]["why"])
    confirmed = False
    if fbrow and fbrow["result"] == "yes":
        if state_final == "inferred":
            state_final = "hit"
        trust_final = "high" if trust_final != "low" else "medium"
        notes_final.append("现场已确认招此岗位（%s），推断升级为明确命中" % fbrow["updated_at"])
        confirmed = True
    elif fbrow and fbrow["result"] == "no":
        notes_final.append("现场确认不招（%s），已顺延，排在队列末尾" % fbrow["updated_at"])
    return state_final, trust_final, notes_final, confirmed, dir_hit


def _evidence(name, c, m, intent_sem, hit_verdicts, by_title, dir_book, intended,
              profile, W, bm, seg=""):
    """一家企业的「对口证据」：对齐 → 命中复核 → 幻觉脱敏 → 可信度 → gaps → 打分。

    这是整条链路里最要命的一段，也是在 build() 里藏了最久的 79 行。它干的事：

      1. 把行级 matched_jobs 按当前画像对齐（只收紧岗位名，不删企业）；
      2. 用 hit_verdicts 否决「只共享研发/工程这类词」的假命中；
      3. hallucination_guard 把念不出来的岗位名脱敏，并对「原来说命中、其实没证据」
         的行降级；
      4. 反向：真实岗位名里确实对口的，升为明确命中（只降不升会让前后端打架）；
      5. 重跑一次 audit，再生成 gaps 与五项分。

    返回一个 dict 而不是十几个返回值 —— 这里的产出全都被 payload 的一行用到，
    拆成 13 个位置参数只会让调用点变成一列看不懂的逗号。
    """
    # 行级 matched_jobs 是早期按别的画像跑的匹配结果，常含「管培生」「业务推动」
    # 「区域总监助理」这类只共享通用词、或干脆跨职能的岗位名；先按与语义层同一套
    # 确定性规则对齐到当前意向。只收紧岗位名，不删企业（0 岗≠不招）。
    # 注意：变量名不能叫 _dropped —— 那会覆盖上面硬约束/教培剔除的企业清单，
    # 导致 payload.hard_filter.dropped 永远显示 0（被剔除的 12 家教培无处可查）。
    # 判断「大类岗位名能不能算对口」要看公司业务：供应链公司的「管培生」
    # 可以算「供应链管培生」，新材料公司的「管培生」只能问一句。
    # 主营上下文拆成字段（2026-11-17）：复检要回答「为什么没有方向词」，
    # 得知道是主营根本没采到（数据缺口）还是词表没覆盖。
    # 关键修正：companies 表 145 家的 segment 全是空的，细分业务描述只存在
    # 145 家增补档案（v42）里 —— 页面一直拿 v42.segment 判主营，后端复检却
    # 只用 companies 的字段，等于拿半截主营判方向，「明明写了业务却说没方向
    # 词」的根因就在这。这里把 v42 细分补进**复检用**文本；align/ask 仍用
    # 原来的 biz_text，避免动到命中口径。
    biz_text = " ".join(str(x or "") for x in (
        name, c.get("industry"), c.get("segment"), c.get("biz_scope"),
        c.get("job_brief")))
    _rk_c = dict(c)
    if not str(_rk_c.get("segment") or "").strip():
        _rk_c["segment"] = seg
    _biz_parts = biz_recheck.biz_parts(name, _rk_c)
    _biz_text_rk = _biz_parts["text"]
    # 只用真实岗位名做证据：推断岗（job_source_kind=大模型推断）混进 title_all
    # 会被 align 收进 matched_jobs，页面「对口岗位」念出模型猜的岗（电科55所坐实）。
    title_all = [j.get("title", "") for j in _clean_jobs(c.get("jobs"))]
    # 岗位方向表：让真实公告里不带方向的「工艺工程师」「质量工程师」也能判方向
    # （化工厂的工艺岗是化工，汽车零部件厂的是注塑），而不是只判「同一个职能」。
    # 方向由主营推定，与学生意向无关 —— 这里只负责把企业侧的方向准备好。
    dir_hint = dir_hints_for(name, title_all, biz_text, dir_book)
    dir_notes = []
    # ① 原口径：只对齐 LLM 当时挑出的岗位名。丢弃清单用它生成——页面那句
    #    「已按你的意向剔除 N 个岗位名」说的是「模型报的岗位里不对口的」，
    #    不能拿全量岗位去算，否则每家都会报「剔除 25 个」。
    _aligned, dropped_jobs = intent_semantics.align_jobs(
        intended, m["matched_jobs"], intent_sem, biz_text,
        dir_hint=dir_hint, dir_notes=dir_notes)
    # ② 统一候选集（2026-11-15 用户拍板）：命中的证据只看**企业真实岗位名**，
    #    不再受「LLM 当时挑出了哪几个」限制。原来前端按 job_titles 全量判、
    #    后端只看 matched_jobs，出现「江苏东成有同名『质量工程师』仍显示推断」
    #    这类前后端各说各话。岗位名都来自库里的 jobs，不是模型编的。
    if _USE_JUDGE_V2:
        # V2：硬约束（层级/轮岗）+ 一次模型判定，词表与行业码不参与。
        # 结论读 data/job_verdicts.db，未判过的岗位名进 unjudged（不冒充命中）。
        _jv = judge_v2.judge_company(
            name, biz_text, title_all, intended,
            (profile or {}).get("major") or "")
        aligned_all, lvl_blocked, asks = _jv["hits"], _jv["levels"], _jv["asks"]
        dropped_jobs = []
        if _jv["unjudged"]:
            _v2_unjudged = _jv["unjudged"]
    else:
        aligned_all, _, lvl_blocked, asks = intent_semantics.align_jobs_detail(
            intended, title_all, intent_sem, biz_text,
            dir_hint=dir_hint, dir_notes=dir_notes)
    # 复核否决（0）不算命中：只共享「研发 / 工程」这类词的跨方向岗位不写进证据。
    # 弃权（0.5）也不算命中证据——「不确定」不冒充复核过的对口——但按 hit_verify
    # 的三态设计，它**不是否决**：不删、不记成「不同职能」，转成一条现场待问。
    # 原实现把 0.5 和 0 一起 blocks 掉，QC/QR 这类质量岗同义说法被静默剔除，
    # 企业从 hit 降成 inferred 却只说「不同职能」，与复核结论自相矛盾。
    # 判过的才算；没判过的（模型不可用）保持原样并在前端标「未复核」。
    abstain_pairs = []
    hv_denied = []      # 复核明确否决（v=0）的对：用于「否决了不再推断占榜」判定
    if hit_verdicts:
        _kept, abstain_pairs = [], []
        for pair in aligned_all:
            # 优先查带企业名的复核结论（主营+专业版），回退到不带企业的老 key
            v = hit_verdicts.get(str(pair[1]) + "||" + pair[0] + "||" + name)
            if v is None:
                v = hit_verdicts.get(str(pair[1]) + "||" + pair[0])
            if v == 0.5:
                abstain_pairs.append(pair)
            elif not hit_verify.blocks(v):
                _kept.append(pair)
            else:
                hv_denied.append(pair)
        aligned_all = _kept
    _abstain_titles = {t for t, _ in abstain_pairs}
    for t, it in abstain_pairs:
        if any(a.get("job") == t for a in asks):
            continue
        asks.append({"job": t, "intent": it, "kind": "abstain",
                     "why": ("「%s」与你的「%s」是相邻说法，复核没敢下结论；"
                             "不算明确命中，现场问一句是不是同一个岗。" % (t, it))})
    # 弃权岗名不是「不同职能」：从剔除清单里摘掉，否则页面一边说「待现场核实」、
    # 一边又把它列进「按你的意向剔除的不同职能岗位」，两套话打架。
    if _abstain_titles:
        dropped_jobs = [t for t in dropped_jobs if t not in _abstain_titles]
    # 同职能、只是写着主管 / 资深 / 经理 → 校招投不进。单独列出来给报告写一句
    # 「有同职能的主管岗，可现场问是否按应届招」，既不假装对口，也不说人家不招。
    lvl_blocked = intent_semantics.level_blocked(intended, title_all)
    # 只写大类名（管培生 / 储备干部 / 研究员 / 专员）的岗位 → 不算对口，
    # 但在提问里给一句「这家有管培生，问一句是否按你的方向培养」。
    ask_blocked = intent_semantics.ask_jobs(intended, title_all, biz_text,
                                            dir_hint=dir_hint)
    m_al = dict(m)
    m_al["matched_jobs"] = [t for t, _ in aligned_all]
    # 企业端有 JD 时，「证据」必须是本家 JD 里真实存在的岗位名；把意向岗位名
    # 直接写进 matched_jobs（「供应链管培生」本身就是学生勾的意向）不是证据。
    jd_titles = {j.get("title", "") for j in _clean_jobs(c.get("jobs"))}
    # 「jd_titles 空就放宽」是给老 0 岗企业留的口子：它们没查到公告，模型给的
    # 岗位权且当推断线索（后面按 state 降成 inferred）。但补过画像推断岗的企业
    # 不同——它们的 job_titles 空是"真实岗确实没有、只有大模型猜的编制"，
    # 若还放宽，matched 里的推断岗就会被当成真实证据把企业升成明确命中。
    # 这类企业一律不认 real，命中的岗位只能进 inferred 的现场问句。
    _has_infer = bool(_inferred_jobs(c.get("jobs")))
    real = [t for t, _ in aligned_all
            if ((not jd_titles) and not _has_infer)
            or any(_same_title(t, x) for x in jd_titles)]
    # 画像×主营复检（2026-11-17 用户定口径）：明确命中不能只看「岗位名 ↔ 意向」
    # 字面，还要看「企业主营业务 + 岗位名」是否对得上「意向岗位 + 专业」。
    # 反面案例：金融公司的「管培生」 × 物流专业学生选的「管培生」—— 字面全同，
    # 但金融公司培养不出物流方向。岗位名自带方向词（仓储物流、供应链管理储备
    # 干部）的直接放行（本家公告比主营更硬）；岗位名不带方向的，主营文本里
    # 必须出现学生方向词，否则降为现场待问并写明「主营与方向对不上」。
    _dom_kw, _dom_fields = biz_recheck.student_domain(
        intended, (profile or {}).get("major") or "")
    # filter_real 吃 (岗位名, 意向) 二元组：被拦的对要转成现场待问句（带意向），
    # 纯岗位名列表解不出意向。real 下游都按「岗位名列表」用（成员判断/交集），
    # 所以复检完再抽回岗位名。
    _real_pairs = [(t, it) for t, it in aligned_all
                   if ((not jd_titles) and not _has_infer)
                   or any(_same_title(t, x) for x in jd_titles)]
    # 用 recheck_real 而不是 filter_real：要多拿两样东西——watch（开发期
    # 保留的待补对）和 diag（每对「为什么没有方向词」）。被否决的对转现场
    # 待问；待补的对保留，但在报告里写明缺的是主营还是词表，不装成通过。
    _biz_diag = []
    # 行业码：建库时打好的枚举（145 家已 100% 覆盖）。有码就查表定论，
    # 没码（新进库还没跑 backfill）退回关键词口径 —— 不拿数据缺口当结论。
    _ind_code = str(c.get("ind_code") or "").strip() or None
    # 经历岗单拎出来（2026-11-18 二次拍板）：复检轴不在专业，在「实习企业
    # 行业 × 本家企业行业」——化工企业的研发岗配互联网实习的研发就不行；
    # 通用岗、判不出实习行业的放行。其余命中照走 recheck_real（专业轴）。
    _exp_set = set((profile or {}).get("exp_jobs") or [])
    _exp_meta = (profile or {}).get("exp_meta") or {}
    _exp_real = [p for p in _real_pairs if p[0] in _exp_set or p[1] in _exp_set]
    _oth_real = [p for p in _real_pairs if p not in _exp_real]
    if _USE_JUDGE_V2:
        # V2 已经把「企业主营」放进判定输入，行业码不再二次否决：
        # 主营是一票否决的错源（琥崧被同类码判成机械装备，整家被挡）。
        _biz_r = {"kept": [], "blocked": [], "watch": [], "weak": [], "diag": []}
        _exp_r = {"kept": [], "blocked": [], "watch": [], "weak": [], "diag": []}
        _real_kept = list(_real_pairs)
        _biz_blocked, _biz_watch = [], []
    else:
        _biz_r = biz_recheck.recheck_real(
            _oth_real, _dom_kw, _dom_fields, _biz_text_rk,
            (profile or {}).get("major") or "", parts=_biz_parts, diag=_biz_diag,
            code=_ind_code)
        _exp_r = biz_recheck.exp_recheck(_exp_real, _exp_meta, _ind_code)
        _biz_diag.extend(_exp_r["diag"])
        _real_kept = _biz_r["kept"] + _exp_r["kept"]
        # 2026-12-12：大模型复核已带企业主营+学生专业，v=0/0.5 的对从命中证据撤下
        # （原来只过滤展示层 aligned_all，没进 real，导致「复核否决了但 state 仍 hit」）。
        if hit_verdicts:
            _hv_kept = []
            for pair in _real_kept:
                _v = hit_verdicts.get(str(pair[1]) + "||" + pair[0] + "||" + name)
                if _v is None:
                    _v = hit_verdicts.get(str(pair[1]) + "||" + pair[0])
                if _v is not None and hit_verify.blocks(_v):
                    _biz_diag.append({"job": pair[0], "intent": pair[1],
                                      "detail": "复核（主营+专业）否决"})
                    hv_denied.append(pair)
                    continue
                _hv_kept.append(pair)
            _real_kept = _hv_kept
        _biz_blocked = _biz_r["blocked"] + _exp_r["blocked"]
        _biz_watch = _biz_r["watch"]
    # 有限对口的真实命中（行业码 edge；没打码时未验主营的通用职能/方向岗；
    # 实习行业与本家只算相邻的经历岗）：2026-11-18 用户拍板「都得复检，
    # 公告自证不再是免检金牌」——半导体公司的「研发工程师」对生物学生，
    # 公告里有、意向也有，主营对不上就是匹配不上。复检判 edge 的：命中照样
    # 显示（不藏判断依据），行级结论标 code_edge，名次沉到队尾（rank_tier
    # 认 code_edge）；判 out 的进 blocked 转现场待问。
    _real_weak = [] if _USE_JUDGE_V2 else ((_biz_r.get("weak") or []) + _exp_r["weak"])
    real = [t for t, _it in _real_kept] + [t for t, _it in _real_weak]
    for _bt, _bi in _biz_r["blocked"]:
        if any(a.get("job") == _bt for a in asks):
            continue
        asks.append({"job": _bt, "intent": _bi, "kind": "biz",
                     "why": biz_recheck.blocked_why(
                         _bt, _bi, biz_text, (profile or {}).get("major") or "",
                         (profile or {}).get("intended_jobs") or [],
                         code=_ind_code)})
    for _bt, _bi in _exp_r["blocked"]:
        if any(a.get("job") == _bt for a in asks):
            continue
        _d = next((d for d in _exp_r["diag"]
                   if d["job"] == _bt and d["intent"] == _bi), {})
        asks.append({"job": _bt, "intent": _bi, "kind": "exp",
                     "why": _d.get("detail") or "你实习的公司与这家行业对不上，现场确认"})
    trust0, _ = audit(c, m_al, by_title, by_title)
    guard = hallucination_guard(c, m_al, trust0, by_title)
    # 对外一律用脱敏后的岗位名（问句、命中列表、显著提示都不再念幻觉岗位）
    m_eff = dict(m)
    m_eff["matched_jobs"] = guard["display_jobs"]
    if guard["state_fix"]:
        m_eff["state"] = "inferred"
    # 原本标「明确命中」、但对齐后一个同职能岗位都不剩（证据只有「管培生」这类
    # 通用名、跨职能岗、或干脆是学生自己的意向名）-> 降为推断待核实，
    # 岗位名清空，改问学生自己的意向。
    if m["state"] == "hit" and m["matched_jobs"] and not real:
        m_eff["state"] = "inferred"
        m_eff["matched_jobs"] = []
    # 反向：LLM 当时没挑出、甚至标了 miss，但企业真实岗位名里确实有对口的 → 升为明确命中。
    # 这是统一候选集的另一半：只降不升的话，页面按全量岗位重算说「明确命中」、
    # payload 仍写「推断待核实」，两边永远对不上（江苏东成同名「质量工程师」就是这样）。
    # 前提是证据来自真实岗位名（real 非空），且不是幻觉修正过的行。
    if real and m_eff["state"] != "hit" and not guard["state_fix"]:
        m_eff["state"] = "hit"
        m_eff["matched_jobs"] = _dedup(real)
    # 「命中岗位」只列复核后仍有效的对（2026-11-17 用户要求）：llm_match 的
    # matched_jobs 里可能还留着主营复核已经撤下的岗位名——琥崧那行就是
    # 「命中岗位：材料研发工程师、工艺工程师」，复核行却写「撤下 1 对」，
    # 两栏读起来自相矛盾。real 是复检 kept 之后的岗位名，以它为准收敛。
    if m_eff["state"] == "hit" and real:
        m_eff["matched_jobs"] = _limit_to_kept(m_eff["matched_jobs"], real)
    # 学生没勾任何意向、上面按 DEFAULT_PROFILE 的默认意向判出的 hit 不算「明确命中」：
    # 默认意向（供应链计划 / 数据分析师 / 商业分析）只是让 demo 有结果的兜底，
    # 不是学生选的岗位。一律降成推断待核实并写明原因；默认意向仍留在 profile
    # 供现场提问，但绝不能伪装成「你的意向岗位命中了」。
    # 现场已确认招（feedback=yes）的企业会在 _final_state_notes 里按事实升回 hit，
    # 那是企业亲口说的，不是拿默认意向推断的，不在这里压。
    _intents_defaulted = bool(profile.get("intents_defaulted")) and m_eff["state"] == "hit"
    if _intents_defaulted:
        m_eff["state"] = "inferred"
        m_eff["matched_jobs"] = []
    # 证据等级修正后重跑一次事实校验，让行业不吻合检测也能生效
    m_audit = dict(m)
    m_audit["state"] = m_eff["state"]
    trust, check_notes = audit(c, m_audit, by_title, by_title)
    # 复检「待补」的对（2026-11-17）：主营没采到 / 词表没覆盖，这条对暂时
    # 判不了。开发期先保留（不删企业、不降命中），但把原因写进报告备注——
    # 「为什么没有方向词」要能看见，否则又是一次黑箱命中。
    for _wp in _biz_watch:
        _wd = next((d for d in _biz_diag
                    if d["job"] == _wp[0] and d["intent"] == _wp[1]), None)
        if _wd:
            check_notes.append("主营复检待补：「%s」%s —— %s"
                               % (_wp[0], _wd["label"], _wd["detail"]))
    if _intents_defaulted:
        check_notes.append("未填写意向岗位，命中按默认方向推断、不算明确命中")
    m_gap = dict(m_eff)
    # 0 岗 / 岗位已按未知处理的企业没有可念的岗位名，改念学生自己勾选的意向岗位：
    # 既不出现「对口岗位」这种空占位，也不再念早期从主营业务推测出来的假岗位。
    gap_jobs = guard["ask_jobs"]
    if gap_jobs == ["对口岗位"]:
        gap_jobs = list(profile.get("intended_jobs") or [])[:2] or ["对口岗位"]
    m_gap["matched_jobs"] = gap_jobs
    # 薪资缺口按「命中岗位」判断：公司别的岗有薪资，不代表学生要去问的岗有。
    m_gap["salary_titles"] = m_eff.get("matched_jobs") or gap_jobs
    guard["ask_jobs"] = gap_jobs   # payload 里也不再留「对口岗位」空占位
    # 行级复检结论（前端 _rk 展示用）：一家可能有多对被问，取最严重的那条。
    # 2026-11-18 修薄化回归：正本页面已剥离本地兜底（miBizKw/miCodeFit），
    # 复检展示行只吃这个字段。但 FIT_CORE 直放 / 通用职能岗放行都不写 diag，
    # 过去靠前端本地补，「薄变体」下就成了每行 biz_rk=None、复检行全部消失。
    # 这里补齐「通过」结论：有行业码且 core 直放 → code_core；无被问对但
    # 有 intent 命中 → name_dir。只补展示，不动 kept/blocked 判定。
    _biz_rk = None
    if _biz_diag:
        _codes = [d["code"] for d in _biz_diag]
        _code = next((cd for cd in biz_recheck.DIAG_ORDER if cd in _codes), _codes[0])
        _one = next(d for d in _biz_diag if d["code"] == _code)
        _biz_rk = {"code": _code, "label": _one["label"], "detail": _one["detail"],
                   "n_watch": len(_biz_watch), "n_blocked": len(_biz_blocked)}
    elif _ind_code:
        # 没有被问的对 + 有行业码：行业码 core 直放的情形。给一条_ok 结论，
        # 让薄变体前端照样显示「行业码复核：对口」，不再整段消失。
        import ind_code as _ic
        _ic_name = biz_recheck._code_name(_ind_code)
        _verdict = biz_recheck.table_verdict(
            (profile or {}).get("major") or "",
            (intended[0] if intended else ""), _ind_code)
        if _verdict == _ic.FIT_CORE:
            _biz_rk = {"code": "code_core", "label": biz_recheck.DIAG_TEXT["code_core"],
                       "detail": "这家是「%s」，按行业码与你的专业方向对口，命中照用" % _ic_name,
                       "n_watch": 0, "n_blocked": 0}
        elif intended and not real and _verdict in (_ic.FIT_OUT, _ic.FIT_EDGE):
            # 行业码判「不是这个方向 / 有限对口」，而推断对被 filter_infer 静默
            # 丢掉（out/edge 都不记 diag）——过去这里一律落成 name_dir「靠公告
            # 岗位自证」，等于给一家茶饮连锁贴上「对口岗位名自带方向」的合格章。
            # 2026-11-18 实测：古茗（茶饮）、跨境电商、两家教育机构、人事考试
            # 中心全走这条路，于是榜上第 2/5/7/8/11 名都是「推断待核实」，却
            # 拿不出一个岗位名。**只在没有真实命中岗（real 为空）时改判**——
            # 有实岗的企业本来就有公告自证，仍归 name_dir。
            _code = "code_out" if _verdict == _ic.FIT_OUT else "code_edge"
            _biz_rk = {"code": _code, "label": biz_recheck.DIAG_TEXT[_code],
                       "detail": "这家是「%s」，按行业码%s；没有任何岗位证据能撑起「对口」"
                                 % (_ic_name,
                                    "与你的方向不交叉" if _code == "code_out"
                                    else "只算有限对口"),
                       "n_watch": 0, "n_blocked": 0}
        elif intended and real and not _real_kept:
            # 真实命中全部靠「有限对口」保住（行业码 edge）：命中保留显示，
            # 名次沉到队尾（rank_tier 认 code_edge）。2026-11-18 用户拍板：
            # 都得复检——半导体公司的「研发工程师」对生物学生，公告里有、
            # 意向也有，主营对不上就是匹配不上；公告自证（name_dir）不再是
            # 免检金牌，通用职能白名单也不是。
            _biz_rk = {"code": "code_edge", "label": biz_recheck.DIAG_TEXT["code_edge"],
                       "detail": "这家是「%s」，按行业码只算有限对口；公告里的命中保留显示，名次排到队尾"
                                 % _ic_name,
                       "n_watch": 0, "n_blocked": 0}
    return {
        "dir_notes": dir_notes, "dropped_jobs": dropped_jobs, "aligned_all": aligned_all,
        "biz_rk": _biz_rk, "biz_diag": _biz_diag, "biz_text_rk": _biz_text_rk,
        "lvl_blocked": lvl_blocked, "ask_blocked": ask_blocked, "real": real, "asks": asks,
        # 有限对口（行业码 edge / 主营远段）：命中保留、名次沉队尾，但要单独生成
        # 一句「这个岗要不要我这个专业的学生」的现场问句（2026-12-10 用户要求）。
        "weak": _real_weak, "biz_code": _ind_code,
        # 经历岗复检放行的真实命中岗名（公告岗位名 == 经历岗、且实习行业复检通过）
        "exp_kept": [t for t, _it in _exp_r["kept"]],
        "guard": guard, "m_eff": m_eff, "trust": trust, "check_notes": check_notes,
        "hv_denied": hv_denied,
        "gaps": dynamic_gaps(c, m_gap, bm.get(name), profile), "sc": score_parts(c, W, profile),
    }


LLM_BY_PROFILE = os.path.join(DATA, "llm_match_by_profile.json")


def _load_lp():
    try:
        with open(LLM_BY_PROFILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_lp(d):
    tmp = LLM_BY_PROFILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, LLM_BY_PROFILE)


def rejudge_profile(profile_doc, names=None, workers=10, batch=8):
    """按**指定画像**重判一批企业，结果按口径指纹落 llm_match_by_profile.json。

    为什么要有它：llm_match 是全局表、只存一份结论，换专业后旧结论会被沿用
    （柏楚的算法岗在化学画像下被判 miss，计算机画像下因此进不了榜）。
    这里不动全局表，把「这份画像下的判定」单独存一份，按 fp 取用；
    同一份画像第二次直接用缓存，不再调模型。

    并发档位（2026-12-12 实测，145 家全量）：batch=8/workers=6 是 9.9s，
    batch=8/workers=10 是 6.4s，workers=12 是 6.2s（收益趋平）。
    batch 从 8 加到 16 只快 0.6s，但会让 10 家企业的 state 与其他批次不同
    （同 prompt 自身抖动基线是 4 家）——prompt 里企业组成变了结论自然会漂，
    所以**batch 保持 8 不动**，只提并发：口径与现状一致，省 3.5s。
    换画像后学生等的就是这一段，改之前先重测，别凭感觉加参数。
    """
    import llm_match
    pfp = cache_guard.profile_fp(profile_doc)
    companies, llm, _ = read_db()
    _lp_cached = _load_lp().get(pfp) or {}
    if names is None:
        todo = []
        for n in companies:
            if (llm.get(n) or {}).get("profile_fp") == pfp:
                continue
            rec = _lp_cached.get(n) or {}
            if rec.get("profile_fp") == pfp and rec.get("state"):
                continue
            todo.append(n)
    else:
        _names = set(names)
        todo = [n for n in companies if n in _names]
    if not todo:
        return 0
    prof = profile_from(profile_doc)
    cfg = llm_match.load_config()
    batch_list = [dict(companies[n]) for n in todo]
    out = llm_match.run(prof, batch_list, cfg, batch=batch, workers=workers)
    rows = {r["name"]: r for r in (out.get("rows") or [])}
    store = _load_lp()
    cur = store.get(pfp) or {}
    for n, r in rows.items():
        cur[n] = {"state": r.get("state", "miss"),
                  "priority": int(r.get("priority", 3) or 3),
                  "matched_jobs": r.get("matched_jobs") or [],
                  "reason": r.get("reason", ""),
                  "gaps": r.get("gaps") or [],
                  "verify_question": r.get("verify_question", ""),
                  "has_jd": bool(r.get("has_jd")),
                  "profile_fp": pfp}
    store[pfp] = cur
    _save_lp(store)
    print("[rejudge] %d 家已按本画像重判（fp=%s）" % (len(rows), pfp))
    return len(rows)


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)


def _archive_fp(fair_id, names=None):
    """实际会被本场匹配读到的共享档案指纹（company_jobs 中同名企业行 + 增补档案文件）。"""
    ns = roster_store.get_names(fair_id) if fair_id else []
    target = set(ns) if ns else None
    if names is not None:
        target = set(names) if names else None
    if not repository.table_exists(DB, "company_jobs"):
        rows = []
    else:
        with repository.connect(DB) as con:
            rows = con.execute(
                "SELECT name,item_json FROM company_jobs ORDER BY name").fetchall()
    items = [[r[0], hashlib.blake2b(str(r[1] or "").encode("utf-8"),
                                    digest_size=10).hexdigest()]
             for r in rows if target is None or r[0] in target]
    files = []
    for path in (ENRICH_DB, V42_DB):
        try:
            st = os.stat(path)
            files.append([os.path.basename(path), st.st_size, int(st.st_mtime)])
        except OSError:
            files.append([os.path.basename(path), 0, 0])
    return hashlib.blake2b(_canon([items, files]).encode("utf-8"),
                           digest_size=12).hexdigest()


def input_fingerprint(fair_id, profile_doc=None):
    """一次匹配的全部输入指纹：本场岗位文本、名单元数据、实际档案版本、画像、规则。

    缓存 key 只比 updated_at 会漏掉「名单岗位改了但画像没动」「档案补了但
    名单没动」；这里把真正参与匹配的输入都折进去，任一变化旧结果即失效。
    """
    fid = str(fair_id or "").strip()
    doc = profile_doc if isinstance(profile_doc, dict) else {}
    parts = {
        "fair_id": fid,
        "roster_fp": roster_store.positions_fp(fid) if fid else "",
        "meta_fp": roster_store.meta_fp(fid) if fid else "",
        "archive_fp": _archive_fp(fid) if fid else "",
        "profile_fp": cache_guard.profile_fp(doc) if doc else "",
        "profile_doc_fp": (hashlib.blake2b(_canon(doc).encode("utf-8"),
                                           digest_size=12).hexdigest()
                           if doc else ""),
        "code_fp": cache_guard.build_fp(),
        "match_ctx": match_context(),
        "roster_schema": roster_store.schema_status()["state"] if fid else "",
        "job_mode": roster_store.job_mode(fid) if fid else "",
    }
    parts["input_fp"] = hashlib.blake2b(
        _canon(parts).encode("utf-8"), digest_size=12).hexdigest()
    return parts


_ROSTER_BG_FIELDS = ("industry", "nature", "city", "province", "scale_tier",
                     "biz_scope", "segment", "ind_code", "non_enterprise",
                     "rank_tier", "growth_tier", "data_src")


def _fair_roster_jobs(rec, fair_id):
    """把 positions_json 记录转成本场岗位对象；不携带外部档案的职责/薪资/门槛。"""
    fair_id = str(fair_id or "").strip()
    if rec and roster_store.record_identity_errors(fair_id, rec):
        return []
    out = []
    for j in ((rec or {}).get("jobs") or []):
        if not isinstance(j, dict):
            continue
        title = str(j.get("title") or "").strip()
        if not title:
            continue
        out.append({
            "title": title,
            "raw_title": str(j.get("raw") or title),
            "job_source_kind": "双选会名单",
            "roster_kind": str(j.get("kind") or "named"),
            "source": str(j.get("source") or ""),
            "source_event_id": fair_id,
            "source_row": j.get("source_row"),
            "source_rows": list(j.get("source_rows") or []),
            "source_line": j.get("source_line"),
        })
    return out


def _fair_archive_jobs(shared_jobs, rec, fair_id):
    """档案模式岗位对象：共享档案实岗标「企业档案」，推断岗标「推断岗位 · 待确认」。

    只读共享档案，deepcopy 后标注来源，不原地改共享对象/DB；档案缺失时回退
    本场记录里的岗位并统一标「企业档案」。
    """
    fair_id = str(fair_id or "").strip()
    rec_kinds = {}
    if rec and not roster_store.record_identity_errors(fair_id, rec):
        for j in (rec.get("jobs") or []):
            if isinstance(j, dict):
                t = str(j.get("title") or "").strip()
                if t:
                    rec_kinds[t] = str(j.get("kind") or "named")
    src = [j for j in (shared_jobs or []) if isinstance(j, dict)]
    if not src:
        out = []
        for j in _fair_roster_jobs(rec, fair_id):
            nj = dict(j)
            nj["job_source_kind"] = "企业档案"
            nj["source_label"] = "企业档案"
            out.append(nj)
        return out
    out = []
    for j in src:
        title = str(j.get("title") or "").strip()
        if not title:
            continue
        nj = copy.deepcopy(j)
        nj["title"] = title
        nj["raw_title"] = str(j.get("raw_title") or j.get("raw") or title)
        if str(j.get("job_source_kind") or "") == INFER_JOB_KIND:
            nj["job_source_kind"] = INFER_JOB_KIND
            nj["source_label"] = "推断岗位 · 待确认"
            nj["roster_kind"] = "inferred"
        else:
            nj["job_source_kind"] = "企业档案"
            nj["source_label"] = "企业档案"
            nj["roster_kind"] = rec_kinds.get(title, "named")
        nj["source_event_id"] = fair_id
        nj.setdefault("source", "")
        out.append(nj)
    return out


def _fair_roster_view(companies, llm, profile, raw_profile=None, enrich=None):
    """明确场次且有名单：枚举名单企业，用本场岗位原文建只在内存存在的视图。

    共享档案只借企业背景字段（显式允许清单，不回写共享对象/DB），岗位一律以本场
    名单为准；没有共享档案但增补库有同名背景的，同样只借背景字段（archive_linked
    仍为 False）；都没有的企业也建一个空壳进入逐家判断。旧 llm_match 结论对
    本场无效，统一给中性 inferred，让证据层按本场岗位 + 当前画像现算。

    严格上下文下：已登记但未发名单 -> not_ready；已发名单但无岗位、坏 JSON、
    污染记录都不回退旧模式，逐企业按「资料待补」处理。
    """
    fair_id = str((profile or {}).get("fair_id") or "").strip()
    strict = match_context() == "strict"
    if not fair_id:
        return companies, llm, {"active": False, "fair_id": fair_id,
                                "names": [], "positions": {}}
    if strict and not roster_store.has_event(fair_id):
        raise ValueError("场次未登记：%s" % fair_id)
    names = roster_store.get_names(fair_id)
    if not names:
        info = {"active": False, "fair_id": fair_id, "names": [], "positions": {}}
        if strict:
            info.update(not_ready=True, state="no_roster",
                        reason="本场名单尚未发布")
        return companies, llm, info
    read = roster_store.positions_read(fair_id)
    corrupt = set(read.get("corrupt") or [])
    pos_map, quarantined = {}, {}
    for _n, _rec in (read.get("records") or {}).items():
        errs = roster_store.record_identity_errors(fair_id, _rec)
        if errs:
            quarantined[_n] = errs
        else:
            pos_map[_n] = _rec
    if not pos_map and not strict:
        # 历史名单（功能上线前只导入企业名、没有任何岗位记录）：旧兼容上下文
        # 不做本场岗位覆盖，回到原有档案匹配 + apply_roster 按名单收口。
        return companies, llm, {"active": False, "legacy_roster": True,
                                "fair_id": fair_id, "names": list(names),
                                "positions": {}}
    mode = roster_store.job_mode(fair_id) or "event_jobs"
    allow_infer = mode == "archive_infer"
    pfp = cache_guard.profile_fp(profile)
    view, new_llm, archive_names = {}, {}, set()
    for name in names:
        if name in view:
            continue
        shared = companies.get(name)
        archive_linked = shared is not None
        bg = shared if archive_linked else (enrich or {}).get(name)
        c = {
            "name": name, "industry": "未知", "nature": "未知", "city": "未知",
            "province": "", "scale_tier": "未知", "biz_scope": "", "segment": "",
            "jobSource": "未知", "jobEvidence": "本场名单企业（共享库无档案）",
            "source": "", "date": "未知", "jobs": [], "ind_code": "",
            "non_enterprise": 0, "rank_tier": "", "growth_tier": "",
            "data_src": "",
        }
        if bg:
            if archive_linked:
                archive_names.add(name)
            for k in _ROSTER_BG_FIELDS:
                if k in bg and bg[k] not in (None, ""):
                    c[k] = copy.deepcopy(bg[k])
            if not c.get("data_src") and bg.get("_src"):
                c["data_src"] = bg["_src"]
        rec = pos_map.get(name) or {}
        src = rec.get("source") if isinstance(rec.get("source"), dict) else {}
        if allow_infer:
            jobs = _fair_archive_jobs((shared or {}).get("jobs") if shared else None,
                                      rec, fair_id)
        else:
            jobs = _fair_roster_jobs(rec, fair_id)
        placeholders = list(rec.get("placeholders") or []) if rec else []
        isolated = (not rec) and (name in corrupt or name in quarantined)
        c["_fair_roster"] = {
            "fair_id": fair_id,
            "mode": mode,
            "allow_infer": allow_infer,
            "archive_linked": archive_linked,
            "has_positions_record": bool(rec),
            "source": dict(src),
            "raw": str(rec.get("raw") or ""),
            "raw_lines": list(rec.get("raw_lines") or []),
            "jobs": jobs,
            "placeholders": placeholders,
            "generic": list(rec.get("generic") or []),
            "conflicts": list(rec.get("conflicts") or []),
            "meta": dict(rec.get("meta") or {}),
            "isolated": isolated,
        }
        c["jobs"] = jobs
        if allow_infer:
            c["jobSource"] = "企业档案"
            if jobs:
                c["jobEvidence"] = "企业档案岗位（企业档案来源，非当场公布原文）"
            elif placeholders:
                c["jobEvidence"] = "企业档案仅有占位内容，岗位资料待补"
            elif archive_linked or rec:
                c["jobEvidence"] = "企业档案未列出该企业岗位（企业档案来源）"
            else:
                c["jobEvidence"] = "共享库无该企业档案（企业档案来源）"
            if shared:
                c["source"] = str(shared.get("source") or src.get("url")
                                  or src.get("source") or "")
                c["date"] = str(shared.get("date") or src.get("starts_at")
                                 or src.get("date") or "")
            elif src:
                c["source"] = str(src.get("url") or src.get("source") or "")
                c["date"] = str(src.get("starts_at") or src.get("date") or "")
            else:
                c["source"] = ""
                c["date"] = ""
        else:
            if jobs:
                c["jobSource"] = "双选会名单"
                c["jobEvidence"] = "本场双选会名单岗位原文"
            else:
                c["jobSource"] = "未知"
                if placeholders:
                    c["jobEvidence"] = "本场名单仅有占位内容，岗位资料待补"
                elif rec:
                    c["jobEvidence"] = "本场名单未列该企业岗位"
                elif isolated:
                    c["jobEvidence"] = "本场名单该企业岗位记录损坏或场次不一致，已隔离待补"
                else:
                    c["jobEvidence"] = "本场名单未提供该企业岗位文本"
            if src:
                c["source"] = str(src.get("url") or src.get("source") or "")
                c["date"] = str(src.get("starts_at") or src.get("date") or "")
            else:
                c["source"] = ""
                c["date"] = ""
        view[name] = c
        old = llm.get(name) or {}
        _real_jobs = [j for j in jobs
                      if str(j.get("job_source_kind") or "") != INFER_JOB_KIND]
        new_llm[name] = {
            "state": "inferred",
            "priority": int(old.get("priority") or 1),
            "matched_jobs": [], "reason": "", "gaps": [], "verify_question": "",
            "has_jd": bool(_real_jobs), "profile_fp": pfp,
            "_roster_neutral": True,
        }
    return view, new_llm, {"active": True, "fair_id": fair_id,
                           "names": list(names), "positions": pos_map,
                           "mode": mode, "allow_infer": allow_infer,
                           "archive_names": sorted(archive_names),
                           "quarantined": sorted(set(quarantined) | (corrupt & set(names)))}


def load_inputs(profile_override=None):
    """装载段：读库、并档案、硬约束过滤、建语义/推断缓存、算权重。

    只做「把数据凑齐」，不判任何一家企业的命不命中 —— 这一段是可以单独
    跑来看输入对不对的（交接时最常出问题的正是这里：库路径、档案缺失、
    缓存代际）。返回字典，下一段按名字取用。

    profile_override：画像文档（fair_profiles.document_json 同形状）。传了就
    用它替代 fair_active 指向的生效画像 —— 供 POST /api/fair/preview 给
    薄页面做「换画像预览」用：不改 fair_active、不写 fair_profiles，
    语义缓存按 key 指纹共享，重跑无副作用。
    """
    # 缓存体检先跑：代码一改，相关缓存自动判失效（读取方会重建），
    # 这里把结果打进 payload，页面「更多设置」里能直接看到本版用的是哪一代结果。
    # 缓存体检：代码一改，相关缓存自动判失效。指纹对不上的旧文件先挪进
    # data/_stale_cache/（可回溯），不在原地冒充本版结果；重建完再体检一次，
    # 结果打进 payload，页面「更多设置」里能直接看到本版用的是哪一代结果。
    _moved = cache_guard.purge_invalid()
    if _moved:
        print("已归档旧缓存：" + "、".join("%s→%s" % (n, os.path.basename(p))
                                        for n, p in _moved))
    companies, llm, raw_profile = read_db()
    if profile_override is not None:
        raw_profile = profile_override
    _dir_book = load_dir_hint()
    v42 = load_v42()
    enrich = load_enrich()
    _src_count = _merge_sources(companies, enrich, v42)
    profile = profile_from(raw_profile)

    # ── 换画像不沿用旧结论（2026-12-09 架构修复）──────────────────────────
    # llm_match 的一条 hit/inferred/miss 只对「生成它时那份画像」成立，表里现在
    # 带 profile_fp。指纹不符的：降成 inferred 并打标（不删行——删了企业就没判定，
    # 会落进 miss 被整家排除），交给语义层按当前画像重判。
    # 先叠加「本画像专属判定」缓存（rejudge_profile 写入的那份），
    # 它天然带本口径指纹，后面的 stale 过滤不会误伤。
    _lp = _load_lp().get(cache_guard.profile_fp(profile)) or {}
    for _n, _m in _lp.items():
        if _n in llm:
            llm[_n] = dict(_m)

    _pfp = cache_guard.profile_fp(profile)
    _stale_prof = [k for k, v in llm.items()
                   if (v or {}).get("profile_fp") and v["profile_fp"] != _pfp]
    for _n in _stale_prof:
        _m = dict(llm[_n] or {})
        _m.update(state="inferred", matched_jobs=[], _stale_miss_promoted=True,
                  _profile_stale=True)
        llm[_n] = _m
    if _stale_prof:
        print("[profile_fp] %d 条判定非本画像，已降级待重判（%s…）"
              % (len(_stale_prof), "、".join(_stale_prof[:3])))

    # 无指纹的老数据（2026-12-09 之前生成）：沿用 12-08 的兜底口径——旧 miss 一律
    # 按 inferred 重判，不拿上一个专业的结论去排除企业。
    _promoted = 0
    for _nm, _m in list(llm.items()):
        if ((_m or {}).get("state") == "miss" and not (_m or {}).get("profile_fp")):
            _m = dict(_m)
            _m["state"] = "inferred"
            _m["_stale_miss_promoted"] = True
            llm[_nm] = _m
            _promoted += 1
    if _promoted:
        print("[llm_match] %d 条无指纹的旧 miss 降为 inferred，按当前画像重判" % _promoted)

    if profile.get("fair_id"):
        companies, llm, _roster_info = _fair_roster_view(
            companies, llm, profile, raw_profile=raw_profile, enrich=enrich)
        if _roster_info.get("active"):
            print("[本场名单] %s：按名单枚举 %d 家，本场有岗位原文 %d 家"
                  % (_roster_info["fair_id"], len(_roster_info["names"]),
                     sum(1 for r in _roster_info["positions"].values()
                         if r.get("jobs") or r.get("placeholders"))))
        elif _roster_info.get("not_ready"):
            print("[本场名单] %s：%s" % (_roster_info["fair_id"],
                                       _roster_info.get("reason") or "未就绪"))
    else:
        _roster_info = {"active": False, "fair_id": "", "names": [], "positions": {}}
    _allow_infer = (_roster_info.get("allow_infer", True)
                    if _roster_info.get("active") else True)
    _job_mode = _roster_info.get("mode") or ""

    companies, _dropped, _conds = _apply_hard_constraints(companies, raw_profile)
    companies, _miss_names = _drop_miss(companies, llm)
    companies, _campus_names = _drop_campus_unfit(companies, llm)

    # 用大模型判断「学生勾选的意向岗位」与「企业真实岗位名」是否语义相符。
    # 结果放进 payload 顶层，前端据此显示语义命中；模型不可用时返回 {}，前端退回字面匹配。
    _all_titles = sorted({j.get("title", "").strip()
                          for c in companies.values()
                          for j in _clean_jobs(c.get("jobs"))
                          if j.get("title")})
    # 只用当前画像里学生真正勾选的意向岗位；确实没有画像时才回退默认示例。
    # 不把「管科 + 供应链计划/数据分析师/商业分析」硬塞进每个用户的语义映射。
    _intended = list(dict.fromkeys(
        list(profile.get("intended_jobs") or []) or list(DEFAULT_PROFILE["intended_jobs"])))
    # 语义映射顺带把内置测试画像的意向也跑一遍：学生切画像 / 打开 test_users 页时
    # 直接用 payload 里的结果，不必现场等模型，也就不会因为连不上服务而退回本地规则。
    # 注意：只扩 build_map 的入参，_intended 本身（对齐 / 层级 / 提问 / unknown_infer）
    # 必须保持「当前画像」，否则会把别的专业的岗位问到这个学生头上。
    _intended_sem = list(dict.fromkeys(_intended + _extra_intents()))
    intent_sem = intent_semantics.build_map(_intended_sem, _all_titles)
    # 复核：本地规则（共享 2 字核心词 / 同职能族）会把「食品研发工程师」判成
    # 「药品研发工程师」的命中——只共享「研发」。这里把候选对成批送模型判一次，
    # 结果写进 payload 的 hit_verdicts，前端判命中时按它否决/确认。
    # 只判候选对（当前 126 对，实测一次调用约 2.4s），且 pair 级缓存；
    # 模型不可用时返回空表，前端按「未复核」如实标注，不编结论。
    if _USE_JUDGE_V2:
        # V2 的判定本身就是一次模型结论，再套一层复核等于两次模型互相否决。
        hit_verdicts, hit_verify_meta = {}, {"skipped": "judge_v2"}
    else:
        # 2026-12-12：复核带企业主营与学生专业（用户拍板「一起加」）。
        # 候选对按企业展开，同一岗位在不同主营的企业各判一次。
        _biz_for_hv = {n: str((co or {}).get("biz_scope") or (co or {}).get("segment") or "")
                       for n, co in companies.items()}
        # 岗位名 -> 拥有它的企业集合，避免笛卡尔积被 MAX_PAIRS 截断（2026-12-12 修）
        _own_by_co = {n: set() for n in companies}
        for _n, _co in companies.items():
            for _j in _clean_jobs(_co.get("jobs")):
                _t = str(_j.get("title") or "").strip()
                if _t:
                    _own_by_co[_n].add(_t)
        for _n, _ts in _own_by_co.items():
            _biz_for_hv[_n + "__own"] = frozenset(_ts)
        hit_verdicts, hit_verify_meta = hit_verify.build_verdicts(
            _intended_sem, _all_titles, biz_by_co=_biz_for_hv,
            major=str((profile or {}).get("major") or ""))
    # v18：未知1（有粗略业务描述）/ 未知2（联网检索仍无岗）两类「无具体岗」
    # 企业，匹配端一视同仁，交给大模型按学生当前勾选的意向岗位判断可能招什么。
    # 结果按 (意向岗位 + 企业清单指纹) 缓存，模型不可用时退回中性话术。
    # 本场公布岗位原文模式（event_jobs）禁止新增推断岗位：不调用、不采用该结果。
    if _allow_infer:
        _unknown_input = [c for c in companies.values()
                          if ((c.get("_fair_roster") or {}).get("allow_infer") is not False)]
        unknown_map = unknown_infer.build_map(_unknown_input, _intended)
    else:
        unknown_map = {}
    W = weights_from(raw_profile)
    # 本场口径必须在生成问句之前覆盖：booth / headcount / application 只认
    # 名单自带的这一场，名单里没写就留空，不从全局 booths.json 或上一场继承。
    bm = roster_booths(booths(), (profile or {}).get("fair_id"))
    fb = read_feedback()

    c_list = list(companies.values())
    by_title = _index_titles(companies)
    fam = V2.build_family_map(c_list)
    payload, _ = V2.build_payload(c_list, bm, fam)
    by_name = {r["name"]: r for r in payload}

    _fit_map = _prefetch_fit(companies, llm, enrich, v42, profile)

    # 学生方向（画像×主营复检用）：方向词 + 领域集合，循环里只读不重算
    _dom_kw, _dom_fields = biz_recheck.student_domain(
        profile.get("intended_jobs") or [], profile.get("major") or "")

    return {
        '_moved': _moved,
        'companies': companies,
        'llm': llm,
        'raw_profile': raw_profile,
        '_dir_book': _dir_book,
        'v42': v42,
        'enrich': enrich,
        '_src_count': _src_count,
        'profile': profile,
        'companies': companies,
        '_dropped': _dropped,
        '_conds': _conds,
        'companies': companies,
        '_miss_names': _miss_names,
        'companies': companies,
        '_campus_names': _campus_names,
        '_all_titles': _all_titles,
        '_intended': _intended,
        '_intended_sem': _intended_sem,
        'intent_sem': intent_sem,
        'hit_verdicts': hit_verdicts,
        'hit_verify_meta': hit_verify_meta,
        'unknown_map': unknown_map,
        'W': W,
        'bm': bm,
        'fb': fb,
        'c_list': c_list,
        'by_title': by_title,
        'fam': fam,
        'payload': payload,
        '_': _,
        'by_name': by_name,
        '_fit_map': _fit_map,
        '_dom_kw': _dom_kw,
        '_dom_fields': _dom_fields,
        '_roster_info': _roster_info,
        '_allow_infer': _allow_infer,
        '_job_mode': _job_mode,
    }


@dataclass
class MatchCtx:
    """match_rows 的只读上下文：load_inputs 装载产物的一次性视图。

    以前是 19 个键手动从 st 字典解包进局部变量，键名拼错、漏解包都是
    静默 NameError；换 dataclass 后字段即文档，缺键在构造时就炸。
    assemble 仍读原 st 字典（它还要 _campus_names / _conds / _miss_names）。
    """
    W: dict
    _dir_book: dict
    _dom_fields: dict
    _dropped: list
    _fit_map: dict
    _intended: list
    bm: dict
    by_name: dict
    by_title: dict
    companies: dict
    enrich: dict
    fb: dict
    hit_verdicts: dict
    intent_sem: dict
    llm: dict
    payload: dict
    profile: dict
    unknown_map: dict
    v42: dict
    _allow_infer: bool = True
    _job_mode: str = ""

    @classmethod
    def from_st(cls, st):
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in st.items() if k in known})


@dataclass
class RowPrep:
    """单家企业在循环里算出的行级装配原料（证据段之后、拼行之前）。

    以前这些是巨函数循环体里的 20 多个散装局部变量，段与段之间靠位置
    传递；现在每个纯函数的产出落回这里，_compose_row 只看它 + ev + m。
    """
    growth_flag: str = ""
    jobs: list = field(default_factory=list)
    inferred: list = field(default_factory=list)
    js: str = ""
    src_kind: str = ""
    src_label: str = ""
    ask_jobs: str = ""
    intended_ask: str = ""
    unknown: bool = False
    u: dict = field(default_factory=dict)
    likely: list = field(default_factory=list)
    ask_x: str = ""
    fit_info: dict = field(default_factory=dict)
    fit: str = ""
    basis: str = ""
    infer_text: str = ""
    ask_question: str = ""
    pairs: list = field(default_factory=list)
    # 经历岗复检放行的推断岗名（2026-11-18 二次拍板）：通用岗/实习行业判不出/
    # 两边行业相合的。_recheck_view 拿它判断行级结论要不要改写成 exp_bypass。
    exp_pass: list = field(default_factory=list)
    # 有限对口（行业码 edge）的推断对：照样展示成「推断命中」，但不进正式推断对，
    # 排序时沉到队尾（见 rank_tier）。2026-11-18 用户口径：推断岗也能当命中。
    soft_pairs: list = field(default_factory=list)
    qs: list = field(default_factory=list)
    hits: list = field(default_factory=list)
    misses: list = field(default_factory=list)
    hits_all: list = field(default_factory=list)
    misses_all: list = field(default_factory=list)
    title_total: int = 0
    confirmed: bool = False
    state_final: str = ""
    trust_final: str = ""
    notes_final: list = field(default_factory=list)
    dir_hit: list = field(default_factory=list)
    fbrow: dict = field(default_factory=dict)
    allow_infer: bool = True


def _growth_flag_of(c, erec):
    """成长档位 vs 证据自洽性：档案里标 rising_star 却 growth_hits 为空。

    不改档（改档要人拍板），先在报告里标出来给人看。
    """
    if str(c.get("growth_tier") or "") == "rising_star" and not (erec.get("growth_hits") or []):
        return "档案标 rising_star，但 growth_hits 为空、备注为「%s」——证据不足，待核" % (
            (erec.get("growth_note") or "空")[:40])
    return ""


def _row_intake(ctx, name, c, guard, jobs, inferred):
    """行级原料：岗位来源分类、未知态（无具体岗企业）、现场问句的措辞基础。

    依据「公告视为齐全 → 有就是有，没有就是没有」，与 websearch / 社招
    （清单不齐全，保留并提示现场确认）区别对待的口径在这里落字。
    """
    prep = RowPrep()
    prep.allow_infer = (bool(getattr(ctx, "_allow_infer", True))
                        and ((c.get("_fair_roster") or {}).get("allow_infer") is not False))
    prep.growth_flag = _growth_flag_of(c, ctx.enrich.get(name) or {})
    prep.jobs = jobs
    prep.inferred = inferred
    prep.js = str(c.get("jobSource") or "")
    prep.src_kind, prep.src_label = source_class(c, jobs)
    prep.ask_jobs = "、".join(guard["ask_jobs"][:2]) or "对口岗位"
    # 「是否招 X」的 X 只能是学生自己勾选的意向岗位，不是企业库里已有的岗位名
    prep.intended_ask = ("、".join(list(ctx.profile.get("intended_jobs") or [])[:2])
                         or prep.ask_jobs)
    # 0 岗且来源不保证齐全的，全部交给 unknown_infer 判过；这三种来源都算
    # 「没有岗位公告」，不能只认 未知1/未知2（「未知」这一批曾因此掉进模板兜底）。
    # 本场公布岗位原文模式（allow_infer=False）禁止该推断分支。
    prep.unknown = prep.allow_infer and prep.js in unknown_infer.NO_JOB_SOURCES and not jobs
    prep.u = (ctx.unknown_map.get(name) or {}) if prep.allow_infer else {}
    prep.likely = ([t for t in (prep.u.get("likely") or [])
                    if t in (ctx.profile.get("intended_jobs") or [])][:2]
                   if prep.allow_infer else [])
    prep.ask_x = "、".join(prep.likely) if prep.likely else prep.intended_ask
    return prep


def _fit_verdict(ctx, name, c, prep, state):
    """业务判定：这家单位的主营业务能不能容纳学生的方向。

    旧版这一段是纯模板：把「学生自己勾的意向」写成「模型推断可能招 X」，
    一个字都没读主营，于是房建总包被写成「可能招产品工程师」，学校、
    财务公司、商业综合体也被写成「可能招机械设计工程师」。现在改由
    biz_fit 逐家判 yes/ask/no，依据必须落到主营产品与生产环节上。
    """
    fit_info = {"fit": "ask", "jobs": [], "evidence": [], "basis": "",
                "note": "", "via": "fallback"}
    if state == "inferred" and getattr(prep, "allow_infer", True):
        # 优先用并发预取结果；粗筛没覆盖到的（原 hit 被 guard 降级成 inferred
        # 等）才单条补判，补齐后照样进缓存。
        fit_info = ctx._fit_map.get(name) or fit_one(
            name=name,
            industry=c.get("industry", ""),
            nature=c.get("nature", ""),
            # 主营有两个来源：v42 的 segment（细分业务，118 家基本都有）
            # 和联网补采的 biz_scope（只有一部分有）。旧版只喂后者，
            # 于是 segment 明明写着「奥数竞赛辅导」「商业综合体招商运营」的企业，
            # 模型却判成「主营未明，方向不确定」。
            segment=(v42_view(ctx.enrich.get(name) or ctx.v42.get(name)) or {}).get("segment", ""),
            scope=c.get("biz_scope", ""),
            job_src=prep.js,
            titles=[j.get("title", "") for j in prep.jobs],
            intended=list(ctx.profile.get("intended_jobs") or []))
    # 模型没给出结论（无 key / 超时 / 格式异常）→ 中性档，不替用户判「跳过」
    fit = fit_info["fit"] if fit_info["via"] == "llm" else "ask"
    basis = (fit_info["basis"] or "").strip().rstrip("。")
    return fit_info, fit, basis


def _infer_pack(ctx, name, c, ev, prep):
    """推断段：推断文案、推断命中对、现场问句。输入全从参数来，无副作用
    （诊断列表随返回值交回循环汇总）。

    - 文案：v18 推断话术分三种——库里有岗位相关记录（websearch / 社招 /
      平台转载）如实说 N 条记录未查到对口证据；未知1 / 未知2 由大模型按
      学生当前勾选的意向岗位挑出可能招的 X，判空就如实说关联较弱，绝不
      把假岗位或别的画像结论当成事实；其他 0 岗中性兜底。
    - 命中对：所有企业都建（2026-11-17 用户要求：明确命中企业也要在同一
      箭头位置标推断命中）。口径刻意收紧为「同名或互含」：推断命中本来就
      是提示学生去现场核实的参考，宁可少标不错标——pair_verdict 的职能族
      兜底会把「配方工程师 × 工艺工程师」「高分子研发 × 配方」也放进来，
      对推断岗这种非公告原文的证据太松。互含是最硬的字面证据，两端 JS
      镜像也只做这一条，parity 天然一致。每个意向最多一对，业务链岗优先
      于画像推断岗；与真实命中同岗位名的不重复标（真实命中那栏已亮过）。
    """
    profile_intended = list(ctx.profile.get("intended_jobs") or [])
    m_eff = ev["m_eff"]
    if not getattr(prep, "allow_infer", True):
        # 本场公布岗位原文模式：大模型只负责理解岗位，不负责创造岗位。
        # 只用品名原文/中性问法，绝不调用/采用模型新增岗位名或推断配对。
        live_titles = list(dict.fromkeys(
            str(j.get("title") or "").strip() for j in (prep.jobs or [])
            if str(j.get("title") or "").strip()))
        if live_titles:
            infer_text = ("本场名单列出了 %d 个岗位（%s），暂未与你的方向明确对上；"
                          "可现场向企业确认具体工作内容与专业要求。"
                          % (len(live_titles), "、".join(live_titles[:3])))
            ask_question = ("请问本场列出的「%s」等岗位是否接受我这个方向？"
                            % "、".join(live_titles[:2]))
        else:
            fr = (c or {}).get("_fair_roster") or {}
            if fr.get("placeholders"):
                infer_text = ("本场名单仅有占位内容，岗位资料待补，未检查全部岗位；"
                              "不代表企业不招，建议现场向企业核实。")
            else:
                infer_text = ("本场名单未提供该企业岗位原文，岗位资料待补；"
                              "不代表企业不招，建议现场向企业核实。")
            ask_question = "请问今年招哪些岗位、是否接受我这个方向？"
        qs = _questions(ev["gaps"], ctx.W, m_eff["state"], "ask", infer_text,
                        ask_question,
                        (ctx.profile or {}).get("field_priorities") or ())
        prep.exp_pass = []
        return infer_text, ask_question, qs, [], [], []
    # 方案一的 basis 里已经写了岗位名（「业务链条上设自动化工程师、控制工程师这类岗」），
    # 再跟一句「（模型据此认为对口的是：同两个岗名）」就是同义反复。所以
    # 「等于意向原词」和「basis 里已出现」的都不再重复展示。
    fj = "、".join(prep.fit_info["jobs"]) or prep.ask_x
    ev_join = "、".join(e for e in (prep.fit_info.get("evidence") or [])
                        if e and e not in profile_intended and e not in prep.basis)
    evsuf = ("（模型据此认为对口的是：%s）" % ev_join) if ev_join else ""
    infer_text = _inferred_text(m_eff["state"], prep.fit, prep.fit_info, prep.basis, fj,
                                evsuf, prep.jobs, prep.js, prep.src_label, prep.intended_ask)

    infer_pairs, infer_diag, soft_pairs = [], [], []
    real_set = set(ev["real"])
    ipool = list(dict.fromkeys(
        [str(t or "").strip() for t in (prep.fit_info.get("jobs") or []) if str(t or "").strip()]
        + [str(j.get("title") or "").strip() for j in prep.inferred if j.get("title")]))
    seen_it = set()
    biz_diag_out = []
    # 经历岗复检（2026-11-18 二次拍板）：轴不在专业，在「实习企业行业 × 本家
    # 企业行业」——化工企业的研发岗配互联网实习的研发就不行；通用职能岗、
    # 判不出实习行业的放行。edge 的收进 weak（照样显示、沉队尾）。
    _exp_set = set(ctx.profile.get("exp_jobs") or [])
    _exp_meta = ctx.profile.get("exp_meta") or {}
    for t in ipool:
        for it in profile_intended:
            if it in seen_it or not t:
                continue
            if (t == it or t in it or it in t) and not any(
                    t in r or r in t for r in real_set):
                infer_pairs.append((t, it))
                seen_it.add(it)
                break
        # 画像×主营复检（2026-11-17）：推断命中对同样要主营对得上方向。
        # 推断岗名是模型按画像猜的，不能自证方向 —— 主营文本（行业/细分/
        # 主营范围）里必须出现学生方向词；主营为空/纯「未知」一律不标，
        # 没有业务依据就不该推断（教育出版推断「物流专员」这类就这么拦下）。
        # 诊断按原样在 t 循环内逐次 extend（diag 列表跨轮次累积共享）——
        # 这是历史口径，动它之前先对拍 data/_recheck_diag.json。
        # 经历岗的推断对单拎出来走 exp_recheck（实习行业轴），排前面；
        # 其余照走 filter_infer（专业轴）。
        _exp_all = [p for p in infer_pairs
                    if p[0] in _exp_set or p[1] in _exp_set]
        _exp_r = biz_recheck.exp_recheck(
            _exp_all, _exp_meta,
            str(c.get("ind_code") or "").strip() or None)
        infer_diag.extend(_exp_r["diag"])
        infer_pairs = (_exp_r["kept"]
                       + biz_recheck.filter_infer(
                           [p for p in infer_pairs if p not in set(_exp_all)],
                           ctx._dom_fields, ev["biz_text_rk"],
                           ctx.profile.get("major") or "", diag=infer_diag,
                           name=name,
                           code=(str(c.get("ind_code") or "").strip() or None),
                           soft=soft_pairs))
        soft_pairs = soft_pairs + _exp_r["weak"]
        prep.exp_pass = list(dict.fromkeys(
            [t for t, _it in _exp_r["kept"]]
            + list(prep.exp_pass or [])))
        biz_diag_out.extend(infer_diag)

    # 现场问句也念学生自己的意向岗位。llm_match 里的 verify_question 是
    # 早期按别的画像生成的（如「是不是招供应链管理专员」），与当前意向
    # 岗位不符，再念一次就变成「模型编的岗位 ≠ 你的岗位、却又说可能招
    # 你的岗位」的循环论证 —— 推断企业一律改用这句。
    # 大模型判「都不合适」时不硬塞意向岗位，改成中性的现场问句
    if prep.unknown and not prep.likely:
        ask_question = "请问今年招哪些岗位、是否接受我这个方向？"
    else:
        ask_question = "请问今年是否招%s？" % prep.ask_x

    # 岗位名只在现场问句里念一次：infer_text 正文曾自带「建议现场确认是否招X」，
    # _questions 又拼「（现场问一句：请问今年是否招Y）」，X 取自模型给的 fit.jobs、
    # Y 取自学生勾的意向，两者常不是一组（华海：正文「原料药质量研究员」、
    # 问句「原料药质量研究员、医学专员」）。显著提示里抹掉正文那句，岗位统一由
    # ask_question 给出，学生不会看到同一件事问了两遍、还问出两个不同的岗位。
    infer_text = re.sub(r"建议现场确认是否招[^。]+。$", "", infer_text)
    infer_text = re.sub(r"建议现场问一句是否招[^。]+。$", "", infer_text)
    # 现场提问：权重 × (1 - 证据可信度)，取前 2；推断岗位固定排第一
    qs = _questions(ev["gaps"], ctx.W, m_eff["state"], prep.fit, infer_text,
                    ask_question, (ctx.profile or {}).get("field_priorities") or ())
    # 有限对口的推断对：每轮循环都会重新过滤一遍 infer_pairs，soft 也跟着
    # 重复收，这里去重并按「已算正式推断对」剔除，免得同一对出现两次。
    soft_pairs = [p for p in dict.fromkeys(soft_pairs) if p not in set(infer_pairs)]
    return infer_text, ask_question, qs, infer_pairs, biz_diag_out, soft_pairs


def _recheck_view(ctx, ev, prep):
    """行级复检结论：经历岗放行时改写（2026-11-18 用户二次拍板）。

    经历岗复检轴不在专业，在「实习企业行业 × 本家企业行业」（biz_recheck.
    exp_recheck）：化工企业的研发岗配互联网实习的研发就不行；通用职能岗、
    判不出实习行业的放行。这里把行业码判 edge/out 的行级结论改写成
    exp_bypass 的**唯一依据**是确实有经历岗复检放行的命中——
    ① prep.exp_pass：放行的经历岗推断对；
    ② ev["exp_kept"]：放行的经历岗真实命中（公告岗位名 == 经历岗）。
    复检判 edge 被沉队尾的（weak）不算放行，不改写、保持 code_edge。
    主营真对上的 code_core 不动。
    """
    rk = ev.get("biz_rk")
    if not rk or rk.get("code") not in (_UNCERTAIN_CODES | {"name_dir"}):
        return rk
    exp = set(ctx.profile.get("exp_jobs") or [])
    if not exp:
        return rk
    hits = list(dict.fromkeys(
        [t for t, it in (prep.pairs or []) if t in exp or it in exp]
        + list(prep.exp_pass or [])
        + [t for t in (ev.get("exp_kept") or [])]))
    if not hits:
        return rk
    if rk.get("code") == "name_dir":
        _m = re.search(r"这家是「(.+?)」", str(rk.get("detail") or ""))
        _why = (("这家主营是「%s」，与你专业无关，但公告里真有这个岗，跨行业照算命中" % _m.group(1))
                if _m else "这家主营与你专业无关，但公告里真有这个岗，跨行业照算命中")
    else:
        _why = "行业码原结论：%s" % (rk.get("label") or "有限对口")
    return {"code": "exp_bypass",
            "label": "经历岗放行（按实习行业复检，不按专业）",
            "detail": ("你实习/竞赛做过「%s」这条线；复检按实习企业行业判、不按专业，"
                       "实习行业与这家相合（或属通用职能岗/实习行业没写清）就放行；%s"
                       % ("、".join(dict.fromkeys(hits)), _why)),
            "n_watch": rk.get("n_watch", 0), "n_blocked": rk.get("n_blocked", 0)}


def _compose_row(ctx, name, c, ev, prep, m, sector=None):
    """装配一行报告：证据段(ev) + 行级原料(prep) + 匹配行(m) 拼成最终 dict。

    纯拼装不做判定——所有判定都在前面的纯函数里做完；这里的每个键值
    都有注释说明「给谁看、为什么是这个口径」。
    """
    m_eff, guard = ev["m_eff"], ev["guard"]
    rec = ctx.by_name.get(name, {})
    booth = ctx.bm.get(name, {})
    # 经历岗名单：实习/竞赛 → 校招岗名。这些岗与专业无关是正常的，复检放行。
    _exp_set = set(ctx.profile.get("exp_jobs") or [])
    _v42 = v42_view(ctx.enrich.get(name) or ctx.v42.get(name))
    # 医药细分产业带（2026-11-18 用户实测）：行业枚举里「医药」只有一格，
    # 生物与化学对口的却不是同一批企业。调用方已算过就复用（那里还要用
    # 结论做「名字带生物、主营不是医药」的剔除）；判不出时 rank=None，
    # 排序键按 0 处理，等于不参与。
    _sector = sector if sector is not None else sector_fit.annotate(
        (ctx.profile or {}).get("major") or "",
        sector_fit.classify(c.get("industry"), (_v42 or {}).get("segment") or "",
                            c.get("biz_scope") or ""))

    # MatchDecision（2026-11-28）：匹配决策收敛为单一权威对象。
    # 过去同一件事散在 state / original_state / matched_jobs / dropped_jobs /
    # reason / check_notes / guard / questions / provenance 等行级字段，
    # 改一处要同步多处。这里只写 decision；前端在数据入口一次性展开为
    # 运行时视图（hydrateDecision），下游逻辑照旧读平铺字段，DOM 不变。
    _roster_only = _roster_name_only(c)
    _fair_fr = c.get("_fair_roster") if isinstance(c.get("_fair_roster"), dict) else {}
    _fair_mode = str(_fair_fr.get("mode") or "event_jobs") if _fair_fr else ""
    _archive_mode = _fair_mode == "archive_infer"
    _llm_via = (prep.fit_info.get("via") == "llm") or (prep.u.get("via") == "llm")
    _d_reason = (
        (prep.u.get("reason") or "按行业与主营业务判断，未查到具体岗位公告，建议现场确认。")
        if prep.unknown else
        (("按「%s」行业推断，尚未找到与意向岗位明确对口的证据，建议现场确认。"
          % c.get("industry", "未知")) if prep.state_final == "inferred"
         else (intent_semantics.align_reason(
             [p for p in ev["aligned_all"] if p[0] in ev["real"]], ctx.intent_sem) or m["reason"])))
    _d_verify = (prep.ask_question if prep.state_final == "inferred"
                 else m["verify_question"])
    # —— 有限对口的现场问句（2026-12-10 用户要求）——
    # 行业码 / 主营远段判「有限对口」的命中，不能只在页面角落写一句「名次靠后」，
    # 得给学生一句能直接问出口的话：这家是 X 行业，公告里招 Y，要不要我这个专业。
    # 只取第一条命中岗（问句最多 3 条，不挤掉别的）；没有专业字段时用「我这个专业」。
    _edge_qs = []
    _wk = [(str(p[0] or "").strip(), str(p[1] or "").strip())
           for p in (ev.get("weak") or []) if str(p[0] or "").strip()]
    if _wk and prep.state_final == "hit":
        _jt, _ji = _wk[0]
        _ind = (biz_recheck._code_name(ev.get("biz_code"))
                if ev.get("biz_code") else (c.get("industry") or ""))
        _mj = str((ctx.profile or {}).get("major") or "").strip()
        _edge_qs = [{
            "q": ("你们是%s行业，这次招「%s」——这个岗要%s的学生吗？"
                  % (_ind or "这一行", _jt, (_mj + "专业") if _mj else "我这个专业")),
            "priority": 28, "infer": False, "kind": "edge",
            "why": ("行业码判「有限对口」：企业主行业与你的方向不是一条线，"
                    "但岗位名写了你的方向。现场问一句就能定，不用先跑一趟。"),
        }]
    # —— 交流建议问句（2026-12-10 用户要求）——
    # 与信息缺口不同：按「这个学生的专业/经历 × 这家的 JD 写法」算出来的
    # 「该不该投、会不会被卡」。纯规则填空，零模型消耗，只问网上查不到的。
    _adv_qs = advice_q.build(ctx.profile or {}, c, list(_dedup(m_eff["matched_jobs"])))
    _verify_qs = ([{"q": _d_verify, "priority": 0, "infer": False, "kind": "verify",
                    "why": "模型给出的待核实问句"}] if _d_verify else [])
    # 合并前不截断：先按主题/岗位/实际决策去重，再按档位与优先级取前三；
    # 具体名额缺口存在时，泛化的招聘量建议会被去重掉。
    decisions_q = _merge_questions(
        _edge_qs + _adv_qs + prep.qs + _verify_qs,
        (ctx.profile or {}).get("field_priorities") or ())
    decision = {
        "state": prep.state_final,
        "original_state": guard["original_state"],
        "matched_jobs": (_dedup(m_eff["matched_jobs"]) if prep.state_final == "hit" else []),
        "original_matched_jobs": m["matched_jobs"],
        # 意向对齐时被剔除的岗位名（≠ guard.bad_jobs 幻觉拦截，两者语义不同，不合并）
        "rejected_jobs": ev["dropped_jobs"],
        # 决策日志：一条 reason 主结论 + 若干 check_notes + guard 拦截说明 + 待核实问句。
        # 每条带 kind，前端展开时按 kind 还原，文案一字不改。
        # 2026-11-29：verify 从 reasons 挪进 questions（带 kind=verify），
        # 且不占 prep.qs[:2] 的名额——它是「验证已知」，不是「补缺口」。
        # provenance 删 confidence：三档证据评级既不影响排名，又与岗位来源
        # 权威度无关（校招公告能是 medium、websearch 能是 high），且 low 的
        # 7 家串用判定多由系统自补推断岗通用名撞车造成——标准讲不清。
        # 改为缺口/推断/来源在展示层按类型显著标出，用户自己判断。
        "reasons": ([{"kind": "primary", "text": _d_reason}]
                    + [{"kind": "note", "text": t} for t in prep.notes_final]
                    + [{"kind": "guard", "text": guard.get("note", "")}]),
        "questions": decisions_q[:3],
        "provenance": {
            "method": (("job-profile" if prep.fit_info.get("mode") == "profile" else "biz-fit")
                       if (prep.fit_info.get("via") == "llm" and m_eff["state"] == "inferred")
                       else (prep.u.get("via", "") if prep.unknown else "")),
            "verified": bool(prep.fbrow and prep.fbrow.get("result") == "yes"),
            "evidence_url": "",
        },
        # guard 拆解：展示/拦截动作也是决策的一部分，收进来并去掉重复的 original_state
        "action": guard["action"],
        "masked_jobs": guard["bad_jobs"],
        "ask_job_names": guard["ask_jobs"],
        "display_jobs": guard["display_jobs"],
        "state_fix": guard["state_fix"],
    }
    return {
        # 静态原始层：交给页面按学生当前画像实时重算分数 / 提问 / 队列
        "dims": rec.get("dims", {}),
        # MatchDecision：唯一权威的决策对象。旧平铺字段已删，前端在入口展开。
        "decision": decision,
        "feedback": prep.fbrow or None,
        "name": name, "booth": booth.get("booth", ""), "headcount": booth.get("headcount"),
        "industry": c.get("industry", "未知"), "nature": c.get("nature", "未知"),
        "city": c.get("city", "未知"),
        "province": c.get("province", ""),
        "scale_tier": c.get("scale_tier") or R.classify_scale(
            c.get("nature"), c.get("name", ""), c.get("industry")),
        "priority": m["priority"],
        # state / matched_jobs / original_state / original_matched_jobs /
        # dropped_jobs / reason / verify_question 已收进 decision，不双写。
        # hits/misses 是截断后的展示清单；*_total 是去重后的真实条数，
        # 页面按它标「等 N 个 / 示例 x/y」，避免学生以为企业只招这几类。
        "hits": prep.hits, "misses": prep.misses,
        # 2026-12-10 口径统一：job_count 只算公告/网页原文岗，不含推断岗。
        # 原先把推断岗一起算，「0 个真实岗」的企业显示 18 个岗，报告与页面两头对不上。
        "job_count": len([j for j in prep.jobs
                          if str(j.get("job_source_kind") or "") != INFER_JOB_KIND]),
        # 后端按主营业务方向判定的命中岗位（岗位名不带方向）。前端「岗位语义
        # 命中」标签采信它，否则两栏打架：命中岗位里有、语义命中里没有。
        "dir_hit_jobs": _dedup([d["job"] for d in prep.dir_hit]),
        # 后端裁决的语义命中（统一候选集对齐 + 泛意向方向对齐 + 复核过滤之后、
        # 只留真实岗位名证据）。前端当前画像未改动时直接采信这份，本地重算只
        # 兜底「学生现场改勾选」场景——消除前后端各算一套的打架（2026-11-16）。
        "intent_matches_backend": ([{"intent": it, "job": t, "via": "backend",
                                     "reason": (("本场列有「%s」岗（名单仅列岗位名称，"
                                                 "未核实 JD/学历/待遇）" % t)
                                                if _roster_only else
                                                (("企业档案列有「%s」岗（企业档案来源，非当场公布原文，"
                                                  "未核实 JD/学历/待遇，现场核实）" % t)
                                                 if _archive_mode else
                                                 "后端语义对齐：与「%s」同类（真实岗位名证据）" % it))}
                                    for t, it in ev["aligned_all"] if t in set(ev["real"])]
                                   if prep.state_final == "hit" else []),
        # 推断命中对（2026-11-17 用户要求）：与真实命中同一箭头格式，但显式
        # 标「推断」。前端未改画像时直接采信，换画像走本地同源规则。
        "infer_matches_backend": (
            [{"intent": it, "job": t, "via": "infer", "weak": False,
              "exp": (t in _exp_set or it in _exp_set),
              "reason": ("你实习/竞赛做过这条线，与专业无关也放行，不按专业复检"
                         if (t in _exp_set or it in _exp_set) else
                         (("本场列有「%s」岗（名单仅列岗位名称），按岗位名称与意向"
                           "规则对齐推断，现场核实" % t) if _roster_only else
                          ("企业档案中的推断岗位 · 待确认：按企业档案主营业务推断"
                           "可能招「%s」（非招聘公告原文），现场核实" % t)
                          if _archive_mode else
                          ("大模型按主营业务推断可能招（非招聘公告原文），现场核实"
                           if _llm_via else
                           "按主营业务与岗位名称规则推断可能招（非招聘公告原文），现场核实")))}
             for t, it in prep.pairs]
            # 有限对口（行业码 edge）的推断对：照样算命中、照样显示岗位名，
            # 只是名次沉到队尾、理由写明「复检判有限对口」。2026-11-18 用户
            # 口径：推断岗也能当命中，不显示就没法定位判断依据。
            + [{"intent": it, "job": t, "via": "infer", "weak": True,
                "reason": (("本场列有「%s」岗（名单仅列岗位名称）；复检判有限对口，"
                            "已排到队尾，现场核实" % t) if _roster_only else
                           (("企业档案中的推断岗位 · 待确认：按企业档案主营业务推断"
                             "可能招「%s」（非招聘公告原文）；复检判有限对口，"
                             "已排到队尾，现场核实" % t) if _archive_mode else
                            ("大模型按主营业务推断可能招（非招聘公告原文）；"
                             "复检判有限对口，已排到队尾，现场核实" if _llm_via else
                             "按主营业务与岗位名称规则判有限对口，已排到队尾，现场核实")))}
               for t, it in prep.soft_pairs]),
        "hit_total": len(prep.hits_all), "miss_total": len(prep.misses_all),
        "job_title_total": prep.title_total,
        # v18：无具体岗企业的粗略描述、标签、大模型按意向岗位挑出的可能岗位
        "job_brief": c.get("job_brief", ""),
        "source_kind": prep.js,
        # 非校招企业联网补采的主营范围 / 主要产品（只展示，不进打分）。
        # 报告里以「大模型判断依据：……」一句呈现，解释模型凭什么判断它可能招什么。
        "biz_scope": c.get("biz_scope", ""),
        "llm_basis": ((("大模型判断依据：" if _llm_via else "企业主营背景资料：")
                       + str(c["biz_scope"]).strip())
                      if (str(c.get("biz_scope") or "").strip() and prep.js != "校招公告")
                      else ""),
        "infer_likely": (prep.fit_info["jobs"] or prep.likely),
        # 业务交叉判定：yes / ask / no（no 的页面收进「与你的方向无关」折叠组，
        # 数据不删、展位号不变、导逛路线不变；0 岗 ≠ 不招）。
        "fit": (prep.fit if m_eff["state"] == "inferred" else ""),
        "biz_fit": ({"fit": prep.fit, "basis": prep.basis,
                     "jobs": prep.fit_info["jobs"],
                     # 行业侧岗位名：yes 的岗位级证据（第三栏）。空 = 模型答不出
                     # 这个行业里谁做这类岗，已由 biz_fit._settle 降成 ask，
                     # 只存下来供核对，页面不直接展示。
                     "evidence": prep.fit_info.get("evidence") or [],
                     "note": prep.fit_info.get("note", ""),
                     "via": prep.fit_info["via"]}
                    if m_eff["state"] == "inferred" else {}),
        # 企业真实岗位名（前端做语义命中用；不只是模型预生成的 matched_jobs）
        "job_titles": [j.get("title", "") for j in prep.jobs if j.get("title")],
        # 有确切薪资的岗位 + 该条薪资的出处，供报告「薪酬参考」直接引用（只展示不打分）
        "salary_jobs": [
            {"title": j.get("title"), "salary": j.get("salary"),
             "url": j.get("salary_source_url") or j.get("source_url") or ""}
            for j in prep.jobs if _has_salary(j)
        ],
        # 画像补进来的岗位：大模型按主营推断的常规编制，不是招聘公告原文。
        # 单独给页面标注来源，绝不进 job_titles / 命中判定（见 _clean_jobs）。
        "inferred_jobs": [str(j.get("title") or "") for j in prep.inferred
                          if j.get("title")][:20],
        "inferred_job_notice": (("另有 %d 个推断岗位 · 待确认（大模型按主营业务推断，"
                                 "非招聘公告原文），仅作现场提问参考" % len(prep.inferred))
                                if prep.inferred else ""),
        # 岗位层级分布 + 只差层级被挡下的岗位（主管 / 资深 / 经理）。
        # 只展示、只影响「算不算对口」，不进 calcOne 打分。
        "level_counts": dict(Counter(
            job_level.LEVEL_NAMES.get(job_level.level_of(j.get("title", "")), "未识别")
            for j in prep.jobs if j.get("title"))),
        "level_blocked": ev["lvl_blocked"],
        # 大类岗位名（管培生 / 储备干部 / 研究员）：不是对口证据，
        # 但值得现场问一句「是不是我这个方向」。
        "ask_jobs": ev["ask_blocked"],
        # 画像×主营复检结论（2026-11-17）：{code,label,detail,n_watch,n_blocked}。
        # 前端只读不算，避免前端重算一套分类、两边各说各话。
        "biz_recheck": _recheck_view(ctx, ev, prep),
        # 行业码 + 中文名：前端查表（专业族 × 行业码）和「这家是什么行业」
        # 的解释都读它。码本身来自建库流程，不在前端算。
        "ind_code": str(c.get("ind_code") or ""),
        "ind_name": (biz_recheck._code_name(c.get("ind_code"))
                     if c.get("ind_code") else ""),
        "gaps": ev["gaps"],
        "score": ev["sc"]["score"], "effective_weight": ev["sc"]["effective_weight"],
        "parts": ev["sc"]["parts"],
        "evidence": {"source": c.get("source", ""), "date": c.get("date", ""),
                     "jobSource": c.get("jobSource", "未知"),
                     "jobEvidence": str(c.get("jobEvidence", "未知"))[:80]},
        "infer_notice": prep.infer_text if prep.state_final == "inferred" else "",
        # 展示层：行业地位(多榜) / 成长 / 细分领域 / 4 列岗位来源。
        # 数据源优先 145 家增补档案（同名 145/145），缺失回退 v4.2。
        # rank_hits / segment / evidence 只展示，不进 calcOne。
        "v42": _v42,
        # 细分产业带：生物药 / 化学药 / 中药 / 器械诊断 / 医药流通 / 非医药。
        # 只对「医药」行业码算，rank 是这个专业下的排序档（0 最对胃），
        # 页面据此把同方向的企业排在前面，并在名次理由里写明为什么。
        "sector": _sector,
        "data_src": c.get("data_src") or "",
        # 非企业主体（学校/党政/事业单位）：榜单两维不存在，打分层已跳过
        "non_enterprise": int(c.get("non_enterprise") or 0),
        # 增补档案覆盖了哪些旧值（[旧, 新]），页面可核对，不自作主张
        "enrich_diff": c.get("_enrich_diff") or {},
        # 成长档位与证据不一致时的告警（不静默改档，先标出来给人看）
        "growth_flag": prep.growth_flag,
    }


def _roster_job_rows(c, prep, ev):
    """逐岗判断（内部留档）：本场每个岗位名 + 来源 + 判定。"""
    fr = (c or {}).get("_fair_roster") or {}
    raw_jobs = fr.get("jobs") or []
    if not raw_jobs:
        return []
    real = set(ev.get("real") or []) if ev else set()
    lvl = {str(p.get("job") if isinstance(p, dict) else p)
           for p in (ev.get("lvl_blocked") or [])} if ev else set()
    dropped = set(ev.get("dropped_jobs") or []) if ev else set()
    denied = {str(p[0]) for p in (ev.get("hv_denied") or []) if p} if ev else set()
    asks = {}
    for a in ((ev or {}).get("asks") or []):
        if isinstance(a, dict) and a.get("job") and a["job"] not in asks:
            asks[a["job"]] = str(a.get("kind") or "verify")
    clean_titles = {str(j.get("title") or "").strip()
                    for j in ((prep.jobs if prep else []) or [])}
    out = []
    for j in raw_jobs:
        t = str(j.get("title") or "").strip()
        if not t:
            continue
        kind = str(j.get("roster_kind") or "named")
        if t in real:
            verdict = "hit"
        elif t in lvl:
            verdict = "level_blocked"
        elif t in denied:
            verdict = "review_denied"
        elif t in dropped:
            verdict = "different_function"
        elif t in asks:
            verdict = "ask:" + asks[t]
        elif t not in clean_titles:
            verdict = "filtered_non_job"
        elif kind == "generic":
            verdict = "generic_verify"
        else:
            verdict = "not_matched"
        out.append({
            "title": t,
            "raw": str(j.get("raw_title") or t),
            "kind": kind,
            "verdict": verdict,
            "source": str(j.get("source") or ""),
            "source_row": j.get("source_row"),
            "source_rows": list(j.get("source_rows") or []),
            "source_line": j.get("source_line"),
            "evidence_strength": ("roster_job_name" if verdict == "hit"
                                  else ("ask" if verdict.startswith("ask:") or
                                        verdict in ("generic_verify", "level_blocked")
                                        else "none")),
        })
    return out


def _roster_judge_record(name, c, prep, ev, category, why="", subs=None,
                         in_rank=False):
    fr = (c or {}).get("_fair_roster")
    if not fr:
        return None
    if fr.get("mode") == "archive_infer":
        return None
    placeholders = []
    for p in (fr.get("placeholders") or []):
        if not isinstance(p, dict):
            continue
        placeholders.append({
            "title": p.get("title"), "raw": p.get("raw"), "kind": "placeholder",
            "verdict": "placeholder",
            "source": p.get("source"), "source_row": p.get("source_row"),
            "source_line": p.get("source_line"),
            "why": "占位内容，岗位资料待补；不能据此认定已检查全部岗位或确认无岗",
        })
    m_eff = (ev or {}).get("m_eff") or {}
    return {
        "name": name,
        "fair_id": fr.get("fair_id"),
        "category": category,
        "why": why or "",
        "reasons": list(subs or []),
        "in_rank": bool(in_rank),
        "archive_linked": bool(fr.get("archive_linked")),
        "has_positions_record": bool(fr.get("has_positions_record")),
        "source": dict(fr.get("source") or {}),
        "raw": str(fr.get("raw") or ""),
        "raw_lines": list(fr.get("raw_lines") or []),
        "jobs": _roster_job_rows(c, prep, ev),
        "placeholders": placeholders,
        "generic": list(fr.get("generic") or []),
        "conflicts": list(fr.get("conflicts") or []),
        "matched_jobs": list((ev or {}).get("real") or []),
        "state": str(m_eff.get("state") or (prep.state_final if prep else "")),
        "evidence_strength": ("roster_job_name" if (ev or {}).get("real") else "none"),
        "evidence_boundary": ("仅支持本场名单列出该岗位；不推出专业可投、人数、"
                              "薪资或详细要求"),
    }


def _roster_judge_from_record(name, rec, fair_id, category, why="", subs=None,
                              archive_linked=False):
    """硬约束阶段已被移出 companies 的名单企业：用已落库的岗位记录补逐岗留档。"""
    rec = rec or {}
    jobs = _fair_roster_jobs(rec, fair_id) if rec else []
    return {
        "name": name, "fair_id": fair_id, "category": category,
        "why": why or "", "reasons": list(subs or []), "in_rank": False,
        "archive_linked": bool(archive_linked),
        "has_positions_record": bool(rec),
        "source": dict(rec.get("source") or {}) if isinstance(rec.get("source"), dict) else {},
        "raw": str(rec.get("raw") or ""),
        "raw_lines": list(rec.get("raw_lines") or []),
        "jobs": [{
            "title": j.get("title"), "raw": j.get("raw_title") or j.get("title"),
            "kind": j.get("roster_kind") or "named",
            "verdict": "hard_conflict_not_evaluated",
            "source": j.get("source") or "", "source_row": j.get("source_row"),
            "source_rows": list(j.get("source_rows") or []),
            "source_line": j.get("source_line"),
            "evidence_strength": "none",
        } for j in jobs],
        "placeholders": [
            {"title": p.get("title"), "raw": p.get("raw"), "kind": "placeholder",
             "verdict": "placeholder", "source": p.get("source"),
             "source_row": p.get("source_row"), "source_line": p.get("source_line"),
             "why": "占位内容，岗位资料待补；不能据此认定已检查全部岗位或确认无岗"}
            for p in (rec.get("placeholders") or []) if isinstance(p, dict)
        ],
        "generic": list(rec.get("generic") or []),
        "conflicts": list(rec.get("conflicts") or []),
        "matched_jobs": [], "state": "excluded",
        "evidence_strength": "none",
        "evidence_boundary": "硬约束排除，未进入逐岗方向判断",
    }


def _roster_missing_reason(c, prep):
    """未进榜名单企业的最终归类：无本场岗位资料 / 无方向匹配 / 待核实。"""
    fr = (c or {}).get("_fair_roster") or {}
    if fr.get("mode") == "archive_infer":
        rec_jobs = fr.get("jobs") or []
        placeholders = fr.get("placeholders") or []
        real_titles = [str(j.get("title") or "") for j in rec_jobs
                       if str(j.get("job_source_kind") or "") != INFER_JOB_KIND
                       and str(j.get("roster_kind") or "") != "inferred"]
        if not real_titles:
            if not rec_jobs:
                if placeholders:
                    titles = "、".join(str(p.get("title") or "")
                                      for p in placeholders[:3])
                    return ("no_roster_jobs",
                            "企业档案仅有占位内容（%s），岗位资料待补，未检查全部岗位"
                            % titles, ["占位内容，资料待补"])
                return ("no_roster_jobs",
                        "企业档案未提供该企业岗位资料，不代表不招",
                        ["无企业档案岗位资料"])
            return ("needs_verify",
                    "企业档案仅有推断岗位 · 待确认（非招聘公告原文），"
                    "未命中当前画像，需现场核实",
                    ["仅推断岗位，待确认"])
        if not _has_directed_jobs((prep.jobs if prep else []) or []):
            return ("needs_verify",
                    "企业档案岗位仅为泛岗/方向不明，需现场核实，不自动算对口",
                    ["仅泛岗/方向不明，待核实"])
        return ("no_direction_match",
                "企业档案所列岗位都不在你的方向上，未命中不进榜（档案保留供核对）",
                ["方向不匹配"])
    rec_jobs = fr.get("jobs") or []
    placeholders = fr.get("placeholders") or []
    if not rec_jobs:
        if placeholders:
            titles = "、".join(str(p.get("title") or "") for p in placeholders[:3])
            return ("no_roster_jobs",
                    "本场名单仅有占位内容（%s），岗位资料待补，未检查全部岗位"
                    % titles, ["占位内容，资料待补"])
        if not fr.get("has_positions_record"):
            return ("no_roster_jobs",
                    "本场名单未提供该企业岗位文本（无本场岗位资料），不代表不招",
                    ["无本场岗位资料"])
        return ("no_roster_jobs", "本场名单岗位文本为空（无本场岗位资料），不代表不招",
                ["无本场岗位资料"])
    generic_titles = [str(j.get("title") or "") for j in rec_jobs
                      if str(j.get("roster_kind") or "") == "generic"]
    named_titles = [str(j.get("title") or "") for j in rec_jobs
                    if str(j.get("roster_kind") or "") != "generic"]
    if not named_titles or not _has_directed_jobs((prep.jobs if prep else []) or []):
        if generic_titles:
            return ("needs_verify",
                    "本场仅列出泛岗「%s」，无明确方向，需现场核实，不自动算对口"
                    % "、".join(generic_titles[:3]),
                    ["仅泛岗/方向不明，待核实"])
        if not (prep.jobs if prep else []):
            return ("needs_verify",
                    "本场岗位原文未识别到明确岗位名，需向企业核实",
                    ["岗位原文未识别出岗位名，待核实"])
        return ("needs_verify", "本场岗位仅为泛岗/不分方向，需现场核实",
                ["仅泛岗/方向不明，待核实"])
    return ("no_direction_match",
            "本场名单里的岗位都不在你的方向上，未命中不进榜（清单保留供核对）",
            ["方向不匹配"])


def match_rows(st):
    """匹配段：逐企业算命中 / 推断 / 复检 / 打分，产出一行行报告。

    一行里既有结论（state、matched_jobs）也有依据（hits、biz_recheck、
    parts）。这里不排序、不落盘 —— 顺序和汇总交给组装段。
    巨函数已拆成五个纯函数：_row_intake（来源/未知态）→ _fit_verdict
    （主营判定）→ _infer_pack（推断文案/命中对/问句）→ 循环内证据回流
    → _compose_row（拼行）。上下文统一走 MatchCtx。
    """
    ctx = MatchCtx.from_st(st)
    W = ctx.W
    _dir_book = ctx._dir_book
    _fit_map = ctx._fit_map
    _intended = ctx._intended
    bm = ctx.bm
    by_name = ctx.by_name
    by_title = ctx.by_title
    companies = ctx.companies
    enrich = ctx.enrich
    fb = ctx.fb
    hit_verdicts = ctx.hit_verdicts
    intent_sem = ctx.intent_sem
    llm = ctx.llm
    profile = ctx.profile
    v42 = ctx.v42

    rows = []
    # 校招公告来源、但公告里没有与意向对口岗位的企业：不进榜单，也不推断。
    # 依据「公告视为齐全 → 有就是有，没有就是没有」，与 websearch / 社招（清单不齐全，
    # 保留并提示现场确认）区别对待。清单单独存档，可回溯，不是静默丢弃。
    _campus_nofit = []
    # 业务复核 no 的抑制清单：fit=no 是逐家主营复核的结论（这家公司的业务链条
    # 与学生意向不交叉），它的「推断可能招 X」对用户是噪音。物理专业实测：
    # 31 家 inferred 里 19 家 no，真正该去现场的 yes 被稀释（2026-11-18 用户拍板
    # 「fit=no 抑制推断对」）。与 campus_no_fit 同模式：不进主榜、清单留档可回溯。
    _bizfit_nofit = []
    # 复检诊断汇总：开发期补词表 / 补采集的依据（写 data/_recheck_diag.json）
    _biz_diag_all = []
    judge_map = {}
    st["_roster_judge"] = judge_map
    for name, c in companies.items():
        m = llm.get(name) or {"state": "miss", "priority": 1, "matched_jobs": [],
                              "reason": "", "gaps": [], "verify_question": "", "has_jd": bool(c.get("jobs"))}
        # 安全兜底：无具体岗企业（未知1/未知2）即使缺 llm_match 行，也按 inferred 处理，
        # 交给 unknown_infer 动态判定，绝不直接 miss 出榜（match_fill 已跳过这类企业）。
        if (str(c.get("jobSource") or "") in ("未知1", "未知2")) and not c.get("jobs") and m["state"] == "miss":
            m = dict(m)
            m["state"] = "inferred"
        # 行级 matched_jobs 是早期按别的画像跑的匹配结果，常含「管培生」「业务推动」
        # 「区域总监助理」这类只共享通用词、或干脆跨职能的岗位名；先按与语义层同一套
        # 确定性规则对齐到当前意向。只收紧岗位名，不删企业（0 岗≠不招）。
        # 注意：变量名不能叫 _dropped —— 那会覆盖上面硬约束/教培剔除的企业清单，
        # 导致 payload.hard_filter.dropped 永远显示 0（被剔除的 12 家教培无处可查）。
        # 判断「大类岗位名能不能算对口」要看公司业务：供应链公司的「管培生」
        # 可以算「供应链管培生」，新材料公司的「管培生」只能问一句。
        # 细分业务描述在 145 家增补档案里（companies 表 segment 全空），
        # 复检必须拿到它，否则等于拿半截主营判方向。
        _seg = (v42_view(enrich.get(name) or v42.get(name)) or {}).get("segment", "")
        ev = _evidence(name, c, m, intent_sem, hit_verdicts, by_title, _dir_book,
                       _intended, profile, W, bm, seg=_seg)
        m_eff = ev["m_eff"]
        _biz_diag_all.extend(ev["biz_diag"])

        prep = _row_intake(ctx, name, c, ev["guard"],
                           _clean_jobs(c.get("jobs")), _inferred_jobs(c.get("jobs")))
        prep.fit_info, prep.fit, prep.basis = _fit_verdict(ctx, name, c, prep, m_eff["state"])
        (prep.infer_text, prep.ask_question, prep.qs, prep.pairs,
         pack_diag, prep.soft_pairs) = _infer_pack(ctx, name, c, ev, prep)
        _biz_diag_all.extend(pack_diag)

        prep.hits, prep.hits_all, prep.misses, prep.misses_all, prep.title_total = \
            _hits_and_misses(m_eff["matched_jobs"], prep.jobs)

        # ---- v7 现场核实回流：反向修正企业端证据等级 ----
        prep.fbrow = fb.get(name)
        (prep.state_final, prep.trust_final, prep.notes_final,
         prep.confirmed, prep.dir_hit) = _final_state_notes(
            m, m_eff, ev["trust"], ev["check_notes"], prep.fbrow, ev["dropped_jobs"],
            ev["dir_notes"], ev["real"], ev["asks"], ev["lvl_blocked"])

        if prep.confirmed:
            prep.qs = [q for q in prep.qs if not q.get("infer")]

        def _mark(category, why="", subs=None):
            rec = _roster_judge_record(name, c, prep, ev, category, why, subs, False)
            if rec is not None:
                judge_map[name] = rec
            return rec

        # 本场公布岗位原文模式（非档案模式）下，没有可解析岗位的企业（无岗位/
        # 占位/坏记录/原文被过滤）直接按资料待补留档，不让行业码/主营等判据
        # 抢先改写成「不招/方向不符」，也不降级为整场推断模式。
        _fr_row = c.get("_fair_roster") if isinstance(c.get("_fair_roster"), dict) else {}
        if (_fr_row and _fr_row.get("mode") != "archive_infer"
                and not prep.jobs
                and not (prep.fbrow and prep.fbrow.get("result") == "yes")):
            _ncat, _nwhy, _nsubs = _roster_missing_reason(c, prep)
            _mark(_ncat, _nwhy, _nsubs)
            _bizfit_nofit.append({
                "name": name,
                "why": _nwhy,
                "category": _ncat,
            })
            continue

        # —— 校招公告「没有就是没有」——
        # 校招公告的岗位清单视为齐全：公告里没有对口岗位，就是这家今年（公告范围内）
        # 不招这个方向，不该再以「推断可能招」的口吻出现在报告里。
        #
        # 这条必须放在**语义降级之后**判断。llm_match 里有 11 家早期按更宽口径判成
        # hit（普洛药业、比特大陆、古茗、圣奥…），公告里其实一个对口岗都没有；上面
        # 826 行那个排除只认「原始 state == inferred」，对它们无效，于是它们被语义层
        # 降级成 inferred 后，反而带着「建议现场确认是否招数据分析师」出场 ——
        # 与「有就是有，没有就是没有」正好相反。
        # 现场已确认招（fbrow=yes）的企业不在此列：那是事实，不是推断。
        # 2026-12-09 用户拍板：**不再按「公告里其他岗位没有对口的」整家排除**。
        # 只保留三条判据——主营×岗位、专业×意向、实习×实习企业主营。
        # 「公告视为齐全所以这家不招」这条属于拿别的岗位替这家企业下结论，
        # 直接停用（代码留着，便于回退）；这类企业留下的结论是「推断待核实」。
        if (False and prep.state_final == "inferred" and prep.jobs
                and _has_directed_jobs(prep.jobs)
                and not (prep.fbrow and prep.fbrow["result"] == "yes")
                and source_class(c, prep.jobs)[0] == "campus"):
            # 因主营复核被判「别的行业」而落地成 0 对的，把原因写进排除清单：
            # 不然企业悄悄从榜上消失，看不出是公告没有还是主营对不上。
            _bk_why = ("；主营复核：" + (ev["biz_rk"] or {}).get("detail", "")
                       if (ev["biz_rk"] or {}).get("code") == "biz_other" else "")
            _campus_why = ("校招公告里 %d 个岗位，没有与意向对口的%s；公告视为齐全，不再推断"
                           % (prep.title_total, _bk_why))
            _mark("no_direction_match", _campus_why, ["校招公告无对口岗位"])
            _campus_nofit.append({
                "name": name,
                "why": _campus_why,
                "category": "no_direction_match",
                "sample": [j.get("title", "") for j in prep.jobs][:6],
            })
            continue

        # —— 业务复核 no → 抑制推断对（2026-11-18 用户拍板）——
        # fit=no 只可能来自 llm 复核（无 key / 超时时 _fit_verdict 回落中性档
        # ask，不替用户判「跳过」），所以这里不需要再验 via。推断命中本来就是
        # 「建议现场核实」的参考，复核已判主营方向不交叉的，继续展示只会淹没
        # 真正该去的几家。现场确认招（fbrow=yes）的不在此列：事实，不是推断。
        if (prep.state_final == "inferred" and prep.fit == "no"
                and not (prep.fbrow and prep.fbrow["result"] == "yes")):
            _fit_why = ("主营复核判方向不交叉：%s" % prep.basis) if prep.basis \
                else "主营复核判方向不交叉"
            _mark("no_direction_match", _fit_why, ["主营方向不交叉"])
            _bizfit_nofit.append({
                "name": name,
                "why": _fit_why,
                "category": "no_direction_match",
            })
            continue

        # —— 名字带「生物」、主营却是别的行当：这不是医药这一行的对口 ——
        # 2026-11-18 用户实测生物专业：多恩生物（纺织印染助剂）、江苏功成
        # （卫生杀虫剂）凭企业名里的「生物」两个**字**过了主营闸门，还各凭一个
        # 通用岗（研发工程师 / 工艺工程师）算成明确命中。名字是工商名，不是业务
        # ——主营闸门吃的是「企业名 + 行业 + 细分」，名字里的词把主干淹了。
        # 只对生物类专业生效（别的专业各有各的主营闸门），且只撤「医药」行业码
        # 下的非医药带，撤下的企业进 biz_fit_no 留档，可回溯。
        _sector = sector_fit.annotate(
            (profile.get("major") or ""),
            sector_fit.classify(c.get("industry"), _seg, c.get("biz_scope") or ""))
        if (sector_fit.family_of(profile.get("major") or "")
                and _sector.get("band") == sector_fit.BAND_OTHER):
            _sec_why = ("名字里带「生物」，主营其实是%s（%s），不是医药这行"
                        % (_sector.get("label") or "别的行当",
                           _sector.get("why") or "主营描述如此"))
            _mark("no_direction_match", _sec_why, ["主营不是医药这一行"])
            _bizfit_nofit.append({
                "name": name,
                "why": _sec_why,
                "category": "no_direction_match",
            })
            continue

        # —— 行业码复核判「不是这个方向」（code_out）且没有任何真实命中 → 撤榜 ——
        # 2026-11-18 用户口径：「复检判 no 的应该 pass，不是放后」。主营复核判
        # no 的已经在上面的分支撤了；行业码判 out（不是这个方向）与它是同一个
        # 意思，不该只靠分层垫到队尾。有真实命中岗（real 非空）的不撤：那是有
        # 公告原文撑着的，交给分层处理。
        _rk_code = (ev.get("biz_rk") or {}).get("code")
        # 2026-12-09：模型已判 hit 且点得出岗位名时，行业码不能推翻它。
        # 行业码表没有「计算机/软件」这一类，柏楚（算法/C++/AI 岗，模型命中三个）
        # 就是被 code_out 这道挡掉的。模型判定优先于粗粒度行业码。
        _model_says_hit = (str((m or {}).get("state") or "") == "hit"
                           and bool((m or {}).get("matched_jobs")))
        if (_rk_code == "code_out" and not ev.get("real")
                and prep.state_final != "hit" and not _model_says_hit):
            _co_why = ("行业码复核判「不是这个方向」，与你的意向不交叉；"
                       "也没有任何岗位证据，不进榜")
            _mark("no_direction_match", _co_why, ["行业码判方向不交叉"])
            _bizfit_nofit.append({
                "name": name,
                "why": _co_why,
                "category": "no_direction_match",
            })
            continue

        # —— 未命中不再用推断占榜（2026-12-10 用户拍板）——
        # 校招公告 / 网页资料都拿到了，仍未命中，就说明这份材料里没有这个方向的岗。
        # 推断岗只作现场参考，不再占名次、不再撑「67 家进榜」这个数。
        # 现场已确认招（fbrow=yes）是事实，不在此列。
        # 三类都进排除清单：0 个真实岗（只有推断岗）、岗位完全不沾、岗位沾边
        # 但没通过命中三门槛——清单保留，便于回查是不是判定误伤。
        # 2026-12-12 用户口径修正：「未命中不占榜」只针对**真未命中**；推断命中
        # 也算命中，照样占名次，只是排在有限对口之后（见 fit_band）。
        # 所以这里只拦「一条推断对都没有、也没有现场确认」的那种。
        # 2026-12-12 用户拍板（选 A）：复核明确否决（v=0）的对，企业不再靠推断占榜。
        # 原来「未命中不占榜」只顾「一条推断对都没有」，运达被复核判 0 后仍有推断对
        # （unknown_infer 按行业编的岗），于是「判了否决还能算推断」——逻辑自相矛盾。
        # 现在：有复核否决 且 没有其它真实命中 → 不进榜，只留展位号供现场参考。
        _hv_veto = bool(ev.get("hv_denied")) and not ev.get("real")
        if (_hv_veto
                and not (prep.fbrow and prep.fbrow["result"] == "yes")):
            _hv_why = ("复核（企业主营 × 学生专业）判这个岗不对口，已撤下；"
                       "推断岗不再替你占名次。展位号保留，现场可自行确认。")
            _mark("no_direction_match", _hv_why, ["复核否决不对口"])
            _bizfit_nofit.append({
                "name": name,
                "why": _hv_why,
                "category": "no_direction_match",
            })
            continue
        _has_infer = bool(prep.pairs or prep.soft_pairs)
        if (prep.state_final != "hit"
                and not (prep.fbrow and prep.fbrow["result"] == "yes")
                and not _has_infer):
            _real_n = len([j for j in prep.jobs
                           if str(j.get("job_source_kind") or "") != INFER_JOB_KIND])
            _cat = None
            if c.get("_fair_roster"):
                _cat, _cwhy, _csubs = _roster_missing_reason(c, prep)
                _mark(_cat, _cwhy, _csubs)
                _why_txt = _cwhy
            else:
                _fn_why = ("公告 / 网页里的岗位都不在你的方向上，未命中不进榜"
                           if _real_n else
                           "只有推断岗、没有公告原文岗位，不进榜")
                _why_txt = _fn_why + "（清单保留供核对，可回查是否判定误伤）"
            _bizfit_nofit.append({
                "name": name,
                "why": _why_txt,
                "category": _cat or ("no_direction_match" if _real_n else "no_roster_jobs"),
            })
            continue

        _row = apply_jd_hits(_compose_row(ctx, name, c, ev, prep, m, sector=_sector),
                             c, ctx.profile)
        _rv = _roster_judge_record(name, c, prep, ev, "in_rank", "", [], True)
        if _rv is not None:
            if (not ev.get("real") and not _has_infer
                    and not _has_directed_jobs(prep.jobs)):
                _rv["category"] = "needs_verify"
                _rv["reasons"] = ["泛岗/方向不明，待核实"]
            _row["roster_evidence"] = _rv
            judge_map[name] = _rv
        rows.append(_row)

    # 名次只由排序分决定。

    # 名次只由排序分决定。
    # 段内不排序，名次统一由 assemble() 定（见那里的 rank_tier 与排序键）。
    # 2026-11-18 纠偏：早先「分数高就先去问一句」的口径，会让一家没有对口
    # 岗位、只有行业推断的企业凭 85.2 分排在有实岗的企业前面（材料专业的
    # 半导体公司就是这么冒到第 1 名的）。现在分数只在「同层」内生效。
    # （历史注：fit=no 曾走「顺延到队尾 + 折叠组」，2026-11-18 起改为直接撤出
    # 主榜、进 biz_fit_no 留档；下面的排序键保留 fit=no 分支作防御，正常已空。）
    return rows, _campus_nofit, _bizfit_nofit, _biz_diag_all


# ── 主榜分层：复检判「有限对口」的往后，管培生垫底 ────────────────────
# 2026-11-18 用户定的规矩，起因是材料专业的榜单第 1 名是一家半导体企业
# （睿创微纳）：它按行业推断出来的对口，复检判的却是「行业码有限对口，
# 只放通用职能岗」——等于复检自己都没确认对口，却凭城市/性质/行业地位
# 攒的 85.2 分压过一堆有真实岗位名单的企业。
# 用户原话：「推断有岗命中的正常排，而是复检判断有限对口的这个，复检失效了，
# 他不确定的往后排，正常的没岗位推断的，和我的方向一致，岗位一致，那就正常排」
#
# 所以分层看的是**复检结论**，不是「有没有岗位名」：
#   0 正常     —— code_core（行业码对口）/ name_dir（岗位名自带方向词）/
#                 没有复检结论。推断来的也算，只要方向和岗位对得上。
#   1 不确定   —— code_edge（有限对口，只放通用职能岗）/ code_out（不是这个
#                 方向）/ biz_other（主营是别的行业）：复检没能确认，往后排。
#   2 管培生类 —— 看得见的岗全是管培生/储备干部/轮岗，谁都能投，垫最后。
# 层内才比分数：分数只衡量城市/企业性质/行业地位，本来就不含岗位匹配度，
# 不能跨层把「复检都不确定」的企业顶到确定对口的前面。
_GENERIC_ROLE = ("管培", "培训生", "储备干部", "储干", "储备生", "轮岗",
                 "校招生", "见习")

# 复检说「这里只是沾边 / 压根不是这个方向」的结论码。三类的共同点是
# **复检没能确认对口**：行业码有限对口、行业码不是这个方向、主营是别的行业。
# （`biz_other` 在 biz_recheck 里本来就算 drop，只是历史原因行没真撤下——
#  2026-11-18 实测法学、新闻两个用户的榜首就是它，学生一看就知道不对。）
# 刻意先不含 biz_weak / biz_missing / biz_no_word：它们表示「主营只是沾边」
# 或「查不到主营」，当前榜单里没出现过，先不扩大范围，出现后再定。
_UNCERTAIN_CODES = frozenset(["code_edge", "code_out", "biz_other"])
# 复检**确认过方向**的结论码：有这两个码的行，即便还没拿到岗位公告，也按
# 「方向一致」正常排（2026-11-18 用户口径）。与 _UNCERTAIN_CODES 互斥。
_CONFIRMED_CODES = frozenset(["code_core", "name_dir"])


def _is_generic_role(title):
    """岗位名是不是「谁都能投」的泛岗（管培生 / 储备干部 / 轮岗 / 校招生）。

    这类名字不携带方向信息：金融公司的「管培生」和物流公司的「管培生」
    字面一模一样。所以它是「不确定」的证据，不能当「对口」用。
    """
    t = str(title or "").strip()
    return bool(t) and any(g in t for g in _GENERIC_ROLE)


def _row_job_titles(row):
    out = []
    for j in (row.get("matched_jobs") or []):
        t = j.get("title") if isinstance(j, dict) else j
        t = str(t or "").strip()
        if t:
            out.append(t)
    return out


def recheck_code(row):
    """这一行的复检结论码（没有复检就返回空串）。"""
    return str((row.get("biz_recheck") or {}).get("code") or "")


def _no_job_evidence(row):
    """推断态、却拿不出一条岗位证据的行（2026-11-18 用户实测后的新分层）。

    现象：生物画像的榜上第 2 名古茗（茶饮）、第 5 名跨境电商、第 7/8 名教育机构、
    第 12 名人事考试中心，卡片上只有「推断待核实」四个字——因为主营复核把它们的
    推断对全撤了（行业码不在本专业核心带上、主营文本里没有方向词），可 state 还
    留在 inferred，于是凭城市/性质/行业地位攒的 71.9 / 57.1 分排在有真实 JD 的
    企业前面。用户原话：「怎么又来这种推断待证实，却不给命中啥的在排行表里」。

    判据（缺一不可，全满足才算「没有证据」）：不是明确命中、没有真实命中对、
    没有推断命中对、没有「问一句」的大类岗（管培生）、复检也没给确定结论。
    复检判了 code_core / name_dir 的照样正常排——那是「方向确认过、只是没拿到
    公告」，与「什么都没确认」不是一回事（见 test_推断但方向一致_不下沉）。
    """
    # 2026-12-12：state 只在 decision 里（前端 hydrateDecision 才会把它平铺到
    # row.state），排序发生在 hydrate 之前的后端，所以这里必须回退读 decision。
    # 只读顶层会恒为 None → 命中企业被当成「没有岗位证据」下沉。
    state = (row.get("decision") or {}).get("state") or row.get("state") or ""
    if state == "hit":
        return False
    if row.get("intent_matches_backend") or row.get("infer_matches_backend"):
        return False
    if row.get("ask_jobs") or row.get("hits") or row.get("dir_hit_jobs"):
        return False
    return recheck_code(row) not in _CONFIRMED_CODES


def rank_tier(row):
    """对口确定度分层（0 正常 / 1 复检判不确定 / 2 只看得见管培生 / 3 无岗位证据）。

    **前端 report.js 的 fitTier() 必须与此逐条同规则**：页面会把 rows
    拿过去自己再排一遍，两端一旦不同源，同一家企业前后端名次就不一样。
    """
    js = _row_job_titles(row)
    if js and all(_is_generic_role(t) for t in js):
        return 2
    if recheck_code(row) in _UNCERTAIN_CODES:
        return 1
    if _no_job_evidence(row):
        return 3
    return 0


def _only_ask(row):
    """没命中、也没有推断岗，只能现场问一句的企业（前端 onlyAsk 同义）。

    原型：`state!='hit' && !infer_matches.length && ask_jobs.length`。
    保留它是因为「只能问一句」比「有推断线索」更虚，层内该垫底。
    """
    # 同上：后端排序时 row 还没有平铺的 state，必须读 decision.state。
    # 2026-12-12 前这里读顶层 → 9 家「有命中岗、附带一句现场问句」的企业
    # 被误判为 only-ask，沉到同档末尾（运达 76.8 分排到 43.9 分之后）。
    state = (row.get("decision") or {}).get("state") or row.get("state") or ""
    return (state != "hit"
            and not (row.get("infer_matches_backend") or [])
            and bool(row.get("ask_jobs") or []))


def sector_rank(row):
    """细分产业带档位（0 最对胃）；没算过 / 该专业不分带 → 0，不参与排序。

    2026-11-18 用户实测：生物专业上榜的 11 家全是「医药」，科伦（大输液）、
    久安（注射剂）、普洛（原料药）排在最前，做疫苗 / 细胞基因治疗的反倒靠后。
    行业枚举里「医药」只有一格，但生物对的是生物药、化学对的是原料药与制剂，
    这几条产业带必须分开排。判据见 sector_fit（只看主营描述，企业名不算证据）。
    """
    v = (row.get("sector") or {}).get("rank")
    return int(v) if isinstance(v, int) else 0


_MAJOR_KEYS = ("化学", "化工", "材料", "机械", "电气", "电子", "计算机", "软件",
               "生物", "环境", "食品", "制药", "药学", "土木", "会计", "金融",
               "自动化", "通信", "光学", "能源", "安全")


def _major_tokens(major):
    """学生专业 -> 用于在 JD 里找专业的词（专业全名 + 学科大类）。"""
    m = str(major or "").strip()
    if not m:
        return []
    toks = [m]
    toks += [k for k in _MAJOR_KEYS if k in m]
    return list(dict.fromkeys([t for t in toks if len(t) >= 2]))


_DIR_WORDS_IN_TITLE = ("化学", "化工", "材料", "分析", "化验", "质检", "合成", "制剂",
                       "色谱", "电化学", "制药", "生物", "发酵", "环境", "安全",
                       "食品", "检测", "机械", "电气", "电子", "设备", "结构",
                       "软件", "算法", "销售", "财务", "人力", "采购", "物流",
                       "光学", "镀膜", "封装", "工艺")


def _is_directionless_role(title):
    """岗位名只写到「工程师/技术员/研发/技术」这一层，没写方向。

    这类岗必须靠 JD 或主营才能判，正是 2026-12-12 用户说的「泛化岗位」。
    """
    t = str(title or "").strip()
    if not t:
        return False
    if not any(k in t for k in ("工程师", "技术员", "研发", "技术")):
        return False
    return not any(k in t for k in _DIR_WORDS_IN_TITLE)


def apply_jd_hits(row, c, profile):
    """泛化岗的 JD 优先判定（2026-12-12 用户口径）。

    岗位名不带方向（研发工程师 / 技术员 / 工艺工程师）时，先看公告 JD 里写的
    专业要求：**写了学生这个专业，就直接判对口**，不再让模型从企业主营去猜。
    JD 里没有专业信息，才回到原来的主营复核路径（由上游判定负责）。

    只在"JD 明写专业"这一种情形生效，所以不会把没有依据的岗判进来；
    判定依据落 decision.reasons，页面上能看见原话。
    """
    major = str((profile or {}).get("major") or "").strip()
    toks = _major_tokens(major)
    if not toks:
        return row
    d = row.get("decision") or {}
    # 已经判成 hits 的，方向判定已经给出了依据 —— 不改写它的主结论，
    # JD 这条只负责把「方向判不出来」的那些补成命中。
    if d.get("state") == "hit":
        return row
    hits = []
    for j in (c.get("jobs") or []):
        t = str(j.get("title") or "").strip()
        rq = str(j.get("requirements") or "")
        if not t or "专业" not in rq:
            continue
        if not _is_directionless_role(t):
            continue
        if any(k in rq for k in toks):
            hits.append(t)
    if not hits:
        return row
    d = row.get("decision") or {}
    cur = list(d.get("matched_jobs") or [])
    new = [h for h in _dedup(hits) if h not in cur]
    if not new and d.get("state") == "hit":
        return row
    d["state"] = "hit"
    d["matched_jobs"] = _dedup(cur + new)
    # 契约：decision 是闭集，且 reasons 里的 primary 恰好一条 —— 所以改原主结论
    # 的文字，不新增字段、不新增 primary 条。
    _jd_text = ("岗位名没写方向，但公告 JD 写明了「%s」，按原文判为对口（不靠主营推断）"
                % major)
    _reasons = d.get("reasons") or []
    if _reasons and isinstance(_reasons[0], dict):
        _reasons[0]["text"] = _jd_text
    else:
        d["reasons"] = [{"kind": "primary", "text": _jd_text}]
    d["reasons"] = _reasons
    row["decision"] = d
    return row


def fit_band(row):
    """四档对口带（2026-12-12 用户定）。

    0 完全对口 —— 有真实岗位命中，且复核没判「有限对口」
    1 有限对口 —— 命中成立，但行业码/主营复核只到「这个岗要你这个专业吗」这一层
    2 推断命中 —— 公告里没有你的岗，按主营业务推断可能招；也算命中，
                  但排在所有有限对口之后（用户原话：推断命中也是命中）
    3 其余     —— 只有问句 / 没有任何岗位证据

    **前端 fitBand() 必须与此逐条同规则**：页面会把 rows 拿过去自己再排一遍，
    两端一旦不同源，同一家企业前后端名次就不一样。
    """
    state = (row.get("decision") or {}).get("state") or row.get("state") or ""
    code = str((row.get("biz_recheck") or {}).get("code") or "")
    has_infer = bool(row.get("infer_matches_backend") or [])
    if state == "hit":
        if code == "code_edge" or bool((row.get("biz_recheck") or {}).get("weak")):
            return 1
        return 0
    if has_infer:
        return 2
    return 3


def rank_sort_key(row):
    """主榜排序键：先分层，层内再按细分产业带，最后才比分数。

    抽成函数是为了能被测试直接调用 —— 名次规则现在有「分层」「细分」
    「层内比分数」三段，散在 sort 的 lambda 里没法单独验证。
    """
    return (
        1 if (row.get("feedback") or {}).get("result") == "no" else 0,
        fit_band(row),
        1 if (row.get("fit") == "no" and (row.get("biz_fit") or {}).get("via") == "llm"
             and row["decision"]["state"] == "inferred") else 0,
        rank_tier(row),
        1 if _only_ask(row) else 0,
        # 细分产业带：同一条产业带的企业先聚在一起（生物药 > 器械诊断 > 化学药
        # > 非医药），再在带内比城市/性质/行业地位攒出来的分数。不分带的专业
        # 全是 0，等于规则不变。
        sector_rank(row),
        -row["score"],
        0 if row["decision"]["state"] == "hit" else 1,
        str(row.get("booth") or "999"),
        row["name"])


def apply_roster(fair_id, rows, dropped, bizfit_nofit, campus_nofit,
                 campus_names, miss_names, judge=None, roster_info=None):
    """按参会名单收口榜单：只留名单里的企业，并逐条记下没进榜的原因。

    名单为空（没导入 / 冷克隆 / 种子库没有这张表）→ 原样返回，`count=0`。
    四个排除清单也一起收口：否则报告里会列出「这场会根本没有的企业为什么没进榜」，
    学生看着莫名其妙。

    返回 (rows, bizfit_nofit, campus_nofit, campus_names, miss_names, block)；
    block 落到 payload 的 `roster` 段，前端据此说明「本榜只排名单里的 N 家」。
    可选 judge / roster_info：内部逐企判定留档，用于把未进榜原因分成
    无本场岗位资料 / 无方向匹配 / 硬条件冲突 / 待核实，并保留逐岗判断。
    """
    names = roster_store.get_names(fair_id)
    block = {"count": 0, "in_rank": 0, "missing": []}
    if (roster_info or {}).get("not_ready"):
        block["pending"] = True
        block["reason"] = (roster_info or {}).get("reason") or "场次未登记"
        return [], [], [], [], [], block
    if not names:
        registered = roster_store.has_event(fair_id)
        if match_context() == "strict":
            if not registered:
                raise ValueError("场次未登记：%s" % fair_id)
            block["pending"] = True
            block["reason"] = "本场名单尚未发布"
            return [], [], [], [], [], block
        # 兼容上下文：正式场次但名单还没发布仍按 pending；未登记沿用旧口径。
        if registered:
            block["pending"] = True
            return [], [], [], [], [], block
        return rows, bizfit_nofit, campus_nofit, campus_names, miss_names, block
    keep = set(names)
    notes = roster_store.get_notes(fair_id)
    judge = judge or {}
    roster_info = roster_info or {}
    pos_map = roster_info.get("positions") or {}
    archive_set = set(roster_info.get("archive_names") or [])
    dropped_map, why_of, cat_of = {}, {}, {}
    for it in list(dropped or []):
        if isinstance(it, dict) and it.get("name"):
            dropped_map.setdefault(it["name"], it)
    for it in list(dropped or []) + list(bizfit_nofit or []) + list(campus_nofit or []):
        if isinstance(it, dict) and it.get("name") and it["name"] not in why_of:
            why_of[it["name"]] = it.get("why") or "没进榜"
            cat_of[it["name"]] = it.get("category") or ""
    # 只留了名字、没留理由的那批（excluded_miss）：它们**不是**「库里没资料」，
    # 而是「岗位记录 / 校招公告里没有与你所报方向对口的岗位」。2026-11-18 实测：
    # 132 家名单里 61 家落到这里，页面统一写成「库里没有可用资料，或没匹配上」，
    # 老师会以为数据没抓到（企业端的搜索明明 131 家都补到岗了）。
    for n in (miss_names or []):
        why_of.setdefault(
            n, "岗位记录里没有与你所报方向对口的岗位（已排除，不进榜；"
               "企业资料与展位都在，现场可以顺路问一句）")
    rows = [r for r in rows if r.get("name") in keep]
    bizfit_nofit = [x for x in (bizfit_nofit or [])
                    if isinstance(x, dict) and x.get("name") in keep]
    campus_nofit = [x for x in (campus_nofit or [])
                    if isinstance(x, dict) and x.get("name") in keep]
    campus_names = [n for n in (campus_names or []) if n in keep]
    miss_names = [n for n in (miss_names or []) if n in keep]
    in_rank = {r["name"] for r in rows}

    def _missing_item(n):
        j = judge.get(n)
        if j is None and n in dropped_map and registry_has_roster(n):
            j = _roster_judge_from_record(
                n, pos_map.get(n), fair_id,
                dropped_map[n].get("category") or "hard_conflict",
                dropped_map[n].get("why") or "", [dropped_map[n].get("why") or ""],
                archive_linked=(n in archive_set))
        if j is not None and isinstance(j, dict):
            cat = str(j.get("category") or cat_of.get(n) or "no_roster_jobs")
            why = j.get("why") or why_of.get(n) or notes.get(n) or "没进榜"
            if cat == "no_roster_jobs" and notes.get(n):
                why = notes.get(n)
            subs = list(j.get("reasons") or [])
            if not subs and why:
                subs = [why]
            return {
                "name": n, "why": why, "category": cat, "reasons": subs,
                "in_rank": False,
                "jobs": j.get("jobs") or [],
                "placeholders": j.get("placeholders") or [],
                "source": j.get("source") or {},
                "raw": j.get("raw") or "",
                "raw_lines": j.get("raw_lines") or [],
                "conflicts": j.get("conflicts") or [],
                "archive_linked": bool(j.get("archive_linked")),
                "has_positions_record": bool(j.get("has_positions_record")),
                "evidence_strength": j.get("evidence_strength") or "none",
                "evidence_boundary": j.get("evidence_boundary") or "",
            }
        cat = cat_of.get(n) or ("hard_conflict" if n in dropped_map else
                                "no_roster_jobs")
        why = why_of.get(n) or notes.get(n) or "库里没有可用资料，或没匹配上"
        return {"name": n, "why": why, "category": cat, "reasons": [why],
                "in_rank": False}

    def registry_has_roster(n):
        return bool((n in pos_map) or roster_info.get("active"))

    missing = [_missing_item(n) for n in names if n not in in_rank]
    cats = Counter(m.get("category") or "unknown" for m in missing)
    block = {"count": len(names), "in_rank": len(in_rank), "missing": missing,
             "categories": dict(cats)}
    print("  名单口径：名单 %d 家 → 榜单 %d 家，未进榜 %d 家"
          % (len(names), len(in_rank), len(missing)))
    return rows, bizfit_nofit, campus_nofit, campus_names, miss_names, block


def assemble(st, rows, campus_nofit, bizfit_nofit, biz_diag_all, persist=True):
    """组装段：排序、统计，把顶层的表（权重 / 语义 / 状态）与行拼成 payload。

    下游页面只读这一份 JSON，「页面看到的东西」从这里开始定型。
    persist=False 只拼不写——预览链路（build_preview）用它按任意画像算
    报告，绝不能把预览结果覆盖到盘上 payload（2026-11-17 实测踩过：
    预览一次，8102 工作台的生效画像就被换成预览画像）。
    """
    W = st['W']
    _campus_names = st['_campus_names']
    _conds = st['_conds']
    _dropped = st['_dropped']
    _miss_names = st['_miss_names']
    companies = st['companies']
    hit_verdicts = st['hit_verdicts']
    hit_verify_meta = st['hit_verify_meta']
    intent_sem = st['intent_sem']
    profile = st['profile']
    _campus_nofit = campus_nofit
    _bizfit_nofit = bizfit_nofit
    _biz_diag_all = biz_diag_all

    # 名次规则（2026-11-18 起）：先看「复检确认了对口没有」，层内才比分数。
    # 细节见 rank_tier() / rank_sort_key() 的注释，前端 report.js 同规则。
    # 名单口径（2026-11-18 用户拍板）：企业端导入的名单落库后，榜单只排名单里的
    # 企业——学生看的是「这场会能投谁」，不是全库 145 家。名单为空（没导入 /
    # 冷克隆 / CI）时一行不动，构建产物与改动前逐字节一致。
    # 2026-12-12 修 bug：apply_roster 返回 (rows, bizfit_nofit, campus_nofit, ...)，
    # 原来解包写成了 (rows, _campus_nofit, _bizfit_nofit, ...)——两个清单对调，
    # 导致 biz_fit_no 永远 count=0（撤榜企业查不到原因）。
    rows, _bizfit_nofit, _campus_nofit, _campus_names, _miss_names, _roster_block = \
        apply_roster(profile.get("fair_id"), rows, _dropped, _bizfit_nofit,
                     _campus_nofit, _campus_names, _miss_names,
                     judge=st.get("_roster_judge") or {},
                     roster_info=st.get("_roster_info") or {})
    rows.sort(key=rank_sort_key)
    by_booth = sorted([r for r in rows if r["booth"]], key=lambda r: str(r["booth"]))
    booth_pos = {r["name"]: i for i, r in enumerate(by_booth)}
    for i, r in enumerate(rows):
        r["next"] = rows[i + 1]["name"] if i + 1 < len(rows) else ""
        r["rank"] = i + 1
        # 名次理由要能解释「为什么它排在后面」：先给复检分层，再给分数。
        # 只写分数会让人以为 85.2 分 = 对口，实际分数里没有岗位匹配度。
        _state = r["decision"]["state"]
        _is_roster_row = bool(r.get("roster_evidence"))
        if _is_roster_row:
            if _state == "hit":
                _mj = [str(x) for x in (r.get("decision") or {}).get("matched_jobs") or []][:2]
                _st_txt = (("本场列有「%s」岗（名单仅列岗位名称，未核实 JD/学历/待遇）"
                            % "、".join(_mj)) if _mj else
                           "本场名单仅列岗位名称（未核实 JD/学历/待遇）")
            elif _state == "inferred":
                _st_txt = "按本场名单岗位名称暂未确认对口，待现场核实"
            else:
                _st_txt = "无对口岗位"
        else:
            if (r.get("evidence") or {}).get("jobSource") == "企业档案":
                _st_txt = {"hit": "企业档案岗位命中（企业档案来源，非当场公布原文）",
                           "inferred": "按企业档案推断待核实",
                           "miss": "无对口岗位"}.get(_state, _state)
            else:
                _st_txt = {"hit": "有真实 JD 命中", "inferred": "按行业推断待核实",
                           "miss": "无对口岗位"}.get(_state, _state)
        _t = rank_tier(r)
        if _t == 1:
            # 说清是**哪一道复核**：主营复核（大模型，判 yes/ask/no，判 no 已撤榜）
            # 与行业码复核（表，判 core/edge/out）是两道关，学生看到「复检判…」
            # 会以为是被判了 no 却还留在榜上（2026-11-18 用户问过）。
            _tier_txt = {
                "code_edge": "行业码复核：只算有限对口（只放通用职能岗），不算确定对口",
                "code_out": "行业码复核：与你的方向不交叉，不算对口",
                "biz_other": "行业码复核：主营是别的行业，不算对口",
            }.get(recheck_code(r),
                  "复检判「%s」，不算确定对口"
                  % ((r.get("biz_recheck") or {}).get("label") or "有限对口"))
        elif _t == 2:
            _tier_txt = "只看得见管培生类岗位，不算对口"
        elif _t == 3:
            _tier_txt = "只按行业推断，没有任何岗位证据（不当作对口）"
        else:
            _tier_txt = "对口（%s）" % _st_txt
        r["rank_reason"] = ("第 %d 位：%s / 排序分 %s" % (i + 1, _tier_txt, r["score"]))
        # 沉到后面的行也要把「推断的是什么岗」念出来，否则「为什么在榜上」
        # 只有一句复检结论、没有判断依据（2026-11-18 用户要求）。
        _weak_jobs = [m.get("job") for m in (r.get("infer_matches_backend") or [])
                      if m.get("weak") and m.get("job")][:2]
        if _weak_jobs:
            r["rank_reason"] += (("；本场列有「%s」岗（名单仅列岗位名称，待核实）"
                                  % "、".join(_weak_jobs)) if _is_roster_row else
                                 ("；推断可能招「%s」（按主营推断，非公告原文）"
                                  % "、".join(_weak_jobs)))
        # 经历岗放行的行：理由要写清「为什么不按专业复检还排这里」。
        if recheck_code(r) == "exp_bypass":
            _exp = set(profile.get("exp_jobs") or [])
            _exp_hit = sorted(
                {t for t in _row_job_titles(r) if t in _exp}
                | {m.get("job") for m in (r.get("infer_matches_backend") or [])
                   if m.get("exp") and m.get("job")})
            if _exp_hit:
                r["rank_reason"] += ("；「%s」是你实习/竞赛做过的线，不按专业复检，正常参与排名"
                                     % "、".join(_exp_hit))
        if (r.get("feedback") or {}).get("result") == "yes":
            r["rank_reason"] += "；现场已确认招，升级为明确命中"
        if (r.get("feedback") or {}).get("result") == "no":
            r["rank_reason"] += "；现场确认不招，已顺延（保留在队尾供核对）"
        if (r.get("fit") == "no" and (r.get("biz_fit") or {}).get("via") == "llm"
                and r["decision"]["state"] == "inferred"):
            r["rank_reason"] += "；主营方向与你的意向不交叉，已顺延到队尾"
        # 细分产业带：同一条带上先排，理由要能念出来（「这家是化学药，隔一层」），
        # 否则学生看不出为什么同分的两家一前一后。
        _sec = r.get("sector") or {}
        if _sec.get("band") and _sec.get("rank") is not None:
            r["rank_reason"] += "；细分 %s" % (_sec.get("why") or _sec.get("band"))
        p = booth_pos.get(r["name"])
        r["nearby"] = ([by_booth[p - 1]["name"]] if p and p > 0 else []) + \
                      ([by_booth[p + 1]["name"]] if p is not None and p + 1 < len(by_booth) else [])

    # 跨场历史证据：排序、名次、state 全部定稿之后才挂。只加 history 键，
    # 不碰 score/rank/decision；下一场复用上一场赛后审核过的字段原文。
    try:
        import site_records
        _hn = site_records.attach_history(rows, profile.get("fair_id"))
        if _hn:
            print("[现场历史] %d 家挂上上一场已审核记录（不计分）" % _hn)
    except Exception as exc:
        print("[现场历史] 跳过：%s" % exc)

    # 复检诊断落盘 + 打一行汇总：哪几类「没有方向词」，各多少对。
    # 这是开发期的核心指标 —— 主营缺失/词表未覆盖多，就该补采集/补词表，
    # 而不是继续收紧闸门（2026-11-17 用户定口径）。
    if _biz_diag_all:
        _dc = Counter(d["code"] for d in _biz_diag_all)
        print("[主营复检] 被问 %d 对：%s" % (len(_biz_diag_all), " / ".join(
            "%s %d" % (biz_recheck.DIAG_TEXT.get(k, k), v) for k, v in _dc.most_common())))
        biz_recheck.dump_diag(_biz_diag_all)
    _cstat = cache_guard.status(verbose=True)
    # 成长性可用家数（只统计本页，用于解释权重为何被关闭）
    _growth_avail_n = sum(1 for r in rows
                          if ((r.get("v42") or {}).get("growth_tier") in R.GROWTH_TIERS))
    # 产物这一项在 build 里必然显示"待重建"（文件还是上一版）。本次写完就是最新，
    # 这里直接标成本次生成，避免页面把正常状态当成告警。
    _cstat["fair_payload"] = {"ok": True, "kind": "artifact", "desc": "页面数据产物",
                             "why": "本次 build 生成（%s）" % time.strftime("%Y-%m-%d %H:%M:%S")}
    out = {
        "version": "v7-tri-2026-11-10", "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "profile": profile, "weights": W,
        # 被关闭权重的维度：写明原因与实测覆盖，页面据此解释「为什么这维是 0 分权重」。
        "weights_disabled": ({} if R.GROWTH_ENABLED else {
            "growth": ("本页 %d 家里 %d 家有成长信号；成长性的权重已按比例回填其他维度，"
                       "这一维仍作展示，不再记账。%s"
                       % (len(rows), _growth_avail_n,
                          "（145 家增补档案已到位，若数据足够应把开关改回 True）"))
        }),
        "active_fair_id": profile.get("fair_id", ""),
        # v12 硬约束：让学生看见「因为自己设的条件，哪些企业被排除了」。
        # 排除是硬性的（不满足即不出现），但必须可见，不能悄悄删。
        "hard_filter": {
            "raw_text": _conds.get("raw_text") or "",
            "parsed": {k: _conds["hard"].get(k) for k in
                       ("cities", "industries", "exclude_natures", "keywords", "note", "mode")},
            "accept_no_major": _conds.get("accept_no_major", False),
            "dropped": _dropped,
            "dropped_count": len(_dropped),
        },
        # 校招公告来源、公告里无对口岗位而被排除的企业（不进榜单、不推断）。
        # 与 hard_filter 分开：那些是学生自己设的条件，这些是「人家公告里没有」。
        "campus_no_fit": {
            "count": len(_campus_nofit),
            "note": ("来源是完整校招公告、公告里没有与意向对口岗位的企业："
                     "按「公告没有就是没有」不进榜单，也不做「可能招」的推断。"
                     "清单保留在此供核对。"),
            "items": _campus_nofit,
        },
        # 撤出主榜的三类（2026-11-18 起统一收在这里留档）：校招公告齐全却没
        # 对口岗、业务复核判主营方向不交叉、名字带「生物」主营却是别的行当。
        # 共同点：**不在榜上**（不给名次、不占排队时间），但可回溯、可现场核对。
        "biz_fit_no": {
            "count": len(_bizfit_nofit),
            "note": ("已撤出榜单的企业：公告里没有对口岗 / 主营复核判方向不交叉 / "
                     "主营不是这一行。不进榜单、不给名次，清单保留在此供核对"
                     "（现场已确认招的不在此列）。"),
            "items": _bizfit_nofit,
        },
        "province_map": R.CITY_PROVINCE,
        "sources": {
            "采集端": "careersafari.db / fair_profiles（fair_active 指定当前生效画像；"
                      "页面导出 JSON 或 fair_server POST /api/fair/profile 写库）",
            "企业端": "careersafari.db / company_jobs + jd_records + positions；booths.json（展位、人数）",
            "匹配端": "careersafari.db / llm_match（模型判定 hit / inferred / miss）"
                      " + 企业端事实校验与岗位名幻觉拦截",
            "现场回流": "careersafari.db / fair_feedback（招 -> 升级明确命中；不招 -> 顺延到队尾）",
        },
        "stats": {
            "companies": len(rows),
            # 与卡片上的「N 条岗位记录」同口径：批次名 / 专业类目 / 招考名目不算岗位
            # 2026-12-10 口径统一：这一个数原先是「剔除校招不符后的全库岗位」（858），
            # 与「67 家进榜」并列写在 BP / PPT 里，两边分母不同，自相矛盾。
            # jobs 改为**榜内行合计**（只算原文岗）；全库口径另存 jobs_library。
            "jobs": sum(int(r.get("job_count") or 0) for r in rows),
            "jobs_library": sum(len(_clean_jobs(c.get("jobs"))) for c in companies.values()),
            "states": dict(Counter(r["decision"]["state"] for r in rows)),
            "distinct_gap_sets": len(set(tuple(sorted(g["why"] for g in r["gaps"])) for r in rows)),
            "distinct_reasons": len(set(next(
                (x["text"] for x in r["decision"]["reasons"] if x["kind"] == "primary"), "")
                for r in rows)),
            "distinct_questions": len(set(tuple(
                q["q"] for q in r["decision"]["questions"]) for r in rows)),
            "with_evidence_url": sum(1 for r in rows if r["evidence"]["source"]),
            "with_nearby": sum(1 for r in rows if r["nearby"]),
            # 2026-11-29：删 trust 三档统计（confidence 已从 provenance 移除）。
            "questions_by_kind": dict(Counter(
                q.get("kind", "") for r in rows
                for q in r["decision"]["questions"])),
            "guard": dict(Counter(r["decision"]["action"] for r in rows)),
            "masked_job_names": sum(len(r["decision"]["masked_jobs"]) for r in rows),
            "state_fixes": sum(1 for r in rows if r["decision"]["state_fix"]),
            "feedback": dict(Counter((r.get("feedback") or {}).get("result", "none") for r in rows)),
            "realtime": True, "writeback": True,
            "active_fair_id": profile.get("fair_id", ""),
            # 两维覆盖：145 家增补档案到位后，这两维不再是「集体扣分」。
            # 非企业主体（学校/党政/事业单位）不参与这两维，单独计数，别混进分母。
            "rank_cov": sum(1 for r in rows
                            if not r.get("non_enterprise")
                            and (r.get("v42") or {}).get("rank_tier") in R.INDUSTRY_STATUS_TIERS),
            "growth_cov": sum(1 for r in rows
                              if not r.get("non_enterprise")
                              and (r.get("v42") or {}).get("growth_tier") in R.GROWTH_TIERS),
            "growth_unknown": sum(1 for r in rows if not r.get("non_enterprise")
                                  and (r.get("v42") or {}).get("growth_tier") == "unknown"),
            "non_enterprise": sum(1 for r in rows if r.get("non_enterprise")),
            "data_src": dict(Counter(r.get("data_src") or "无" for r in rows)),
            "enrich_diff_companies": sum(1 for r in rows if r.get("enrich_diff")),
        },
        "intent_semantics": intent_sem,
        # 命中复核表：{"意向||企业岗位名": 0|1}。0=大模型复核否决（不算命中），
        # 1=确认同类。键不存在 = 未复核（模型不可用 / 该对不在候选集），
        # 前端遇到未复核的对会如实标「本地规则，未复核」，不冒充复核结论。
        "hit_verdicts": hit_verdicts,
        "hit_verify_meta": hit_verify_meta,
        # 岗位层级口径（应届校招）：只用于判断「算不算对口」，不进打分。
        "level_rules": {
            "levels": {str(k): v for k, v in job_level.LEVEL_NAMES.items() if k},
            "campus_max": job_level.CAMPUS_MAX,
            "note": ("同一职能里主管 / 资深 / 经理和管培生 / 专员是两档人。校招应届只把"
                     "实习、校招初入（管培生/培训生/专员/助理）、常规经验岗算作可投；"
                     "主管以上的岗位不会算成「对口」，企业照常留在榜单里，"
                     "报告里会注明「有同职能主管岗，可现场问是否按应届招」。"),
        },
        # 缓存体检：每条结果是否是「本版代码」算出来的。失效的不静默使用，
        # 页面明示，避免再出现「规则改了但页面还是旧结论」的误判。
        "cache_status": {k: {"ok": bool(v["ok"]), "why": v["why"], "desc": v["desc"]}
                         for k, v in _cstat.items()},
        # 被剔出榜单的企业（供报告页明示，删了不能不说）
        "excluded_miss": {"count": len(_miss_names), "names": _miss_names},
        # 校招公告里明确没有对口岗位的企业（来源齐全，无需现场碰运气）
        "excluded_campus": {"count": len(_campus_names), "names": _campus_names},
        # 保留下来的推断企业里，岗位来源是否齐全的分类统计
        "infer_source": {
            "with_jobs_partial": sum(1 for r in rows if r["decision"]["state"] == "inferred" and r["job_count"]),
            "zero_jobs": sum(1 for r in rows if r["decision"]["state"] == "inferred" and not r["job_count"]),
        },
        "rows": rows,
        # 名单口径：count=0 表示没导入名单（全库口径）。missing 是名单里没进榜的
        # 企业 + 原因——「没抓到岗位的企业照样保留」这句承诺落在这里，不能悄悄删。
        "roster": _roster_block,
        "schema_version": payload_contract.SCHEMA_VERSION,
        # 生成这份 payload 的代码指纹。服务端拿它和当前代码比对，代码变了就重建，
        # 不再只靠 active_fair_id ——「同 ID 改内容 / 改了推荐或复检代码」都会漏判。
        "code_fp": cache_guard.build_fp(),
        # 展示版本：审核/目录变化时只重挂 history，不重跑匹配。
        "display_fp": display_version.for_event(
            str((st.get("profile") or {}).get("fair_id") or "")),
    }
    # 契约校验（评审 2026-11-18 Step 1）：违约即炸，不让坏 payload 出门。
    # 预览链路同样过校验——前后端读的是同一份接口承诺。
    payload_contract.ensure_valid(out)
    if persist:
        # newline="\n"：.gitattributes 规定 eol=lf，而 Windows 上默认会按
        # os.linesep 写成 CRLF —— 于是 CI「checkout 出 LF → build 写出 CRLF →
        # git diff 非空」必然红。build_fair_page 在 2026-11-18 修过同一处，
        # 这里当时漏了（提交时报 “CRLF will be replaced by LF” 才现形）。
        with open(OUT, "w", encoding="utf-8", newline="\n") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return out


def build():
    """一条命令重建 payload：装载 → 匹配 → 组装。

    拆成三段只为能分段验证（输入对不对 / 行对不对 / 汇总对不对），
    口径没有任何变化 —— 拆前拆后 payload 逐字段一致。
    """
    st = load_inputs()
    rows, campus_nofit, bizfit_nofit, biz_diag_all = match_rows(st)
    return assemble(st, rows, campus_nofit, bizfit_nofit, biz_diag_all)


def build_preview(profile_doc):
    """按**任意画像**算一份 payload，不动 fair_active、不写 fair_profiles。

    薄页面（打分走服务端）的「换画像预览」专用：前端传画像文档，服务端
    跑同一条 装载→匹配→组装 链，返回与 build() 同形状的 payload。语义缓存
    按 key 指纹共享（intent_semantics_live.json），同一画像第二次请求直接命中。
    persist=False：预览结果只进响应，绝不落盘（见 assemble）。
    """
    st = load_inputs(profile_override=profile_doc)
    rows, campus_nofit, bizfit_nofit, biz_diag_all = match_rows(st)
    return assemble(st, rows, campus_nofit, bizfit_nofit, biz_diag_all, persist=False)


if __name__ == "__main__":
    o = build()
    print("已生成", OUT)
    print("  统计", json.dumps(o["stats"], ensure_ascii=False))
    print("  五项权重", json.dumps(o["weights"], ensure_ascii=False))
    print("\n  第 1 家报告字段:", sorted(o["rows"][0].keys()))
    print("  样例 gaps:", [g["why"] for g in o["rows"][0]["gaps"]])
    print("  样例提问:", [q["q"][:44] for q in o["rows"][0]["decision"]["questions"]])
