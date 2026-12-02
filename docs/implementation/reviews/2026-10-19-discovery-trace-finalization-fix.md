# 2026-10-19：正常生成报告后被工具发现统计落盘异常改成失败

## 现场

作者在「第五章关系与实体补充检查」看到报告已输出，但回合下方出现 `agent_failed`。回合 `agent_turn_96942cf056324764a931290d7b6361d1` 的最后 Provider 诊断为 HTTP 200、finish_reason=stop、DONE、terminal，末次正文 2035 字符；随后 sequence 791 是 run_failed。全轮 21 次请求、36 次工具调用、199061 ms，文字保留在失败事件的 partial_text 中，attempt 的 result_history 为空。

服务日志的实际堆栈为 CoreHarness.run → _sync_exposure_runtime_state → _persist_exposure_manifest → ToolExposureManifest.to_record → _normalize_routing_trace，抛出 `ValueError: invalid tool exposure field: routing_trace.semantic_decision.candidate_budget.discovery.calls`。这不是 EOF、HTTP 400、输出长度或作者未审批导致的失败。

持久清单外层已有 discovery_calls=4、expansion_count=3；内层 routing_trace.discovery 仍为初始的 0/0。收尾同步时要把实际 4/3 写入 trace，但 trace 仍保留已过时的最大 3 次发现、2 次扩展校验，导致合法观察计数无法保存。外层清单一直允许 0–1000；现行发现流程使用部署资格、声明容量、重复拒绝及根请求预算控制，统计上限不是执行配额。

原始核查回合只执行读取和能力请求，没有实体或关系正典写入。随后「需要」是另一回合，检查现场时已取消；本轮不代作者重放或执行资料写入，也不把历史失败直接改成成功。

## 修复

在 `backend/agent_runtime/tool_exposure.py#_normalize_routing_trace` 与 `backend/agent_runtime/tool_exposure.py#ToolExposureManifest` 的读回校验之间共用 MAX_DISCOVERY_COUNTER=1000，统一内外层存储范围。不截断、丢弃或伪造统计；负数、bool、字符串、浮点与超过上界的值仍被拒绝。schema 版本、清单/trace 字节上限、工具声明、执行契约、权限和真正的执行预算均未改变。

[现场清单的离线对照](2026-10-19-discovery-trace-offline-comparison.json)只保存计数与校验结论：旧模块同步 4/3 重现同一 ValueError；新模块成功序列化并读回，工具集、声明指纹和执行契约指纹不变。对照在独立进程内完成，未重写生产源码或真实数据库，未连接模型服务。

## 验证

新增 14 项先 RED：4 failed / 10 passed。覆盖 4/3 与 1000/1000 的无损读回、两个计数的非法值双向拒绝、完整服务中四次能力发现后的正常结束和真实 Provider 错误分类。服务样本使用明确注入式模型和临时 vault；发现调用数与真正扩展批次分别断言，不假定一次申请必然增加一次声明扩展。

最终聚焦：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_tool_exposure.py tests/agent_runtime/test_core_service_flow.py -k 'discovery_trace or four_discovery_calls'` → **14 passed / 63 deselected**，vaultguard clean。成功场景同时验证报告正文、唯一 assistant_message_completed/run_finished 和持久消息历史；错误场景保留 provider_timeout，不被统计异常盖成 agent_failed。

完整相关回归命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_loop_guard.py tests/test_agent_planning.py tests/test_agent_proposal_read_limits.py tests/test_backend_bootstrap.py`，实际 **1365 passed / 1 skipped / 2 failed**（171.82 s），vaultguard clean。其中 planning 事件顺序断言是此前已独立证明的基线；另一项是长跑收集时的新增测试旧版本，从公开 turn DTO 读取只存在于私有行的 current_attempt_id，实际成功状态/正文/终态事件已通过，失败在测试的历史读取断言。已改从 journal.get_turn 读取该字段，独立聚焦最终 **14 passed**，确认消息历史保存成功。这个量具修改发生在长跑收集之后，故长跑报错定位到的新源码行号与旧函数不一致；不将该次整套命令改记为全绿，也未为此反复改写生产代码。

`py_compile`、`git diff --check` 与报告符号锚点 **2/2** 通过。未运行无关前端、整库 Python 或真实 Provider canary。

确认持久 turn、attempt、child 表无排队、执行中或待审批任务后，将 8765 从 PID 64408 重新加载为 PID 72722，日志 `/tmp/yanxu-server-20261019-204957.log`。首页 HTTP 200/title=Yanxu、配置 API HTTP 200，端口唯一监听。修复已加载；旧失败标记保留，未触发模型重跑或重写任务账本。

本机日志：`/tmp/yanxu-discovery-trace-red.log`、`/tmp/yanxu-discovery-trace-focused-final.log`、`/tmp/yanxu-discovery-trace-regression.log`。修改前三个文件存于 `.git/codex-backups/discovery-trace-20261019/`。原有工作区修改保留；未修改前端或 Harness 发行物，未新增真实 Provider 请求，未改旧任务状态或故事资料，未提交推送。
