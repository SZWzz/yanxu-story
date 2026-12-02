# Provider 流 EOF 检查（2026-10-19）

## 结论与边界

实际失败发生于父任务的审批续跑 attempt，不是新子运行、不是 HTTP 400、不是 usage_limit_exceeded。本地重现未发现正常 LF/CRLF Chat Completions 流被误判结束；现场为思考流返回过程中收到 EOF，没有解析到正文、finish_reason 或正常结束消息。不能由此唯一确定是谁关闭流：Command Code 中继、模型上游或中间连接仍缺分层证据。初轮只读检查后，按作者“继续诊断”补齐宿主适配器的脱敏诊断；未修改故事资料，未新增真实模型请求，未重放章节创建。

## 现场记录（只读 SQLite mode=ro）

- 项目 default；turn=agent_turn_314cafa223b84de794b461fbd3e389ea。
- attempt=agent_attempt_e3aef1d8ac6d44448607e88c800a6f72，trigger=approval_resume，status=failed，code=provider_failed。
- 配置：provider=command-code；model=deepseek/deepseek-v4.1-flash；API=openai-chat-completions；端点 api.commandcode.ai/provider/v1；timeout=60 秒，reasoning_effort=high。未读取或导出凭据。
- 整个 attempt 从 UTC 05:06:50.810 至 05:07:37.609，约 46.8 秒。
- 前一请求成功调用 read_blueprint，工具结果 is_error=false。
- 失败请求的本地 model_request_id=7fb5c47c293a41c8b38745b4f95f361e，UTC 05:06:58.646 派发。该 ID 由宿主产生，**不是上游 trace ID**。
- 第一段思考 UTC 05:07:02.775，最后一段 UTC 05:07:37.434；250 条思考事件，共 8680 字符。最后事件后约 175 ms 记失败。
- 最终中立 assistant 消息仅有 thinking；无 text / toolCall；raw_stop_reason=null；失败请求 usage 未知。不能将其计为零消耗。
- 同 turn 之前的 manage_chapter 操作已经 applied，结果 kind=chapter_create、status=committed。全轮显示失败不能被当作“前面的操作都没发生”。本次未创建新 attempt，不执行 retry/approval。

这不是无数据等待满 60 秒的 timeout 路径；在关闭前仍有数据。当前也没有上下文超限、作者取消或 Provider 拒绝请求的证据。约 39 秒的失败请求时长本身不足以认定中继有 40 秒限制，更不能据此直接调大 timeout。

## 适配器对照

当前 backend/agent_runtime/provider.py#OpenAICompatStreamFn._pump_sse 在 HTTP 200 + text/event-stream 后逐行读取；响应返回 EOF 时显式失败。Chat Completions 的正常路径经 [DONE] 收尾。已有部分思考/正文保留，错误不伪装成功。

新增只读诊断量具 `2026-10-19-provider-eof-probes.py`，全部只访问临时本地 HTTP fixture：

| 响应模式 | stop_reason | raw_stop_reason | 正文 | 与现场的关系 |
| --- | --- | --- | --- | --- |
| 正常 LF：思考、正文、finish、DONE | stop | stop | 保留 | 正常识别 |
| 正常 CRLF：同上 | stop | stop | 保留 | 正常识别 |
| 只有思考后 EOF | error | null | 无 | 与现场已保存形状一致 |
| 正文和 finish 已解析，仅缺 DONE | error | stop | 保留 | 与现场不同 |
| DONE 缺少事件末尾空行 | error | stop | 保留 | 与现场不同 |
| 思考后最后正文/finish 帧缺末尾空行 | error | null | 无 | 也可能产生现场形状，原始尾帧未保存，不能排除 |
| 正文后 EOF、无 finish | error | null | 保留 | 与现场不同 |

末尾未完成事件不应因 TCP 结束自动当作完整事件；参见 [WHATWG SSE 事件解释](https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation)。因此本次没有通过“EOF 一律算成功”或强行 flush 残帧来掩盖异常。

本地用例说明可排查的形状，不代替真实上游复验，不能据一致形状反推出唯一网络故障位置。

## 验证

```sh
PYTHONPATH=tests:. .venv/bin/python docs/implementation/reviews/2026-10-19-provider-eof-probes.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/reviews/2026-10-19-provider-eof-probes.py tests/agent_runtime/test_provider_openai_compat.py -k 'eof_patterns or stream_without_done or connection_closed_mid_stream or json_object_split'
```

七个本地 HTTP 对照全部符合预期；pytest 4 passed / 69 deselected；vaultguard clean。机器可读结果见 `2026-10-19-provider-eof-patterns.json`。没有修改模型循环、Provider 配置、超时策略或失败终态。

## 历史证据缺口

