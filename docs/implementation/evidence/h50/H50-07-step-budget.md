# H50-07/11：Step 派发的预算门（预留→执行→结算）

实现：`backend/agent_runtime/step_budget.py`（`run_with_reservation`）。用例：
`tests/test_h50_step_budget.py` **2 passed**（真实控制库 + 真实 claim + 两个 owner 策略）。

| 合同 | 观测 |
| --- | --- |
| 预留失败不执行 | `reserve_checked` 先验策略齐备；缺策略直接抛，`execute` 一次都没跑 |
| 成功才计用量 | 执行返回后 `settle(actual=1)`，root owner 的 `model_requests` 用量前进 |
| 失败释放预留 | 执行抛错 → `settle(release=True)`，不留 `reserved` 状态的挂账，异常原样上抛 |

## 尚未做

- 用量取真实派发计数（现在由调用方给 `actual`，H50-08 的 meter 可接在这里）；
- 整笔拒绝时给作者的 `budget_refused` 事件投影（runner 侧已有 `budget_refused`，控制面未接）；
- 重规划/重试不刷新额度（AC47/48）。
