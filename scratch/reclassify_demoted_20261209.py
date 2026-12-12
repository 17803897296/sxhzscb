# -*- coding: utf-8 -*-
"""
2026-12-09 用户二次指令：22 家降级公司重新分类处理
  · 来源是正规官网/公众号/高校就业网/政府官网 → 恢复 jobSource=校招公告，
    推断岗保持删除（校招来源干净）
  · 来源是聚合平台（应届生求职网/粉笔等零散转载）→ 不降级 web，
    恢复 jobSource=校招公告 + 从备份恢复推断岗（维持删除前原状）
恢复 jobs 时保住当前库中已回填的薪资岗（按 title 套回）。
"""
import sqlite3, json

DB = 'ent_tools/data/careersafari.db'
BAK = 'ent_tools/data/careersafari.db.bak_salback_20261209'
MARK = '20261209 校招来源删推断岗后真实岗<3，降级websearch'

REGULAR = [   # 正规来源：恢复校招来源身份，推断岗保持删除
    '江苏昆仑互联新能源集团有限公司',        # 企业公众号
    '南京曙光新材料有限公司',                # 企业官网 njshuguang.com
    '南京媛颂医疗美容诊所有限公司',          # 南航就业网 91job
    '北京市平谷区国农港学校',                # 北京高校就业创业信息网
    '南京美之桥教育咨询有限公司',            # 南大就业指导中心公众号
    '国联财务有限责任公司',                  # 公众号·东北六校联合招聘会名录
    '杰西圈（上海）科技有限公司',            # 企业公众号
    '深圳联塑艾博科工程设计有限公司',        # 北京高校就业网+郑州轻工就业网
    '中化金茂物业管理（北京）有限公司杭州分公司',  # 高校就业系统+官方公众号
    '武汉上成生物科技有限公司',              # 企业公众号+湖北24365官方平台
    '中共呼和浩特市委组织部',                # hhpta 政府官网
    '呼和浩特市人力资源和社会保障局',        # hhpta 政府官网
    '呼和浩特市人事考试中心',                # 政府引才公告（官方发布）
    '呼和浩特市城市管理局',                  # hhpta 政府官网
    '呼和浩特市人民政府驻北京联络处',        # 政府引才公告（官方发布）
    '呼和浩特市行政审批和政务服务局',        # 北京高校就业网
    '呼和浩特市职业技术大学',                # 大连理工就业网
    '南通海星电子股份有限公司',              # 企业招聘站+中科大就业网
]
SCATTERED = [ # 聚合平台零散来源：不降级，恢复推断岗（删除前原状）
    '华新（中国）投资有限公司',              # 应届生求职网
    '南京万达广场商业管理有限公司',          # 应届生求职网
    '武汉市江夏区人才',                      # 粉笔聚合
    '南京泛成生物科技有限公司',              # 应届生求职网/前程无忧
]

db = sqlite3.connect(DB)
bak = sqlite3.connect(BAK)

def clean_note(note, repl):
    note = (note or '').replace(' | ' + MARK, '').replace(MARK, '')
    if repl and repl not in note:
        note = (note + ' | ' + repl).strip(' |')
    return note

done_r, done_s = [], []
for name in REGULAR:
    j = db.execute('select item_json from company_jobs where name=?', (name,)).fetchone()
    if not j:
        print('!! 找不到(正规):', name); continue
    item = json.loads(j[0])
    item['jobSource'] = '校招公告'
    item['note'] = clean_note(item.get('note'), '20261209 复核：来源为官网/公众号/高校就业网/政府官网，保留校招来源（推断岗已删）')
    db.execute('update company_jobs set item_json=?, updated_at=datetime("now","localtime") where name=?',
               (json.dumps(item, ensure_ascii=False), name))
    done_r.append(name)

for name in SCATTERED:
    cur = db.execute('select item_json from company_jobs where name=?', (name,)).fetchone()
    old = bak.execute('select item_json from company_jobs where name=?', (name,)).fetchone()
    if not cur or not old:
        print('!! 找不到(零散):', name); continue
    item = json.loads(cur[0])
    old_item = json.loads(old[0])
    # 保住当前回填薪资岗
    sal_jobs = {x['title']: x for x in item['jobs'] if x.get('salary_source')}
    item['jobs'] = old_item.get('jobs', [])          # 恢复删除前完整岗位（推断岗回来）
    for x in item['jobs']:
        sv = sal_jobs.get(x['title'])
        if sv and not x.get('salary'):
            x['salary'] = sv['salary']; x['salary_source'] = sv['salary_source']
    item['jobSource'] = '校招公告'
    item['note'] = clean_note(item.get('note'), '20261209 复核：来源为聚合平台转载，不降级，保留推断岗（20261209口径）')
    db.execute('update company_jobs set item_json=?, updated_at=datetime("now","localtime") where name=?',
               (json.dumps(item, ensure_ascii=False), name))
    done_s.append(name)

db.commit(); db.close(); bak.close()
print('正规保留:', len(done_r), '家')
print('零散恢复推断岗:', len(done_s), '家:', done_s)
