"""把交接包的对话式采集页打包成离线单页，并把「名单 + 匹配」接在对话后面。

输入：_handoff/shuangxuan/app/static/{fair.html,fair.js,fair.css,style.css}
      demo/index.html（取 COMPANIES 真实企业数据与排序规则）
输出：demo/fair.html

页面流程（全在一页内）：
  画像对话 → 生成画像 → 导入企业名单 → 点「开始匹配」 → 结果列表
"""

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from fair_report_js import REPORT_JS

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
JS_DIR = HERE / "js"


def _js(name):
    """读 ent_tools/js/ 下的前端源码。

    用 bytes 读再用 utf-8 解（绕开平台默认编码差异），再统一换行成 LF：
    Windows 工作区 autocrlf 检出是 CRLF、CI/克隆是 LF，逐字内联进页面时
    必须归一，否则构建产物跨平台字节不一致，CI 的 git diff 对不上。
    """
    return (JS_DIR / name).read_bytes().decode("utf-8").replace("\r\n", "\n")
HANDOFF = ROOT / "_handoff" / "shuangxuan" / "app" / "static"

# 2026-11-29：去掉离线运行。只有一份产物 demo/，打分/判定恒走服务端，
# 前端只留渲染。源素材（questionnaire.json、index.html 等）也来自 demo/。
DEMO_SRC = ROOT / "demo"
DEMO = ROOT / "demo"

# v10：把打分用的城市/企业类型/规模规则从 rules.py 生成成 JS 常量，注入页面端，
# 保证服务端（fair_bridge.score_parts）与页面端（fair_report_js.calcOne）用同一套数据。
sys.path.insert(0, str(HERE / "demo_v2"))
import rules as R

def _rules_js():
    payload = {
        "city_cats": R.CITY_CATS,
        "city_first": R.CITY_FIRST,
        "city_new1": R.CITY_NEW1,
        "city_cap": R.CITY_CAPITAL,
        "city_econ": R.CITY_ECON,
        "city_transit": R.CITY_TRANSIT,
        "city_eco": R.CITY_ECO,
        "PM": R.CITY_PROVINCE,
        "adj": R.ADJ_PROVINCES,
        "ct_buckets": R.COMPANY_TYPE_BUCKETS,
        "scale_tiers": R.SCALE_TIERS,
        "industry_status_tiers": R.INDUSTRY_STATUS_TIERS,
        "industry_status_floor": R.INDUSTRY_STATUS_FLOOR,
        "growth_tiers": R.GROWTH_TIERS,
        "growth_floor": R.GROWTH_FLOOR,
        "city_rank_def": R.CITY_RANK_DEFAULT,
        "ct_rank_def": R.COMPANY_TYPE_RANK_DEFAULT,
        "ind_rank_def": R.INDUSTRY_RANK_DEFAULT,
    }
    return "const RULES = " + json.dumps(payload, ensure_ascii=False) + ";"



html = (HANDOFF / "fair.html").read_text(encoding="utf-8")
style = (HANDOFF / "style.css").read_text(encoding="utf-8")
fair_css = (HANDOFF / "fair.css").read_text(encoding="utf-8")
# 2026-11-17：采集端 JS 已固化成 ent_tools/js/fair.js（真实源文件），构建时不再对
# 交接包做 20 处字符串替换。改采集流程直接改那个文件；要从交接包重新生成，
# 跑 _freeze_fair_js.py（会打印逐行差异，确认后 --write）。
fair_js = _js("fair.js")
PATCH_LOG = ["采集端 JS 读 js/fair.js（已固化，构建时零替换）"]
questionnaire = json.loads((DEMO_SRC / "questionnaire.json").read_text(encoding="utf-8"))

# ⑤ 企业类型选项对齐匹配端的 nature 枚举
questionnaire["fair"]["company_types"] = ["央企", "国企", "民企", "外企", "合资", "事业单位"]
PATCH_LOG.append("企业类型改为 nature 枚举")

# ⑥ v6：偏好卡换成真正参与排序的五项 100（去掉六维价值观与双休）。
#    键名与 rules.DIMENSIONS / fair_bridge.weights_from 完全一致，
#    学生填的分就是匹配端权重，不再有两套语义错配的偏好。
questionnaire["value_dimensions"] = [
    ["city", "城市条件（一线 / 新一线 / 省会 / 其他）"],
    ["home", "离家近"],
    ["company_type", "企业类型（央企 / 国企 / 民企 / 外企）"],
    ["industry", "行业"],
    ["scale", "企业规模档"],
    ["industry_status", "行业地位（500强 / 行业龙头）"],
    ["growth", "成长性（高速成长企业）"],
]
questionnaire["value_dimensions_note"] = (
    "七项合计 100 分，就是排序权重；会前拿不到的薪酬 / 双休不在这里打分，"
    "会转成报告里的现场提问。")
