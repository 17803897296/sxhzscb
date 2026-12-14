# 给 GPT 的复核提示词 · 2026-12-14

你可以直接使用下面的全文作为下一轮对话的输入。

---

## 一、背景与已确认口径

项目：`C:\Users\Lenovo\Documents\Qoder\2026-12-12\66b5293e\sxhzscb`（双选会助手 CareerSafari Fair）。目标是一周内把 A→E 演示流程跑通，**不假装闭环已经打通**：展示闭环概念、数据路径和软件条件，明确还差一次真实双选会。

已经确认、不要再推翻的口径：

1. 现场三小时只做记录（拍照 / 一句原文），**不做审核、不计分、不改排名**。
2. 审核在赛后离线做，按字段确认；不确定的字段宁可不批。
3. 下一场的信息收集，先搜同批次、同地点、同学校组的双选会，再复用上一场**已审核**的证据；证据只作线索，来源标日期，永远不能得出“这场还招/今年还这个价”。
4. 历史证据只能在排序完成后挂到展示层，**不能进入评分输入**。H08 不变量：同画像、同场次、同名单、同评分版本，有无历史，`score / rank / decision.state` 必须完全一致。
5. 前端必须简洁：严谨放后端；前端不放用户不需要的字；防卫性语句能避免就避免。
6. 场次隔离沿用 `event_id`：画像、名单、payload、报告页都用同一个场次标识，不按场次建物理库。

## 二、基线、备份和交接

- 原始基线：git commit `09841b6`（未 commit、未 push，git 不再动）。
- P0 基线：`_handoff/backup_20261214_p0/`，是删“现场回流/招不招”之前的原文件。
- 我这一轮的完成态快照：`_handoff/backup_20261214_site/`（含 MANIFEST、源码、审核页、构建页、payload、演示库）。浏览器已验收。
- 交接文档：`_handoff/P0_HANDOFF_20261214.md`（第 6、7 节是本轮改动与踩坑）。
- 回滚命令在交接文档第五节和 MANIFEST 里，已按文件列好。

## 三、我这一轮做了什么（以及为什么）

1. **一张表** `fair_site_records`（`ent_tools/site_records.py`，不建第二张事实表）：
   - 本场 raw：`kind=photo|note`、`raw_text`、`photo_path`、`review_status='raw'`；
   - 赛后审核：`approve(record_id, facts)` 把字段写进 `approved_facts_json`，`reject` 只改状态；
   - 跨场聚合：`history_map(exclude_fair_id)` 只取 approved，join `events` 拿场次名与日期；
   - `attach_history(rows, exclude)` 只加 `history` 键，不碰 `score/rank/decision.state`。

   理由：一张照片里城市可批、薪资看不清就不批，字段级 JSON 够用；两张表 + 审核后台这周做不完，也容易把“证据”和“结论”混在一起。

2. **接口** `POST /api/fair/site-record`（`ent_tools/fair_server.py`）：
   - multipart：`event_id/fair_id`、`company`、`raw_text`、首个文件（≤8 MB）；也接受 JSON 只存文字；
   - 照片落 `ent_tools/data/site_photos/`，文件名时间戳+md5 前缀；
   - 缺企业名、照片和原文都空时 400。
   - 注意：`cache_guard.build_fp()` 不包含 `fair_server.py`，改接口必须重启服务，否则新路由 404（本轮实测踩到）。

3. **前端**（`ent_tools/js/report.js`，构建生成页面，不手改 HTML）：
   - 详情页“拍照记录”按钮 + 表单（照片/一句原文），成功后提示“已记录，赛后审核。”；
   - 提示挂在 `#mres` 之外的 toast 上——写 `#mres` 会触发 MutationObserver 重绘，提示 0.7 秒内被整块重建抹掉（实测）；
   - 详情页“上一场现场记录”块：只展示 approved 字段，来源标场次名+日期；
   - 前端再按当前 `fairEventId()` 过滤一次：匿名演示 payload 是全局唯一一份（服务端匿名分支忽略 `event_id`），不加这层会把本场记录当“上一场”。

4. **H08 测试** `ent_tools/tests/test_history_no_rank.py`：临时库造 raw → 构建前后 `score/rank/decision.state` 元组相等；批准后历史挂到目标企业；本场被排除。`1 passed`。

