# -*- coding: utf-8 -*-
"""企业搜索全指标并行采集流程（面向新双选会的一次机会）。

与 collect_roster.py 的区别：
  * 一次规划全部查询（校招/社招/企业信息/榜单资质/成长性），全局去重、并行搜索；
  * 候选页并发抓取 + 全局 URL 缓存；选页顺序固定，并发不改变结果；
  * 原始证据包（查询结果 + 页面正文）先落盘；断点续跑只读证据包，绝不二次搜索；
  * 大模型一次抽齐全指标（基础档案/行业地位/细分资质/成长性/行业码/岗位/线索），
    所有结论必须逐字有原文出处，失败明确降级并记缺口；LLM 不可用退规则抽取；
  * 输出 records.jsonl + 覆盖率/失败/不完整清单，不写任何 sqlite。

默认只写 --out-dir 下的文件；不修改活库、不执行 refresh_all、不生成页面。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import datetime

os.environ.setdefault("FAIR_JS_RENDER", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import company_metrics as M  # noqa: E402
import enrich_by_llm as enrich  # noqa: E402
import ind_code  # noqa: E402
import portal  # noqa: E402
import repository  # noqa: E402

UNKNOWN = M.UNKNOWN

RAW_PAGE_TEXT_LIMIT = 30000
CACHE_TEXT_LIMIT = 60000
MODEL_PAGE_CHARS = 2600
MODEL_TOTAL_CHARS = 18000
MIN_PAGE_CHARS = 200
JS_TRIES = 3
EXTRACT_VERSION = "2026-12-18.2"

PROVINCE_OF_CITY = {}
for _prov, _cities in {
    "北京": ("北京",), "上海": ("上海",), "天津": ("天津",), "重庆": ("重庆",),
    "江苏": ("南京", "苏州", "无锡", "常州", "镇江", "扬州", "南通", "徐州", "盐城",
           "泰州", "淮安", "连云港", "宿迁"),
    "浙江": ("杭州", "宁波", "温州", "嘉兴", "绍兴", "金华", "台州", "湖州", "衢州",
           "丽水", "舟山"),
    "安徽": ("合肥", "芜湖", "蚌埠", "淮南", "马鞍山", "安庆", "黄山", "滁州", "阜阳",
           "宿州", "六安", "亳州", "池州", "宣城", "铜陵"),
    "广东": ("广州", "深圳", "珠海", "汕头", "佛山", "韶关", "湛江", "肇庆", "江门",
           "茂名", "惠州", "梅州", "汕尾", "河源", "阳江", "清远", "东莞", "中山",
           "潮州", "揭阳", "云浮"),
    "湖北": ("武汉", "宜昌", "襄阳", "荆州", "黄冈", "孝感", "十堰", "荆门", "黄石"),
    "四川": ("成都", "绵阳", "德阳", "宜宾", "泸州", "南充", "乐山", "自贡"),
    "陕西": ("西安", "咸阳", "宝鸡", "渭南", "汉中"),
    "山东": ("济南", "青岛", "烟台", "潍坊", "淄博", "临沂", "济宁", "泰安", "威海",
           "日照", "东营", "德州"),
    "湖南": ("长沙", "株洲", "湘潭", "衡阳", "岳阳", "常德", "郴州"),
    "福建": ("福州", "厦门", "泉州", "漳州", "莆田", "宁德", "三明"),
    "河南": ("郑州", "洛阳", "开封", "新乡", "许昌", "南阳"),
    "辽宁": ("沈阳", "大连", "鞍山", "抚顺", "锦州", "营口"),
    "吉林": ("长春", "吉林"), "黑龙江": ("哈尔滨", "大庆"),
    "云南": ("昆明",), "江西": ("南昌", "赣州", "九江"), "贵州": ("贵阳",),
    "山西": ("太原",), "河北": ("石家庄", "唐山", "保定", "秦皇岛"),
    "甘肃": ("兰州",), "新疆": ("乌鲁木齐",), "内蒙古": ("呼和浩特", "包头"),
    "海南": ("海口", "三亚"), "广西": ("南宁", "柳州", "桂林"),
    "宁夏": ("银川",), "青海": ("西宁",), "西藏": ("拉萨",),
}.items():
    for _c in _cities:
        PROVINCE_OF_CITY[_c] = _prov
KNOWN_CITIES = sorted(PROVINCE_OF_CITY, key=len, reverse=True)

NATURE_EV_KEYS = {
    "央企": ("中央企业", "央企", "国务院国资委", "国有独资", "国资委"),
    "国企": ("国有企业", "国企", "国有控股", "国资", "省属", "市属", "国有"),
    "民企": ("民营企业", "民营", "民企", "私营"),
    "外企": ("外商投资", "外资", "外企", "外商独资"),
    "合资": ("合资", "中外合资"),
    "事业单位": ("事业单位", "公益一类", "公益二类"),
}
INDUSTRY_EV_KEYS = {
    "制造": ("制造", "生产", "装备", "工厂", "实业"),
    "医药": ("医药", "制药", "药品", "医疗", "生物"),
    "IT": ("软件", "信息技术", "互联网", "数据", "计算机", "信息"),
    "金融": ("银行", "证券", "基金", "保险", "金融", "期货"),
    "建筑": ("建筑", "工程", "施工", "设计院", "建设", "地产"),
    "能源": ("能源", "电力", "电气", "新能源", "核电", "风电", "石油", "燃气"),
    "消费": ("食品", "零售", "消费", "餐饮", "服装", "家居", "品牌", "酒店", "旅游"),
    "物流": ("物流", "运输", "快递", "供应链", "仓储", "航运"),
    "教育": ("教育", "学校", "培训", "大学", "学院"),
    "政府事业": ("政府", "机关", "事业单位", "委员会", "管理局"),
    "科研服务": ("研究院", "研究所", "科研", "检测", "认证"),
    "专业服务": ("咨询", "法律", "会计", "审计", "人力资源", "设计", "广告", "商务服务"),
    "贸易": ("贸易", "进出口", "批发", "零售", "商贸", "销售"),
    "其他": (),
}
SCALE_EV_RE = re.compile(
    r"500强|上市|集团|员工|万人|千人|营业收入|营收|亿元|龙头|大型|中型|小型|微型|规上")
CAMPUS_RE = re.compile(r"校园招聘|校招|应届|春招|秋招|20\d{2}届")
QUAL_RE = re.compile(
    r"专精特新|小巨人|单项冠军|独角兽|瞪羚|隐形冠军|国家企业技术中心|"
    r"技术创新示范企业|制造业单项冠军")
SELF_CLAIM_RE = re.compile(
    r"行业领先|行业龙头|龙头企业|领军企业|领军者|领先企业|全球领先|国内领先|市场份额第")
OTHER_SUBJECT_RE = re.compile(
    r"客户|顾客|用户|消费者|供应商|合作伙伴|合作方|服务对象|同行|竞争对手|行业|市场")
GROUP_OTHER_RE = re.compile(
    r"母公司|控股股东|旗下|子公司|兄弟公司|关联公司|集团")
BRANCH_MARKS = ("分公司", "子公司", "分行", "分局", "办事处")
PACK_GROUP_ORDER = ("jobs_campus", "jobs_social", "about", "rank", "growth")
SOURCE_METRIC_ORDER = ("profile", "listing", "jobs_campus", "jobs_social",
                       "rank", "qualification", "growth")
SOURCE_METRIC_GROUPS = {
    "profile": ("about",),
    "listing": ("about",),
    "jobs_campus": ("jobs_campus",),
    "jobs_social": ("jobs_social",),
    "rank": ("rank",),
    "qualification": ("rank",),
    "growth": ("growth",),
}
SOURCE_METRIC_FIELDS = {
    "profile": ("city", "province", "nature", "industry", "scale_tier",
                "work_cities", "biz_scope"),
    "listing": ("is_listed", "listing_status"),
    "jobs_campus": ("jobs", "jobSource"),
    "jobs_social": ("jobs",),
    "rank": ("rank_hits",),
    "qualification": ("segment_leader",),
    "growth": ("growth_tier", "growth_hits"),
}
# 缺口补搜词与首轮定向查询分开写：首轮结果不理想时，第二轮换措辞再找来源。
GAP_QUERY_TEMPLATES = {
    "profile": ("about", '"%s" 企业简介 成立时间 员工 总部地址'),
    "listing": ("listing", '"%s" 股票代码 上市公司 挂牌'),
    "jobs_campus": ("jobs_campus", '"%s" 校园招聘 宣讲会 岗位 就业网'),
    "jobs_social": ("jobs_social", '"%s" 社会招聘 社招 岗位 薪资'),
    "rank": ("rank", '"%s" 行业排名 榜单 500强 百强'),
    "qualification": ("rank", '"%s" 专精特新 小巨人 单项冠军 荣誉'),
    "growth": ("growth", '"%s" 年度报告 营业收入 同比增长 融资'),
}
RANK_HIT_RE = re.compile(
    r"(?:世界500强|全球500强|中国500强|中国企业500强|中国民营企业500强|民营企业500强|"
    r"财富中国500强|《财富》中国500强|中国制造业500强|"
    r"[\u4e00-\u9fa5A-Za-z0-9]{2,12}(?:100强|200强|50强|百强|十强))")
GROWTH_RATE_RE = re.compile(
    r"(?:营业收入|营收|销售收入|销售额|净利润|净利|业绩|产值|收入)"
    r"[^。；;\n]{0,30}?(?:同比增长|增长|增速|复合增长|年复合增长)"
    r"[^。；;\n]{0,20}?([0-9]+(?:\.[0-9]+)?\s*(?:%|倍))"
    r"|同比增长\s*[0-9]+(?:\.[0-9]+)?%")
GROWTH_SIGNAL_RE = re.compile(r"融资|独角兽|瞪羚|潜在独角兽|培育独角兽|扩产|新基地|投产|签约|落户")
GROWTH_STRONG_RE = re.compile(
    r"同比|复合增长|增长率|增速|增长\s*[0-9]|[0-9]+(?:\.[0-9]+)?%|"
    r"[0-9]+(?:\.[0-9]+)?倍|成长企业|高成长|独角兽|瞪羚|潜在独角兽")
WORK_CITY_RE = re.compile(
    r"(?:工作地点|工作城市|工作地|base地|base)\s*[:：]?\s*([^\n。；;]{2,80})", re.I)
CLUE_FIELDS = frozenset((
    "福利待遇", "落户与补贴", "培养与晋升", "住宿与通勤", "招聘流程线索",
    "员工口碑", "经营健康度", "经营效益"))
CLUE_PATTERNS = (
    ("福利待遇", re.compile(
        r"五险一金|六险二金|住房公积金|带薪年假|年终奖|餐补|交通补贴|节日福利|免费班车|双休")),
    ("落户与补贴", re.compile(
        r"落户|人才补贴|租房补贴|购房补贴|安家费|生活补贴")),
    ("培养与晋升", re.compile(
        r"培训体系|导师制|职业发展|晋升通道|双通道|轮岗|人才培养")),
    ("住宿与通勤", re.compile(
        r"提供住宿|员工宿舍|人才公寓|通勤班车|班车")),
    ("招聘流程线索", re.compile(
        r"网申|笔试|面试|测评|offer发放|投递截止|招聘流程|简历投递")),
)


def _norm_city(value):
    s = M.as_text(value)
    if len(s) > 2 and s.endswith("市"):
        s = s[:-1]
    return s


def _province_of(city):
    c = _norm_city(city)
    return PROVINCE_OF_CITY.get(c, UNKNOWN) if c else UNKNOWN


def guess_unit_type(name):
    s = M.as_text(name)
    if "有限公司" in s or "股份公司" in s or "公司" in s or "集团" in s:
        return "企业"
    if "大学" in s:
        return "高校"
    if "学院" in s:
        return "高校"
    if any(k in s for k in ("中学", "小学", "幼儿园")):
        return "中小学"
    if any(k in s for k in ("研究院", "研究所", "研究中心", "检测中心", "设计院")):
        return "事业单位/科研院所"
    if re.search(r"\d+部队", s) or "部队" in s:
        return "部队"
    if any(k in s for k in ("局", "委员会", "人民政府", "政府", "法院", "检察院",
                            "管理局", "组织部", "人社局")):
        return "党政机关"
    if any(k in s for k in ("培训", "教育")):
        return "教培"
    return "企业"


def city_tokens(text):
    """按原文出现顺序返回城市（旧实现按城市名长度排，会打乱多城市顺序）。"""
    s = M.as_text(text)
    found = []
    for c in KNOWN_CITIES:
        start = 0
        while True:
            i = s.find(c, start)
            if i < 0:
                break
            found.append((i, -len(c), c))
            start = i + len(c)
    out = []
    for _pos, _neg, c in sorted(found):
        if c not in out:
            out.append(c)
    return out


def _clause_around(text, start, end, delims="。；;，,\n"):
    a, b = max(0, start), min(len(text), end)
    while a > 0 and text[a - 1] not in delims:
        a -= 1
    while b < len(text) and text[b] not in delims:
        b += 1
    return text[a:b], a, b


def _sentence_around(text, start, end):
    return _clause_around(text, start, end, delims="。；;\n")


def _clean_own_brand(name, text):
    s = M.normalize_text(text)
    brands = [b for b in _uniq([name, portal.short_name(name)] + portal.brand_names(name))
              if b and len(b) >= 2]
    for b in sorted(brands, key=len, reverse=True):
        s = s.replace(b, "")
    return s


def _group_context(name, clause):
    if any(k in (name or "") for k in BRANCH_MARKS):
        return True
    return bool(GROUP_OTHER_RE.search(_clean_own_brand(name, clause)))


def _customer_context(clause):
    return bool(OTHER_SUBJECT_RE.search(clause or ""))


def _self_attributable(name, clause, allow_group=False):
    if _customer_context(clause):
        return False
    cleaned = _clean_own_brand(name, clause)
    if GROUP_OTHER_RE.search(cleaned) and not allow_group:
        return False
    return True


def _candidate_group(kind):
    k = str(kind or "")
    if k in ("profile", "profile_full", "profile_official", "about",
             "history", "listing") or k.startswith("about"):
        return "about"
    if k.startswith("jobs_campus"):
        return "jobs_campus"
    if k.startswith("jobs_social"):
        return "jobs_social"
    if k.startswith("rank"):
        return "rank"
    if k.startswith("growth"):
        return "growth"
    return k or "other"


def _sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _safe_name(name):
    return _sha1(name)[:16]


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = "%s.tmp.%d.%d" % (path, os.getpid(), threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _uniq(items):
    out, seen = [], set()
    for x in items or []:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _source_type(url):
    host = (url or "").lower()
    if host.endswith(".edu.cn") or ".edu.cn/" in host:
        return "高校就业网"
    if portal.is_agg(host):
        return "招聘平台"
    if host:
        return "企业官网/公开页"
    return "公开网页"


def _query_key(q, keys):
    return _sha1(json.dumps([q, list(keys)], ensure_ascii=False))


def build_query_plan(name):
    """一家企业一次规划全部查询意图；结果按固定顺序取用，不依赖完成顺序。

    除原有五类宽查询外，追加按指标定向找源的查询（官网/上市/年报/权威榜单/就业网），
    首轮尽量把官方源和权威源找出来，不让通用搜索只返回招聘聚合页。
    """
    b = portal.brand_names(name)
    short = (b[0] if b else name) or name
    core = (b[-2] if len(b) >= 2 else short) or short
    keys = _uniq(list(b) + [name, portal.short_name(name)])
    queries = []

    def add(kind, q):
        if not any(x["q"] == q for x in queries):
            queries.append({"kind": kind, "q": q, "keys": list(keys)})

    for v in _uniq([short, core])[:2]:
        add("jobs_campus", '"%s" 校园招聘' % v)
        add("jobs_social", '"%s" 招聘' % v)
    add("profile", '"%s"' % short)
    if name != short:
        add("profile_full", '"%s"' % name)
    add("rank", '"%s" 500强 百强 专精特新 单项冠军 独角兽' % short)
    add("growth", '"%s" 营收 同比增长 复合增长 融资' % short)
    add("profile_official", '"%s" 官网 关于我们 公司简介' % short)
    add("listing", '"%s" 上市 股票代码 新三板' % short)
    add("jobs_campus_source", '"%s" 校园招聘 就业网 宣讲会 岗位' % short)
    add("jobs_social_source", '"%s" 社会招聘 招聘岗位 薪资' % short)
    add("rank_auth", '"%s" 专精特新 小巨人 制造业单项冠军 工信部' % short)
    add("growth_report", '"%s" 年报 营业收入 同比增长 投资者关系' % short)
    return queries


def build_gap_query_plan(name, gaps, seen_queries=None, limit=7):
    """首轮抓取后按指标缺口生成第二轮补搜查询，词与首轮不同，去重并限量。"""
    b = portal.brand_names(name)
    short = (b[0] if b else name) or name
    keys = _uniq(list(b) + [name, portal.short_name(name)])
    seen = set(seen_queries or ())
    out = []
    for metric in SOURCE_METRIC_ORDER:
        if metric not in (gaps or ()):
            continue
        spec = GAP_QUERY_TEMPLATES.get(metric)
        if not spec:
            continue
        kind, tpl = spec
        q = tpl % short
        if q in seen:
            continue
        seen.add(q)
        entry = {"kind": kind, "q": q, "keys": list(keys),
                 "gap_metric": metric, "round": 2}
        out.append(entry)
        if len(out) >= max(0, int(limit)):
            break
    return out


def _clean_results(results):
    out = []
    for r in results or []:
        if not isinstance(r, dict):
            continue
        url = M.as_text(r.get("url"))
        if not M.is_http_url(url):
            continue
        out.append({"url": url, "title": M.as_text(r.get("title")),
                    "engine": M.as_text(r.get("engine"))})
    return out


def candidates_from_plan(plan_items, per_query=2, max_candidates=12):
    """按五类查询（校招/社招/概况/榜单/成长）保底取候选，顺序完全确定。

    每个 URL 只出现一次，但保留它在所有查询里的命中类别 kinds；先保证每组
    至少有一条，再在同组内补位，避免招聘页挤掉榜单和成长性。
    """
    entries, by_url = [], {}
    group_order, group_urls = [], {}
    for item in plan_items:
        kind = item.get("kind", "")
        group = _candidate_group(kind)
        if group not in group_urls:
            group_order.append(group)
            group_urls[group] = []
        taken = 0
        for r in item.get("results") or []:
            url = M.as_text(r.get("url"))
            if not M.is_http_url(url) or any(sk in url for sk in portal.SKIP):
                continue
            if taken >= per_query:
                break
            taken += 1
            entry = by_url.get(url)
            if entry is None:
                entry = {"url": url, "title": M.as_text(r.get("title")),
                         "engine": M.as_text(r.get("engine")),
                         "kind": kind, "kinds": [kind] if kind else [],
                         "groups": [group]}
                by_url[url] = entry
                entries.append(entry)
            else:
                if kind and kind not in entry["kinds"]:
                    entry["kinds"].append(kind)
                if group not in entry["groups"]:
                    entry["groups"].append(group)
            if url not in group_urls[group]:
                group_urls[group].append(url)

    chosen, seen = [], set()

    def add(entry):
        if entry is None or entry["url"] in seen:
            return False
        seen.add(entry["url"])
        chosen.append(entry)
        return True

    # 第一轮：每组保底一条（组按查询计划首次出现顺序）
    for group in group_order:
        if len(chosen) >= max_candidates:
            break
        if any(group in e["groups"] for e in chosen):
            continue
        for url in group_urls[group]:
            if url not in seen and add(by_url[url]):
                break
    # 后续：按组轮流补位，保证同组后备页能及时顶上
    idxs = {g: 0 for g in group_order}
    while len(chosen) < max_candidates:
        progressed = False
        for group in group_order:
            if len(chosen) >= max_candidates:
                break
            urls = group_urls[group]
            while idxs[group] < len(urls):
                url = urls[idxs[group]]
                idxs[group] += 1
                if url not in seen:
                    add(by_url[url])
                    progressed = True
                    break
        if not progressed:
            break
    return [{"url": e["url"], "title": e["title"], "engine": e["engine"],
             "kind": e["kind"], "kinds": list(e["kinds"])} for e in chosen]


def _coverage_field_filled(rec, field):
    v = (rec or {}).get(field)
    if field in ("jobs", "rank_hits", "growth_hits", "work_cities"):
        return bool(v)
    if field == "segment_leader":
        return v in ("third_party_top", "self_claim")
    if field == "growth_tier":
        return v in ("rising_star", "note_only") or bool((rec or {}).get("growth_hits"))
    if field == "jobSource":
        return not M.is_unknown(v)
    if field == "is_listed":
        return v is not None or not M.is_unknown((rec or {}).get("listing_status"))
    if field == "listing_status":
        return not M.is_unknown(v)
    return not M.is_unknown(v)


def _metric_extracted(metric, rec, nonent=False):
    if nonent and metric in ("rank", "qualification", "growth"):
        return None
    rec = rec or {}
    if metric == "profile":
        return all(_coverage_field_filled(rec, f)
                   for f in ("city", "province", "nature", "industry",
                             "scale_tier", "work_cities", "biz_scope"))
    if metric == "listing":
        return (_coverage_field_filled(rec, "listing_status")
                or rec.get("is_listed") is not None)
    if metric == "jobs_campus":
        return bool(rec.get("jobs")) and not M.is_unknown(rec.get("jobSource"))
    if metric == "jobs_social":
        return any(str(j.get("stage") or "") == "社招" for j in (rec.get("jobs") or []))
    if metric == "rank":
        return bool(rec.get("rank_hits"))
    if metric == "qualification":
        return rec.get("segment_leader") in ("third_party_top", "self_claim")
    if metric == "growth":
        return (rec.get("growth_tier") in ("rising_star", "note_only")
                or bool(rec.get("growth_hits")))
    return False


def source_coverage_from_pack(name, pack, rec):
    """按指标核对：有没有找到对应来源页，以及规则抽取是否拿到了该指标。"""
    group_pages = {}
    for p in (pack or {}).get("pages") or []:
        kinds = p.get("kinds") or ([p.get("kind")] if p.get("kind") else [])
        for k in kinds:
            g = _candidate_group(k)
            group_pages.setdefault(g, []).append(p)
    nonent = (rec or {}).get("non_enterprise") == "1"
    metrics, gaps = {}, []
    for metric in SOURCE_METRIC_ORDER:
        matched = []
        seen_urls = set()
        for g in SOURCE_METRIC_GROUPS[metric]:
            for p in group_pages.get(g, []):
                u = p.get("url") or ""
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    matched.append(p)
        urls = [p.get("url") for p in matched if p.get("url")]
        extracted = _metric_extracted(metric, rec, nonent)
        fields = {f: _coverage_field_filled(rec, f)
                  for f in SOURCE_METRIC_FIELDS[metric]}
        if extracted is None:
            status, reason, gap = "not_applicable", "", False
        elif not urls:
            status, reason, gap = "missing", "no_source_page", True
        elif not extracted:
            status, reason, gap = "source_only", "source_found_field_missing", True
        else:
            status, reason, gap = "covered", "", False
        if gap:
            gaps.append(metric)
        metrics[metric] = {
            "status": status,
            "gap": gap,
            "gap_reason": reason,
            "source_groups": list(SOURCE_METRIC_GROUPS[metric]),
            "source_pages": len(matched),
            "source_urls": urls[:6],
            "extracted": extracted,
            "fields": fields,
            "gap_query": "",
            "supplemented": False,
        }
    return {"metrics": metrics, "gaps": gaps, "rounds": 1, "gap_queries": []}


def default_search(q, keys):
    import zh_search
    return zh_search.search(q, n=6, keys=keys, want=2)


def default_fetch_text(url):
    return portal.strip_html(portal.fetch(url))


def default_render_text(url):
    return portal.strip_html(portal.fetch_js(url, timeout=18, budget=6000))


def default_llm(name, prompt):
    return portal._llm_json(prompt, max_tokens=4000)


PROMPT_HEAD = """你在把多家企业公开网页整理成结构化档案。只输出 JSON，不要解释、不要输出 Markdown。

