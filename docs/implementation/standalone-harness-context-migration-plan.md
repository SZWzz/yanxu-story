# HA03 迁移计划：把上下文投影/计量/摘要换成包内机制

日期：2026-10-17。对应[接入规划](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md) §8 与
[契约差异表](standalone-harness-adoption-contracts.md) §11 里如实登记的缺口：**包内通用上下文机制
（`prepare_context` / `ContextController` / `RequestBudget` / `SummaryCompactor` / `FragmentProjector`）
在宿主路径上一个都没用**，宿主仍用自己的投影、计量与摘要，桥接只负责把宿主投影器接回
「真正超预算的那次派发」。

这份计划**不改运行时**，它把下一步拆成可以各自收口的切片，并写清每一步的对照判据与「不许动的东西」。

## 1. 现在的分工（读代码得到的现状）

| 关注点 | 今天的实现 |
| --- | --- |
| 窗口/预留/余量计算 | `backend/agent_context_policy.py#resolve_context_policy` + `context_budget_details` |
| 请求前预算判定 | `backend/agent_runtime/request_budget.py#inspect_request_budget`（按 wire payload 字节与 token 估算） |
| 投影触发 | `backend/agent_runtime/runner.py#CoreHarness._budgeted_stream_fn`（`fit is False` 才调用投影器） |
| 投影内容 | `backend/agent_service.py#AgentService._runtime_context_projector`（分段、写 checkpoint、摘要、来源版本） |
| 摘要 | 宿主的摘要服务（`context_policy.summary_*` + 档案压缩操作账本） |
| 工具输出截断 | 宿主 `ToolDefinition.max_result_chars` + `payload_too_large` |
| 圆环占用 | 宿主 `agent_v2_event_state.context_state_json` + 每个请求的 `model_request_id` |

包内提供但**尚未使用**的对应物（0.2.0a1）：`yanxu_harness.context` 的 `ContextController`、
`FragmentProjector`、`WindowedProjector`、`message_fragments`、`RequestBudget`、`ToolOutputPolicy`、
`bounded_tool_output`、`SummaryCompactor`、`ArtifactStore`/`InMemoryArtifactStore`，
以及 `AgentLoopConfig.prepare_context`（入参 `RequestPreparation`，出 `PreparationOutcome`）。

## 2. 切片（每一步都能独立收口，且不切换运行时的那些步先做对照）

### C1 · 窗口与预算的口径对照（只读，不接线）—— **已做，见契约差异表 §21**

把宿主的 `resolve_context_policy` 输出映射成包的
`ContextWindow(limit_tokens, output_reserve, safety_margin)` 与
`RequestBudget(window, max_payload_bytes, on_unknown)`，对同一批 `(provider, model, window, output)`
逐组比较：

- 相等：两侧算出的**容量**与**预留**一致；
- 不等：逐项写出差在哪（宿主用 wire payload 字节 + 估算，包用 `MeasurementInput` 计量），
  并判断是否**必须**对齐（例如宿主的口径是安全侧的，可以保留宿主值作为 `ContextWindow` 的输入）。

出口：`tests/agent_runtime/test_context_contract_parity.py`（新增）—— 只读，不接运行时。
**未知窗口**必须两侧都保持「未知」，不能一边 unknown 一边 proceed。

### C2 · 分段/摘要的切分对照（只读）—— **批次边界与未答复调用已对照，见 §21**

宿主的 `backend/agent_context_compaction.py#split_history_for_projection` /
`chunk_transcript_for_summary` 与包的 `context.message_fragments` + `FragmentProjector` 对同一份历史
逐块比较：块边界（完整工具批次）、丢/留计数、指纹。差异要么修宿主、要么接受并写进差异表。

出口：同一个对照测试文件里的第二组用例。

### C3 · 用 `prepare_context` 替换 `project_context` 桥接 —— **已完成，见契约差异表 §22**

今天宿主在 `_budgeted_stream_fn` 里自己调投影器；包内的正规入口是
`AgentLoopConfig.prepare_context`（每轮一次、返回值带 `view`/`context_state`/`refused`，
并且 `RequestPrepared` 会让宿主在自己那一侧确认后再发请求）。

