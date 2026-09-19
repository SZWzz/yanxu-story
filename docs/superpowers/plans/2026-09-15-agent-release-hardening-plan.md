# StoryIDE Agent 发布级修复执行计划

日期：2026-09-15  
状态：已完成（确定性门禁通过；真实 provider canary 环境阻塞）  
关联评审方案：[`2026-09-15-agent-review-remediation-luna-plan.md`](./2026-09-15-agent-review-remediation-luna-plan.md)

## 目标与边界

把当前 Agent v2 收口到“可以发布”的最低标准：SQLite 是跨进程、重启和迟到 worker 的事实来源；作者审批仍然是唯一的变更闸门；未知副作用不被伪装成成功，也不被普通 retry 自动重放；SSE、timeline、pending interaction 和 cancel 在刷新/多 worker 下仍然可恢复。

只修改当前 `backend.main:app`、当前 `/` 前端和 v2 测试。不得恢复已删除的旧 Agent runtime，不把 fake/test provider 当成真实 canary，不删除现有用户数据或用重建数据库规避迁移。

## 已确认的发布阻断项

| 优先级 | 缺口 | 证据/风险 | 修复验收 |
| --- | --- | --- | --- |
| P1 | operation update 没有 attempt/lease/CAS fencing | recovery 后旧 worker 仍可把 `outcome_unknown` 改成 `applied` | 旧 lease 的 late result 不能改变 unknown 或追加终态事件 |
| P1 | interaction 只在 resolve 时检查过期 | 最后一个 item 过期后 turn 永久 waiting，后续 FIFO 被堵住 | sweeper/入口收口为 `expired`，不会用空 decision 自动 resume |
| P1 | cancel 主要依赖进程内 token | 未被本进程 task 调度的 queued turn 取消后仍为 queued | DB CAS 取消 queued/waiting；running 通过 durable cancel request + cooperative token 收口 |
| P1 | retry 使用旧 turn 的 history 覆盖后续 session history | retry 非尾 turn 会丢掉之后已成功轮次 | 非尾 turn 拒绝 retry；session history 不被旧 retry 覆盖 |
| P1 | SSE 只读进程内 queue，claim loser 会死循环 | 多 worker/跨进程事件不可见，重复 worker 可能永久运行 | heartbeat 期间 tail durable events；claim loser 观察 DB 状态后退出 |
| P2 | session 初始化只取第一页，timeline turn 查询无界 | 大会话刷新遗漏最新状态且内存/响应无界 | 初始化和切换走分页恢复；服务端最新 turns 有界 |
| P2 | run_bash 黑名单可绕过 | `eval`/`git clean -xffd` 等未被可靠阻断，workspace 外可读 | 默认不进入 model registry；直接调用也不能绕过固定策略 |
| P2 | approved target 变化只失败 operation，不进入 stale/reapproval 状态 | 作者看不到“需要重新审批”的明确事实 | 旧 preview 标 stale、保留失败原因，retry 生成新 preview |
| P2 | unknown operation 没有安全 reconcile 路径 | UI 暴露 retry，但服务端只能 409，作者无法核对后收口 | 文件 operation 只在 before/after hash 可证明时 reconcile；Bash 仍不可自动 reconcile |
| P2 | deferred args/pending/history 多处只按叶子或单字段限额 | 48 个合法 item 可以放大 SQLite/HTTP 负载 | args、pending batch、history、event 全部按序列化总量拒绝超限 |
| P2 | provider client 每次 run 创建但不显式关闭，配置快照与 live key 可能错配 | 长运行泄漏连接；排队期间修改设置后旧 snapshot 使用新 key | run finally 关闭 client；配置变化显式失败，不使用错配 secret |

## 强制工作流

每个阶段都遵循：

1. 先新增最小聚焦测试，运行并记录真实 RED；
2. 实现最小修复，运行聚焦 GREEN；
3. 跑受影响回归；
4. 更新 `docs/implementation/rebuild-progress.md`，记录命令、结果和阻塞。

不通过删除测试、放宽断言、增加 sleep 或把错误转成 fake success 来取得绿色。

## Phase 0：基线与 RED（当前阶段）

新增 `tests/test_agent_release_hardening.py`，覆盖：

- `test_late_operation_cannot_overwrite_recovered_unknown`；
- `test_expired_interaction_closes_turn_and_does_not_resume`；
- `test_cancel_queued_attempt_is_durable`；
- `test_retry_of_non_tail_turn_is_rejected`；
- `test_events_stream_replays_events_written_by_another_store`；
- `test_claim_loser_exits_when_attempt_is_no_longer_queued`；
- `test_bash_policy_blocks_eval_parent_paths_and_all_git_clean_force_forms`；
- `test_deferred_interaction_rejects_aggregate_payload_over_limit`；
- `test_changed_approved_target_is_stale_and_requires_new_preview`；
- `test_file_operation_reconcile_requires_matching_hash`；
- provider client close/config snapshot mismatch tests；
- 前端 timeline 初始化/切换必须继续读取 cursor 分页，并在 waiting/expired/canceled 状态提供作者可见动作。

