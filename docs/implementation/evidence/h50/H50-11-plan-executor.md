# H50-11（AC44）：按 ready 顺序推进一个计划

实现：`backend/agent_runtime/plan_executor.py::execute_ready_steps`（**只**做顺序与终止条件）。
用例：`tests/test_h50_plan_executor.py` **1 passed**（真实控制库 + 真实 claim + 脚本化模型）。

## 组装关系

`execute_ready_steps(store, plan_id, run_one)`

`run_one` 在用例里由已有零件拼成：
`claim_ready_step → StepContextAssembler.assemble → run_step_with_manifest（先落库再执行）→
complete_task → AcceptanceCoordinator.accept_step`

## 观测

| 断言 | 结果 |
| --- | --- |
| 两步都执行 | `done == ["gather", "outline"]` |
| 依赖顺序 | `order == ["gather", "outline"]`（`gather` 验收后 `outline` 才 ready） |
| 无剩余 ready | `read_ready_steps` 里没有该计划 |
| 验收落库 | `read_plan_acceptances` 共 **2** 条 |

## 终止条件（代码里写死，不是隐含）

1. 没有 ready 候选；
2. `run_one` 返回 `None`（调用方决定停，例如预算拒绝）；
3. 达到 `max_steps`（默认 8，防跑飞）。

## 实测：accepted 前驱的材料是空的（作者产物缺口）

给 `outline` 传 `predecessor_steps=("gather",)` 后，`manifest.accepted_predecessor_refs == ()`，
且 decisions 里出现 `material_source_failed`。原因在包侧：`accepted_predecessor_refs` 只收
`StepMaterialSource.ACCEPTANCE` + `StepMaterialKind.ACCEPTED_OUTPUT` 的材料，而这种材料需要**被接受结果的产物引用**；
本宿主目前只写 `plan_acceptances` 记录、不产出 artifact，所以没有可引用的 accepted output。

这不是靠改测试能绕过去的缺口，正对应 H50-11 剩余项「作者产物」：验收要带 `output_ref`，装配才可能把它作为前驱材料送进下一步。

## 尚未做

- 产物（accepted output 的存储/展示）仍待 H50-11 剩余 + H50-13；
- 并行/优先级调度、失败重试与退避；
- 真实 provider（本用例是脚本化模型）。

## 追加实测（作者产物缺口更具体了）

给 resolver 增加 `artifact_reader`（接受结果不是章节，要按引用读产物）后重跑：
`outline` 的两条材料决策都是 **KEPT**，但 `manifest.accepted_predecessor_refs` **仍为空**。

包侧判定是：

```python
accepted_predecessor_refs = tuple(
    m.material_id for m in all_candidates
    if m.source is StepMaterialSource.ACCEPTANCE
      and m.kind is StepMaterialKind.ACCEPTED_OUTPUT
      and m.material_id in kept_material_ids
)
```

材料被保留 ≠ 被认定为"已接受的前驱输出"；说明本宿主发出的请求形状（`source_id`/`reference`/`authorization_ref`）
还没对上包期望的 accepted-output 形状。这条要在实现"作者产物（accepted output + output_ref）"时一起解，
现在只记录事实：**KEPT 与 accepted_predecessor_refs 是两个判据**。

## 第三层实测：请求形状对上了，材料仍没出现

读包源码确认：对已接受前驱，assembler 发的请求是

```python
StepMaterialResolutionRequest(
    source=StepMaterialSource.ACCEPTANCE,
    kind=StepMaterialKind.ACCEPTED_OUTPUT,
    source_id="accepted-evidence:" + digest({"step_id": …, "evidence_ref": ref}),
    reference=evidence_ref,
    authorization_ref=acceptance.acceptance_id,
)
```

所以 `source_id` 是合成 id，**产物必须按 `reference` 读**——`StoryStepMaterialResolver` 已按这个改
（`artifact_reader(reference)`）。改完 `accepted_predecessor_refs` 仍为空，说明验收记录里
`evidence_refs` 没有成为 ACCEPTED_OUTPUT 材料（更前端的缺口：接受结果本身要带可引用的 output）。

结论：这条链要在实现"作者产物"时从头对齐（验收→output_ref→ACCEPTED_OUTPUT 材料），现在按事实记录。

## 第四层实测：宿主侧事实全部到位

把验收记录与绑定状态读出来（同一次运行）：

```
acceptances: [('gather', ACCEPTED, ('artifact:step',), 'draft-exists'),
              ('outline', ACCEPTED, ('artifact:step',), 'draft-exists')]
bindings:    {'gather': ('accepted', <accepted_at>), 'outline': ('accepted', <accepted_at>)}
```

也就是说：证据引用存在、criterion 与定义一致、绑定确实是 `accepted` 且有 `accepted_at`。
在这些前置条件都满足的情况下 `accepted_predecessor_refs` 仍为空，说明缺口在包内 AcceptedOutput
材料的选取规则（不是宿主少给了东西）。测试现在钉住这两条宿主侧事实，让下一次排查从"宿主没问题"开始。
