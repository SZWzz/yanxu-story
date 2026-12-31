# N 能力补齐：合同与去重台账

更新：2026-10-01。状态：**N01–N10 已交付并验收关闭**；最终代码下两次 P06 A 长答 P95 为 79.719 ms、78.385 ms，最终 P06 B 正文 delta P95 为 44.669 ms，均满足固定门。验收与交接见 [N10 验收](n-acceptance.md) 和 [N10 交接](n-handoff.md)。N10 复验见 [DEV-20261001-098](../DEVELOPMENT.md)。N07 见 [DEV-20260930-094](../DEVELOPMENT.md)，N08 见 [DEV-20260930-095](../DEVELOPMENT.md)，N09 见 [DEV-20260930-096](../DEVELOPMENT.md) 与 [升级证明](n-upgrade-proof.md)。N02-D 见 [DEV-20260930-086](../DEVELOPMENT.md)，N03-A 见 [DEV-20260930-087](../DEVELOPMENT.md)，N03-B 见 [DEV-20260930-088](../DEVELOPMENT.md)，N03-C/D 见 [DEV-20260930-089](../DEVELOPMENT.md) 与 [DEV-20260930-090](../DEVELOPMENT.md)，N04 见 [DEV-20260930-091](../DEVELOPMENT.md)，N05 见 [DEV-20260930-092](../DEVELOPMENT.md)，N06 见 [DEV-20260930-093](../DEVELOPMENT.md)。本文冻结后续切片的边界，不表示下表“剩余缺口”已实现。

依据：[N01–N10 计划](../superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md)、[B05 去重台账](b05-reassessment-2026-09-25.md)、[R→N 交接](backend-organization-handoff.md)、K10 交付与 DEV-080。当前实测环境和基线见 [N 基线](n-baseline.md)。

## 1. 当前代码支撑的身份图

```mermaid
flowchart LR
  P[project_id：服务端解析] --> S[Agent session]
  S --> T[turn：session_id + request_id 唯一]
  T --> A[attempt：turn_id + attempt_no]
  A --> O[operation：tool_call_id + args_hash]
  A --> R[staged artifact：session/turn/attempt]
  O --> C[作者授权后的 commit / 应用结果]
  T --> E[持久事件：session sequence]
  T --> H[history / checkpoint]
  PT[Agent task] --> I[稳定 task item]
  PT --> B[有序 batch]
  B --> BI[batch item：task/item/project]
  BI --> T
  BI --> A
  I --> L[显式 session link]
  L --> S
```

**现状**从 `backend/agent_store.py#AgentStore._initialize`、`#create_session`、`#create_turn`、`#claim_attempt`、`#create_operation`、`#_stage_artifact_connection`、`#append_event` 和 `backend/agent_service_lifecycle.py#_schedule_queued_attempts` 得到：会话、回合、attempt、操作、checkpoint、history envelope、artifact 与事件已有耐久记录；Agent 表行都带 `project_id`。`request_id` 在 session 内唯一；attempt 使用 turn 与 attempt 编号、run ID、lease token；operation 使用 operation ID、tool call 和参数 hash；artifact 保留版本、base fingerprint 与源 manifest。

N02-A/B 已增加 task、task item 和显式 task↔session 关联；N02-C 已增加可审阅摘要与作者决定；N02-D 已在现有对话内接入任务选择、目标/会话关系和摘要/决定审阅。N03-A 新增有序 batch/item 账本，在既有消息创建 turn 和 attempt 的事务内记录 turn_id、attempt_id、run_id；批次计数从 attempt/turn 持久状态派生。N03-B 新增耐久 pause 控制账本；N03-C 已证明安全暂停边界、按 ordinal 串行 claim、重启阻塞与显式 CAS resume，并在继续前复核未完成目标版本、会话授权、attempt 预算形状和 operation/lease 状态。N03-D 在现有对话面板创建 batch、展示 completed/total 与各状态计数、把显式选中的 item 绑定到既有消息入口，并从服务端恢复刷新后的批次状态；不自动派发下一项。N04 为每 attempt 保存 usage 和 retry source，批次累计从 durable attempt 聚合且忽略重复事件；费用须有价格版本，否则为未知。N04 也补上跨 task 同项目 artifact parent、版本审计和应用结果。容量 cap 仍归 N05；事件快照/保留归 N07。章节 ID 与文稿 ID 在当前 turn/artifact 上出现，不等于多目标任务的稳定绑定。不能以 `context_json` 数组、会话标题或 `story_jobs` 代替这些实体。

