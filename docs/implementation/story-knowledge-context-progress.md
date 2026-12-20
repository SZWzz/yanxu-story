# 故事知识与任务上下文：进度与发现

> 历史记录（2026-09-26 起）：后续开发记录、当前状态及更正统一维护在 [开发档案](../DEVELOPMENT.md)。本文件保留原始正文，不再追加阶段流水账；下文的“当前/下一步/待裁”是当时记述，不能作为最新开工或授权依据。

更新：2026-09-25。状态：**K01 进行中（静态盘点与契约整理）**，K02–K10 未实施。

2026-09-25 最新接续：K10 → [后端整理 R01–R09](../superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md) → [能力补齐 N01–N10](../superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md) → M。K 原范围/顺序/验收不变；原 B05-02 知识语义归 K，N08 只补评测漏项和报告工具。交接给 R/N 时附最终上下文入口、事务、来源失效、表/备份登记及夹具/实测/未闭合项。

## 权威入口与前置

[实施计划与 Qwen 开工提示词](../superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)。
K01 的盘点交付物（数据字典、契约表、模型输入入口清单、新增表登记 checklist、待裁问题）在
[K01 契约盘点与数据字典](k01-contract-inventory.md)。**前置已满足**：F01–F07 于 2026-09-25 收口，逐格实测证据见[F 专项进度](v0.6.0-frontend-workspace-progress.md)「交付范围与问题清单（F01–F07 收口）」一节；F 遗留 5 项的作者裁定记在同文件「作者对上面 6 项的裁定」。后续 R/N/M 以本页最新接续和计划索引为准。

## K01 开工边界（作者 2026-09-25 口径）

- 本轮 K01 **只做静态盘点与契约整理**：不写运行时代码，因此不编造 RED。
- **U13（后端结算一致性 + DTO 派生标记）与浏览器测试隔离证明单列修复，不混入 K01**。
- **隔离未证明前不再跑整套浏览器门**；第 7 节的合成夹具与上下文选择基线**必须**跑在已证明隔离的临时环境里，
  所以基线采集排在隔离证明之后，不在本轮冒充实测。
- 未授权真实 Provider、真实稿件、真实 `data/.storyide` 一律不碰。


## 阶段状态

| 阶段 | 范围 | 状态 |
| --- | --- | --- |
| K01 | 流程、契约、夹具与基线 | **交付完成（2026-09-26）**：盘点 + 修正轮 + 隔离证明 + 合成基线；退出条件仍差 3 条（进度文档 §8 末） |
| K02 | 身份、导航、迁移 | 未开始 |
| K03 | 事件、关系阶段、故事线 | 未开始 |
| K04 | 认知、披露、证据 | 未开始 |
| K05 | 任务上下文选择与打包 | 未开始 |
| K06 | Agent 全路径接线与预算 | 未开始 |
| K07 | 失效、恢复、兼容 | 未开始 |
| K08 | 作者功能收敛、树与时间线 | 未开始 |
| K09 | 有界局部图谱 | 未开始 |
| K10 | 连载场景与完整交付门禁 | 未开始 |

## 规划发现

- 现有实体/关系/事实/故事线、graph API 和证据结构可复用，不从零重建知识库。
- 静态审查显示固定类别优先级、前缀截断、时点/认知过滤不足、记忆重复路径及多入口协调问题；完整清单 C01–C10 在计划中。它们未经过本轮真实 Provider 质量验证，K01 须在 F 后代码上复核。
- 目录与语义关系分开；故事时间、披露章节、修订记录分开；认知、计划、正典分开。保留旧身份、旧资料访问和备份恢复能力。
- 范围控制必须覆盖历史与所有工具追加内容，只修上下文预览不能保证实际模型输入正确。

## 本轮交付与验证

新增计划及本记录；计划索引、PROJECT_PLAN、F 计划和 rebuild-progress 增量接续 K 排期。仅文档修改，未修改运行时代码、依赖或真实 vault，未启动 Qwen 实施，未运行产品测试或真实模型。

文档验证通过：项目 `.venv/bin/python` 校验 6 份文档、120 个本地链接、K01–K10 阶段顺序、围栏与行尾空白；本轮 6 文件定向 `git diff --check` 通过。下一步：等待 F 验收，Qwen 先完成 K01，不直接执行 K02 迁移或 K09 图谱。

## K01 第 1 轮：静态盘点与契约整理（2026-09-25）

