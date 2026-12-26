# Changelog

> 规则：CHANGELOG 条目 = 提交信息，每次提交在对应版本段追加一行 `hash 提交信息`，提交信息用 caveman 风格。
> 版本号（唯一来源 `src/reqman/config.py` 的 `VERSION`，校验工具 `scripts/bump_version.py`）：
> - **第一位（主版本）**：仅用户决定
> - **第二位（大功能）**：大功能改动前提示用户确认
> - **第三位（小版本）**：每次提交自动 +1

## [3.10.13] - Unreleased

- feat: 改版记录并入操作日志；AMRO 版本检查检测到工卡改版并提交版本/改版字段时写 `revise` 审计日志，记录编写日期、改版原因、修订内容的旧值与新值；普通查询启动、失败和进度轮询不写操作日志
- feat: 操作日志支持按操作类型（含作废、恢复、改版）、目标类型、变更字段和日期筛选；移除关键词搜索；人工操作日志展示变更字段名，改版日志展示完整旧值 → 新值；日志保留上限由 500 提升至 1000
- feat/fix: 工作包同机号+同描述身份的导入/重传需确认覆盖，新日期版本生成新的本地 `package_id`、AMRO `REVNR` 保持不变；工作包容量上限调整为 20，超量自动清理最老已有包；过期清理、手动删除和覆盖替换统一清理报告、状态文件与内存查询状态，并补充孤儿产物对账
- feat: 工作包列表点击打开预览时按最新本地数据自动重新匹配并保存；移除手动「重新匹配」按钮与 `/rematch` API，导出使用本次预览匹配快照；工卡改版清单仍由独立 AMRO 版本检查生成
- feat: 全量/逐包版本检查已有成功改版清单时，重复点击先提示上次完成时间；取消不检查、不自动下载，确认后才重新执行，逐包最新报告按现有固定文件名覆盖
- fix: 公共确认框取消按钮现在会关闭弹窗并返回取消结果，修复删除、覆盖、版本检查等确认弹窗取消无响应的问题
- fix: AMRO 材料号导出增强登录 frame 检测、菜单加载等待与失败诊断，减少冷启动/慢加载下的件号库存管理点击超时误报
- chore: 服务器备份统一为每日 00:00 执行、保留 7 天，备份后 gzip 校验；`.bak` 明确为原子写自愈副本，不按历史备份清理
- chore: AMRO 请求 UA 跟随应用版本，独立登录/诊断脚本同步发布版本；AMRO 审计 JSONL 按 10MB 轮转并保留 5 份、不记录 Cookie；后台 AMRO 异常对外返回通用提示，详细异常保留服务端日志
- feat: 新增无敏感信息的 `/healthz` 存活探针；补充工作包 AMRO 字段转义、确认弹窗文本节点和前端安全回归测试
- docs: README、站内操作说明、服务器说明与 agent.md 同步操作日志、改版审计、筛选方式、备份、健康检查和文档维护矩阵
- test: 补充改版日志写入、变更字段筛选、日志页面渲染、日志上限、孤儿产物、健康检查与前端安全测试

## [3.10.12] - Unreleased

- fix: 配置工具包补打包 amro_material.py 与 toolkit_version.txt；本地工具按日期版本上报并在页头提示更新；AMRO 已登录成功不再显示重复长提示；清理 start.bat/start.sh 旧 V3.x 硬编码横幅，启动只显示当前应用版本
- feat: 参考手册新增「材料号」类型（MAT，手工录入 CP 号，不做自动识别/PDF 抽取）；本机导出在 AMRO 件号库存管理按 A320 查询并截图随组输出，未登录 AMRO 时跳过材料号并提示先登录，不使用持久化 AMRO 配置；worklist 仅对本机导出工具在有现存会话时下发一次性内存 cookies
- feat: 特检开工构型卡 `GX-TJ` 与机体 `GX-JT`、电子 `GX-DZ` 同为固定 GX 构型，`_pick_gx_items` 默认随所有工作包匹配（不按机型写特殊判断；缺卡/作废自动跳过）；`GX-TJ` 以 category=特检、is_gx 进入 matched，特检专业手册导出/计数自然包含其 3 条开工构型手册，V2500/CFM 暂无独立特检构型编码
- feat: PW 发动机 IPC/PIPC 导出适配：`manual_chapter` 新增 `is_pw_engine`、PIPC 固定目录常量（`PW1127G-JM · PRATT WHITNEY`）与结果卡识别/选卡纯函数；`/generate/manuals-worklist` 下发 `engine`；本机工具 `export_category → _worker → _export_one → search_document` 透传发动机型号，PW 的 IPC 结果接受 PIPC 标识并优先选择 PIPC / PW ENGINE 卡，V2500/CFM 维持原流程
- docs: 站内操作说明补充特检 GX-TJ 默认匹配与 PW IPC/PIPC 自动进入普惠目录；README 同步开工构型与 AirNavX 导出说明（输出仍为桌面文件夹、不打包 ZIP）
- test: 更新/新增 GX-TJ 固定匹配与特检手册聚合、PW/PIPC 选卡纯函数、worklist engine 字段等用例

## [3.10.11] - 2026-12-19

- feat: 站内新增「操作说明」页面（`/guide`）+ 侧栏左上品牌「ReqMan 定检准备系统」下新增「操作说明」按钮（全站可见、当前页高亮；不占用 `.side-link` 菜单计数）
  - 页面顺序：**页首置顶「先做这一步：首次配置工具包」**（工具包配置优先说）→ 使用流程速览 → **参考手册（录入 → 首次配置 → 导出）** → **工具 / 航材清单（导出借用清单）** → **数据查看与编辑（基础操作）** → 一页速查 & 常见问题
  - 口径：工作包导入以 **从 AMRO 直接查询并导入为主**，上传工作清单为备用；两种方式导入后均需点「重新匹配」；参考手册输出为**桌面文件夹（不打包 ZIP）**，含 `_manifest.csv` / `_failed.log` / `_error_<标题>.png` / `{标题}_附件/`
  - 只写操作与使用流程，不写实现细节；页首工具包配置与参考手册「首次配置」复用同一 `_toolkit_setup.html`，避免文案漂移