`AgentStore._initialize` 对 Agent v2 表执行幂等建表和缺列补齐；N04 的 v7 增加 artifact lineage，v8 增加 attempt retry source/usage 与 applied result，N07 的 v9 增加事件 epoch/watermark 和恢复快照（当前 Agent schema v9），不改故事/正典层的 `StoryStateStore.SCHEMA_VERSION`。项目备份的计数清单由 `story_backup._OPTIONAL_COUNTED_TABLES` 明确列出 Agent 表；项目删除通过 `StoryStateStore._project_scoped_tables` 发现 project-scoped 表，并另有子表优先顺序。

## 2. 冻结的 N 数据合同

| 实体 | N 中的稳定字段 | 约束与现有来源 |
| --- | --- | --- |
| Task | `task_id`, `project_id`, 标题/创建时间、状态、`control_version` | ID 由服务端生成。每个读写都绑定当前 project；更新使用 CAS。状态不能由客户端直接覆盖。 |
| Task item | `item_id`, `task_id`, `project_id`, `target_kind`, `target_id`, `base_version`, `ordinal`, 状态/版本 | item ID 不随排序变化；目标身份只用稳定 ID，不按同名回落。v1 先支持 `chapter` 与 `document`；增加 kind 必须有显式 DTO/授权/基准版本合同。一个 task 内同一目标不重复登记。 |
| Task-session link | `task_id`, `item_id?`, `session_id`, `project_id`, `relation`, 创建时间 | 明确关联、同项目校验、唯一约束防重复。关联不复制 transcript、不合并 history、不继承新 session 的 authorization。 |
| Summary revision | `summary_id`, task/item 范围、revision、内容、来源 turn/artifact/version、状态、`stale_reason` | N02-C 提供待审、作者编辑与接受；作者接受才可生成持久决定。turn 使用 `version`、artifact 使用 `artifact_version`；来源版本变化时 GET/写操作标记 stale，不静默重写。不得替代正典或 K 的 scope/provenance 判定。 |
| Author decision | 稳定 ID、task/item、版本、正文、来源、作者确认状态、`stale_reason` | N02-C 支持显式接受；编辑 accepted decision 会创建新的 proposed revision，须再确认。每次修改 CAS，保留前版本和失效原因。 |
| Batch/item attempt/control | `agent_v2_task_batches`; `agent_v2_task_batch_items`; `agent_v2_task_batch_controls`: batch/item/turn/attempt/run 身份、逐项状态、控制版本和请求幂等账本 | N03-A 建立有序批次与现有 turn/attempt 绑定；N03-B/C 以 `expected_control_version` CAS 和 `request_id` fingerprint 记录 pause/resume，claim 只按 ordinal 串行，安全边界才写 `paused`。审批等待、取消、失败、unknown 分开；未知 operation 不能普通 resume。计数仍从耐久 attempt/turn 派生。 |
| Artifact lineage | artifact/version、parent、task/item、session/turn/attempt、base fingerprint、apply operation/commit | 沿用现有 staged artifact；谱系必须同项目、无环。`staged` 不是已写入，`applied` 必须有实际 operation/commit 证据。未知旧来源写 `unknown`，不补造来源。 |
| Usage | attempt 原始字段、完整性、聚合范围、可选价格版本 | 无 provider usage 为 `null/unknown`，不补零；重试是新 attempt，失败/取消已知用量保留且不能重复累计。 |
| Event snapshot | session、epoch/schema、watermark、最早可回放 sequence、恢复投影 | sequence 永不复用；快照与可清理事件边界原子。未决审批、unknown、operation 审计、history/checkpoint 和必要谱系不能被默认清理。 |