**实施者**：Qoder（作者口径见[F 专项进度](v0.6.0-frontend-workspace-progress.md)"作者对上面 6 项的裁定"）。
**开工前置**：F01–F07 已收口；本轮按约定**只做读码盘点**，不动运行时代码、不跑产品门禁、不碰真实 vault。

**交付**：新增[K01 契约盘点与数据字典](k01-contract-inventory.md)（10 节，141 个代码锚点）。内容分四块：

1. **C01–C10 逐条复核**：十条全部落到具体行号，结论 **9 条成立、1 条部分修正**（C04 要拆两半 ——
   可审字段其实已经存在，缺的是"对外被裁掉"，不是"没有"）。
2. **本轮新发现 8 条（N1–N8，都不在原清单里）**，其中四条改变 K 的开工顺序：
   * ~~**N1** Agent 路径把 `source_ids`/`tag_filters` 静默丢掉（"`_context_bundle` 没传给 `build_context`"）~~
     **→ 已由作者证伪，第 2 轮改写为语义核验**（参数在 `backend/agent_tools.py:2200` 明确传入）。
   * **N2** `update_thread`/`update_relationship`/`update_entity` 是**假 CAS**（读后预检，UPDATE 无守卫）
     ⇒ K03 要写关系多阶段之前必须补真守卫；同文件已有真 CAS 写法可照。
   * **N6** 生产 `_config` 没有请求前过滤器，历史重建只删 system 条目、toolResult 原文回流
     ⇒ K06"禁止信息不重新进入 POV 生成输入"这一条**今天连拦截点都不存在**。
   * **N5** POV/visibility 过滤在工具面上是**整体缺失**（含带 `visibility` 字段却从不筛的那些），
     不是漏一两个入口。
3. **数据字典 + 迁移现状 + "新增一张表"11 处登记 checklist**：`SCHEMA_VERSION` 恒为 1、迁移是 7 段无编号内联增量；
   备份的行数清点仍是硬编码清单，缺 `story_commits`/`*_idempotency`/RAG 设置表，
   且唯一防漂移守卫只筛 `agent_v2` 前缀 ⇒ K02 的"新表不漏备份"退出判据必须扩这条守卫。
4. **§7 权威数据与 Markdown 同步规则**（计划要求的一项交付物）：正文唯一真相是 MD 文件（DB 无正文列，回填不了）；
   "外部编辑"的判定目前**在前端 20 秒轮询里，后端没有权威触发点**；四张知识表有 MD 表示且写序是**先 DB 后 MD、MD 失败不回滚**；
   RAG 按 sha256 失效、note_index 按 mtime 失效；恢复后不复核 `content_hash` 与恢复出的 MD 是否一致。

**验证方式**：所有行号由主代理 `sed`/`grep` 在原行复核（清单在文档 §9），子代理报告不直接入库；
引用交给 `scripts/docs_anchor_check.py` 量：**锚点 141 → OK 41、无从判断 100、行号已漂移 0、符号不存在 0、文件不存在 0**；
`git diff --check` 干净。**未运行任何产品测试**（本轮无运行时改动，按计划 §6 不编造 RED）。
环境记一笔：本机 venv 只有 `Scripts/`，`.venv/bin/python` 不存在；`.venv/Scripts/python.exe` 本轮可用，
早前记录的 `uv trampoline` 失败未复现。

**退出条件结论**：K01 的"契约无关键空白"**未达成** —— 盘点反而把空白从"含糊"变成 11 条具名问题
（文档 §8，kind 词汇表 / `revision_id` 归属 / 关系时点语义 / `visibility` 是否成为过滤条件 /
模型可否自选 `scope="author"` / N1 算缺陷还是废弃 / 清单守卫扩面 / 输入总预算 / 版本链存不存正文 /
服务端外部变更触发点 / DB-MD 半边状态）。**合成夹具与选择基线按计划延后**（要先有隔离证明）。

**下一阶段**：等作者对 §8 那 11 条裁定，尤其前 6 条直接决定 K02 的表设计与 K05 的选择语义；
裁完再进 K02（身份、导航层级与增量迁移）。单列修复的两条（U13 事务边界、浏览器测试隔离证明）不占 K 阶段序号。

## K01 第 2 轮：作者证伪一处结论 + 逐条复核（2026-09-25 至 26）

