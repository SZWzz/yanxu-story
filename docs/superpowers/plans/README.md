# StoryIDE 计划入口与状态

更新：2026-09-22。本页用于区分当前执行、已交付基线、延期与历史方案；具体任务状态以实施进度和实际代码为准。本页不把历史计划的完成声明当作本轮实测。

## 当前唯一开发主线

执行 [0.6.0 Python pi-agent-core 重写计划](2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md)，查看 [专项进度](../../implementation/v0.6.0-python-pi-agent-core-progress.md)。P 线已收口入库（§8 验收 1/2/3/5/6 成立，4 的真实 Provider 复跑按作者 2026-09-25 裁定**记名跳过**）。**开发主线已接到前端 F 计划**：F01 界面基线与后端交接复核已于 2026-09-25 完成（[F 专项进度](../../implementation/v0.6.0-frontend-workspace-progress.md)），下一项是 F02；F01 回交的三条契约缺口 G1/G2/G3 里，G1 与 G3 等作者裁定。

```text
已交付 0.4.0
    → 0.6.0 Python core：P01…P10 已收口入库
    → 当前 前端体验改进 F01…F07：F01 完成，F02 待开工（版本未定）
    → 故事知识与任务上下文 K01…K10（F 收口后执行，版本未定）

B05 五项、全局后端分层：延期待排，不是 P 任务前置
Node sidecar / TS 插件原样兼容 / 旧 L/H 执行序列：不执行
```

后端收口后接续 [前端工作区改进计划](2026-09-22-frontend-workspace-polish-plan.md)，参考作者提供的深色低干扰工作区样式，在现有 React 前端上增量改进。开工条件见 F01；B05/全局分层不自动成为本计划前置。

生产切换**已经发生**：P09 第 3 步把默认引擎翻到 Python core，P10 让旧模型循环退出。现在生产路径唯一的活动模型循环是 `backend/agent_core/agent_loop.py`，每会话绑定哪个引擎由 `backend/agent_runtime/selection.py` 的判据决定并一次写死。「P03–P06 的 core/Provider 验证不等于生产切换」这句话从现在起只用于解释当时的实施顺序，不再描述当前运行时。

前端 F01–F07 收口后接续 [故事知识与任务上下文 K 计划](2026-09-22-story-knowledge-context-qwen-plan.md)，合并知识图谱演进、作者功能收敛与上下文重构，由后续 Qwen 按阶段实施。本轮仅规划；不提前实施 K，也不重新解释 P 的验收结论。

## 文档角色

| 文档 | 状态与用途 |
| --- | --- |
| [PRODUCT](../../../PRODUCT.md) | 当前产品方向和作者控制边界；不是版本任务队列 |
| [AGENTS](../../../AGENTS.md) / [RTK](../../../RTK.md) | 工程约束、测试与运行边界；迁移按当前主计划的阶段执行 |
| [项目规划](../../PROJECT_PLAN.md) | 当前排期摘要；其历史汇编不能覆盖本入口 |
| [0.4.0 工作区主计划](2026-09-20-storyide-0.4.0-agent-workspace-plan.md) / [T 交接](2026-09-20-storyide-0.4.0-qwen-handoff.md) | 已交付产品/契约基线，不重跑 T01 或重建 frontend |
| [B04/B05 后端计划](2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md) | B04 由 T 任务吸收；B05-01…05 全部延期，包括 B05-04 |
| [Python core P 计划](2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md) | **P01→P10 已实施完毕并入库推送**（`284c325`，评审三条在 `49b0f82`）；§8 六条 1/2/3/5/6 成立（5 的进度交付预算经作者重裁为 P95 ≤ 50 ms，整回合那一格仍按移交记）。**验收 4 第一次真跑过**（第六十二次，作者给临时凭据并授权）：provider 可达、拿到终态正文，但报告量出 `text_delta` 为 0 —— 混合帧丢通道那个真缺陷已在第六十三次修完（`MX122` 钉住）。**验收 4 仍不算结**：修完之后复跑一次才算，而复跑要**新的凭据 + 重新授权**（给过的那份出现在对话里，建议已按轮换处理）。`main` 上 CI 的三族红已逐条收口，且**推送后的 CI 复验已到位**：`ead4138` 那一趟五个 job 全绿，`[perf]` 行里 `"cores":2` / `budgetVerdict:"withheld"` 真走过，a11y 装 CJK 字体后整门 69 passed（专项进度 §69）。版本已按作者 2026-09-24 核准抬到 `0.6.0` |
| [前端工作区改进 F 计划](2026-09-22-frontend-workspace-polish-plan.md) / [F 专项进度](../../implementation/v0.6.0-frontend-workspace-progress.md) | **F01 已完成（2026-09-25）**：契约表、U06 根因（自动折叠 + 展开入口点不动 + 折叠后只剩无意义色块，非整栏消失）、U01 跳变 604px、U10 横溢元凶、U03「未配置模型」是对作者说假话、U11 unknown 也拿到「重试」，以及三条回交缺口 G1/G2/G3。下一项 F02（骨架与侧栏，不等 G1/G3）；不从浏览器注入 Provider 权威字段 |
| [故事知识与任务上下文 K 计划](2026-09-22-story-knowledge-context-qwen-plan.md) / [专项进度](../../implementation/story-knowledge-context-progress.md) | F01–F07 收口后执行；K01–K10 未实施，含 Qwen 开工提示词 |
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
