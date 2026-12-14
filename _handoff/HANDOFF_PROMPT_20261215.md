# 交接提示词 · 2026-12-15

> 这份文件写于 2026-12-15 挂机夜班结束时。下一轮直接把「给接手的提示词」整段发给助手即可。
> 更早的口径与踩坑见 `_handoff/P0_HANDOFF_20261214.md`、`_handoff/PROMPT_FOR_GPT_20261214.md`、`_handoff/PROMPT_DATA_COLLECTION_20261214.md`。

---

## 给接手的提示词

你接手的是「双选会助手 CareerSafari Fair」项目。仓库在：

`C:\Users\Lenovo\Documents\Qoder\2026-12-12\66b5293e\sxhzscb`（分支 `main`，origin 走 SSH `git@github.com:17803897296/sxhzscb.git`；HTTPS 被墙，不要切回 HTTPS）。

### 0. 三十秒上手

- 本轮提交：`a11a379`（权限与上传加固）及随后的演示视频场次更新提交（`git log --oneline -3` 可见），均已推送到 `origin/main`；工作区里 `_handoff/backup_*` 和 `scratch/*` 是未跟踪的本机材料，不要提交。
- 本地服务：`127.0.0.1:8103` 已重启并加载本轮代码，日志在 `scratch/fair_8103.log`。启动方式：
  ```bash
  (python -X utf8 ent_tools/fair_server.py --host 127.0.0.1 --8103 > scratch/fair_8103.log 2>&1 & echo started $!)
  ```
  （实际命令用 `--port 8103`；找 PID：`netstat -ano | grep ':8103'`，停旧进程：`taskkill //PID <pid> //F`。）
- 全量测试基线：`python -X utf8 -m pytest -q` → **8 failed, 515 passed, 1 skipped**。8 条存量红测见第 6 节，不是本轮引入的。
- **唯一硬阻塞**：WorkBuddy 托管（线上远程服务）仍是旧代码，发布动作需要人在 WorkBuddy 桌面里点；详见第 2 节。二维码/APK 链接不用换。

### 1. 本轮（2026-12-15）实际改动（提交 `a11a379`）

1. **审核页角色门禁**
   - `GET /review`、`/review.html`：未登录仍返回页面（页内提示登录）；已登录但不是 reviewer/maintainer/admin 的用户 302 回 `/`；reviewer/maintainer/admin 正常进入。
   - 路由顺序修正：审核页、测试记录页的显式门禁放在通用 `demo/*.html` 静态路由**之前**，避免 `.html` 路径绕过（本轮发现并修复的漏洞）。
   - `/api/auth/me` 增补 `"reviewer": auth_srv.is_reviewer(u)`，前端 `demo/review.html` 启动时检查 `me.reviewer`，无权限显示「当前账号没有审核权限。」并隐藏应用主体；列表接口返回 401/403 时也切到门禁提示。
   - `demo/portal.html` 侧栏新增「审核台」按钮（`#btn-review`），只对 reviewer / maintainer / admin 显示，点击进入 `/review`；账号副标题对 reviewer 显示「审核员」。
   - 接口 `similar-events`、`coverage` 状态码区分：未登录 401，已登录非审核员 403。

2. **测试记录页与接口收紧为维护者权限**
   - `/tests`、`/tests.html` 以及 `GET /api/fair/test-list`、`GET /api/fair/test-detail`、`POST /api/fair/test-delete` 现在都要求 `_maint_user()`（maintainer/admin）；匿名/学生/审核员会被 302 或 401/403。
   - `POST /api/fair/test-save` **保持公开**：报告页底部「结束使用」按钮仍由学生端保存测试快照，不能误删这个能力。
   - 副作用：`report.js` 里学生端仍能看到「查看测试记录 →」链接，点进去会被 302 回首页。若下一轮觉得体验不好，可在 `report.js` 里按角色隐藏这些链接（需要把 `_me` 的角色传入报告渲染，当前没做）。