**作者核对工作树与 HEAD 后证伪 N1**：`tag_filters`/`source_ids` **确实传入** `build_context`
（`backend/agent_tools.py:2200`），该文件无未提交差异。**我的错误根因**：用 `sed -n '2186,2199p;2203,2213p'`
这种**跳行区间**读函数，把没打印的 2200-2202 当成"没有代码"，再把反向推断写成"实证"。
立下的规矩（已写进盘点文档 §11）：**断言"某处没做 X"必须连续读全或用 grep 计数，抽读只能证明"做了 X"**。

**按规矩重走的结论**（盘点文档 §2 的 N1/N2/N5 已改写）：

- N1 → 语义问题而非漏传：`source_ids` **只加不减**，且只有 `entity:`/`note:` 前缀会新建来源，
  `chapter:`/`fact:`/`thread:` 等前缀若没进候选就**静默忽略且不进缺口报告**；
  `tag_filters` 名字是过滤、行为是**以 priority 60 追加**（`backend/context_builder.py:353`），从不删候选；
  **"排除来源"这一档 API 全仓不存在**。`note:` 钉入走 `get_note_content`，带 `validate_path_security`
  （`backend/utils.py:561`）⇒ 出不了项目 notes 根，这侧没问题。
- N2 → 七个写入口全部连续读全：**三条 UPDATE 只有读后预检**（`update_thread`/`update_relationship`/
  `update_entity`，UPDATE 不带版本守卫也不查行数），而 `update_fact` 与三条 DELETE **写真守卫 + 查行数**
  ⇒ 是"做了一半"，不是"没做过"；entities 的预检还拿 `updated_at` 比。
- N5 → 改为 grep 证据：`visibility`/`pov_entity_id` 在 `agent_tools.py` 只出现在写侧（6 处），
  在 `context_builder.py`/`story_rag.py` **0 命中**。
- §5 的"四张知识表无幂等键"改为 grep 证据：建表整段 223-391 内 `idempot` 0 命中，全仓只有 proposals 带。

**作者 2026-09-25 的 11 条技术处理意见**已按原分寸记在盘点文档 §8（**是技术口径，不转写成"作者已裁定"**）；
被计划原文或这些意见覆盖的不再算作者空白，**真正剩下的空白只有 3 条**：K07 恢复承诺覆盖到哪一层、
"其他更新入口逐一核实"发现新静默覆盖时是否统一按服务端生成版本收口（牵动对外 PATCH 契约）、
同一会话里"作者调查"与"POV 生成"的用途如何标注。

**本轮推进顺序**（作者指定）：修正盘点结论 → 证明测试隔离并采集合成基线 → 收口 K01 →
K02 身份/迁移与真实 CAS → K03–K06 按依赖推进；**POV 全入口与历史过滤写进 K04/K06 的验收面**，不留到最后补洞。
本轮仍**只读核对**：未改文件运行时行为、未 stage、未跑产品测试。
盘点文档第 2 轮收口读数：**锚点 152 → OK 48 / 无从判断 104 / 漂移 0 / 符号不存在 0 / 文件不存在 0**。

## K01 第 3 轮：隔离证明 + 合成夹具与选择基线（2026-09-26）

**实施者**：Qoder。**开工前置**：作者 2026-09-25 的顺序（修正结论 → 证明隔离 → 采基线 → 收口 K01）。

**这一轮改了运行时代码**，但范围是**测试侧**，不是被测产品：
`frontend/browser-tests/portOwnership.ts`（新）、`isolatedBackend.ts`（重写）、`vault-isolation.spec.ts`（新）、
`perf-budget.spec.ts`（改走守卫版），12 处 `startStubProvider` 调用点加 `await`。
`backend/` 与 `frontend/src/` **一字未动** —— K01 仍是"无运行时代码"的盘点阶段。

**隔离证明（作者裁定 3 的口径：核对实际配置、数据路径与进程归属，不能只监视 mtime）**：

- 先写会红的规格：假服务占住端口时 `startIsolatedBackend` **resolved**（`Received promise resolved
  instead of rejected`）—— 旧代码把"别人在应答"当成"我的后端起来了"，这格现在量得出来。
- 守卫三条：spawn 前端口必须空；listen 的 PID 必须是本次 child 或其后代；
  后端自己打的 `Notes directory: … (from NOTES_DIR env var)` 必须等于本次的临时 vault。
- 隔离规格 **3 passed**；**整套浏览器门 96 passed / 0 failed（3.8 分钟）**，两条 perf 红在这趟里不复现。
- perf 关掉那格洞之后的干净读数：`total` 正好 1000、56.8 秒跑完、展开 P95 211 ≤ 300、
  十万字输入 P95 8 ≤ 50、对照臂 0.9 ≤ 100，`cores:32` / `budgetVerdict:"judged"`。
  归因写成"机制可复现 + 关洞后不复现"，没写成"已查明就是它"（旧代码丢了子进程输出，缺现场记录）。