做法：用 `ContextController(projector=FragmentProjector(...), budget=RequestBudget(...), mandatory=…)`
包住**同一份**宿主投影逻辑，然后：

- `prepare_context` 返回 `PreparationOutcome(view=…, context_state=…)`；
- 宿主的 `_budgeted_stream_fn` 只保留「拒绝 → `usage_limited/context_budget_exceeded`」与事件投影；
- 投影**不再就地改写** transcript（与今天的桥接一致：视图可重建、原文完整）。

判据：`tests/agent_runtime/test_core_runner.py`（投影一次、原始归档完整）、
`test_request_budget.py`（每个请求自己的 `model_request_id`/usage 归属）继续绿；
`test_agent_context_compression.py`（确认后 checkpoint 进入下一次请求、不删可查历史）继续绿。

**本轮核实到的接线约束（实施前必须逐条处理，否则会踩到「同一请求两套处理」）**：

1. **没有提交端（commit port）前置**：包的 `Runner` 只在 `prepare_context` 与
   `transform_context` / `persist_transformed_context=True` **同时配置**时拒绝（`ContractError`）。
   宿主现在两者都没配（HA01 桥接删掉了 `project_context`），所以可以直接换成 `prepare_context`。
2. **`_budgeted_stream_fn.dispatch` 今天一身多职**，切换前要把职责拆开：
   预算判定与 `request_budget` 事件（`prepare` 里做，还是留在 `dispatch`）、
   `model_request_id` 与 `request_ordinal` 记账、provider 上下文溢出后的一次重试、
   `context_usage` 归因到具体请求。**两处都发 `request_budget` 事件就会重复**，这是一定会踩的坑。
3. **投影器要拿到「本回合新增的 user 消息」**：今天由 `CoreHarness._active_user_messages` 维护；
   `prepare_context` 的入参 `RequestPreparation` 里没有这一格，需要继续用宿主自己那份（同一来源，
   不能从 `preparation.messages` 反推）。
4. **仓库里的 `prepare_context` 返回形状**：`PreparationOutcome(view=…, context_state=…, refused=…)`；
   `refused` 会被 reducer 变成 `usage_limited / context_budget_exceeded`（不发请求、不算一轮），
   正好对上宿主今天「预算不合就不派发」的语义 —— 用它可以取代 `BudgetRejectedStream` 那条本地拒绝路径。

实施顺序建议：先把 (2) 的职责拆成两个函数（事件与记账留在 dispatch、判定与投影进 prepare），
再切换，最后删掉 dispatch 里的旧投影分支（避免双重裁剪）。

### C4 · 工具输出截断与原文归档 —— **形状已对照（§21 C4-1）；前置：包 `ArtifactStore` 协议要实现在宿主既有归档上**

`ToolOutputPolicy(max_chars, head_chars, tail_chars, require_durable)` + `bounded_tool_output` 取代
宿主的 `max_result_chars` 截断；原文仍进宿主的 transcript archive（**归档归属不变**）。

切换前必须先做一个适配器：把包的 `ArtifactStore` 协议（`put`/`get`/`holds`/`durability`）实现在宿主的
既有归档上。理由是包的三条硬规矩（§21 C4 前置条件）：内容超限才生效、`require_durable` 与 store 的
durability 不符就拒绝、以及**先存再给引用**且要求引用读得回来。直接接 `SqliteArtifactStore` 会多出一个
归档库，直接把宿主截断包成 `BoundedToolOutput` 又会凭空造一个读不到的 `artifact_ref` —— 两者都不许。
适配器落地之后，C4 只剩「保留多少」这一个配置（默认 `head_chars=18_000`/`tail_chars=1_500`）。

**原文放哪：三个候选与各自代价（需要作者定，本轮只核对事实不选）**

| 候选 | 事实 | 代价 |
| --- | --- | --- |
| A. `agent_v2_artifacts`（`kind="tool_output"`、无 target） | 该表已有 `content_text`/`content_sha256`/`content_chars`/`source_manifest_json`，按 `project_id` 隔离，已纳入备份/删除门；且 supersede 只在**带 target** 时发生（`_stage_artifact_connection` 的注释写明「两段普通回答都是作者要的」），所以追加写入不会互相顶掉 | 这些行会出现在作者的成果列表（`ArtifactList`）里 —— 除非再加一个「工具原文不进列表」的过滤，那又是一处产品可见的改动 |
| B. 新表（`agent_v2_tool_outputs`） | 干净、追加式、与成果列表无关 | 新表要接进项目删除/备份/恢复门（AC16 那一族），并新增 schema 步骤 |
| C. 既有 transcript archive（新 entry kind） | 归档本来就存 transcript；工具输出属于 transcript 的一部分 | archive 是按消息/快照组织的，塞任意 blob 需要新的 entry 语义与读取路径 |