3. **现场照片上传加固**（`ent_tools/fair_server.py`）
   - 新增 `_sniff_image_ext(data)`：按文件头识别 JPG / PNG / GIF / WebP / BMP，未知类型直接 400（「只支持 JPG / PNG / WebP / GIF / BMP 照片。」），不信任用户传的扩展名与 MIME。
   - 落盘文件名中的扩展名改为内容识别结果，词干清洗并截断到 40 字符，保留中文；未知文件头不会落盘。
   - 校验失败不再留下孤儿照片：先完成字段/名单/画像校验，全部通过后才写照片文件（之前 multipart 分支会先落盘再拒绝，已修）。
   - 长度限制：`company ≤ 120` 字符、`raw_text ≤ 4000` 字符（超出 400）；照片上限仍是 8 MB。
   - OCR 线程拿的是已通过文件头校验的原始字节，仍为每次上传起一个后台线程（尚无串行队列/每日配额）。

4. **测试**
   - 新增 `ent_tools/tests/test_review_access_and_upload.py`（13 条）：图片魔数识别与拒绝、扩展名来自内容、中文词干与长度边界；`/api/auth/me` 的 reviewer 标记；`/review` 与 `/review.html` 门禁；`/tests` 与 test-list/detail/delete 权限；similar/coverage 的 401/403；非图片上传 400 且不落盘；名单/画像拒绝时不落孤儿照片；合法 PNG 上传 201 并触发 OCR；文本长度限制；portal 审核入口静态检查。
   - 定向回归：`python -X utf8 -m pytest -q ent_tools/tests/test_review_access_and_upload.py ent_tools/tests/test_site_flow.py ent_tools/tests/test_user_marks.py` → **28 passed**。
   - 本机 8103 匿名冒烟：`/portal.html` 200、`/review` 与 `/review.html` 200、`/tests` 与 `/tests.html` 302→`/`、`/api/auth/me` 401、`/api/fair/test-list` 401、`/api/fair/site-records` 401、`similar-events` / `coverage` 401、`/api/fair/users` 401；portal 里 `id="btn-review"` 存在；两个改动页面的内联脚本 `node --check` 通过。
   - **未做**：本轮没有用真实登录账号在浏览器里复测审核员/维护者视角（本地库里有维护者账号，但没去猜/取密码）；权限逻辑由单测 mock 覆盖，下一轮建议登录后实测一次。

### 1.1 演示视频场次与跨场「排除已去/已投递」（追加提交）

用于用户要求的演示：「去过投过 X 企业了，换个双选会它又来了，而且排在前面，可以点排除已去排掉它」。