- feat: 说明页随版本/配置自动更新：版本徽标取 `config.VERSION`；使用类型取 `config.USAGE_TYPES`；参考手册四类型及示例取 `manual_chapter.TYPE_LABEL` / `TYPE_PLACEHOLDER`（请求时读取，升版或改配置后页面自动同步，不手写死）
- docs: `agent.md` 增加操作说明维护约定；README 补入口说明，并修正参考手册导出过时表述（统一「配置工具包」；输出为桌面文件夹、不打包 ZIP）
- test: 新增 `tests/integration/test_guide_page.py`（模块顺序 / 工具包置顶 / AMRO 主流程 / 文件夹输出 / 动态版本、使用类型、手册类型 / 入口与高亮 / `.side-link` 仍 8 个）；e2e 新增操作说明入口、锚点、窄屏无溢出用例，`test_side_nav_layout` 补入口断言

## [3.10.10] - 2026-12-18

- **版本检查取数改为「唯一权威来源 + 统一过滤 + 失败即整体失败」，删除全部回退/换源**：
  - 所有工卡查询统一过滤：**先 `fleet=A320` 机队过滤，再 `status=ISSUED`（发布状态=已发布）+ `jcStatus=Y`（有效，页面隐藏域）**。FLA（`TD_JC_NRCJC_LIST`）与 QEC/ER（`TD_JC_ALL_QECJC_LIST`）原先只带 fleet，本次补上已发布过滤（实测 2026-12-18：NRCJC 8526→358、QECJC 857→59；SMJC 687；EO 按卡号 1 条）
  - 定检 CSC=`TD_JC_SMJC_LIST` 全量、飞机维护 FLA=`TD_JC_NRCJC_LIST` 全量、QEC/ER=`TD_JC_ALL_QECJC_LIST` 全量、EO=`TD_JC_ALL_EOJC_LIST` 按卡号过滤（`fleet=A320`→`status=ISSUED`→`jcNo`），四族各自唯一来源
  - **删除所有回退**：移除 `_fallback_per_card` / `_fallback_list_then_entity` / `_get_smjc_row_by_list`；版本检查不再调用实体接口 `TD_JC_ALL_GET_ENTITY_BY_JCNO`（其实体对 EO/CSC 不返回改版字段，回退会把改版原因/修订内容当空写回，甚至清空已同步值）；删除全量失败 `except → 逐卡` 吞异常分支、FLA 白名单缺失静默逐卡分支
  - 新增 `VersionCheckError`：任一查询异常/结构异常/分页未拉全/EO 返回多条/AMRO 行 `WRITE_DATE` 为空 → 整体失败并中止（**不写库、不出改版清单、不写成功摘要**）；错误文案含阶段、接口、卡号、原因，并明确「未更新任何工卡、未生成改版清单」。`AmroSessionExpired` 原样透传
  - EO 按卡号查询：不再按 ARCHIVED/ISSUED 自行挑行（服务端已发布过滤后正常恰好 1 条有效记录）；0 条 → 已发布清单查无（待人工确认作废）；≥2 条或 `data` 非列表 → 整体失败，不取第一条
  - `_rev_fields` 严格按家族取唯一字段（CSC/FLA=`HIGHLIGHT`、EO/QEC=`SUPPLE_INFO`、原因统一 `REV_REASON`），去掉跨族字段借值；缺 `WRITE_DATE` 不再静默 `skip`
- **`fetch_all_pages` 完整性校验**（`connectors/amro.py`）：新增 `AmroFetchIncomplete`；`total>0` 却提前空页或耗尽 `max_pages` 仍未取满、`total==0` 却耗尽 `max_pages` 一律抛错，绝不返回部分行当全量（避免缺卡被误判查无作废，飞机同步/工作包导入同样受益）
- **逐包版本检查失败持久化**：失败时也写 `last_query_package_version.json`（`data.error`）；上传页刷新后常驻红色提示「上次检查工卡版本失败：…」，不再只有短暂 toast
- test: 新增/重写 53 项版本测试 + 4 项分页完整性测试 + 逐包失败持久化/页面提示集成测试（共 1038 项 + e2e 17 项通过）；用真实 AMRO 会话实测四族过滤与字段（`fleet+status+jcStatus` 组合、EO 按卡号唯一记录、临时库端到端 `check_cards_against_amro` + 改版清单生成）

## [3.10.9] - 2026-12-18

- feat: 工卡版本检查新增采集 **改版原因 + 修订内容**，随《工卡改版清单》输出；四类工卡字段来源不同（2026-12-18 实测）：
  - 定检 CSC `TD_JC_SMJC_LIST`：修订内容=`HIGHLIGHT`（列名「修订内容」），改版原因=`REV_REASON`
  - 飞机维护 FLA `TD_JC_NRCJC_LIST`：修订内容=`HIGHLIGHT`，改版原因=`REV_REASON`
  - EO `TD_JC_ALL_EOJC_LIST`：修订内容=`SUPPLE_INFO`（「补充信息」），改版原因=`REV_REASON`
  - QEC/ER `TD_JC_ALL_QECJC_LIST`：修订内容=`SUPPLE_INFO`（明细页标签「修订记录」），改版原因=`REV_REASON`