# 现场想重点确认：只影响报告里突出的两块和提问顺序，不进权重。
questionnaire["field_priorities"] = [["salary", "薪酬"], ["schedule", "作息"]]
PATCH_LOG.append("偏好卡改为五项 100（与匹配端同键）")

def _companies_from_db(limit_req=300):
    """采集端「开始匹配」用的内置企业数组（index.html 里那份是空的）。

    直接从活库 company_jobs.item_json 生成，字段对齐 match() 需要的：
    id / name / city / province / nature / industry / jobs[] / jobSource。
    岗位描述只截前 300 字（仅供关键词打分，避免页面体积暴涨）。
    """
    import sqlite3
    # 选库：活库真有 company_jobs 表才用活库；缺席、或是被测试/误触 sqlite
    # 创建出来的 0 表空壳，一律退回种子库（种子与活库同构，145 家）。
    # 用只读 URI 连接探测，探测动作本身不会再造空壳文件。
    data_dir = ROOT / "ent_tools" / "data"

    def _open_ro(p):
        return sqlite3.connect("file:///" + p.resolve().as_posix() + "?mode=ro", uri=True)

    def _has_jobs_table(p):
        try:
            con = _open_ro(p)
        except sqlite3.OperationalError:
            return False
        try:
            return con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='company_jobs'"
            ).fetchone() is not None
        finally:
            con.close()

    db = None
    for cand in (data_dir / "careersafari.db", data_dir / "careersafari.db.seed"):
        if cand.exists() and _has_jobs_table(cand):
            db = cand
            break
    if db is None:
        return "[]"
    out = []
    con = _open_ro(db)
    con.row_factory = sqlite3.Row
    # 2026-11-23：公司档案字段URL + 线索层证据URL 从 enrich 库按公司名读取，
    # 只做展示，不进任何打分。
    enrich_field = {}
    enrich_clues = {}
    enrich_db = data_dir / "fair2026_enrich.db"
    if enrich_db.exists():
        econ = _open_ro(enrich_db)
        econ.row_factory = sqlite3.Row
        try:
            FCOL = ("city_url", "nature_url", "industry_url", "scale_tier_url",
                    "work_cities_url", "segment_source_url", "growth_evidence_url")
            for er in econ.execute("SELECT * FROM companies"):
                enrich_field[er["name"]] = {k: (er[k] or "") for k in FCOL}
            for ev in econ.execute(
                    "SELECT company,field,value,source_url,source_type FROM evidence "
                    "WHERE source_url LIKE 'http%' ORDER BY id"):
                enrich_clues.setdefault(ev["company"], []).append({
                    "field": ev["field"], "value": ev["value"],
                    "url": ev["source_url"], "type": ev["source_type"]})
        except sqlite3.OperationalError:
            pass
        finally:
            econ.close()
    try:
        for row in con.execute("SELECT name, item_json FROM company_jobs ORDER BY name"):
            try:
                it = json.loads(row["item_json"] or "{}")
            except Exception:
                continue
            jobs = []
            for j in (it.get("jobs") or []):
                title = (j.get("title") or "").strip()
                if not title:
                    continue
                jobs.append({
                    "title": title,
                    "requirements": (j.get("requirements") or "")[:limit_req],
                    "salary": j.get("salary") or "未知",
                    "urgency": j.get("urgency") or "未知",
                    "headcount": j.get("headcount") or "未知",
                    # 2026-11-23：每个岗位带证据URL（没有的原始标空，不编造）
                    "source_url": j.get("source_url") or "",
                    # 2026-11-24：补薪溯源（薪资来自哪条简章、真实URL）
                    "salary_source": j.get("salary_source") or "",
                    "salary_source_url": j.get("salary_source_url") or "",
                })
            out.append({
                "id": it.get("id") or row["name"],
                "name": it.get("name") or row["name"],
                "city": it.get("city") or "未知",
                "province": it.get("province") or "",
                "nature": it.get("nature") or "",
                "industry": it.get("industry") or "",
                "scale_tier": it.get("scale_tier") or "",
                "jobs": jobs,
                "jobSource": it.get("jobSource") or "",
                # 2026-11-23：公司档案字段的证据URL + 该公司线索层（福利/薪资等带URL）
                "field_urls": enrich_field.get(row["name"], {}),
                "clues": enrich_clues.get(row["name"], []),
            })
    finally:
        con.close()
    return json.dumps(out, ensure_ascii=False)