- 演示账号：`demo_chem`（学生，昵称化学演示同学，南京大学 化学，`user_id=u_64ed2d670840`）；密码只写在未跟踪的 `scratch/demo_cross_event_runbook.md` 与 `scratch/seed_demo_cross_event.py` 里，**不要提交进 git**。
- 画像：克隆现有化学画像 `FAIR-AA83ZZHH`（意向岗位工艺工程师/实验室技术员/研发工程师/合成研究员/分析测试岗/化验/质检岗，权重城市 17 / 行业地位 48 / 成长 35），分别保存到两个场次。
- 目标企业 X：**南京诺尔曼生物技术股份有限公司**。
- 场次一 `FAIR-20261010` 南京理工大学2027届毕业生秋季大型双选会，2026-10-10 09:00–12:00，南京理工大学体育中心；名单来自江苏24365 / 91job 公开参会企业（zphid `1000000000080911`），301 家；榜单 5 家：诺尔曼 #1（39.8）、福建海创光电 #2（75.1）、中天科技 #3（52.7）、南京昀光 #4（50.3）、南通海星 #5（48.9）。诺尔曼展位 `体育中心-240`。
- 场次二 `FAIR-20261016` 南京航空航天大学2026年秋季大型双选会（10月16日），2026-10-16 10:00–15:00，南京航空航天大学将军路校区；名单来自江苏24365 / 91job 公开参会企业（zphid `1000000000081137`），342 条 / 去重 341 家；榜单 8 家：诺尔曼 #1（39.8）、江苏菲沃泰纳米科技 #2（17.0）、烟台睿创微纳 #3（82.3）、福建海创光电 #4（75.1）、中天科技 #5（52.7）、南京昀光 #6（50.3）、南通海星 #7（48.9）、南京泛成生物 #8（15.3）。91job 本场名单里诺尔曼展位为空（接口返回 `-`），页面按原数据展示。
- 场次侧：真实 NJU 场次 `FAIR-64U75QJ9` 保留；原虚构演示场次 `EV-43EAA960`、`EV-06E38FF7` 已从活库 events / fair_roster / user_profiles / fair_site_records 清理（`fair_catalog_mock.json` 里两条虚构目录仍保留给 `test_history_no_rank` 等既有测试使用），并在目录中追加了 `FAIR-20261010` / `FAIR-20261016` 两条真实场次（含起止时间、场馆、批次 2026秋季）。`roster_store.set_names(eid, names, meta=meta)` 写入了真实名单与展位/招聘人数 meta；`scratch/seed_demo_cross_event.py` 幂等，可重置演示账号、画像、名单、标记与预热缓存。
- 前端：`ent_tools/js/report.js` 的 `hideMarkBtnHtml` 按钮文案由「把已去去掉 / 把已投递去掉」改为用户口径「排除已去 / 排除已投递」；过滤仍只在 render 展示层，不改分数/名次。已重跑 `python -X utf8 -m ent_tools build` 更新 `demo/fair.html`、`demo/match.html`。
- 测试：`ent_tools/tests/test_user_marks.py` 同步断言文案；本轮定向回归 `python -X utf8 -m pytest -q ent_tools/tests/test_user_marks.py ent_tools/tests/test_history_no_rank.py ent_tools/tests/test_site_flow.py` → **26 passed**。
- 浏览器实测（8103，内置浏览器）：场次一推荐 5 家、诺尔曼 #1 → 点该企业「已去」「已投递」→ 切到场次二推荐 8 家、诺尔曼 #1 且带 ✓ 已去 / ✓ 已投递 → 点「排除已去」变推荐 7 家、诺尔曼消失、江苏菲沃泰纳米科技 #1（17.0）。测试后已清空演示账号标记与该浏览器 localStorage（`fair_hide_marks_v1` / `fair_user_marks_v1`）。
- 种子刷新：`careersafari.db.seed` 现为活库快照（users 2 / user_profiles 3 / events 3 / fair_roster 2053 / marks 0 / site_records 0 / sessions 0，已 `DELETE FROM auth_sessions` + `VACUUM`）；活库里的会话未动，仍保留 6 条本地会话。
- 本地演示卡：`scratch/demo_cross_event_runbook.md`（未跟踪），含账号、两个直达 URL、录屏点击顺序与复位方法；真实名单缓存 `scratch/demo_real_fairs_24365.json`（未跟踪，仅企业名/展位/招聘人数，不含联系电话）。

### 2. 线上远程服务与发布包（必须知道）

- WorkBuddy 托管地址：`https://careersafari-fair-v36.app.workbuddy.host/?sharecode=WBROTP3LSJ`
  - app：`wbapp_k5YXd17VQP7IvwVuQKmqAI`，python port 8102；
  - 启动命令口径：`FAIR_HOST=0.0.0.0 FAIR_PAYLOAD_FP_LOCK=1 python -X utf8 -m ent_tools serve`。
- **线上当前仍是旧代码**（截至本文件写完）：`/api/fair/health` 返回 `code_fp:"f83cc94e1f13"`、`version:7`、active `FAIR-RCU3T9ZL`；`/api/fair/notices`、`/api/fair/users` 仍是 404。而本地新代码的 `code_fp` 是 `197c768a4d73`（注意：`cache_guard.build_fp()` 不包含 `fair_server.py`，改接口/路由后必须重启服务，但指纹不会变，别拿指纹判断服务端路由是否更新）。
- 发布目录已同步好：`C:\Users\Lenovo\WorkBuddy\2026-11-10-14-22-26\_publish_careersafari_v36_new`
  - 零社前一轮从 `git archive` 重新铺过（排除 `.git` / `scratch` / 备份 / APK）；
  - 本轮又把 4 个改动文件同步进去了：`ent_tools/fair_server.py`、`demo/review.html`、`demo/portal.html`、`ent_tools/tests/test_review_access_and_upload.py`，sha256 与仓库一致，`py_compile` 通过；
  - 演示更新又同步了 `ent_tools/js/report.js`、`demo/fair.html`、`demo/match.html`、`ent_tools/tests/test_user_marks.py`、刷新后的 `careersafari.db.seed` 与不含 `auth_sessions` 的 `careersafari.db`、`fair_catalog_mock.json`，并复制了演示账号两份真实场次预热缓存 `ent_tools/data/payload/u_64ed2d670840__FAIR-20261010.json` 与 `u_64ed2d670840__FAIR-20261016.json`（旧的 `EV-*` 演示缓存已移出发布目录）；
  - `ent_tools/.env` 是原字节保留的，**不要读、不要打印、不要覆盖**；
  - 发布用 DB 副本已清空 `auth_sessions`，并保留了线上活跃画像 `FAIR-RCU3T9ZL` 作为第 47 行 `fair_profiles`；本地活库里有 3 个场次、46 个 `fair_profiles`、维护者角色账号；
  - 上一版发布目录备份在 `C:\Users\Lenovo\WorkBuddy\2026-11-10-14-22-26\_publish_careersafari_v36_new_bak_20261215`。