5. **演示数据**：`scratch/seed_site_history.py` 在 `EV-43EAA960`（2026-12-06）给普洛药业写一条 approved 记录（薪资 9000–11000 / 住宿 / 作息），`--clear` 清除；海报 `demo/prev_fair.jpg` 是虚构生成图。

6. **文档**：演练卡 D/E 和验收清单第 7/8/9 项已从“待审 60%→90%”改成“现场 raw、赛后审核、下一场来源标签”。

7. **审核页** `demo/review.html`（`/review`、`/review.html`，需登录）：场次/状态筛选、相似场次列表（带已审核复用条数）、审核卡片（照片缩略图、原文、OCR 折叠区、候选字段 chips、事实 textarea 预填）、通过/拒绝、覆盖度表（只统计 approved）；OCR pending 时 3 秒轮询刷新；数据用 `textContent` 插入。登录门禁带 3×400ms 重试，规避内置浏览器首屏 `/api/auth/me` 偶发 401。

8. **接口**（`fair_server.py`，除 `site-record` 外均需登录）：
   - `POST /api/fair/site-review`（action=approve/reject，facts 字符串由 `site_review.parse_facts` 解析）；
   - `GET /api/fair/site-records`、`GET /api/fair/site-photo`（路径白名单 `SITE_PHOTOS` 或 `demo/`）；
   - `GET /api/fair/similar-events`、`GET /api/fair/coverage`。

9. **OCR 管线** `site_ocr.py`：先走 `resume_parse.ocr_image(data, prompt=...)`（`VISION_*` 云端）；未配置或失败时回退**本地 RapidOCR**（`rapidocr-onnxruntime`，离线、图片不外发），方法标 `rapidocr-local`；两者都不可用才返回空文本。本地路径**不压原图**（上限 4800），大图切 1600 块、240 重叠，识别后按行列合并并去除重叠区近似重复行，保住手机原图的小字。后台线程识别，写 `ocr_text` + `pending/done/failed`，只产出候选字段，**绝不自动通过**。

10. **同批次/同地点/同校检索** `fair_search.py` + `data/fair_catalog_mock.json`：同批次 +3、同城 +2、同校 +2、已办 +1，附已审核记录/企业数；未知场次返回 `ok=False`。目录是 mock，只用于跑通交互。

11. **覆盖度** `site_records.coverage(fair_id)`：只聚 approved 字段，raw/rejected 不计。

12. **UI 兼容修复**：补回 GPT 改版时丢掉的 `#mres .d-sec` 三条样式（影响“差在哪一项/现场问这几句”），从归档页恢复。

13. **清理**：所有测试探针（2 条记录、探针账号及会话、照片、`scratch/probe_*`）已删除；库里只留演示用 `SR-20261214004505-f63f58`。

## 四、已验证 / 未验证

已验证（内置浏览器 + 接口 + 测试）：

- 文字保存 201、照片上传 201、照片落盘、表单关闭、toast 正确；
- 12-06 查看 C1 无“上一场现场记录”，12-20 查看出现 12-06 三条来源；
- 审核页登录后可加载待审列表、通过/拒绝均 200 并落库；拒绝后该记录从覆盖度消失；
- 照片上传后 OCR `pending→done`（本地回退，大字海报 355–446 字）、大字海报可抽出“工作地”候选；
- 照片接口带 cookie 200（image/png）、无 cookie 401；`site-records/coverage/similar-events` 均需登录；
- 控制台仅未登录 `/api/auth/me` 的预期 401，无 JS 报错；
- 定向回归：`62 passed, 2 failed`。两条为存量问题，未修：
  - `test_match_decision_contract::test_verify_is_a_question_not_a_reason`（普洛药业少一条 verify 问句，数据/缓存侧）；
  - `test_no_raw_sqlite::test_budget_not_exceeded`（`auth_srv.py` 等既有文件裸 `sqlite3.connect` 超预算）。
- 构建：`python -X utf8 ent_tools/build_fair_page.py` 通过，`node --check` 通过。

未验证 / 明确没做：