- fix: **EO 取数改走 EOJC 列表端点按卡号过滤**。原逐卡实体 `TD_JC_ALL_GET_ENTITY_BY_JCNO` 不返回 `SUPPLE_INFO`/`REV_REASON`（45 字段里没有），EO 的修订内容/改版原因永远为空。现统一先 `fleet=A320` 机队过滤，再 `jcNo` + `status=ISSUED` + `jcStatus=Y` 过滤并精确匹配 `JC_NO`（`jcNo` 是模糊过滤，且同卡号有 `ARCHIVED` 旧版带脏 `SUPPLE_INFO`）；查不到回退实体，不误判查无。CSC 全量失败回退同样优先 SMJC 列表按卡号过滤（带两字段）再兜底实体
- feat: 《工卡改版清单》每个单元格改为 **5 个内容段**：原 3 段（工卡号 / 工卡名称 / 标记行）不变，追加 `改版原因：…`、`修订内容：…` 两段（统一黑字；第 3 段标记行配色不变）。空值也输出空标签行；改版/新增/作废条目统一 5 段；**不按工卡组聚合、不去重**（每张改版工卡各自一条，文本完全相同也各自输出）
- feat: 新增两行按现有列宽（24 汉字/行）**最多各占 2 个显示行**：超出截断为 42 字 + `…`（值内换行先折叠为空格）；工卡名称仍完整输出、自动换行不截断；行高按 5 段折行数计算
- feat: 工卡记录新增 `revision_reason`（改版原因）、`revision_content`（修订内容）两字段，由版本检查自动同步（`bulk_update(log=False, touch=False)`，不改日志/编辑时间）；显示在**详情弹窗**、**编辑页**（只读 textarea，不参与提交）、**作废工卡页编辑弹窗**
- test: 新增四族 `_rev_fields` 映射/清洗、版本检查写入两字段、EO 列表过滤（含 ARCHIVED 脏行/回退实体）、改版清单 5 段/空值/2 行截断/换行折叠/不去重/长名称不截断、详情与编辑页展示契约等用例；同步更新既有 3 段断言

## [3.10.8] - 2026-12-18

- perf: **默认 `pytest` 从 130s 降到约 50s**
  - coverage 从 `addopts` 移出改为按需（它是最大开销：47s → 76s，含覆盖率时整套 130s）；
    CI 里显式 `pytest --cov=reqman` 保留度量，本地默认不付这个代价
  - `tests/performance/test_concurrent.py` 的 `bulk_store` 由函数作用域改为**类作用域**：
    三个只读用例共享一次 200 条造数，setup 由 3×5s 降为 1×5s（省约 10s，原占整套近 1/3）
- test: 删除 **16 项重复/无独立价值**的用例（覆盖率仍为 85%，确认删掉的是冗余断言）
  - `test_view_edit_flow`：日志页委托 2 项、底部按钮 2 项 —— 与 `test_detail_unified`
    的 `PAGES` 参数化（含 logs.html，函数清单更全）及 footer 断言完全重复
  - `test_pnr_ipc_manual`：`test_type_registered`、`test_no_pattern_mechanism` ——
    与 `test_manuals_export::test_python_is_the_source`（全类型单一来源）重复
  - `test_manuals_export`：`test_retry_attempts_three`（与 `test_retries_search_on_transient_failure` 同断言）、
    `test_cli_default_concurrency_is_two`（与签名默认值断言重复）
  - `test_reference_copy`：13 → 5，删掉纯文案快照断言（标题/提示文案/字段清单），
    行为正确性交由 e2e 真实浏览器验证；保留「不会退回追加」「三表都替换」「复选框同步」三条护栏
  - `test_pnr_manual`：去掉与单一来源测试重复的 3 行断言，只留件号特有占位文案
- ci: CI 的测试步骤改为 `pytest --cov=reqman --cov-report=term-missing`（原依赖 addopts 里的 coverage）
- docs: README 新增「测试」章节，按日常回归 / 覆盖率 / e2e / 性能四类给出命令与耗时，
  并说明 e2e **必须单独进程**：它依赖 Playwright 事件循环，与业务测试的 `asyncio.run()`
  同进程会抛 `RuntimeError: asyncio.run() cannot be called from a running event loop`
  （实测混合运行会让 65 项无关测试失败）；该约束同时写入 `tests/e2e/conftest.py` 顶部

## [3.10.7] - 2026-12-13

- test: 修复 5 项长期失败的 e2e 测试（均因测试滞后于 v3.10.1~3.10.5 的 UI 演进，非产品缺陷）：
  - `test_edit_card_popup`、`test_validation_toasts`：列表行内联编辑按钮已于 v3.10.1 移除，改为「行点击 → 查看弹窗 → 编辑」链路
  - `test_card_id_correct`：内嵌 `var cards` 已于 v3.10.2 移除，改为验证「行的 data-id → 详情 → 编辑 URL 为 /card/<id>/edit」
  - `test_header_amro_login_trio`、`test_side_nav_layout`：配置包链接由 `/inventory/setup-package`「下载登录配置包」迁为 `/toolkit/setup-package`「配置工具包」
- test: 顺带修一处交互顺序问题——场景 1 结束后详情弹窗仍开在列表页，遮罩导致后续「新增工卡」按钮不可点
- chore: e2e 套件由「12 通过 / 5 失败、耗时 6 分钟+」恢复为 **17 项全通过、26 秒**，重新可用于回归门禁

## [3.10.6] - 2026-12-13

- feat: 「引用工具/航材数据」改为**「引用工卡数据」**——选中来源工卡后，用它的**工具、航材、参考手册**三份清单**替换**当前工卡/工卡组的三张表；其余数据（工卡号、名称、专业、工卡类型、提醒类型、编写日期、备注/说明、工卡组绑定）全部保持不变
- fix: 旧实现只**追加**工具/航材，会重复且**完全不复制参考手册**；现改为先清空再按来源重建三张表，行数与来源一致
- fix: 复制后自动同步「无工具/无航材」复选框（有数据取消勾选、无数据勾选），避免保存时报「请添加工具或确认无工具」
- improve: 引用结果列表显示三类数量（新增 `manuals_count`）；确认弹窗明确列出三表数量并提示「当前内容会被清空，其他数据保持不变」
- test: 新增 13 项模板/JS 契约测试（覆盖式语义、三表替换、复选框同步、不得改动其他字段）；`/card/reference-search` 增加三类数量断言；e2e 改为验证「先塞脏行 → 引用后行数仍等于来源」
- test: 修正 e2e 中「工卡组编辑入口」的过时定位方式（v3.10.1 起列表行不再有行内编辑按钮，改用行上的 `data-id`）

