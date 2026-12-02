# 2026-10-19：工具声明控制帧被外发为空 system 消息

## 现场

作者在同一会话发送「继续吧」后再次报告失败。本次回合为 `agent_turn_18e5e587a0d04e16b13fc2ddd43d957f`，第 1 次 attempt 因作者问题挂起并已解决，第 2 次继续运行后为 `provider_bad_request`，最后持久事件 sequence 461。完整错误包含 `system message must have content`，参数位置 `messages.8.content`，HTTP 400；这是另一条协议适配缺陷，旧的循环保护失败仍作为上一个回合保留。

只读读取失败 attempt 的已保存历史，剔除末尾代表请求失败的 assistant 错误消息后，共 25 条输入消息。索引 8 是正文长度为 0、无 sections、包含 22 条 tools_added 的 SystemMessage；初始声明 7 个工具，折叠后为 29 个。空正文在中立 transcript 中合法：该帧只更新工具状态。旧适配器将每条 SystemMessage 都映射到 provider 的 messages，导致该控制帧外发为 `{"role":"system","content":""}`。上游明确拒绝的字段与本地离线重建位置一致。

未把其他请求此前是否容忍该控制帧作为协议保证，也没有在修复后追加付费请求证明上游已恢复。

## 修复

- `backend/agent_runtime/provider.py#_to_wire_messages` 在 Chat Completions 的发送边界排除渲染正文为空或纯空白的 system 帧；实际发送和预算检查 `backend/agent_runtime/provider.py#build_wire_payload` 共用同一投影。
- Responses 路径同样不生成空 system input_text；Anthropic 已跳过空串，补齐纯空白情况。
- 工具增删仍从完整原始 transcript 折叠，不能先删除控制帧再推导工具集。真实的非空系统约束原样保留；带工具调用的空 assistant 正文、空工具结果也原样保留。
- 原始历史、检查点、工具名、权限、模型循环和 Harness 制品不变，无需改旧数据库或重写历史。既有失败回合经恢复后由修正的边界投影，不通过填充虚构指令来满足上游。

## 本地证据与验证

[离线对照](2026-10-19-empty-system-offline-comparison.json)仅记录形状与布尔校验，无正文、工具参数、密钥或请求头。使用真实已保存历史，当前源码与修改前源码在独立进程内构建 payload：25→24 条 wire 消息，空 system 索引 `[8]`→`[]`，工具始终 29 个，唯一变化为排除空 system 消息；预算 payload 与实际适配器 payload 一致；历史和生产文件均未在对照过程中改写。未连接真实模型服务。

新增 14 项用例先实测 **12 failed / 2 passed**，覆盖工具添加/撤销、空串/纯空白/空文本块、三种协议、只带工具声明的首条 system、保留真实约束和空工具结果、历史恢复以及真实本地 HTTP socket 的发送形状。修复后的聚焦命令：

`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_provider_system_messages.py tests/agent_runtime/test_provider_openai_compat.py tests/agent_runtime/test_provider_tool_names.py tests/agent_runtime/test_request_budget.py`

结果 **110 passed**（39.10 s），vaultguard clean。本地 HTTP 使用明确的测试响应，不代替真实 Provider 质量验收。

完整相关回归命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_loop_guard.py tests/test_agent_planning.py tests/test_agent_proposal_read_limits.py tests/test_backend_bootstrap.py` → **1352 passed / 1 skipped / 1 failed**（173.35 s），vaultguard clean。唯一失败为前一轮已经用修改前模块独立复现的 `test_harness_emits_plan_before_model_events` 事件顺序断言，与上一轮相同；不记全绿。`py_compile`、`git diff --check` 及报告符号锚点 **2/2** 通过。

确认持久 turn、attempt、child 表无排队、执行中或待审批任务后，8765 从 PID 61408 重新加载为 PID 64408，日志 `/tmp/yanxu-server-20261019-200237.log`。根页面 HTTP 200/title=Yanxu、配置 API HTTP 200，端口唯一监听。原会话仍为 sequence 461，两个失败回合的 attempt_count 仍为 1/2，未自动重放。

日志 `/tmp/yanxu-empty-system-red.log`、`/tmp/yanxu-empty-system-focused.log`、`/tmp/yanxu-empty-system-regression.log`。修改前 Provider 文件保存在 `.git/codex-backups/empty-system-20261019/`。已有 UI、循环保护、审批恢复及其他工作区改动保留；本轮未改前端或故事资料，未自动重试作者任务，未调用真实 Provider，未提交推送。