所有新增 task 数据放在现有 project SQLite 数据边界中。每个新表带 `project_id NOT NULL`；所有 SQL 同时用 `project_id` 和资源 ID 定位，适用时以 `(project_id, id)` 复合唯一/外键约束加强隔离。新写接口有稳定 `request_id`/幂等键、参数 fingerprint 与服务端 CAS；幂等键相同但 payload 不同返回冲突，不能改写先前结果。

### Owner、事务与迁移

- `backend/agent_task_service.py`（N02 新增）负责 task/item/summary/batch 的用例编排、状态派生、版本冲突和来源校验；不拥有第二个模型循环或 worker。
- `backend/agent_store.py#AgentStore` 继续拥有 Agent schema、SQL、SQLite 事务与 CAS 原语；Service 不拼接 SQL。一个原子动作涉及 task/item 与关联记录时在同一 SQLite 事务提交。
- `backend/http/routers/agent.py` 只校验 DTO、解析 runtime project、映射错误；前端使用现有 agent service、对话/成果组件和 stream reducer，不增加独立工作台或平行状态源。
- N02-A/B/C 与 N03-A/B 使用**Agent 专属 schema 版本**，不把 Agent 表版本冒充 `StoryStateStore.SCHEMA_VERSION`。迁移先只读识别当前无 marker 的 Agent v2 形状为版本 1；核对必需列后，在一个事务内新增全局 `agent_v2_schema_meta`、task 表及备份版本元数据。旧 marker v2 的 session link 在事务内补齐 request fingerprint 与唯一性索引，升级到 v3；旧 marker v3 的 summary/decision 行在事务内补齐幂等 fingerprint、来源失效原因和决定接受键，升级到 v4；v4→v5 在同一事务新增 batch 与 batch-item 表并校验完整形状；v5→v6 在同一事务新增 project-scoped batch control ledger 并预检完整 v6 形状。旧行保留；旧重复的未限定 link 会拒绝升级且不改库。发现高于当前支持版本或形状不完整时必须在任何 Agent DDL/行写入前拒绝。旧会话、turn、history、checkpoint、operation 和 artifact 不回写或重解释。
- 新 project-scoped 表必须同步登记 `story_backup._OPTIONAL_COUNTED_TABLES`、StoryState 删除优先序/覆盖，并扩展 `tests/test_agent_p08_checkpoint.py#test_every_agent_table_is_covered_by_backup_and_project_deletion` 一类守卫。meta 表是全局 schema 元数据，不计入某项目的行数；项目备份须记录 Agent schema 版本并在 restore 前校验。

### 状态、错误与兼容