## [3.10.5] - 2026-12-13

- fix: 并发导出偶发「个别手册搜索失败」——根因是 `search_document` 等待固定 30s 且失败只做整页重载，单份最坏 60s 才判失败；并发下页面间歇性卡顿概率上升，两次尝试都超时就判失败。实测同一批 6 份：并发 1 为 6/6（20s）、并发 2 为 6/6（46s，两份各含 30s 卡顿）、并发 3 为 5/6 与 2/6
- perf: 搜索改为**阶段化 + 15s 超时**（正常搜索仅 1-2s），并给失败加阶段名（搜索页加载失败 / 搜索框未出现 / 搜索无结果 / 首条结果不匹配 / 文档页未就绪），不再所有失败都报同一句「搜索无结果」
- perf: 单份重试由 2 次升为 **3 次**，且区分恢复方式——搜索阶段失败**原地重搜**（省掉整页重载与 SPA 重新引导），文档阶段失败才重载；退避 0.5s / 1.5s。单份最坏耗时 60s → 约 45s
- fix（安全）: `wait_task_ready` 检测到登录弹窗时抛的是 `SystemExit`，而它不是 `Exception` 子类，会绕过 `_export_one` / `_worker` / `export_category` / `main()` 全部兜底，导致该线程剩余任务从 manifest 中**静默消失**。改为 `RuntimeError`；`main()` 兜底扩到 `BaseException`，保证任何情况下都写出 manifest
- chore: 默认并发 **3 → 2**（函数默认值、`--concurrency` 默认与帮助文案、README 同步）。实测修复后 8 份任务：并发 1 约 62s、并发 2 约 28s、并发 3 约 19s，均 0 失败；默认取 2 兼顾速度与本机资源（本机可用内存约 4GB，每个无头浏览器约 300-400MB）
- test: 新增 11 项搜索韧性测试（阶段名、15s 超时、`reload=False` 不导航、3 次重试、`SystemExit`→`RuntimeError`、并发默认值、`BaseException` 兜底）

## [3.10.4] - 2026-12-13

- fix: AMM 章节号校验过严，`27-50-00-866-008-A01` 这类「字母+序号」后缀无法通过——原正则要求末段单个字母。实测该编号在 AirNavX 中真实存在且能正常搜索导出（132KB PDF），问题只在校验层
- refactor: 四类参考手册校验统一为**基本校验**（非空、长度 3-50、无控制字符、至少含一个字母或数字），不再限定具体格式。采样 48 个真实编号确认末段形态有 A / B / A01 等；`detect_type` 自动识别同步放宽，A01 可识别为 AMM
- fix（重要）: 件号/互换性「经常无法保存」——模板宏对无 pattern 的类型渲染出 `pattern=""`，浏览器把空 pattern 视为「只允许空串」，导致含件号/互换性行的卡片整表 `checkValidity()` 恒为 False、永远无法提交（切换成 AMM 再切回来之所以有效，是因为 JS 会 `removeAttribute`）。**彻底移除前端 pattern 机制**（`HTML_PATTERN`、`manual_pattern`、宏的 `pattern` 属性、`reportValidity`），从源头消除该类缺陷
- refactor: `reqmanSyncManualPattern` → `reqmanSyncManualMeta`（只剩提示同步职责），`base.html` 元数据不再含 `pattern` 字段
- improve: `normalize_chapter` 增加容错——零宽字符（网页/Excel 常见）、全角与长横线（`－` `–` `—` `−`）统一为半角 `-`，避免肉眼不可见的字符导致搜索或匹配失败
- test: 新增「宏渲染不得带 pattern 属性」回归（直接 Jinja 渲染断言），并把校验测试改为边界用例（空/过短/过长/控制字符/纯符号被拒，A01 与四类真实编号放行）
- docs: README 格式说明改为「仅基本校验」，补 A01 示例

## [3.10.3] - 2026-12-12

- fix（高）：作废工卡详情点「编辑」「恢复」后看不到反应——详情弹窗与页面内联弹窗 z-index 相同，叠放由 DOM 顺序决定，而详情弹窗位于页面内容之后，会盖住随后打开的弹窗（实测两层遮罩、编辑表单被遮挡）。改为**结构性修复**：把共享详情弹窗移到页面内容之前，页面内的编辑弹窗与确认框天然叠在它之上，不依赖任何关闭动画时序（先试过「等 hidden 事件再执行」，但存在隐藏动画期间 `show()` 被忽略导致新详情不显示的边界问题，故不采用）
- fix：快速连点两条记录会显示**错误记录**——先发出的慢请求后到，覆盖了后点的内容（实测延迟 1.5s 复现）。加请求序号，过期响应直接丢弃
- fix：详情请求无超时，服务端挂起时弹窗永久停在「加载中」。改为 `Promise.race` 竞速 + `AbortController` 双保险（只依赖 abort 时，请求被上层包装就不会生效），10s 超时；并把「加载超时/失败」与「该记录已删除」分成两种提示，避免误导排查方向
- fix：从日志页打开作废卡时动作语义不对——「编辑」会打开 `/card/<id>/edit`，而该路由对作废卡直接跳回清单，用户看到弹窗里是工卡清单；删除文案也没有「不可恢复」提示。现按 `d.cancelled` 且页面未注册作废语义时，编辑改为「去作废页编辑」（跳 /card/cancelled），删除改用 `/card/cancelled/<id>/delete` 并提示不可恢复
- fix：模板宏 `labels` 漏传时类型下拉会渲染成空选项（静默失效），加兜底字典
- fix：`reqmanManualOptions()` 拼接 `<option>` 未转义类型名，补 `escapeHtml`（与其它动态拼接处保持一致）
- test: `test_detail_unified.py` 由 31 项扩到 47 项，覆盖弹窗叠放、竞态、超时与 404 区分、作废动作分流、宏兜底（含 Jinja 实证渲染）、选项转义；6 项修复全部做反向验证（逐个还原缺陷，确认对应测试立即失败）

