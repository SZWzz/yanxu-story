# 独立 Harness 接入契约差异表（HA00）

日期：2026-10-17（Asia/Shanghai）。发起计划：
[独立 Harness 0.2.0a1 接入后置规划](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md) §5。
状态：**HA00 契约差异已实测，适配/迁移均未开始。** 本文只记录两个具体来源之间的差异，
不对「独立仓库任意 HEAD」或未来版本作结论。

## 1. 被比较的两个来源

| 代号 | 来源 | 版本 | 位置 | 身份 |
| --- | --- | --- | --- | --- |
| **A**（对照） | 项目内冻结源 `packages/agent-harness` | `0.1.0a1`（`pyproject.toml:10`） | `packages/agent-harness/src/yanxu_harness/__init__.py` | 迁移期只作历史/对照，不得再被生产路径选中 |
| **B**（候选） | 独立仓库 `yanxu_harness` 发行物 | `0.2.0a1` | `.venv/lib/python3.12/site-packages/yanxu_harness/__init__.py` | 来源提交 `20731b1d0a5476588fc0a4662ec6d50a03b2b6db`，wheel SHA256 `e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a` |

B 的发行证据见 `build/harness-0.2.0a1/artifacts/{acceptance-report,verification-report,SHA256SUMS}`（`build/` 不入库）。
A、B 的完整提交/dirty 状态记录在 [接入基线](standalone-harness-adoption-baseline.md)。

## 2. 核对方法（可复跑）

```bash
# 宿主实际依赖的名单 + shim 身份 + AgentLoopConfig 字段：A 应 exit 0，B 当前 exit 1
.venv/bin/python scripts/ha00_harness_contract_probe.py
PYTHONPATH=packages/agent-harness/src .venv/bin/python scripts/ha00_harness_contract_probe.py
```

探针 `scripts/ha00_harness_contract_probe.py` 只 import 与内省，不写文件、不建数据库、不调用 Provider。
模块面快照另用一次性 `pkgutil.walk_packages` dump 获取（命令见基线文档 §4），结论如下。

| 检查 | A · 0.1.0a1 | B · 0.2.0a1 |
| --- | --- | --- |
| 导入 `yanxu_harness` 的模块数 | 47 | **91** |
| 宿主名单缺失项 | 无（exit 0） | `core.agent_loop._run_loop`、`AgentLoopConfig.project_context`（exit 1） |
| `backend.agent_core.<子模块> is yanxu_harness.core.<子模块>` | 9/9 同一对象 | 9/9 同一对象 |
| `backend.agent_core.AgentContext is yanxu_harness.core.AgentContext` | 真 | 真 |
| 工具/异常/策略/决策/运行时类型（`ToolGateway`、`ToolInvocation`、`EffectState`、`InvocationStatus`、`ToolArgsInvalid`、`ToolRejected`、`Approval`、`DecisionCache`、`OutcomeUnknown`、`RunIdentity`…） | 全部存在 | 全部存在 |

## 3. 破坏性差异（宿主当前代码会踩到）

### D1 · `AgentLoopConfig.project_context` 被移除（P0）

| | A · 0.1.0a1 | B · 0.2.0a1 |
| --- | --- | --- |
| 字段 | `project_context: Callable[..., Any] | None = None` | **不存在** |
| 替代 | — | `prepare_context: Callable[[RequestPreparation], Any]`；另有 `transform_context` / `persist_transformed_context` |

宿主现状：`backend/agent_runtime/runner.py#CoreHarness._config`（`backend/agent_runtime/runner.py:2290`）
把 `project_context=self.context_projector` 作为关键字参数传给 `AgentLoopConfig`。B 下直接
`TypeError: AgentLoopConfig.__init__() got an unexpected keyword argument 'project_context'`，
回合以 `agent_failed` 结束——不是“少一个可选钩子”，而是**每一次模型回合都失败**。

这是本轮改动里未提交的上下文压缩接线（`backend/agent_context_compaction.py` 等）与 B 的
上下文工程 API 的正面冲突，归属 **HA03**（上下文适配），不能靠删参数收尾。

### D2 · `core.agent_loop._run_loop` 被移除（P1，宿主测试钉住）

A 的私有循环实现函数 `_run_loop` 在 B 中不存在；B 的公开入口是
`run_agent_loop` / `run_agent_loop_result` / `run_agent_loop_continue` / `run_agent_loop_continue_result`。
`tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation`
直接断言 `legacy_pkg.agent_loop._run_loop is authoritative_pkg.agent_loop._run_loop`，因此在 B 下
`AttributeError`。该测试的意图（旧路径是别名而不是第二份实现）必须保留，断言的**符号名**要跟着
权威实现改到 B 的公开入口。

### D3 · Run/Call 持久 schema 扩展（P1，HA02/HA04）

| 面 | A · 0.1.0a1 | B · 0.2.0a1 |
| --- | --- | --- |
| `storage.SCHEMA_VERSION` | 1 | 1 |
| `storage.ARTIFACT_SCHEMA_VERSION` | 无 | 1 |
| `versioning.SUPPORTED_RUN_RECORD_VERSIONS` | 无 | `(1,)` |
| `runtime.RUN_RECORD_SCHEMA_VERSION` | 无 | 1 |
| `RunRecord` 字段 | 无此公开类型 | `run_id, namespace, session_id, status, attempt_id, turns_used, stop_code, stop_reason, error_code, detail, final_text, usage, pending_interaction, messages, batch, labels, request_fingerprint, cancel_requested, execution, context_state, updated_at, schema_version` |
| `storage` 新增 | — | `SqliteArtifactStore` |

宿主 `backend/agent_runtime/checkpoint.py`、`history.py`、`AgentStore` 的 run 记录需要按 §9 的迁移矩阵
处理：旧记录**不得**被当前配置补齐（`SUPPORTED_*` + 缺基线明确拒绝）。

### D4 · 工具结算/恢复词汇扩展（P1，HA02）

B 新增宿主账本必须能等价表达的观察分区与准入判定：

| 类型 | B 的取值 |
| --- | --- |
| `tools.OperationObservation` | `absent` / `open` / `receipt` / `unavailable` |
| `tools.AdmissionDecision` | `admitted` / `existing_open` / `existing_receipt` / `binding_conflict` |
| 相关 | `AdmissionResult`、`ObservedOperation`、`RecoverableLedger`、`GatewayBindings`、`PENDING_STATUSES` |

宿主 `backend/agent_runtime/harness_ports.py#HostToolGatewayBackend` 与 `AgentStoreApprovalStore`
是否已提供等价能力、缺哪些，是 HA02 的第一项盘点（缺能力时按计划拒绝相应自动恢复，不得宣称已支持）。

### D5 · 新能力面（B 有、A 无；宿主尚未接入）

| 子树/模块 | 代表符号 | 归属阶段 |
| --- | --- | --- |
| `yanxu_harness.context.*` | `ContextController`、`FragmentProjector`、`RequestBudget`、`SummaryCompactor`、`ToolOutputPolicy`、`bounded_tool_output`、`NoteLedger`、`InMemoryArtifactStore`、`CONTEXT_STATE_SCHEMA_VERSION=1`、`SUMMARY_FACTS_VERSION` | HA03 |
| `yanxu_harness.tasks.*` | `PersistentInputReader`、`SqliteControlStore`、`LocalWorker`、`TaskBudget`/`BudgetLedger`、`ChildCoordinator`、`ChildSpawnRequest`、`ResultVerifier`、`InputAdmission` | HA05 |
| `yanxu_harness.diagnostics.*` | `RunInspector` 系读取器、projection/render/`__main__` CLI | HA03/HA06 |
| `yanxu_harness.evals.*` | 冻结案例、验收器、比较器、CLI | HA06 |
| `yanxu_harness.runtime.default_harness` | `DefaultHarness.start/resume/cancel/state/replay_run_events/exposure_manifest/fingerprints/arrangement` | HA02 |
| `yanxu_harness.core.{execution,outcome,runner,transitions,loop_config}` | `ExecutionState`、`CallOutcome`、`CallProgress`、`Phase`、`RunStatus`、`RUN_STATUS_TRANSITIONS`、`Transition` | HA02 |
| `yanxu_harness.storage.artifacts` | `ArtifactStore`/`SqliteArtifactStore` | HA03 |

### D6 · Core 循环配置面扩展（HA02/HA03/HA05）

