# -*- coding: utf-8 -*-
"""企业搜索全指标口径：字段清单、枚举、一致性校验、覆盖率统计。

采集端 `collect_company_search.py` 与审计端 `audit_company_metrics.py` 共用这一份，
避免「采集写一套、验收看另一套」。不联网、不写库。
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import ind_code

UNKNOWN = "未知"

INDUSTRIES = ("制造", "医药", "IT", "金融", "建筑", "能源", "消费", "物流", "教育",
              "政府事业", "科研服务", "专业服务", "贸易", "其他", UNKNOWN)
NATURES = ("央企", "国企", "民企", "外企", "合资", "事业单位", UNKNOWN)
SCALES = ("龙头特大", "大型", "中型", "中小型", "微型", UNKNOWN)
UNIT_TYPES = ("企业", "事业单位/科研院所", "高校", "中小学", "党政机关", "部队", "教培", "其他")
NON_ENTERPRISE_UNIT_TYPES = frozenset(("事业单位/科研院所", "高校", "中小学", "党政机关", "部队"))
RANK_LABELS = ("榜单在列", "普通公司", "不适用（非企业主体）")
RANK_TOP_TIERS = ("global_leader", "national_leader", "niche")
# rank_hits 里单条榜单的原始档位；顶层合并后的 rank_tier 只允许 RANK_TOP_TIERS
RANK_HIT_TIERS = ("global_leader", "national_leader", "china500", "province100", "niche")
RANK_DIMS = ("industry", "scale")
RANK_CONFS = ("high", "medium", "low")
GROUP_SCOPES = ("本主体", "集团·非本主体")
SEGMENT_LEADERS = ("third_party_top", "self_claim", "none", "unknown")
GROWTH_TIERS = ("rising_star", "note_only", "none", "unknown")
INDUSTRY_CONFS = ("manual", "model", "high", "medium", "low", "none")
JOB_SOURCES = ("校招公告", "社招信息", "websearch", UNKNOWN)
LISTING_STATUSES = ("已上市", "未上市", "拟上市", "集团上市", UNKNOWN)
URGENCY = ("高", "中", "低", UNKNOWN)
IND_CODES = tuple(c[0] for c in ind_code.CODES) + ("unknown",)

URL_FIELDS = ("city_url", "nature_url", "industry_url", "scale_tier_url",
              "work_cities_url", "segment_source_url", "segment_leader_url",
              "growth_evidence_url", "is_listed_url")

FIELD_GROUPS = {
    "基础档案": ("city", "province", "nature", "industry", "scale_tier", "is_listed",
             "work_cities", "unit_type", "non_enterprise"),
    "行业地位": ("industry_rank_label", "rank_checked", "rank_tier", "rank_dim",
             "rank_hits", "industry_recheck"),
    "细分与资质": ("segment", "segment_source_url", "segment_leader",
              "segment_leader_url", "segment_leader_conf"),
    "成长性": ("growth_tier", "growth_note", "growth_hits", "growth_evidence_url"),
    "主营与行业码": ("biz_scope", "bizEvidence", "ind_code", "ind_conf", "ind_why"),
    "岗位": ("jobSource", "jobs", "jobEvidence", "source", "date"),
    "来源URL": URL_FIELDS,
}

# 采集完整度门槛：缺失只记入 incomplete 清单，不当作「造假」硬错误。
CORE_TEXT_FIELDS = ("city", "province", "nature", "industry", "scale_tier",
                    "biz_scope", "ind_code", "segment")

_FALSE_STRINGS = ("", "0", "false", "no", "none", "null")


def is_unknown(value):
    if value is None:
        return True
    if isinstance(value, str):
        s = value.strip()
        return s in ("", UNKNOWN) or s.lower() == "unknown"
    return False


def as_text(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip()


def as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    s = as_text(value).lower()
    if s in ("1", "true", "yes", "是"):
        return True
    if s in _FALSE_STRINGS:
        return False
    return None


def as_list(value):
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return []
        try:
            got = json.loads(s)
        except Exception:
            return []
        return got if isinstance(got, list) else []
    return []


def as_hits(value):
    return [h for h in as_list(value) if isinstance(h, dict)]


_HOST_RE = re.compile(
    r"^(?:(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}|"
    r"(?:\d{1,3}\.){3}\d{1,3}|localhost)$")


def is_http_url(value):
    """只接受带合法主机名的公开 http(s) 地址；拒绝空主机、空白、坏端口。"""
    s = str(value or "").strip()
    if not s or any(ch.isspace() or ord(ch) < 32 for ch in s):
        return False
    try:
        p = urlsplit(s)
        host = p.hostname
        _ = p.port
    except ValueError:
        return False
    if p.scheme not in ("http", "https") or not p.netloc or not host:
        return False
    if p.username or p.password:
        return False
    if not _HOST_RE.match(host):
        return False
    if re.match(r"^(?:\d{1,3}\.){3}\d{1,3}$", host):
        if any(int(x) > 255 for x in host.split(".")):
            return False
    return True


def normalize_text(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def quote_in_text(quote, text):
    """逐字校验：原样或折叠空白后能在页面正文中找到。"""
    q = normalize_text(quote)
    if len(q) < 2:
        return False
    return q in normalize_text(text)


def top_rank_tier(hits):
    """单条榜单档位 → 顶层合并档；顺序固定，结果可复现。"""
    weights = {"global_leader": 4, "national_leader": 3, "china500": 2,
               "province100": 1, "niche": 1}
    best, best_w = "", -1
    for h in hits or []:
        t = str((h or {}).get("rank_tier") or "").strip()
        w = weights.get(t, -1)
        if w > best_w:
            mapped = ("global_leader" if t == "global_leader"
                      else "national_leader" if t in ("national_leader", "china500")
                      else "niche" if t in ("province100", "niche") else "")
            if mapped:
                best, best_w = mapped, w
    return best


def clean_rank_hits(raw_hits):
    out = []
    for h in raw_hits or []:
        if not isinstance(h, dict):
            continue
        name = as_text(h.get("list"))
        if not name:
            continue
        tier = as_text(h.get("rank_tier"))
        if tier not in RANK_HIT_TIERS:
            continue
        dim = as_text(h.get("rank_dim"))
        if dim not in RANK_DIMS:
            dim = "scale" if any(k in name for k in ("500强", "百强", "200强", "百名")) else "industry"
        scope = as_text(h.get("group_scope"))
        if scope not in GROUP_SCOPES:
            scope = "本主体"
        conf = as_text(h.get("confidence"))
        if conf not in RANK_CONFS:
            conf = "medium"
        url = as_text(h.get("source_url"))
        if not is_http_url(url):
            continue
        item = {
            "list": name,
            "year": as_text(h.get("year")),
            "rank": as_text(h.get("rank")),
            "rank_dim": dim,
            "rank_tier": tier,
            "source_url": url,
            "confidence": conf,
            "group_scope": scope,
        }
        quote = as_text(h.get("quote") or h.get("evidence"))
        if quote:
            item["quote"] = quote
        out.append(item)
    return out


def derive_rank_fields(non_enterprise, hits):
    """按统一口径推出 label / checked / rank_tier / rank_dim。

    只有「本主体」直接命中的榜单才把公司标成榜单在列；集团/母公司命中保留在
    rank_hits 里并标 group_scope，但不抬升本公司结论。
    """
    if non_enterprise:
        return {"industry_rank_label": "不适用（非企业主体）", "rank_checked": "0",
                "rank_tier": "", "rank_dim": "", "rank_hits": []}
    all_hits = [h for h in (hits or []) if isinstance(h, dict)]
    self_hits = [h for h in all_hits
                 if as_text(h.get("group_scope") or "本主体") == "本主体"]
    if self_hits:
        return {"industry_rank_label": "榜单在列", "rank_checked": "1",
                "rank_tier": top_rank_tier(self_hits), "rank_dim": "merged",
                "rank_hits": all_hits}
    return {"industry_rank_label": "普通公司", "rank_checked": "1",
            "rank_tier": "", "rank_dim": "", "rank_hits": all_hits}


def expected_non_enterprise(rec):
    unit = as_text(rec.get("unit_type"))
    if unit in UNIT_TYPES:
        return unit in NON_ENTERPRISE_UNIT_TYPES
    return bool(as_bool(rec.get("non_enterprise")))


def _record_view(rec):
    """统一 DB 行 / 采集 JSON 的表示：解析 JSON 字段，布尔转标准值。"""
    out = dict(rec or {})
    out["work_cities"] = [as_text(x) for x in as_list(out.get("work_cities")) if as_text(x)]
    out["rank_hits"] = as_hits(out.get("rank_hits"))
    out["growth_hits"] = as_hits(out.get("growth_hits"))
    out["jobs"] = as_list(out.get("jobs"))
    out["non_enterprise"] = bool(as_bool(out.get("non_enterprise")))
    out["rank_checked"] = as_text(out.get("rank_checked"))
    return out


def _filled(field, value):
    if field in ("is_listed", "non_enterprise"):
        return isinstance(value, bool) or (isinstance(value, int) and not isinstance(value, bool))
    if field in ("rank_checked",):
        return as_text(value) in ("0", "1")
    if field in ("work_cities", "rank_hits", "growth_hits", "jobs"):
        return isinstance(value, list) and len(value) > 0
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return True
    return not is_unknown(value)


def value_supported_by_quote(value, quote):
    """线索/结论值必须由原句直接支持，不能借一句无关原文塞入别的福利。"""
    v = normalize_text(value)
    q = normalize_text(quote)
    if not v or not q:
        return False
    if v in q:
        return True
    stripped = re.sub(r"^(?:提供|享有|享受|包含|包括|可享|有)\s*", "", v)
    if stripped and stripped in q:
        return True
    tokens = [t for t in re.split(r"[、,，;；/|/+＋\s]+", v) if len(t) >= 2]
    if len(tokens) >= 2 and all(t in q for t in tokens):
        return True
    return False


def validate_record(rec, raw_text=None, raw_urls=None):
    """校验一条企业档案。

    返回 {"errors":[{code,field,detail}], "warnings":[...], "missing":[field], "status":...}
    - errors：口径矛盾、来源 URL 非法/不在证据包、逐字证据对不上（硬伤）
    - missing：必采字段缺失（明确「未知」也算缺口，但不算造假）
    """
    errors, warnings = [], []

    def add(level, code, field, detail=""):
        (errors if level == "error" else warnings).append(
            {"code": code, "field": field, "detail": detail})

    r = _record_view(rec)
    nonent = bool(r.get("non_enterprise"))
    expected_ne = expected_non_enterprise(r)
    urls = set(raw_urls or ())
    has_pack_urls = raw_urls is not None

    def enum(field, allowed, required=True, level="error"):
        val = as_text(r.get(field))
        if is_unknown(val):
            if required:
                add(level, "enum_missing", field, "必填枚举为空/未知")
            return
        if val not in allowed:
            add(level, "enum_invalid", field, "非法取值 %r" % val)

    enum("nature", NATURES, required=False, level="warning")
    enum("industry", INDUSTRIES, required=False, level="warning")
    enum("scale_tier", SCALES, required=False, level="warning")
    enum("unit_type", UNIT_TYPES, required=False, level="warning")
    enum("ind_conf", INDUSTRY_CONFS, required=False, level="warning")
    enum("growth_tier", GROWTH_TIERS, required=False, level="warning")
    enum("segment_leader", SEGMENT_LEADERS, required=False, level="warning")
    enum("jobSource", JOB_SOURCES, required=False, level="warning")

    code = as_text(r.get("ind_code"))
    if code and code not in IND_CODES:
        add("error", "ind_code_invalid", "ind_code", "不在码表内：%r" % code)
    if not is_unknown(code) and is_unknown(r.get("ind_why")):
        add("warning", "ind_why_missing", "ind_why", "行业码缺判定依据")

    # ── 非企业主体与行业地位口径 ───────────────────────────────────────
    ne_raw = r.get("non_enterprise")
    if as_text(r.get("unit_type")) in UNIT_TYPES and ne_raw != expected_ne:
        add("error", "non_enterprise_mismatch", "non_enterprise",
            "unit_type=%s 与 non_enterprise=%s 不一致" % (r.get("unit_type"), ne_raw))
    nonent = expected_ne if as_text(r.get("unit_type")) in UNIT_TYPES else bool(ne_raw)

    hits = r.get("rank_hits") or []
    for i, h in enumerate(hits):
        if not isinstance(h, dict):
            add("error", "rank_hit_invalid", "rank_hits", "第 %d 条不是对象" % i)
            continue
        for req in ("list", "source_url"):
            if not as_text(h.get(req)):
                add("error", "rank_hit_missing", "rank_hits", "第 %d 条缺 %s" % (i, req))
        if as_text(h.get("rank_tier")) not in RANK_HIT_TIERS:
            add("error", "rank_hit_tier_invalid", "rank_hits",
                "第 %d 条档位非法 %r" % (i, h.get("rank_tier")))
        if as_text(h.get("rank_dim")) not in RANK_DIMS:
            add("error", "rank_hit_dim_invalid", "rank_hits",
                "第 %d 条维度非法 %r" % (i, h.get("rank_dim")))
        if as_text(h.get("group_scope")) not in GROUP_SCOPES:
            add("error", "rank_hit_scope_invalid", "rank_hits",
                "第 %d 条主体口径非法 %r" % (i, h.get("group_scope")))
        if as_text(h.get("confidence")) not in RANK_CONFS:
            add("error", "rank_hit_conf_invalid", "rank_hits",
                "第 %d 条置信度非法 %r" % (i, h.get("confidence")))
        if not is_http_url(h.get("source_url")):
            add("error", "rank_hit_url_invalid", "rank_hits",
                "第 %d 条来源不是 http 地址" % i)
        elif has_pack_urls and h.get("source_url") not in urls:
            add("error", "rank_hit_url_not_in_pack", "rank_hits",
                "第 %d 条来源不在本次证据包内" % i)

    label = as_text(r.get("industry_rank_label"))
    checked = as_text(r.get("rank_checked"))
    self_hits = [h for h in hits if isinstance(h, dict)
                 and as_text(h.get("group_scope") or "本主体") == "本主体"]
    expected = derive_rank_fields(nonent, hits)
    if not is_unknown(label):
        if label not in RANK_LABELS:
            add("error", "rank_label_invalid", "industry_rank_label", "非法标签 %r" % label)
        else:
            if label != expected["industry_rank_label"]:
                add("error", "rank_label_mismatch", "industry_rank_label",
                    "实际 %s，按口径应为 %s" % (label, expected["industry_rank_label"]))
    if checked and checked not in ("0", "1"):
        add("error", "rank_checked_invalid", "rank_checked", "取值 %r" % checked)
    elif checked and (label or hits or nonent) and checked != expected["rank_checked"]:
        add("error", "rank_checked_mismatch", "rank_checked",
            "实际 %s，按口径应为 %s" % (checked, expected["rank_checked"]))
    if nonent and hits:
        add("error", "non_enterprise_has_hits", "rank_hits", "非企业主体不应有榜单命中")
    if not nonent:
        if not is_unknown(label) and label == "榜单在列" and not self_hits:
            add("error", "rank_on_list_without_hits", "rank_hits",
                "榜单在列但无本主体榜单命中")
        rt = as_text(r.get("rank_tier"))
        if rt and rt not in RANK_TOP_TIERS:
            add("error", "rank_tier_invalid", "rank_tier", "顶层档位非法 %r" % rt)
        if self_hits and rt != expected["rank_tier"]:
            add("error", "rank_tier_mismatch", "rank_tier",
                "实际 %r，按本主体 hits 应为 %r" % (rt, expected["rank_tier"]))
        if self_hits and as_text(r.get("rank_dim")) != "merged":
            add("error", "rank_dim_mismatch", "rank_dim",
                "有本主体榜单命中时 rank_dim 应为 merged")
        if not self_hits and rt:
            add("error", "rank_tier_without_hits", "rank_tier",
                "无本主体榜单命中却有 rank_tier")
        if not self_hits and as_text(r.get("rank_dim")):
            add("error", "rank_dim_without_hits", "rank_dim",
                "无本主体榜单命中却有 rank_dim")

    # ── 是否上市口径 ───────────────────────────────────────────────────
    listing_status = as_text(r.get("listing_status"))
    listed_val = r.get("is_listed")
    if listing_status and not is_unknown(listing_status):
        if listing_status not in LISTING_STATUSES:
            add("error", "listing_status_invalid", "listing_status",
                "非法上市状态 %r" % listing_status)
        elif listing_status == "已上市" and listed_val is not True:
            add("error", "listing_status_mismatch", "is_listed",
                "上市状态为已上市但 is_listed 不是 true")
        elif listing_status in ("未上市", "拟上市", "集团上市") and listed_val is True:
            add("error", "listing_status_mismatch", "is_listed",
                "上市状态为%s但 is_listed 为 true" % listing_status)

    # ── 细分与资质 ─────────────────────────────────────────────────────
    seg = as_text(r.get("segment"))
    sl = as_text(r.get("segment_leader"))
    if sl in ("third_party_top", "self_claim"):
        if not is_http_url(r.get("segment_leader_url")):
            add("error", "segment_leader_url_missing", "segment_leader_url",
                "%s 必须有 http 来源" % sl)
        if is_unknown(seg):
            add("warning", "segment_missing", "segment", "有行业资质但缺细分主营")
    elif sl == "none":
        if not is_http_url(r.get("segment_leader_url")):
            pass
        if not is_http_url(r.get("segment_source_url")):
            add("warning", "segment_url_missing", "segment_source_url",
                "普通公司需保留细分主营养来源")
    if sl == "unknown" and not nonent:
        add("warning", "segment_leader_unchecked", "segment_leader", "企业主体未完成资质核实")

    # ── 成长性 ─────────────────────────────────────────────────────────
    gt = as_text(r.get("growth_tier"))
    ghits = r.get("growth_hits") or []
    gurl = as_text(r.get("growth_evidence_url"))
    if gt in ("rising_star", "note_only"):
        if is_unknown(r.get("growth_note")):
            add("error", "growth_note_missing", "growth_note", "%s 需要说明" % gt)
        if not is_http_url(gurl):
            add("error", "growth_url_missing", "growth_evidence_url",
                "%s 必须有 http 来源" % gt)
    elif gt in ("none", "unknown"):
        if ghits:
            add("warning", "growth_hits_without_tier", "growth_hits",
                "有成长性条目但成长性档位为 %s" % gt)
    if gurl and not is_http_url(gurl):
        add("error", "url_invalid", "growth_evidence_url", "不是 http 地址")
    if has_pack_urls and is_http_url(gurl) and gurl not in urls:
        add("error", "url_not_in_pack", "growth_evidence_url", "不在本次证据包内")
    for i, h in enumerate(ghits):
        if not isinstance(h, dict):
            add("error", "growth_hit_invalid", "growth_hits", "第 %d 条不是对象" % i)
            continue
        if not as_text(h.get("report")):
            add("warning", "growth_hit_missing", "growth_hits", "第 %d 条缺 report" % i)
        u = as_text(h.get("source_url"))
        if not is_http_url(u):
            add("error", "growth_hit_url_invalid", "growth_hits", "第 %d 条来源非法" % i)
        elif has_pack_urls and u not in urls:
            add("error", "growth_hit_url_not_in_pack", "growth_hits",
                "第 %d 条来源不在本次证据包内" % i)

    # ── 来源 URL 字段 ──────────────────────────────────────────────────
    for field in URL_FIELDS:
        val = as_text(r.get(field))
        if not val:
            continue
        if not is_http_url(val):
            add("error", "url_invalid", field, "不是 http 地址：%r" % val)
        elif has_pack_urls and val not in urls:
            add("error", "url_not_in_pack", field, "不在本次证据包内")

    # ── 逐字证据（仅当传入本次证据包全文时检查）────────────────────────
    biz = as_text(r.get("biz_scope"))
    biz_ev = as_text(r.get("bizEvidence"))
    if raw_text is not None:
        if not is_unknown(biz) and (not biz_ev or not quote_in_text(biz_ev, raw_text)):
            add("error", "biz_evidence_invalid", "bizEvidence",
                "biz_scope 非未知但 bizEvidence 不是页面原文")
        if not is_unknown(biz) and is_unknown(r.get("city_url")) and is_unknown(r.get("industry_url")):
            add("warning", "biz_url_missing", "city_url", "有主营但无任何字段来源 URL")

    # ── 岗位 ───────────────────────────────────────────────────────────
    js = as_text(r.get("jobSource"))
    jobs = r.get("jobs") or []
    jev = as_text(r.get("jobEvidence"))
    if js == UNKNOWN or not js:
        if jobs:
            add("error", "jobs_without_source", "jobs", "jobSource 为未知但仍有岗位")
    else:
        if not jobs:
            add("error", "jobs_empty_with_source", "jobs", "jobSource=%s 但岗位为空" % js)
        if is_unknown(jev):
            add("error", "job_evidence_missing", "jobEvidence", "有岗位但缺逐字证据")
        elif raw_text is not None and not quote_in_text(jev, raw_text):
            add("error", "job_evidence_invalid", "jobEvidence", "jobEvidence 不是页面原文")
    for i, j in enumerate(jobs):
        if not isinstance(j, dict):
            add("error", "job_invalid", "jobs", "第 %d 条不是对象" % i)
            continue
        if not as_text(j.get("title")):
            add("error", "job_title_missing", "jobs", "第 %d 条缺岗位名" % i)
        if not as_text(j.get("requirements")):
            add("warning", "job_requirements_missing", "jobs", "第 %d 条缺岗位要求" % i)
        u = as_text(j.get("source_url"))
        if not is_http_url(u):
            add("error", "job_url_invalid", "jobs", "第 %d 条 source_url 不是 http" % i)
        elif has_pack_urls and u not in urls:
            add("error", "job_url_not_in_pack", "jobs", "第 %d 条 source_url 不在证据包" % i)
        su = as_text(j.get("salary_source_url"))
        if su:
            if not is_http_url(su):
                add("error", "salary_url_invalid", "jobs", "第 %d 条薪资来源非法" % i)
            elif has_pack_urls and su not in urls:
                add("error", "salary_url_not_in_pack", "jobs", "第 %d 条薪资来源不在证据包" % i)
    src = as_text(r.get("source"))
    if is_http_url(src):
        if has_pack_urls and src not in urls:
            add("error", "source_url_not_in_pack", "source", "source 不在证据包")
    elif src and src not in (UNKNOWN,):
        add("warning", "source_not_http", "source", "source 不是 http 地址：%r" % src)

    # ── 线索层 ─────────────────────────────────────────────────────────
    clues = as_list(r.get("clues"))
    for i, c in enumerate(clues):
        if not isinstance(c, dict):
            add("error", "clue_invalid", "clues", "第 %d 条不是对象" % i)
            continue
        if not as_text(c.get("field")) or not as_text(c.get("value")):
            add("error", "clue_missing", "clues", "第 %d 条缺 field/value" % i)
        cu = as_text(c.get("source_url"))
        if not is_http_url(cu):
            add("error", "clue_url_invalid", "clues", "第 %d 条来源不是 http" % i)
        elif has_pack_urls and cu not in urls:
            add("error", "clue_url_not_in_pack", "clues", "第 %d 条来源不在证据包" % i)
        claim = as_text(c.get("claim"))
        if raw_text is not None and (not claim or not quote_in_text(claim, raw_text)):
            add("error", "clue_claim_invalid", "clues", "第 %d 条 claim 不是页面原文" % i)
        elif raw_text is not None and not value_supported_by_quote(c.get("value"), claim):
            add("error", "clue_value_unsupported", "clues",
                "第 %d 条 value 未被原句支持" % i)

    # ── 必采字段缺口 ───────────────────────────────────────────────────
    missing = []
    for field in CORE_TEXT_FIELDS:
        if field == "biz_scope":
            if is_unknown(r.get(field)):
                missing.append(field)
        elif is_unknown(r.get(field)):
            missing.append(field)
    if not (isinstance(r.get("work_cities"), list) and r.get("work_cities")):
        missing.append("work_cities")
    if is_unknown(label):
        missing.append("industry_rank_label")
    expected_checked = "0" if nonent else "1"
    if checked != expected_checked:
        missing.append("rank_checked")
    if not nonent and sl == "unknown":
        missing.append("segment_leader")
    if gt in ("", "unknown"):
        missing.append("growth_tier")
    if is_unknown(js):
        missing.append("jobSource")
    if not (isinstance(r.get("jobs"), list) and r.get("jobs")):
        missing.append("jobs")

    status = "invalid" if errors else ("incomplete" if missing else "ok")
    return {"errors": errors, "warnings": warnings, "missing": missing, "status": status}


def _profiled(rec):
    keys = ("city", "province", "nature", "industry", "scale_tier", "segment",
            "biz_scope", "industry_rank_label", "ind_code", "growth_tier")
    return any(not is_unknown(rec.get(k)) for k in keys)


def _field_value_summary(field, value):
    if field in ("work_cities", "rank_hits", "growth_hits", "jobs"):
        lst = value if isinstance(value, list) else []
        return {"filled": len(lst) > 0, "count": len(lst), "unknown": len(lst) == 0}
    if field in ("is_listed", "non_enterprise"):
        if value is None or str(value).strip() == "":
            return {"filled": False, "count": 0, "unknown": True}
        return {"filled": True, "count": 1, "unknown": False}
    if field == "rank_checked":
        s = as_text(value)
        return {"filled": s in ("0", "1"), "count": 1 if s in ("0", "1") else 0,
                "unknown": s not in ("0", "1")}
    if isinstance(value, bool):
        return {"filled": True, "count": 1, "unknown": False}
    s = as_text(value)
    if is_unknown(s):
        return {"filled": False, "count": 0, "unknown": True}
    return {"filled": True, "count": 1, "unknown": False}


def coverage(records, jobs_audited=True):
    """按字段/指标汇总覆盖率与结论分布。空档案（677 行占位）不计入分母。"""
    recs = [_record_view(rec) for rec in records or []]
    profiled = [r for r in recs if _profiled(r)]
    total = len(recs)
    n = len(profiled)
    fields = {f for group in FIELD_GROUPS.values() for f in group}
    fields |= {"clues"}
    field_cov = {}
    for f in sorted(fields):
        if f == "clues":
            continue
        if not jobs_audited and f in FIELD_GROUPS["岗位"]:
            continue
        filled = unknown = url_ok = url_bad = 0
        for r in profiled:
            value = r.get(f)
            s = _field_value_summary(f, value)
            if s["filled"]:
                filled += 1
            else:
                unknown += 1
            if f in URL_FIELDS:
                v = as_text(value)
                if v:
                    if is_http_url(v):
                        url_ok += 1
                    else:
                        url_bad += 1
        item = {"filled": filled, "unknown": unknown,
                "rate": round(filled / n, 4) if n else 0}
        if f in URL_FIELDS:
            item["http_ok"] = url_ok
            item["http_bad"] = url_bad
        field_cov[f] = item
    # clues 是线索列表：按有无线索单独覆盖，不计入上面列表逻辑
    with_clues = 0
    clue_rows = 0
    for r in profiled:
        cs = as_list(r.get("clues"))
        if cs:
            with_clues += 1
            clue_rows += len(cs)
    field_cov["clues"] = {
        "filled": with_clues, "unknown": n - with_clues,
        "rate": round(with_clues / n, 4) if n else 0,
        "clue_rows": clue_rows, "required": False,
    }

    def count(pred):
        return sum(1 for r in profiled if pred(r))

    rank = {
        "榜单在列": count(lambda r: as_text(r.get("industry_rank_label")) == "榜单在列"),
        "普通公司": count(lambda r: as_text(r.get("industry_rank_label")) == "普通公司"),
        "不适用（非企业主体）": count(
            lambda r: as_text(r.get("industry_rank_label")) == "不适用（非企业主体）"),
        "未核实_企业": count(lambda r: as_text(r.get("industry_rank_label")) in ("", UNKNOWN)
                          and not expected_non_enterprise(r)),
        "rank_hits_rows": count(lambda r: bool(r.get("rank_hits"))),
        "qualified_top_rows": count(lambda r: as_text(r.get("segment_leader")) == "third_party_top"),
        "self_claim_rows": count(lambda r: as_text(r.get("segment_leader")) == "self_claim"),
    }
    segment = {k: count(lambda r, k=k: as_text(r.get("segment_leader")) == k)
               for k in ("third_party_top", "self_claim", "none", "unknown")}
    segment["segment_filled"] = count(lambda r: not is_unknown(r.get("segment")))
    growth = {k: count(lambda r, k=k: as_text(r.get("growth_tier")) == k)
              for k in ("rising_star", "note_only", "none", "unknown")}
    growth["blank"] = count(lambda r: as_text(r.get("growth_tier")) == "")
    growth["note_filled"] = count(lambda r: not is_unknown(r.get("growth_note")))
    growth["evidence_url_ok"] = count(lambda r: is_http_url(r.get("growth_evidence_url")))
    ind = {
        "known": count(lambda r: not is_unknown(r.get("ind_code")) and as_text(r.get("ind_code")) != "unknown"),
        "unknown": count(lambda r: as_text(r.get("ind_code")) in ("", "unknown", UNKNOWN)),
        "conf": {},
    }
    for c in INDUSTRY_CONFS:
        ind["conf"][c] = count(lambda r, c=c: as_text(r.get("ind_conf")) == c)

    jobs = {}
    if jobs_audited:
        all_jobs = []
        for r in profiled:
            all_jobs.extend(j for j in r.get("jobs") or [] if isinstance(j, dict))
        jobs = {
            "jobSource": {k: count(lambda r, k=k: as_text(r.get("jobSource")) == k)
                          for k in JOB_SOURCES},
            "companies_with_jobs": count(lambda r: bool(r.get("jobs"))),
            "total_jobs": len(all_jobs),
            "jobs_with_source_url": sum(1 for j in all_jobs if is_http_url(j.get("source_url"))),
            "jobs_with_salary": sum(1 for j in all_jobs if not is_unknown(j.get("salary"))),
            "jobs_with_salary_url": sum(1 for j in all_jobs if is_http_url(j.get("salary_source_url"))),
        }
    return {
        "total_rows": total,
        "profiled_rows": n,
        "blank_placeholder_rows": total - n,
        "coverage_base": n,
        "fields": field_cov,
        "metrics": {"rank": rank, "segment": segment, "growth": growth,
                    "ind_code": ind, "jobs": jobs},
        "jobs_audited": bool(jobs_audited),
    }


is_profiled = _profiled


def summarize_issues(records, raw_by_name=None, limit=200, ignore_missing=()):
    """批量校验：返回问题统计、明细样例与不完整清单。"""
    ignore = set(ignore_missing or ())
    counts, examples, incomplete, invalid = {}, [], [], []
    for rec in records or []:
        name = as_text(rec.get("name"))
        raw = (raw_by_name or {}).get(name)
        res = validate_record(rec, raw_text=(raw or {}).get("text") if raw else None,
                              raw_urls=(raw or {}).get("urls") if raw else None)
        for issue in res["errors"] + res["warnings"]:
            key = issue["code"]
            counts[key] = counts.get(key, 0) + 1
            if len(examples) < limit:
                examples.append(dict(issue, name=name))
        missing = [f for f in res["missing"] if f not in ignore]
        if res["errors"]:
            invalid.append({"name": name, "errors": res["errors"][:8], "missing": missing})
        elif missing:
            incomplete.append({"name": name, "missing": missing})
    return {"issue_counts": counts, "issue_examples": examples,
            "invalid": invalid, "incomplete": incomplete}