## [3.10.2] - 2026-12-12

- refactor: 详情查看统一为一份实现——原详情渲染被复制了 7 份（清单页 4 份 + 日志页 3 份，约 31KB），日志页经常与清单页不一致。新增 `static/js/detail.js` 统一渲染工卡/工卡组/飞机，弹窗骨架集中在 `base.html`（全站唯一一份 `#detailModal`），日志页改为纯入口，此后改字段只需动一处
- feat: 日志页每条记录点击后打开的详情**与清单页完全相同**，同样带编辑、删除、关闭；作废卡的作废信息与「恢复」按钮按记录状态自动出现，无需日志页单独判断
- feat: 删除按钮移至弹窗**左下角**，与右侧「编辑/关闭」之间用弹性间隔撑开（实测间距约 670px），危险操作远离高频操作以防误点；「恢复」属正向操作，仍留在右侧
- perf: 详情改为按 ID 请求接口后，各清单页不再把整表数据内嵌进 HTML——工卡列表 1344.8→713.4KB（−631KB，−47%）、工卡组 230.5→91.0KB（−61%）、作废 66.5→35.0KB（−47%）、飞机 146.4→126.0KB（−14%）、日志 47.6→37.4KB（−21%），合计减少约 833KB
- fix: `/card/<id>` 详情接口补 `set_name`——卡记录只存 `set_id`，列表路由曾临时拼接组名，改走接口后详情会丢「所属工卡组」
- refactor: 作废页的 `openEdit` / `restoreCard` 改为接收记录对象，删除对页面内嵌数组的 `findCard` 依赖；通过 `ReqManDetail.register('card', …)` 覆盖编辑、恢复与「彻底删除」接口
- test: 新增 `tests/integration/test_detail_unified.py` 31 项（模块契约、各页委派、无内嵌整表、弹窗唯一性、按钮顺序、作废覆盖）；同步把 4 个测试文件里针对「各页自带渲染函数 / 内嵌 JSON」的断言迁移到新位置

## [3.10.1] - 2026-12-12

- fix: 日志页详情缺参考手册——`renderCardPreview` 比清单页详情少「📖 参考手册」与「编写日期」两块，`renderSetPreview` 少「参考手册」。点开历史日志看不到手册数据，已补齐并与清单页字段顺序、表头结构对齐
- feat: 工卡/工卡组/作废工卡/飞机四个清单移除行末「操作」列，编辑、删除（作废页含恢复）统一移到查看弹窗底部；编辑成为进入编辑页的唯一入口。改动后表头/筛选行/数据单元格/空状态 colspan 四者列数一致（11/8/8/7）
- feat: 工卡清单「所属工卡组」改为跳转按钮——浅蓝胶囊 + 文件夹图标 + ↗ 箭头，与行内纯文本明显区分；`title` 明示「不会打开本工卡详情」，点击时 `stopPropagation` 并跳转 `/card/sets?open=<id>`，落地页自动弹出该组详情（复用 sets 页已有渲染，零重复代码）
- fix: 手册筛选框无效果——3.9.0 新增的「搜索手册」框未加入 `data-col` 列映射（工卡页漏 `fMan:9`、工卡组页漏 `fMan:6`），而 `AppFilter.filter` 对缺失 `data-col` 的控件静默跳过，表现为输入无反应；同时删除工卡组页末尾一份冗余的子集映射块
- fix: 手册类型显示名不一致——下拉写「件号」「互换性」，而详情弹窗与动态加行显示原始值 `PNR` / `PNR-IPC`。新增 `TYPE_LABEL` 单一来源，下拉选项、动态加行、四个详情渲染器与前端 meta 全部改用它

> 一致性核查结论：`form.html` / `set_form.html` 编辑页 5 个模块（基本信息/工具/航材/提醒/参考手册）齐全无需改；
> `aircraft_form.html` 仅飞机基础信息，本就不含工具/航材/手册，属正确设计。

## [3.10.0] - 2026-12-08

- feat: 参考手册新增「互换性」类型（内部值 `PNR-IPC`）——输入单个件号，导出该件号的互换性页面（Part Number / Keyword / Vendor Code / Supplier Code / DRAWING 等 + Local Manufacture 原材料与 Dimensions）
- fix: 互换性打印流程与文档页不同：点击 PNR 卡片后**页面停留搜索页**（不切文档视图，READY.task 恒 False），右侧面板的 Print 按钮**没有 PRINT 二次确认框**，popup 为 about:blank、无 Airbus 页眉（互换性页本无页眉）。因此新增专用 `export_pnr_interchange`，不用 `wait_task_ready` 判定就绪，改为等面板出现 Part Number 表头
- feat: 与既有「件号」类型明确区分——`PNR` 查「该件用在哪个 IPC 图」（取首个 IPC-MF/IF，输出 173KB 图纸）；`PNR-IPC` 查「该件号的互换性与厂商信息」（取 PNR 卡片，输出 29KB 互换性表）。同一件号 245512-5 实测两种类型产出完全不同内容
- test: 新增 11 项互换性测试（校验复用件号规则、只认 PNR 卡片、去重键与 PNR 区分、实现不得依赖 PRINT 确认框与文档页判据）

