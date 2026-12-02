# H50-09（第三片）：Step context manifest 在派发前组装

实现：复用包内 `StepContextAssembler`（`yanxu_harness.context.step_assembler`），宿主侧提供
plan reader（真实 `AgentControlStore` 的 `SqliteControlStore`，它同时实现
`read_plan`/`read_plan_bindings`/`read_plan_acceptances`）与 source adapter
（`StoryStepMaterialResolver`）。用例：`tests/test_h50_step_context_manifest.py` **3 passed**。

前置：H50-11 第一片的 `claim_ready_step` 先建绑定——没有绑定就没有可组装的步骤。

| 合同 | 观测 |
| --- | --- |
| manifest 携带该绑定与我们的宿主资料 | `manifest.binding_id == claim.binding.binding_id`，`materials` 里有 `chapter:ch-1`，`decisions` 无 dropped |
| 必需源缺失 → 整步拒绝 | `StepContextRefused`，**实测码是 `material_source_failed`**（resolver 抛出的拒绝会被 assembler 包装） |
| 必需源在组装期被改动 → 整步拒绝 | `required_material_changed_during_assembly`（`resolve` 后偷偷改章节正文的 `_ChangingResolver` 触发 recheck 失败） |

## 实测纠正

**manifest 摘要不是时间不变的**：同一输入重复组装，`manifest.digest` 不同（含发布时间戳），
但 `materials` 的 `(source_id, source_digest)` 完全一致。所以"重复组装得到同一 digest"是错的假设；
要证明确定性就比材料摘要，不比 manifest 摘要。

## 尚未做

- manifest **落库**与"manifest 即实际送达"（请求字节与 manifest 材料的对应）；
- `StepMaterialDecision` 的 dropped 原因在 UI 的投影（H50-13）；
- 预算 reservation 与 manifest 的同事务关系（H50-07 剩余片）；
- 章节以外的源（人物/设定/artifact）与 ACL。

## 落库（派发前可复核）

实现：`backend/agent_runtime/step_manifest_log.py`（`StepManifestLog`、`assemble_and_publish`）。
表在**项目自己的 `agent.sqlite3`** 里（`step_context_manifests`，主键 manifest 摘要），不另建库。

| 合同 | node |
| --- | --- |
| 同一 manifest 重复发布只一行（幂等） | `test_publishing_a_manifest_is_idempotent_and_readable_by_binding` |
| 按 binding 可读回材料清单 | 同上（`material_count`/`materials[].source_id`） |
| 无摘要的 manifest 拒绝 | `test_a_manifest_without_a_digest_is_refused` |
| **组装被拒绝时库里一条都没有** | `test_a_refused_assembly_publishes_nothing`（拒绝 → `read()` 为空；成功 → 一行） |

用例总计 **6 passed**。

## manifest 即实送 + 请求前提交（第四片）

产品代码里的顺序不再由测试手工拼：`backend/agent_runtime/step_execution.py::run_step_with_manifest`
= `assemble → manifest_log.publish → execute_step`。

`tests/test_h50_step_execution.py` 两条：

| 合同 | 观测 |
| --- | --- |
| 请求前已落库 | 在**第一次** Provider 调用内部探针读 `step_context_manifests`，`read(binding) > 0` 为真 |
| manifest 即实送 | 模型收到的第一条 user 消息 `== prompt_from_manifest(manifest)`（逐字节相等，不是"包含"） |
| 提交失败零 Provider | 摘要非法的 manifest → `publish` 抛 `ValueError`，`stream` 一次都没被调用，`step_context_manifests` 仍为 0 行 |

用例总计 **2 passed**（原 1 条扩写 + 1 条新增）。
