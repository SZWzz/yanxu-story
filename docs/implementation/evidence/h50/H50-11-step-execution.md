# H50-11（真实执行第一片）：manifest → 核心引擎 → run 快照 → 验收 → 下一步

实现：`backend/agent_runtime/step_execution.py`（`prompt_from_manifest` / `execute_step`）。
用例：`tests/test_h50_step_execution.py` **1 passed**（真实控制库 + 真实 claim + 脚本化模型）。

链路：`claim → assemble(manifest) → execute_step → complete_task → AcceptanceCoordinator → 下一步 ready`

| 合同 | 观测 |
| --- | --- |
| 提示词来自 manifest（不是另拼一份） | `prompt_from_manifest(manifest)` 含被组装的正文，且模型第一次请求就看到它 |
| 只写发生过的事实 | run 快照：`status=completed`、`stop_reason`、`message_count`、`final_text_digest/chars`、`run_version=1` |
| 模型是注入的 | `stream_fn` 由调用方给（测试是脚本流）；模块不选 provider、不读凭据 |
| 执行后验收可前进 | 验收 accepted 后 `read_ready_steps` 出现 `outline` |

## 实测细节

- `run_agent_loop` 返回的消息包含 user 提示 + assistant 收尾（`message_count >= 2`，不是 1）；
- `backend.agent_core.*` 已是 `yanxu_harness.core.*` 的模块别名（包里同一模块对象），所以
  `from backend.agent_core.agent_loop import run_agent_loop` 在 0.5.0a1 上仍可用；
- run 快照必须自报 `run_id/namespace/session_id/status`（否则验收端 `run_not_completed`，见 H50-11 控制链证据）。

## 尚未做（这条链之外）

- 真实 provider 接线、超时/取消传播与"未知结果"的显式记录（当前异常直接上抛给调用方）；
- 工具集与沙箱：本片 `tools=[]`，真实步骤要接 registry + 权限；
- 预算 reservation 与派发计量的同事务关系（H50-07/08 剩余）；
- 作者产物（accepted output 的存储与展示）与 UI（H50-13）；
- 重规划路径（H50-12 其余）。
