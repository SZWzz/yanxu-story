# H50-02 取消 / stop hook / 既有恢复兼容（M1 结论）

## 上游合同变化

0.5.0a1 修复了"派发前取消"与 stop hook 边界：**运行在第一次模型请求之前就被取消时，一次派发都不发**，
也不合成工具结果；此前（0.3.0a1）仍会发一次模型请求，于是旧用例能索引到一条
`Operation aborted` 工具结果。方案 §2.7 已点名这条差异，要求"改成真实入口计数及显式取消终态验证，
保留已经声明后的逐调用结果"，**不允许**恢复取消后的模型调用。

## RED（换包后按当前源码跑）

```sh
.venv/bin/python -m pytest -q tests/agent_core
# 187 passed, 1 failed
# FAILED tests/agent_core/test_tool_execution.py::test_cancellation_before_any_hook_yields_an_aborted_result
#   IndexError（工具结果列表为空）
```

## 变更一：core 层两个落点拆开写

`tests/agent_core/test_tool_execution.py`：

- `test_cancellation_before_any_hook_yields_an_aborted_result` 改为**声明后/执行前**取消：
  在 `tool_execution_start` 事件里取消，断言"1 次模型请求、0 次执行、按源顺序仍有
  `Operation aborted` 结果"（与上游 0.5.0a1 同形）。
- 新增 `test_a_run_cancelled_before_it_starts_dispatches_nothing_and_ends_cancelled`：
  启动前已取消 → `stream.calls == []`、0 次工具执行、**没有**工具结果、
  `tool_execution_start/end` 均为 0，终态取结构化结果
  `outcome.status is RunStatus.CANCELLED` / `stop is LoopStop.ABORTED` / `turns_used == 0`。

```sh
.venv/bin/python -m pytest -q tests/agent_core
# 189 passed
```

## RED → 修：宿主把"没跑的取消"报成了 completed

写 `tests/agent_runtime/test_h50_cancellation_boundaries.py` 时发现一个**真实的宿主缺陷**
（不是上游回归）：宿主 `CoreHarness.run` 用的是列表入口 `run_agent_loop`，再靠
"最后一条 assistant 消息的 `stop_reason=ABORTED`"判断取消。0.5.0a1 在启动前就退出时**没有任何消息**，
于是 `_finish` 落到"模型没吐正文"那一格，返回 `status="completed"`、`output=None`，
时间线上也没有 `run_canceled` 终态事件 —— 一次取消被报成完成。

观测（修改前）：

```text
calls 0
status completed detail {}
types ['execution_plan', 'run_usage']
```

修法（最小、只动宿主，不碰发行物）：

- `backend/agent_runtime/runner.py` 改用结构化入口 `run_agent_loop_result`；
  `status is RunStatus.SUSPENDED` 时抛 `LoopSuspended`，**与列表入口完全同一契约**，其余路径字节不变。
- `_finish(..., loop_result=...)`：`terminal is None` 且 `loop_result.status is CANCELLED` 时
  返回 `canceled` + 显式 `run_canceled` 事件（`message` 取取消理由）——这条事件是前端终态的依据。
- `backend/agent_core/__init__.py` 的 shim 把 `outcome` 加入别名表（`LoopSuspended`/`RunStatus`
  与 `yanxu_harness.core.outcome` 同一个模块对象），`tests/test_agent_core_boundaries.py` 的
  shim 身份表同步。

修改后同一探针：

```text
calls 0
status canceled detail {'code': 'canceled', 'message': '作者停止'}
types ['execution_plan', 'run_canceled']
```

## GREEN（真实宿主边界）

```sh
.venv/bin/python -m pytest -q -p no:cacheprovider tests/agent_runtime/test_h50_cancellation_boundaries.py
# 3 passed
```

| node | 断言的生产事实 |
| --- | --- |
| `test_a_turn_cancelled_before_dispatch_sends_no_request_and_ends_canceled` | 零模型请求、零工具事件、无工具结果、`status=canceled`、`detail.message == 作者停止`、有 `run_canceled` |
| `test_the_dispatch_gate_refuses_when_a_cancel_lands_before_the_request` | 直接打 `_budgeted_stream_fn` 闸门：不调用 provider、留 `request_budget/canceled_before_dispatch`（`dispatch_attempted=False`）、回 `stop_reason=ABORTED` 的流 |
| `test_a_fresh_turn_after_a_cancelled_one_dispatches_normally` | 取消过的上下文再起一跑正常派发（1 次请求）并 `completed` —— 取消不毒化后续回合 |

关联回归（既有 node，覆盖"已声明后取消/在途取消/stop hook/无幽灵行"）：

```sh
.venv/bin/python -m pytest -q tests/agent_runtime/test_core_service_flow.py          # 53 passed
.venv/bin/python -m pytest -q tests/agent_core/test_tool_execution.py               # 23 passed
.venv/bin/python -m pytest -q tests/agent_runtime/test_core_runner.py               # 含 author stop / ABORTED→canceled
```

`test_core_service_flow.py::test_an_author_stop_on_a_core_turn_lands_as_canceled_once` 与
`test_slow_story_retrieval_keeps_the_lease_and_allows_cancellation` 继续通过：作者停止仍是
`canceled` 一份终态、时间线只有一条 `run_canceled`、没有第二张审批卡。

## M1 结论

- 制品/依赖/守卫/树外离线安装/HA00/HA01 全部对 0.5.0a1 通过（H50-01 证据）。
- 换包后只有一处合同差异需要宿主适配（启动前取消的终态），已修并有真实入口计数断言。
- `tests/agent_runtime` + `tests/mcp_host` 全量：**1443 passed / 1 skipped / 1 failed**，唯一失败
  `test_core_service_flow.py::test_slow_story_retrieval_keeps_the_lease_and_allows_cancellation[True]`
  在 1443 个用例连跑、机器满载时偶发（`failed: assistant output is empty`）；单用例 **2 passed**、
  整文件 **53 passed**。归因：该用例用 `release.wait(timeout=1.5)` 掐时间窗，满载时超时后走到
  "空输出"分支；不是取消语义回归，也没有新增派发。**未**改断言凑绿；H50-14 重跑全量时再核一次。
- **M1 = 兼容升级完成（已知差异已适配）**；这不代表 M2（Plan/预算/Step context/UI）已接通。

## 未覆盖

- 预算是 H50-07/08 才接的"预留等待/完成后取消"窗口；本阶段没有该窗口可测，留给 H50-08/12。
- stop hook 与取消的竞态由既有 `tests/agent_core/test_agent_loop.py::test_should_stop_after_turn_stops_right_after_turn_end`
  覆盖到"正常结束"一侧；跨进程竞态留给 H50-12 的子进程用例。