**合成夹具与基线**（`tests/synthetic_novel.py` + `scripts/k01_context_baseline.py`，
报告在 `docs/implementation/baseline/k01-context-baseline.json`，那目录不入库）：

- 形状：两隔离项目、60 章、31810 字长章、502 条混合记录；缩放档 100/1000/10000 的建立与探针耗时都记进 §10。
- **隔离自检内建**：不起 HTTP 服务；两个项目的库文件都必须在临时根内；作者真实 vault 的 sha256
  采集前后一致 —— 不一致脚本直接判 `BASELINE INVALID` 而不报数。
- 四条任务探针量出三格硬缺陷（长章章末关键约束**完全不在包里**、伏笔线被数百条事实挤掉、
  同一章内容经 `chapter:` 契约与 `note:` 正文**进包两次**）；
  并把 C04/N5 从"读码说没过滤"升级为**实测**：`status=active` + `visibility=pov-limited` 那条秘密
  在 50000 预算下进了包，而 `status=secret` 那条从来不进 —— 挡它的是状态白名单，不是可见性。
- **C05 的记忆双通道重复注入这一格改为"未复现"**：落一条与第 40 章正文同内容的长期记忆后，
  候选 574→575（通道确实返回了），但**入选 0 条**，实发文本里约束仍是 2 次（来自契约+正文）。
  先前把它当已证的重复，本轮按读数降级。
- C07 由读唯一键变成可复现：第二次结盟被 `StoryStateError: relationship already exists` 拒绝，
  且关系三元组的形状上限（56 条）就是夹具自己的容量。

**验证**：`npm --prefix frontend run typecheck` 干净；浏览器门 96/0（`STORYIDE_PYTHON` 需显式指向
`.venv/Scripts/python.exe`，`pythonCommand.ts` 只认 `.venv/bin/python` 那一条字面量，仓库规矩）；
`tests/test_backend_bootstrap.py` **21 passed**；
`tests/test_release_paths.py` **19 passed / 1 failed** ——
红的是 `test_dockerfile_only_copies_files_a_clean_checkout_has`，报本轮两个未入库的新文件，
判据不为此放宽，提交后自然复原；`docs_anchor_check.py` 读 K01 文档 **锚点 154 / OK 50 / 漂移 0 /
符号不存在 0 / 文件不存在 0**；`git diff --check` 干净。

**退出条件逐项**：数据字典、字段/ID 映射、公开 DTO、模型输入入口清单、迁移代次与新增表登记 checklist、
Markdown 同步规则、合成夹具与选择基线 ⇒ **全部交付**。
"契约无关键空白" ⇒ **未达成**，缺的就是 §8 末那 3 条（K07 恢复承诺的层次、更新入口统一按服务端生成版本
是否含对外 PATCH 契约、同一会话里作者调查与 POV 生成的用途标注）。
这三条不改变 K02 的表结构与迁移形状，按作者指定的顺序进 K02。

**下一阶段**：K02 —— 身份映射、导航目录与成员、最小语义关系词表、增量迁移，
以及作者第 2 条要求的**真 CAS**（服务端生成版本 + UPDATE 带守卫 + 检查影响行数）；
K02 的备份/删除/快照登记按盘点文档 §6 那张 11 行 checklist 逐处走，并按第 7 条把清单守卫扩到全部
project-scoped 表。

## K02 第 1 片：真 CAS（作者第 2 条里不受待裁空白影响的部分）

**先写的失败测试**：`tests/test_story_knowledge_cas.py`，5 条。RED 原文：
4 条红（thread/relationship/entity 的 SQL 守卫缺失 + entities 无版本列），
1 条**本来就是绿的**（`test_fact_path_keeps_the_guards_it_already_has`）——
这条绿是尺子自检：它红了就说明我的 patch 手法量错了东西，而不是 facts 变坏了。

**时间窗是演出来的，不是赌线程**：patch 掉预检那一读（`get_thread`/`get_relationship`/`get_entity`）
让它返回旧快照，库里已是新值 ⇒ 预检通过、写入必须被 SQL 守卫拦住且行内容不得变。

实现（`backend/story_state.py`）：三条 UPDATE 都加上
`AND (? IS NULL OR revision_id = ?)`（entities 用 `updated_at`），并检查 `cursor.rowcount != 1` 报冲突。