- item 是执行状态的事实来源；task 状态由其 items 与控制字段派生。允许 `queued → running → waiting_user / succeeded / failed / canceled / outcome_unknown`；暂停通过持久 `pause_requested` 控制态进入，只有当前已授权操作到达可证明的安全边界后才写 `paused`。`outcome_unknown` 不可被普通 retry、迟到 worker 或无证据 reconcile 覆盖。
- `waiting_user`、`paused`、`canceled`、`outcome_unknown` 是不同状态。审批中暂停不自动拒绝卡片；取消不等于可继续。继续前重新验证 target base version、会话当前授权、queued attempt 的上下文/输出预算形状与无活跃 lease；每 attempt 与批次累计 usage 由 N04 建立，运行槽和队列容量 cap 归 N05。
- 目标不存在或不属于当前 project 统一返回 404，不泄漏跨项目资源存在性；版本/CAS、幂等 payload 冲突及 unknown 需要人工处理返回 409；已过期交互沿用现有 410；无效 DTO 沿用 agent router 的稳定 400；task 的规范化 JSON 超过 40 KiB UTF-8、summary/decision 的规范化 JSON 超过 78 KiB UTF-8，均返回 413 `payload_too_large`。N05 队列满在接受前返回 429 `capacity_exceeded`，且不得留下半条 task。
- N05 已冻结执行容量：全局/项目/Agent session 同时运行槽分别为 **1/1/1**；混合 Agent attempt 与 Story Job 的 queued 行上限为 **全局 200、项目 50、session 32**（session 只统计 Agent attempt）；规范化执行 JSON 最大 **512 KiB UTF-8**。队列满返回 429 `capacity_exceeded`，payload 超限返回 413 `payload_too_large`。暂停/审批等待不持运行槽；已暂停 batch 的 queued attempt 仍计入队列行上限。队列检查与插入、跨 owner claim 在同一 SQLite `BEGIN IMMEDIATE` 边界内完成。
- 一个 Story Job 由 Agent 的叙事工具启动时，须凭父 Agent attempt 的有效 lease token 复用同一全局 reservation；它不再申请第二个槽。其他项目仍不能越过该 reservation。到期或缺失的 lease 不计为活跃槽，也不能 heartbeat/迟到结算；owner 恢复将本项目过期 Story Job 显式记为 `outcome_unknown`。Agent runnable queued attempt 按已知项目轮转；paused batch 与同 session 前序 `waiting_user` 不挡住其他可运行项目。Story Job 仍由现有调用入口单次执行，不新增后台模型循环。
- N05 支持的部署是单 StoryIDE 进程/单 Uvicorn worker。SQLite 会防止不同进程双领同一行，但这不等于支持多 worker 的完整公平调度。一个已接受的 Story Job 若调用时槽位繁忙，会保留在 queued 状态，可查询并重试执行。
- 现有 `/agent/sessions/...`、interaction、artifact、operation、timeline 与 SSE 合同保持不变。N 新 API 是增量扩展；request body 不接受浏览器权威 `project_id`、provider/model 密钥、工具名/参数或 authorization 提升字段。生成方向、摘要、提纲、草稿仍 staged/reviewable，正典只经现有授权 gateway 和 Story Commit。
- 用户可见文本长度继续明确用字符数；新 JSON/payload 总量上限用 UTF-8 字节计量。现有 `agent_limits.serialized_size` 实际是序列化字符数，N 不悄然改变既有接口口径；新代码不得把字符数称作字节。容量配置用“任务/项目/会话/运行 attempt 的行数”或秒，不使用模糊的百分比。

## 3. B05 逐项去重结果

状态词：**已有且本轮验证**、**已有待补缺口**、**剩余缺口**、**前置阶段负责**、**单独授权/环境**。除标明“本轮验证”外，符号存在或旧报告通过都不是本轮运行结果。