本轮核对到的另一条事实：`MAX_ARTIFACT_CONTENT_CHARS` 会限制单条 artifact 内容，30,000 字符的工具输出在限内。
三个候选都要保持「原文可读回来、可随项目删除、可备份恢复」，所以无论选哪个，`holds()` 都必须真的能读到字节。

判据：`tests/agent_runtime/test_public_dto_leak.py`（公开边界）、`test_tool_gateway.py`（结果形状）、
`test_agent_context_compression.py#test_oversized_tool_batch_is_split_as_hashed_source_fragments`。

### C5 · 圆环与 `context_state` —— **已完成（随 C3 一起接上，见契约差异表 §22）**

圆环读的 `context_state` 改由 `PreparationOutcome.context_state` 写入，键集与今天的
`agent_v2_event_state.context_state_json` 保持在 DTO 层不变（前端不认识新键，就不要加新键）。
必须继续绑定 `model_request_id`：每个请求一份，不累计多次 attempt。

判据：`tests/test_agent_context_budget.py`、前端 `TaskContextPanel.test.tsx`。

### C6 · 摘要的取消与期限统一 —— **已完成，见契约差异表 §22「C6」**

`SummaryBudget(max_calls, max_input_chars, max_output_chars, timeout_seconds)` 与运行期限
（`STORYIDE_AGENT_RUN_DEADLINE_SECONDS`，已接）统一到同一个取消边界；摘要的已发生开销按
`SummaryUsage` 记账，取消时**不丢**（对应包内 R1 的教训）。

判据：`test_run_deadline.py` + `test_agent_context_compression.py` 的失败状态族。

## 3. 不许动的东西（每一步都适用）

- **故事范围仍归宿主**：POV、资料可见性、知识时点、隐私范围、源版本由 `backend/agent_tool_scope.py` /
  `story_material_scope.py` / `agent_context_policy.py` 决定；包只负责投影/计量/摘要的**机制**。
- **checkpoint 的发布时机与恢复语义**仍归宿主（`backend/agent_runtime/checkpoint.py`、
  `resume_messages.py`）：投影只换请求视图，不换 transcript，也不改 `assemble_resume_messages`。
- **不许出现第二套裁剪**：C3 落地后，宿主侧那条「`fit is False` 才调投影器」的触发要**删掉**，
  不能两处都能触发。
- **未知保持未知**：窗口/计量未知时不许当成「够用」也不许当成「溢出」，两侧口径必须一致（C1 的判据）。

## 4. 顺序与理由

C1/C2（只读对照）→ C3（切换入口）→ C4/C5（输出与圆口）→ C6（摘要期限）。
先把「两边算得一样」证出来，再切换；切换只换**入口**（`project_context` → `prepare_context`），
不换投影内容 —— 这样每一小步都能用现有测试判断有没有退化。

## 5. 已知风险

| 风险 | 说明 |
| --- | --- |
| 计量口径差异 | 宿主用 wire payload，包用 `MeasurementInput`；差多少必须落在 C1 的对照里，不许「取小的那个」 |
| 缓存键 | `FragmentProjector` 的缓存按 `policy_version`；宿主的故事策略指纹必须映射成一个稳定版本号，否则缓存会跨策略复用 |
| `prepare_context` 的时机 | 每轮一次、在发请求之前；宿主的 checkpoint 发布原本跟着投影走，切换后要确认「确认后才发」这条没丢 |
| 摘要所有权 | 包内 `SummaryCompactor` 只管摘要文本与用量；摘要**进入模型视图的包装**（低信任前缀）与 checkpoint 语义仍在宿主 |
| 回退 | C3 之后 `project_context` 不再被用；回退要把 `prepare_context` 摘掉并恢复桥接（代码回退，不涉及数据格式） |
