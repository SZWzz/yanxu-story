# StoryIDE Agent 后续能力闭环：六阶段实施计划

日期：2026-09-14  
状态：已完成（2026-09-14）  
范围：当前唯一的 PydanticAI Agent v2、AgentToolRegistry、SSE 会话接口和右侧 Agent 面板。

## 目标

把现有 Agent 从“能够调用模型并把事件显示出来”的基础实现，收口成一个可恢复、可审阅、可取消、可验证的本地 Agent。编辑器仍是主工作区，Agent 不直接修改正文或正典；所有有副作用的操作都要先展示意图并等待作者确认。

本轮不恢复旧 Agent runtime、旧 intent 路由、第二套前端运行时或独立后端。

## 六阶段

### Stage 1：合同、失败基线和验收夹具（已完成）

- 固定 turn、tool、approval、question、SSE replay、错误和取消的公开合同。
- 为工具错误、子进程取消、服务恢复、文件 patch、审批预览和浏览器重试先写失败测试。
- 建立本轮 progress 记录和可重复的 fake provider 验收入口。

完成标准：所有新增能力先有 RED 测试，测试不依赖真实模型服务。

### Stage 2：Harness 运行边界和模型错误（已完成）

- 给 PydanticAI harness 设置请求、工具调用、token 和重试上限。
- 正确投影 tool success、tool failure、tool retry、provider timeout、usage limit 和 unknown outcome。
- 持久化安全的运行指标：请求数、工具调用数、输入/输出 token（provider 提供时）、耗时。
- provider 配置缺失、连接失败和模型返回无效时必须给出可恢复错误，不生成伪答案。

完成标准：模型或工具失败不会显示为成功，运行上限触发后 turn 进入明确失败状态。

### Stage 3：Workspace 工具安全和可取消执行（已完成）

- 将 workspace 根目录作为服务端派生依赖，不接受模型或浏览器任意指定的主机路径。
- `run_bash` 使用进程组、超时和取消清理，返回 bounded stdout/stderr、退出码和终止原因。
- 文件写入使用临时文件 + 原子替换，并返回前后 hash；新增 `apply_patch` 需要 expected hash。
- 所有写入、命令和 patch 继续走 deferred approval，审批信息包含路径、命令、cwd、风险和变更摘要。

完成标准：路径不能逃逸 workspace；取消和超时不留下子进程；过期文件不会被静默覆盖。

### Stage 4：Durable queue、重启恢复和重试（已完成）

- 为 queued/running/waiting 状态增加 lease/attempt 恢复事实。
- 服务启动时把没有终态的运行标记为 outcome_unknown，并允许作者重试。
- 清理 turn token/task，避免长期内存增长。
- 新增 retry endpoint，重试只复用原 prompt/context，不重复创建相同 request 的隐式副作用。

完成标准：刷新、断线、服务重启后 timeline 可恢复；失败 turn 能够明确重试或恢复到输入框。

### Stage 5：StoryIDE 作者控制和上下文（已完成）

- 保持 StoryIDE 能力全部来自 registry，不增加 HTTP 到领域函数的直连。
- 为 proposal 增加稳定 operation id、来源 revision 和 reviewable preview。
- 提供 bounded context、来源标识、会话摘要/历史裁剪和 workspace 状态。
- typed story proposal 仍只创建待审阅项，应用和提交由作者动作完成。

完成标准：Agent 不会因为上下文过长或历史缺失而失控；作者可以判断每项变更的来源和影响。

### Stage 6：Agent UI、可访问性和全量验收（已完成）

- 工具活动显示名称、参数摘要、结果摘要和失败原因，原始 provider payload/思考内容不出现在 UI。
- 审批卡显示命令/文件 diff/风险，提供批准、拒绝、取消、重试和恢复输入。
- SSE 使用 cursor 重连并展示离线/未知状态；会话支持切换和新建。
- 补齐浏览器审批、提问、失败、重试、取消、断线恢复和窄屏测试。
- 运行 Python、frontend、browser、build、compose、diff gates，并启动本地服务做 live smoke。

完成标准：空会话没有模板消息；普通回答是正常 assistant 消息；工作过程可折叠；任何失败都可解释且不伪造成功。

## 本轮收口顺序

1. 先完成 Stage 1–2，避免继续扩大“错误但看似成功”的运行状态。
2. 再完成 Stage 3–4，保证工具和任务不会越界、泄漏或在重启后悬挂。
3. 最后完成 Stage 5–6，补齐作者确认和面板体验。

## 暂不纳入

- 真实 provider 凭据和余额由部署环境单独验证，不在测试中伪造通过。
- 多 Agent、云端同步、远程执行、浏览器自动化和 MCP marketplace 不作为本轮完成条件。

## 收口证据（2026-09-14）

| 阶段 | 交付与证据 |
| --- | --- |
| 1 | `tests/test_agent_rebuild.py` 覆盖空会话、项目隔离、幂等、直接路由拒绝、工具失败、取消、重启恢复和重试竞态；所有新增测试先 RED 后 GREEN。 |
| 2 | PydanticAI `run_stream_events`、请求/工具/token 上限、工具失败投影、provider HTTP/连接/无效输出明确错误、运行用量和耗时事件。 |
| 3 | 服务端派生 workspace 根、越界/隐藏路径拦截、原子写入、expected hash、`apply_patch`、Bash 进程组取消/超时/高风险命令拦截。 |
| 4 | SQLite session/turn/event 持久化、FIFO、SSE cursor replay、重启 `outcome_unknown`、显式 retry、旧 attempt 收尾后再重试。 |
| 5 | StoryIDE 工具注册表、项目隔离 bounded context、proposal 的 operation id/source revision、所有副作用仍需作者审批。 |
| 6 | 正常 user/assistant 对话、流式正文、折叠工作过程、审批参数预览、失败重试/恢复输入、历史会话切换、窄屏与完整浏览器回归。 |

最终验证：Python `143 passed`；Agent 浏览器合同 `6 passed`；完整浏览器 `36 passed`；frontend typecheck/Node tests/build、Compose config、compile、`git diff --check` 均通过。