- **为什么没部署成功**：WorkBuddy 的部署能力是桌面内置工具（记录里叫 `workbuddy_sites_deploy`），Qoder 环境里没有暴露；WorkBuddy CLI 需要桌面登录态，没去提取凭据；Render 那条路没配。
  - 需要人做的事：打开 WorkBuddy，进入工作区 `C:\Users\Lenovo\WorkBuddy\2026-11-10-14-22-26`，对「双选会助手」执行发布/部署，让上面的 `_publish_careersafari_v36_new` 生效。
  - 发布后验收：
    ```bash
    curl -s https://careersafari-fair-v36.app.workbuddy.host/api/fair/health
    curl -s -o /dev/null -w '%{http_code}\n' https://careersafari-fair-v36.app.workbuddy.host/api/fair/notices
    curl -s -o /dev/null -w '%{http_code}\n' https://careersafari-fair-v36.app.workbuddy.host/api/fair/users
    ```
    期望 health 的 `code_fp` 为 `197c768a4d73`（版本号仍是 7），后两个由 404 变为 401（未登录）。
  - 远程 URL 不变，APK 无需重打；现有 APK：`C:/Users/Lenovo/WorkBuddy/2026-11-16-00-10-08/careersafari-apk/app/双选会助手_demo_20261215.apk`（1,656,648 bytes，sha256 `2a69d3e18637e7a0a6fc246acf34533ec891091bfca9b993f72d5f4f0f0e85f1`），内置页面与仓库构建产物哈希一致。

### 3. 现在系统长什么样（避免重复造）

- **四端工作台** `/` → `demo/portal.html`：学生/匿名只看画像采集 + 岗位匹配；维护者/管理员只看企业端；管理员额外有测试端/测试记录；审核员/维护者/管理员有「审核台」入口。
- **企业端** `/enterprises.html`：维护者名单导入、岗位上传、场次提醒消息、用户数据库（角色授予/修改）、南京双选会公告检索（手动触发，后台跑，结果缓存 `ent_tools/data/fair_notices_cache.json`）。
- **报告/采集端** `/fair.html`：构建产物，来自 `ent_tools/js/report.js` 等；**不要手改** `demo/fair.html`、`demo/match.html`，只跑 `python -X utf8 -m ent_tools build`（演示更新改按钮文案后已重跑 build 生成两份页面）。
- **审核页** `demo/review.html`：场次/状态筛选、相似场次、审核卡片（缩略图/原文/OCR 折叠/候选字段/事实框）、通过/拒绝、覆盖度表；只认 reviewer/maintainer/admin。
- **现场记录** `ent_tools/site_records.py`：`fair_site_records` 单表；本场 raw，赛后按字段审核进 `approved_facts_json`；历史只挂展示层，不进打分。原虚构 `EV-43EAA960` 的普洛药业演示记录已随虚构场次清理（现活库 0 条；海报 `demo/prev_fair.jpg` 静态资源仍在）。
- **OCR** `ent_tools/site_ocr.py`：优先 `VISION_*` 云端（未配置/未验证），失败回退本地 RapidOCR（装在 `D:\ana`，换机要重装）；只给候选字段，不自动通过。
- **学生联动**：`fair_messages`（维护者按场次发提醒，登录学生按场次增量拉取）、`fair_user_marks`（已去/已投递，跨场保留，只影响展示过滤）、`field_feedback`（现场薪酬，审核通过才展示）。
- **账号/角色** `ent_tools/auth_srv.py`：`ROLES=("student","reviewer","maintainer","admin")`；`is_reviewer` 含 reviewer/maintainer/admin；`is_maintainer` 含 maintainer/admin。
- **活库/种子**：活库 `ent_tools/data/careersafari.db`（gitignore）；种子 `ent_tools/data/careersafari.db.seed`（已跟踪，现含维护者 + 演示账号 `demo_chem`、3 份用户画像、3 个真实场次（两场 24365 演示场次 + 真实 NJU 场）、2 场真实演示名单 + NJU 及其历史副本名单；已删 `auth_sessions` 并 VACUUM）。刷新种子：对活库做 sqlite backup → `DELETE FROM auth_sessions` → `VACUUM`（记得关闭连接后再 `os.replace`，否则 Windows 会报文件占用）；不要把带会话/真实画像的整包快照发给别人。