B 的 `AgentLoopConfig` 在 A 的基础上新增：`should_suspend_after_batch`、`read_inputs`、
`reserve_dispatch`、`settle_dispatch`、`tool_execution`/`max_concurrent_tools`（A 只有前者）、
`state_sink`、`initial_turns_used`、`attempt_id`、`arrangement`；`prepare_context` 取代
`project_context`，并新增 `persist_transformed_context`。
宿主 `runner.py` 当前只填 A 的字段集，B 下这些新钩子全为空 —— 空值意味着**包的恢复/预算/取消
机制在宿主路径上没有接线**，不能算“已支持”。

## 4. 保持不变（本轮不需要改的部分）

- 旧路径别名契约：`backend/agent_core.<9 个子模块>` 与 `yanxu_harness.core.<同名>` 是同一模块对象，
  包级 `AgentContext` 同一对象（两版都成立）。
- 消息 codec 落点不变：`core.messages.content_text`、`get_current_tools`；`core.types` 的
  `message_to_json` / `message_from_json` / `block_from_json`（两版都在 `core.types`，
  **不在** `core.messages`）。
- 工具执行端口：`tools.ToolGateway` / `ToolDefinition` / `ToolInvocation` / `ToolRegistry` /
  `EffectState` / `InvocationStatus`、`tools.outcomes` 的异常族、`tools.policy.Approval`。
- 决策路由：`decisions.DecisionBudget` / `DecisionCache` / `ModelDecisionRouter`。
- 异常与运行时身份：`errors.ContractError` / `OutcomeUnknown`，`runtime.Cancellation` / `Principal` /
  `RunContext` / `RunIdentity`。
- `count` 级差异（仅增量、不破坏）：`errors` 增 `ResumeRefused`/`RunBusy`/`RunNotFound`/`RunRequestDrift`，
  `providers` 增 `CoreStreamBridge`/`FramePump`/`map_stop_reason`，`runtime` 增 `DefaultHarness` 等。

## 5. 权威归属（本差异表用于划界）

| 事实 | 唯一权威 | 宿主不得做什么 |
| --- | --- | --- |
| 状态机、循环、通用工具执行 | B 包 | 不复制第二循环、不在适配器里跑完 handler 再交回 |
| 上下文投影/计量/摘要机制 | B 包 | 不叠加第二套会裁剪历史的压缩流程 |
| 故事资料选择、POV、知识时点、隐私、源版本 | 宿主 | 不把故事范围语义交给包 |
| 授权、审批、operation journal、Story Commit | 宿主 | 包层不重复记 intent/approval/第二次写入 |
| project/session/run/attempt/task/input 身份 | 宿主映射 | 浏览器与模型不能决定权威身份 |
| 产品事件/SSE 游标、作者可见文案 | 宿主投影 | 私有 continuation、原始 payload、凭据不进浏览器 |

## 7. HA01 之后的更新（2026-10-17）

本节只记差异表的变化，不重写上面的事实。

### D2 · 已关闭

`tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation`
不再钉私有 `_run_loop`，改钉 0.2.0a1 真的在跑的公开入口
（`run_agent_loop` / `run_agent_loop_continue` 与 `yanxu_harness.core.*` 是同一对象）；
同文件里「权威源码」的扫描位置也从项目内冻结副本改成**解释器实际导入的那棵树**
（`yanxu_harness.__file__` 的父目录），并断言它不在 `packages/agent-harness/src` 之下。
`tests/agent_runtime/test_provider_registration.py` 里「整回合前后比对 `agent_loop.py` 哈希」
的目标文件同样改到运行时装的那份。

### D1 · 已桥接（宿主适配，不是包内改）

`AgentLoopConfig` 构造不再传 `project_context`（`backend/agent_runtime/runner.py#CoreHarness._config`）；
投影改由宿主自己的预算门直接调用：`backend/agent_runtime/runner.py#CoreHarness._budgeted_stream_fn`
在测出 `fit is False` 时调用 `self.context_projector`，参数与 A 的核心传给宿主的那一组对齐
——`(request_messages, active_messages, model, report, signal)`。

- **第二个参数仍是「本次 invocation 新增的消息」**：A 传的是核心的 `new_messages`；0.2.0a1 取消了那个钩子，
  宿主在 `CoreHarness` 里维护 `_active_user_messages`（注入的作者提示 + 本回合 follow-up），
  投影器只用其中的 user 消息（`active_pairs`）。续跑时不注入新用户消息，走投影器原有的
  「最后一条 user 消息」兜底路径。
- **行为差异 D7（有意）**：A 的 `project_for_budget` 会就地改写循环上下文（`context.messages[:] = projected`）；
  桥接后只替换**本次请求的视图**，循环内 transcript 保持原样 —— 与宿主自己写的
  「Project only an actually over-budget dispatch, keeping the durable transcript raw」一致，
  也与 AC11「原文完整、模型视图可重建」同向。跨回合的重复压缩由宿主投影器自己的 checkpoint
  判定拦住（`_context_history_after_checkpoint`）。
- **未接入的仍是 B 的通用上下文机制**：`prepare_context` / `ContextController` / `RequestBudget` /
  `SummaryCompactor` / `FragmentProjector` 在宿主路径上**全部为空**，`should_suspend_after_batch` /
  `read_inputs` / `reserve_dispatch` / `settle_dispatch` / `state_sink` / `attempt_id` /
  `arrangement` 同样未接（D6）。这是 HA03/HA02 的范围，不能因为回合能跑就当作已支持。

### 其他

- `scripts/p02_mutation_proof.py`：运行时不再是冻结副本后，改写 `packages/agent-harness` 的 92 条变异不再影响被测代码。
  脚本新增 `frozen_harness_entries_are_in_scope()`：导入来源不是冻结副本时，这一类条目**不计入**并明面印出条数
  （既不报「存活」也不报「杀死」），要跑它们得让解释器真的导入那棵副本
  （`PYTHONPATH=packages/agent-harness/src`）。`MX92` 已按新文本重锚，只读体检 0 坏、具名跑 1 杀 0 活。
- `scripts/p10_install_start_proof.py`：原先断言 `agent_core.agent_loop` 来自宿主 wheel，现在改成
  「唯一循环来自已安装的 harness 发行物、且就是它 `core/agent_loop.py`、不在项目内冻结副本里」。

## 9. HA02 之后的更新（宿主账本适配，2026-10-17）

### 强恢复契约：四个观察分区 / 四个准入判定

`backend/agent_runtime/harness_ports.py#HostToolGatewayBackend` 实现了包的 `RecoverableLedger`
（`observe` + `admit`），因此 `ToolGateway.ledger_recoverable` 在委托模式下为真。

| 包的词汇 | 宿主账本（`agent_v2_operations`）的判据 |
| --- | --- |
| `OperationObservation.ABSENT` | `get_operation()` 无行；**或** status=`reconciled` 且 `result.reconciled_as="not_applied"`（账本已证明上一笔从未落地） |
| `OPEN` | status ∈ {`planned`, `running`} |
| `RECEIPT` | status ∈ {`applied`, `reconciled`, `failed`, `stale`, `outcome_unknown`}，由 `receipt_from_operation()` 投影（`outcome_unknown` 仍带 `needs_reconciliation`） |
| `UNAVAILABLE` | 读取抛错，或这次调用根本没有 operation journal |
| `AdmissionDecision.ADMITTED` | 无行；或无 journal（与本次改动前一样直接执行）；或已证明的未落地 |
| `EXISTING_OPEN` / `EXISTING_RECEIPT` | 同上两行的对应分区（`EXISTING_RECEIPT` 必须带回执） |
| `BINDING_CONFLICT` | 行存在但 `tool_name`/`tool_call_id`/`args_hash`/`project_id` 与本次调用不一致 |

两条写侧规则：

1. **适配层不写账本。** 记 intent 是宿主网关自己的原子写入（`AgentStore.create_operation` 的
   `ON CONFLICT` + 身份校验，加 `update_operation(..., expected_statuses=...)` 的 CAS）。抢过来写会在
   「等作者批准」/「被拒绝」这类调用上留下永不结算的 intent，恢复时被读成 open —— 那比没有保证更糟。
2. **取消边界在重派发之前**：`is_cancelled` 为真时宿主网关在跑 handler 之前就抛取消，
   账本里不留待执行意图（新增用例 `test_a_cancelled_call_is_never_rerun_and_leaves_no_operation`）。

### 调用身份的宿主面（AC08）

