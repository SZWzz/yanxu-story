# 子任务 Provider 工具名修复（2026-10-19）

## 问题与变更

已授权的两次真实上游对照确认：同一 55 工具请求中，artifact.read 返回 HTTP 400，单独改成 artifact_read 后 HTTP 200。证据保留在同目录 `2026-10-19-child-provider-name-comparison.json`。这次修复没有新增真实 Provider 请求。

修复位于宿主 Provider 适配边界，不修改内部工具注册名、Harness wheel 或权限/预算执行逻辑：

- `backend/agent_runtime/provider.py#_wire_tool_name`：合法且非保留前缀的原名保持不变；点号、非 ASCII、超长名称和保留别名前缀统一转换为稳定的短 ASCII 名。保留命名空间，避免 artifact.read 与实际存在的 artifact_read 或其他原名相撞。
- `backend/agent_runtime/provider.py#_tool_name_map`：为每个请求建立独立的反向映射，覆盖当前声明和历史调用；检测碰撞后在发送前拒绝。映射不依赖工具顺序、当前子集或共享适配器状态。
- Chat Completions、Responses、Anthropic Messages 的声明与 assistant 历史调用均使用相同的外发转换；预算计算也使用该 wire 形状。SSE 完整工具名在交给 core 前还原；分片名称在拼接后还原，工具结果的 call ID 保持不变。
- 持久消息、工具执行网关与授权仍使用 artifact.read；恢复不需要改写历史。
- `frontend/src/features/agent/ChildRuns.tsx#childRunErrorLabel` 补齐请求拒绝、连接失败、超时和响应失败的安全文案，不展示原始 Provider 消息。
- 子任务用量显示为“已用 N 次请求”；不再将失败后释放成零的 budget_reserved 误当总额度。没有改变任何预算账本字段或额度。

## 验证

先运行新回归：Provider 7 项预期失败（外发点号名称），UI 1 项预期失败 / 原有 9 项通过。再实施修复。

新增 `tests/agent_runtime/test_provider_tool_names.py` 共 9 项：

- 三协议外发名称合法、不同原名不混淆、声明和历史调用一致、保存/恢复后映射稳定。
- 三协议流式工具调用还原为内部名称；Chat Completions 还覆盖名称分片。
- 真本地 HTTP + core 两轮工具执行：恰好执行 artifact.read，不误执行 artifact_read；下一请求的调用名与声明一致，结果 call ID 关联，持久历史不含 wire 别名。
- 碰撞发送前拒绝，零 HTTP 请求。
- 真本地 HTTP + ReadonlyChildRunner + 持久账本：独立子 run/attempt 执行工具后收尾，两次请求只记两次；终态重复 execute 只读回结果、不再请求。

已完成：

| 检查 | 结果 |
| --- | --- |
| 新 Provider 回归 + vaultguard | 9 passed，真实 vault 未触碰 |
| 完整 tests/agent_runtime + vaultguard | 1216 passed / 1 skipped，141.63 秒，真实 vault 未触碰 |
| ChildRuns / agentStream / useAgentStream | 47 passed |
| 前端 typecheck / build | 通过，dist 已重建 |
| 子任务浏览器 gate（临时 vault、本地脚本服务） | 2 passed |
| 宿主合同 / bootstrap / Harness pin / 真实进程预算探针 | 52 passed，4 项已有失败 |
| py_compile / git diff --check | 通过 |

宿主合同的四项失败均通过 import hook 在独立测试进程中加载修复前 provider.py 逐项复测，四项同样失败，未改写生产树。分别是：

- test_agent_submit_carries_one_shot_reasoning_to_provider_and_idempotency：旧幂等错误文案预期。
- test_agent_http_forwards_one_shot_reasoning_effort：旧同步 turn 预期与异步 submission 行为不符。
- test_agent_http_rejects_a_context_preview_after_a_fact_revision：同属旧 HTTP 同步预期。
- test_opencode_go_requests_carry_a_stable_session_header_and_client_identity：旧 StoryIDE 品牌预期，当前为 Yanxu。

日志位于 `/tmp/yanxu-wire-*.log`，包括 red、green、integration、runtime、ui-regression、typecheck、build、browser、host-regression 和 baseline-contracts。完整 agent_runtime 已通过，结果见上表。

## 边界

未重试或改写作者的两个失败任务，未新增模型费用。两次真实对照只证明本次 HTTP 400 的原因；修复后的工具执行/恢复证明来自本地真实 HTTP 回归，不能写成新增真实 Provider 端到端验收。当前改动生效需要后端重新加载及浏览器加载重建后的 bundle；旧失败记录继续如实保留。