### 4. 建议下一步（按优先级）

1. **让用户/在 WorkBuddy 里发布远程服务**，并跑第 2 节的验收 curl；这是当前唯一让线上吃到新功能/新权限的事。
   - 录屏演示直接按 `scratch/demo_cross_event_runbook.md` 用 `demo_chem` 登录，两场 `FAIR-20261010`（南理工 10-10）→ `FAIR-20261016`（南航 10-16），X 为南京诺尔曼生物技术股份有限公司。
2. **登录后实测三视角**：维护者（企业端/用户库/公告/审核台）、审核员（审核台可用、企业端 302 回首页、测试记录接口 403）、学生（`/review`、`/tests` 均回首页；页内测试记录链接体验决定是否隐藏）。
3. **决定是否把测试记录的「查看」链接从学生报告页隐藏**（当前 `/api/fair/test-save` 公开、查看接口维护者化，链接仍存在）。若做，最小改动是报告渲染时读取角色并条件输出 `endSessionBar`/`testSaveBox` 里的链接/历史区。
4. **待办池**（来自 `_handoff/P0_HANDOFF_20261214.md` 与 `docs/换机交接索引_20261212.md`）：
   - 学生端独立「上一场现场记录」证据面板（目前只在企业详情挂来源标签；覆盖度面板只在审核页）；
   - 真实场次目录：当前仍用 `fair_search.py` + `fair_catalog_mock.json` 的模拟目录；本轮只追加了 2 条 24365 真实演示场次（`FAIR-20261010` / `FAIR-20261016`）并保留既有 NJU 真实条目，91job 扫到的其余南京 169 场尚未正式入库/补岗位；
   - 上传后续加固：每展位照片上限、1600px 展示副本、OCR 串行队列、每日配额、照片清理/按日归档；
   - 真手机拍照上传实测（目前只桌面测过）、云端 `VISION_*` 路径验证；
   - 真 Web Push 通道选型与实装（现只有页内消息）；
   - 匿名 payload 是全局唯一一份，未按 `event_id` 分文件；
   - 旧数据 TODO：biz_fit 的 JD 证据/judge_v2、聚复补采 19 岗、诺尔曼研发/质量补采、睿创微纳未进榜、`is_bare_generic <=1 → ==0`、`_probe_ask.js` 并入门禁、biz_fit 缓存拆两层。
5. 8 条存量红测（见下）此前约定「不修、不碰排名/数据语义」；除非用户明确发话，不要为了变绿去改排序/匹配逻辑。

### 5. 已知红测（全量 `pytest` 的 8 failed，与基线一致）

1. `test_broad_intent_direction.py::BroadIntentFlood::test_user_reported_pairs_no_longer_hit`
2. `test_broad_intent_direction.py::SoftwareSoftlineGate::test_alignment_no_software_hits_for_pure_rd_intent`
3. `test_inferred_jobs.py::SourceBoundaryTests::test_no_directed_jobs_gets_filled`
4. `test_match_decision_contract.py::TestMatchDecisionContract::test_verify_is_a_question_not_a_reason`
5. `test_no_raw_sqlite.py::TestNoRawSqlite::test_budget_not_exceeded`（`auth_srv.py` / `build_verdicts.py` / `judge_v2.py` / `purge_infer_and_backfill_sal.py` 的裸连接预算登记）
6. `test_pro_map_parity.py::TestRecheckWithCode::test_out_blocks_named_direction_too`
7. `test_rank_tier.py::TestRankOrder::test_管培生排在有限对口之后`
8. `test_sector_fit.py::TestSortKey::test_细分能压过分数`

其中 1/2/3/4/6/7/8 涉及匹配/排序语义或数据/缓存，5 是历史脚本预算；本轮只做权限与上传安全，未动它们。

### 6. 硬约束（必须遵守）

