# 子任务 HTTP 400 只读诊断（2026-10-18）

状态（2026-10-19 复核）：作者已明确授权最多两次真实请求。两次上游对照已完成，确认 artifact.read 的点号触发 HTTP 400；仅改名 artifact_read 即 HTTP 200。未修改产品代码、凭据、真实项目数据或原失败记录。下文离线诊断保留原取证口径，上游结果以末节为准。

## 实际失败证据

以 SQLite `mode=ro` 读取当前项目 default 的两条子运行及对应 attempt：

| 子运行 | 保存的错误 | 第一次请求 | 工具执行 | 请求记账 / 原申请 |
| --- | --- | --- | --- | --- |
| child_14bbb8acdb9c4d928140340c468d6910 | provider_bad_request | HTTP 400 / invalid_request_error | 无 | 1 / 1 |
| child_63d52ec760034c938df211feb2e26f90 | provider_bad_request | HTTP 400 / invalid_request_error | 无 | 1 / 1 |

两条 assistant 消息均为空 content、stop_reason=error，token usage 未知；这里的请求记账不能当成服务商实际扣费证明。不能据此要求作者增加预算重试。

## 已定位的协议错误

从各自保存的 system/user 历史通过当前生产 OpenAICompatStreamFn.build_payload 离线重建请求，两个请求均携带 55 个工具，唯一违反函数名字符规则的是 `tools[2].function.name = artifact.read`。只把这一字段改为 `artifact_read` 后，函数名规则检查不再报错。

DeepSeek 官方 Chat Completions 文档的 tools.function.name 仅允许字母、数字、下划线和连字符（上限 128），不允许点号：
https://api-docs.deepseek.com/api/create-chat-completion/

代码路径：

- backend/agent_child_runner.py#ReadonlyChildRunner._run_child：默认 routing_mode=off，声明孩子持久工具集（实际为 55 个）。
- backend/agent_runtime/provider.py#OpenAICompatStreamFn.build_payload：function.name 原样取 declaration.name，没有协议别名映射。
- backend/agent_runtime/artifact_read_tool.py#ARTIFACT_READ_TOOL_NAME：内部名称沿用 artifact.read。
- backend/agent_service.py#AgentService._core_stream_fn：父子使用同一个适配器和请求头构造。

父任务当次成功请求所声明的工具不含 artifact.read。这个差异与孩子首次请求即被拒绝一致，但上游只给通用 invalid_request_error，没有指明字段，因此离线结果不能冒充上游因果对照成功。

## 另外两个已确认的问题

- frontend/src/features/agent/ChildRuns.tsx#childRunErrorLabel 缺 provider_bad_request 文案，已有错误被显示成“原因未记录”。
- ChildRunItem 将 budget_reserved 当总额度；失败释放预留后该字段为 0，导致显示“1 / 0”。原始 budget_requested 为 1。修复应展示实际授予/申请语义，不能改变预算账本来迎合 UI。

## 复现

```sh
PYTHONPATH=. .venv/bin/python docs/implementation/reviews/2026-10-18-child-provider-400-probe.py
```

结果：两个请求的 original_invalid_names 都只含 tools[2].function.name；renamed_invalid_names 均为空；remote_calls=0。此脚本依赖作者现有数据库，不作为干净检出回归门，也不把私有历史输出到文件。

## 上游确认与修复边界

已向作者请求最多两次上游对照：使用同一模型、端点、认证、输出上限和诊断输入，工具声明仅在 artifact.read / artifact_read 上不同，不执行工具。不回放故事内容。授权前不发送。

若确认应在 Provider 边界做可逆、无碰撞的内部工具名 ↔ wire 工具名映射，同时覆盖声明、assistant tool_calls、回放历史和返回的 tool name；保留内部 artifact.read 契约与执行网关，不能只改一个声明字符串或静默删除工具。先补本地 HTTP wire 回归，再验证父子路径与恢复。


## 2026-10-19 已授权的真实上游对照：原因确认

作者答复：“允许，最多 2 次对照请求”。实际恰好发送两次，无自动重试，不执行工具。

保留两个失败孩子中的第二个的完整 55 个工具声明，通过生产适配器构造 payload；两次统一替换为相同的诊断 system/user 输入，将 max_tokens 限为 16。模型、端点、认证、全部请求头、stream=true、其余工具声明与参数完全相同；两者唯一差异是 tools[2].function.name。

| 函数名 | HTTP | 结果 | 耗时 |
| --- | --- | --- | --- |
| artifact.read | 400 | invalid_request_error，形状与原失败相同 | 9.950 秒 |
| artifact_read | 200 | text/event-stream；finish_reason=stop；收到 [DONE] | 3.605 秒 |

成功请求服务商报告 prompt_tokens=9000、completion_tokens=2；失败请求没有返回 token usage，不能补写为零。没有发送故事正文或会话原始任务文字，没有创建/重试产品子运行，没有改变真实任务账本。

证据：`2026-10-19-child-provider-name-comparison.json`。保留 payload SHA256、HTTP 状态、错误摘要、结束状态与 usage，不保存凭据、headers 值、完整 payload 或原始私有历史。

结论：该单变量对照确认，当前 55 工具子任务请求中的 artifact.read 命名会触发上游拒绝；同一请求头在合法命名条件下正常返回。先前“预算太小”的猜测不成立。失败原因提示缺映射与 1/0 预算显示仍是另两项未修缺陷。

修复尚未实施。应在宿主 Provider 适配边界做可逆且检查碰撞的工具名映射，覆盖声明、返回工具调用、历史回放及工具结果关联，保持内部 artifact.read 与权限/执行身份不变。不能只把声明改名而忘记反向还原，也不应靠删工具或增加预算掩盖错误。应补父任务与子任务的本地 HTTP 契约回归；本次成功对照证明请求接收与模型应答，并未证明真实子工具执行、结论汇总、恢复链路已修复。


## 2026-10-19 修复状态更新

宿主 Provider 名称映射和子任务错误/用量显示已修复，未改写本文件中的历史取证。修复结果与验证范围见 [子任务 Provider 工具名修复](2026-10-19-child-provider-tool-name-fix.md)。完整运行时回归 1216 passed / 1 skipped，前端相关 47 passed，浏览器 2 passed，未新增真实模型请求。