`backend/agent_runtime/harness_gateway.py#HarnessToolPath.invoke` 现在把
`operation_identity(session_id, turn_id, tool_call_id, 参数指纹)` 作为
`ToolInvocation.operation_id` 交给包 —— 它与宿主账本落库的 id 是**同一个字符串**，所以包的
恢复路径（`review`/`admit`）问的就是宿主真正写过的那一行。不用裸 `tool_call_id` 当 id：
provider 会在不同回合重用它，而 `turn_id` 在身份里，跨回合复用不会碰撞。

### PTR-R1/R2/R3 的宿主面回归

| 缺陷 | 宿主侧证据 |
| --- | --- |
| PTR-R1 配置漂移不得派发 | `BINDING_CONFLICT` 拒绝（`test_admission_refuses_an_operation_id_bound_to_another_call`）；恢复入口的指令/工具/策略指纹不匹配继续由 `plan_resume`/`resume()` 的 `AgentConflict` 挡住（既有 `test_agent_p08_checkpoint.py` 族） |
| PTR-R2 期限/取消覆盖恢复 | 取消在重派发之前生效（新增用例）；摘要路径有 `summary_deadline_seconds`（既有 `test_agent_context_compression.py`） |
| PTR-R3 已确认失败必须结算 | `observe` 把 `failed` 读成终态回执（新增用例）；既有 `test_failed_operation_becomes_one_error_result_without_retrying_the_write` |

### 仍未做（如实）

- **证据提升（`promote`）已实现**（2026-10-17 同一轮补上）：`HostToolGatewayBackend.promote(receipt, evidence)`
  把已证明的收敛写回宿主账本（`journal.reconcile_operation`），`journal_factory` 在
  `harness_gateway.py#HarnessToolPath.invoke` 里注入真实 journal。拒绝规则：没有 journal → `None`（这种
  部署本来就没有该能力）；证据没写 `state`，或写 `failed` 却没写 `decision="not_applied"` → `ContractError`
  （handler 失败不是「没落地」的证据）；宿主 store 自己的拒绝原样透传。**「已证明没落地」回执是 FAILED，
  不是 SUCCEEDED** —— 不能给模型一份成功。用例：`test_host_ledger_recovery.py` 5 项（无 journal 返回 None、
  成功证据→回执可结算、失败证据必须显式声明、非落地读成 absence、unknown 拒绝且不动账本）。
- **统一运行期限已实现**（2026-10-17 同一轮补上）：`STORYIDE_AGENT_RUN_DEADLINE_SECONDS`（`AgentService`
  参数同名，未设置/0 = 不设期限，与之前一致）→ `CoreHarness(run_deadline_seconds=…)`。它同时管三道闸：
  ① 派发前 —— 期限到点**不发**新请求，记一条 `request_budget/max_runtime_exceeded` 事件，并以
  `max_runtime_exceeded` 失败收尾（**绝不以「完成」收尾**，与包内 PTR-R2 同一套词汇）；
  ② 在途 —— 到点取消令牌，正在跑的请求与工具等待一起停；
  ③ 跨进程 —— 期限作为**绝对时刻**写进 checkpoint（`RunCheckpoint.deadline_at`），批准/重启后的
  `resume()` 沿用原时刻，不是每次重新起算；旧 checkpoint 没有这一格 = 不设期限（不替它编一个）。
  用例：`tests/agent_runtime/test_run_deadline.py` 9 项（派发前拦截零请求且 failed、未到点行为不变、
  未配置时无期限、看门狗取消令牌、codec 往返与坏值处理、服务面端到端、非法配置拒绝）。
- `DefaultHarness` / `tasks`（inbox、调度、父子任务、预算）在宿主路径上仍未接线 → HA05。

## 10. 未决（HA03–HA06）



1. D1 的替代映射：宿主 `context_projector` 该落到 `prepare_context`（`RequestPreparation` 视图）还是
   `transform_context`，以及摘要预算与 `RequestBudget`/`SummaryCompactor` 的所有权边界 —— HA03 先写聚焦红测。
2. D2 的断言改法：旧路径边界测试改成钉 B 的公开入口，还是保留 `agent_loop` 模块身份 + 公开函数身份 —— HA01 随切换一起做。
3. D3/D4 的宿主等价能力盘点结果（缺项要显式拒绝自动恢复）。
4. A 的 `packages/agent-harness` 与 B 的同名源码今后是否继续双维护 —— 计划 §3 已裁定“不得分别维护功能”，待 HA01 落地构建/安装入口后按冻结历史处理。

## 11. HA03 之后的更新（上下文与诊断的所有权，2026-10-17）

HA03 的**属性**逐项复跑，全部通过（证据见[专项进度](standalone-harness-adoption-progress.md)）：

- 单一投影路径：`backend/agent_runtime/runner.py#CoreHarness._budgeted_stream_fn` 是唯一的投影触发点，
  一次请求至多投影一次；投影结果只替换**本次请求视图**，原始 transcript 仍进归档
  （`tests/agent_runtime/test_core_runner.py`）。
- 圆环/占用对应当前请求：每个请求有自己的 `model_request_id`，`context_dispatched` 与
  `context_usage` 都带它（`tests/agent_runtime/test_request_budget.py`）。
- 事件与公开边界：SSE 游标/重连去重/迟到事件、私有 continuation 与原始 payload 不进浏览器、
  thinking 有界投影，均由既有族覆盖（`test_agent_event_recovery.py`、`test_agent_stream_recovery.py`、
  `tests/agent_runtime/test_public_dto_leak.py`）且在当前树全绿。
- 只读诊断：`backend/agent_diagnostics.py` 的读取路径不执行工具、不迁移状态
  （`test_agent_diagnostics.py`、`test_agent_author_workflow_diagnostics.py`）。

**仍未接入（如实）**：0.2.0a1 的通用上下文机制 —— `prepare_context`、`ContextController`、
`FragmentProjector`、`RequestBudget`、`SummaryCompactor`、`ToolOutputPolicy`、`ArtifactStore` ——
在宿主路径上**一个都没用**。故事台的投影/计量/摘要仍是宿主自己的
`agent_context_compaction.py` / `agent_context_policy.py` / `request_budget.py`，桥接只负责把宿主投影器
接回「真正超预算的那次派发」。要换成包内机制，需要先把故事范围（POV、资料范围、知识时点、源版本）
适配成 `FragmentProjector` 来源，并保留现有 checkpoint/审批语义 —— 这属于后续计划，不在本轮桥接内，
也不能因为属性测试全绿就写成「已采用包的上下文机制」。

## 12. HA04 之后的更新（迁移与回退矩阵，2026-10-17）

**这次接入没有改变宿主的持久格式。** harness 自己的 `storage.SCHEMA_VERSION` 两版都是 1，
而宿主的 Agent schema 由 `backend/schema_versions.py` 决定、本次未动；host 也不把包的 Run record
落进项目库（宿主用自己的 checkpoint envelope）。所以：

| 情形 | 结论 | 证据 |
| --- | --- | --- |
| 旧会话/旧暂停在新包上重开、续跑 | 不需要数据迁移，照旧可读可续 | `tests/agent_runtime` 957 passed，含 `test_a_legacy_suspended_approval_executes_when_the_author_answers`、`test_a_legacy_batch_from_another_turn_is_never_worn_as_this_turns_authority`、checkpoint v1 可读 |
| 备份/删除/隔离 | 沿用既有门 | `test_backup_restore_gates.py` 等 5 份文件 **73 passed** |
| 只回退 wheel | **不支持** | 宿主已 import 0.2.0a1 的新词汇（`AdmissionDecision`/`AdmissionResult`/`ObservedOperation`/`OperationObservation`/`RecoverableLedger`）；只读探针在 A 下报这 5 个名字缺失（`scripts/ha00_harness_contract_probe.py` 退出 1） |
| 回退程序 | 代码制品与安装制品**同步**回退到同一提交；数据格式无需回退（没有新写入的包格式） | 见上两行 |
| 无法解码的记录 | 显式阻塞，不猜读 | `backend/agent_runtime/checkpoint.py:261` 对超界 schema_version 抛 `AgentConflict`；`envelope.py` 的终态表禁止 `outcome_unknown` 升级 |

**缺口（如实）**：本轮没有新建「旧库跨版本演练」夹具。仓库里旧的跨引擎演练
（`scripts/p10_legacy_vault_proof.py`）需要 pre-P10 worktree，与本轮 harness 换版不是同一件事。