- **`.env` 不可动**：不读、不打印、不复制其内容；不要把任何密钥/令牌/会话写进 git、日志、聊天。不要外发或打印 Codex `config.toml` 的 `experimental_bearer_token`。
- **构建产物不手改**：`demo/fair.html`、`demo/match.html` 只能通过 `python -X utf8 -m ent_tools build` 生成；改了 `ent_tools/js/report.js` 等源再构建。
- **Python 命令一律加 `-X utf8`**（Windows 控制台编码）。
- **角色可见性口径**：维护者只见企业端；学生/匿名只见采集/匹配；管理员可见全部；审核员可进审核台，不进企业端；`/tests` 与 test-list/detail/delete 只给 maintainer/admin。
- **前端文案**：只保留动作状态（正在匹配…/已记录/上传未成功，请重新提交），不解释内部原因，不放免责声明、模型名、字段名、审核编号；能避免的防卫性语句就避免；用户给的条数不要擅自发挥。
- **数据真实性**：不得给真实企业编薪资/住房/榜单/财务数据；没有来源写「待补充/未知」；每条线索必须有 `http` 来源 URL；不得把母公司/子公司数据冒充目标企业自身数据；不存/不打印 91job 名单里的个人联系方式。
- **隐私/快照**：测试记录（`test_sessions`）含学生画像快照，`fair_site_records` 含现场原文；不要整包外发。DeepSeek/旧快照里可能带账号、会话、画像，不要直接塞给队友。
- **Git**：不要 force、不要 reset、不要改写历史；提交前 `git -c core.quotepath=false status` 检查，别把 `scratch/*`、`_handoff/backup_*`、`.env`、活库提交进去；`.seed` 与构建产物按需提交。origin 用 SSH remote（HTTPS 被墙）。
- **不要两个代理同时写同一工作区**；改完给最小 diff 与复验命令。
- **与用户确认的边界**：动手前先判断是否影响已有演示口径；涉及排名/匹配语义、真实数据补采、对外发布或删除数据的操作，先说明并征求确认（用户本次挂机授权的是本地检查、低风险修复、测试与文档）。

### 7. 常用命令

```bash
# 全量测试（预期 8 failed, 515+ passed, 1 skipped）
python -X utf8 -m pytest -q

# 定向测试（本轮新增 + 周边）
python -X utf8 -m pytest -q ent_tools/tests/test_review_access_and_upload.py ent_tools/tests/test_site_flow.py ent_tools/tests/test_user_marks.py

# 重建报告页与 payload（改了前端源才需要）
python -X utf8 -m ent_tools build

# 本地服务（8103）重启
taskkill //PID <pid> //F
(python -X utf8 ent_tools/fair_server.py --host 127.0.0.1 --port 8103 > scratch/fair_8103.log 2>&1 & echo started $!)

# 匿名门禁冒烟
for u in /portal.html /review /review.html /tests /tests.html /api/auth/me /api/fair/test-list /api/fair/site-records /api/fair/users; do
  curl -s -o /dev/null -w "%{http_code} $u\n" "http://127.0.0.1:8103$u"
done

# 查看提交
git log --oneline -5
```

### 8. 文件索引

- 交接：`_handoff/HANDOFF_PROMPT_20261215.md`（本文件）、`_handoff/P0_HANDOFF_20261214.md`、`_handoff/PROMPT_FOR_GPT_20261214.md`、`_handoff/PROMPT_DATA_COLLECTION_20261214.md`、`docs/换机交接索引_20261212.md`
- 后端：`ent_tools/fair_server.py`（路由/权限/上传）、`ent_tools/auth_srv.py`（账号角色会话）、`ent_tools/site_records.py`、`ent_tools/site_ocr.py`、`ent_tools/site_review.py`、`ent_tools/fair_notices.py`、`ent_tools/fair_search.py`、`ent_tools/message_store.py`、`ent_tools/user_marks.py`、`ent_tools/cache_guard.py`
- 前端：`demo/portal.html`、`demo/enterprises.html`、`demo/review.html`、`demo/tests.html`、`demo/login.html`、`ent_tools/js/report.js`（构建产物 `demo/fair.html`、`demo/match.html`）
- 测试：`ent_tools/tests/test_review_access_and_upload.py` 等
- 发布：`_publish_careersafari_v36_new`（仓外）、APK（仓外，路径见第 2 节）
