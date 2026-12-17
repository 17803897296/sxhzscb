"""交流建议问句：按学生画像 × 这家企业的岗位条件，生成"现场该问什么"。

设计原则
--------
1. **纯确定性**：规则 + 填空，不调模型。34 家 × 每家 2 条 = 68 条，毫秒级，
   零 token 消耗。代价是覆盖不到的组合就不出问句——宁可不出，也不编。
2. **只问网上查不到的**：薪资、加班、招聘量这类已结构化到企业卡，不重复问；
   问句只落在"这家 JD 怎么写、这个学生什么情况"两件事的交点上。
3. **带自己的依据**：每句都说出"我是 X / JD 写的是 Y"，学生能指着屏幕问，
   HR 也不好糊弄。
4. **能决定投不投的排前面**：万金油撞专业、无实习、经验卡边 > 岗位泛化 >
   招聘量。最多出 2 条，不与 edge（有限对口）抢位置。

字段来源：profile（major / intended_jobs / experiences / experiences_missing /
region）、company（name / industry / city / jobs[].requirements / headcount）。
"""

import re

# 万金油专业：本身不指向具体岗位，撞专精岗时最容易被"默认最优专业"挤掉。
GENERIC_MAJORS = (
    "管理科学", "管理科学与工程", "工商管理", "行政管理", "公共管理", "公共事业管理",
    "经济学", "国际经济与贸易", "国际贸易", "市场营销", "人力资源管理", "人力资源",
    "汉语言", "汉语言文学", "英语", "新闻", "传播", "法学", "社会学", "哲学",
    "历史", "政治学", "教育学", "电子商务", "旅游管理", "物流管理", "供应链管理",
)

# 专业同义词：JD 写"化学工程与工艺"，学生专业叫"应用化学"，也算对口。
MAJOR_SYN = {
    "化学": ("化学", "化工", "应用化学", "化学工程", "化学生物", "精细化工", "电化学"),
    "材料": ("材料", "材料科学", "材料工程", "高分子", "复合材料", "金属材料"),
    "生物": ("生物", "生物技术", "生物工程", "生物科学", "生命科学"),
    "机械": ("机械", "机电", "机械设计", "机械工程", "车辆工程"),
    "土木": ("土木", "工民建", "建筑工程", "结构工程", "道路桥梁"),
    "计算机": ("计算机", "软件", "软件工程", "信息技术", "信息管理", "人工智能", "数据科学"),
    "电气": ("电气", "电气工程", "自动化", "电力", "控制工程"),
    "环境": ("环境", "环境工程", "环境科学", "给排水"),
    "食品": ("食品", "食品科学", "食品工程", "粮食工程"),
    "药学": ("药学", "药物", "制药", "药剂", "中药"),
    "会计": ("会计", "财务", "审计", "财务管理"),
}

GENERIC_JOB = ("管培", "培训生", "储备干部", "储干", "校招生", "管理培训生")
# 这些词一旦出现，就不是「通用岗」：科学家 / 工程师 / 研究员 / 技术员 都是定向技术岗，
# 专精专业投它们不存在「专业用不上」的问题（科伦的「助理科学家」曾被误判成通用岗）。
TECH_TITLE = ("工程师", "科学家", "研究员", "技术员", "设计师", "分析师", "开发")
GENERIC_FUNC = ("专员", "助理", "销售", "运营", "综合岗", "管理岗")

EXP_YEARS = re.compile(r"(\d+)\s*[-–~至]\s*(\d+)\s*年|(\d+)\s*年以上")
PLACE = re.compile(r"工作地点[：:]\s*([^；;\n]+)")
# 专业段不能按「要求：」整段抓——那里通常先写学历（本科及以上），专业在后面。
# 直接抓「…专业」这个短语，才是 JD 真正写的专业要求。
MAJOR_SEG = re.compile(r"([^；;。：:\n]{2,40}专业)")


def _major_family(major):
    """学生专业命中的同义词族（返回该族词表，认不出返回空）。"""
    m = str(major or "").strip()
    for k, ws in MAJOR_SYN.items():
        if k in m or any(w in m for w in ws):
            return ws
    return ()


def _jd_of(jobs, titles):
    """把命中岗位名对回 JD 原文（同一企业多条岗位时取第一条能对上的）。"""
    ts = [str(t or "").strip() for t in (titles or []) if str(t or "").strip()]
    out = []
    for j in jobs or []:
        if not isinstance(j, dict):
            continue
        jt = str(j.get("title") or "").strip()
        if not jt:
            continue
        if not ts or any(t == jt or t in jt or jt in t for t in ts):
            out.append(j)
    return out


def _has_major_word(text):
    return "专业" in str(text or "")


def _major_seg(text):
    m = MAJOR_SEG.search(str(text or ""))
    return m.group(1).strip() if m else ""