**后补（同日）**：合成旧库 + dry-run 报告已落地 —— `preflight_upgrade` 此前只把 `story.sqlite3`
放进临时副本，**Agent 库根本没进演练**，于是"旧会话迁移会动什么、有没有解不开的旧历史"报不出来。
现在它把 `agent.sqlite3` 一起快照进副本、跑一遍旧 transcript 迁移并比对前后签名，报告里给出
待迁移会话（迁移前后条数）、模拟迁移条数、`outcome_unknown` 直方图、变更表、Agent schema 版本
（读 `agent_v2_schema_meta`，不是恒为 0 的 `PRAGMA user_version`）与**源库 sha256 前后一致**；
旧历史解不开时进 `manual_review`（`legacy_history_undecodable`），并不把"非空旧副本按设计标
incomplete"误报成阻塞。用例 `tests/test_agent_preflight_dry_run.py`（4 passed），产物
`docs/implementation/evidence/ha04-dry-run-report.json`，复跑入口 `scripts/ha04_dry_run_report.py`。

## 13. HA05/HA06 之后的更新（产品面盘点，2026-10-17）

### HA05：宿主已有等价物 vs 仍未接入的包机制

计划 §10 的六项按**宿主现状**盘一遍（每行都要能指到当次运行过的用例）：

| 计划要求 | 宿主今天的实现 | 当次证据 | 缺口 |
| --- | --- | --- | --- |
| 1 单任务：只读检索/候选/草稿/具体预览批准/写入与 Story Commit/连续多轮 | 现有会话→回合→审批→操作账本→Story Commit 全链 | `tests/agent_runtime` 957 passed；新增 `tests/agent_runtime/test_story_task_acceptance.py` 2 passed（跨资料引用零副作用、跨项目拒绝） | 包的 `tasks` 机制未接入（见下） |
| 2 持久 Inbox：`input_id` 幂等、唤醒、重连/重复提交不产生第二个任务 | `agent_v2_submissions`（`submission_id`/`request_id`/`content_hash`/lease/phase）+ `begin_submission` 幂等 + predecessor 阻塞 + `recover_incomplete_submissions` | `tests/test_agent_submissions.py` 10 项，含「同 request_id 两个进程只调度一次」「HTTP 断连重连/取消竞争报持久状态」「过期准备→`outcome_unknown` 不自动重试」 | **没有**用包的 `Inbox`/`SqliteControlStore`；steering/follow-up 仍是进程内队列，不是持久输入 |
| 3 长任务：章节草稿、资料盘点等业务进度与通用 Run/task 的唯一权威映射 | 章节草稿与资料工作流各有自己的 job/checkpoint | `tests/test_agent_chapter_drafts.py`、`test_agent_author_workflow_integration.py`（暂存候选→作者采纳→**恰好一个** Story Commit） | 业务 checkpoint 与包 `Run`/`task` 的映射表**没有**建立 |
| 4/5/6 子任务、父子预算/取消、等待环/孤儿/重复启动/跨进程恢复 | **无**（宿主没有子任务概念） | — | 需要产品决策：谁可以显式启动孩子、孩子可见资料/POV/工具/预算/工作区怎么配、界面上怎么呈现 |

**不可绕过的产品决策**：第 4–6 项不是接线量的问题 —— 宿主现在没有「子运行」这个对象，
它的权限、预算和会话关系属于 StoryIDE 自己的产品语义（计划 §2 把「写作任务与会话关系、
任务权限、工作区及预算配置」明确留给宿主）。在作者给出这套语义之前，把包的
`ChildCoordinator`/`TaskBudget` 硬接进来只会造出一个没有产品入口的死代码路径。

### HA06：第一批故事任务验收

新增 `tests/agent_runtime/test_story_task_acceptance.py`（脚本流 + 真实服务/账本/故事库）：

- **跨资料检索与引用**：两条资料各读一次、正文进工具结果、答案里引用它们；验收器独立断言
  **零副作用**（零 Story Commit、零 operation 行、零待审提案）、**恰好 3 次模型请求**、
  **恰好 2 条 `tool_finished`**。
- **跨项目拒绝**：用另一个项目的实体 id 去读 → 明确拒绝，且对方摘要一个字都没出现在工具结果里。
- **审批挂起后换实例再批准（同一进程内）**：读+写同批声明 → 写在 `ask` 模式下挂起（文件未动）→
  在**同一进程内重建** `AgentService`（新的服务实例、同一个 vault/notes）再批准 → 正文等于批准文本、
  operation 行恰好一条 `applied`、模型看到的写结果是成功结果；模型请求恰好 2 次（挂起前一次、批准后一次）。
  **这不是跨进程重启证明**：它只证明了「审批与写入的权威都在持久库里，服务实例可以换」。
  真正的跨进程恢复（新解释器进程接管同一 vault）仍未执行，AC13 的该半边保持部分。

已有覆盖（不重复造，作为同批证据引用）：`test_a_core_approval_round_trip_writes_once_and_resumes_on_the_same_engine`
（批准后正文等于批准文本、operation 恰好一条 `applied`、续跑仍在同一引擎）、
`test_a_declined_approval_does_not_ask_the_author_twice`（被拒的那一笔以失败结果回到模型）、
`tests/test_agent_author_workflow_integration.py`（暂存候选→作者采纳→一个真实 Commit）。

**缺口**：没有打包成计划 §11 说的「冻结故事夹具 + 独立验收器 + 版本比较」（包内是
`yanxu_harness.evals` 的协议）；真实 Provider 质量、前端浏览器门与跨平台结果都**未执行**。

## 14. 前端与浏览器门的当次结果（2026-10-17）

本轮改动只在后端与文档（加 harness 制品/构建入口），前端源码未动。四个前端命令的当次结果：

| 命令 | 结果 | 说明 |
| --- | --- | --- |
| `npm --prefix frontend run typecheck` | **exit 0** | — |
| `npm --prefix frontend run build` | **exit 0** | 生产产物 347 个文件过 map 检查，`dist/.src-digest.json` 写入 360 个文件 |
| `npm --prefix frontend test` | **1624 passed / 21 failed**（154 文件，8 失败文件） | 与仓库记录的既有基线 **1617/21** 同一批：`design/numeric-guard`、`design/scale-guard`、`design/token-guard`、`services/agent`、`features/agent/Timeline`、`App`、`features/agent/Composer` |
| `npm --prefix frontend run test:browser` | **184 passed / 2 did not run**（8.0 分钟）；失败项按名可见，**总数未保存** | 仓库记录的既有基线是 **182/33/2**，但本次输出只保留了尾部名单（`shell`、`capability-status`、`chapter-review-revision`、`reading-column`、`theme` 等），**没有保存完整失败统计**。因此这四条**不足以认定浏览器门全绿，也不足以证明与基线逐项相同** —— 只能说「跑了、有 184 项通过、有失败项与 2 项未运行」 |

这四条不构成 AC20 的完整证据：Docker 镜像没有构建（只跑了 `docker compose config --quiet`），
远程 CI 没有实跑，真实旧数据副本演练也没有做。

## 15. HA06 评测协议（作者 2026-10-17 决定后实施）

计划 §11 要求「冻结故事夹具 + 独立验收器 + 版本比较」。按作者决定（复用包内协议、保留现有测试
并将其纳入协议、比较必须绑定夹具摘要/制品哈希/策略/脚本 Provider 版本）落地：

| 部分 | 位置 | 说明 |
| --- | --- | --- |
| 冻结夹具 | `tests/story_evals/cases.py` | **八份**夹具：`story-citation`（跨资料引用）、`story-cross-project`（跨项目拒绝）、`story-chapter-draft`（分段草稿→汇总→批准写入）、`story-unknown-evidence`（写入窗口内断开：账本保留 unknown、同一笔不重跑）、`story-material-update`（读资料→暂存候选，正典不动）、`story-long-context`（8,000 字长稿首尾原文都进模型视图且被引用）、`story-parent-child`（父子只读分析，走作者入口）、`story-approved-write`（批准后写入）。复用包的 `EvalCase`/`FixtureSpec`，夹具载荷经 `versioning.fingerprint_value` 得到 `story_case_digest`，整批得到 `story_case_set_digest` |
| 独立验收器 | `tests/story_evals/verifiers.py` | 只看真实产物与计数（工作区文件、Story Commit、operation 行、待审提案、工具结果、模型请求次数）；`VerifierOutcome` 区分 `infra_error` 与任务失败；`verifier_digest` 对验收器源码取摘要 |
| 运行器 | `tests/story_evals/runner.py` | 真实 `AgentService` + 脚本流 + 临时 vault；报告带夹具摘要、验收器摘要、协议（套件/脚本 Provider 版本/评测策略）、`harness_artifact`（版本 + sha256） |
| 比较 | `tests/story_evals/compare.py` | 夹具/验收器/制品/协议的任一项不同 → `incomparable` 并列出被拒理由；可比时才给 `same` / `artifacts-changed` / `verdict-changed` |
| 当次报告 | `scripts/ha06_story_eval_report.py` | 跑三份夹具并写 `build/story-evals/report.json`（含每例耗时与成本说明：脚本 Provider 无真实模型成本） |
| 门 | `tests/agent_runtime/test_story_eval_protocol.py` | **12 passed**：摘要稳定且对改动敏感、八例各自通过独立验收、报告绑定制品/策略/Provider、计数可重复、比较拒绝分支 |

