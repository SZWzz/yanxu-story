# H50-11（AC41/42）：验收的两个守卫面

用例：`tests/test_h50_acceptance_guards.py` **2 passed**（复用真实 claim/run/Task 控制链）。

| 场景 | 观测 |
| --- | --- |
| verifier 超过 `timeout_seconds`（注册 0.02s、实际睡 0.2s） | 结果为 `INCONCLUSIVE`，原因码 `verifier_timeout`（或 `evidence_missing`），**不会**被当成 accepted |
| 证据的 `binding_id` 与当前绑定不符 | `PlanRefused("evidence_identity_mismatch")`，验收直接拒绝而不是记账 |

这两条对应"unknown/超时是 inconclusive""证据身份不符拒绝"两个合同；verifier 本身是普通协程
（模块里没有模型/子进程入口），"verifier 只读、不发模型/shell"由代码形状保证，不由用例兜底。

## 尚未做

- 注册表上限（`VerifierRegistry` 的条目上限/输入大小上限）端到端；
- "AI 审校作为受预算执行"（需要把审校步骤也放进 `execute_ready_steps` 的预算链）。
