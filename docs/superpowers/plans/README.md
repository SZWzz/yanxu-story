# StoryIDE 计划入口与状态

2026-10-17：Harness 接入阶段的源码依赖与 main 合并验证见 [合并验收记录](../../implementation/harness-main-merge-verification.md)；后续 [SA00–SA09 子 Agent 计划](2026-10-17-story-subagent-implementation-plan.md) 保留，尚未自动启动。已落地的子任务能力在 SA00 复核后复用。

更新：2026-10-09。本页用于区分当前执行、已交付基线、延期与历史方案；具体任务状态以实施进度和实际代码为准。本页不把历史计划的完成声明当作本轮实测。

2026-10-08 Agent 会话库、记忆与故事知识库隔离：[实施方案](2026-10-08-agent-session-knowledge-mount-plan.md)定义独立 `agent.sqlite3`、可重建 `knowledge.sqlite3`、会话续接与经作者确认的项目记忆分域、历史按需搜索、按项目只读知识挂载、旧库/备份迁移与快速受理合同。S0–S5 已在当前工作树实施；全量 Python、clean vaultguard 与旧 vault 跨树恢复通过，浏览器及 clean-worktree 安装门的边界见[开发档案 DEV-20261009-001](../../DEVELOPMENT.md#dev-20261009-001)。未提交或推送。

2026-10-08 Agent 工具路由：[最终方案 v1](2026-10-08-agent-tool-routing-plan.md)统一采用任务约束、多意图语义召回、read/propose/generate/apply 四档过滤、依赖组装与有界发现。新增写作偏好/对话任务/故事事实标签，区分候选与本体修改。目标锁定 current-main，三树目录/schema 导出、run_bash 注册与 stage_material_change 自动采用差异见[核对报告](../../implementation/tool-routing-audit-2026-10-08/README.md)；禁止通用命令/文件写入替代结构化故事工具，context reader 默认二选一。TR00–TR06 尚未按本方案验收，预算/暴露模块同期 WIP 在 TR00 核对复用。已配置且通过评测的 Embedding 可用时走 hybrid，否则回到规则/发现；授权仍经原网关，checkpoint 绑定实际清单。本轮仅设计与只读导出，不声明模型质量或运行时验收。

2026-10-08 Agent 可靠性与作者工作流计划 AW00–AW11：按用户指示在隔离 worktree 完成实现与交接。实现阶段已完成；全量 Python/前端/浏览器门已运行但保留若干已分类的 WIP、平台与旧浏览器定位器失败，不宣称全项目全绿。修复排队写作任务被父 Agent working memory 更新立即判 stale 的问题。完整验收、命令、失败分类与未验证边界见[AW11 验收](../../implementation/agent-author-workflow-acceptance.md)、[AW11 交接](../../implementation/agent-author-workflow-handoff.md)、[开发档案 DEV-20261008-001](../../DEVELOPMENT.md#dev-20261008-001)。[实施计划](2026-10-06-agent-reliability-author-workflow-plan.md)的 AW11 已结项；未提交/推送。

2026-10-06 界面精修（UI 规范 v1 落地）：[设计规范](../../design/storyide-ui-spec.md) 是数值与规则的唯一真相，[实施计划](2026-10-06-ui-refinement-plan.md) 分 U01–U15 落地字阶收敛（退休 12px、补上正文档 14/1.75）、等宽数字、圆角与间距收口、三栏同构、输入区控制行重排，以及五个工作面的结构改动（故事资料分组、图谱表现、蓝图两栏与新建章节、交付告警块、设置分组）。设计稿是 Figma 页面 `StoryIDE · 前端精修 2026-10-06`（11 帧），改造前基线截图在 `.planning/2026-10-06-premium-ui-refresh/shots/`。规范 §8 列了九项代码已达标项，本轮不重复施工。

2026-10-05 面向作者的故事资料体验：[完整设计草案](../specs/2026-10-05-author-materials-experience-design.md)覆盖资料列表、八类预设详情与项目自定义资料类型；提出作者重点、空字段隐藏、专属档案、关系/剧情/秘密按需展开及可选扩展属性。自定义类型可有独立模板、分组和搜索，以普通资料或明确的预设档案方式承载；类型改名保ID、已使用类型可停用。当前仅交付产品方案，A–E 均未实施，未自动取代既有已批准设计或改变当前开发主线。设计与追加边界见开发档案 DEV-20261005-019 / -020。

上述资料体验已追加[DeepSeek实施方案](2026-10-05-author-materials-experience-deepseek-plan.md)与[可复制交接提示](../../implementation/author-materials-deepseek-handoff.md)：AM00–AM23分三批覆盖作者查阅/维护、自定义类型/属性/模板、复制/AI候选，固定模块、数据与接口合同、逐任务RED/GREEN和验收门。

进度（2026-10-06，承接执行会话 `muva765m-lf96mk`）：**AM00–AM23 已交付**（A–C 作者查阅/维护、D 数据/生命周期/HTTP、E 复制与 AI 候选均已闭环）；AM19 检索/笔记层保护由 DEV-20261006-001 闭合；AM15/AM16/AM18/AM20/AM22 已完成（只剩 AM22 的“多 owner 一次性采用”一处已记录收窄）。最终结论见[最终验收](../../implementation/author-materials-acceptance.md)、[A–C 验收](../../implementation/author-materials-ac-acceptance.md)、[D 阶段验收](../../implementation/author-materials-d-acceptance.md)与[最终交接](../../implementation/author-materials-handoff.md)。

2026-10-05 Agent 对话与输入区交互重整：[实施计划](2026-10-05-agent-composer-experience-plan.md) 的 A–F 已实施；复审问题已修正并复核。生产构建与全量浏览器 **136 passed**，Composer 最新聚焦回归 **54 passed**。全量 Vitest 与 Python `vaultguard` 最近一次完整结果仍有未归入本功能的项目级失败或 Windows 环境限制，详见[开发档案 DEV-20261005-005](../../DEVELOPMENT.md#dev-20261005-005)。改动留在 `codex/agent-composer` 隔离 worktree，未提交或推送。

2026-10-05 Agent 对话与输入区交互重整：[完整方案](2026-10-05-agent-composer-experience-plan.md)已按作者意见整合回答/执行记录/产物、Codex 风格 `/` 与 `@` 弹窗、目标模式、参考资料高级入口和 `+` 文档导入；当前是待评审方案，未实施，不改变当前开发主线。

2026-10-05 sqlite-vec 性能接续：[性能跟进计划](2026-10-05-sqlite-vec-performance-followup.md)覆盖同次 metadata 扫描复用、保留路径安全的 scandir 与等价资格/算分 SQL；每查询对账、原夹具和预算保持。实际进度与验证见[开发档案](../../DEVELOPMENT.md)，生产性能结论见[验收](../../implementation/sqlite-vec-acceptance.md)。

2026-10-04 AI-Novel-Writer 借鉴与创作入口：[章节能力融合方案](2026-10-04-ai-novel-writer-integration-luna-plan.md)继续覆盖后端成果投影、来源冻结、指定候选审稿/修稿及指定提纲；[前端工作流/入口方案](2026-10-04-frontend-workflow-entry-luna-plan.md)已按作者要求**暂时搁置**，等待“蓝图”入口位于“交付”上方的产品思路确定后修订。F01–F09 暂不执行；融合方案中依赖前端保护和端到端接线的验收门也已标出。状态变更见开发档案 DEV-20261004-038；两份方案均未实施验收。

2026-10-04 下一批检索优化：作者要求详细规划并排期，新增[SQLite + sqlite-vec SV00–SV09 实施计划](2026-10-04-sqlite-vec-retrieval-plan.md)，排在蓝图 B14 验收交接之后，单实施者预计 10–12 个工作日（含 1–3 天缓冲）。范围为普通 BLOB + 原生距离函数、向量空间身份、文件增量、显式刷新任务、现有设置与生命周期/生产路径性能验收；全部待实施，不把 vec0/模型更换夹带进首批，也不阻塞蓝图。D1 以蓝图交接与执行环境就绪为起点，见 DEV-20261004-045。

2026-10-04 剩余故事资料类型专属档案：Task 1–8 的 13 kind 目录/profile/详情策略已实施；Task 9 的资料范围定向验证通过，全项目浏览器门仍有未归入本专项范围的失败。人物与世界规则沿用既有模块；location/item 保留旧身份并兼容规范档案；event/thread/fact 仍以专用记录为准，旧实体只读显示。设计见[资料类型说明](../specs/2026-10-04-story-material-type-profiles-design.md)，步骤见[实施计划](2026-10-04-story-material-type-profiles.md)，验收边界见开发档案 DEV-20261004-035。

2026-10-04 故事资料旧兼容条目入口：旧 event/thread/fact 详情进入各自专用管理面的导航已实施，专项回归/typecheck/build 通过，见开发档案 DEV-20261004-036。导航不按名称关联、不迁移旧数据、不新建 profile。逐项诊断和模块边界见[设计说明](../specs/2026-10-04-story-material-legacy-entry-design.md)，步骤见[实施计划](2026-10-04-story-material-legacy-entry-plan.md)。项目级 browser gate 仍有 19 项未通过，本专项没有覆盖或关闭它们。

2026-10-03 世界规则简介与结构化设定：实施代码和定向验证已完成；完整回归中的环境阻塞与既有前端失败见开发档案 DEV-019。简介保留 `summary`，规则设定和所属世界分属独立模块；不适用的通用关系、章节、事实、时点、知情披露和人物区块从 `world_rule` 详情隐藏。边界见[设计说明](../specs/2026-10-03-world-rule-profile-design.md)，步骤见[实施计划](2026-10-03-world-rule-profile.md)，执行记录见[开发档案](../../DEVELOPMENT.md#dev-20261003-019)。

2026-10-03 全部故事资料类型的删除：设计边界见[删除设计说明](../specs/2026-10-03-story-entity-deletion-design.md)，执行步骤见[实施计划](2026-10-03-story-entity-deletion-plan.md)，实际验证与未运行的宽套件见[开发档案 DEV-015](../../DEVELOPMENT.md#dev-20261003-015)。删除项目资料及其结构化关联；章节正文和媒体文件保留；仍绑定规则的世界拒绝删除。

2026-10-03 作者故事资料模型与体验增强：已完成实施，四领域阶段和审查修正的事实与验证边界见[开发档案 DEV-010–014](../../DEVELOPMENT.md#dev-20261003-014)；设计边界见[设计说明](../specs/2026-10-03-author-story-materials-design.md)，步骤与验收条件见[实施计划](2026-10-03-author-story-materials-plan.md)。关系校验、关系类型目录、人物档案、规则归属/同步、时点投影分别位于专责模块；Store facade 与详情面板只委托/接线。

2026-10-02 逐帧视觉复核发现：Figma 新旧 surface/border 变量混用、对话面板 metrics、768px 轨道位置、设置 213 三组排布等仍与当前工作树不一致。当前改进目标见 [视觉差异盘点](../../implementation/figma-visual-audit-2026-10-02.md) 与 [视觉一致性实施计划](2026-10-02-figma-visual-parity.md)。旧状态表里的功能完成标记不代表像素级视觉验收。

2026-10-02 后端巨石拆分：盘点见 [后端巨石职责盘点](../../implementation/backend-monolith-inventory.md)（DEV-20261002-012），拆分顺序、差分方案与每步验收见 [后端巨石拆分计划](2026-10-02-backend-monolith-extraction-plan.md)。实施从第 1 步 `backend/utils.py` 开始。

2026-10-02 用户追加故事资料编辑性改进，实施目标见 [故事资料详情编辑设计](../specs/2026-10-02-story-data-detail-editing-design.md) 与 [实施计划](2026-10-02-story-data-detail-editing.md)。实施完成，已通过后端源码编译、前端类型检查、生产构建与浏览器表单入口核对；章节关联继续由故事线维护，实体范围判定保持服务端只读。

2026-10-03 用户批准故事资料详情页优化；目标、响应式范围与验收条件见 [设计稿](../specs/2026-10-03-story-materials-detail-optimization-design.md) 与 [实施计划](2026-10-03-story-materials-detail-optimization.md)。当前实施事实以开发档案为准。

## 当前唯一开发主线

2026-10-01 阶段更新：N01–N10 已验收关闭（DEV-20261001-098），证据见 [N10 验收](../../implementation/n-acceptance.md) 与 [N→M 交接](../../implementation/n-handoff.md)。作者已要求按 GitHub 最新 main 执行 [M01–M07 详细实施计划](2026-09-30-todo-implementation-plan.md)；M01–M07 已实施（DEV-20261001-099 至 DEV-20261001-117），OPEN-038/039 已关闭。M07 前端与生产 Browser 门通过；环境受限、未验证门及性能比较边界见 [M 验收](../../implementation/m-acceptance.md)与[M 交接](../../implementation/m-handoff.md)。当前事实见 [M 基线](../../implementation/m-baseline.md)、[M 合同](../../implementation/m-contracts.md)与开发档案；[M 计划编制时初始状态快照](../../implementation/m-todo-progress.md)仅作历史。

2026-10-01 V 线（Figma 提案）实施状态：V01–V08 已全部落地（图谱工作面截断出口、设置弹层改成 7 组独立页、详情卡可见性与披露、形象图 `story_assets`；V06/V07 复核确认在 M 期间落地）。作者 2026-10-02 追加「完全按照 Figma 实现所有提案」后，本轮补齐了首屏 101/102/103（浅深）、窄屏 201/202/203、附录 A 007/008/009（含服务端项目计数）、附录 B 012/014/016/017、图谱 214/215/216 的力导向与虚线受限边，以及工作面 204 关联四行式 / 205 交付行列 / 210 检索试跑 / 217 三段式。**当前事实以 [逐帧状态总表](../../implementation/figma-proposal-status.md) 为准**；V 线历史记在 [V 实施进度](../../implementation/figma-frontend-proposal-progress.md)。

2026-10-01 N01–N10 已交付并验收关闭（N04 见 DEV-20260930-091，N05 见 DEV-20260930-092，N06 见 DEV-20260930-093，N07 见 DEV-20260930-094，N08 见 DEV-20260930-095，N10 见 DEV-20261001-098）：[N01–N10 详细方案](2026-09-25-backend-capabilities-qwen-plan.md)的当前合同、B05 去重与隔离基线见 [N 合同](../../implementation/n-contracts.md) 和 [N 基线](../../implementation/n-baseline.md)。最终 P06 A/B 固定门已通过。旧 API、插件及示例、主题、语言包和验收证据继续保留；[RET 专项实施期](2026-09-29-legacy-retirement-plan.md)的删除仍须独立兼容窗口与作者确认。M01–M07 已完成实施，真实 Provider canary 仍依既有 author-gated 约束不运行。

R 主计划 [R01–R09 后端整理](2026-09-25-backend-organization-qwen-handoff-plan.md) 已完成验收；DEV-079 独立复核发现的 app 路由隔离、删除恢复、Provider 慢流刷新三项缺口由 DEV-080 修复并复核，当前全量 Python **1734 passed**，新 P06 A/B 正式窗口满足预算。R→N 最终交接见[handoff](../../implementation/backend-organization-handoff.md)。R01–R08 的边界与历史证据保留如下：R05 最终模型输入 fingerprint、history/backup 协作由 328 项聚焦回归复核（DEV-20260929-056）。R06 完成工具 contracts/schema、scope/path/context 与历史 projector/window/filter policy、story context/search/read/report、file/memory/proposal/narrative workflow adapters、task/turn-order/approval/SSE 宿主协调、唯一 tool-definition catalog、Skills 与 command/Git adapters；76 项目录合同保持，860 项 Agent/core/runtime/story 回归通过（DEV-20260929-057–072）。`agent_tools` 保留唯一 authorization/journal gateway 和兼容 facade，授权无旁路。R07 项目 lifecycle/cache、ZIP、attachment 与 archive temp services 已完成（DEV-20260929-073–075、080）。R08 依赖/纯模块 I/O/router 注册守卫、setuptools 覆盖与安装布局见 DEV-20260929-076。共享工作树保留既有用户与审查材料；clean install 在隔离的当前源码快照执行，没有调整用户 index。

已交付基线：P 线已收口入库（§8 验收 1/2/3/5/6 成立，4 的真实 Provider 复跑按作者 2026-09-25 裁定**记名跳过**）；F01–F07 已完成，详细证据见 [F 专项进度](../../implementation/v0.6.0-frontend-workspace-progress.md) 和开发档案。作者指定的 [K01–K10 故事知识与任务上下文计划](2026-09-22-story-knowledge-context-qwen-plan.md) 已全部通过退出复核（DEV-20260928-029）；性能、范围、迁移与兼容证据见 [K10 验收与交付](../../implementation/k10-acceptance.md)。OPEN-018 仍未裁定，现有界面只表达故事时点，不替代稿件顺序语义。真实 Provider 写作质量仍单独等待作者授权；后续开发按路线图执行，不因 K 计划完成而自动开工。当前事实与证据以 [开发档案](../../DEVELOPMENT.md) 为准。

```text
已交付 0.4.0
    → 0.6.0 Python core：P01…P10 已收口入库
    → 前端体验改进 F01…F07：已交付
    → 故事知识与任务上下文 K01…K10：退出记录与后续修复见开发档案
    → R01…R09 后端整理：已验收并关闭复核缺口（DEV-20260929-078、080）
    → N01…N10 能力补齐：已验收关闭 → M01…M07 已实施；验收限制见 M 验收

原 B05 剩余能力由 N 承接；后端结构整理由 R 承接，均不重开旧 L/H 序列
Node sidecar / TS 插件原样兼容 / 旧 L/H 执行序列：不执行
```

后端收口后接续 [前端工作区改进计划](2026-09-22-frontend-workspace-polish-plan.md)，参考作者提供的深色低干扰工作区样式，在现有 React 前端上增量改进。开工条件见 F01；B05/全局分层不自动成为本计划前置。

生产切换**已经发生**：P09 第 3 步把默认引擎翻到 Python core，P10 让旧模型循环退出。现在生产路径唯一的活动模型循环是 `backend/agent_core/agent_loop.py`，每会话绑定哪个引擎由 `backend/agent_runtime/selection.py` 的判据决定并一次写死。「P03–P06 的 core/Provider 验证不等于生产切换」这句话从现在起只用于解释当时的实施顺序，不再描述当前运行时。

前端 F01–F07 与故事知识/任务上下文 K01–K10 均已收口。K 阶段证据、遗留作者决定及退出状态由开发档案维护；真实 Provider 写作质量不由 stub 结果替代。

## 文档角色

| 文档 | 状态与用途 |
| --- | --- |
| [PRODUCT](../../../PRODUCT.md) | 当前产品方向和作者控制边界；不是版本任务队列 |
| [AGENTS](../../../AGENTS.md) / [RTK](../../../RTK.md) | 工程约束、测试与运行边界；迁移按当前主计划的阶段执行 |
| [项目规划](../../PROJECT_PLAN.md) | 当前排期摘要；其历史汇编不能覆盖本入口 |
| [后续待办](../../FUTURE_WORK.md) | TODO-001～013 已排入 M；逐项实施状态与其余一般候选的权威清单 |
| [M01–M07 TODO 实施计划](2026-09-30-todo-implementation-plan.md) / [M 验收](../../implementation/m-acceptance.md) / [M 交接](../../implementation/m-handoff.md) | M01–M07 已实施；M 验收列出通过、环境阻塞和未验证门；[计划初始快照](../../implementation/m-todo-progress.md)不作进度日志 |
| [V01–V08 Figma 前端提案计划](2026-10-01-figma-frontend-proposal-plan.md) / [V 实施进度](../../implementation/figma-frontend-proposal-progress.md) / [**逐帧状态总表**](../../implementation/figma-proposal-status.md) | V 线全部落地；作者 2026-10-02 追加「按 Figma 实现全部提案」后，首屏 101/102/103＋窄屏 201/202/203、附录 A 007/008/009、附录 B 014/016/017、图谱 214/215/216 与工作面 204/205/210/217 的差距都已补齐。**当前状态、逐帧判据与仍存差距以 [逐帧状态总表](../../implementation/figma-proposal-status.md) 为准**（Provider 下拉按作者裁定待定；深色 214 的未绑定图标与 207 的 h1/h2 横线属设计文件侧待收） |
| [0.4.0 工作区主计划](2026-09-20-storyide-0.4.0-agent-workspace-plan.md) / [T 交接](2026-09-20-storyide-0.4.0-qwen-handoff.md) | 已交付产品/契约基线，不重跑 T01 或重建 frontend |
| [B04/B05 后端计划](2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md) | B04 由 T 任务吸收；B05-01…05 全部延期，包括 B05-04 |
| [Python core P 计划](2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md) | **P01→P10 已实施完毕并入库推送**（`284c325`，评审三条在 `49b0f82`）；§8 六条 1/2/3/5/6 成立（5 的进度交付预算经作者重裁为 P95 ≤ 50 ms，整回合那一格仍按移交记）。**验收 4 第一次真跑过**（第六十二次，作者给临时凭据并授权）：provider 可达、拿到终态正文，但报告量出 `text_delta` 为 0 —— 混合帧丢通道那个真缺陷已在第六十三次修完（`MX122` 钉住）。**验收 4 仍不算结**：修完之后复跑一次才算，而复跑要**新的凭据 + 重新授权**（给过的那份出现在对话里，建议已按轮换处理）。`main` 上 CI 的三族红已逐条收口，且**推送后的 CI 复验已到位**：`ead4138` 那一趟五个 job 全绿，`[perf]` 行里 `"cores":2` / `budgetVerdict:"withheld"` 真走过，a11y 装 CJK 字体后整门 69 passed（专项进度 §69）。版本已按作者 2026-09-24 核准抬到 `0.6.0` |
| [前端工作区改进 F 计划](2026-09-22-frontend-workspace-polish-plan.md) / [F 专项进度](../../implementation/v0.6.0-frontend-workspace-progress.md) | **F01–F07 已交付**。F 的完整范围、退出证据与遗留项见专项进度；真实 Provider 复跑、vendor 跨平台和非 F 线问题仍按各自授权/环境状态追踪。 |
| [故事知识与任务上下文 K 计划](2026-09-22-story-knowledge-context-qwen-plan.md) / [K 专项历史](../../implementation/story-knowledge-context-progress.md) | K01–K10 退出复核通过（DEV-20260928-029）；K10 验收细节见 [K10 交付记录](../../implementation/k10-acceptance.md)。OPEN-018 与真实 Provider 质量保持各自状态。 |
| [后端整理 R01–R09 计划](2026-09-25-backend-organization-qwen-handoff-plan.md) / [R 合同台账](../../implementation/backend-organization-contracts.md) / [R 历史进度](../../implementation/backend-organization-progress.md) | 已验收；DEV-080 修复并复核 R02/R07/R09 三项缺口，全量 Python 与新 P06 A/B 通过；后续 N01–N10 已全部验收。 |
| [能力补齐 N01–N10 计划](2026-09-25-backend-capabilities-qwen-plan.md) / [N 合同](../../implementation/n-contracts.md) / [N 验收](../../implementation/n-acceptance.md) / [N 交接](../../implementation/n-handoff.md) | **N01–N10 已验收关闭**：端到端链、contract differential、旧库恢复、Python/前端/安装/Docker/夹具与固定 P06 A/B 门均通过；M01 基线/合同阶段已开始，产品功能尚未实施。 |
| [后端巨石拆分计划](2026-10-02-backend-monolith-extraction-plan.md) / [巨石职责盘点](../../implementation/backend-monolith-inventory.md) | 六步拆分顺序与六道差分门（D1 公共面冻结、D2 身份等价、D3 搬移不改写、D4 无回指、D5 调用点零改动、D6 打包/锚点）；第 1 步 `utils.py` 拆 7 个平铺模块并留 facade |
| [旧 L 分层计划](2026-09-21-storyide-0.6.0-backend-layering-qwen-plan.md) | 顶部任务处置表有效；历史 L 正文不执行；剩余全局分层 P10 后重估 |
| [旧 H / 0.7.0 方案](2026-09-21-storyide-0.7.0-harness-qwen-plan.md) | 历史撤销方案；不恢复 Node 或 TS 插件源码兼容承诺 |
| 2026-09-03 至 2026-09-19 的计划 | 历史需求、缺陷与实现证据；不自动视为已完成，也不是当前独立执行队列。可被 P 任务引用其不变量与测试，不能按原开工提示词重新实施 |

日期新不自动等于优先级高：具体产品/排期由作者最新决定；当前计划控制实施顺序，progress 提供证据，旧设计不能覆盖作者授权、项目隔离和数据一致性。

## 范围边界

- Python 移植覆盖固定源码版本的通用 core 和必要宿主接入，不宣称整个 pi 包/API 等价或 TS 插件可直接运行。
- Python Provider 当前范围按协议/能力矩阵定义；多个品牌使用同一兼容协议，不等于移植全部 pi-ai。
- 小说工作区继续有效；P 重构不重建前端、不恢复旧 Alpine 迁移、不增加通用插件市场。
- 真实 Provider、性能、包安装、Docker 等未验证项仍须如实记录；文档整理不能将它们改成完成。

审计范围、发现和修正见 [计划一致性审计](../../implementation/2026-09-22-plan-consistency-audit.md)。
