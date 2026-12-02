# H50-13（后端投影）：计划预算与验收的只读 DTO

实现：`backend/agent_budget_projection.py`；路由 `GET /api/projects/{p}/agent/plans/{id}/budget`
与 `.../acceptances`（挂在 H50-10 的计划路由下，继承 `require_auth`）。用例：
`tests/test_h50_plan_http.py::test_budget_and_acceptances_project_only_real_control_facts`。

| 合同 | 观测 |
| --- | --- |
| 预算按 `BudgetOwnerKind.PLAN` 读唯一 typed 账 | 返回 `owner={kind:plan,namespace,owner_id}` + 四个单位 `tokens/model_requests/dispatches/cost_micros` |
| 没有账本条目 = 0/空，不编造 | 新建计划的 `open_reservations == []`，单位行仍完整 |
| 验收读 `read_plan_acceptances` | 无记录时 `{"acceptances": []}` |
| 只读 | 投影不 reserve/settle/建表，关闭即 `control.close()` |

实测细节：控制库这两个读法是**异步**的（`async def read_typed_budget_usage/read_plan_acceptances`），
同步调用会得到 `TypeError: 'coroutine' object is not iterable` —— 投影函数因此也是 async，
路由里 `await`。

## 尚未做

- 前端组件与 Timeline 里的事件/预算/验收卡片（H50-13 的 UI 半边）；
- 证据内容本体（`EvidenceSnapshot` 摘要/引用）投影；
- 计划 DAG 视图与"审阅候选"的交互（现在后端已能给出候选/步骤/预算/验收）。

## 步骤级投影（第二片）

实现：`backend/agent_plan_projection.py::plan_steps_projection`；路由
`GET /api/projects/{p}/agent/plans/{id}/steps`。用例：
`test_step_projection_reports_control_state`（`tests/test_h50_plan_http.py` 7 passed 之一）。

| 状态 | 判定来源（全部是控制事实） |
| --- | --- |
| `accepted` / `rejected` / `inconclusive` | 最近一条 `read_plan_acceptances` |
| `claimed` | 存在执行绑定 `read_plan_bindings` |
| `ready` | `read_ready_steps` 候选 |
| `pending` | 以上都没有 |

观测：批准新计划后 `gather` 为 `ready`、`outline` 为 `pending` 且 `depends_on == ["gather"]`。
