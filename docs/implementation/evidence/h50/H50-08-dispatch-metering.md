# H50-08 typed 派发计量（第一、二片）

实现：`backend/agent_runtime/dispatch_metering.py`、`backend/agent_runtime/shared_budget.py`，
以及 `backend/agent_runtime/runner.py` 里的 `dispatch_meter` / `_MeteredStream` 两个接点。
用例：`tests/test_h50_shared_budget.py`（9 passed，含 3 个 meter 用例）、
`tests/test_h50_dispatch_metering.py`（1 passed，真实 `harness.run()`）。

## 接进真实入口的那一处

```text
CoreHarness.run
  → _budgeted_stream_fn          取消 / dispatch_guard / 期限 / 上下文预算闸门之后
      → meter.reserve(dispatch_identity="<model_request_id>:1", request_instance=<model_request_id>)
         拒绝 → request_budget/dispatch_refused(dispatch_attempted=False) + _DispatchRefusedStream（零 Provider 调用）
      → self.stream_fn(...)      真正发请求
      → _MeteredStream           终态消息到达 → settle(actual=1)；
                                 迭代器/结果抛错 → unknown("dispatch outcome unknown: ...")，继续占额
```

`dispatch_meter` 默认 `None`：未启用时行为与之前逐字节一致（`tests/agent_runtime/test_core_runner.py`
147 passed + H50 30 门一起 157 passed）。

## 实测

| 合同 | node | 观测 |
| --- | --- | --- |
| 额度 1：第一跑派发并结算 | `test_the_second_real_dispatch_is_refused_at_the_budget_without_calling_the_provider` | Provider 1 次；`status=completed`；`usage.actual=1 / reserved=0` |
| 第二跑在 Provider 之前被拒 | 同上 | Provider 仍 1 次；`status=failed`、`detail.code="budget_refused"`；事件 `dispatch_refused` 且 `dispatch_attempted=False` |
| 被拒那一跑不改 usage | 同上 | `after_second == after_first` |
| 同一 identity 重放不再授权 | `test_a_dispatch_meter_reserves_once_and_never_authorizes_a_replay` | 第二次 `reserve` 返回 `None`，`reserved` 仍 1 |
| 请求已发出但不可证 → unknown 继续占额 | `test_a_dispatch_meter_keeps_an_unknown_dispatch_charged` | `unknown=1`、`actual=0` |
| 未派发才释放 | `test_a_dispatch_meter_releases_when_no_request_was_sent` | reserved/actual/unknown 全 0 |

顺带修掉 `reserve_checked` 的一个真实形状错误：`reservation.coverage` 的元素是
`BudgetScopeCoverage`（`.owner`），不是二元组 —— 按元组解包会在**预留已经发生之后**抛
`TypeError`（等于静默漏账）。

## 仍未做（H50-08 剩余 / 后续）

- 上下文溢出 **retry** 的第二次真实派发（需要新的稳定 identity）与 cache/receipt replay 零重计；
- 摘要、`ModelDecisionRouter`、工具入口（`dispatch`）的计量；
- tokens/cost 的可信硬上界（当前只有整数 `model_requests`）；
- 工具 handler 阶段事实（`handler_entered`）与预留/settle 期间进程退出的恢复（H50-12）。