【企业】__NAME__
【网页原文（已标出页码与 URL；只能引用下面出现过的原文，不能引用外部知识）】
<<<
__PAGES___
>>>

【行业码表（ind_code 只能从中选一个）】
__CODES__

【输出 JSON 格式】
{
  "unit_type": "企业|事业单位/科研院所|高校|中小学|党政机关|部队|教培|其他",
  "nature": "央企|国企|民企|外企|合资|事业单位|未知",
  "city": "总部城市（不带“市”字），未知写 未知",
  "province": "省份/直辖市，未知写 未知",
  "industry": "制造|医药|IT|金融|建筑|能源|消费|物流|教育|政府事业|科研服务|专业服务|贸易|其他|未知",
  "scale_tier": "龙头特大|大型|中型|中小型|微型|未知",
  "is_listed": true 或 false 或 null,
  "work_cities": ["主要工作城市"],
  "biz_scope": "靠什么挣钱：主营产品/服务+应用领域，40~70字；原文没有写 未知",
  "ind_code": "行业码或 unknown",
  "jobSource": "校招公告|社招信息|websearch|未知",
  "jobs": [{"title":"原文岗位名","duty":"原文动词描述","place":"工作地点","stage":"实习|校招|社招|未知",
            "requirements":"学历专业等","headcount":数字或"未知","urgency":"高|中|低|未知",
            "group":"部门或未知","salary":"薪资原文或未知"}],
  "jobEvidence": "支撑岗位的原文逐字片段",
  "rank": {
    "hits": [{"list":"榜单全名","year":"","rank":"","rank_dim":"industry|scale",
              "rank_tier":"global_leader|national_leader|china500|province100|niche",
              "confidence":"high|medium|low","group_scope":"本主体|集团·非本主体",
              "quote":"该榜单表述的原文逐字片段"}]
  },
  "segment": "细分主营/产品定位（不是岗位）",
  "segment_evidence": "支撑 segment 的原文逐字片段",
  "segment_leader": "third_party_top|self_claim|none|unknown",
  "segment_leader_evidence": "支撑资质/领先表述的原文逐字片段",
  "growth_tier": "rising_star|note_only|none|unknown",
  "growth_note": "成长性一句话说明；none/unknown 也要写原因",
  "growth_evidence": "支撑成长性的原文逐字片段",
  "growth_hits": [{"report":"榜单/报告名","year":"","metric":"指标","value":"数值",
                   "rank":"名次","confidence":"high|medium|low","cls":"A|B|C",
                   "quote":"原文逐字片段"}],
  "clues": [{"field":"福利待遇|落户与补贴|培养与晋升|住宿与通勤|招聘流程线索|员工口碑|经营健康度|经营效益",
             "value":"客观要点","quote":"原文逐字片段"}],
  "evidence": {
    "city": "原文逐字片段", "province": "原文逐字片段", "nature": "原文逐字片段",
    "industry": "原文逐字片段", "scale_tier": "原文逐字片段",
    "work_cities": "原文逐字片段", "is_listed": "原文逐字片段",
    "biz_scope": "原文逐字片段", "segment": "原文逐字片段"
  }
}

【铁律】
1. 只写网页原文里明确出现的事实。原文没写就写「未知」或空数组；绝不凭企业名猜。
2. evidence / quote / jobEvidence / segment_evidence / segment_leader_evidence /
   growth_evidence / clues[].quote 必须逐字复制原文片段（可截取，不可改写、不可拼接意图词）。
3. city/province/nature/industry/scale_tier/work_cities/is_listed/segment 的 evidence 必须能在
   原文找到；找不到对应原文则把该字段写「未知」。
4. 行业地位只认公开榜单：rank.hits 只放 500强/百强/行业排名等榜单，并写清 group_scope：
   榜单属于母公司/集团而非本主体（如本主体是分公司/子公司）必须写「集团·非本主体」。
   专精特新、单项冠军、独角兽、瞪羚、行业领先等资质不要写进 rank.hits：
   - 官方认定类（专精特新小巨人/制造业单项冠军/独角兽/瞪羚/国家企业技术中心等）→ segment_leader=third_party_top，并给原文；
   - 企业自述「行业领先/龙头/领军」→ segment_leader=self_claim；
   - 页面检索过但没有任何相关表述 → segment_leader=none；
   - 非企业主体（学校/党政/事业单位/部队）→ segment_leader=unknown、不要编榜单。
5. 成长性：rising_star 必须有明确增速/复合增长/成长企业榜/独角兽或瞪羚原文；
   note_only 用于融资、扩产、签约等积极信号但无明确增速；页面检索过但无成长证据写 none
   并在 growth_note 说明；不要自己计算增长率，不要把母公司增速写成本主体（如需备注写清集团口径）。
6. 岗位：只抽原文岗位名（title 逐字）；stage 只有原文出现实习/校招/校园招聘/应届/春招/秋招/社招才填；
   原文没有岗位 → jobs=[]、jobSource="未知"。社招/招聘站记录写「社招信息」或「websearch」；
   不要从业务描述推断岗位；不要编造人数、薪资、部门，薪资未写写「未知」。
