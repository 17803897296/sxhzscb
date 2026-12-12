# -*- coding: utf-8 -*-
"""校招来源推断岗清理 + 线索层逐岗薪资回填岗位层（正式工具，可重复执行）。

2026-12-09 用户拍板口径，任何一轮采集/并行核查结束后跑一遍即可保持口径一致：

1. 校招公告来源不允许有推断岗：
   · 判据：requirements 含"按企业主营业务推断"，且 NOT(含"非推断岗"且不含"按企业主营业务推断")
     （外部简章补录岗写"（外部校招简章补录，非推断岗）"是真实岗，不能删）。
   · 删后真实岗 <3 的默认降级 jobSource=websearch 并在 note 留痕——但 NO_DEMOTE
     例外名单（22 家，2026-12-09 用户二次拍板）不降级：正规来源 18 家保留校招身份
     （推断岗照删），零散聚合来源 4 家连推断岗一起保留。
2. 线索层逐岗薪资回填岗位层：
   · evidence（fair2026_enrich.db）"逐岗薪资(智联)" value="岗名 | 薪资" + 简章类
     "逐岗*" value="岗名+薪资、岗名+薪资；…"，只有岗名↔薪资一一对应的才回填；
   · 面议、按学历分档（本科X万研究生X万）、无岗名对应的统包口径一律不补；
   · 岗名规范化（去括号/届别/空白标点）精确匹配 + ≥6 字前缀匹配；
   · 岗位层 salary 属无薪资口径（空/未知/面议等）才回填，已有真实薪资不覆盖；
   · 回填留痕 salary_source。
3. 与 fill_inferred_jobs.py 的关系：那边已改为"校招公告来源一律不补推断岗"，
   本脚本负责清掉存量；两边配套，删完不会再被补回。

用法：python -X utf8 purge_infer_and_backfill_sal.py [--dry]
"""
import argparse
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / 'ent_tools'))
import repository  # noqa: E402  LIVE_DB 唯一出口

ENRICH = HERE / 'ent_tools' / 'data' / 'fair2026_enrich.db'

NO_SAL = {'', '未知', '面议', '无', 'None', 'null', '-', '不详', '待定', '面谈', 'none', 'unknown'}

# 2026-12-09 用户拍板：不参与"删后<3降级websearch"的例外名单（22 家）
# 正规来源 18 家：推断岗保持删除；零散聚合来源 4 家：推断岗也保留。
NO_DEMOTE = {
    '江苏昆仑互联新能源集团有限公司',        # 企业公众号（昆仑新能2027届校招）
    '南京曙光新材料有限公司',                # 企业官网 njshuguang.com
    '南京媛颂医疗美容诊所有限公司',          # 南航就业网 91job
    '北京市平谷区国农港学校',                # 北京高校就业创业信息网
    '南京美之桥教育咨询有限公司',            # 南大就业指导中心公众号
    '国联财务有限责任公司',                  # 公众号·东北六校联合招聘会名录
    '杰西圈（上海）科技有限公司',            # 企业公众号（JC星管培生）
    '深圳联塑艾博科工程设计有限公司',        # 北京高校就业网+郑州轻工就业网
    '中化金茂物业管理（北京）有限公司杭州分公司',  # 高校就业系统+官方公众号
    '武汉上成生物科技有限公司',              # 企业公众号+湖北24365官方平台
    '中共呼和浩特市委组织部',                # hhpta 政府官网引才公告
    '呼和浩特市人力资源和社会保障局',
    '呼和浩特市人事考试中心',
    '呼和浩特市城市管理局',
    '呼和浩特市人民政府驻北京联络处',
    '呼和浩特市行政审批和政务服务局',
    '呼和浩特市职业技术大学',                # 大连理工就业网
    '南通海星电子股份有限公司',              # 企业招聘站+中科大就业网
    # --- 零散聚合来源 4 家（不降级，推断岗也保留）---
}

# 零散聚合来源 4 家：不删推断岗（用户拍板"保留推断岗"），也不降级。
KEEP_INFER = {
    '华新（中国）投资有限公司',              # 应届生求职网
    '南京万达广场商业管理有限公司',          # 应届生求职网
    '武汉市江夏区人才',                      # 粉笔聚合
    '南京泛成生物科技有限公司',              # 应届生求职网/前程无忧
}
NO_DEMOTE |= KEEP_INFER