> 探索依据（件号 245512-5，B-6322）：搜索返回 13 条，PNR 卡片固定排首位，其后为 IPC-MF/IF；
> popup 内容实测为 `Print Part Number Keyword Vendor Code ... 245512-5 FILTER 4050G 4050G ...`。

## [3.9.2] - 2026-12-08

- fix: 工卡组列表默认排序错位——加「手册数」列后新建/编辑日期由 6 移到 7，`data-col` 已改但 `AppFilter.sort(tbl, 6)` 漏改，导致默认按手册数排序（工卡列表已正确改 10，此处遗漏）
- fix: 件号未进入前端类型元数据——`base.html` 的 `__REQMAN_MANUAL_META__` 以 `manual_pattern`（只含 AMM/IPC）为循环源，PNR 缺失；用户从 AMM 切到「件号」时 placeholder/title 仍停留 AMM 文案。改为以 `manual_placeholder` 为循环源，pattern 用 `.get(..., "")` 兜空
- test: 新增 2 项前端 meta 回归测试（循环源覆盖全类型、件号无 pattern 且有占位提示）；已反向验证改回旧写法会立即失败

> 审查另记录 2 项低优先项未改：`browser.py` 用字面量 `"PNR"` 而 `manual_chapter` 用 `TYPE_PNR` 常量（工具包独立分发，
> 不 import reqman，故不强行统一）；`_pick_pnr_target` 用子串匹配 `IPC-MF/IF`，实测 PNR 卡片不会含该字样（4 个件号验证误选 0 次）。

## [3.9.1] - 2026-12-08

- feat: 需求单预览页下载按钮移至表头下方——原按钮置于全部预览表格之后，新增/撤销/工具/航材等长表格需滚到底才能导出；现为「导出」操作条紧跟页面表头，六个下载按钮（需求单/提醒单/工卡改版清单/工具借用清单/开封航化借用清单/参考手册）一进页面即可见
- fix: 操作条未做吸顶——实测 body 为 `overflow: hidden auto`，`position: sticky` 不生效，强行保留只会造成「以为能吸顶」的误解；按钮已在顶部，无需吸顶

## [3.9.0] - 2026-12-08

- feat: 配置工具包内置 AirNavX 访问码 airbus123（公开站点口令，非用户隐私），解压即用、无需手工创建 .access_code；查找优先级仍为 环境变量 > .access_code > 内置值，便于临时换码
- feat: 工卡与工卡组列表新增「手册数」列，显示参考手册条数并支持搜索；同步调整 AppFilter 的 data-col 与空状态 colspan，避免筛选/排序错位
- feat: 参考手册新增「件号」类型——无格式强约束（仅校验非空、长度 3-50、无控制字符），搜索后跳过 PNR 结果、导出首个 IPC-MF/IF 页面；流程与章节号一致，沿用既有选机校验（reg/msn/fsn 齐全 + tailNumber 生效）
- fix: 前端类型联动不再把件号回退到 AMM 的 pattern，否则合法件号会被格式校验拦下

> 实测件号搜索：同一件号返回 20 条，PNR 占 3-10 条且排在最前，IPC-MF/IF 稳定 10+ 条；
> 导出的是 IPC 明细+插图页（含该件号），非 PNR 页。已验证 NAS1149F0332P(269KB)、MS21042-3(200KB)。

## [3.8.3] - 2026-12-08

- fix: CI 失败——`test_export_category_survives_worker_crash` 调用 `export_category` 时内部 `get_access_code()` 在无凭据环境抛 SystemExit；本地有 `.access_code` 故一直通过，CI 无该文件必然失败。测试改为注入凭据桩，不再依赖本机环境
- fix: `get_access_code()` 在候选路径列表为空时 `locations[0]` 抛 IndexError；改为条件拼接提示语（受限环境/容器下的真实崩溃路径）
- test: 新增 3 项 CI 环境兼容测试（空候选列表、环境变量读取、export_category 不依赖本机文件）
- ci: ruff 检查范围补上 `tools/`——此前只查 `src/ tests/ scripts/`，导出工具代码（本轮多次修改处）完全未纳入检查

## [3.8.2] - 2026-12-07


- docs: 服务器部署流程补齐 nginx 配置更新步骤——原「仅当 systemd 或 nginx 有变更」的注释只 `cp` 了 `reqman.service` 却漏了 `nginx-reqman.conf`，导致 V3.8.1 的 gzip 改动 `git pull` 后不会生效（nginx 实际读取 `/etc/nginx/sites-available/reqman.conf`，git 只更新仓库副本）
- docs: 新增 gzip 生效验证命令（curl 查 `Content-Encoding` 与传输体积）与验证清单两条勾选项；实测确认命令输出正确（110448 字节 ≈ 108KB）

## [3.8.1] - 2026-12-07

- perf: 全面启用 gzip 压缩——工卡列表页 1578KB → 108KB（压缩率 7%），sets/cancelled/logs 同步降至 30/11/6KB；Flask 层零依赖实现 + Nginx 配置双保险（HTML 表格标签高度重复，压缩是列表页体积问题的最优解）
- perf: `propagate_set_data` 比较次数 10,441 → 189（-98%），`apply_match` 中该环节 62ms → 27ms；撤销项路由与同组传播拆开，内层只遍历同组成员
- perf: `_pick_gx_items` 改走编码索引，不再遍历全库 714 张卡找 3 张 GX
- perf: 工卡列表行内联 `onclick`/`onkeydown`/`style` 改为事件委托 + CSS 类，单行少约 240 字符
- fix: `test_does_not_clear_newer_credentials` 时钟依赖——两次 save 同微秒得到相同 login_at 致 CAS 判定偶发失效；改补丁时钟（与 TestProbeCache 同类修复）
- test: 新增 gzip 响应测试（压缩/不压缩/Vary 头）