当次运行（2026-10-17）：

```text
PASS  story-citation / story-cross-project / story-chapter-draft / story-unknown-evidence /
      story-material-update / story-long-context / story-parent-child / story-approved-write   （8/8）
harness_artifact = {version: 0.2.0a1, sha256: e61c3019…ab61a}
protocol = {suite: storyide-story-tasks/1, scripted_provider: scripted-core-script/1, policy: storyide-story-eval/1}
比较 = same（同一夹具两次运行）
```

计划 §11 的第一批任务**已全部有冻结夹具**：跨资料检索与引用、人物/世界资料更新与资料整理
（暂存候选、正典不动）、长章节草稿到正文批准（分段汇总 + 状态 + Story Commit + 恰好一条 applied）、
部分工具 unknown 证据（账本 unknown + 不重跑 + 模型只看到失败）、审批重启（写入恰好一次）、
跨项目拒绝、长上下文原文引用（8,000 字首尾原文都进模型视图）、父子只读分析。

### 做这一批时量到的两条宿主契约（值得记下来）

1. **「未知结果」由宿主分类，不由适配层猜。** `backend/agent_tools.py` 对未分类的 handler 异常一律把
   操作记成 `failed`，只有 `run_bash` 或异常文本带 `outcome unknown` 时才记 `outcome_unknown`。
   所以夹具要表达「可能已经发生」，必须按宿主这套词汇写；适配层只负责**如实读回**。
2. **模型看到的失败 ≠ 账本上的已证明。** 上一条那条路径上，模型拿到的是一次失败的工具结果
   （宿主把它翻成 `ToolRejected`），而账本里那一行是 `outcome_unknown`：`observe` 读出
   unknown 回执且 `reconciled=False`，`admit` 给 `EXISTING_RECEIPT` —— 同一笔**不会再被执行一次**
   （夹具实测 handler 只被调用 1 次）。恢复因此仍必须走业务证据，而不是「模型说失败了就当没发生」。
   另外：`propose` 类候选（如 `stage_material_change`）**不落 operation journal**（暂存不是执行），
   所以「未知结果不被重跑」这一类断言必须挑有账本的工具（`write_file`/`write_chapter` 等）。

**边界（未执行）**：真实模型写作质量、跨平台结果、前端浏览器门全绿都**没有**证据；
脚本流只证明协议与产物正确性（这正是作者指定的边界）。现有 `tests/agent_runtime/test_story_task_acceptance.py`
三个用例按作者要求保留，作为同一批任务的第二把尺子（协议之外的手写断言）。

## 16. HA05 只读子任务：按切片交付的现状（作者 2026-10-17 决定后）

作者定的首版语义：**模型可在当前任务范围内显式委派只读分析，作者也可直接要求；服务端创建父子关系；
只允许一层；资料范围/POV/工具权限取交集；孩子不能写正典、改权限或执行命令；上下文独立，只传任务说明
与必要资料；预算从父任务额度中预留；父等待时释放执行槽位；结果携带来源与版本回到父任务验收；
界面沿用 Timeline（可折叠的子任务状态/结果/取消），不新增控制台。**

| 切片 | 内容 | 状态 | 证据 |
| --- | --- | --- | --- |
| S1 策略与授权 | `backend/agent_child_policy.py`：一层、只读工具交集、资料范围交集、预算预留、spawn 身份 | **完成** | `tests/agent_runtime/test_child_delegation_policy.py` **12 passed**（含写/改权限/命令工具永不进孩子工具集、超范围资料拒绝、额度不足拒绝、重复委派同身份） |
| S2 存储 | `agent_v2_child_runs`（Agent schema 23）：幂等委派、预算预留汇总、CAS 迁移、父取消释放 | **完成** | `tests/agent_runtime/test_child_run_store.py` **6 passed**；schema/备份/删除/升级门 **89 passed**；golden 形状已按新表重生成 |
| S3a 执行器（作者入口） | `backend/agent_child_runner.py#ReadonlyChildRunner.delegate`：独立上下文的子运行（只读工具子集、轮数=预留额度、状态经 CAS 记账、结果带 `source`/`version`、父取消传播并释放预留） | **完成** | `tests/agent_runtime/test_child_readonly_runner.py` **8 passed**（含独立上下文不含父 transcript、写/命令工具永不进子运行、重复委派复用、额度收紧轮数、额度不足/超范围拒绝、缺 call 身份拒绝、父取消零请求且释放） |
| S3b 模型侧工具 | 注册 `delegate_readonly_analysis`（catalog + routing capability + 服务端构造 `child_delegator`） | **未开始** | 见下方「为什么 S3b 不只是加一个工具」 |
| S4 界面 | 现有 Timeline 里可折叠的子任务状态/结果/取消入口 | **未开始** | — |
| S5 覆盖 | 重复启动、等待环、孤儿、父取消、子审批等待、预算不足、跨进程恢复 | **未开始**（S2 已覆盖重复启动与父取消的存储面；其余需要 S3/S4） | — |

### 为什么 S3b 不只是加一个工具（下一片必须先解决的事）

作者语义里有两条在 S3a 里**没有**满足，而它们决定 S3b 的形状：

1. **「父等待时释放执行槽位」**：S3a 的子运行是在父任务的工具调用**里面**跑完的 —— 父任务整段
   时间都占着自己的 attempt/执行槽。要满足这一条，孩子必须是**独立 run/attempt**，父任务在等待时
   挂起并释放槽位、由唤醒机制拿到结果后继续。这属于计划 §10 的第 3–4 层（长任务与父子调度），
   不是「注册一个工具」能代替的：只加工具、内部仍旧同步跑完，会把「释放槽位」写成一句没有实现的话。
2. **「父任务资料范围」的来源**：现有 `backend/agent_tool_scope.py` 是**扣留**判定（哪些记录不进模型
   输入），不是可枚举的白名单。一个诚实且可验证的规则是「用父任务自己的读授权逐条校验调用方给出的
   `material_refs`：父任务读得到，孩子才可以读」（跨项目引用自然被拒）。这条规则我在 S3a 里用
   `scope_refs` 显式传入实现了等价效果，但把它接成模型工具之前应当先定下「父任务范围」是不是就等于
   这一条 —— 否则会与作者的「取交集」语义混在一起。

因此 S3b 的正确做法是：先把「孩子是独立 run + 父等待释放槽位」这条调度语义做出来（HA05 第 3–4 层），
再把工具与界面接上去。**先加一个同步跑完的模型工具会制造一个看起来能用、但违反作者语义的路径。**

S1 与 S2 是判定与记录，**还没有产品入口**：宿主路径上现在没有任何地方会创建孩子 —— 这一点必须
和「已支持子任务」分开记（AC17/AC18 因此仍是部分）。S3 起才会真正接上模型动作与执行。

## 17. 本轮收口时的验证数字（2026-10-17）

| 门 | 结果 |
| --- | --- |
| 整库 Python（`-p vaultguard`，逐测试 60s 看门狗） | **34 failed / 4596 passed / 19 skipped**；失败集合与本次接入开始前的整库运行 **逐项相同**（`comm` 差集为空），通过数 **+78** |
| 聚焦（`tests/agent_runtime` + durability/事件恢复/备份/删除/submissions/schema/制品/迁移演练） | **1113 passed**（含新增子任务用例；整库口径见下） |
| 账本（观察/准入/提升） | `tests/agent_runtime/test_host_ledger_recovery.py` **24 passed** |
| 运行期限 | `tests/agent_runtime/test_run_deadline.py` **9 passed** |
| 子任务（策略 12 / 存储 6 / 执行器 12 / 驱动与孤儿与取消 6 / 模型侧工具与投影 4 / 唤醒语义 3） | **43 passed** + schema/备份/删除/升级门 **89 passed** |
| 故事评测协议 | `tests/agent_runtime/test_story_eval_protocol.py` **7 passed**；`scripts/ha06_story_eval_report.py` 3/3 PASS |
| 故事任务（手写验收） | `tests/agent_runtime/test_story_task_acceptance.py` **3 passed** |
| 发行物/安装 | `tests/test_harness_artifact_lock.py` 6 passed；`scripts/ha01_harness_install_proof.py` 9/9 PASS |
| 前端 | typecheck ✅ / build ✅（347 文件过 map 检查）/ unit **1632 passed · 21 failed**（基线 1624·21，失败**文件集**相同：`design/numeric-guard`、`design/token-guard`、`design/scale-guard`、`services/agent`、`features/agent/Timeline`、`App`、`Composer`、`shell/ProjectShell`）/ browser **184 passed · 34 failed · 2 did not run**（基线 182·33·2；完整统计与 34 条失败用例名单见 `docs/implementation/evidence/browser-gate-2026-10-17.txt`，**刻意不放在 `fixtures/` 下** —— 那里被提交夹具完整性扫描当成杂物，本轮实际踩过一次） |
| 文档锚点 | `scripts/docs_anchor_check.py` exit 0（3007 锚点） |
| 变异电池 | `--check-anchors` 0 坏 + 具名 `MX92` 杀死 1/存活 0（全量未跑） |