# 从 index.html 里取真实企业数据；为空则直接用活库补齐（否则「开始匹配」是 0 家）
index_html = (DEMO_SRC / "index.html").read_text(encoding="utf-8")
m = re.search(r"const COMPANIES = (\[.*?\n\]);", index_html, re.S)
COMPANIES_JSON = m.group(1) if m else "[]"
if COMPANIES_JSON.count('"id"') == 0:
    COMPANIES_JSON = _companies_from_db()
    PATCH_LOG.append("采集端内置企业数组改为从活库 company_jobs 生成（原先为空，导致「开始匹配」0 家）")

names_file = ROOT / "ent_tools" / "data" / "company_names.json"
NAMES = json.loads(names_file.read_text(encoding="utf-8-sig")) if names_file.exists() else []
# 名单与库对齐，避免「内置名单 118 家」但报告 122 家对不上
try:
    _db_names = [c["name"] for c in json.loads(COMPANIES_JSON)] if COMPANIES_JSON != "[]" else []
    if _db_names and len(_db_names) != len(NAMES):
        NAMES = _db_names
        PATCH_LOG.append("内置名单与活库企业数对齐（%d 家）" % len(NAMES))
except Exception:
    pass

SHIM = _js("shim.js")
SHIM = SHIM.replace("__QUESTIONNAIRE__", json.dumps(questionnaire, ensure_ascii=False))

# 采集端「岗位推荐」：按专业 + 实习给几个具体岗位名，学生勾选后写进 intended_jobs[]。
# 输出不是岗位族、不是企业事实；由 /api/fair/recommend-jobs 调模型，模型给不满时规则补位。
RECOMMEND_JS = _js("recommend.js")

MATCH = _js("match.js")

MATCH = MATCH.replace("__COMPANIES__", COMPANIES_JSON) \
             .replace("__NAMES__", json.dumps(NAMES, ensure_ascii=False))

# ── 组装 ───────────────────────────────────────────────
html = html.replace('<link rel="stylesheet" href="/static/style.css">', "<style>\n" + style + "\n</style>")
html = html.replace('<link rel="stylesheet" href="/static/fair.css">', "<style>\n" + fair_css + "\n</style>")
html = re.sub(r'<script src="/static/fair\.js"[^>]*></script>', "", html)
# 顶栏的「完整版 →」原来指向交接包的 /（单页版），本仓库里 / 已经是四端工作台，
# 链接语义反过来：从采集端单页回到四端工作台。不能直接删——删了采集端就是死胡同，
# 学生答完问卷找不到企业端/匹配端。
PORTAL_LINK = '<a class="toplink" href="/" title="回到四端工作台（采集 / 企业 / 匹配）">← 四端工作台</a>'
html = html.replace('<a class="toplink" href="/">完整版 →</a>', PORTAL_LINK)
html = html.replace(
    '<p class="muted small">点下面的选项，或者直接打字。只问 4 个问题，一分钟左右，最后给你一份可以下载的 JSON。</p>',
    '<p class="muted small">答完给一份可下载的画像 JSON。</p>')
html = html.replace(
    '<span>CareerSafari · 双选会采集端 · 只采集与导出画像，不做岗位推荐</span>',
    '<span>CareerSafari · 双选会采集端</span>')

# 三端协调报告：把采集端画像 + 企业端 118 家 + 匹配端模型结果内联进页面。
# 页面形式不变，只把 #mres 的内容换成完善报告（见 fair_report_js.py）。
TRI_PATH = Path(__file__).resolve().parent / "data" / "fair_payload.json"
TRI_JSON = TRI_PATH.read_text(encoding="utf-8") if TRI_PATH.exists() else "{}"


# 线索注入统一走 clue_inject（2026-11-29）：在线 API 与页面构建共用同一份逻辑，
# 避免「构建注入了、API 没注入」导致在线报告线索块被版本轮询冲掉。
import clue_inject  # noqa: E402

TRI_JSON = clue_inject.inject_json(TRI_JSON, verbose=True)
# 注入后的展示快照写回磁盘（2026-11-29）：此前只注入内存，磁盘那份没有 clues，
# 于是「页面内嵌的就是磁盘这份 payload」的守卫永远不成立（内嵌带 clues、磁盘不带）。
# 写回后页面 / 磁盘 / API 出口三处字节一致；clues 属契约允许的附加字段。
if TRI_JSON and TRI_JSON.strip() not in ("", "{}") and TRI_PATH.exists():
    TRI_PATH.write_text(TRI_JSON, encoding="utf-8")

# ── 打分/判定恒走服务端（2026-11-29 去掉离线运行）──
# 原 A/B/C 三块本地引擎已从 js/report.js 源码整块删除，FULL_ENGINE 开关也去掉；
# 无需变体替换或剥离，报告 bundle 直接用源码。
REPORT_BUNDLE = REPORT_JS.replace("__TRI_DATA__", TRI_JSON).replace("__RULES_JS__", _rules_js())