> 已评估且**不采用**：存储读缓存。`_read()` 16ms，但缓存须返回深拷贝防就地修改污染，
> 而 deepcopy 2.6MB 需 31ms，比读盘更慢（净劣化 94%）。

## [3.8.0] - 2026-12-07

- feat: 组内工卡的工具/航材/手册统一改为「组数据覆盖工卡」——组内工卡数据与组相同，输出只认组一份；空列表不覆盖以防组未录全时抹掉工卡专用数据（此前手册靠已废弃的 url 字段判空实现覆盖，属隐式行为）
- chore: 版本号规则改为每次提交第三位自动 +1，新增 scripts/bump_version.py 校验 config.py 与 CHANGELOG 一致性
- chore: 文档对齐 V3.8.0，修正 README 参考手册章节（网页地址/URL 清洗已改为章节号寻址+附件自动带出）
- ecd5fb3 feat: GX 开工和收尾构型自动随工作包匹配与输出——发动机按 GX-{engine} 精确匹配（V2500-A5→GX-V2500-A5），机体/电子用固定卡 GX-JT/GX-DZ；写入 matched 但不参与工卡检查、不计入工卡数
- 8b4b570 perf: 单份手册导出 24s 降到 2.4s（10 倍），根因为无效的标题判据
- 62acf2a fix: 附件 revisionItemId 推导错误；精简冗余容错并对齐参考实现
- a4526e2 fix: 导出未保留飞机适用性（PDF 页脚机号为空）——search_document 丢失 wc 里的 tailNumber
- 8221450 fix: 启动阶段导航超时导致整批导出作废，加三层兜底
- 2a5d174 refactor: 参考手册校验元数据合并为单一来源，并修复探活缓存测试时钟依赖
- 9fbb568 fix: 修复并发同名手册静默覆盖，清理两处死代码
- 6feb339 fix: 修复复查发现的 5 项问题，删除失效内联层与离线渲染代码
- 38b3dbf feat: 参考手册改为章节号寻址，附件自动带出，并发与断点续传

## [3.7.1] - 2026-11-18

- fix: AMRO 导入因工卡未标注 CONDITION 整包被拒——经真实数据核实 AMRO 仅在临时变更行带该字段（328K 包 126 张仅 1 张、304J 包 146 张仅 2 张），缺状态为常态一律按「未撤销」正常导入；实测校准取值 N=新增、D=撤销，删除「旧版包需重新导入」全部拦截
- fix: 撤销工卡全输出排除（需求单/提醒单/工具清单/航化清单/参考手册），清理 AmroConditionMissing 死代码，匹配时机收敛为仅「重新匹配」触发
- test: 锁定下载端点不重匹配——下载后工作包匹配结果逐字节不变，未匹配包点下载仅报 409 不落库
- test: 精简测试套件 743→719（删源码字符串断言与同义反复 24 项，合并 4 处参数化），归并 3 个 batch 文件到归属模块，覆盖率保持 83%
- fix: 参考手册导出代码审查修复：协议模式专业丢失致目录名残缺、配置包硬调系统 Python 改为自带运行时、补依赖声明与 README 真实地址、summary 单次遍历、撤销过滤收口 without_cancelled、删死代码 _entry/cards_by_code、AirNavX 前缀配置化、部分失败不再误报未完成、致命错误立即中止、同日重复导出不覆盖
- fix: AirNavX 站点地址收敛为单一来源 AIRNAV_BASE_URL（校验前缀与登录入口同源），由服务器 manuals-worklist 下发，本地工具不再硬编码
- fix: 参考手册保存后不回显——工卡/工卡组编辑页 GET 漏传 manuals 致表格空白（数据其实已入库），补传并新增工卡详情弹窗参考手册区
- fix: 页面数据完整性系统排查——工卡组列表路由手工构造 dict 漏 manuals 致详情弹窗显示「无」、作废卡与工卡组详情弹窗补参考手册区，新增 12 项审计测试防同类缺陷再生
- refactor: 测试按三层重构（基础 18 契约 + 17 路由冒烟 + 3 展示位）——弃用「源码字符串存在性」检查（注入缺陷时全假绿，已实证），改为比对渲染值 vs 库值；统一两表单变量约定为路由传参，消除 set_form 死参数
- fix: 表单校验失败不再 302 丢数据——工具/航材/提醒/手册三类校验统一走 _form_error，非 AJAX 重渲染并回填已填内容（此前长表单填十几行只因漏选提醒类型即全丢）；补飞机表单契约与列表页数据冒烟测试
- feat: 参考手册 PDF 导出——工卡/工卡组存 AirNavX 网页地址，预览页按专业一键唤起本地工具，URL 清洗飞机参数后按 MSN/机号/FSN 重选适用性，按专业+工卡分层导出；工卡组手册随分类/工具/航材同步到组内工卡
- fix: 代码审查四批修复：确定性缺陷6项(tojson属性截断/quantity转义/开放重定向/_path未绑定/端口误匹配/数值解析) + Critical3项(锁TOCTOU/工作包覆盖键/截断丢数据) + High6项(Host注入/脚本白名单/探活CAS/data:null/锁泄漏/容量护栏/区段越界，上传令牌方案按内网多人部署实际撤回) + 死代码清理
- fix: 修一键登录协议参数在 BAT 括号块内被提前展开丢失，上传回退 127.0.0.1 报 All connection attempts failed
- fix: 需求单模板与输出统一 SimSun（表头22粗/区域16粗/内容14），模板收敛8列并对齐打印区
- feat: 导入只存原始工卡行，匹配与派生统计仅在「重新匹配」执行；预览与下载要求已匹配，不再自动匹配
- feat: 重新匹配不再提示旧版并去掉 AMRO 刷新，导入即校验标注工卡状态；预览撤销区删类别/备注列并与新工卡区统一列宽
- fix: AMRO 全链路客户端统一带 UA，探活 403 快速失败不再空等，登录配置版本升 5
- feat: 预览页自动生成零散工具借用清单与开封航化借用清单（按专业分区+通用去重取最大+排除预印与常用外场+区满扩行）
- fix: 统一工具模板孔探仪预填名称
- fix: 模板预填名对齐数据库规范名（孔探仪/温度计）并同步测试数据
- fix: 修复提示不可见、工作包导入不刷新、Windows启动编码及历史e2e回归
- fix: 兼容Ubuntu测试环境的Windows编码回退
- fix: 修复工卡组确认勾选不可取消并统一全站状态管理
- fix: 工卡组时间显示排序+日志只记人工行为（版本检查不写日志）
- fix: 修复需求单合并冲突与模板下载失败，稳定五类模板输出
- fix: 统一导入/上传撤销工卡识别与提醒单机型发动机来源
- fix: 提醒单B3仅保留机型发动机数据并修复改版清单三行换行
- fix: 工具航化清单严格按件号优先去重，避免同名不同件号漏输出
- feat: 工卡与工卡组支持按工具航材名称件号搜索
- feat: 工卡和工卡组支持引用工具航材数据
- fix: 撤销工卡全链路过滤并统一导入工作包状态
- feat: 作废工卡并入主库支持编辑恢复，版本检查改人工确认作废
- fix: 补作废页编辑恢复按钮+待作废确认常驻入口，堵XSS/开放重定向/飞机同步误删
- test: 测试与生产数据解耦，补作废闭环测试，CI只检不修并纳入scripts
- feat: 批量作废单次落盘+工作包空键护栏+单进程锁+CSRF全站防护
- chore: 文档对齐v3.7.1并清理历史计划文档，修匹配器作废归组/探活缓存/索引守卫
- fix: 撤销防御分支收纳+包检查已作废分类，组同步冻结作废成员，编辑路由拒作废卡