### 新增 Agent schema 步骤（23 / 24）与随之而来的夹具规则

`agent_v2_child_runs` 是 Agent schema 的第 23 步（`AGENT_CHILD_RUN_SCHEMA_VERSION`，`initialize_task_schema`
逐级迁移 + `preflight_task_schema` 的半升级守卫 + 完整性清单；golden 形状 `tests/agent_store_schema_shape.json`
已重生成）。

**规则（本轮踩到四次，值得单独立一条）**：任何「把当前形状回退成历史版本号」的测试夹具，都必须把
该版本之后新增的**表**与**列**一并去掉（本轮是 `agent_v2_child_runs` 与
`agent_v2_chapter_draft_segments.{turn_id,attempt_id,operation_id}`），否则回退后的库是
「版本说 15/20、却带着 v23 的表 / v24 的列」这种自相矛盾的输入，preflight 会正确地拒绝它 —— 被测的迁移链
于是根本跑不到。反向两条：**未来版本**（如 `schema_version = 99`）的用例**不该**去掉它们（那是在测
「拒绝未知版本」）；回退到**表还不存在**的版本（如 v8）时，列也要用 `PRAGMA table_info` 判一下存在性再
`ALTER TABLE … DROP COLUMN`，否则夹具自己会炸在「no such table」。

## 18. HA05 S3b 模型侧只读委派：已落地（2026-10-17）

作者决定的语义现在有一条端到端可验的路径：**模型在作者当前任务范围内显式委派一次只读分析**，
父任务挂起并释放执行槽，孩子在自己的执行身份下跑完，结果带来源与版本回到父任务。

### 分层落地

| 层 | 位置 | 证据 |
| --- | --- | --- |
| S1 策略 | `backend/agent_child_policy.py`（一层、只读工具交集、资料范围交集、预算从父任务预留、spawn 身份） | `tests/agent_runtime/test_child_delegation_policy.py` 12 passed |
| S2 存储 | `agent_v2_child_runs`（Agent schema 23）：幂等委派、预算预留/释放、CAS 迁移、父取消级联 | `tests/agent_runtime/test_child_run_store.py` 6 passed |
| S3a 执行器（作者入口） | `backend/agent_child_runner.py#ReadonlyChildRunner`：`start`（登记）/`execute`（领取并跑完） | `tests/agent_runtime/test_child_readonly_runner.py` 12 passed |
| S3b 模型侧工具 | catalog 条目 + `agent.delegation` capability + `ToolCapabilityId` + 扩展登记（`required=True`）+ 服务侧 `child_delegator`（**只登记、不建 stream**） | `tests/agent_runtime/test_child_delegation_tool.py` 2 passed（含端到端） |
| S3c 唤醒 | `resume_messages#_child_wait_result` 三态 + `AgentService.run_pending_child_runs` 驱动 + `_pending_batch` 认 `child_wait` + `_core_resume_ready` 认 `child_wait` | `test_resume_batch_contract.py` 3 + `test_child_run_driver.py` 6（含孤儿重领、跨实例、取消） |
| S4 作者侧数据面 | `public_child_run`（`backend/agent_contracts.py`）+ `AgentStore._child_runs_for_turns` 挂到时间线的回合上；取消入口 `AgentService.cancel_child_runs`（孩子停 + 预留还回 + 父任务带着「已取消」继续） | `test_child_delegation_tool.py` 3（含时间线投影与内部身份不外泄）+ `test_child_run_driver.py` 的取消用例 |
| S4 界面渲染 | `frontend/src/features/agent/ChildRuns.tsx`：Timeline 里可折叠的子任务状态/结果/来源版本/额度与取消入口（终态不给取消按钮） | `ChildRuns.test.tsx` **5 passed**；`agentStream.test.ts` 子任务进入回合投影 **2 passed**（含「旧页面没这一格不许抹掉已知子任务」）；typecheck ✅ |

端到端用例（单一事件循环）：提交 → 挂起（孩子在册 `planned`、父任务放掉执行槽）→ 驱动领取并执行 →
结果写回交互 → 唤醒父任务 → **恢复那一跑的请求里，模型看到的是孩子带 `child_run_id` 与资料版本的
结论**（不是挂起占位文本）。

### 上一版失败的真实原因（这一轮查清并修掉）

1. **`_core_resume_ready` 只认 `question`/`approval`**（`backend/agent_service.py`）。它不认
   `child_wait`，于是恢复退回 `harness.run`：`assemble_resume_messages` 那条 `child_wait` 分支
   **根本没被调用**，checkpoint 里的挂起占位文本（`等待作者回答后继续。`）留在了历史里 —— 模型看到
   的是占位，而不是孩子的结论。这一条是**产品缺陷**，修法是把 `child_wait` 加进那个集合（一行）。
2. **测试夹具让父任务与子任务共用一个脚本流**（`stream_fn_factory` 是注入的，测试里两次调用拿到
   同一个对象）。子任务那一跑因此拿着父任务的剧本去调它根本没有的委派工具，读数里就出现
   `Tool delegate_readonly_analysis not found` —— 那是**夹具噪声**，不是产品路径：夹具现在按
   「声明里有没有委派工具」分叉（子任务只看得到只读工具子集）。

另外两条量具注意（都在实测里踩过）：整条链要在**同一个事件循环**里跑；判断「请求里有没有这个工具」
要读**声明**（`backend.agent_core.messages#get_current_tools`），不要读 `AgentContext.tools`（那里是空的）。

### 孤儿与跨进程

- **孤儿孩子**：`AgentStore.requeue_orphaned_child_runs(older_than_seconds=…)` 把崩溃留下的 `running`
  行在宽限期之后放回 `planned`，驱动这一趟就把它领走。**为什么只读子任务可以重跑**：孩子的工具集由
  策略层保证只含 `access == "read"`，重跑一次只读分析不会把任何效果做两遍 —— 所以这里的正确处置是
  「带证据地重领」，而不是像有副作用的操作那样停在 `unknown`。宽限期是必须的：正在跑的 worker 不能被抢
  （用例：`test_an_orphaned_running_child_is_requeued_after_the_grace_period` 同时验了「期内不碰」与
  「期后放回并跑完」）。
- **跨进程恢复**：孩子在册这件事只在账本里，换一个服务实例（等价于换进程）照样能领走并跑完
  （`test_a_child_registered_by_one_service_instance_runs_under_another`）。

### 仍然缺的 HA05 层（如实）

- **等待环**：结构上不可能发生（孩子拿不到委派工具，只允许一层），但没有专门的用例把它钉住。
- **子审批等待/长任务**：子任务是只读的，本来就不会产生审批；长任务与业务 checkpoint 的权威映射
  仍未做（计划 §10 第 3 层）。
- **界面（S4）已渲染**：Timeline 里能看到「只读子任务 N 个 · M 个进行中」，展开后是每个孩子的状态、说明、
  结论、来源、版本与额度，进行中的有取消按钮（终态不给，因为那会是一个点了也不会发生的事）。父任务在等待
  期间仍是 `waiting_user`（状态机没改），但界面上已经能看出「在等一个子任务」。
- **量具教训（又一条）**：父任务在取消生效前的一瞬间仍可能是 `waiting_user`，用「状态进集合即返回」
  的轮询会把这一瞬间当成终局，读数变成「父任务没被唤醒」。要等的是取消**之后**的 `succeeded/failed`。

## 19. HA05 第 3 层：长任务的业务映射（2026-10-17）