bundle = (SHIM + RECOMMEND_JS + "<script>\n" + fair_js + "\n</script>\n"
          + MATCH + REPORT_BUNDLE + "</body>")

# 双击（file://）拦截条（2026-11-29 去掉离线运行后补的）：
# 本地引擎已删，file:// 下问卷能填但出不了结果、报告只是构建时快照。留着不管
# 就是"看起来能用、实际半坏"，比明确关掉更坑。这里在页面最顶部挂一条横幅，
# 把话说明白并给出可点的同源地址（含当前文件名，fair / match 各自正确）。
FILE_PROTO_GUARD = """<script>
/* file:// 拦截条：离线运行已于 2026-11-29 移除，双击只保留静态快照。
   在线（http/https）零影响——下面第一行直接 return。 */
(function(){
  if(location.protocol!=='file:') return;
  var name=(location.pathname.split('/').pop()||'fair.html');
  var url='http://127.0.0.1:8102/'+name;
  var bar=document.createElement('div');
  bar.id='file-proto-guard';
  bar.style.cssText='position:fixed;left:0;right:0;top:0;z-index:99998;'
    +'background:#b45309;color:#fff;padding:10px 16px;text-align:center;'
    +'font:13px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;'
    +'box-shadow:0 2px 8px rgba(0,0,0,.25)';
  bar.innerHTML='双击模式已停用，本页需通过本地服务打开 → '
    +'<a href="'+url+'" style="color:#fff;font-weight:700;text-decoration:underline">'+url+'</a>'
    +'　｜　未启动请先运行 '
    +'<code style="background:rgba(255,255,255,.2);padding:1px 6px;border-radius:4px">python -m ent_tools serve</code>';
  function mount(){
    document.body.insertBefore(bar, document.body.firstChild);
    var pad=parseInt(getComputedStyle(document.body).paddingTop,10)||0;
    document.body.style.paddingTop=(pad+bar.offsetHeight)+'px';
  }
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',mount);
  else mount();
})();
</script>
"""
html = html.replace("<body>", "<body>\n" + FILE_PROTO_GUARD, 1)
html = html.replace("</body>", bundle, 1)

out = DEMO / "fair.html"
out.parent.mkdir(parents=True, exist_ok=True)
# newline="\n" 不能省（2026-11-18 冷克隆验收发现）：`.gitattributes` 是
# `* text=auto eol=lf`，仓库里存的是 LF；而 Windows 上 write_text 默认用
# os.linesep 把每个 \n 写成 \r\n。于是 CI（checkout 出 LF）跑完 build 得到
# CRLF，`git diff --exit-code` 永远非空——**这条门禁从加进来就没绿过**，
# 只是平时没人盯 CI 状态。显式写 LF 之后，构建产物与提交逐字节可比。
out.write_text(html, encoding="utf-8", newline="\n")

# v12 匹配端独立页（2026-11-17 三端分工）：同一份页面、同一套内联 JS，
# 启动即进报告视图（window.__FORCE_REPORT 让 init() 走 ?report=1 分支），
# 不再依赖查询参数——portal 的「匹配端」标签直接指向这份文件。
match_html = html.replace("<head>",
                          "<head>\n<script>window.__FORCE_REPORT=1;</script>", 1)
if "<title>" in match_html:
    match_html = re.sub(r"<title>.*?</title>",
                        "<title>匹配端 · 双选会匹配排行</title>",
                        match_html, count=1, flags=re.S)
match_out = DEMO / "match.html"
match_out.write_text(match_html, encoding="utf-8", newline="\n")

# 构建戳：health.py 靠它判断「demo/fair.html 有没有被人直接手改」。
# fair.html 是生成物，手改它下次构建就全丢，改的人却以为自己改好了。
# 只在正常构建时刷新；直接编辑 html 不会动这个文件，于是下次体检立刻露馅。
_stamp_p = HERE / "data" / ".page_stamp.json"
try:
    _stamp = json.loads(_stamp_p.read_text(encoding="utf-8")) \
        if _stamp_p.exists() else {}
    _stamp.setdefault("_note", "build_fair_page.py 自动维护。手改 demo/fair.html 会让 md5 对不上。")
    _stamp[str(out.resolve())] = {
        "md5": hashlib.md5(out.read_bytes()).hexdigest(),
        "bytes": out.stat().st_size,
        "built_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _stamp_p.write_text(json.dumps(_stamp, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
except Exception as _e:      # 构建戳写不进去不该阻断页面生成
    print("  [warn] 构建戳写入失败：%s" % _e)

print("生成", out, "【正本】")
print("  改动：" + "、".join(PATCH_LOG))
print("  大小 %.1f KB；内置企业 %d 家；内置名单 %d 家" %
      (out.stat().st_size / 1024, COMPANIES_JSON.count('"id"'), len(NAMES)))