- 真实手机（安卓 Chrome / iPhone 主屏幕）上的拍照与上传，只在桌面内置浏览器测过；
- 云端视觉（`VISION_*`）没有配置，未验证；本地回退依赖新装的 `rapidocr-onnxruntime`（装在 `D:\ana`），换机器要重装。本机只拿到聊天转存的 ~100 KB 缩略图（原图 4.4 MB），分块/不压图已就绪但**还没用原图实测**；长边 3000+ 的海报约 9 块、CPU 约 40 秒。
- 审核页没有角色区分，任何登录用户都能审核；`site-record` 接口仍无登录校验、频率限制、图片魔数校验（只限大小）；
- `fair_search` 的场次目录是 mock（南大/东南/南农/南邮/南理工等虚构项），不是真实双选会数据；
- 内置浏览器对 fetch 发起的 Set-Cookie 不持久，登录需走表单；页面 GET 偶发 401（`/api/auth/me` 同时 200），curl 带 cookie 验证服务端正常，判断为 webview 会话竞态，未深究；
- 上传侧加固（每展位限 3 张、1600 px 展示副本、OCR 串行队列、魔数/像素校验、每日限额、按日归档）已经讨论定稿但**故意未实装**（现阶段演示用不到），只作为答辩预案；当前仍是 8 MB 上限、匿名可传；
- 匿名 payload 仍未按场次分文件，场次切换对匿名榜单没有数据层影响；
- 真 Web Push 没做（GPT 已有起头，按要求没碰）；推送通道的国内选型（FCM → uniCloud 等）仍待讨论。

## 五、请你先讨论，不要直接改代码

请先逐条回复“同意 / 反对 / 要改”，说明理由；达成共识后再动代码。请特别判断：

1. 历史证据只挂展示层、H08 只比 `score/rank/decision.state`，口径够不够？`questions/source` 是否也应做“有无历史一致”的对照？
2. 匿名 payload 是全局唯一一份，靠前端按 `fairEventId()` 过滤历史，是否够严谨？是否应改成匿名也按 `event_id` 分文件（会带来构建成本与缓存失效问题）？
3. `fair_site_records` 一张表 + `approved_facts_json`，字段级审核是否够？要不要给每个字段加 `status`（approved/rejected/partial）而不是只存通过项？现在的 `reject` 是整条拒绝，不能“只批城市、不批薪资”——这是当前最大的粒度缺口。
4. 审核权限：现在任何登录用户都能调 `site-review`，没有管理员角色；`site-record` 仍匿名可写、无频率/类型校验。演示可接受吗？正式跑最小要加什么？
5. OCR 现在有本地回退（RapidOCR，离线、图片不外发），云端 `VISION_*` 没配。这个顺序（云端优先、本地兜底、只给候选）对不对？本地对密集小字不够准，是否值得配云端视觉（如 GLM-4V）？审核页是否应强制“看过 OCR/照片”才能通过？
6. `fair_search` 用 mock 目录跑通交互，可接受吗？真实“同批次、同地点、同学校组”数据从哪来（省级就业网/学校就业办/人工录入），要不要先做人工维护的 JSON？
7. 照片落 `ent_tools/data/site_photos/`，备份/清理策略怎么定？演示库要不要跟照片一起归档（当前快照只含 `demo/prev_fair.jpg`）？
8. 现有“记录现场答案”（field_feedback，薪资）和“拍照记录”（raw）两个入口是否重复？合并还是保留？
9. 下一轮优先级：推送（GPT 已有起头）/ 真实场次目录 / 审核权限与字段状态 / 前端文案减法，先做哪个？

## 六、达成共识后的基线选择

- 觉得方向对、在我基础上改：用当前工作区，以 `_handoff/backup_20261214_site/` 为我的状态快照，给我最小 diff（文件+行号）。
- 觉得这一轮要整体回滚：以 `_handoff/backup_20261214_p0/` 或 git `09841b6` 为基线，说明推翻哪几个文件、为什么。
- 觉得在你基础上改好过重写，就在 `backup_20261214_site` 上改；觉得回滚重写更好就重写，但要说明依据。

## 七、硬约束（必须遵守）

- 不要 commit、不要 push、不要 force、不要 reset；git 不再动。
- 不要动 `.env`；不读、不打印、不复制 `.env` 内容；不要外发或打印 Codex `config.toml` 的 `experimental_bearer_token`。
- 不要手改 `demo/fair.html` / `demo/match.html`，只跑构建脚本。
- 不要修那 10 个存量红测；本轮涉及的两条已知失败也不在修复范围。
- Python 命令一律加 `-X utf8`。
- 不要让两个代理同时写同一工作区。
- 先讨论、后改代码；改完给最小 diff 和复验命令。