计划要求「业务 checkpoint 与通用 Run/task 的权威映射明确，不能用两个游标各自推进同一工作」。
本轮把**章节草稿**这一条长任务接上，规则与证据如下。

### 一个游标，两个视图

| 视图 | 权威 | 形状 |
| --- | --- | --- |
| 业务进度 | `agent_v2_chapter_draft_segments`（段是不可变的，`PRIMARY KEY(project_id, draft_id, segment_index)`） | `chapter_draft_progress(...)` → `{segment_count, staged_segments, next_segment_index, contiguous, gaps, provenance_missing, steps[]}` |
| 运行出处 | 每一段上的 `turn_id` / `attempt_id` / `operation_id`（Agent schema **24**） | 同上 `steps[].turn_id/attempt_id/operation_id` |

两条硬规则：

1. **只能接着下一段写**：`segment_index > staged + 1` 直接拒绝（`chapter_draft_segment_out_of_order`）。
   跳着写会让「第几段」与「这一跑做了哪些」对不上 —— 那正是两份游标各自推进的起点。
2. **幂等重试不覆盖出处**：同一段内容重放（`idempotent_retry`）保留**第一次**的出处，段本身不可变。

`provenance_missing` 与 `gaps` 是**如实报告**：迁移前写的段没有出处（那就不假装有），索引不连续就列出来，
不静默补一个「现在 + N」或者把缺口抹平。

### 证据

`tests/agent_runtime/test_chapter_draft_progress.py` **5 passed**（出处记录、跳写拒绝且游标不动、
下一段索引随段数推进、无出处的段如实上报、幂等重试保留首次出处）+ 既有的草稿/成果/备份族
**1115 passed**（`tests/agent_runtime` + 章节草稿 + 成果应用 + schema/备份/删除门）。

### 资料盘点/同步等 story job（同一层的第二条）

story job 自己就是业务游标：`story_jobs.attempt`（唯一的重试计数）+ 状态 + `story_job_events` 序列。
本轮补的是它与 run 的对照（**story schema 10**，两列仅记出处、不参与 payload 指纹）：

| 项 | 形状 |
| --- | --- |
| 出处列 | `story_jobs.agent_turn_id` / `agent_attempt_id`（`_add_column_if_missing`，旧库自动补列） |
| 记账 | `DurableJobService.attach_agent_provenance(job_id, turn_id, attempt_id)`：只写一次；换一跑来认领同一个 job 明确拒绝（`job already has a different agent provenance`） |
| 唯一进度视图 | `DurableJobService.progress(job_id)` → `{status, attempt, agent_turn_id, agent_attempt_id, provenance_missing, last_event_seq, error_code, …}` |
| 工具侧 | `_create_story_narrative_run` 在 job 入队后记出处；**记不上不让整次调用失败**（job 已经在队列里，作者该看到的是它），只留一条告警，`provenance_missing` 如实上报 |

证据：`tests/agent_runtime/test_story_job_progress.py` **6 passed**（出处记录、重复记账幂等、换一跑被拒且不改写出处、
旧 job 如实上报缺出处、两个回合同一件工作仍是同一个 job、工具侧记不上也不抛）。

### 还没做的部分（同一层剩下的）
- **通用 `tasks` 表**（`agent_v2_tasks`/`task_batches`）与草稿/ job 游标之间还没有显式引用：现在草稿与 job
  都只带 `session_id`（job 另带 agent turn/attempt 出处），没有 `task_id`。是否需要一条「这项工作属于哪个任务」
  的绑定，取决于写作品任务是否要跨会话续写 —— 这是产品语义，留给作者确认后再接。
- **RAG 索引 job（`story.rag_index.refresh`）不是 agent 发起的**（作者从控制台触发），所以它**不该**
  记 agent 出处。这一格不是缺口而是分类：`progress()` 现在给 `origin ∈ {agent, other, unknown}`，
  `provenance_missing` 只在 `unknown`（本该有出处却没有）时为真 —— 把「设计如此」和「真缺口」分开，
  两者混在一起会让告警没有意义。用例见 `test_story_job_progress.py` 的
  `test_an_author_triggered_job_has_no_agent_origin_by_design`（含「字面量与模块常量一致」的守卫）。

## 20. 草稿归属写作任务（作者 2026-10-17 决定后实施）

作者决定：支持同项目内跨会话续写；草稿归属**稳定的写作任务**，session 只记来源。落成的形状：

| 规则（作者原话的落点） | 实现 |
| --- | --- |
| 草稿绑定 `project_id` + `writing_task_id`；`session_id` 保留为创建/修改来源 | Agent schema **25**：`agent_v2_chapter_drafts.writing_task_id` + `draft_version`，索引 `(project_id, writing_task_id)`；`chapter_draft_progress` 同时给出 `writing_task_id`、`created_session_id`、`last_writer_session_id`（后者由最后一步所属回合**查**出来，不是按「最近活跃」猜） |
| 写作任务与通用 tasks 建立明确映射，不能拿某次 run/attempt 当永久归属 | `writing_task_id` = `agent_v2_tasks.task_id`；工具侧用 `AgentStore.task_id_for_turn(turn_id)`（`agent_v2_task_batch_items`）解析，**任务跨 run/attempt 稳定** |
| 作者可在新会话显式选择「继续已有写作任务」 | `continue_chapter_draft(...)`：按 `writing_task_id` 找可续写草稿；找不到 → `chapter_draft_task_not_found`；多于一份 → `chapter_draft_task_ambiguous` 并列出候选 id，**绝不取最近一份** |
| 普通新会话不自动接管或合并草稿 | 跨会话写入需要 `allow_cross_session=True` **且** 带上同一个 `writing_task_id`；任务草稿被无任务的会话碰 → `chapter_draft_task_required` |
| 同一草稿只有一个归属任务 | 首次写入时绑定；之后带另一个任务 → `chapter_draft_task_conflict` |
| 并发续写与人工编辑用版本校验，冲突明确提示，不覆盖 | `draft_version` 每写一段 +1；`stage(..., expected_draft_version=N)` 不匹配 → `chapter_draft_version_conflict`（数据一个字不变）。章节侧的 `expected_revision_id`/`base_content_fingerprint` 照旧 |
| 旧草稿只有 `session_id` 时保留原记录；有唯一可靠映射才补绑定，不按「最近任务」猜 | `progress().task_mapping.status` 对旧草稿是 `unmapped`；补绑定只能由作者**显式**调用 `bind_writing_task(..., dry_run=...)`，已绑别的任务会被拒，dry-run 一个字节都不写 |
| 跨会话续写不继承旧批准；正文入库仍走当前授权与版本绑定预览 | 续写只交出草稿与进度（`write_chapter` 的 `requires_approval` 与版本绑定预览不变）；草稿本身不存任何批准状态 |

证据：`tests/agent_runtime/test_chapter_draft_progress.py` **13 passed**（出处记录、跳写拒绝、下一段索引、
无出处如实上报、幂等重试保留首次出处、归属任务与冲突、无任务会话被拒、跨会话续写来源更新、
版本冲突不覆盖、显式续写/歧义/找不到、旧草稿 dry-run 补绑、回合任务绑定）。

夹具教训（schema 25 追加）：回退版本号的夹具还要 `DROP INDEX IF EXISTS idx_agent_v2_chapter_drafts_task`
**再**删列 —— 先删列会被 SQLite 以「error in index … after drop column」拒绝。

## 21. HA03 C1/C2 口径对照的当次读数（2026-10-17）

按 [HA03 迁移计划](standalone-harness-context-migration-plan.md) 的 C1/C2，先把「两边算得一样」量出来。
仪器：`tests/agent_runtime/test_context_contract_parity.py`（**7 passed + 1 skipped**，只读，不接运行时）。

### C1 请求信封：容量与预留**逐项相等**

| 窗口 / 输出预留 | 宿主 `effective_input_tokens` | 包 `capacity_for(...)` | 宿主预留 | 包预留 |
| --- | --- | --- | --- | --- |
| 200,000 / 8,192 | 183,104 | **183,104** | 16,384 | 16,384 |
| 32,000 / 4,096 | 25,088 | **25,088** | 6,400 | 6,400 |
| 4,096 / 512 | 2,765 | **2,765** | 819 | 819 |
| 1,000,000 / 32,000 | 983,104 | **983,104** | 16,384 | 16,384 |

即：把宿主算出的预留与安全余量喂给 `ContextWindow` 之后，包的 `RequestBudget.capacity_for` 与宿主的
`context_budget_details` 给出**同一个容量**，并且两侧都满足 `容量 = 窗口 − 预留 − 安全余量`。
这是 C3（换入口）可以开工的前提。

