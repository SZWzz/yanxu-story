# 重试被旧工具声明检查点拦截（2026-10-19）

## 结论

作者重启后重试原任务，第四、第五次 attempt 均在本地 checkpoint 校验失败，未到模型派发。与第三次的 Provider EOF 是不同故障。服务日志显示 AgentConflict: checkpoint tool exposure declaration or execution contract changed；页面将它包装为 agent_failed，并附 HTTP 409 与 provider/model 信息，容易被误读为上游模型服务拒绝。

现场只读 SQLite（mode=ro）与本地纯声明比较定位到：唯一变化的工具为 delegate_readonly_analysis。变化只有工具 description、parameters.properties 下 budget / instruction / tools 三个字段的 description；参数名、类型、必填、约束及执行契约没有变化。重启让新进程加载了当前声明，暴露旧任务恢复兼容问题。没有证据表明本次是请求头、网络、额度或新一轮 EOF。

## 证据

- turn：agent_turn_314cafa223b84de794b461fbd3e389ea。
- 原失败 checkpoint：agent_attempt_e3aef1d8ac6d44448607e88c800a6f72；outcome=failed；unexecuted_tool_call_ids 为空。
- 第四次 retry_continue：agent_attempt_e3f6cc2ec0c6472e9bd78403093ed709，UTC 05:34:32.233–05:34:32.323，约 90 ms。
- 第五次 retry_continue：agent_attempt_c9f4e8386468414f9cd26d4ad0fe5791，UTC 05:34:37.888–05:34:37.948，约 61 ms。
- 两次仅进入 run_started / model_started 后 run_failed；没有 context_dispatched、Provider 流诊断、工具执行或模型增量。model_started 是宿主阶段事件，不能当作已发送模型请求。
- backend/agent_runtime/runner.py#CoreHarness.resume 在恢复工具声明与执行契约时拒绝不匹配，堆栈停在此处，未进入调用模型的路径。
- 本地日志：/tmp/yanxu-server-20261019-132847.log。

| 指标 | 保存值 | 当前值 |
| --- | --- | --- |
| 工具数量 | 19 | 19 |
| schema bytes | 18348 | 19645 |
| schema estimated tokens | 4587 | 4912 |
| declarations fingerprint | 078cb809c9e3209cb2b2abe7bbba7946c6e9107fca2ec824c1942047a646af64 | 4794b0084d888812c41d7c176262d75bc98882a79fab97817b0ac8be77d3c597 |
| execution contract fingerprint | 3815b27293a81efa31b69fa0ced6db52f3c7c58ab67c79dc2915da1ccc9a2a7a | 3815b27293a81efa31b69fa0ced6db52f3c7c58ab67c79dc2915da1ccc9a2a7a |

比较使用 checkpoint messages 中的当前工具声明与 build_story_tool_registry 构造出的当前声明，经 backend/agent_runtime/tool_exposure.py#tool_exposure_fingerprints 对应的规范序列化字段计算；没有构造真实 AgentService/StoryStateStore，也未初始化或迁移真实数据库。

同 turn 的 manage_chapter 已 applied，result kind=chapter_create / status=committed（UTC 05:06:50.988）。之后只有 read_blueprint 成功；该 turn 没有 stage_blueprint_proposal 成功事件。章节创建结果必须保留，不能从头重做整个请求。

## 修复边界

本次完成诊断，未修改运行时、旧 checkpoint、任务状态、故事资料或触发真实模型请求。恢复修复应保住旧声明快照，只在确认执行契约和参数结构兼容时处理说明文案漂移；不得直接删除指纹校验或给所有声明变化放行。权限、参数约束、目标版本、已执行操作和未决审批仍须逐项验证。还应将本地恢复冲突显示为具体恢复原因，避免把 AgentConflict 的本地 409 伪装成 Provider HTTP 错误，并避免对确定不能恢复的任务提供无效的重复重试。

修复前安全的业务继续方式是另开一条明确请求：使用已经创建的第五章，仅继续未完成的蓝图工作；这会产生真实模型请求，应由作者正常发起。未代作者执行该业务步骤。
