# 章节审校 EOF 排查与上下文读取修复

状态：已完成本地诊断与确认缺陷修复；上游具体关闭原因仍待网关日志。作者要求在启动页调整完成后排查截图中的失败。未重试真实模型或把断流改报成功。

## 对应真实回合

2026-11-08 16:18:33–16:20:34（Asia/Shanghai），default项目、CommandCode、`deepseek/deepseek-v4.1-flash`。安全回合元数据见[证据](../evidence/review-eof-2026-11-08/README.md)。只读查询作者Agent库，未导出正文、推理正文、工具参数或密钥。

- 同一回合共7次模型请求。前6次均HTTP200、SSE，`finish_reason=tool_calls`、`done_seen=true`，正常结束。
- 13次工具调用中，6次read_chapter均成功；get_current_context两次失败，错误均为 `KeyError: 'budget'`。没有正文写入工具调用。
- 第7次请求HTTP200、`text/event-stream`，读取1313帧、303968字节。约76.517秒后EOF，最后事件为thinking，10124字符推理、0字符正文，`finish_reason=null`、`done_seen=false`、待拼事件字符0。最后字节到EOF约66ms。
- 最后请求预算检查fit=true，输入估计45056 token，输出预留16384、安全预留512，声明窗口1000000；没有触发本地超窗或压缩。配置中的60秒是socket读取超时，仍连续有数据到达时不会成为整次请求60秒总时限；此次诊断为EOF而非timeout。
- 最后请求上游 `x-trace-id=700823fba3483630bde60d0275d827d2`，`cf-ray=a57326ed7fa38cb6-FRA`。可用时间与追踪ID对照CommandCode/后端模型日志；现有记录不能区分网关主动关闭、后端提前结束或中间链路关闭。

据此：当前不是前端把完成结果误报失败，也没有认证/额度HTTP错误证据。模型仍处于推理阶段，未产出审校结论。原适配器对缺少结束帧报错符合既有合同，不应以吞掉EOF、拼造答案或无条件重试来替代恢复。

## 确认并修复的本地缺陷

`AgentService._ordinary_context_bundle` 为普通对话创建不带budget的空占位，标记 `retrieval.status=not_requested`、fingerprint为空。`get_current_context` 只要看到Mapping就把它当成已冻结的真实上下文，最终直接读取 `bundle['budget']`，因此实际审校中连续两次失败。

在 `backend/agent_tool_context.py#get_current_context` 中区分该明确的未准备占位：只有模型显式调用上下文读取工具时，才按现有项目/视角/来源预算构建真实上下文。真实已准备快照继续原样复用，保留范围不匹配拒绝与私密资料过滤，不用空dict伪装成功，不提前为普通问候执行上下文检索。

新增反例调用真实普通对话占位生产者，读取公开笔记并检查真实指纹/预算与私密资料不泄漏；RED为1 failed / 6 passed，复现相同KeyError。另加入已冻结快照在来源后续变更后仍保持原文字/指纹的回归。

这项修复移除了本地工具失败，**不证明它导致或解决了最后的上游EOF**。

## 验证

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_context_model_boundary.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_agent_author_workflow_diagnostics.py tests/test_hup_lease_lifecycle.py`：**61 passed**，vaultguard clean。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_provider_openai_compat.py tests/agent_runtime/test_provider_stream_diagnostics.py tests/agent_runtime/test_core_provider_multiround.py tests/test_agent_diagnostics.py tests/test_agent_history_scope.py tests/test_agent_tool_scope.py tests/test_agent_tool_contracts.py tests/test_story_context_connection_scope.py`：**195 passed**，vaultguard clean，1条既有AnyIO弃用提示。包括真实本地HTTP夹具的EOF/非法帧/超时/取消、多轮工具与隐私边界；无真实Provider调用。
- 相关 `git diff --check` 通过。无前端、数据库schema或传输终态语义变更，因此未重跑无关前端构建与桌面安装器。

## Web激活与边界

正常应用更新前确认没有queued/running turn或attempt；使用SQLite在线备份保存Story与Agent库，路径见 `yanxu-context-fix-web-activation.json`。在内存中保留旧进程的完整启动参数/环境，不输出或落盘凭据；正常SIGTERM后以原参数/环境启动唯一8765服务，PID7230→23579，health通过。启动前后Story的projects/chapters/entities/facts/story_commits和Agent的sessions/turns/attempts/events行数一致。

已应用本地工具修复；原失败回合保持原状态，没有重试、生成审校报告或修改模型配置/作者正文。上游EOF根因仍需网关端日志确认；现有安装包未重打。Git index未操作。
