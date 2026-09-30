# StoryIDE 后端整理：进度与交接

> 历史记录（2026-09-26 起）：后续开发记录、当前状态及更正统一维护在 [开发档案](../DEVELOPMENT.md)。本文件保留原始正文，不再追加阶段流水账；下文的“当前/下一步/待裁”是当时记述，不能作为最新开工或授权依据。

> 2026-09-28 入口修复：原详细计划文件在当前树缺失，现已按当前代码与本页九阶段定义[重新补写](../superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md)，不是恢复原稿。计划编写与验证见 DEV-20260928-032。R01–R03 已收口；R03 browser、SSE cursor/reconnect/cancel、240 条路由对照与未知 API 404 的最终证据见 DEV-20260929-047。K 修复后基线由 R01 重新采集，下面历史“等待”口径不替代最新状态。

更新：2026-09-29。R01–R09 的历史阶段验收见 DEV-078；独立复核发现的 R02 app 路由隔离、R07 删除恢复和 R09 慢流刷新缺口已由 DEV-080 修复并重验。全量 Python **1734 passed**，本轮 P06 A/B 正式窗口满足固定预算。N01 尚未启动；当前事实以开发档案 DEV-080 与[R→N 交接](backend-organization-handoff.md)为准。

权威入口：[R01–R09 后端整理与 Qwen 交接计划](../superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md)。最新顺序 F → K → R → N → M，版本/日期未定；作者要求重排原 B05，剩余功能由[新 N 计划](../superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md)在 R09 后承接。R 原结构范围不变，旧 L/B05 提示词不执行。

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| R01 | K 后基线、契约与迁移清单 | 已收口（DEV-20260929-033） |
| R02 | 配置、装配与生命周期 | 已收口；app factory 使用静态路由快照，各 app 插件路由隔离由 DEV-080 回归验证 |
| R03 | HTTP 路由、依赖与错误 | 已收口；240 条路由合同、browser、SSE cursor/reconnect/cancel、未知 API 404 退出门完成（DEV-20260929-047） |
| R04 | 文稿用例和文件/数据库边界 | 已收口（DEV-20260929-050） |
| R05 | 故事/K 用例与持久化 | 已收口（DEV-20260929-056）：候选提交事务、时点规则、schema owner、事件—节点 CAS、图范围后截断、最终模型输入 fingerprint、snapshot/history/backup 回归 |
| R06 | Agent 用例与工具组织 | 已收口（DEV-20260929-072）；contracts/schema、scope/history/window/filter policy、story context/search/read/report、file/memory/proposal/narrative workflow adapters、command/Git、task/turn-order/approval/SSE host 与唯一 tool catalog 已归位；76 工具合同保持，通过 860 项 Agent/core/runtime/story 回归（DEV-20260929-057–072）。唯一 authorization/journal gateway 与无绕行检查通过 |
| R07 | 项目、备份和辅助宿主服务 | 已收口；项目 lifecycle/cache、backup/restore、附件写入与 archive temp owner 已迁；删除意图可跨 runtime 重试，清理期阻止 ID 重用（DEV-20260929-073–075、080） |
| R08 | 兼容、依赖守卫与安装包 | 已收口（DEV-20260929-076）；隔离干净源码快照的 Docker/release gate 与 wheel 仓库外安装全过。当前共享工作树有 25 个未入索引 backend 文件，直接本地 clean-checkout 判据仍拒绝；未改用户 index |
| R09 | 全链路复验与移交 N | 已验收并由 DEV-080 复核慢流：全量 Python **1734 passed**；Provider/宿主小帧有 50 ms 最大刷新等待；新 P06 A/B、前端/browser、旧库与遗留 vault、合同、安装、Docker、core-only demo 和文档门通过（DEV-078、080） |

## 规划证据

静态读取 main、project_context、story_state、Agent 文件、CLI、pyproject 及旧 L/B05 计划。确认当前需要重点盘点装配、路由和领域职责；未以文件大小判定缺陷，未运行产品测试。保留 agent_core/agent_runtime 与现有事务/恢复协议；K 后接口以 R01 实采为准。

本轮新增计划/进度并同步索引、总规划、旧 L 状态及 M 前置，未改产品代码，未启动 Qwen，未调用真实模型或接触真实 vault。

文档验证：PowerShell 原生只读检查 10 份文档、156 个本地链接、围栏配对、R01–R09 顺序及新文件行尾空白通过；`git diff --check -- docs` 通过。无产品测试结果，本轮只验证交接文档。

## 开工记录要求

每片记录 HEAD/工作树、源符号→目标路径、调用者、兼容面、配置/资源/事务所有者、特征测试基线、RED/GREEN、回归/差分/安装证据、例外和下一片。契约台账 `backend-organization-contracts.md` 在 R01 采集后创建，现在不填伪造基线。

已存在问题与 R 新回归分开。数据正确性、授权、unknown 与项目隔离阻塞不得遗留到 M；环境未测项只有在影响范围明确并有作者裁定时才可记名移交。