| B05 能力 | 当前结论与符号依据 | N 唯一责任 / 测试计划 | 数据影响 |
| --- | --- | --- | --- |
| 会话、history、checkpoint、重启恢复 | 已有；`AgentStore#create_session`、history/checkpoint、queued attempt 恢复；本轮耐久与恢复覆盖通过 | 保留；N02 旧 session 无 task 时保持可用 | 现有表不重写 |
| 多目标/稳定目标身份/跨 session 关联 | N02-A/B 建立有序 task/item、稳定 ID、幂等创建和显式 session link；N02-D 在对话上下文面消费；N03-A 建立有序 batch/item 并绑定现有 turn/attempt；N03-D 将 task/batch/item 接入现有 Composer | N02-D 的 UI 与 N03-D 的创建/刷新/继续通过浏览器门；N03-A 的 API、request_id 冲突、同项目 session 关联和跨项目拒绝通过 task 聚焦门 | task/item/link/batch 新表、备份/删除/迁移 |
| 持久摘要与作者决定 | N02-C 建立 pending_review→accepted、proposed/accepted 决定版本和 turn/artifact stale；N02-D 支持作者手工创建、编辑、接受与查看来源版本 | N02-D 已有组件、真实浏览器和 service 覆盖；stale 来源仍只能重新维护，不能接受 | schema v4 的 summary/decision request fingerprint、source version、stale reason；备份/删除覆盖 |
| artifact revision/比较/授权应用 | N04 已有跨 task 同项目 parent/无环规则、项目成果来源选择/查看、修订审计和 applied operation/目标修订证据；`AgentStore#revise_artifact/list_artifacts/mark_artifact_applied` 保持原 owner | N04 聚焦门覆盖跨项目拒绝、环拒绝、legacy 来源缺失、作者 revision 与 stale apply；版本历史只投影事件摘要，不暴露旧正文。Story Commit 仍由独立作者动作创建 | Agent schema v7 lineage、v8 applied result；保留旧 artifact；备份/恢复/删除覆盖 |
| 分批进度、pause/resume | N03-A 已有 batch/item→turn/attempt/run 关联与派生计数；N03-B/C 已有持久 pause、ordinal claim、可证实安全边界、重启阻塞和 CAS resume；N03-D 已接入现有对话的创建、进度、显式消息绑定、暂停/继续与刷新恢复；N04 持久每 attempt usage 并派生 batch/item 汇总 | N03-C 的在途安全边界、unknown 阻断、目标版本/权限复核、三 item 首项后暂停重启恢复 each-once 已通过；N03-D 真实临时 vault 浏览器链覆盖创建/暂停/整页刷新/继续；N04 重试和重复 usage event 覆盖 | schema v6 batch/control；schema v8 attempt usage/retry source；容量 cap 归 N05 |
| attempt lease、cancel、unknown、retry | N05 复用 AgentStore 与 story_jobs 的持久 lease/取消；heartbeat、late write 均拒绝过期/缺失 lease | N05 admission、过期 lease 恢复与取消回归已通过；不重建 claim/unknown | 无新 schema；沿用 attempt/job 行 |
| Agent 与 story_jobs 调度 | 两套既有 owner 接入 `backend/execution_admission.py`；AgentService 负责现有 Agent attempt，`DurableJobService`/`StoryJobWorker` 负责 narrative job；Agent 内嵌 narrative job 复用父 lease | N05 共享槽、并发 claim、双项目轮转、慢读者和单次 Story Job 执行已验证；没有第三个模型循环 | 无新 schema；容量由配置常量表达 |
| 容量、公平性、背压 | 默认槽 1/1/1；queued 上限 200/50/32；排队前原子拒绝；runnable Agent 项目轮转 | N05 两项目轮转、队列满、跨 owner/项目与取消/重启通过 | 无新表；拒绝事务回滚，不留半任务 |
| Payload 限制与秘密保护 | N05 compact JSON 执行 envelope/input 上限 512 KiB UTF-8；超限拒绝 | N05 多字节 CJK 实测按 UTF-8 byte 计数；HTTP 413/429 与 no-half-row 已验证 | 不改变旧字符数限制；无新数据 |
| trace、耗时、恢复和费用诊断 | N06 完成：`backend/agent_diagnostics.py#AgentDiagnosticsService` 与 session diagnostics GET；基于 attempt/event/operation owner 行派生 queued/run/first-text/cancel 时间、restart unknown、usage 和容量 | N06 聚焦门验证脱敏、跨项目 404、clock anomaly、usage unknown、诊断故障不阻写与高 delta 下 lifecycle 保留；response 有界 | 无 schema；沿用事件记录取消请求时间；只读派生 DTO，不外发遥测 |
| durable event 分页、保留、快照 | N07 已实现 v1 epoch-bound cursor、原子 recovery snapshot/compact、持久 watermark 与最早可回放 sequence；恢复 turn 投影上限 1,000 条、10 MiB，超限显式拒绝；自动清理关闭且 HTTP 只提供 dry-run 预览 | N07 过期 cursor、崩溃回滚、并发 append、重复恢复、跨 session/project 拒绝、审批/unknown 保留、v8→v9 与备份恢复续流通过；1000 回合浏览器完整恢复。页回收与文件缩小分别测量 | Agent schema v9 的 event state/snapshot；备份/恢复/删除覆盖 |
| K 的时点/POV/认知/披露/上下文 | 前置 K 已验收；N 不能建第二套过滤/选择策略 | N08 映射 K10 fixture 并补 task stale 场景；K 语义归 K | 复用 scope/provenance 与 fingerprint |
| 中文小说确定性评测 | K10 语义门已有历史证据；可重复报告和 N 新场景待补 | N08；同名/否定/时点/摘要 stale/暂停/谱系与 hard assertion | 合成原创文本；不读用户连载 |
| 真实模型质量 | 单独授权/环境；stub 不能替代真实质量 | N08/N10 记录状态；不自动发起 canary | 需新凭据、额度与明确授权 |
| API/lifespan/模块归属 | 前置 R 已验收并由 DEV-080 复核 | R 完成；N 只守新 API 增量兼容 | 保持唯一 `backend.main:app` |
| CLI/安装/包资源 | R08/R09 有安装证明；新增 N 能力安装路径仍待测 | N09；wheel 外部安装、diag/preflight/restore | 新 schema manifest/资源清单 |
| 升级预检、旧库恢复、降级检查 | 部分已有；StoryState 高 schema 拒绝与 ZIP restore 不等于只读全流程预检 | N09；source hash 不变、未知 schema 首写拒绝、坏备份/中断/恢复 | 临时库副本；原数据不写 |
| 大负载 | K/P 有局部量具；N 的 1000 files、多项目竞争、长事件历史场景未形成固定报告 | N09；1000 文稿、长 history/events、恢复及资源读数 | 隔离 vault；量具固定 seed 与报告条件 |
| RET 兼容面 | 旧 API、插件/示例、themes、locales、历史与验收证据保留 | N 全期不改；按 RET 迁移期另行逐项验证 | 不删除、不重命名、不借 N 清理 |