**没有顺手做的两件事**，因为它们落在 §8 第 2 条那条待裁空白上，动了就是对外语义变更：

- 不带预期版本的写是否也拦（今天三个 `story_knowledge` 同步入口都不带）；
- 版本改由服务端自增。K02 动手前又查出一层：`revision_id` **今天还被当来源戳用**
  （`backend/story_knowledge.py:2073`、:2131、:2245 写的是 `document:<条目 id>`；
  HTTP 三个 POST 透传 `data.get("revision_id", "initial")`），
  改成服务端版本就得给溯源通道另找位置。

**一处顺带量到的既有不对称**（不属 K 线，留给 R 计划）：`backend/main.py::story_http_error` 把
所有 `StoryStateError` 一律映射成 400，而叙事那条路径对 `revision_conflict` 返回 409
（`backend/main.py:1294`）⇒ 同一件"版本冲突"在两个 API 面上状态码不同。本轮没改。

**回归**：`tests/test_story_knowledge_cas.py` 5 passed；
`tests/test_story_state.py tests/test_story_api.py tests/test_story_knowledge.py` 41 passed；
全量后端跑与基线失败名集合的逐条对照见本节末的补记。

## K02 第 1–2 片：真 CAS 与导航层级（2026-09-26）

### 第 1 片：三条 UPDATE 补真守卫（作者第 2 条里不受待裁空白影响的部分）

**先写失败测试** `tests/test_story_knowledge_cas.py`（5 条）：4 条红 + 1 条**本来就是绿的**
（`test_fact_path_keeps_the_guards_it_already_has`，作为尺子自检 —— 它红了说明我的 patch 手法量错了东西）。
时间窗是**演出来的**：patch 掉预检那一读让它返回旧快照，库里已是新值，
断言"旧快照的写不得盖掉新值"，不靠线程碰运气。

实现：`update_thread` / `update_relationship` 加 `AND (? IS NULL OR revision_id = ?)`，
`update_entity` 加 `AND (? IS NULL OR updated_at = ?)`，三条都检查 `cursor.rowcount != 1` 报冲突。

**刻意没做的两件**（都压在盘点文档 §8 第 2 条那条待裁空白上，动了就是对外语义变更）：
不带预期版本的写要不要拦；版本是否改由服务端自增。后者这轮又查出一层——
`revision_id` 今天同时被当**来源戳**用（`backend/story_knowledge.py:2073`、:2131、:2245 写的是
`document:<条目 id>`），HTTP 三个 POST 也透传调用方给的值。

### 第 2 片：导航目录/成员 + 最小语义关系词表

**先写失败测试** `tests/test_story_navigation.py`：第一版 11 条红，
其中两条是我自己写坏的（`... if False else None` 那种根本没调用被测函数的假红，已删）；
守卫那条第一次也判错了自己 —— 我拿"排除清单里的表必须已存在"当判据，
而 `story_rag*` / `*_idempotency` 是各服务**懒建**的，空库里根本没有（盘点文档 §6 正好记过这一格）。
换成真判据：既要覆盖全部 project-scoped 表，又要"理由配的表确实有 `CREATE TABLE` 来源"。

实现按 §6 那张 11 行 checklist 逐处走：

| checklist | 落点 |
| --- | --- |
| 1 DDL | `story_catalogs`（自引用父级 + 服务端版本从 '1' 起）与 `story_catalog_members`（`UNIQUE(catalog_id, record_type, record_id)`），外加两条项目序索引 |
| 2/3 备份清点与 manifest | 新表进对账清单；顺带把 K01 数出来的漏账 `story_commits` 一起补上 |
| 5 项目删除 | 成员先于目录进优先序（外键方向），动态兜底仍生效 |
| 6/7/8 历史快照、恢复、差异 | `_story_snapshot` 加 `catalogs`/`catalog_members`；`diff_commit` 出这两组；恢复按父序插入并校验引用不悬空、跨项目即拒；前端 `DIFF_COLLECTIONS` 同步加两项（`tests/test_story_history_gates.py` 双向比对，两侧对不上就红） |
| 10 防漂移守卫 | `story_backup.counted_table_names()` 成为唯一清单来源，新增 `BACKUP_EXCLUSIONS` 逐表写理由；守卫测试覆盖**全部** project-scoped 表，不再按 `agent_v2` 前缀限定（作者第 7 条） |
| 11 API | `/api/story/catalogs` 一组路由；PATCH 要求显式传 `parent_id`（少这个键就移到顶层，等于一次笔误把目录扁平化，直接 400） |
| 词表 | `RELATION_TYPES` 补 `located_in` / `contains` / `participates_in` 与中文别名；目录归类**不走**语义关系，测试用一条"移动+删除后 `relationships` 仍为空"钉住 |