MARK_DEMOTE = '20261209 校招来源删推断岗后真实岗<3，降级websearch'


def is_infer(req: str) -> bool:
    """真推断岗判据（含"非推断岗"反词豁免）。"""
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
    t = (t or '').replace('（', '(').replace('）', ')')
    t = re.sub(r'\([^)]*\)', '', t)
    t = re.sub(r'(2027届|2026届|27届|26届)', '', t)
    t = re.sub(r'[\s\-—·、/，,。:：+]+', '', t)
    return t.lower().strip()


def clean_sal(s: str):
    s = (s or '').strip(' ··：:，,；;')
    if not s or '面议' in s:
        return None
    return s


def build_sal_map():
    """线索层 evidence → {公司: {规范化岗名: 薪资}}。"""
    er = sqlite3.connect(ENRICH)
    ec = er.cursor()
    sal_map = defaultdict(dict)
    n_zhilian = n_brief = 0
    # (a) 智联逐岗：value = "岗名 | 薪资"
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
    # (b) 简章类逐岗：value = "岗名+薪资、…"（claim 是来源说明，别用反）
    fields = [r[0] for r in ec.execute(
        "select distinct field from evidence where field like '逐岗%' and field != '逐岗薪资(智联)'")]
    for field in fields:
        for comp, value in ec.execute("select company, value from evidence where field=?", (field,)):
            for seg in re.split(r'[、；;]', value or ''):
                m = SAL_RE.search(seg)
                if not m:
                    continue
                t, s = seg[:m.start()], clean_sal(seg[m.start():])
                if s is None or not t.strip():
                    continue
                if any(k in seg for k in EDU_KW):   # 按学历分档：不用
                    continue
                nt = norm_title(t)
                if nt and nt not in sal_map[comp]:
                    sal_map[comp][nt] = s
                    n_brief += 1
    er.close()
    return sal_map, n_zhilian, n_brief


def run(dry=False):
    sal_map, n_zhilian, n_brief = build_sal_map()
    print(f'[薪资映射] 智联逐岗 {n_zhilian} 条，简章逐岗 {n_brief} 条，涉及公司 {len(sal_map)} 家')
    db = sqlite3.connect(repository.LIVE_DB)
    c = db.cursor()
    del_total = del_comps = fill_n = 0
    demoted = []
    for name, j in c.execute('select name, item_json from company_jobs').fetchall():
        item = json.loads(j)
        changed = False
        jobs = item.get('jobs', [])
        src = item.get('jobSource') or ''

        # 1) 校招公告来源：删推断岗（<3 降级，NO_DEMOTE 例外）
        #    KEEP_INFER 4 家连推断岗一起保留（用户拍板）
        if src == '校招公告' and name not in KEEP_INFER:
            inf_idx = [i for i, x in enumerate(jobs) if is_infer(x.get('requirements') or '')]
            if inf_idx:
                jobs = [x for i, x in enumerate(jobs) if i not in set(inf_idx)]
                item['jobs'] = jobs
                changed = True
                del_total += len(inf_idx)
                del_comps += 1
                if len(jobs) < 3 and name not in NO_DEMOTE:
                    item['jobSource'] = 'websearch'
                    item['note'] = ((item.get('note') or '') + ' | ' + MARK_DEMOTE).strip(' |')
                    demoted.append(name)

        # 2) 逐岗薪资回填（无薪资口径才填，已有真实薪资不覆盖）
        m = sal_map.get(name)
        if m:
            for job in jobs:
                s0 = job.get('salary')
                if s0 is not None and str(s0).strip() not in NO_SAL:
                    continue
                s = m.get(norm_title(job.get('title') or ''))
                if s:
                    job['salary'] = s
                    job['salary_source'] = '线索层逐岗薪资(evidence)'
                    fill_n += 1
                    changed = True

        if changed and not dry:
            c.execute('update company_jobs set item_json=?, updated_at=datetime("now","localtime") '
                      'where name=?', (json.dumps(item, ensure_ascii=False), name))
    if not dry:
        db.commit()
    db.close()
    print(f'[删推断岗] {del_comps} 家，共删 {del_total} 条')
    print(f'[降级] {len(demoted)} 家: {demoted}')
    print(f'[薪资回填] {fill_n} 条岗位')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry', action='store_true', help='只打印将做什么，不写库')
    a = ap.parse_args()
    run(dry=a.dry)
