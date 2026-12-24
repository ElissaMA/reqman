## 一、工作区规范

### 1. 目录结构
- 源代码：`src/`
- 测试：`tests/`
- 配置：`pyproject.toml`、`.gitignore`
- 文档：`README.md`、`CHANGELOG.md`

### 2. 文件命名
- 临时文件：禁止在项目根目录创建
- 正式文件：遵循项目现有命名规范

### 3. 违规处置
非法写入、垃圾留存、违规生成 → 立即终止并报错。脏提交/脏目录零容忍。

### 4. 变更约束规则
- 任何变更代码原有结构、样式、架构的计划，须经项目负责人（人工）同意后方可实施
- 总工负责审查并上报，最终决策权归项目负责人
- 此规则适用于但不限于：UI风格、模板结构、CSS方案、数据库模型、API接口

## 二、分支工作流（dev → 本地 main 试用 → 推送 main）

- **当前直接在 `main` 分支开发**（2026-10 起用户决定，dev 分支停用）；提交前必须过全量门禁（pytest 全量 + ruff + 冒烟/e2e）
- 门禁通过 → 本地 `main` 试用（本地启动实际使用验证）→ 用户确认后 `git push origin main` → 服务器 `git pull origin main` 部署
- 数据更新（scp data/）不走分支，仍按 SERVER_README §5 流程；服务器升级到 V3.7+ 首次需跑作废库迁移（见 SERVER_README）
- 分支工作流如需恢复 dev 流程，须经项目负责人确认后修改本条

## 三、团队协作流程（所有任务统一执行）

- ① 总工发布任务（含验收标准、文件清单、禁止事项）
- ② 工程师执行并自测
- ③ 测试工程师独立验证
- ④ 总工抽查审核
- ⑤ 总工汇总汇报

## 四、提交/合并/推送（三项分开，各自需用户确认）

- 提交前必查：CHANGELOG 必改；README/SERVER_README/agent.md 按改动类型同步更新
- 操作说明维护：涉及用户可见的操作流程、界面按钮/字段、导出产物变化时，同一提交更新 `src/reqman/templates/guide/index.html`（页面「操作说明」`/guide`）；工具包配置步骤只改 `src/reqman/templates/guide/_toolkit_setup.html`（页首与参考手册模块共用）。版本号自动取 `config.VERSION`，使用类型/手册类型及示例自动取 `USAGE_TYPES` / `manual_chapter`，禁止在说明页手写死版本号或重复维护选项清单。
- 文档同步矩阵：用户可见操作、页面字段、按钮、筛选、日志展示变化 → 同提交更新 `guide/index.html`、`README.md`、`CHANGELOG.md`；部署、备份、cron、环境变量、健康检查、运维排查变化 → 同提交更新 `SERVER_README.md`、`CHANGELOG.md`；版本号、UA、发布元数据变化 → 更新 `CHANGELOG.md` 并运行 `scripts/bump_version.py` 与版本一致性测试；数据存储、日志保留、清理策略、备份内容变化 → 同步 `README.md`、`SERVER_README.md`、`CHANGELOG.md`；纯测试或无行为变化的内部重构按项目习惯记 `CHANGELOG.md`，不强制改用户文档。
- 提交前文档自检：用户可见行为是否已写进站内说明和 README；运维行为是否已写进 SERVER_README；CHANGELOG 是否覆盖功能、修复、安全、测试/ chore；是否避免在 guide 手写死版本号或重复维护动态选项。
- 文档生命周期：计划类文档（docs/**/plans、修复计划）执行完成即删除；设计类文档（specs）长期保留；文档必须描述现状而非历史
- **提交**：汇报结果，等待用户确认后执行 `git commit`
- **合并**：等待用户确认后执行分支合并
- **推送**：等待用户确认后执行 `git push`
- 严禁未经用户确认的 commit / merge / push，违反即违规

## 五、任务模板

```
任务：#编号 <名称>
- 目标 / 修改文件 / 验收标准 / 禁止事项
- 不提交，等待总工确认
```

## 六、沟通规范（精简沟通 + 汇报格式 + 降噪）

- 沟通精简：直达要点，去客套去修饰。碎片化 > 长句，表格 > 散文
- 成员汇报：仅回传关键信息，删除冗长表格/逐条核对
  格式：任务：#编号 结果：✅/❌ | 改动文件：<列表> | 验证：<1行> | 待确认：是/否
- 总工汇报：不复述成员细节，只做摘要 + 待确认项
  格式：✅ 任务完成（成员已验证）| <1行结果> | 待确认：是否提交/合并/推送
- 忽略多余 idle 通知，仅在新任务或需确认时响应
- 成员不发送重复状态，一次汇报为准

## 七、测试流程

- 日常小改：仅运行相关 pytest（如 `pytest tests/test_card_service.py`）+ ruff
- 提交时全量测试（必做）：
  1. `pytest -m "not slow"`（单元+集成）
  2. `pytest -m e2e`（有头浏览器，验证页面/弹窗/toast/变量渲染）
  3. `ruff check src/ tests/`
- UI/交互改动必须附 e2e 验证证据
- 测试使用隔离 DB 副本（e2e 已用 tmp_path 副本 + SHA256 校验），严禁 checkout/reset 覆盖真实 data/reqman_db.json（会丢失用户未提交编辑）
- 测试后仅校验真实 DB 未被污染（e2e conftest 已有隔离校验），不需手动恢复

## 八、版本与 CHANGELOG

- 每次提交必须更新 CHANGELOG.md（新增条目）
- 版本号随提交递增：修复/小改 → 次版本+1（如 3.2.3）；功能/大改 → 次版本或主版本升级（3.3.0 / 4.0.0）
- pyproject.toml version 与 CHANGELOG 同步

## 九、数据保护

- data/reqman_db.json 是用户核心数据，严禁 git checkout/reset 覆盖（会丢失用户未提交编辑）
- 测试一律用隔离副本，测试后只校验不还原
- 数据变更单独提交，勿混入代码提交