形状上限也是实测的：500 条规模下关系三元组的合法容量是 56（四列唯一键 + 词表端点 kind），
第二次结盟被 `relationship already exists` 拒绝 —— 这条从"我读约束读出来的推断"变成读数。

### 验证

- `tests/test_story_navigation.py` **13 passed**；加 `tests/test_story_history_gates.py` 一起 **20 passed**；
  `tests/test_story_knowledge_cas.py` **5 passed**。
- 受影响面 `test_story_state/test_story_api/test_story_knowledge/test_agent_workflows/test_ai_jobs_rag/
  test_agent_context_budget/test_document_workspace/test_review_api`：**194 passed / 6 failed**，
  6 条**逐条核对都在 HEAD 基线的 24 条里**（Windows 的 `os.replace` 目录重命名被拒与符号链接那一族）。
- **全量后端 A/B**：本片 **25 failed / 1221 passed / 12 skipped**，对 HEAD worktree（`f0ff9ea`，
  同一把尺子跑的 24 failed / 1199 passed / 16 skipped）按**失败名集合**逐条比：
  多出的只有 1 条 —— `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`，
  报的是本轮未入库的新文件；**少的集合是空的**（没有原本绿的用例被弄坏）。
- 旧库升级这一格补了两条实测（`test_an_existing_vault_upgrades_without_touching_legacy_rows`、
  `test_repeat_migration_on_an_upgraded_vault_still_creates_nothing_new`）：把 K02 新增的两张表从库里 DROP 掉
  模拟旧树，再用当前代码开 → 表长出、旧实体行一字未动、裸 ISO 时点不被猜转换、
  调用方自填的 `revision_id` 不被覆盖、重复开三次不长第二份、重复挂同一引用仍是同一行。
  导航 + CAS 两份合起来 **21 passed**。
  （第一条我最初自己造了非法形状 —— 拿 `kind=thread` 的旧实体当 `allied_with` 的端点，
  词表的端点 kind 校验直接拒了；那是测试写错，不是产品缺陷，改成只把旧 kind 当"要保留的行"。）
- **真实 vault 守卫**（AGENTS 要求：动了 `main.py` 路由与建 TestClient 的用例就要跑）：
  `PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard` 对
  `test_story_navigation / test_story_api / test_backend_bootstrap` **56 passed** —— 本轮没有用例碰到 `data/.storyide/`。
- 前端：`typecheck` 干净，vitest **52 文件 / 620 passed**（`DIFF_COLLECTIONS` 加了两项，
  与历史门禁的双向比对同时通过）。


### 恢复闭环本机验不了（环境阻塞，记名不当通过）

`restore_story_backup` 末尾 `restored_root.replace(target)` 在本机 WinError 5 被拒，
连带 6 条备份门在 HEAD 就是红的 ⇒ **新表进对账清单之后的端到端恢复在本机没有实测**。
本轮把能在本机核的部分核了（manifest 的 `counted_tables` 含新表、归档里的库确实带了目录且不带别的项目的目录、
项目删除确实删净），端到端恢复留给 Linux CI，不拿"清单里有"当"恢复过了"。

### 下一阶段

K02 剩余：身份映射文档化（旧 `kind=thread/fact` 与新专用记录的对照）与旧库→新代码的真迁移证明；
以及 §8 第 2 条那句裁定落地后再收口版本语义。K03（事件、关系阶段、故事线节点）依赖 K02 的身份与唯一键结论。

> 提示（2026-09-26 统一归档后补）：本页最后一段记到 K02。K03 片 1（故事位置与关系阶段）与片 2
> （事件与故事线节点）的实施记录按新规则写在[开发档案](../DEVELOPMENT.md)
> `DEV-20260926-002` / `DEV-20260926-003`，不在本页追加流水账。

## 后续阶段记录模板

每阶段追加：日期/实施者、开工前置、具体修改、数据与兼容影响、RED 命令及预期失败、GREEN 与回归结果、UI/实际输入证据、环境阻塞、退出条件逐项结论、下一阶段。保留历史记录，不以更新总表替代证据。
