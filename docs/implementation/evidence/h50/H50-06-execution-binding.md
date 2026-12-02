# H50-06（第一片）执行绑定 resolver 与派发门

实现：`backend/agent_runtime/execution_binding.py`；用例：`tests/test_h50_execution_binding.py`（5 passed）。

## 交付

- `live_deployment_facts(registry, context)`：按**当前**上下文现算可见工具名、授权模式、
  宿主策略指纹（复用 `policy_for_context`/`policy_fingerprint`）与工作区身份；
- `describe_deployment(...)`：摊成包的 `ExecutionDeploymentDescriptor`（决定性）；
- `HostExecutionBindingResolver.resolve(request)`：只读解析；批准 envelope 里的 profile/workspace
  **版本**与现算实际不符 → `ExecutionBindingRefused("reference_drift")`；
- `HostExecutionBindingGuard.check_sync(binding)` → `""` 或 `代码: 人话`；
  `check(...)` 满足包的 `ExecutionBindingGuard` 协议，`ExecutionBindingDispatch` 可直接用；
- `make_dispatch_guard(binding, ...)`：接宿主**已有**的 `CoreHarness(dispatch_guard=...)`
  （模型派发前 + retry 前都会调）。

## 实测（真实 CoreHarness 入口，零 Provider 调用）

| 事实 | node | 观测 |
| --- | --- | --- |
| 部署未变 → 放行 | `test_a_stable_deployment_resolves_and_allows_dispatch` | `check_sync` 返回 `""`，包的 `check_model_dispatch()` 通过 |
| 撤权 → 零派发 | `test_revocation_blocks_the_real_dispatch_with_zero_provider_calls` | `stream` 未被调用；`outcome.status="failed"`，`detail.code="authorization_revoked"`；事件 `request_budget/dispatch_refused` 且 `dispatch_attempted=False` |
| 工具可见性漂移 → 零派发 | `test_tool_visibility_drift_blocks_the_real_dispatch` | 同上，码为 `deployment_drift` |
| envelope 版本漂移 → resolver 拒绝 | `test_the_resolver_refuses_an_envelope_whose_reference_version_drifted` | `reason_code="reference_drift"` |
| 协议包装结论一致 | `test_the_package_dispatch_wrapper_reaches_the_same_verdict` | `ExecutionBindingDispatch.check_tool_dispatch()` 抛 `authorization_revoked` |

## 实测到的生命周期约束

`ExtensionDeployment` 归**打开它的 event loop** 所有：跨 `asyncio.run` 关闭会抛
`ExtensionOwnerMismatch`。用例因此把「装配 → 检查 → 关闭」放进同一个 loop。H50-05 的
owned/borrowed 资源清理必须遵守同一条规则（这也是"共享 MCP manager 不被某个会话关闭"
在实现上的落点）。

## 尚未做

- `ResolvedExecutionBinding` 与 execution Task 的**同事务**持久绑定
  （`claim_plan_step_with_execution_binding`）与其回滚用例；
- 工具派发前的同一条 guard（当前宿主的工具授权/网关另有检查，但还没接这条 deployment 漂移判据）；
- 撤权后"旧 receipt 仍可读取/结算、不重放 handler"的跨进程用例；
- 同部署跨进程合法恢复（AC24）。