7. biz_scope 与岗位解耦：jobs 为空也必须写主营（有原文才写）；ind_code 只看主营，不看招什么岗。
8. 母公司/子公司/分公司数据不得冒充本主体；拿不准写未知/集团·非本主体。
9. clues 只放原文明确写到的福利/补贴/培养/住宿/流程/口碑/经营信息，每条必须带原文 quote。"""


def build_prompt(name, pack_text):
    return (PROMPT_HEAD.replace("__NAME__", name)
            .replace("__PAGES___", pack_text)
            .replace("__CODES__", enrich._CODE_TABLE))


def _page_excerpt(text, limit=MODEL_PAGE_CHARS):
    t = M.normalize_text(text)
    if len(t) <= limit:
        return t
    anchors = (
        r"公司简介|企业简介|关于我们|主营业务|经营范围|主要从事|专注于|致力于",
        r"校园招聘|招聘岗位|招聘专业|岗位职责|任职要求|工作地点|社会招聘|校招|招聘",
        r"世界500强|中国500强|百强|排名|榜单|专精特新|单项冠军|独角兽|瞪羚|行业领先|龙头",
        r"营业收入|营收|同比增长|复合增长|增长率|增速|融资|净利润",
        r"福利|五险一金|公积金|年终奖|落户|补贴|住宿|班车|培训|晋升",
    )
    ranges = []
    for pat in anchors:
        m = re.search(pat, t)
        if m:
            ranges.append((max(0, m.start() - 350), min(len(t), m.end() + 900)))
    merged = []
    for a, b in sorted(ranges):
        if merged and a <= merged[-1][1] + 80:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    out, used = [], 0
    for a, b in merged:
        piece = t[a:b]
        if used + len(piece) > limit:
            piece = piece[:max(0, limit - used)]
        if piece:
            out.append(piece)
            used += len(piece)
        if used >= limit:
            break
    if used < min(limit // 2, 600):
        prefix = t[:limit - used]
        if prefix and not out:
            out.append(prefix)
    return " … ".join(out)[:limit]


def _scrub_for_model(text):
    """模型输入前去掉无关联系方式/证件号，避免把私人信息送进模型。"""
    s = str(text or "")
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[邮箱已隐去]", s)
    s = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[电话已隐去]", s)
    s = re.sub(r"(?<!\d)\d{17}[\dXx](?!\d)", "[证件号已隐去]", s)
    return s


def build_pack_text(pack):
    """按五组分配提示词预算：任一页再长也不能把榜单/成长性等组挤出提示词。"""
    pages = pack.get("pages") or []
    if not pages:
        return ""
    grouped, order = {}, []
    for i, p in enumerate(pages, 1):
        g = _candidate_group(p.get("kind") or "")
        if g not in grouped:
            grouped[g] = []
            order.append(g)
        grouped[g].append((i, p))
    order = ([g for g in PACK_GROUP_ORDER if g in grouped]
             + [g for g in order if g not in PACK_GROUP_ORDER])
    if not order:
        return ""
    share = max(600, MODEL_TOTAL_CHARS // len(order))
    chunks = []
    for group in order:
        budget, used = share, 0
        for i, p in grouped[group]:
            if used >= budget:
                break
            header = "【页面 %d｜URL: %s｜标题: %s】\n" % (
                i, p.get("url", ""), p.get("title", ""))
            room = budget - used - len(header) - 2
            if room < 120:
                break
            text = _scrub_for_model(p.get("text") or "")
            ex = _page_excerpt(text, min(MODEL_PAGE_CHARS, room))
            if not ex:
                continue
            piece = header + ex
            chunks.append(piece)
            used += len(piece) + 2
    return "\n\n".join(chunks)[:MODEL_TOTAL_CHARS]


class PageIndex:
    """页面正文索引：把模型给的一句引用定位到真实页面与 URL。"""

    def __init__(self, pages):
        self.pages = [p for p in (pages or []) if p.get("url") and p.get("text")]
        self._norm = [(p, M.normalize_text(p["text"])) for p in self.pages]

    def locate(self, quote):
        q = M.normalize_text(quote)
        if len(q) < 2:
            return None
        for p, t in self._norm:
            if q in t:
                return p["url"], q, p
        return None

    def page_of(self, needle):
        n = M.normalize_text(needle)
        if len(n) < 2:
            return None
        for p, t in self._norm:
            if n in t:
                return p
        return None

    def find_window(self, pattern, width=180):
        rx = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
        for p, t in self._norm:
            m = rx.search(t)
            if m:
                a = max(0, m.start() - width // 2)
                b = min(len(t), m.end() + width // 2)
                return p["url"], t[a:b]
        return None


def _ev_quote(raw, key, idx, fallback_pat=None):
    ev = raw.get("evidence") if isinstance(raw.get("evidence"), dict) else {}
    q = M.as_text(ev.get(key))
    if not q:
        alias = {"biz_scope": "bizEvidence", "jobSource": "jobEvidence",
                 "segment": "segment_evidence", "growth_tier": "growth_evidence",
                 "segment_leader": "segment_leader_evidence"}
        q = M.as_text(raw.get(alias.get(key, key + "_evidence")))
    loc = idx.locate(q)
    if loc:
        return loc[0], loc[1]
    if fallback_pat:
        w = idx.find_window(fallback_pat)
        if w:
            return w
    return "", ""


def _ev_for_enum(raw, key, idx, allowed, ev_keys=None):
    val = M.as_text(raw.get(key))
    if allowed is not None and val not in allowed:
        return UNKNOWN, "", ""
    if M.is_unknown(val):
        return UNKNOWN, "", ""
    url, quote = _ev_quote(raw, key, idx)
    keys = ev_keys.get(val, ()) if isinstance(ev_keys, dict) else (ev_keys or ())
    if keys:
        pat = "|".join(re.escape(k) for k in keys if k)
        if not (url and any(k in quote for k in keys)):
            w = idx.find_window(pat) if pat else None
            url, quote = w if w else ("", "")
    if not url:
        return UNKNOWN, "", ""
    return val, url, quote


def _override_code(override, name):
    if isinstance(override, dict) and name in override:
        info = override[name] or {}
        code = ind_code.normalize(info.get("code"))
        if code != "unknown":
            return code, "manual", "人工确认：" + M.as_text(info.get("why") or "覆盖表")
    return None


def _assign_ind_code(name, industry, segment, biz_scope, raw_code, classify_fn, override):
    ov = _override_code(override, name)
    if ov:
        return ov
    code = ind_code.normalize(raw_code)
    if code != "unknown":
        why = "大模型按主营判定：" + (biz_scope[:48] if not M.is_unknown(biz_scope) else "无主营描述")
        return code, "model", why
    try:
        code2, conf2, why2 = classify_fn(
            name=name, industry=industry if not M.is_unknown(industry) else "",
            segment=segment if not M.is_unknown(segment) else "",
            scope=biz_scope if not M.is_unknown(biz_scope) else "",
            brief=biz_scope if not M.is_unknown(biz_scope) else "")
    except Exception as exc:
        return "unknown", "none", "规则判码异常：%s" % str(exc)[:60]
    code2 = ind_code.normalize(code2)
    if code2 == "unknown":
        return "unknown", "none", why2 or "主营信息不足，无法判码"
    return code2, conf2 if conf2 in M.INDUSTRY_CONFS else "low", why2 or "规则判码"


def _base_fields(name):
    unit = guess_unit_type(name)
    nonent = unit in M.NON_ENTERPRISE_UNIT_TYPES
    if nonent:
        rank = M.derive_rank_fields(True, [])
    else:
        rank = {"industry_rank_label": "", "rank_checked": "0", "rank_tier": "",
                "rank_dim": "", "rank_hits": []}
    return {
        "name": name, "city": UNKNOWN, "province": UNKNOWN, "nature": UNKNOWN,
        "industry": UNKNOWN, "scale_tier": UNKNOWN, "is_listed": None,
        "listing_status": UNKNOWN, "is_listed_url": "", "is_listed_quote": "",
        "work_cities": [], "work_cities_detail": [], "unit_type": unit,
        "non_enterprise": "1" if nonent else "0",
        "biz_scope": UNKNOWN, "bizEvidence": UNKNOWN,
        "ind_code": "unknown", "ind_conf": "none", "ind_why": "",
        "industry_rank_label": rank["industry_rank_label"],
        "rank_checked": rank["rank_checked"], "rank_tier": rank["rank_tier"],
        "rank_dim": rank["rank_dim"], "rank_hits": rank["rank_hits"],
        "industry_recheck": "", "recheck_note": "",
        "segment": UNKNOWN, "segment_source_url": "", "segment_leader": "unknown",
        "segment_leader_url": "", "segment_leader_conf": "",
        "growth_tier": "unknown", "growth_note": "", "growth_hits": [],
        "growth_evidence_url": "",
        "jobSource": UNKNOWN, "jobs": [], "jobEvidence": UNKNOWN,
        "source": UNKNOWN, "date": time.strftime("%Y-%m-%d"),
        "clues": [], "city_url": "", "nature_url": "", "industry_url": "",
        "scale_tier_url": "", "work_cities_url": "",
        "notes": "", "mode": "rule", "searched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _rule_segment_leader(idx, nonent, name=""):
    if nonent:
        return "unknown", "", ""
    for pat, val, conf in ((QUAL_RE, "third_party_top", "medium"),
                           (SELF_CLAIM_RE, "self_claim", "low")):
        for p, t in idx._norm:
            for m in pat.finditer(t):
                clause, _a, _b = _clause_around(t, m.start(), m.end())
                if not _self_attributable(name, clause):
                    continue
                a = max(0, m.start() - 40)
                b = min(len(t), m.end() + 60)
                return val, p["url"], conf
    if idx.pages:
        return "none", "", "medium"
    return "unknown", "", ""


def _rule_rank(idx, name, nonent):
    if nonent:
        return [], "unknown", "", ""
    hits = []
    brands = [b for b in ([name, portal.short_name(name)] + portal.brand_names(name))
              if b and len(b) >= 2 and b not in ("公司", "集团", "有限")]
    branch = any(k in name for k in BRANCH_MARKS)
    for p, t in idx._norm:
        title = p.get("title") or ""
        for m in RANK_HIT_RE.finditer(t):
            phrase = M.normalize_text(m.group(0)).strip("《》 ")
            phrase = re.sub(r"^(?:20\d{2}年?|年度)", "", phrase)
            if len(phrase) > 36:
                phrase = phrase[-30:]
            clause, _ca, _cb = _clause_around(t, m.start(), m.end())
            sentence, _sa, _sb = _sentence_around(t, m.start(), m.end())
            # 客户/供应商/被服务对象的榜单荣誉不得算到本公司头上
            if _customer_context(clause):
                continue
            subject_blob = " ".join([clause, sentence, title])
            if brands and not any(b in subject_blob for b in brands) \
                    and not re.search(r"公司|本企业|我司|本主体", clause):
                continue
            window = M.normalize_text(t[max(0, m.start() - 45):m.end() + 60])
            if "500强" in phrase:
                tier = "global_leader" if "世界" in phrase or "全球" in phrase else "china500"
            elif any(k in phrase for k in ("百强", "十强", "100强", "200强", "50强")):
                tier = "province100" if any(k in phrase for k in ("省", "市", "行业", "民营")) else "niche"
            else:
                tier = "niche"
            year_m = re.search(r"20\d{2}", sentence)
            rank_m = (re.search(r"(?:第|排名第?|位列第?)\s*(\d{1,4})", sentence)
                      or re.search(r"(\d{1,4})\s*(?:名|位)", sentence))
            group_scope = "集团·非本主体" if (branch or _group_context(name, clause)) else "本主体"
            hit = {"list": phrase, "year": year_m.group(0) if year_m else "",
                   "rank": rank_m.group(1) if rank_m else "",
                   "rank_dim": "scale" if "500强" in phrase or "百强" in phrase else "industry",
                   "rank_tier": tier, "source_url": p["url"], "confidence": "low",
                   "group_scope": group_scope, "quote": window}
            key = (hit["list"], hit["year"], hit["rank"], hit["source_url"], hit["group_scope"])
            if not any((h["list"], h["year"], h["rank"], h["source_url"],
                        h["group_scope"]) == key for h in hits):
                hits.append(hit)
            if len(hits) >= 10:
                break
        if len(hits) >= 10:
            break
    hits = M.clean_rank_hits(hits)
    sl, sl_url, sl_conf = _rule_segment_leader(idx, False, name)
    return hits, sl, sl_url, sl_conf


def _rule_growth(idx, nonent, name=""):
    if nonent:
        return {"growth_tier": "none", "growth_note": "非企业主体，不适用成长性评价",
                "growth_hits": [], "growth_evidence_url": ""}
    if not idx.pages:
        return {"growth_tier": "unknown", "growth_note": "未抓取到有效页面",
                "growth_hits": [], "growth_evidence_url": ""}
    for p, t in idx._norm:
        for m in GROWTH_RATE_RE.finditer(t):
            clause, _a, _b = _clause_around(t, m.start(), m.end())
            if not _self_attributable(name, clause):
                continue
            a = max(0, m.start() - 40)
            b = min(len(t), m.end() + 60)
            quote = t[a:b]
            year_m = re.search(r"20\d{2}", clause)
            hit_quote = M.normalize_text(clause)
            val = (m.group(1) or "").strip() or M.normalize_text(m.group(0))[-16:]
            return {
                "growth_tier": "rising_star",
                "growth_note": "规则抽取：" + hit_quote[:110],
                "growth_hits": [{"report": "公开页面增速表述",
                                 "year": year_m.group(0) if year_m else "",
                                 "metric": "营业收入/业绩增速表述", "value": val,
                                 "rank": "", "source_url": p["url"],
                                 "confidence": "medium", "cls": "B",
                                 "quote": hit_quote, "claim": quote}],
                "growth_evidence_url": p["url"],
                "growth_quote": hit_quote,
            }
    for p, t in idx._norm:
        for m in GROWTH_SIGNAL_RE.finditer(t):
            clause, _a, _b = _clause_around(t, m.start(), m.end())
            if not _self_attributable(name, clause):
                continue
            quote = needle = M.normalize_text(clause)
            year_m = re.search(r"20\d{2}", clause)
            return {
                "growth_tier": "note_only",
                "growth_note": "规则抽取：" + quote[:110],
                "growth_hits": [{"report": "公开页面成长信号",
                                 "year": year_m.group(0) if year_m else "",
                                 "metric": "成长信号", "value": m.group(0),
                                 "rank": "", "source_url": p["url"],
                                 "confidence": "low", "cls": "C",
                                 "quote": needle, "claim": quote}],
                "growth_evidence_url": p["url"],
                "growth_quote": needle,
            }
    return {"growth_tier": "none", "growth_note": "抓取页面未见明确成长性证据",
            "growth_hits": [], "growth_evidence_url": "", "growth_quote": ""}


SCALE_EMP_RE = re.compile(
    r"(?:员工|职工|在职员工|人员规模)[^。；;\n]{0,12}?([0-9]+(?:\.[0-9]+)?)\s*(万)?\s*(?:余|多)?\s*人")
SCALE_BIG_RE = re.compile(r"世界500强|全球500强|中国500强|中国企业500强|中国民营企业500强|民营企业500强|百强企业")


def _scale_from_employee_quote(quote):
    m = SCALE_EMP_RE.search(M.normalize_text(quote or ""))
    if not m:
        return None
    try:
        num = float(m.group(1)) * (10000 if m.group(2) else 1)
    except ValueError:
        return None
    if num >= 10000:
        return "龙头特大"
    if num >= 1000:
        return "大型"
    if num >= 300:
        return "中型"
    if num >= 50:
        return "中小型"
    return "微型"


def _rule_scale(idx, name=""):
    for p, t in idx._norm:
        for m in SCALE_EMP_RE.finditer(t):
            clause, _a, _b = _clause_around(t, m.start(), m.end())
            # 招聘人数、集团/母公司人数不能当成本公司员工规模
            if _customer_context(clause) or _group_context(name, clause) \
                    or re.search(r"招聘|拟招|扩招|计划招", clause):
                continue
            try:
                num = float(m.group(1)) * (10000 if m.group(2) else 1)
            except ValueError:
                continue
            if num >= 10000:
                tier = "龙头特大"
            elif num >= 1000:
                tier = "大型"
            elif num >= 300:
                tier = "中型"
            elif num >= 50:
                tier = "中小型"
            else:
                tier = "微型"
            a = max(0, m.start() - 40)
            b = min(len(t), m.end() + 50)
            return tier, p["url"], t[a:b]
    return UNKNOWN, "", ""


def _rule_work_cities(idx):
    out, details, url = [], [], ""
    for p, t in idx._norm:
        for m in WORK_CITY_RE.finditer(t):
            toks = city_tokens(m.group(1))
            if not toks:
                continue
            if not url:
                url = p["url"]
            quote = M.normalize_text(m.group(0))
            for c in toks:
                if c not in out:
                    out.append(c)
                details.append({"city": c, "source_url": p["url"], "quote": quote})
    return out, url, details


def _rule_clues(idx):
    out, seen = [], set()
    for p, t in idx._norm:
        for field, rx in CLUE_PATTERNS:
            m = rx.search(t)
            if not m:
                continue
            a = max(0, m.start() - 25)
            b = min(len(t), m.end() + 75)
            quote = t[a:b]
            value = t[max(0, m.start() - 8):min(len(t), m.end() + 42)]
            key = (field, quote[:60], p["url"])
            if key in seen:
                continue
            seen.add(key)
            out.append({"field": field, "value": value[:140], "claim": quote,
                        "source_url": p["url"], "source_type": _source_type(p["url"]),
                        "confidence": "low"})
            if len(out) >= 15:
                return out
    return out


def _listing_from_quote(quote, name=""):
    """从原句判断上市状态：区分未上市/拟上市/集团上市/已上市，否定优先。"""
    q = M.normalize_text(quote)
    if not q:
        return None, UNKNOWN
    if re.search(r"(?:未|尚未|暂未|没有|非)\s*上市|未上市|非上市公司", q):
        return False, "未上市"
    if re.search(r"(?:拟|计划|筹备|准备|冲刺|申请|启动)[^。；;]{0,8}上市|"
                 r"IPO在审|递交招股|过会|IPO辅导|上市辅导", q):
        return None, "拟上市"
    own = _clean_own_brand(name, q) if name else q
    if re.search(r"(?:母公司|控股股东|旗下|子公司|兄弟公司|关联公司|集团)"
                 r"[^。；;]{0,14}(?:已|成功|正式)?上市|上市公司控股|旗下上市公司", own):
        return None, "集团上市"
    if re.search(r"(?:产品|新品|项目|服务|方案|软件|系统|课程|门店|品牌)"
                 r"[^。；;]{0,6}上市", q):
        return None, UNKNOWN
    if re.search(r"上市公司|(?:证券交易所|A股|H股|港交所|上交所|深交所|北交所|"
                 r"新三板|创业板|科创板)[^。；;]{0,10}(?:上市|挂牌)|"
                 r"(?:已|成功|正式)[^。；;]{0,4}上市|(?:在|于)[^。；;]{0,12}上市", q):
        return True, "已上市"
    return None, UNKNOWN


def _rule_listing(idx, name=""):
    for p, t in idx._norm:
        for m in re.finditer(r"上市|IPO|挂牌", t):
            sentence, _a, _b = _sentence_around(t, m.start(), m.end())
            if _customer_context(sentence):
                continue
            val, status = _listing_from_quote(sentence, name)
            if status != UNKNOWN:
                return val, status, p["url"], M.normalize_text(sentence)
    return None, UNKNOWN, "", ""


def _all_job_titles(text, known):
    titles = [M.as_text(t) for t in known if M.as_text(t)]
    try:
        extracted, _stage = portal.extract_jobs(text, "")
        for j in extracted:
            t = M.as_text(j.get("title"))
            if t and t not in titles:
                titles.append(t)
    except Exception:
        pass
    return titles


def _job_scope(text, title, titles):
    """岗位行/段：从岗位名起，到下一个岗位名或本句结束；用于薪资/人数绑定。"""
    pos = text.find(title)
    if pos < 0:
        return ""
    end = len(text)
    for ot in titles:
        if not ot or ot == title:
            continue
        j = text.find(ot, pos + len(title))
        if j >= 0:
            end = min(end, j)
    if end == len(text):
        m = re.search(r"[。；;\n]", text[pos + len(title):])
        if m:
            end = pos + len(title) + m.end()
    return text[pos:min(end, pos + 1000)]


def _stage_evidence(text, title, scope):
    if CAMPUS_RE.search(scope):
        return "校招"
    if "实习" in scope:
        return "实习"
    if "社会招聘" in scope or "社招" in scope:
        return "社招"
    pos = text.find(title)
    if pos >= 0:
        pre = text[max(0, pos - 120):pos]
        seg = re.split(r"[。；;\n]", pre)[-1]
        if CAMPUS_RE.search(seg):
            return "校招"
        if "社会招聘" in seg or "社招" in seg:
            return "社招"
        if "实习" in seg:
            return "实习"
    has_c = bool(CAMPUS_RE.search(text))
    has_s = ("社会招聘" in text or "社招" in text)
    if has_c and not has_s:
        return "校招"
    if has_s and not has_c:
        return "社招"
    if "实习" in text and not has_c and not has_s:
        return "实习"
    return "未知"


def _number_in_scope(num, scope):
    if isinstance(num, bool) or not isinstance(num, int) or num < 0:
        return False
    return re.search(r"(?<!\d)%d(?!\d)" % num, scope or "") is not None


def _stage_to_source(stages):
    stages = set(stages)
    if not stages:
        return UNKNOWN
    if stages <= {"校招", "实习"} and stages & {"校招", "实习"}:
        return "校招公告"
    if stages == {"社招"}:
        return "社招信息"
    return "websearch"


def _rule_jobs(idx, city, name=""):
    best = None
    for p in idx.pages:
        text = p["text"]
        score = sum(1 for k in portal.JOB_ACCEPT if k in text)
        if score >= 2 and (best is None or score > best[0]):
            best = (score, p, text)
    if not best:
        return {"jobs": [], "jobSource": UNKNOWN, "jobEvidence": UNKNOWN, "source": UNKNOWN}
    _, p, text = best
    jobs_raw, _page_stage = portal.extract_jobs(text, "" if M.is_unknown(city) else city)
    titles = _all_job_titles(text, [j.get("title") for j in jobs_raw])
    jobs = []
    for j in jobs_raw:
        title = M.as_text(j.get("title"))
        if not title or not M.quote_in_text(title, text):
            continue
        scope = _job_scope(text, title, titles)
        stage = _stage_evidence(text, title, scope)
        sal = M.as_text(j.get("salary")) or UNKNOWN
        item = {"title": title, "requirements": M.as_text(j.get("requirements")) or "未知",
                "headcount": j.get("headcount") if isinstance(j.get("headcount"), int) else "未知",
                "urgency": enrich.pick(j.get("urgency"), enrich.URGENCY),
                "group": M.as_text(j.get("group")) or "未知",
                "salary": sal, "source_url": p["url"], "stage": stage}
        if not M.is_unknown(sal) and M.quote_in_text(sal, scope):
            item["salary_source"] = "招聘公告原文"
            item["salary_source_url"] = p["url"]
        else:
            item["salary"] = UNKNOWN
        jobs.append(item)
    if not jobs:
        return {"jobs": [], "jobSource": UNKNOWN, "jobEvidence": UNKNOWN, "source": UNKNOWN}
    source_kind = _stage_to_source([j.get("stage") for j in jobs])
    w = idx.find_window(re.escape(jobs[0]["title"])) or idx.find_window(r"校园招聘|招聘|岗位")
    if not w:
        return {"jobs": [], "jobSource": UNKNOWN, "jobEvidence": UNKNOWN, "source": UNKNOWN}
    ev_url, ev_quote = w
    return {"jobs": jobs, "jobSource": source_kind, "jobEvidence": ev_quote, "source": ev_url}


def rule_record(name, pack, today=None, classify_fn=None, override=None):
    """无模型兜底：只用规则从证据包抽；每条结论仍要能在页面正文找到依据。"""
    classify_fn = classify_fn or ind_code.classify
    idx = PageIndex((pack or {}).get("pages"))
    rec = _base_fields(name)
    rec["date"] = today or time.strftime("%Y-%m-%d")
    rec["searched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    rec["mode"] = "rule"
    if not idx.pages:
        rec["growth_tier"] = "unknown"
        rec["growth_note"] = "未抓取到有效页面"
        rec["notes"] = "规则抽取：未抓到有效页面"
        return rec

    # 基础档案
    city = _norm_city(portal.name_city(name))
    if not city:
        for _p, t in idx._norm:
            c = portal.guess_city(t, name)
            if not M.is_unknown(c):
                city = _norm_city(c)
                break
    if city:
        rec["city"] = city
        rec["province"] = _province_of(city)
        w = idx.find_window(re.escape(city) + "市?")
        if w and city in w[1]:
            rec["city_url"] = w[0]
    for _p, t in idx._norm:
        v = portal.guess_nature(t)
        if not M.is_unknown(v):
            rec["nature"] = v
            w = idx.find_window("|".join(re.escape(k) for k in NATURE_EV_KEYS.get(v, ())))
            if w:
                rec["nature_url"] = w[0]
            break
    for _p, t in idx._norm:
        v = portal.guess_industry(t)
        if not M.is_unknown(v):
            rec["industry"] = v
            w = idx.find_window("|".join(re.escape(k) for k in INDUSTRY_EV_KEYS.get(v, ())))
            if w:
                rec["industry_url"] = w[0]
            break
    for _p, t in idx._norm:
        s = portal.guess_scope(t)
        if not M.is_unknown(s):
            loc = idx.locate(s)
            if loc:
                rec["biz_scope"] = s
                rec["bizEvidence"] = loc[1]
                rec["segment"] = s
                rec["segment_source_url"] = loc[0]
                rec["industry_url"] = rec["industry_url"] or loc[0]
                break
    # 岗位
    jobs_info = _rule_jobs(idx, rec["city"], name)
    rec["jobs"] = jobs_info["jobs"]
    rec["jobSource"] = jobs_info["jobSource"]
    rec["jobEvidence"] = jobs_info["jobEvidence"]
    rec["source"] = jobs_info["source"] if jobs_info["source"] != UNKNOWN else idx.pages[0]["url"]
    rec["date"] = today or time.strftime("%Y-%m-%d")
    wc, wc_url, wc_detail = _rule_work_cities(idx)
    if wc:
        rec["work_cities"], rec["work_cities_url"] = wc, wc_url
        rec["work_cities_detail"] = wc_detail
    scale, scale_url, _scale_quote = _rule_scale(idx, name)
    if not M.is_unknown(scale):
        rec["scale_tier"], rec["scale_tier_url"] = scale, scale_url
    lval, lstatus, lurl, lquote = _rule_listing(idx, name)
    rec["is_listed"], rec["listing_status"] = lval, lstatus
    rec["is_listed_url"], rec["is_listed_quote"] = lurl, lquote
    # 行业地位 / 细分资质 / 成长性
    nonent = rec["non_enterprise"] == "1"
    hits, sl, sl_url, sl_conf = _rule_rank(idx, name, nonent)
    if nonent:
        rank = M.derive_rank_fields(True, [])
    else:
        rank = M.derive_rank_fields(False, hits)
    for k, v in rank.items():
        rec[k] = v
    rec["segment_leader"] = sl
    rec["segment_leader_url"] = sl_url
    rec["segment_leader_conf"] = sl_conf
    rec.update(_rule_growth(idx, nonent, name))
    rec["clues"] = _rule_clues(idx)
    # 行业码：人工 > 模型（此路径无）> 规则
    code, conf, why = _assign_ind_code(
        name, rec["industry"], rec["segment"], rec["biz_scope"], "", classify_fn, override)
    rec["ind_code"], rec["ind_conf"], rec["ind_why"] = code, conf, why
    rec["notes"] = "规则抽取（并行全指标，未用大模型）"
    return rec


def _coerce_json(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
        i, j = text.find("{"), text.rfind("}")
        if i >= 0 and j > i:
            return json.loads(text[i:j + 1])
    raise ValueError("模型输出不是 JSON 对象")


def _brand_in(name, blob):
    for b in ([portal.short_name(name)] + portal.brand_names(name)):
        if b and len(b) >= 2 and b in blob:
            return True
    return False


def _valid_jobs(title, page):
    return M.quote_in_text(title, page.get("text") or "")


def normalize_model_record(name, raw, pack, rule=None, today=None, classify_fn=None,
                           override=None):
    """把模型 JSON 落到统一口径：逐字证据定位 URL、证据对不上就降级、补齐一致性。"""
    classify_fn = classify_fn or ind_code.classify
    raw = raw if isinstance(raw, dict) else {}
    rule = rule or rule_record(name, pack, today, classify_fn, override)
    rec = _base_fields(name)
    idx = PageIndex((pack or {}).get("pages"))
    if not idx.pages:
        return rule
    rec["date"] = today or time.strftime("%Y-%m-%d")
    rec["searched_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    rec["mode"] = "model"

    # 单位类型 / 非企业主体
    unit = M.as_text(raw.get("unit_type"))
    if "有限公司" in name or "股份公司" in name:
        unit = "企业"
    if unit not in M.UNIT_TYPES:
        unit = rule.get("unit_type") or guess_unit_type(name)
    rec["unit_type"] = unit
    nonent = unit in M.NON_ENTERPRISE_UNIT_TYPES
    rec["non_enterprise"] = "1" if nonent else "0"

    # 城市 / 省份
    city = _norm_city(raw.get("city"))
    city_url, city_quote = _ev_quote(raw, "city", idx)
    if M.is_unknown(city) or len(city) > 12:
        city = rule.get("city") if not M.is_unknown(rule.get("city")) else UNKNOWN
        city_url = rule.get("city_url") or ""
    else:
        if not (city_url and (city in city_quote or city + "市" in city_quote)):
            w = idx.find_window(re.escape(city) + "市?")
            city_url = w[0] if w and city in w[1] else ""
        if not city_url:
            city = rule.get("city") if not M.is_unknown(rule.get("city")) else UNKNOWN
            city_url = rule.get("city_url") or ""
    rec["city"] = city
    rec["city_url"] = city_url if not M.is_unknown(city) else ""
    province = M.as_text(raw.get("province"))
    purl, pquote = _ev_quote(raw, "province", idx)
    if not M.is_unknown(province) and purl and province in pquote:
        rec["province"] = province
    elif not M.is_unknown(city):
        rec["province"] = _province_of(city)
    else:
        rec["province"] = rule.get("province") or UNKNOWN

    # 枚举基础字段（逐字证据 + 规则兜底）
    for key, allowed, ev_keys in (
            ("nature", M.NATURES, NATURE_EV_KEYS),
            ("industry", M.INDUSTRIES, INDUSTRY_EV_KEYS)):
        val, url, quote = _ev_for_enum(raw, key, idx, allowed, ev_keys)
        if M.is_unknown(val):
            rv = rule.get(key)
            if not M.is_unknown(rv) and rv in allowed:
                val, url = rv, (rule.get(key + "_url") or "")
        rec[key] = val
        rec[key + "_url"] = url if not M.is_unknown(val) else ""
    scale, surl, squote = _ev_for_enum(raw, "scale_tier", idx, M.SCALES, None)
    # 规模只按原文明示员工人数映射；不采信模型自填档位，不用榜单/集团人数
    mapped_scale = _scale_from_employee_quote(squote) if not M.is_unknown(scale) else None
    if mapped_scale:
        scale = mapped_scale
    else:
        scale, surl = UNKNOWN, ""
    if M.is_unknown(scale):
        rs = rule.get("scale_tier")
        if not M.is_unknown(rs) and rs in M.SCALES:
            scale = rs
            surl = rule.get("scale_tier_url") or ""
    rec["scale_tier"] = scale
    rec["scale_tier_url"] = surl if not M.is_unknown(scale) else ""

    # 是否上市：由原句推导并区分未上市/拟上市/集团上市，不直接用模型布尔
    lurl, lquote = _ev_quote(raw, "is_listed", idx)
    derived_listed, derived_status = _listing_from_quote(lquote, name) if lurl else (None, UNKNOWN)
    if derived_status != UNKNOWN:
        rec["is_listed"], rec["listing_status"] = derived_listed, derived_status
        rec["is_listed_url"], rec["is_listed_quote"] = lurl, lquote
    else:
        rec["is_listed"] = rule.get("is_listed")
        rec["listing_status"] = rule.get("listing_status") or UNKNOWN
        rec["is_listed_url"] = rule.get("is_listed_url") or ""
        rec["is_listed_quote"] = rule.get("is_listed_quote") or ""

    # 工作城市：规则抽取保留全量顺序与逐城来源；模型仅作无规则命中时的补充
    rule_wc = list(rule.get("work_cities") or [])
    if rule_wc:
        wc = list(rule_wc)
        wc_url = rule.get("work_cities_url") or ""
        rec["work_cities_detail"] = list(rule.get("work_cities_detail") or [])
    else:
        wc = [_norm_city(x) for x in M.as_list(raw.get("work_cities")) if _norm_city(x)]
        wc_url, wc_quote = _ev_quote(raw, "work_cities", idx,
                                     fallback_pat=r"工作地点|工作城市|工作地|地点")
        if wc and wc_url:
            in_quote = [c for c in wc if c in wc_quote or c + "市" in wc_quote]
            ordered = [c for c in city_tokens(wc_quote) if c in in_quote]
            wc = ordered + [c for c in in_quote if c not in ordered]
            rec["work_cities_detail"] = [
                {"city": c, "source_url": wc_url, "quote": M.normalize_text(wc_quote)}
                for c in wc]
        else:
            wc = []
            rec["work_cities_detail"] = []
    if not wc and rule.get("work_cities"):
        wc = list(rule.get("work_cities") or [])
        wc_url = rule.get("work_cities_url") or ""
        rec["work_cities_detail"] = list(rule.get("work_cities_detail") or [])
    rec["work_cities"] = _uniq(wc)
    rec["work_cities_url"] = wc_url if rec["work_cities"] else ""

    # 主营 biz_scope
    biz = M.as_text(raw.get("biz_scope"))
    biz_url, biz_quote = _ev_quote(raw, "biz_scope", idx)
    if M.is_unknown(biz) or not biz_url:
        biz = rule.get("biz_scope") if not M.is_unknown(rule.get("biz_scope")) else UNKNOWN
        loc = idx.locate(rule.get("bizEvidence")) if not M.is_unknown(rule.get("bizEvidence")) else None
        biz_url = loc[0] if loc else ""
        biz_quote = rule.get("bizEvidence") if loc else ""
    if M.is_unknown(biz) or not biz_url:
        biz, biz_quote, biz_url = UNKNOWN, UNKNOWN, ""
    rec["biz_scope"] = biz
    rec["bizEvidence"] = biz_quote or UNKNOWN
    if biz_url:
        rec["industry_url"] = rec.get("industry_url") or biz_url

    # 岗位：先定岗位原文段，再核薪资/人数/地点/阶段，跨岗位一律未知
    jobs = []
    raw_jobs = raw.get("jobs") if isinstance(raw.get("jobs"), list) else []
    raw_js = enrich.pick(raw.get("jobSource"), enrich.JOB_SOURCE)
    model_titles = [M.as_text(j.get("title")) for j in raw_jobs
                    if isinstance(j, dict) and M.as_text(j.get("title"))]
    if raw_jobs and raw_js != UNKNOWN:
        for j in raw_jobs:
            if not isinstance(j, dict):
                continue
            title = M.as_text(j.get("title"))
            if not title or title == UNKNOWN:
                continue
            page = idx.page_of(title)
            if not page:
                continue
            page_text = page["text"]
            titles = _all_job_titles(page_text, model_titles)
            scope = _job_scope(page_text, title, titles) or ""
            place = M.as_text(j.get("place")) or "未知"
            if place != "未知":
                toks = city_tokens(place)
                if not (M.quote_in_text(place, scope)
                        or M.quote_in_text(place, page_text)
                        or (toks and all(M.quote_in_text(t, page_text) for t in toks))):
                    place = "未知"
            ev_stage = _stage_evidence(page_text, title, scope)
            model_stage = M.as_text(j.get("stage")) or "未知"
            if model_stage not in ("实习", "校招", "社招", "未知"):
                model_stage = "未知"
            stage = ev_stage if ev_stage != "未知" else "未知"
            if model_stage != "未知" and ev_stage != "未知":
                stage = model_stage if model_stage == ev_stage else ev_stage
            headcount_raw = j.get("headcount")
            headcount = "未知"
            if isinstance(headcount_raw, int) and not isinstance(headcount_raw, bool) \
                    and _number_in_scope(headcount_raw, scope):
                headcount = headcount_raw
            item = {
                "title": title,
                "requirements": enrich.compose_requirements(dict(j, stage=stage)),
                "headcount": headcount,
                "urgency": enrich.pick(j.get("urgency"), enrich.URGENCY),
                "group": M.as_text(j.get("group")) or "未知",
                "salary": UNKNOWN,
                "source_url": page["url"],
                "stage": stage,
                "place": place,
            }
            sal = M.as_text(j.get("salary"))
            if not M.is_unknown(sal) and M.quote_in_text(sal, scope):
                item["salary"] = sal
                item["salary_source"] = "招聘公告原文"
                item["salary_source_url"] = page["url"]
            jobs.append(item)
            places = city_tokens(place) if place != "未知" else []
            if places and not rec["work_cities"]:
                rec["work_cities"] = _uniq(places)
                rec["work_cities_url"] = page["url"]
                rec["work_cities_detail"] = [
                    {"city": c, "source_url": page["url"], "quote": place} for c in places]
        jurl, jquote = _ev_quote(raw, "jobSource", idx)
        if not jurl:
            w = idx.find_window(re.escape(jobs[0]["title"])) if jobs else None
            if not w:
                w = idx.find_window(r"校园招聘|招聘|岗位")
            if w:
                jurl, jquote = w
        if jobs and jurl:
            rec["jobs"] = jobs
            rec["jobSource"] = _stage_to_source([j.get("stage") for j in jobs])
            rec["jobEvidence"] = jquote
            rec["source"] = jurl
    if not rec["jobs"]:
        rjobs = rule.get("jobs") or []
        if rjobs and rule.get("jobSource") != UNKNOWN:
            rec["jobs"] = rjobs
            rec["jobSource"] = rule.get("jobSource")
            rec["jobEvidence"] = rule.get("jobEvidence")
            rec["source"] = rule.get("source")
        else:
            rec["jobs"], rec["jobSource"], rec["jobEvidence"] = [], UNKNOWN, UNKNOWN
            rec["source"] = idx.pages[0]["url"]
    if not rec["work_cities"] and rule.get("work_cities"):
        rec["work_cities"] = list(rule.get("work_cities") or [])
        rec["work_cities_url"] = rule.get("work_cities_url") or ""
        rec["work_cities_detail"] = list(rule.get("work_cities_detail") or [])

    # 行业地位：按原句语境核主体归属；客户/集团榜单不得算本主体
    if nonent:
        rank = M.derive_rank_fields(True, [])
    else:
        rank_obj = raw.get("rank") if isinstance(raw.get("rank"), dict) else {}
        hits = []
        branch = any(k in name for k in BRANCH_MARKS)
        brands = [b for b in ([name, portal.short_name(name)] + portal.brand_names(name))
                  if b and len(b) >= 2 and b not in ("公司", "集团", "有限")]
        for h in rank_obj.get("hits") or []:
            if not isinstance(h, dict):
                continue
            loc = idx.locate(h.get("quote") or h.get("evidence"))
            if not loc:
                continue
            list_name = M.as_text(h.get("list"))
            if not list_name:
                continue
            quote, url, page = loc[1], loc[0], loc[2]
            page_norm = M.normalize_text(page.get("text") or "")
            q_norm = M.normalize_text(quote)
            pos = page_norm.find(q_norm) if q_norm else -1
            if pos >= 0:
                clause = _clause_around(page_norm, pos, pos + len(q_norm))[0]
                sentence = _sentence_around(page_norm, pos, pos + len(q_norm))[0]
            else:
                clause, sentence = quote, quote
            if _customer_context(clause) or _customer_context(quote):
                continue
            subject_blob = " ".join([clause, sentence, page.get("title") or ""])
            if brands and not any(b in subject_blob for b in brands) \
                    and not re.search(r"公司|本企业|我司|本主体", clause):
                continue
            rank_terms = [k for k in ("500强", "百强", "十强", "100强", "200强", "50强")
                          if k in list_name]
            if rank_terms and not any(k in quote for k in rank_terms):
                continue
            if not rank_terms and not any(k in quote for k in ("排名", "位列", "第")):
                continue
            if "世界500强" in list_name or "全球500强" in list_name:
                tier = "global_leader"
            elif any(k in list_name for k in ("中国500强", "中国企业500强", "民营企业500强",
                                               "财富中国500强", "制造业500强")):
                tier = "china500"
            elif any(k in list_name for k in ("百强", "十强", "100强", "200强", "50强")):
                tier = "province100" if any(k in list_name for k in ("省", "市", "行业", "民营")) else "niche"
            else:
                tier = "niche"
            dim = "scale" if any(k in list_name for k in ("500强", "百强", "200强", "十强")) else "industry"
            year_m = re.search(r"20\d{2}", sentence)
            rank_m = (re.search(r"(?:第|排名第?|位列第?)\s*(\d{1,4})", sentence)
                      or re.search(r"(\d{1,4})\s*(?:名|位)", sentence))
            scope = "集团·非本主体" if (branch or _group_context(name, clause)) else "本主体"
            conf = M.as_text(h.get("confidence"))
            if conf not in M.RANK_CONFS:
                conf = "medium"
            hits.append({"list": list_name,
                         "year": year_m.group(0) if year_m else M.as_text(h.get("year")),
                         "rank": rank_m.group(1) if rank_m else M.as_text(h.get("rank")),
                         "rank_dim": dim, "rank_tier": tier, "source_url": url,
                         "confidence": conf, "group_scope": scope, "quote": quote})
        hits = M.clean_rank_hits(hits)
        if not hits:
            hits = list(rule.get("rank_hits") or [])
        rank = M.derive_rank_fields(False, hits)
    for k, v in rank.items():
        rec[k] = v

    # 细分主营 / 资质
    seg = M.as_text(raw.get("segment"))
    seg_url, seg_quote = _ev_quote(raw, "segment", idx)
    if M.is_unknown(seg) or not seg_url:
        seg = rule.get("segment") if not M.is_unknown(rule.get("segment")) else biz
        seg_quote = (rule.get("bizEvidence") if seg == rule.get("segment")
                     else (biz_quote or rec.get("bizEvidence") or ""))
        seg_url = rule.get("segment_source_url") or ""
        if not seg_url and not M.is_unknown(seg) and seg == biz:
            seg_url, seg_quote = biz_url, biz_quote
        if not seg_url and not M.is_unknown(seg):
            loc = idx.locate(seg) or idx.locate(seg_quote)
            if loc:
                seg_url, seg_quote = loc[0], loc[1]
    rec["segment"] = seg if not M.is_unknown(seg) else UNKNOWN
    rec["segment_source_url"] = seg_url if not M.is_unknown(rec["segment"]) else ""

    if nonent:
        rec["segment_leader"], rec["segment_leader_url"], rec["segment_leader_conf"] = "unknown", "", ""
    else:
        sl = M.as_text(raw.get("segment_leader"))
        if sl not in M.SEGMENT_LEADERS:
            sl = ""
        accepted = None
        if sl in ("third_party_top", "self_claim"):
            qurl, qquote = _ev_quote(raw, "segment_leader", idx)
            if qurl:
                page = idx.page_of(qquote) or idx.page_of(qurl)
                page_norm = M.normalize_text((page or {}).get("text") or "")
                q_norm = M.normalize_text(qquote)
                pos = page_norm.find(q_norm) if q_norm else -1
                clause = (_clause_around(page_norm, pos, pos + len(q_norm))[0]
                          if pos >= 0 else qquote)
                if _self_attributable(name, clause) and _self_attributable(name, qquote):
                    if ((sl == "third_party_top" and QUAL_RE.search(qquote))
                            or (sl == "self_claim" and (SELF_CLAIM_RE.search(qquote)
                                                        or QUAL_RE.search(qquote)))):
                        accepted = (sl, qurl, "medium" if sl == "third_party_top" else "low")
        if not accepted and sl == "none" and rule.get("segment_leader") in ("third_party_top", "self_claim"):
            rv = rule.get("segment_leader")
            ra = M.as_text(rule.get("segment_leader_url"))
            rw = idx.locate(rule.get("segment_leader_evidence")) if rule.get("segment_leader_evidence") else None
            if not ra and rw:
                ra = rw[0]
            if ra:
                accepted = (rv, ra, rule.get("segment_leader_conf") or "medium")
        if not accepted:
            rv = rule.get("segment_leader")
            if rv in ("third_party_top", "self_claim", "none"):
                accepted = (rv, M.as_text(rule.get("segment_leader_url")),
                            M.as_text(rule.get("segment_leader_conf")) or
                            ("medium" if rv == "none" else "low"))
            else:
                accepted = ("none", "", "medium")
        rec["segment_leader"], rec["segment_leader_url"], rec["segment_leader_conf"] = accepted

    # 成长性
    if nonent:
        rec["growth_tier"], rec["growth_note"] = "none", "非企业主体，不适用成长性评价"
        rec["growth_hits"], rec["growth_evidence_url"] = [], ""
    else:
        ghits = []
        for h in raw.get("growth_hits") or []:
            if not isinstance(h, dict):
                continue
            loc = idx.locate(h.get("quote") or h.get("evidence"))
            if not loc:
                continue
            quote, url, page = loc[1], loc[0], loc[2]
            page_norm = M.normalize_text(page.get("text") or "")
            q_norm = M.normalize_text(quote)
            pos = page_norm.find(q_norm) if q_norm else -1
            clause = (_clause_around(page_norm, pos, pos + len(q_norm))[0]
                      if pos >= 0 else quote)
            sentence = (_sentence_around(page_norm, pos, pos + len(q_norm))[0]
                        if pos >= 0 else quote)
            if not _self_attributable(name, clause) or not _self_attributable(name, quote):
                continue
            val = M.as_text(h.get("value"))
            norm_quote = re.sub(r"\s+", "", quote)
            if M.is_unknown(val) or not val or re.sub(r"\s+", "", val) not in norm_quote:
                m = GROWTH_RATE_RE.search(sentence) or GROWTH_RATE_RE.search(quote)
                val = ((m.group(1) or "").strip() if m else "") or ""
            if not val:
                continue
            strong = bool(GROWTH_STRONG_RE.search(sentence) or GROWTH_RATE_RE.search(sentence))
            if not strong:
                continue
            year_m = re.search(r"20\d{2}", sentence)
            metric = "营业收入/业绩增速"
            if re.search(r"复合增长", sentence):
                metric = "复合增长率"
            elif "净利润" in sentence or "净利" in sentence:
                metric = "净利润增速"
            ghits.append({"report": "公开页面成长性证据",
                          "year": year_m.group(0) if year_m else "",
                          "metric": metric, "value": val,
                          "rank": "", "source_url": url,
                          "confidence": "medium", "cls": "B",
                          "quote": quote})
        gurl, gquote = _ev_quote(raw, "growth_tier", idx)
        if gurl:
            page = idx.page_of(gquote) or idx.page_of(gurl)
            page_norm = M.normalize_text((page or {}).get("text") or "")
            q_norm = M.normalize_text(gquote)
            pos = page_norm.find(q_norm) if q_norm else -1
            clause = (_clause_around(page_norm, pos, pos + len(q_norm))[0]
                      if pos >= 0 else gquote)
            if not _self_attributable(name, clause) or not _self_attributable(name, gquote):
                gurl, gquote = "", ""
        gt = M.as_text(raw.get("growth_tier"))
        note = M.as_text(raw.get("growth_note"))
        if gt not in M.GROWTH_TIERS:
            gt = "unknown"
        if not gurl and ghits:
            gurl = ghits[0]["source_url"]
        if gurl or ghits:
            strong_text = " ".join([gquote or ""] + [h["quote"] for h in ghits])
            strong = bool(GROWTH_STRONG_RE.search(strong_text))
            if gt == "rising_star" and not strong:
                gt = "note_only"
            elif gt not in ("rising_star", "note_only"):
                gt = "rising_star" if strong else "note_only"
            if not note or not strong and gt == "note_only":
                note = "公开页面成长性证据：" + (gquote or ghits[0]["quote"])[:160]
            rec["growth_tier"], rec["growth_note"] = gt, note
            rec["growth_hits"], rec["growth_evidence_url"] = ghits, gurl
        else:
            rgt = rule.get("growth_tier")
            if rgt in ("rising_star", "note_only") and rule.get("growth_evidence_url"):
                for k in ("growth_tier", "growth_note", "growth_hits", "growth_evidence_url"):
                    rec[k] = rule.get(k)
            else:
                rec["growth_tier"] = "none"
                rec["growth_note"] = note or "抓取页面未见明确成长性证据"
                rec["growth_hits"], rec["growth_evidence_url"] = [], ""

    # 线索：值必须被所引原句支持；引文对不上/张冠李戴直接丢弃
    clues, seen = [], set()
    for c in raw.get("clues") or []:
        if not isinstance(c, dict):
            continue
        field = M.as_text(c.get("field"))
        value = M.as_text(c.get("value"))
        loc = idx.locate(c.get("quote") or c.get("claim") or c.get("evidence"))
        if field not in CLUE_FIELDS or not value or not loc:
            continue
        if not M.value_supported_by_quote(value, loc[1]):
            continue
        key = (field, value[:60], loc[0])
        if key in seen:
            continue
        seen.add(key)
        clues.append({"field": field, "value": value, "claim": loc[1],
                      "source_url": loc[0], "source_type": _source_type(loc[0]),
                      "confidence": "medium"})
    model_clue_fields = {c["field"] for c in clues}
    for c in rule.get("clues") or []:
        if c["field"] in model_clue_fields:
            continue
        key = (c["field"], c["value"][:60], c["source_url"])
        if key not in seen:
            seen.add(key)
            clues.append(c)
        if len(clues) >= 20:
            break
    rec["clues"] = clues[:20]

    # 行业码
    code, conf, why = _assign_ind_code(
        name, rec["industry"], rec["segment"], rec["biz_scope"],
        raw.get("ind_code"), classify_fn, override)
    if code == "unknown" and not M.is_unknown(rule.get("ind_code")) and rule.get("ind_code") != "unknown":
        code, conf, why = rule["ind_code"], rule.get("ind_conf") or "low", rule.get("ind_why") or ""
    rec["ind_code"], rec["ind_conf"], rec["ind_why"] = code, conf, why
    rec["notes"] = "并行全指标采集 · 大模型抽取"
    return rec


class CompanySearchRunner:
    def __init__(self, out_dir, names, deps=None, workers=6, query_workers=4,
                 fetch_workers=12, render_workers=2, llm_workers=4, max_candidates=12,
                 per_query=2, max_pages=12, use_model=True, resume=True,
                 model_cfg=None, override=None, offline=False, event=None,
                 gap_search=True, gap_queries_max=7):
        self.out_dir = os.path.abspath(out_dir)
        self.names = _uniq(names)
        self.offline = bool(offline)
        self.event = str(event or "")
        self._run_records = {}
        self._run_coverage = {}
        self._manifest = {}
        self._pack_hashes = {}
        self._seen_query_uids = set()
        deps = deps or {}
        self.search_fn = deps.get("search") or default_search
        self.fetch_fn = deps.get("fetch") or default_fetch_text
        self.render_fn = deps.get("render") or default_render_text
        self.llm_fn = deps.get("llm") or default_llm
        self.classify_fn = deps.get("classify") or ind_code.classify
        self.override = override if override is not None else deps.get("override", {})
        self.workers = max(1, int(workers))
        self.query_workers = max(1, int(query_workers))
        self.fetch_workers = max(1, int(fetch_workers))
        self.render_workers = max(1, int(render_workers))
        self.llm_workers = max(1, int(llm_workers))
        self._search_sem = threading.Semaphore(self.query_workers)
        self.max_candidates = max(1, int(max_candidates))
        self.per_query = max(1, int(per_query))
        self.max_pages = max(1, int(max_pages))
        self.use_model = bool(use_model)
        self.resume = bool(resume)
        self.gap_search = bool(gap_search)
        self.gap_queries_max = max(0, int(gap_queries_max))
        self.model_cfg = dict(model_cfg or {})
        self._memo_lock = threading.Lock()
        self._page_futures = {}
        self._state_lock = threading.Lock()
        self._state = {"receipts": {}}
        self._llm_sem = threading.Semaphore(self.llm_workers)
        self._stats_lock = threading.Lock()
        self._stats = {"queries_unique": 0, "queries_cached": 0, "query_errors": 0,
                       "pages_cached": 0, "pages_fetched": 0, "model_calls": 0,
                       "model_failures": 0, "queries_failed_by_type": {},
                       "gap_queries": 0}
        self._fetch_pool = None
        self._render_pool = None
        self._started_at = ""

    # ── 路径 ────────────────────────────────────────────────────────────
    def _dir(self, *parts):
        p = os.path.join(self.out_dir, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    def _raw_pack_path(self, name):
        return os.path.join(self._dir("raw_packs"), _safe_name(name) + ".json")

    def _record_path(self, name):
        return os.path.join(self._dir("records"), _safe_name(name) + ".json")

    def _query_cache_path(self, item):
        return os.path.join(self._dir("cache", "queries"),
                            _query_key(item["q"], item["keys"]) + ".json")

    def _page_cache_path(self, url, mode):
        return os.path.join(self._dir("cache", "pages"),
                            _sha1(mode + "\x00" + url) + ".json")

    def _state_path(self):
        return os.path.join(self.out_dir, "state.json")

    def _bump(self, key, n=1):
        with self._stats_lock:
            self._stats[key] = self._stats.get(key, 0) + n

    # ── 路径隔离 / 批次清单 ──────────────────────────────────────────────
    @staticmethod
    def _norm_path(p):
        return os.path.normcase(os.path.realpath(os.path.abspath(p)))

    def _validate_out_dir(self, out_dir):
        real = self._norm_path(out_dir)
        if os.path.isfile(real):
            raise ValueError("out_dir 不能是已有文件：%s" % out_dir)
        protected = []
        for attr in ("DATA", "LIVE_DB", "ENRICH_DB", "V42_DB", "CODEBOOK_DB", "RUNTIME_DB"):
            val = getattr(repository, attr, "")
            if val:
                protected.append(self._norm_path(val))
        for p in protected:
            if real == p or p.startswith(real + os.sep) or real.startswith(p + os.sep):
                raise ValueError("out_dir 不能是数据目录/数据库或其上下游：%s" % out_dir)
        return os.path.realpath(os.path.abspath(out_dir))

    def _manifest_path(self):
        return os.path.join(self.out_dir, "manifest.json")

    @staticmethod
    def _file_sha1(path):
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _record_reusable(rec, name):
        return (isinstance(rec, dict) and rec.get("name") == name
                and rec.get("status") in ("ok", "incomplete", "invalid", "no_pages")
                and isinstance(rec.get("validation_errors"), list))

    @staticmethod
    def _pack_valid(pack, name):
        return (isinstance(pack, dict) and pack.get("name") == name
                and isinstance(pack.get("pages"), list))

    def _save_manifest(self):
        self._manifest["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _write_json(self._manifest_path(), self._manifest)

    # ── 搜索 / 抓取缓存与并发 ──────────────────────────────────────────
    @staticmethod
    def _classify_query_error(exc):
        s = str(exc).lower()
        if isinstance(exc, (TimeoutError,)) or "timeout" in s or "timed out" in s:
            return "timeout"
        if "429" in s or "rate limit" in s or "限流" in s:
            return "rate_limited"
        if "refused" in s or "拒绝" in s or "blocked" in s:
            return "refused"
        if "json" in s or "parse" in s or "解析" in s:
            return "parse_failed"
        if "no result" in s or "empty" in s or "无结果" in s:
            return "no_results"
        return "error"

    def _run_query(self, item):
        path = self._query_cache_path(item)
        if self.resume:
            cached = _read_json(path)
            if isinstance(cached, dict) and isinstance(cached.get("results"), list):
                self._bump("queries_cached")
                return {"results": cached["results"], "cached": True, "error": "",
                        "failure_type": "", "duration_ms": 0}
        t0 = time.time()
        try:
            with self._search_sem:
                results = _clean_results(self.search_fn(item["q"], list(item["keys"])))
        except Exception as exc:
            self._bump("query_errors")
            return {"results": [], "cached": False,
                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:180]),
                    "failure_type": self._classify_query_error(exc),
                    "duration_ms": int((time.time() - t0) * 1000)}
        duration_ms = int((time.time() - t0) * 1000)
        _write_json(path, {"q": item["q"], "keys": item["keys"],
                           "ts": time.time(), "results": results,
                           "duration_ms": duration_ms})
        return {"results": results, "cached": False, "error": "",
                "failure_type": "" if results else "no_results",
                "duration_ms": duration_ms}

    def _fetch_and_cache(self, url, mode, fn, path):
        if not M.is_http_url(url):
            return {"text": "", "cached": False, "error": "invalid_url",
                    "failure_type": "invalid_url"}
        try:
            text = fn(url)
            if text is None:
                text = ""
            if not isinstance(text, str):
                text = str(text)
            _write_json(path, {"url": url, "mode": mode, "ts": time.time(),
                               "text": text[:CACHE_TEXT_LIMIT],
                               "orig_len": len(text),
                               "truncated": len(text) > CACHE_TEXT_LIMIT,
                               "sha1": _sha1(text)})
            self._bump("pages_fetched")
            return {"text": text, "cached": False, "error": ""}
        except Exception as exc:
            s = str(exc).lower()
            if "timeout" in s or "timed out" in s:
                ftype = "timeout"
            elif "429" in s or "rate limit" in s:
                ftype = "rate_limited"
            elif "refused" in s or "blocked" in s:
                ftype = "refused"
            else:
                ftype = "error"
            return {"text": "", "cached": False,
                    "error": "%s: %s" % (type(exc).__name__, str(exc)[:160]),
                    "failure_type": ftype}

    def _page_future(self, url, mode):
        key = (mode, url)
        with self._memo_lock:
            fut = self._page_futures.get(key)
            if fut is not None:
                return fut
            path = self._page_cache_path(url, mode)
            if self.resume:
                cached = _read_json(path)
                if isinstance(cached, dict) and "text" in cached and cached.get("url") == url:
                    fut = Future()
                    fut.set_result({"text": cached.get("text") or "",
                                    "cached": True, "error": ""})
                    self._page_futures[key] = fut
                    self._bump("pages_cached")
                    return fut
            pool = self._fetch_pool if mode == "http" else self._render_pool
            fn = self.fetch_fn if mode == "http" else self.render_fn
            if fn is None or pool is None:
                fut = Future()
                fut.set_result({"text": "", "cached": False, "error": "no fetcher"})
                self._page_futures[key] = fut
                return fut
            fut = pool.submit(self._fetch_and_cache, url, mode, fn, path)
            self._page_futures[key] = fut
            return fut

    # ── 证据包 ──────────────────────────────────────────────────────────
    @staticmethod
    def _candidate_groups(c):
        kinds = list(c.get("kinds") or ([c.get("kind")] if c.get("kind") else []))
        groups = _uniq([_candidate_group(k) for k in kinds])
        return kinds, groups

    @staticmethod
    def _ensure_group(group_summary, g):
        return group_summary.setdefault(
            g, {"candidates": 0, "pages": 0, "rejected": {}, "notes": [], "queries": 0})

    def _record_plan_groups(self, group_summary, plan_items):
        for item in plan_items:
            g = _candidate_group(item.get("kind", ""))
            self._ensure_group(group_summary, g)["queries"] += 1

    @staticmethod
    def _query_record(item, round_no=1):
        return {"kind": item.get("kind", ""), "q": item.get("q", ""),
                "keys": list(item.get("keys") or []),
                "results": item.get("results") or [],
                "cached": bool(item.get("cached")),
                "error": item.get("error") or "",
                "failure_type": item.get("failure_type") or "",
                "duration_ms": item.get("duration_ms") or 0,
                "round": int(item.get("round") or round_no),
                "gap_metric": item.get("gap_metric") or ""}

    def _fetch_candidate_pages(self, candidates, strong, variants, cap, group_summary):
        if not candidates:
            return [], []
        for c in candidates:
            _kinds, groups = self._candidate_groups(c)
            for g in groups:
                self._ensure_group(group_summary, g)["candidates"] += 1
        if cap <= 0:
            rejected = []
            for c in candidates:
                kinds, groups = self._candidate_groups(c)
                rejected.append({"url": c["url"], "reason": "over_page_cap",
                                 "kind": c.get("kind", ""), "kinds": kinds})
                for g in groups:
                    rs = self._ensure_group(group_summary, g)["rejected"]
                    rs["over_page_cap"] = rs.get("over_page_cap", 0) + 1
            return [], rejected
        http_futs = [self._page_future(c["url"], "http") for c in candidates]
        http_results = [f.result() for f in http_futs]
        texts = [r.get("text") or "" for r in http_results]
        render_idx = []
        for i, c in enumerate(candidates):
            url = c["url"]
            job_score = sum(1 for k in portal.JOB_ACCEPT if k in texts[i])
            url_hint = (any(k in url.lower() for k in
                            ("job", "career", "zhaopin", "recruit", "hr", "campus",
                             "join", "zhiye")) or portal.is_agg(url))
            if url_hint and (len(texts[i]) < 300 or job_score < 2) and len(render_idx) < JS_TRIES:
                render_idx.append(i)
        render_futs = {i: self._page_future(candidates[i]["url"], "js") for i in render_idx}
        render_results = {i: f.result() for i, f in render_futs.items()}

        pages, rejected = [], []
        for i, c in enumerate(candidates):
            kinds, groups = self._candidate_groups(c)
            text = texts[i]
            method = "http"
            err = http_results[i].get("error") or ""
            if i in render_results:
                jt = render_results[i].get("text") or ""
                if len(jt) > len(text):
                    text = jt
                    method = "js"
            reason = ""
            if len(text) < MIN_PAGE_CHARS:
                reason = "too_short"
                rejected.append({"url": c["url"], "reason": reason,
                                 "kind": c.get("kind", ""), "kinds": kinds,
                                 "error": err or (http_results[i].get("error") or "")})
            elif not portal.page_matches(text, c["title"], c["url"], strong, variants):
                reason = "page_mismatch"
                rejected.append({"url": c["url"], "reason": reason,
                                 "kind": c.get("kind", ""), "kinds": kinds})
            elif len(pages) >= cap:
                reason = "over_page_cap"
                rejected.append({"url": c["url"], "reason": reason,
                                 "kind": c.get("kind", ""), "kinds": kinds})
            else:
                pages.append({"url": c["url"], "title": c["title"], "kind": c.get("kind", ""),
                              "kinds": kinds, "engine": c.get("engine", ""),
                              "fetch": method, "text": text[:RAW_PAGE_TEXT_LIMIT],
                              "text_len": len(text)})
                for g in groups:
                    self._ensure_group(group_summary, g)["pages"] += 1
            if reason:
                for g in groups:
                    rs = self._ensure_group(group_summary, g)["rejected"]
                    rs[reason] = rs.get(reason, 0) + 1
        return pages, rejected

    def _run_gap_queries(self, name, gaps, seen_queries):
        items = build_gap_query_plan(name, gaps, seen_queries, self.gap_queries_max)
        out = []
        for item in items:
            item["uid"] = _query_key(item["q"], item["keys"])
            with self._stats_lock:
                if item["uid"] not in self._seen_query_uids:
                    self._seen_query_uids.add(item["uid"])
                    self._stats["queries_unique"] = self._stats.get("queries_unique", 0) + 1
                self._stats["gap_queries"] = self._stats.get("gap_queries", 0) + 1
            res = self._run_query(item)
            item.update(res)
            ft = res.get("failure_type") or ""
            if ft:
                with self._stats_lock:
                    d = self._stats.setdefault("queries_failed_by_type", {})
                    d[ft] = d.get(ft, 0) + 1
            out.append(item)
        return out

    def _collect_pack(self, name, plan_items):
        strong = []
        for v in (name, portal.short_name(name)):
            v = re.sub(r"\s+", "", v or "")
            if len(v) >= 4 and v not in strong:
                strong.append(v)
        variants = portal.brand_names(name)
        group_summary = {}
        self._record_plan_groups(group_summary, plan_items)
        candidates = candidates_from_plan(plan_items, per_query=self.per_query,
                                          max_candidates=self.max_candidates)
        pages, rejected = self._fetch_candidate_pages(
            candidates, strong, variants, self.max_pages, group_summary)
        queries = [self._query_record(item, 1) for item in plan_items]
        today = time.strftime("%Y-%m-%d")
        pack = {"name": name, "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "queries": queries, "candidates": candidates,
                "pages": pages, "rejected": rejected,
                "group_summary": group_summary}
        cov = None
        gap_items = []
        initial_gaps = []
        if self.gap_search and self.gap_queries_max > 0:
            rec0 = rule_record(name, pack, today, self.classify_fn, self.override)
            cov = source_coverage_from_pack(name, pack, rec0)
            initial_gaps = list(cov.get("gaps") or [])
            if initial_gaps:
                seen_q = {q["q"] for q in queries}
                gap_items = self._run_gap_queries(name, initial_gaps, seen_q)
                if gap_items:
                    self._record_plan_groups(group_summary, gap_items)
                    queries.extend(self._query_record(it, 2) for it in gap_items)
                    gap_candidates = candidates_from_plan(
                        gap_items, per_query=self.per_query,
                        max_candidates=min(self.max_candidates, 8))
                    seen_urls = {c["url"] for c in candidates}
                    gap_candidates = [c for c in gap_candidates
                                      if c["url"] not in seen_urls]
                    if gap_candidates:
                        candidates.extend(gap_candidates)
                        remaining = max(0, self.max_pages - len(pages))
                        pages2, rejected2 = self._fetch_candidate_pages(
                            gap_candidates, strong, variants, remaining, group_summary)
                        pages.extend(pages2)
                        rejected.extend(rejected2)
                    pack["generated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        for g, gs in group_summary.items():
            if gs["candidates"] == 0:
                gs["notes"].append("no_candidate")
            elif gs["pages"] == 0:
                gs["notes"].append("no_page_accepted:" + ",".join(sorted(gs["rejected"])))
        pack.update({"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "queries": queries, "candidates": candidates,
                     "pages": pages, "rejected": rejected,
                     "group_summary": group_summary})
        if gap_items:
            rec_final = rule_record(name, pack, today, self.classify_fn, self.override)
            cov = source_coverage_from_pack(name, pack, rec_final)
            cov["rounds"] = 2
            cov["gap_queries"] = [
                {"metric": it.get("gap_metric") or "",
                 "kind": it.get("kind") or "",
                 "q": it.get("q") or "",
                 "failure_type": it.get("failure_type") or ""}
                for it in gap_items]
            cov["supplemented_metrics"] = list(initial_gaps)
            for metric in initial_gaps:
                if metric in cov["metrics"]:
                    cov["metrics"][metric]["supplemented"] = True
            gap_map = {it.get("gap_metric"): it.get("q") for it in gap_items}
            for metric, q in gap_map.items():
                if metric in cov["metrics"]:
                    cov["metrics"][metric]["gap_query"] = q or ""
        elif cov is None:
            rec_final = rule_record(name, pack, today, self.classify_fn, self.override)
            cov = source_coverage_from_pack(name, pack, rec_final)
        pack["source_coverage"] = cov
        return pack

    # ── 抽取 ────────────────────────────────────────────────────────────
    def _extract_record(self, name, pack, pack_rel):
        pages = pack.get("pages") or []
        today = time.strftime("%Y-%m-%d")
        rule = rule_record(name, pack, today, self.classify_fn, self.override)
        if not pages:
            rec = rule
            rec["notes"] = "未抓到有效页面（检索到 %d 个候选，均被拒或抓取失败）" % len(
                pack.get("candidates") or [])
            res = M.validate_record(rec, raw_text="", raw_urls=set())
            rec["validation_errors"] = res["errors"]
            rec["validation_warnings"] = res["warnings"]
            rec["missing"] = res["missing"]
            rec["status"] = "no_pages"
            rec["raw_pack"] = pack_rel
            return rec
        raw, last_err = None, ""
        if self.use_model:
            prompt = build_prompt(name, build_pack_text(pack))
            for attempt in (1, 2):
                try:
                    with self._llm_sem:
                        self._bump("model_calls")
                        out = self.llm_fn(name, prompt)
                    raw = _coerce_json(out)
                    if isinstance(raw, dict):
                        break
                    raw = None
                except Exception as exc:
                    raw = None
                    last_err = "%s: %s" % (type(exc).__name__, str(exc)[:120])
                    self._bump("model_failures")
                    s = str(exc).lower()
                    retryable = ("json" in s or "parse" in s or "解析" in s
                                 or "不是 JSON" in str(exc))
                    if attempt == 1 and retryable:
                        continue
                    break
        if isinstance(raw, dict):
            rec = normalize_model_record(name, raw, pack, rule=rule, today=today,
                                         classify_fn=self.classify_fn, override=self.override)
            rec["mode"] = "model"
        else:
            rec = rule
            rec["mode"] = "rule"
            if self.use_model and last_err:
                rec["notes"] = (rec.get("notes") or "") + "；模型失败退规则：" + last_err[:80]
        rec["date"] = today
        rec["raw_pack"] = pack_rel
        raw_text = "\n".join(p["text"] for p in pages)
        raw_urls = {p["url"] for p in pages}
        res = M.validate_record(rec, raw_text=raw_text, raw_urls=raw_urls)
        rec["validation_errors"] = res["errors"]
        rec["validation_warnings"] = res["warnings"]
        rec["missing"] = res["missing"]
        rec["status"] = res["status"]
        return rec

    # ── 状态 / 单家流程 ─────────────────────────────────────────────────
    def _update_state(self, name, receipt):
        with self._state_lock:
            self._state.setdefault("receipts", {})[name] = receipt
            self._state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _write_json(self._state_path(), self._state)

    def _receipt_for(self, name, rec, pages, pack_rel, now, written=True):
        rec_path = self._record_path(name)
        return {
            "name": name, "status": rec.get("status"), "written": bool(written),
            "mode": rec.get("mode"), "jobs": len(rec.get("jobs") or []),
            "pages": pages, "missing": rec.get("missing") or [],
            "errors": len(rec.get("validation_errors") or []),
            "record": os.path.relpath(rec_path, self.out_dir),
            "raw_pack": pack_rel, "updated_at": now, "error": "",
        }

    def _process_company(self, name, plan_items, route):
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        route_mode = route[0] if route else "full"
        if route_mode == "failed":
            receipt = {"name": name, "status": "failed", "written": False,
                       "mode": "", "jobs": 0, "pages": 0, "missing": [],
                       "errors": 0, "record": "", "raw_pack": "",
                       "updated_at": now, "error": route[1]}
            self._update_state(name, receipt)
            return receipt
        try:
            pack_path = self._raw_pack_path(name)
            pack_rel = os.path.relpath(pack_path, self.out_dir)
            if route_mode == "reuse":
                rec, pack = route[1], route[2]
                with self._state_lock:
                    self._run_records[name] = rec
                    if isinstance(pack.get("source_coverage"), dict):
                        self._run_coverage[name] = pack["source_coverage"]
                receipt = self._receipt_for(name, rec, len(pack.get("pages") or []),
                                            pack_rel, now, written=True)
                self._update_state(name, receipt)
                return receipt
            if route_mode == "reextract":
                pack = route[2]
            else:
                if self.offline:
                    raise RuntimeError("离线模式缺少证据材料（offline_missing_material）")
                pack = self._collect_pack(name, plan_items or [])
                _write_json(pack_path, pack)
                try:
                    ph = self._file_sha1(pack_path)
                except OSError:
                    ph = ""
                with self._state_lock:
                    self._pack_hashes[name] = {"sha1": ph, "file": pack_rel,
                                               "pages": len(pack.get("pages") or [])}
            if isinstance(pack.get("source_coverage"), dict):
                with self._state_lock:
                    self._run_coverage[name] = pack["source_coverage"]
            rec = self._extract_record(name, pack, pack_rel)
            rec_path = self._record_path(name)
            _write_json(rec_path, rec)
            with self._state_lock:
                self._run_records[name] = rec
            receipt = self._receipt_for(name, rec, len(pack.get("pages") or []),
                                        pack_rel, now, written=True)
        except Exception as exc:
            receipt = {"name": name, "status": "failed", "written": False,
                       "mode": "", "jobs": 0, "pages": 0, "missing": [],
                       "errors": 0, "record": "", "raw_pack": "",
                       "updated_at": now,
                       "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
        self._update_state(name, receipt)
        return receipt

    # ── 主流程 / 输出 ───────────────────────────────────────────────────
    def run(self):
        self._started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.out_dir = self._validate_out_dir(self.out_dir)
        fresh = not self.resume
        if fresh and os.path.isdir(self.out_dir) and os.listdir(self.out_dir):
            raise ValueError("--fresh 拒绝覆盖非空输出目录：%s" % self.out_dir)
        if os.path.isfile(self.out_dir):
            raise ValueError("out_dir 不能是文件：%s" % self.out_dir)
        os.makedirs(self.out_dir, exist_ok=True)
        for sub in ("raw_packs", "records", "cache/queries", "cache/pages"):
            self._dir(*sub.split("/"))
        self._run_records = {}
        self._run_coverage = {}
        self._pack_hashes = {}
        self._seen_query_uids = set()
        if fresh:
            self._state = {"receipts": {}}
        else:
            self._state = _read_json(self._state_path()) or {"receipts": {}}
            if not isinstance(self._state.get("receipts"), dict):
                self._state = {"receipts": {}}

        old_manifest = None if fresh else _read_json(self._manifest_path())
        if not isinstance(old_manifest, dict):
            old_manifest = {}
        if fresh or not old_manifest:
            self._manifest = {
                "batch_id": "%s_%s" % (time.strftime("%Y%m%d_%H%M%S"),
                                       _sha1("\n".join(self.names))[:8]),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "extract_version": EXTRACT_VERSION,
                "event": self.event,
                "names": list(self.names),
                "names_sha1": _sha1("\n".join(self.names)),
                "raw_packs": {},
                "resumed_at": "",
            }
        else:
            self._manifest = dict(old_manifest)
            self._manifest["raw_packs"] = dict(old_manifest.get("raw_packs") or {})
            old_names = [n for n in (old_manifest.get("names") or []) if n]
            self._manifest["names"] = _uniq(old_names + list(self.names))
            self._manifest["resumed_at"] = self._started_at
            if self.event:
                self._manifest["event"] = self.event

        if self.offline:
            self.use_model = False

        # 逐企路由：先看已有记录/证据包，能复用就绝不再搜索
        routes, manifest_packs = {}, self._manifest.get("raw_packs") or {}
        for name in self.names:
            if not self.resume:
                routes[name] = ("full", None, None)
                continue
            rec = _read_json(self._record_path(name))
            rec_ok = self._record_reusable(rec, name)
            pack_path = self._raw_pack_path(name)
            pack = _read_json(pack_path)
            pack_ok = self._pack_valid(pack, name)
            pack_reason = "" if pack_ok else ("missing" if pack is None else "structure")
            if pack_ok:
                try:
                    actual_hash = self._file_sha1(pack_path)
                except OSError:
                    actual_hash = ""
                    pack_ok = False
                    pack_reason = "unreadable"
                mh = ((manifest_packs.get(name) or {}).get("sha1")
                      if isinstance(manifest_packs.get(name), dict) else "")
                if pack_ok and mh and actual_hash != mh:
                    pack_ok = False
                    pack_reason = "hash_mismatch"
                if pack_ok and not mh:
                    self._pack_hashes[name] = {
                        "sha1": actual_hash,
                        "file": os.path.relpath(pack_path, self.out_dir),
                        "pages": len(pack.get("pages") or [])}
            if rec_ok and pack_ok:
                routes[name] = ("reuse", rec, pack)
            elif pack_ok:
                routes[name] = ("reextract", None, pack)
            elif rec_ok:
                routes[name] = ("failed",
                                "cache_incomplete: raw_pack %s" % (pack_reason or "missing"),
                                None)
            else:
                routes[name] = ("full", None, None)
        full_names = [n for n in self.names
                      if routes[n][0] == "full" and not self.offline]
        offline_missing = [n for n in self.names
                           if routes[n][0] == "full" and self.offline]
        for name in offline_missing:
            routes[name] = ("failed", "offline_missing_material: 离线模式缺少证据包/记录", None)

        plans = {name: build_query_plan(name) for name in full_names}
        unique = {}
        for plan in plans.values():
            for item in plan:
                item["uid"] = _query_key(item["q"], item["keys"])
                unique.setdefault(item["uid"], dict(item))
        self._stats["queries_unique"] = len(unique)
        with self._stats_lock:
            self._seen_query_uids = set(unique)
        self._stats["queries_failed_by_type"] = {}
        self._stats["gap_queries"] = 0
        query_results = {}
        if unique and not self.offline:
            with ThreadPoolExecutor(max_workers=self.query_workers,
                                    thread_name_prefix="q") as qpool:
                futs = {qpool.submit(self._run_query, item): uid
                        for uid, item in unique.items()}
                for fut in as_completed(futs):
                    ui = futs[fut]
                    try:
                        query_results[ui] = fut.result()
                    except Exception as exc:
                        query_results[ui] = {
                            "results": [], "cached": False,
                            "error": "%s: %s" % (type(exc).__name__, str(exc)[:160]),
                            "failure_type": self._classify_query_error(exc),
                            "duration_ms": 0}
            for res in query_results.values():
                ft = res.get("failure_type") or ""
                if ft:
                    d = self._stats["queries_failed_by_type"]
                    d[ft] = d.get(ft, 0) + 1
            for name, plan in plans.items():
                for item in plan:
                    item.update(query_results.get(item["uid"])
                                or {"results": [], "error": "query missing",
                                    "failure_type": "error"})

        receipts = {}
        if self.offline:
            with ThreadPoolExecutor(max_workers=self.workers,
                                    thread_name_prefix="company") as cpool:
                futs = {cpool.submit(self._process_company, name,
                                     plans.get(name) or [], routes[name]): name
                        for name in self.names}
                for fut in as_completed(futs):
                    name = futs[fut]
                    try:
                        receipts[name] = fut.result()
                    except Exception as exc:
                        receipts[name] = {
                            "name": name, "status": "failed", "written": False,
                            "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
                        self._update_state(name, receipts[name])
        else:
            with ThreadPoolExecutor(max_workers=self.fetch_workers,
                                    thread_name_prefix="fetch") as fetch_pool, \
                    ThreadPoolExecutor(max_workers=self.render_workers,
                                       thread_name_prefix="render") as render_pool:
                self._fetch_pool = fetch_pool
                self._render_pool = render_pool
                with ThreadPoolExecutor(max_workers=self.workers,
                                        thread_name_prefix="company") as cpool:
                    futs = {cpool.submit(self._process_company, name,
                                         plans.get(name) or [], routes[name]): name
                            for name in self.names}
                    for fut in as_completed(futs):
                        name = futs[fut]
                        try:
                            receipts[name] = fut.result()
                        except Exception as exc:
                            receipts[name] = {
                                "name": name, "status": "failed", "written": False,
                                "error": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
                            self._update_state(name, receipts[name])
        self._fetch_pool = None
        self._render_pool = None
        with self._state_lock:
            for name, info in self._pack_hashes.items():
                self._manifest.setdefault("raw_packs", {})[name] = info
        self._manifest["names_sha1"] = _sha1("\n".join(self._manifest.get("names") or []))
        self._manifest["routes"] = {n: routes[n][0] for n in self.names}
        self._save_manifest()
        return self._write_outputs(receipts)

    def _write_outputs(self, receipts):
        records, statuses, failures, incomplete, invalid = [], {}, [], [], []
        for name in self.names:
            r = receipts.get(name) or {
                "name": name, "status": "failed", "written": False, "error": "无回执"}
            rec = self._run_records.get(name)
            if r.get("status") == "failed":
                rec = None
            status = (rec or {}).get("status") or r.get("status") or "failed"
            if rec is None:
                status = "failed"
            statuses[status] = statuses.get(status, 0) + 1
            if rec is not None:
                records.append(rec)
                if status in ("incomplete", "invalid"):
                    incomplete.append({"name": name, "status": status,
                                       "missing": rec.get("missing") or [],
                                       "errors": rec.get("validation_errors") or []})
                if status == "invalid":
                    invalid.append({"name": name, "errors": rec.get("validation_errors") or []})
            if status in ("failed", "no_pages"):
                failures.append({"name": name, "status": status,
                                 "error": r.get("error") or "",
                                 "raw_pack": r.get("raw_pack") or (rec or {}).get("raw_pack") or ""})
        records_path = os.path.join(self.out_dir, "records.jsonl")
        with open(records_path, "w", encoding="utf-8") as f:
            for rec in records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        usable = [rec for rec in records if rec.get("status") == "ok"]
        usable_path = os.path.join(self.out_dir, "usable.jsonl")
        with open(usable_path, "w", encoding="utf-8") as f:
            for rec in usable:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        review_path = os.path.join(self.out_dir, "review_records.jsonl")
        with open(review_path, "w", encoding="utf-8") as f:
            for rec in records:
                if rec.get("status") in ("incomplete", "invalid", "no_pages"):
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        cov = M.coverage(records, jobs_audited=True)
        source_agg = {}
        for _name, scov in self._run_coverage.items():
            metrics = scov.get("metrics") if isinstance(scov, dict) else {}
            for metric, info in (metrics or {}).items():
                if not isinstance(info, dict):
                    continue
                d = source_agg.setdefault(metric, {
                    "covered": 0, "source_only": 0, "missing": 0,
                    "not_applicable": 0, "gap_companies": 0,
                    "supplemented_companies": 0})
                st = info.get("status") or "missing"
                d[st] = d.get(st, 0) + 1
                if info.get("gap"):
                    d["gap_companies"] += 1
                if info.get("supplemented"):
                    d["supplemented_companies"] += 1
        source_path = os.path.join(self.out_dir, "source_coverage.json")
        _write_json(source_path, {"count": len(self._run_coverage),
                                  "companies": self._run_coverage})
        summary = {
            "started_at": self._started_at,
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "out_dir": self.out_dir, "names_total": len(self.names),
            "status_counts": statuses, "stats": dict(self._stats),
            "records_written": len(records),
            "usable_count": len(usable),
            "records_path": records_path,
            "usable_path": usable_path,
            "review_path": review_path,
            "failures_count": len(failures), "incomplete_count": len(incomplete),
            "invalid_count": len(invalid),
            "batch_id": self._manifest.get("batch_id") or "",
            "source_coverage": source_agg,
            "source_coverage_path": source_path,
        }
        _write_json(os.path.join(self.out_dir, "coverage_report.json"),
                    {"summary": summary, "coverage": cov})
        _write_json(os.path.join(self.out_dir, "failures.json"),
                    {"count": len(failures), "items": failures})
        _write_json(os.path.join(self.out_dir, "incomplete.json"),
                    {"count": len(incomplete), "items": incomplete})
        _write_json(os.path.join(self.out_dir, "invalid.json"),
                    {"count": len(invalid), "items": invalid})
        with open(os.path.join(self.out_dir, "coverage_report.md"), "w", encoding="utf-8") as f:
            f.write(render_run_markdown(summary, cov, failures, incomplete))
        summary["coverage_report"] = os.path.join(self.out_dir, "coverage_report.json")
        summary["coverage_md"] = os.path.join(self.out_dir, "coverage_report.md")
        _write_json(os.path.join(self.out_dir, "summary.json"), summary)
        return summary


def _md_table(cov):
    lines = ["| 字段 | 已填 | 未知/空 | 覆盖率 |", "| --- | ---: | ---: | ---: |"]
    for f in ("city", "province", "nature", "industry", "scale_tier", "work_cities",
              "industry_rank_label", "rank_checked", "rank_tier", "rank_hits",
              "segment", "segment_leader", "segment_leader_url", "growth_tier",
              "growth_note", "growth_evidence_url", "biz_scope", "ind_code", "ind_conf",
              "jobSource", "jobs", "city_url", "nature_url", "industry_url",
              "segment_source_url", "clues"):
        it = cov["fields"].get(f)
        if it:
            lines.append("| %s | %d | %d | %.0f%% |" % (
                f, it["filled"], it["unknown"], it["rate"] * 100))
    return lines


def render_run_markdown(summary, cov, failures, incomplete, max_rows=60):
    m = cov["metrics"]
    lines = ["# 企业搜索全指标采集报告", "",
             "- 开始：%s；结束：%s" % (summary["started_at"], summary["finished_at"]),
             "- 名单：%d 家；写入记录：%d 家" % (summary["names_total"], summary["records_written"]),
             "- 状态分布：%s" % json.dumps(summary["status_counts"], ensure_ascii=False),
             "- 查询：唯一 %d；命中缓存 %d；失败 %d" % (
                 summary["stats"].get("queries_unique", 0),
                 summary["stats"].get("queries_cached", 0),
                 summary["stats"].get("query_errors", 0)),
             "- 页面：新抓 %d；缓存 %d；模型调用 %d；模型失败 %d" % (
                 summary["stats"].get("pages_fetched", 0),
                 summary["stats"].get("pages_cached", 0),
                 summary["stats"].get("model_calls", 0),
                 summary["stats"].get("model_failures", 0)),
             "- 缺口补搜查询：%d" % summary["stats"].get("gap_queries", 0),
             ""]
    src = summary.get("source_coverage") or {}
    if src:
        lines += ["## 来源覆盖（按指标）", "",
                  "| 指标 | 已覆盖 | 仅找到来源 | 缺来源 | 不适用 | 触发补搜企业 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for metric in SOURCE_METRIC_ORDER:
            if metric not in src:
                continue
            d = src[metric]
            lines.append("| %s | %d | %d | %d | %d | %d |" % (
                metric, d.get("covered", 0), d.get("source_only", 0),
                d.get("missing", 0), d.get("not_applicable", 0),
                d.get("supplemented_companies", 0)))
        lines.append("")
    if cov["profiled_rows"]:
        r, s, g = m["rank"], m["segment"], m["growth"]
        lines += [
            "## 指标结论分布",
            "",
            "- 行业地位：榜单在列 %d；普通公司 %d；不适用 %d；未核实企业 %d" % (
                r["榜单在列"], r["普通公司"], r["不适用（非企业主体）"], r["未核实_企业"]),
            "- 细分资质：third_party_top %d；self_claim %d；none %d；unknown %d" % (
                s["third_party_top"], s["self_claim"], s["none"], s["unknown"]),
            "- 成长性：rising_star %d；note_only %d；none %d；unknown %d" % (
                g["rising_star"], g["note_only"], g["none"], g["unknown"]),
            "- 行业码：已知 %d；unknown %d" % (m["ind_code"]["known"], m["ind_code"]["unknown"]),
            "",
            "## 字段覆盖率（%d 家有档案）" % cov["profiled_rows"], "",
        ] + _md_table(cov) + [""]
    lines += ["## 失败/无页面（%d 家）" % len(failures), ""]
    for it in failures[:max_rows]:
        lines.append("- %s：%s %s" % (it["name"], it["status"], it.get("error") or ""))
    if not failures:
        lines.append("- 无")
    lines += ["", "## 不完整/硬伤（%d 家，前 %d 家）" % (len(incomplete), max_rows), ""]
    for it in incomplete[:max_rows]:
        if it["errors"]:
            errs = "；".join("%s(%s)" % (e["code"], e["field"]) for e in it["errors"][:6])
            lines.append("- %s [%s]：%s；缺 %s" % (
                it["name"], it["status"], errs, "、".join(it["missing"])))
        else:
            lines.append("- %s：缺 %s" % (it["name"], "、".join(it["missing"])))
    if not incomplete:
        lines.append("- 无")
    return "\n".join(lines) + "\n"


class InputError(Exception):
    pass


def _read_names_file(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return _uniq(line.strip() for line in f if line.strip())
    except OSError as exc:
        raise InputError("读不了名单文件 %s：%s" % (path, exc))


def _names_from_event(event):
    eid = str(event or "").strip()
    if not eid:
        raise InputError("场次未登记名单：%s" % event)
    try:
        with repository.connect_ro(repository.LIVE_DB) as con:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "events" not in tables or con.execute(
                    "SELECT 1 FROM events WHERE event_id=? LIMIT 1", (eid,)).fetchone() is None:
                raise InputError("场次未登记名单：%s" % event)
            if "fair_roster" not in tables:
                raise InputError("场次名单为空（尚未发布）：%s" % eid)
            names = _uniq(r[0] for r in con.execute(
                "SELECT name FROM fair_roster WHERE fair_id=? ORDER BY rowid", (eid,)))
    except InputError:
        raise
    except Exception as exc:
        raise InputError("读取场次名单失败（只读，不建库）：%s：%s"
                         % (type(exc).__name__, str(exc)[:160]))
    if not names:
        raise InputError("场次名单为空（尚未发布）：%s" % eid)
    return names


def _authorized_model_cfg():
    """只用当前进程已获授权注入的环境变量，不主动读取 .env。"""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        return {}
    return {"key": key,
            "base": os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="企业搜索全指标并行采集（隔离输出，不写库）")
    ap.add_argument("--names", help="名单 txt，一行一家")
    ap.add_argument("--event", help="已登记名单的场次 ID")
    ap.add_argument("--out-dir", default="",
                    help="输出目录（证据包/记录/缓存/报告都写这里）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--query-workers", type=int, default=4)
    ap.add_argument("--fetch-workers", type=int, default=12)
    ap.add_argument("--render-workers", type=int, default=2)
    ap.add_argument("--llm-workers", type=int, default=4)
    ap.add_argument("--no-model", action="store_true", help="只用规则抽取，不调模型")
    ap.add_argument("--offline", action="store_true",
                    help="真正离线：只用已有证据包/记录重放，禁止搜索/抓取/渲染/模型")
    ap.add_argument("--fresh", action="store_true",
                    help="新批次：拒绝覆盖非空输出目录，重新搜索（会再次消耗搜索机会，慎用）")
    ap.add_argument("--no-gap-search", action="store_true",
                    help="关闭首轮抓取后的缺口第二轮补搜，只跑首轮定向查询")
    args = ap.parse_args(argv)
    try:
        if args.event:
            names = _names_from_event(args.event)
        elif args.names:
            names = _read_names_file(args.names)
        else:
            raise InputError("必须提供 --names 或 --event")
    except InputError as exc:
        print("输入错误：%s" % exc, file=sys.stderr)
        return 1
    if args.limit and args.limit > 0:
        names = names[:args.limit]
    out_dir = args.out_dir or os.path.join(
        "_company_search_runs", args.event or time.strftime("%Y%m%d_%H%M%S"))
    cfg = {}
    use_model = (not args.no_model) and (not args.offline)
    if use_model:
        cfg = _authorized_model_cfg()
        if cfg:
            try:
                portal.MODEL_ON.update(cfg)
            except Exception:
                pass
        else:
            print("未在当前进程环境中获授权配置 DEEPSEEK_API_KEY（不读取 .env），"
                  "本次禁用模型，仅规则抽取", file=sys.stderr)
            use_model = False
    try:
        runner = CompanySearchRunner(
            out_dir, names, workers=args.workers, query_workers=args.query_workers,
            fetch_workers=args.fetch_workers, render_workers=args.render_workers,
            llm_workers=args.llm_workers, use_model=use_model,
            resume=not args.fresh, model_cfg=cfg, offline=args.offline,
            event=args.event or "", override=ind_code.load_override(),
            gap_search=not args.no_gap_search)
        summary = runner.run()
    except (InputError, ValueError) as exc:
        print("输入错误：%s" % exc, file=sys.stderr)
        return 1
    print("完成：%d 家；状态 %s；输出 %s" % (
        summary["names_total"], json.dumps(summary["status_counts"], ensure_ascii=False),
        summary["out_dir"]))
    print("报告：%s" % summary["coverage_md"])
    if summary.get("failures_count"):
        return 2
    if summary.get("invalid_count") or summary.get("incomplete_count"):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
