> 历史快照：2026-09-26 统一开发档案前的计划索引。正文保留当时描述；当前状态与更正见 [开发档案](../../DEVELOPMENT.md)。

# StoryIDE 计划入口与状态

更新：2026-09-22。本页用于区分当前执行、已交付基线、延期与历史方案；具体任务状态以实施进度和实际代码为准。本页不把历史计划的完成声明当作本轮实测。

## 当前唯一开发主线

执行 [0.6.0 Python pi-agent-core 重写计划](../../superpowers/plans/2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md)，查看 [专项进度](../../superpowers/plans/../../implementation/v0.6.0-python-pi-agent-core-progress.md)。P 线已收口入库（§8 验收 1/2/3/5/6 成立，4 的真实 Provider 复跑按作者 2026-09-25 裁定**记名跳过**）。**前端 F01–F07 已收口交付（2026-09-25，[F 专项进度](../../superpowers/plans/../../implementation/v0.6.0-frontend-workspace-progress.md)）**，**当前在 [K 计划](../../superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)：K01 已于 2026-09-26 交付完成，下一项 K02**。收口不等于全绿，事实按记名保留：最后一次 `test:browser` 为 91 passed / 2 failed，红的是两条 perf 预算读数且归因未定；全量后端 24 failed 与 F05 干净 worktree 基线**逐条同名**，绿侧 +8。F01 回交的三条缺口都已裁完：G1「后端补 session `attention` 字段」落在 F05，G3「主题新增跟随系统」落在 F02，G2 结论是 Composer 只显示模型摘要不提供切换。留给作者的 5 项处置见 F 进度「交给作者的清单」；作者 2026-09-25 已逐项给口径，其中 **U13 与浏览器测试隔离两条单列修复，不并入 K01 的"无运行时代码"范围**，且隔离证明前不再跑整套浏览器门。

```text
已交付 0.4.0
    → 0.6.0 Python core：P01…P10 已收口入库
    → 前端体验改进 F01…F07 已收口交付（2026-09-25；遗留项记名，版本未定）
    → 故事知识与任务上下文 K01…K10：**K01 交付完成（2026-09-26，退出条件差 3 条），K02 待开工**（版本未定）
    → 后端整理 R01…R09（K 收口后执行，版本未定）
    → 能力补齐 N01…N10（原 B05 重排，R 收口后执行，版本未定）
    → 整体打磨 M01…M07（N 收口后执行，版本未定）

原 B05：按 K/R/N 去重分配，不执行旧五项原序列；全局后端整理按 R 接续
Node sidecar / TS 插件原样兼容 / 旧 L/H 执行序列：不执行
```

后端收口后接续 [前端工作区改进计划](../../superpowers/plans/2026-09-22-frontend-workspace-polish-plan.md)，参考作者提供的深色低干扰工作区样式，在现有 React 前端上增量改进。开工条件见 F01；B05/全局分层不自动成为本计划前置。

生产切换**已经发生**：P09 第 3 步把默认引擎翻到 Python core，P10 让旧模型循环退出。现在生产路径唯一的活动模型循环是 `backend/agent_core/agent_loop.py`，每会话绑定哪个引擎由 `backend/agent_runtime/selection.py` 的判据决定并一次写死。「P03–P06 的 core/Provider 验证不等于生产切换」这句话从现在起只用于解释当时的实施顺序，不再描述当前运行时。

前端 F01–F07 收口后接续 [故事知识与任务上下文 K 计划](../../superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)，合并知识图谱演进、作者功能收敛与上下文重构，由后续 Qwen 按阶段实施。**F 已于 2026-09-25 收口，K 的前置满足，K01（复核 + 数据字典 + 夹具与选择基线）已开工**；每次交接只接一个未完成阶段，也不重新解释 P 的验收结论。

## 文档角色