## [3.7.0] - Unreleased

- chore: CHANGELOG 改提交信息直录 + 版本号规则入册 + 侧栏显示 v3.7.0
- ff63971 fix: 提醒单B2正确输出工作包描述
- b901e38 fix: 改版清单下载与摘要绑定 防止拿到旧报告
- e68fe3d fix: 修复 CI 脚本包导入失败
- e13c5cf fix: 修正 pytest 包导入路径
- b7773bd ci: 自动修复 Ruff 可修复规范问题
- 1357a6e style: 移除测试文件 EOF 多余空行
- c50aeb8 fix: v3.6.2 加固 JSON 数据可靠性
- c046162 feat: v3.6.1 全站 UI 重设计
- 6212d53 fix: v3.6.1 全项目审计修复（正确性/性能/安全/清理）

## [3.6.0] - 2026-09-05

- f3c4e84 feat: UI 交互优化（可访问性+体验+内网自托管Bootstrap）
- 922e4e7 chore: v3.6.0 结构拆分·性能优化·安全加固·测试审计

## [3.5.0] - 2026-09-03

- 922e4e7 AMRO 三域数据同步（飞机/工作包/工卡版本检查，只读+审计留痕）

## [3.4.6] - 2026-08-30

- 分支工作流改为 dev→main→推送；部署补 systemd 单元刷新步骤

## [3.4.5] - 2026-08-30

- next_id 自愈、code_index 双向校验、原子写失败保留原文件、日志裁剪阈值 200→2000
- save_work_package 补锁；撞号校验；损坏拒写；runtime 备份补齐；日志上限 500 自动清理
- 全站更名 ReqMan；gunicorn 1进程×4线程

## [3.4.4] - 2026-08-29

- 工卡状态判定统一（修复漏改产物）

## [3.4.3] - 2026-08-28

- 数据文件停止 Git 追踪，改手动 scp 同步；每日自动备份
- 服务器导入数据后 code_index 自动重建

## [3.4.2] - 2026-08-28

- 空 code_index 自动重建，修复所有工卡进新工卡区

## [3.4.1] - 2026-08-27

- 工卡组详情 API、日志预览弹窗
- 确认勾选框/提醒类型显示/确认状态 badge 修复

## [3.4.0] - 2026-08-25

- 工卡提醒并入（card_ok/reminder_confirmed/reminder_type）+ 提醒单下载
- VBA 配置迁移脚本；确认字段统一；列表筛选与高亮

## [3.3.0] - 2026-08-20

- 库存查询：上传需求单 Excel 批量查 AMRO 昆明库存，副本回填标红/标黄
- 通用连接器框架 + 登录脚本（uv 自举）+ 统一提示文案集
- 登录脚本大量兼容性修复（代理/浏览器回退/uv 镜像/裸机自举）

## [3.2.5] - 2026-08-18

- start.bat 乱码修复（UTF-8 BOM + CRLF）；.gitattributes 规范行结束符

## [3.2.4] - 2026-08-15

- 空值校验统一（不可见字符视为空）；必填校验收敛；依赖源统一到 pyproject

## [3.2.3] - 2026-08-12

- toast/flash 时序修复；E2E 测试与 no-cache 头；safeToast 兜底

## [3.2.2] - 2026-08-11

- 模板变量命名统一；sets.html 结构与 generate_bp 死变量修复

## [3.2.1] - 2026-08-01

- 全站时间统一北京时间；航材备注快捷输入

## [3.2.0] - 2026-07-30

- UI 增强（拖拽上传/toast/loader）；数据库拆分核心+运行时；ruff 全量修复

## [3.1.0] - 2026-07-21

- 需求单输出工卡组名称；移除 entities/repository 旧层

## [3.0.0] - 2026-07-16

- 重构为标准 src 布局；配置外置；GitHub CI
