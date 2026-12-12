# -*- coding: utf-8 -*-
"""
2026-12-09 两件事（用户指令）：
1. 校招公告来源公司里的推断岗删除；删后真实岗 <3 的降级 jobSource=websearch，留痕。
   判据沿用铁律：真推断 = requirements 含"按企业主营业务推断"，
   且 NOT(含"非推断岗" 且不含"按企业主营业务推断")。只改岗位列表与 jobSource，其余 0 改动。
2. 线索层逐岗薪资回填岗位层：只有"岗名↔薪资"一一对应的才回填；
   面议 / 按学历分档（本科X万研究生X万）/ 无岗位对应的统包口径一律不补。
   岗位层 salary 属无薪资口径（空/未知/面议等）才回填；已有真实薪资不覆盖。留痕 salary_source。
"""
import sqlite3, json, re
from collections import defaultdict

DB = 'ent_tools/data/careersafari.db'
ENRICH = 'ent_tools/data/fair2026_enrich.db'

NO_SAL = {'', '未知', '面议', '无', 'None', 'null', '-', '不详', '待定', '面谈', 'none', 'unknown'}

# 2026-12-09 用户拍板：以下公司不参与"删后<3降级websearch"（来源复核后保留校招身份）
# 正规来源 18 家：推断岗保持删除；零散来源 4 家：推断岗保留。
NO_DEMOTE = {
    '江苏昆仑互联新能源集团有限公司', '南京曙光新材料有限公司', '南京媛颂医疗美容诊所有限公司',
    '北京市平谷区国农港学校', '南京美之桥教育咨询有限公司', '国联财务有限责任公司',
    '杰西圈（上海）科技有限公司', '深圳联塑艾博科工程设计有限公司',
    '中化金茂物业管理（北京）有限公司杭州分公司', '武汉上成生物科技有限公司',
    '中共呼和浩特市委组织部', '呼和浩特市人力资源和社会保障局', '呼和浩特市人事考试中心',
    '呼和浩特市城市管理局', '呼和浩特市人民政府驻北京联络处', '呼和浩特市行政审批和政务服务局',
    '呼和浩特市职业技术大学', '南通海星电子股份有限公司',
    '华新（中国）投资有限公司', '南京万达广场商业管理有限公司', '武汉市江夏区人才',
    '南京泛成生物科技有限公司',
}

def is_no_sal(s):
    return s is None or str(s).strip() in NO_SAL

def is_infer(req: str) -> bool:
    has_marker = ('按企业主营业务推断' in req)
    is_real = ('非推断岗' in req and '按企业主营业务推断' not in req)
    return has_marker and not is_real

EDU_KW = ('本科', '硕士', '研究生', '博士', 'MBA', '985', '211', '清北', 'C9', '双一流')
SAL_RE = re.compile(
    r'(\d+(\.\d+)?\s*[kKwW万千万]\s*([-~至]\s*\d+(\.\d+)?\s*[kKwW万千万])?'
    r'|(\d{4,6})\s*[-~至]\s*(\d{4,6})'
    r'|\d+(\.\d+)?万?\s*[·xX×]\s*\d+薪'
    r'|\d+\s*[-~至]\s*\d+\s*[kKwW万千万])'
)

def norm_title(t: str) -> str:
    t = t or ''
    t = t.replace('（', '(').replace('）', ')')
    t = re.sub(r'\([^)]*\)', '', t)
    t = re.sub(r'(2027届|2026届|27届|26届)', '', t)
    t = re.sub(r'[\s\-—·、/，,。:：+]+', '', t)
    return t.lower().strip()

def title_match_key(t: str) -> str:
    return norm_title(t)

def clean_sal(s: str):
    s = (s or '').strip(' ··：:，,；;')
    if not s or '面议' in s:
        return None
    return s

# ---------- 1. 构建逐岗薪资映射 ----------
er = sqlite3.connect(ENRICH)
ec = er.cursor()
sal_map = defaultdict(dict)  # company -> {norm_title: sal}

# (a) 智联逐岗：value = "岗名 | 薪资"
n_zhilian = 0
for comp, value in ec.execute("select company, value from evidence where field='逐岗薪资(智联)'"):
    if '|' not in (value or ''):
        continue
    t, _, s = value.partition('|')
    s = clean_sal(s)
    if s is None:
        continue
    nt = norm_title(t)
    if nt and nt not in sal_map[comp]:
        sal_map[comp][nt] = s
        n_zhilian += 1

# (b) 简章类逐岗：value = "岗名+薪资、岗名+薪资；..."（claim 是来源说明）
n_brief = 0
fields_brief = [r[0] for r in ec.execute(
    "select distinct field from evidence where field like '逐岗%' and field != '逐岗薪资(智联)'")]
for field in fields_brief:
    for comp, value in ec.execute("select company, value from evidence where field=?", (field,)):
        text = value or ''
        for seg in re.split(r'[、；;]', text):
            m = SAL_RE.search(seg)
            if not m:
                continue
            t = seg[:m.start()]
            s = clean_sal(seg[m.start():])
            if s is None or not t.strip():
                continue
            if any(k in seg for k in EDU_KW):   # 按学历分档：不用
                continue
            nt = norm_title(t)
            if nt and nt not in sal_map[comp]:
                sal_map[comp][nt] = s
                n_brief += 1

er.close()
print(f'[薪资映射] 智联逐岗 {n_zhilian} 条，简章逐岗 {n_brief} 条，涉及公司 {len(sal_map)} 家')

# ---------- 2. 主循环 ----------
db = sqlite3.connect(DB)
c = db.cursor()
rows = c.execute('select name, item_json from company_jobs').fetchall()

del_total, del_comps = 0, 0
demoted = []
fill_n = 0
fill_comps = set()
upd_rows = []

for name, j in rows:
    item = json.loads(j)
    changed = False
    jobs = item.get('jobs', [])

    # (1) 校招公告来源：删推断岗
    if (item.get('jobSource') or '') == '校招公告':
        inf_idx = [i for i, x in enumerate(jobs) if is_infer(x.get('requirements') or '')]
        if inf_idx:
            new_jobs = [x for i, x in enumerate(jobs) if i not in set(inf_idx)]
            item['jobs'] = new_jobs
            jobs = new_jobs
            changed = True
            del_total += len(inf_idx)
            del_comps += 1
            if len(new_jobs) < 3 and name not in NO_DEMOTE:
                item['jobSource'] = 'websearch'
                item['note'] = ((item.get('note') or '') +
                                ' | 20261209 校招来源删推断岗后真实岗<3，降级websearch').strip(' |')
                demoted.append((name, len(new_jobs)))

    # (2) 薪资回填
    m = sal_map.get(name)
    if m:
        for job in jobs:
            if not is_no_sal(job.get('salary')):
                continue  # 已有真实薪资不覆盖
            s = m.get(norm_title(job.get('title') or ''))
            if s:
                job['salary'] = s
                job['salary_source'] = '线索层逐岗薪资(evidence)'
                fill_n += 1
                fill_comps.add(name)
                changed = True

    if changed:
        upd_rows.append((json.dumps(item, ensure_ascii=False), name))

for payload, name in upd_rows:
    c.execute('update company_jobs set item_json=?, updated_at=datetime("now","localtime") where name=?',
              (payload, name))
db.commit()
db.close()

print(f'[删推断岗] {del_comps} 家，共删 {del_total} 条（幂等重跑应为0）')
print(f'[降级] {len(demoted)} 家: {demoted}')
print(f'[薪资回填] {fill_n} 条岗位，涉及 {len(fill_comps)} 家公司')