现场版本的 reader 没有持久保存上游请求 ID、HTTP 传输摘要、已解析帧数/最后帧类型/finish 原因、待解析尾帧长度及最后接收时刻；本地终端未给本 chat 附加历史日志。既有记录不足以追溯是谁结束这次流。

旧请求没有这些记录，无法在本地补回。若要找这次历史的上游根因，需要中继侧请求日志；不能拿本地 request ID 冒充其 trace ID。恢复应从已提交操作和持久 checkpoint 继续，明确不重做 chapter_create；不能为了收集日志自动重放整个任务。

## 继续诊断：已实施的最小取证增强

新增 backend/agent_runtime/stream_diagnostics.py#StreamDiagnostics，单次流独立实例、线程锁、有界固定字段，不复制原始流内容。backend/agent_runtime/provider.py#OpenAICompatStreamFn._read_in_thread 记录 HTTP 状态、归一化 content-type，以及 x-request-id / request-id / x-trace-id / cf-ray 四类可选 ID（最多 128 个受限 ASCII 字符；拒绝凭据形状和实际密钥回显）。不保存完整响应头、Cookie、鉴权、请求/响应正文、思考原文或残帧内容。

在 SSE 读取与派发处增加字节数、事件数、最后事件类别、finish_reason、DONE 标记和未完成事件字符数。记录首/末次 read 返回及关闭的单调耗时；first_byte_ms / last_byte_ms 是逐行读取返回时的观测值，**不是网络抓包时间**；sse_bytes_received 不包括 HTTP 头和 chunked 编码。尾缓冲仅记录长度，不记录内容或摘要。close_reason 区分 terminal / eof / timeout / transport_error / http_error / protocol_error / provider_error / cancelled / reader_ended；这些描述宿主观察，不能直接判定网络哪一层有错。

backend/agent_runtime/runner.py#CoreHarness._budgeted_stream_fn 在每次 result 收尾时发送一次 provider_stream_diagnostics，绑定原 model_request_id 与 request_ordinal；根预算包装器显式透传该安全元数据，沿现有事件链持久化。backend/agent_contracts.py#public_event 再经字段白名单投影，未来添加私有字段也不能自动外发。本地预算拒绝未建立传输时不伪造 HTTP 诊断。不改请求体/请求头/模型循环、费用账本、超时值、失败终态或重试策略。

新增 tests/agent_runtime/test_provider_stream_diagnostics.py#test_host_persists_diagnostics_for_each_exact_request_before_failed_terminal 等回归：9 项先 RED；补充协议分类后 1 failed / 12 passed，再修正协议分类。最终 13 passed，vaultguard clean。覆盖正常流、思考 EOF、finish 后缺 DONE、未闭合末帧、HTTP 503、损坏 JSON、超时、请求 ID 脱敏、父任务两次请求逐次持久化与失败前排序，以及公共 DTO 的字段白名单。

常驻服务 PID 45835 没有 --reload，本轮未重启；新诊断须下次后端重新加载后生效。未触发真实模型请求、未重试失败任务，历史失败记录继续保留。上游层级根因仍待新现场的 request ID 或中继日志。

作者随后明确要求重启项目：旧 PID 45835 停止监听后等待后台退出，最终以 SIGINT 完成关闭；新 PID 2884 使用相同 venv / backend.main:app / 127.0.0.1:8765 启动，已加载本轮代码。首页 HTTP 200、title=Yanxu，/api/config HTTP 200，监听进程唯一。启动日志 /tmp/yanxu-server-20261019-132847.log。未手动重试失败任务或发送模型验证请求。

继续诊断的验证命令与结果：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_provider_stream_diagnostics.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_contracts.py tests/test_agent_diagnostics.py tests/test_backend_bootstrap.py
.venv/bin/python -m py_compile backend/agent_runtime/stream_diagnostics.py backend/agent_runtime/provider.py backend/agent_runtime/runner.py backend/agent_contracts.py backend/agent_service.py
.venv/bin/python scripts/docs_anchor_check.py docs/implementation/reviews/2026-10-19-provider-eof-investigation.md
git diff --check
```

- 新增聚焦 13 passed；当前工作区完整运行时 1269 passed / 1 skipped，162.46 秒；两者 vaultguard clean。
- 宿主合同/诊断/bootstrap 55 passed / 4 failed，vaultguard clean。四个 node 与[工具名修复报告](2026-10-19-child-provider-tool-name-fix.md)已独立对照的基线相同：幂等错误文案、两项异步 submission 与旧同步预期、旧品牌 StoryIDE 预期；本轮不宣称宿主全绿。
- py_compile / git diff --check 通过；本报告文档锚点 6/6 OK。
- 日志：/tmp/yanxu-eof-diagnostics-{red,protocol-red,green,runtime,host}.log。未运行 mutation battery 或真实 Provider canary。