2026-09-25 最新接续顺序 **F → K → R → N → M**：[后端整理 R01–R09](../../superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md)（[R 进度](../../superpowers/plans/../../implementation/backend-organization-progress.md)）在 K 后整理职责；作者要求重排原 B05，按[盘点台账](../../superpowers/plans/../../implementation/b05-reassessment-2026-09-25.md)由 K 承担知识语义、R 承担 API/生命周期，再由[能力补齐 N01–N10](../../superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md)（[N 进度](../../superpowers/plans/../../implementation/backend-capabilities-progress.md)）补剩余长任务/调度/事件保留/运维。最后执行[整体打磨 M01–M07](../../superpowers/plans/2026-09-25-storyide-polish-qwen-handoff-plan.md)（[M 进度](../../superpowers/plans/../../implementation/storyide-polish-progress.md)）。各阶段关闭自身数据/授权缺陷；R/N/M 仅规划，尚未实施。

| 文档 | 状态与用途 |
| --- | --- |
| [PRODUCT](../../superpowers/plans/../../../PRODUCT.md) | 当前产品方向和作者控制边界；不是版本任务队列 |
| [AGENTS](../../superpowers/plans/../../../AGENTS.md) / [RTK](../../superpowers/plans/../../../RTK.md) | 工程约束、测试与运行边界；迁移按当前主计划的阶段执行 |
| [项目规划](../../superpowers/plans/../../PROJECT_PLAN.md) | 当前排期摘要；其历史汇编不能覆盖本入口 |
| [0.4.0 工作区主计划](../../superpowers/plans/2026-09-20-storyide-0.4.0-agent-workspace-plan.md) / [T 交接](../../superpowers/plans/2026-09-20-storyide-0.4.0-qwen-handoff.md) | 已交付产品/契约基线，不重跑 T01 或重建 frontend |
| [旧 B04/B05 后端计划](../../superpowers/plans/2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md) | B04 由 T 吸收；原 B05 已按 2026-09-25 台账重排到 K/R/N，旧五项不直接执行 |
| [Python core P 计划](../../superpowers/plans/2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md) | **P01→P10 已实施完毕并入库推送**（`3710e1a`，评审三条在 `3ad6d6f`）；§8 六条 1/2/3/5/6 成立（5 的进度交付预算经作者重裁为 P95 ≤ 50 ms，整回合那一格仍按移交记）。**验收 4 第一次真跑过**（第六十二次，作者给临时凭据并授权）：provider 可达、拿到终态正文，但报告量出 `text_delta` 为 0 —— 混合帧丢通道那个真缺陷已在第六十三次修完（`MX122` 钉住）。**验收 4 仍不算结**：修完之后复跑一次才算，而复跑要**新的凭据 + 重新授权**（给过的那份出现在对话里，建议已按轮换处理）。`main` 上 CI 的三族红已逐条收口，且**推送后的 CI 复验已到位**：`f7639e3` 那一趟五个 job 全绿，`[perf]` 行里 `"cores":2` / `budgetVerdict:"withheld"` 真走过，a11y 装 CJK 字体后整门 69 passed（专项进度 §69）。版本已按作者 2026-09-24 核准抬到 `0.6.0` |
| [前端工作区改进 F 计划](../../superpowers/plans/2026-09-22-frontend-workspace-polish-plan.md) / [F 专项进度](../../superpowers/plans/../../implementation/v0.6.0-frontend-workspace-progress.md) | **F01–F07 已收口交付（2026-09-25）**。F01：契约表、U06 根因（自动折叠 + 展开入口点不动 + 折叠后只剩无意义色块，非整栏消失）、U01 跳变 604px、U10 横溢元凶、U03「未配置模型」是对作者说假话、U11 unknown 也拿到「重试」，三条回交缺口 G1/G2/G3。F02：侧栏四片修完（展开真会动、折叠内容 `inert`、窄屏改浮层抽屉）、死类名收成一条色板守卫并修掉 57 处、阅读栏 768px 与输入区贴底、主题三态并把 `config.defaultTheme` 接上（G3 由作者裁定为「新增跟随系统」）。F03 输入区收成两个菜单 + 模型摘要四态并修掉两条真缺陷；F04 审批卡说出目标/版本、unknown 换成服务端 `operations`+`reconcile` 出口、回复安全排版；F05 G1 后端补 `attention`；F06 设置弹层 modal 语义与焦点返回、窄屏抽屉自收、文稿状态跨放大保住撤销/滚动/选区；F07 离线 vendor 补齐 + 四档对比度实测修正。下一项 K01；本线遗留 5 项处置与作者口径记在 F 进度「交给作者的清单」，U13 与浏览器隔离单列修复 |
| [故事知识与任务上下文 K 计划](../../superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) / [专项进度](../../superpowers/plans/../../implementation/story-knowledge-context-progress.md) | **当前主线**。K01 **交付完成（2026-09-26）**，三轮记录都在[专项进度](../../superpowers/plans/../../implementation/story-knowledge-context-progress.md)：第 1 轮盘点（C01–C10 + N1–N8 + 新增表 11 处登记 checklist + Markdown 同步规则，见[契约盘点与数据字典](../../superpowers/plans/../../implementation/k01-contract-inventory.md)）；第 2 轮按作者复核**撤回 N1"漏传参数"**（参数确实传入 `backend/agent_tools.py:2200`，错因是跳行 `sed` 抽读），七个写入口逐条读全重写 N2；第 3 轮浏览器门隔离证明（**96 passed / 0 failed**，两条 perf 红关洞后不复现）+ 合成夹具与选择基线（长章章末约束不在包里、伏笔线被挤掉、同章内容进包两次、pov-limited 秘密在充足预算下进包）。**K01 退出条件仍差 3 条**（契约盘点文档 §8 末），不挡 K02。K02–K10 未实施，含 Qwen 开工提示词 |
| [后端整理 R 计划](../../superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md) / [专项进度](../../superpowers/plans/../../implementation/backend-organization-progress.md) | K10 后、N01 前；R01–R09 未开始，不重做 Agent core，原 B05 功能增量交给 N |
| [能力补齐 N 计划（原 B05）](../../superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md) / [专项进度](../../superpowers/plans/../../implementation/backend-capabilities-progress.md) | R09 后、M01 前；N01–N10 未开始，先复核去重，再补长任务/调度/诊断/保留/升级交付 |
| [旧 L 分层计划](../../superpowers/plans/2026-09-21-storyide-0.6.0-backend-layering-qwen-plan.md) | 仅保留历史处置参考；剩余范围改由新 R 计划负责，旧 L 正文与开工提示词不执行 |
| [旧 H / 0.7.0 方案](../../superpowers/plans/2026-09-21-storyide-0.7.0-harness-qwen-plan.md) | 历史撤销方案；不恢复 Node 或 TS 插件源码兼容承诺 |
| 2026-09-03 至 2026-09-19 的计划 | 历史需求、缺陷与实现证据；不自动视为已完成，也不是当前独立执行队列。可被 P 任务引用其不变量与测试，不能按原开工提示词重新实施 |

日期新不自动等于优先级高：具体产品/排期由作者最新决定；当前计划控制实施顺序，progress 提供证据，旧设计不能覆盖作者授权、项目隔离和数据一致性。

## 范围边界

- Python 移植覆盖固定源码版本的通用 core 和必要宿主接入，不宣称整个 pi 包/API 等价或 TS 插件可直接运行。
- Python Provider 当前范围按协议/能力矩阵定义；多个品牌使用同一兼容协议，不等于移植全部 pi-ai。
- 小说工作区继续有效；P 重构不重建前端、不恢复旧 Alpine 迁移、不增加通用插件市场。
- 真实 Provider、性能、包安装、Docker 等未验证项仍须如实记录；文档整理不能将它们改成完成。

审计范围、发现和修正见 [计划一致性审计](../../superpowers/plans/../../implementation/2026-09-22-plan-consistency-audit.md)。