def build(profile, company, hit_titles):
    """返回 [{q, kind, priority, why, tag}]，按优先级降序，最多 2 条。"""
    prof = profile or {}
    major = str(prof.get("major") or "").strip()
    region = str(prof.get("region") or "").strip()
    exps = prof.get("experiences") or []
    exp_missing = bool(prof.get("experiences_missing"))
    cname = str((company or {}).get("name") or "")
    city = str((company or {}).get("city") or "")
    jobs = _jd_of((company or {}).get("jobs"), hit_titles)
    _roster_only = bool(((company or {}).get("_fair_roster") or {}).get("jobs"))
    blobs = [str(j.get("requirements") or "") for j in jobs]
    blob = "；".join(b for b in blobs if b)
    out = []

    def add(q, kind, pri, why, tag):
        out.append({"q": q, "kind": "advice", "priority": pri, "why": why,
                    "tag": tag, "infer": False})

    is_generic_major = any(g in major for g in GENERIC_MAJORS) if major else False
    fam = _major_family(major)
    jd_has_major = _has_major_word(blob)
    seg = _major_seg(blob)
    seg_has_me = bool(seg) and (major in seg or any(w in seg for w in fam))
    first_title = (hit_titles or [""])[0]

    # —— A1 万金油 × JD 没写专业：最容易被"默认最优专业"暗卡 ——
    if is_generic_major and blob and not jd_has_major:
        add("我是%s专业，这个岗 JD 没写专业要求。实际筛简历会收我们这类吗？" % major,
            "advice", 26,
            "JD 原文没有专业限制，但「没写」不等于「不限」；问一句能决定要不要投。",
            "专业卡边")

    # —— A2 万金油 × JD 写了别的专业 ——
    if is_generic_major and seg and not seg_has_me:
        add("JD 写的是「%s」，我是%s专业。做过相关项目的话，能算相关专业吗？"
            % (seg[:24], major),
            "advice", 25,
            "JD 写了具体专业但不含你的专业，项目经历能不能补，只有 HR 能答。",
            "专业卡边")

    # —— A6 专精专业 × 通用岗：怕"专业用不上" ——
    _is_tech = any(w in first_title for w in TECH_TITLE)
    _is_generic_job = any(g in first_title for g in GENERIC_JOB) or \
                      (not _is_tech and any(g in first_title for g in GENERIC_FUNC))
    if major and not is_generic_major and first_title and _is_generic_job:
        add("我是%s专业，投「%s」会不会被认为专业用不上？轮岗后能定到%s相关条线吗？"
            % (major, first_title[:14], major),
            "advice", 22,
            "专精专业投通用岗，最常被问「为什么不做本行」；问清定岗规则再决定投不投。",
            "方向选择")

    # —— B1 没实习（只在画像确认"确实填了、确实是空"时出）——
    if major and not exp_missing and not exps:
        if is_generic_major:
            add("我是%s专业，不算这个岗最对口的专业，也没有相关实习。这样投还有机会吗？"
                % major,
                "advice", 27,
                "万金油专业 + 无实习，是最容易被简历关筛掉的一类；问一句再决定投不投。",
                "经历卡边")
        else:
            add("我专业对口，但还没有相关实习。这个岗筛简历会卡实习吗？",
                "advice", 27,
                "画像里没有实习记录；问清是否硬卡，再决定要不要补项目经历。",
                "经历卡边")

    # —— B2 简历经历未填：不能把没填当成没有实习，仅岗位要求相关经历时问 ——
    if exp_missing and first_title and blob and re.search(
            r"实习|相关经验|工作经验|项目经历|实践经历|有经验|经验优先", blob):
        add("课程项目能算相关经历吗？",
            "advice", 23,
            "岗位原文提到相关经历要求，简历经历栏还没填；先问课程项目是否认可，不默认没有实习。",
            "经历卡边")

    # —— C2 经验年限卡边：校招岗写了社招年限 ——
    m = EXP_YEARS.search(blob)
    if m:
        _lo = int(m.group(1) or m.group(3))
        if _lo > 0:
            need = ("%s–%s 年" % (m.group(1), m.group(2))) if m.group(1) else ("%s 年以上" % m.group(3))
            add("JD 写了 %s经验，我是应届。这个岗走校招通道吗？" % need,
                "advice", 24,
                "JD 原文写了经验年限，应届能不能投、走哪条通道，必须问清。",
                "经验卡边")

    # —— C3 岗位名泛化：只到方向级 ——
    if first_title and any(g in first_title for g in ("工程师", "技术员", "专员")) \
            and not any(k in first_title for k in ("化学", "化工", "材料", "分析", "化验", "研发", "工艺")):
        add("岗位名只写「%s」，具体是做哪一类？" % first_title[:14],
            "advice", 18,
            "岗位名没写方向，同类岗在不同企业做的事差别很大。",
            "岗位泛化")

    # —— 地点规则（2026-12-10 删除）——
    # JD 的「工作地点」经常写总部、写「未知」、写多城罗列，问「会不会派到别处」
    # 是通用问题，通用 AI 也能给，且会挤掉「专业卡边 / 没实习」这类高价值问句。
    # 这一格宁可不出，交给企业卡上的「地点」字段自己看。

    # —— E1 管培/轮岗：定岗规则 ——
    if first_title and any(g in first_title for g in ("管培", "培训生", "储备干部", "储干")):
        add("轮岗多久？定岗按什么标准？能自己选条线吗？",
            "advice", 20,
            "管培岗最关键的三件事，本场名单未提供，现场问清。" if _roster_only
            else "管培岗最关键的三件事，招聘公告一般不写。",
            "培养路径")

    # —— C5 招聘量不明 ——
    hc = (jobs[0].get("headcount") if jobs else None)
    if not hc and first_title:
        add("这个岗今年计划招几个？去年招满了吗？",
            "advice", 12,
            "招聘量决定竞争强度，本场名单未提供。" if _roster_only
            else "招聘量决定竞争强度，公告通常不写。",
            "招聘量")

    # —— C7 人力资源/劳务类企业：用工形式 ——
    if any(k in cname for k in ("人力资源", "劳务", "外包", "服务外包")):
        add("这个岗是正式编制，还是外包/派遣？签合同跟哪家签？",
            "advice", 21,
            "人力资源类企业招的岗多为派驻，用工形式必须问清。" if not _roster_only
            else "本场名单未提供用工形式信息，签约主体必须问清。",
            "用工形式")

    out.sort(key=lambda x: -x["priority"])
    return out[:2]