本阶段只允许增加测试和必要的测试注入点。RED 命令：

```bash
.venv/bin/python -m pytest -q tests/test_agent_release_hardening.py
```

## Phase 1：durable fencing、claim 和 cancel（P1）

- 给 operation 写入增加 `attempt_id + worker_id + lease_token + expected_status` 条件；旧 worker 只能得到 `AgentConflict`，不能改变 `outcome_unknown`。
- 对 streaming assistant progress/event 增加当前 lease 校验，late worker 不能继续污染 turn/event。
- claim 失败后读取 attempt 的真实 status；如果已是 canceled/running/terminal，当前 task 退出，不无限重试。
- 增加 store 级 durable cancel：queued/waiting 原子终止并写取消事件；running 标记 cancellation requested，当前 worker 通过 token/lease 收口；scheduler 不领取 canceled attempt。
- 把 setup/history/provider 创建也纳入 terminal finalize 的异常边界，避免已 claim 但未进入 `try` 的运行永久 running。

验收：两个 service 实例争抢一个 attempt 只有一个执行；恢复后的 unknown 不被 late success/failure 覆盖；HTTP/重启后的 queued cancel 都是 canceled。

## Phase 2：interaction expiry、stale 和安全 reconcile（P1/P2）

- 增加幂等 `expire_due_interactions()`，在 store 入口、timeline、scheduler 和 stream poll 调用；expired item 和 turn 状态在同一事务收口，不创建 resume attempt。
- 只有所有 item 都是 `resolved` 才生成 resume；`expired/canceled/stale` 不得被当成空 approval/answer。
- approved file preview 执行前后继续检查 hash；目标变化时把 interaction/operation 标为 `stale`，turn 返回明确 `approval_stale`，retry 会重新生成 preview。
- 增加 operation projection 和 reconcile service/API。`write_file/apply_patch` 仅在当前 hash 等于 preview 的 after/before hash 时分别标记 applied/not-applied；Bash unknown 永不自动 reconcile。
- 前端展示 stale/expired/unknown 的明确文案和动作；waiting turn 可直接 cancel。

## Phase 3：history、分页与 durable SSE（P1/P2）

- retry 仅允许 terminal turn 的 session 尾部；旧 turn 后存在任何后续 turn 时返回稳定 conflict。
- session history finalize 增加当前 attempt/尾部保护，不能被旧 retry 覆盖。
- `events_stream` heartbeat 时轮询 durable `list_events(after=cursor)`，按 sequence 去重；保留进程内 queue 作为低延迟优化。
- timeline 用 bounded latest-turn query，事件 cursor 继续分页；前端 session 初始化和切换统一调用 `loadAgentTimeline`，不把第一页当完整 history。

## Phase 4：工具安全、payload/capacity 和 provider 生命周期（P2）

- 默认从 model-visible registry 移除通用 `run_bash`；直接调用也使用固定 argv/路径策略，禁止 eval、子解释器、强制清理变体和 workspace 外路径。文档明确这不是 shell sandbox。
- deferred item 的 args/preview/pending batch 在持久化前按 serialized byte budget 校验；超限返回 `payload_too_large`，不截断可执行参数。
- 为缺少长度约束的 story tool args 补齐字段限制和 nested payload budget。
- default model factory 关闭每次 run 创建的 async client；settings snapshot 与当前 provider/base/model/secret source 不一致时返回明确 config-changed，不拿 live key 静默拼接旧配置。

## Phase 5：回归、文档与发布门禁

至少执行：

```bash
.venv/bin/python -m pytest -q tests/test_agent_release_hardening.py
.venv/bin/python -m pytest -q tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_contracts.py
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

如果存在 `frontend/src-tauri`，再执行 `cargo fmt --check`；不存在则记录“无目标”。真实 provider canary 只有在作者提供有效凭据并明确授权外部请求后执行；否则准确记录环境阻塞，不能用 fake/test 结果替代。

## 完成条件

只有当所有新增 RED 测试转 GREEN、旧回归不退化、Python/前端/浏览器/Compose/diff 门禁通过，并且上述 P1/P2 项都有代码或明确安全拒绝路径时，才能把本计划标为完成。真实 canary 若仍无授权，计划结论必须写成“确定性门禁通过，真实 provider canary 环境阻塞”，不能写成完整发布认证。

## 实施结果（2026-09-15）

- Phase 0–4 已按 RED → GREEN 完成；新增 `tests/test_agent_release_hardening.py` **16 项**，发布阻断项均有回归覆盖。
- 最新 Python 全量：`PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` → **191 passed**，仅 1 个既有 Starlette deprecation warning。
- 最新前端：typecheck 通过、unit **3 passed**、build 通过；browser gate **38 passed**。
- 最新静态门禁：`py_compile`、`docker compose config --quiet`、`git diff --check` 全部通过；`frontend/src-tauri` 不存在，因此 `cargo fmt --check` 无执行目标。
- 真实 provider canary 未执行：当前没有有效凭据和作者对外部请求的明确授权；没有用 fake/test/provider unavailable 结果替代 canary。
