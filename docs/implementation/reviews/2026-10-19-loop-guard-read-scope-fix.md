# 2026-10-19：不同实体的空关系列表被误判为循环

## 现场与根因

作者在「第五章需补关系与实体」任务看到 `agent_loop_circuit_open`。只读读取当前服务的该会话 Timeline，确认失败回合为 `agent_turn_212547580eb9438188b8302a036ccadf`，单次 attempt，339 条事件完整返回。任务运行 82,516 ms，11 次模型请求、25 次工具调用，最终由宿主的 `no_progress_state` 停止；此次错误不是 Provider EOF，也不是上一轮前端分段渲染导致。

最后一批为四个不同 entity_id 的 `list_story_relationships(limit=30)`。sequence 335 返回一条关系，336 返回空列表；337 对另一个实体（矿上管事）的调用被折为停止文案；338 的并行同批读取仍返回一条关系。336 的结果包含 project_id、scope、withheld 等元数据，即使 relationships 为空，`_empty_tool_result` 仍把整个对象视为非空。保护器只哈希结果，不区分工具和查询目标，因此第二个相同的空关系对象触发“相同非空状态”。此前 sequence 139 还有另一个实体的同形空关系结果。

两个不同实体都没有关系，是两条有效核查事实，不能据此断言模型在重复读取同一状态。读取其他对象、不同搜索词或内容相同的不同 artifact 窗口也有同类风险。

## 修复与范围

`backend/agent_tools.py#ToolLoopGuard` 的读取状态指纹改为「工具名 + 完整参数指纹 + 结果」。网关在 `backend/agent_tools.py#AgentToolRegistry._invoke_definition` 显式传入当前调用自己的参数；并行结果不能借用共享的最后一次 before_call，否则四个并行调用仍可能串成同一目标。仅直接使用 guard 的顺序调用保留 before_call 签名回退。

不删除或提高保护阈值。相同工具及相同参数的连续调用、同目标重复状态、A/B 两个相同查询反复振荡、连续空结果/错误和总请求上限继续保留。完整参数包括读取窗口，不把不同 offset/page 的相同内容自动当成同一观察。

没有修改 Harness wheel、模型请求、工具声明、权限、故事资料或数据库 schema，也未重试原回合。现场 25 次调用为读取及能力请求，本轮不替作者补写实体或关系。

同一现场另有四个 `payload_too_large` 工具返回（能力请求、实体目录、关系目录、图谱）。模型随后改用更小范围读取；它们不是本次 no_progress_state 的直接触发点。本轮没有把结果超限链路或单条停止信号被包装为 tool_finished/succeeded 的展示语义标成已修复。

## 验证

新增五项先 RED：不同实体相同空关系的顺序/并行网关调用、不同工具相同状态、不同窗口相同内容、已安装 Harness 两实体读取后正常收尾。修改前全部五项失败，8 项旧测试通过。两条既有正例明确了观察对象：重复非空状态使用同一调用并隔离更严格的参数重复阈值；振荡使用同一 A/B 查询而不是每次读取新 index。修复后新反例通过，正例仍能停止真实循环。

聚焦：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_loop_guard.py tests/test_agent_proposal_read_limits.py` → **26 passed**，vaultguard clean。相关五文件首次运行还发现 `test_harness_emits_plan_before_model_events` 的既有事件顺序断言失败；独立子进程在内存加载修改前 agent_tools 源码后，该 node 同样失败，生产文件未被来回改写。

相关回归：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_loop_guard.py tests/test_agent_planning.py tests/test_agent_proposal_read_limits.py tests/test_backend_bootstrap.py` → **1338 passed / 1 skipped / 1 failed**（167.30 s），vaultguard clean。唯一失败为上段独立证明的既有 planning 事件顺序断言，不记全绿。`py_compile`、`git diff --check` 和本报告符号锚点 **2/2** 通过。没有执行无关前端、整库 Python、mutation battery 或真实 Provider 门。

确认所有项目的持久 turn、attempt、child 状态中没有 queued/running/waiting_user 后，将 8765 服务从 PID 17327 重新加载为 PID 61408，日志 `/tmp/yanxu-server-20261019-195049.log`。根页面 HTTP 200/title=Yanxu，配置 API HTTP 200，8765 唯一监听正常。修复已加载；原失败回合不自动重试。

日志：`/tmp/yanxu-loop-scope-red.log`、`/tmp/yanxu-loop-scope-focused.log`、`/tmp/yanxu-loop-scope-baseline.log`、`/tmp/yanxu-loop-scope-regression.log`。修改前两个文件保存在 `.git/codex-backups/loop-scope-20261019/`，既有工作区修改保留。未调用真实 Provider，未提交或推送。