## 4. N01–N10 owner、验收测试与数据影响

| 阶段 | 唯一主要 owner | 必需的代表性判据 | 数据影响登记 |
| --- | --- | --- | --- |
| N01 | 本文档 / `n-baseline.md` | B05 每项有现有符号、owner、测试与数据结论；当前聚焦回归无未解释红项 | 无产品 schema 变更 |
| N02 | 新 `AgentTaskService` + `AgentStore` + 现有 Agent router/UI | N02-A/B/C 已过三 item、稳定 ID、幂等、跨项目 404、v1/v2/v3 升级/备份/恢复/删除、跨 session 不合并 history/权限、summary/decision stale/CAS；N02-D 接入既有 UI | Agent schema v4、task/item/link/summary/decision、backup/restore/delete |
| N03 | `AgentTaskService` + `AgentStore`，由现有 AgentService 执行单个 item | N03-A 通过 turn/attempt 绑定、request_id、project/session scope、v4→v5、backup/restore/delete；N03-B/C 通过 pause/claim 竞态、v5→v6、ordinal 串行、安全边界、重启阻塞、审批保持、resume CAS/重验证与三 item each-once；N03-D 通过现有对话批次进度、当前会话消息绑定、暂停/继续和刷新恢复 UI 门 | Agent schema v6 batch/item/control；N04 在 v8 增加 attempt/batch usage，运行容量 cap 归 N05 |
| N04 | `AgentStore` artifact/attempt owner + 成果 DTO 和现有成果 UI | lineage parent 同项目无环；失败→retry 保留；usage 不重复；apply 仍 CAS/作者授权；成果可追到 attempt、修订与实际应用 operation/目标修订 | Agent schema v7/v8；项目备份、恢复与删除 |
| N05 | 单一 admission policy 接入 AgentService 与 story job 现有 worker | **已完成**：槽竞争、共享队列上限、轮转、慢读者、取消/lease 过期与迟到写、Provider timeout、重启恢复；README 声明单进程/单 worker | 常量限制；无 schema 变化、无迁移 |
| N06 | `AgentDiagnosticsService` + Agent event owner + 现有 router | **已完成**：脱敏、有界生命周期报告、跨项目 404、usage unknown、时钟倒退标记、取消请求与终态收敛时间；read failure 不阻写 | 无 schema；复用 Agent event 表与 attempt/operation；无遥测 |
| N07 | `AgentStore` event owner + 现有 stream reducer | **已完成**：cursor 过期握手、epoch、快照/清理原子、重连不重复、审批/unknown 恢复；恢复上限 1,000 回合/10 MiB；空间读数分开记录 freelist 和文件尺寸 | Agent schema v9；snapshot/watermark/保留策略；备份删除恢复 |
| N08 | tests/scripts + `n-evaluation.md` | **已完成**：K10/N02–N07 覆盖映射；固定 fixture/source hash 与环境；同命令两轮 309 passed、硬判定一致；性能与真实写作质量分栏 | 合成 fixture 与净化报告；真实 Provider 明确未运行 |
| N09 | upgrade/preflight service + `backend.cli` + backup owner | **已交付**：read-only diagnose/preflight、未知 schema 首写拒绝、源 hash/WAL 不变、失败/中断/恢复路径、外部 wheel 与 1,000 文件负载；P06 长答 P95 与 B 安静窗口由 N10 复核 | schema meta、manifest、临时 vault，绝不写真实 vault；新目标副本和独立预升级 SQLite 快照 |
| N10 | acceptance/handoff 文件与现有端到端边界 | **已验收**：端到端 task→pause→restart→resume→review→authorized apply、合同差分、旧库恢复、全量 Python/前端/安装/Docker/夹具和固定 P06 A/B 门均关闭 | 使用临时 project backup/delete/restore 与清单审计；未写真实 vault |