### C1 找到的**真实差异**（记在这里，不许在迁移时悄悄抹平）

- **C1-1 未知窗口的兜底**：`context_budget_details(None, …)` 仍然返回
  `effective_input_tokens = 40_000`（兜底值，不是从窗口算出来的；`provider_context_window` 仍是 `None`），
  而包在 `ContextWindow(limit_tokens=None)` 下 `fits` 是 `None`。迁移前必须决定：把宿主的兜底也改成
  「未知」，还是把 40,000 显式当作 `limit_tokens` 交给包。用例把现状钉住（改口径就会红）。
- **C1-2 字节上限两边各配一份**：宿主的请求预算报告里**没有**字节上限（`payload_limit` 为 `None`），
  而包有可选的 `max_payload_bytes`。这一维度当前无从对照（用例据此 skip，而不是假装比过）；
  迁移时要么把宿主的控制 envelope 上限显式传给包，要么明确「字节维度只由包管」。

### C2 工具批次边界：两侧都不切断、都不丢未答复的调用

- 批次大于「保留最近若干」的目标时，宿主把**整批**挪到 compactable 一侧（`recent == []`），
  包把同一批放在**一个** `tool-roundtrip` 片段里（`positions == (1, 2, 3)`）；
- 缺一个结果时，宿主 `split_history_for_projection` 抛 `IncompleteToolBatchError`；包的片段里
  `declared_call_ids` 仍含未答复的那个 id、`answered_call_ids` 不含它 —— **没有把未答复调用算成已答复**。

两条都是「不许切断/不许丢」的正面判据，C3 切换之后要继续绿。

### C4 工具输出截断：两侧都截，形状不同（C4-1）

用同一段 30,000 字符的工具输出、宿主上限 20,000：

| | 结果 | 说明 |
| --- | --- | --- |
| 宿主 `agent_limits.bounded_value(text, 20000)` | **19,998 字符**，开头保留、末尾一个「…」 | 尾部整段丢弃；**不说丢了多少**，也没有原文去处 |
| 包 `bounded_tool_output(..., max_chars=20000, head_chars=1200, tail_chars=800)` | **2,545 字符**，开头 1,200 + 结尾 800 | 前面一条截断横幅（总字符数 + 指纹）+ `artifact_ref=` 指路，`omitted_chars=28,000` 如实写明 |

**这是 C4 的前置结论**：不能把包直接接上去 —— 那会把模型看到的工具输出从 ~20,000 字符缩到 ~2,000 字符。
C4 必须先定「保留多少」：把宿主的上限映射成包的 `head_chars`/`tail_chars`（例如 18,000/1,500），
或者接受更小的视图 + 工件引用（那时要确认 `require_durable` 与宿主的 transcript archive 对得上）。
用例 `test_the_host_truncates_head_only_while_the_package_keeps_head_and_tail` 把两侧形状都钉住。

**C4 的前置条件（本轮读实现量到的，必须先解决才能切换）**：包的 `bounded_tool_output` 有三条硬规矩 ——
① 只对**超过**上限的内容生效（没超就 `ContractError`）；② `require_durable=True` 而 store 不 durable 时
**拒绝**（「不指一个会消失的原文」）；③ 先 `put` 原文、再 `holds` 校验，读不回来就拒绝。
所以宿主必须先把包的 `ArtifactStore` 协议实现在**既有的** transcript archive 上（`SqliteArtifactStore`
是包内的另一套 schema，接上去就成了第二个归档库，违反「不建第二份」）。这一条不解决，C4 只能继续用
宿主自己的 head-only 截断 —— 那也是当前的正确状态，不是遗漏。

## 22. HA03 C3：投影搬到 `prepare_context`（2026-10-17）

按 [HA03 迁移计划](standalone-harness-context-migration-plan.md) 的 C3 与「先拆函数再切换」的顺序落地：

| 之前（桥接） | 现在（C3） |
| --- | --- |
| `AgentLoopConfig` 不带投影钩子；`_budgeted_stream_fn.dispatch` 自己 `inspect`，`fit is False` 时调 `context_projector` 并就地替换请求视图 | `AgentLoopConfig.prepare_context=self._prepare_context(on_event, reasoning_effort)`：每轮发请求**之前**测预算、unfit 才投影、返回 `{"view": …, "context_state": …}` 给 reducer；`dispatch` **不再投影**，只做最终闸门与记账 |

落点：

- `backend/agent_runtime/runner.py#CoreHarness._prepare_context`：预算尺子 `_inspect_payload`（**payload 构建与计量都在 try 里** ——
  `build_wire_payload` 自己也会抛 `RequestBudgetExceeded`，上一版只包住计量，异常会穿过预算门）；
  投影失败记 `projection_error` 而不是静默放过；事实留在 `_preparation_facts` 供 `dispatch` 组装 DTO。
- `backend/agent_runtime/runner.py#CoreHarness._budgeted_stream_fn`：删掉投影分支，`projection_attempted` /
  `projection_applied` / `pre_projection_input_tokens` / `checkpoint_version` 改从 prepare 的事实读。
- **拒绝仍留在 `dispatch`**（`request_budget_exceeded` 的终态语义不变）；`prepare` 里不做拒绝 ——
  那会把 `failed` 改成 `usage_limited`，属于另一件事。
- 返回值是**映射**而不是 `PreparationOutcome`：包的 `Runner` 读 `prepared.get("view")` /
  `preparation.get("context_state")`（`PreparationOutcome` 是 `ContextController` 的返回形状，两者不是一回事）。

证据（当次）：`tests/agent_runtime` **1059 passed / 1 skipped**；其中
`test_core_runner.py`+`test_request_budget.py` **162 passed**（含「过预算时投影恰好一次、原始归档不变、
`projection_applied is True`」那条）、`test_core_service_flow.py` + 六个 `test_agent_context_*.py` **137 passed**。

### C5：圆环的 `context_state` 与投影事实接上了

圆环那一侧本来就只认 `request_budget` / `context_dispatched` / `context_usage` 三种事件，并按
`model_request_id` 归属（`backend/agent_store.py` 的 `context_state` 组装；provider usage 只校正**同 id**
那一次请求 —— 用例 `tests/test_agent_event_recovery.py::test_projected_request_reduces_context_state_at_the_dispatch_boundary`）。
C3 之后 `dispatch` 发出的 `request_budget` 载荷里已经带 `projection_attempted` / `projection_applied` /
`pre_projection_input_tokens` / `checkpoint_version`（来自 prepare 的事实），所以圆环看到的是
`state="projected"`、`before_compression_tokens` = 投影前、`after_compression_tokens` = 投影后。

把两侧接起来的判据加在既有端到端用例里：
`tests/agent_runtime/test_core_runner.py::test_over_budget_dispatch_projects_complete_tool_history_without_changing_archive`
现在额外断言 `projection_attempted is True` 且 `pre_projection_input_tokens > estimated_input_tokens`
（当次 24 passed：该用例 + `test_agent_event_recovery.py` 全族）。

### C6：摘要的等待上界 = min(摘要自己的期限, 这一跑剩余期限)

摘要不是独立的一次运行。宿主原来只按 `policy.summary_deadline_seconds` 等摘要，跟运行期限没关系 ——
于是一次「摘要拖过运行期限」会让整跑以超时收尾，而摘要本身并不产生正典效果。

落点：`backend/agent_service_projection.py#summary_wait_budget`（纯函数）+ `_runtime_context_projector` 里的摘要等待：

| 输入 | 结果 |
| --- | --- |
| 没有运行期限 | 用摘要自己的期限，`source="summary"` |
| 运行剩余 < 摘要期限 | 取运行剩余，`source="run"`（**capped**） |
| 这一跑已到期 | 返回 ≤0 → 直接 `_ContextSummaryFailure("run_deadline_exceeded")`，**不再发摘要请求**，原文与检查点不变 |
| `created_at` 缺失或不是 ISO 时间 | **不猜**，退回摘要自己的期限 |

注意：作者显式发起的 `create_context_compression` **保持**它自己的期限（那是独立操作，不属于某一跑的剩余时间）。

证据：`tests/agent_runtime/test_summary_deadline_budget.py` **4 passed**；相关族
（`test_core_service_flow` + `test_core_runner` + 两个 context 压缩族 + `test_run_deadline`）**245 passed**。

仍未做（同一计划的后续）：C4 需要先做 `ArtifactStore`→宿主归档的适配器（§21 C4 前置条件）。