## 5. RET 保留清单（N 全期）

保留 `/api/stats`、图谱接口、现有路由/钩子与模块导出、可选插件和示例、themes 导入/导出/分享、locales、发行资源、测试/夹具、历史记录、原始与净化测量证据及用户数据。N 不以“当前 UI 未调用”“新路由替代”或“生成物已重建”为理由删改它们。任何移除都必须在 RET 独立计划记录调用者、替代路径、迁移/回滚和兼容期条件；本轮未做 RET 迁移或退役。

## 6. 本阶段结论

状态更新（2026-10-01）：N01–N10 已交付并验收关闭。最终代码下两趟安静 P06 A 长答窗口 P95 为 79.719/78.385 ms，P06 B 正文 delta P95 为 44.669 ms；旧库、合同、全量 Python、前端、wheel、Docker 与证据夹具门也已通过。平台、真实 vault 和真实 Provider 的限制按验收与交接文件单独列明，不把未验证环境写成通过。详见 [N10 验收](n-acceptance.md)、[N10 交接](n-handoff.md) 与 [升级证明](n-upgrade-proof.md)。

N01 合同/owner/测试计划/数据影响均已登记；N02 全部切片、N03-A/B/C/D、N04、N05、N06、N07 与 N08 已完成。N03 建立 batch/item 到现有 turn/attempt 的耐久绑定、安全暂停/继续与刷新恢复；N04 为 artifact 增加同项目无环谱系、修订审计、重试来源和每 attempt usage，并按 attempt 派生批次用量；费用没有显式 price version 时保持未知。apply 证据记录 operation、目标、写后 fingerprint 与可用的章节修订，Story Commit 仍由作者独立创建。N05 冻结 shared admission、队列/字节上限、项目轮转与单进程边界；N07 冻结 event epoch/cursor、快照与清理事务、兼容门和自动清理关闭策略；N08 固定了 K10/N 合成评测映射、双轮硬结果与独立性能/真实质量栏。N09 已交付只读升级预检、恢复快照、安装版 CLI 与 1,000 文件负载；N10 负责全链路验收、N01 合同差分与最终交接。基线结果与 fixture/负载矩阵见 [n-baseline.md](n-baseline.md)，评测报告见 [n-evaluation.md](n-evaluation.md)。
