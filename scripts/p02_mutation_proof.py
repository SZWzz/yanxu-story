"""P02–P04 的变异证明：逐条摘掉守卫/语义，测试必须失败（不是报错）。

每个变异只改一处（只有 T12 例外：上游把 preflight 的取消检查写了两遍，单摘一处是等价变异，
所以那一处是一次概念、两个 hunk），跑对应的目标测试，然后按快照字节还原。
用法：.venv/bin/python scripts/p02_mutation_proof.py [TAG ...] [-v]

三条**不作变异断言**的性质（记在这里，免得被误当成「已杀」）：
* P08 的「掉 lease 的 worker 不许写」：网关执行前的 `lease_is_valid()` 与
  `AgentStore.update_operation` 的 lease CAS 是跨层重复的同一判据，单摘任一处都仍挡得住，
  所以要证明它必须一次改两个文件 —— 超出本脚本「一条一个替换点」的形状。行为用例保留在
  `tests/agent_runtime/test_fault_windows.py`（含「两处都在时账本停在 planned/running」）。
* P06/P10 的「EOF 必须发终态帧」有两层独立防线：`_pump_sse` 读到空字节时发 `provider_failed`，
  消费者侧 `_next_item` 在「线程已死却没有终帧」时兜底 `_fail_eof()`。摘掉任一层另一层仍报 error，
  所以这一格不作单点变异断言（与 K9 同理）；两层分别由 `test_stream_without_done_closes_as_an_error_terminal`
  与 `test_connection_closed_mid_stream_without_a_done_is_an_error_terminal` 钉住。
* P09 的「删项目不给新表留残数据」：`agent_v2_history_envelopes` 同时被外键级联（删会话时）
  和按 `project_id` 的兜底清扫（`_project_scoped_tables`）覆盖，单摘任一层都仍删得干净。
  K9/K11 各自证的是**这两层各在做什么**（级联先带走 ⇒ 清扫那一步数到 0），不是「不留残」。
* P10 移除旧模型循环时**删掉**的五条变异（G1/G3/G7/U1/Y1）：它们的锚点是「第二座网关」「框架
  异常的唯一翻译点」「旧引擎的派单格」「旧 adapter 读不懂中立历史」—— 那些机制随旧循环一起
  不在了，留着行只会让人以为「守卫被摘掉了」。同一语义现在由各自主体守着：一座网关
  （`test_tool_gateway` 的结构守卫 + G8/G2 的新锚点）、终态归 finalize（V1/V2/V3）、
  派单即迁移（Z1/Z8）、读不懂就阻塞（Z4）。
* P10 §8 第 3 条的「厂商私有字段会不会随消息落进公开 DTO」：**这条做不成单点变异**。
  把 `provider.py:214 self.raw_finish = finish` 改成塞整份厂商帧之后，回合照样成功、
  `timeline` 与台账事件里没有那个键，连服务端 sqlite 里都没有 —— 终态字段在 codec/持久化边界
  就被丢掉了，所以它是**观测等价**的改动，不是守卫失效（探测：改前/改后各跑一次成功回合，
  公开面与服务端状态同样不含私有键）。因此 `test_public_dto_leak.py` 的厂商键断言只算多的一道
  静态检查；真正被变异钉住的是 MX20（thinking/工具增量当文字外发）与 MX21（凭据进错文）。
* P09 的「判据不给别的项目用」：store 每一次读都带 `project_id` 谓词，摘掉 `bound_engine` 的
  缺行报错后，下一句 `migration_inputs` 仍以同样理由拒绝 —— 隔离是逐条读保证的，不是单点守卫，
  所以没有「改一处就能破」的变异可写。行为用例留在 `test_engine_selection.py`（含跨项目那条）。
"""
from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
TMP_CACHE = Path(tempfile.mkdtemp(prefix="p02-mutation-pycache-"))

# 核心已迁到独立包：电池必须打**真正上线的源码**。旧路径 `backend/agent_core/*.py` 现在是
# 模块别名（`sys.modules` 指向 `yanxu_harness.core.*`），对着别名打等于什么都没打：
# 备份/恢复改不到实现文件，变异不会死。行号与迁移前逐字节相同（搬迁是逐文件复制）。
HARNESS_CORE = REPO / "packages/agent-harness/src/yanxu_harness/core"
MESSAGES = HARNESS_CORE / "messages.py"
STREAM = HARNESS_CORE / "stream.py"
PYPROJECT = REPO / "pyproject.toml"
EVENTS = HARNESS_CORE / "events.py"
ENVELOPE = REPO / "backend/agent_runtime/envelope.py"
# C1/C2 的目标代码在这里：journal applied ∪ checkpoint executed、以及重放那条 stored result。
RESUME_MESSAGES = REPO / "backend/agent_runtime/resume_messages.py"
QUEUES = HARNESS_CORE / "queues.py"
CANCELLATION = HARNESS_CORE / "cancellation.py"
TYPES = HARNESS_CORE / "types.py"
LOOP = HARNESS_CORE / "agent_loop.py"
TOOL_EXEC = HARNESS_CORE / "tool_execution.py"
AGENT = HARNESS_CORE / "agent.py"
PROVIDER = REPO / "backend/agent_runtime/provider.py"
AGENT_TOOLS = REPO / "backend/agent_tools.py"
AGENT_TOOL_COMMANDS = REPO / "backend/agent_tool_commands.py"
AGENT_TOOL_SCOPE = REPO / "backend/agent_tool_scope.py"
AGENT_TOOL_SCOPE_FILTERS = REPO / "backend/agent_tool_scope_filters.py"
RUNTIME_TOOLS = REPO / "backend/agent_runtime/tools.py"
RUNTIME_EXTENSIONS = REPO / "backend/agent_runtime/extensions.py"
AGENT_STORE = REPO / "backend/agent_store.py"
AGENT_STORE_ATTEMPTS = REPO / "backend/agent_store_attempts.py"
AGENT_STORE_INTERACTIONS = REPO / "backend/agent_store_interactions.py"
AGENT_STORE_SETTLEMENT = REPO / "backend/agent_store_settlement.py"
AGENT_STORE_SCHEMA = REPO / "backend/agent_store_schema.py"  # DDL 拆分后的家
RUNTIME_CHECKPOINT = REPO / "backend/agent_runtime/checkpoint.py"
STORY_BACKUP = REPO / "backend/story_backup.py"
STORY_STATE = REPO / "backend/story_state.py"
STORY_PROJECT_REPO = REPO / "backend/story_project_repository.py"
CONTEXT_PREP = REPO / "backend/context_prep.py"  # K05 那个唯一的打包入口
STORY_RAG = REPO / "backend/story_rag.py"  # 检索通道：摘要窗口与嵌块标记的交界处
# MX139 的落点：本地 dense 臂的 token 守卫在这里（query_dense 的 SQL 绑定参数）。
STORY_RAG_REPO = REPO / "backend/story_rag_index_repository.py"
STORY_JOBS = REPO / "backend/story_jobs.py"  # durable job 的领取/结算那几处 guarded-UPDATE
HISTORY_PANEL = REPO / "frontend/src/features/version/versionShared.ts"  # 历史面那张标签表
PORT_MATRIX = REPO / "docs/implementation/v0.6.0-p01-port-matrix.md"
EVENT_PROJECTION = REPO / "backend/agent_runtime/event_projection.py"
RUNTIME_PROVIDER = REPO / "backend/agent_runtime/provider.py"
CORE_DEMO = REPO / "scripts/p10_core_only_demo.py"
PERF_SPEC = REPO / "frontend/browser-tests/perf-budget.spec.ts"
RUNTIME_PROJECTION = REPO / "backend/agent_runtime/event_projection.py"
RUNTIME_HISTORY = REPO / "backend/agent_runtime/history.py"
RUNTIME_SELECTION = REPO / "backend/agent_runtime/selection.py"
RUNTIME_RUNNER = REPO / "backend/agent_runtime/runner.py"
# 2026-10-17 接入轮新增的运行时文件（运行时门 / C4 读取侧 / HA04 dry-run）
RUNTIME_HARNESS_RUNTIME = REPO / "backend/agent_runtime/harness_runtime.py"
RUNTIME_ARTIFACT_READ = REPO / "backend/agent_runtime/artifact_read_tool.py"
UPGRADE_MODULE = REPO / "backend/upgrade.py"
AGENT_SERVICE = REPO / "backend/agent_service.py"
AGENT_SERVICE_PREPARATION = REPO / "backend/agent_service_preparation.py"
AGENT_SERVICE_PROJECTION = REPO / "backend/agent_service_projection.py"
AGENT_SERVICE_RESUME = REPO / "backend/agent_service_resume.py"
AGENT_SERVICE_SETTLEMENT = REPO / "backend/agent_service_settlement.py"
AGENT_SERVICE_STREAMING = REPO / "backend/agent_service_streaming.py"
AI = REPO / "backend/ai.py"  # provider 配置那把尺子的家
MODEL_SETTINGS = REPO / "backend/model_settings.py"  # provider 配置那把尺子（ai.py 拆分后的家）
PROVIDER_OPENAI = REPO / "backend/provider_openai.py"  # OpenAI 兼容客户端（ai.py 拆分后的家）
CANARY = REPO / "scripts/p10_provider_canary.py"  # provider 配置那把尺子的家
LEGACY_PROOF = REPO / "scripts/p10_legacy_vault_proof.py"  # 旧数据恢复那把跨树差分
ANCHOR_CHECK = REPO / "scripts/docs_anchor_check.py"  # 文档锚点那把尺子
CONTRACT_PROBE = REPO / "scripts/p10_engine_contract_probe.py"  # 公开契约那把跨树差分
P06_PERF = REPO / "scripts/p06_perf_stream_baseline.py"  # 性能基线那把量具
QUALITY = REPO / ".github/workflows/quality.yml"  # CI 那三步门
SELF_BATTERY = REPO / "scripts/p02_mutation_proof.py"  # 电池跑者自己（它也得能被判）

# P10 用的测试文件路径（Z 系列）
FLOW = "tests/agent_runtime/test_core_service_flow.py"
SELE = "tests/agent_runtime/test_engine_selection.py"
RUNNER = "tests/agent_runtime/test_core_runner.py"
PROV = "tests/agent_runtime/test_provider_openai_compat.py"
BOUND = "tests/test_agent_core_boundaries.py"
HARNESS = REPO / "backend/agent_harness.py"

MUTATIONS = [
    (
        "M1 packages 清单退回原样",
        PYPROJECT,
        "packages = [\"backend\", \"backend.agent_core\", \"backend.agent_runtime\", \"backend.auth\", \"backend.bootstrap\", \"backend.http\", \"backend.http.routers\", \"backend.plugin_sandbox\", \"backend.remote\", \"mcp_server\", \"plugins\", \"skills\"]",
        "packages = [\"backend\", \"backend.agent_core\", \"backend.agent_runtime\", \"mcp_server\", \"plugins\", \"skills\"]",
        "tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package",
    ),
    (
        "M2 core 越界引用宿主 store",
        MESSAGES,
        "from .types import (",
        "from backend.agent_store import StoryStateStore  # 故意越界\nfrom .types import (",
        "tests/test_agent_core_boundaries.py::test_core_imports_no_application_storage_or_engine_symbols",
    ),
    (
        "M3 core 用 3.11+ 独占 API",
        MESSAGES,
        "def content_text(",
        "def _task_group_probe():\n    import asyncio\n\n    async def _():\n        async with asyncio.TaskGroup() as group:  # 3.11+\n            pass\n\n    asyncio.run(_())\n\n\ndef content_text(",
        "tests/test_agent_core_boundaries.py::test_core_and_runtime_stay_on_declared_python_floor",
    ),
    (
        "M4 工具折叠顺序改成 add 先于 remove",
        MESSAGES,
        "        for removed in message.tools_removed or []:\n            tools.pop(removed.name, None)\n        for added in message.tools_added or []:\n            tools[added.name] = added",
        "        for added in message.tools_added or []:\n            tools[added.name] = added\n        for removed in message.tools_removed or []:\n            tools.pop(removed.name, None)",
        "tests/agent_core/test_messages.py::test_within_one_message_removal_is_applied_before_addition",
    ),
    (
        "M5 collapse 时把后续 system 消息直接丢掉（不折内容）",
        MESSAGES,
        "    head = get_current_system_message(context.messages)",
        "    head = get_initial_system_message(context.messages)",
        "tests/agent_core/test_messages.py::test_endpoints_without_mid_conversation_system_messages_collapse_them",
    ),
    (
        "M6 溢出检查放回终态判定之前（本会话真出过的缺陷）",
        STREAM,
        "        terminal = bool(self._is_complete(event))\n        if not terminal and self._max_events is not None and len(self._queue) >= self._max_events:",
        "        terminal = bool(self._is_complete(event))\n        if self._max_events is not None and len(self._queue) >= self._max_events:",
        "tests/agent_core/test_stream.py::test_overflow_never_eats_the_terminal_event",
    ),
    (
        "M7 公开投影把 provider 原生事件带出去",
        EVENTS,
        "PRIVATE_FIELDS: dict[str, tuple[str, ...]] = {\"message_update\": (\"assistant_message_event\",)}",
        "PRIVATE_FIELDS: dict[str, tuple[str, ...]] = {}",
        "tests/agent_core/test_events.py::test_message_update_rejects_raw_provider_event_in_public_payload",
    ),
    (
        "M8 未知 role 退回上游的静默过滤",
        MESSAGES,
        "        raise UnknownMessageRole(str(role), index)",
        "        continue",
        "tests/agent_core/test_protocol.py::test_unknown_role_error_names_the_role_and_offers_no_silent_skip",
    ),
    (
        "M9 outcome_unknown 可以被改写成 completed",
        ENVELOPE,
        "    \"outcome_unknown\": _UPGRADABLE_FROM,",
        "    \"outcome_unknown\": frozenset({\"completed\"}),",
        "tests/agent_core/test_host_envelope.py::test_unknown_can_never_be_promoted_to_success",
    ),
    (
        "M10 迁移时丢掉副作用证据（绕过必填检查的后门）",
        ENVELOPE,
        "            side_effect_evidence=self.side_effect_evidence,",
        "            side_effect_evidence={},",
        "tests/agent_core/test_host_envelope.py::test_migration_to_unknown_still_requires_evidence",
    ),
    (
        "M11 one-at-a-time 变成一次全出",
        QUEUES,
        "        if not self._messages:\n            return []\n        return [self._messages.pop(0)]",
        "        drained = self._messages[:]\n        self._messages = []\n        return drained",
        "tests/agent_core/test_cancellation.py::test_one_at_a_time_leaves_the_rest_queued",
    ),
    (
        "M12 已取消的 scope 不再拦止进入",
        CANCELLATION,
        "        if self.cancelled:\n            raise asyncio.CancelledError(f\"run {self.run_id} 已取消：{self._reason}\")\n        yield self",
        "        yield self",
        "tests/agent_core/test_cancellation.py::test_guard_raises_inside_a_cancelled_scope",
    ),
    (
        "M13 codec 把未知的 usage 伪造成 0",
        TYPES,
        "            \"usage\": usage_to_json(message.usage),\n            \"stop_reason\":",
        "            \"usage\": {**usage_to_json(message.usage), \"input\": 0, \"totalTokens\": 0},\n            \"stop_reason\":",
        "tests/agent_core/test_protocol.py::test_round_trip_keeps_unknown_usage_as_none_not_zero",
    ),
    (
        "L1 长度截断不再拦截工具执行",
        LOOP,
        "                if message.stop_reason is StopReason.LENGTH:",
        "                if False:",
        "tests/agent_core/test_agent_loop.py::test_length_truncation_fails_every_tool_call_instead_of_running_them",
    ),
    (
        "L2 error/aborted 不再立即收尾",
        LOOP,
        "            if message.stop_reason in (StopReason.ERROR, StopReason.ABORTED):",
        "            if False:",
        "tests/agent_core/test_agent_loop.py::test_error_or_aborted_ends_the_run_without_executing_tools",
    ),
    (
        "L3 批次终止判定从「每个都 terminate」放宽成「有一个」",
        TOOL_EXEC,
        "    return len(finalized) > 0 and all(f.result.get(\"terminate\") is True for f in finalized)",
        "    return len(finalized) > 0 and any(f.result.get(\"terminate\") is True for f in finalized)",
        "tests/agent_core/test_agent_loop.py::test_terminate_only_when_every_finalized_result_sets_it",
    ),
    (
        "L4 并行批次结果消息改成完成顺序",
        TOOL_EXEC,
        "    messages: list[ToolResultMessage] = []\n    for outcome in ordered:\n        message = _result_message(outcome)",
        "    messages: list[ToolResultMessage] = []\n    for outcome in sorted(ordered, key=lambda f: 0 if \"快\" in str(f.result) else 1):\n        message = _result_message(outcome)",
        "tests/agent_core/test_agent_loop.py::test_parallel_batch_emits_end_in_completion_order_but_results_in_source_order",
    ),
    (
        "L5 忽略批次内的 sequential 工具（永远按配置走）",
        TOOL_EXEC,
        "    batch_is_sequential = getattr(config, \"tool_execution\", \"parallel\") == \"sequential\" or any(\n        by_name.get(call.name) is not None and by_name[call.name].execution_mode == \"sequential\" for call in calls\n    )",
        "    batch_is_sequential = getattr(config, \"tool_execution\", \"parallel\") == \"sequential\"",
        "tests/agent_core/test_agent_loop.py::test_any_sequential_tool_makes_the_whole_batch_sequential",
    ),
    (
        "L6 continue 不再拒绝 assistant 尾部",
        LOOP,
        "    if getattr(context.messages[-1], \"role\", None) == \"assistant\":\n        raise ValueError(\"Cannot continue from message role: assistant\")",
        "    pass",
        "tests/agent_core/test_agent_loop.py::test_continue_refuses_empty_transcript_and_assistant_tail",
    ),
    (
        "L7 落定之后仍接受迟到的 partial update",
        TOOL_EXEC,
        "        if not accepting[\"open\"]:\n            return",
        "        if False:\n            return",
        "tests/agent_core/test_agent_loop.py::test_late_tool_updates_are_dropped",
    ),
    (
        "L8 transform_context 的结果回写持久 transcript",
        LOOP,
        "        if config.persist_transformed_context:",
        "        if True:  # 无视开关：投影结果直接写回持久 transcript",
        "tests/agent_core/test_agent_loop.py::test_transform_context_on_a_continue_run_does_not_rewrite_the_shared_transcript",
    ),
    (
        "L9 去掉轮数上限（登记差异被删）",
        LOOP,
        '            if config.max_turns is not None and turns >= config.max_turns:\n                # The completed Nth request may settle its current tool batch, but\n                # queued steering/follow-ups belong to a request that cannot run.',
        '            if False:  # L9：登记差异（第 N 轮结算但不发新请求）被删',
        "tests/agent_core/test_agent_loop.py::test_max_turns_does_not_drain_messages_after_the_last_request",
    ),
    (
        "T1 参数准备入口被跳过",
        TOOL_EXEC,
        "            raw_args = await _maybe(tool.prepare_arguments(raw_args))",
        "            raw_args = raw_args",
        "tests/agent_core/test_tool_execution.py::test_prepare_arguments_runs_before_validation_and_feeds_the_tool",
    ),
    (
        "T2 校验器归一化后的参数没有传给后续环节",
        TOOL_EXEC,
        "        args = validator(tool, raw_args) if validator is not None else raw_args",
        "        args = raw_args if validator is None else ((validator(tool, raw_args), raw_args)[1])",
        "tests/agent_core/test_tool_execution.py::test_before_hook_receives_validated_args_and_context",
    ),
    (
        "T3 参数被拒绝后仍然执行工具",
        TOOL_EXEC,
        "    except Exception as exc:  # 参数不合法/宿主拒绝：转成错误结果，不掀翻整批\n        return None, error_result(_error_text(exc))",
        "    except Exception as exc:  # 变异：把拒绝当成放行\n        return _Prepared(tool=tool, tool_call=tool_call, args=tool_call.arguments), None",
        "tests/agent_core/test_tool_execution.py::test_rejected_arguments_never_reach_execute",
    ),
    (
        "T4 执行异常用类型名顶掉消息，模型看不到宿主说了什么",
        TOOL_EXEC,
        "    return str(exc) or exc.__class__.__name__",
        "    return exc.__class__.__name__",
        "tests/agent_core/test_tool_execution.py::test_tool_raising_becomes_an_error_result_with_the_message_only",
    ),
    (
        "T4b 空消息没有兜底，错误结果是空串",
        TOOL_EXEC,
        "    return str(exc) or exc.__class__.__name__",
        "    return str(exc)",
        "tests/agent_core/test_tool_execution.py::test_a_failing_tool_with_an_empty_message_still_names_its_type",
    ),
    (
        "T5 before 的 terminate 没有传进结果",
        TOOL_EXEC,
        "                if before.get(\"terminate\") is True:\n                    result[\"terminate\"] = True",
        "                if False:\n                    result[\"terminate\"] = True",
        "tests/agent_core/test_tool_execution.py::test_before_hook_terminate_flag_propagates_into_the_batch",
    ),
    (
        "T6 before 的 block 被忽略",
        TOOL_EXEC,
        "            if before and before.get(\"block\"):",
        "            if False:",
        "tests/agent_core/test_agent_loop.py::test_before_tool_call_block_produces_an_error_result_without_executing",
    ),
    (
        "T7 after 抛错后仍保留原结果",
        TOOL_EXEC,
        "        return FinalizedToolCall(tool_call=prepared.tool_call, result=error_result(_error_text(exc)), is_error=True)",
        "        return FinalizedToolCall(tool_call=prepared.tool_call, result=result, is_error=is_error)",
        "tests/agent_core/test_tool_execution.py::test_after_hook_raising_replaces_the_result_with_an_error",
    ),
    (
        "T8 并行闭包共享循环变量（late binding）",
        TOOL_EXEC,
        "        async def run_one(prepared: _Prepared = prepared) -> FinalizedToolCall:",
        "        async def run_one() -> FinalizedToolCall:",
        "tests/agent_core/test_tool_execution.py::test_after_hook_sees_the_prepared_args_of_its_own_call",
    ),
    (
        "T9 落定前不 await 已排队的 partial update",
        TOOL_EXEC,
        "        raw = await prepared.tool.execute(prepared.tool_call.id, prepared.args, signal, on_update)\n        accepting[\"open\"] = False\n        await _drain(pending_updates)",
        "        raw = await prepared.tool.execute(prepared.tool_call.id, prepared.args, signal, on_update)\n        accepting[\"open\"] = False",
        "tests/agent_core/test_tool_execution.py::test_multiple_partial_updates_arrive_in_order_before_the_end_event",
    ),
    (
        "T10 执行异常路径丢掉已排队的 update",
        TOOL_EXEC,
        "        await _drain(pending_updates)\n        return error_result(_error_text(exc)), True",
        "        return error_result(_error_text(exc)), True",
        "tests/agent_core/test_tool_execution.py::test_update_from_a_failing_tool_still_arrives_before_its_end",
    ),
    (
        "T11 并行队列里已排好的闭包不再检查取消（概念一处：agent-loop.ts:576-584）",
        TOOL_EXEC,
        "        async def run_one(prepared: _Prepared = prepared) -> FinalizedToolCall:\n            if _cancelled(signal):",
        "        async def run_one(prepared: _Prepared = prepared) -> FinalizedToolCall:\n            if _cancelled(signal) and False:",
        "tests/agent_core/test_tool_execution.py::test_parallel_batch_launches_nothing_after_the_signal_fires",
    ),
    (
        "T12 preflight 的两处取消检查一起摘掉（上游 691 与 710 是重复守卫，单摘一处等价）",
        TOOL_EXEC,
        "            if _cancelled(signal):\n                return None, error_result(\"Operation aborted\")\n            if before and before.get(\"block\"):\n                result = error_result(before.get(\"reason\") or \"Tool execution was blocked\")\n                if before.get(\"terminate\") is True:\n                    result[\"terminate\"] = True\n                return None, result\n        if _cancelled(signal):\n            return None, error_result(\"Operation aborted\")",
        "            if before and before.get(\"block\"):\n                result = error_result(before.get(\"reason\") or \"Tool execution was blocked\")\n                if before.get(\"terminate\") is True:\n                    result[\"terminate\"] = True\n                return None, result",
        "tests/agent_core/test_tool_execution.py::test_cancellation_during_preflight_yields_an_aborted_result",
    ),
    (
        "T12b 无 before hook 时的取消检查被摘掉",
        TOOL_EXEC,
        "        if _cancelled(signal):\n            return None, error_result(\"Operation aborted\")\n        return _Prepared(tool=tool, tool_call=tool_call, args=args), None",
        "        return _Prepared(tool=tool, tool_call=tool_call, args=args), None",
        "tests/agent_core/test_tool_execution.py::test_cancellation_before_any_hook_yields_an_aborted_result",
    ),
    (
        "T13 结果里的 None 不再归一（会经 end 事件流到宿主）",
        TOOL_EXEC,
        "        if merged[\"content\"] is None:\n            merged[\"content\"] = []",
        "        pass",
        "tests/agent_core/test_tool_execution.py::test_result_without_content_normalises_to_empty_list",
    ),
    (
        "T14 执行器在运行期拖进宿主模块（AST 门禁看不见的 import 语句写法）",
        TOOL_EXEC,
        "    calls = tool_call_blocks(assistant_message)",
        "    import importlib\n\n    importlib.import_module(\"backend.agent_store\")  # 变异：运行期耦合宿主\n    calls = tool_call_blocks(assistant_message)",
        "tests/agent_core/test_tool_execution.py::test_no_real_write_side_effects",
    ),
    (
        "T15 hook 看到的是副本（改掉上游「就地改写直达工具」的共享可变语义）",
        TOOL_EXEC,
        "                        \"args\": args,\n                        \"context\": context,",
        "                        \"args\": dict(args),\n                        \"context\": context,",
        "tests/agent_core/test_tool_execution.py::test_before_hook_mutating_args_in_place_reaches_the_tool_without_revalidation",
    ),
    (
        "T16 after 的 override 丢掉 terminate 字段",
        TOOL_EXEC,
        "    for key in (\"content\", \"details\", \"usage\", \"terminate\", \"storyide_source_provenance\"):",
        "    for key in (\"content\", \"details\", \"usage\", \"storyide_source_provenance\"):",
        "tests/agent_core/test_tool_execution.py::test_after_hook_can_mark_the_batch_terminating",
    ),
    (
        "T17 after 的 override 丢掉 usage 字段",
        TOOL_EXEC,
        "    for key in (\"content\", \"details\", \"usage\", \"terminate\", \"storyide_source_provenance\"):",
        "    for key in (\"content\", \"details\", \"terminate\", \"storyide_source_provenance\"):",
        "tests/agent_core/test_tool_execution.py::test_after_hook_patches_usage_the_same_way_it_patches_content",
    ),
    (
        "T18 插话在工具结果落账之前就被注入",
        LOOP,
        "                tool_results.extend(batch.messages)\n                has_more_tool_calls = not batch.terminate\n                for result in tool_results:",
        "                tool_results.extend(batch.messages)\n                has_more_tool_calls = not batch.terminate\n                for early in await _poll(config.get_steering_messages):\n                    current_context.messages.append(early)\n                    new_messages.append(early)\n                for result in tool_results:",
        "tests/agent_core/test_tool_execution.py::test_steering_arrives_only_after_every_tool_in_the_batch_finished",
    ),
    (
        "T19 退回上游的全局默认流兜底（摘掉显式注入守卫）",
        LOOP,
        "    if config.stream_fn is None:\n        raise ValueError",
        "    if False:\n        raise ValueError",
        "tests/agent_core/test_agent_loop.py::test_missing_stream_fn_is_refused_before_any_event",
    ),
    (
        "T20 守卫挪到 agent_start 之后才拦（先开一轮再报错）",
        LOOP,
        "    stream_fn = _resolve_stream_fn(config)\n    initial = _declare_tool_changes(context, list(prompts))",
        "    await emit(AgentStart())\n    stream_fn = _resolve_stream_fn(config)\n    initial = _declare_tool_changes(context, list(prompts))",
        "tests/agent_core/test_agent_loop.py::test_missing_stream_fn_is_refused_before_any_event",
    ),
    (
        "T21 忽略宿主注入的 convert_to_llm（自定义消息再也进不了模型）",
        LOOP,
        '            messages = transformed\n\n    if config.convert_to_llm is not None:',
        '            messages = transformed\n\n    if False:',
        "tests/agent_core/test_agent_loop.py::test_continue_from_a_registered_custom_tail_converts_instead_of_rejecting",
    ),
    (
        "T22 continue 把自定义 role 尾部也拒掉（改掉上游的 caller-responsibility 契约）",
        LOOP,
        "    if getattr(context.messages[-1], \"role\", None) == \"assistant\":",
        "    if getattr(context.messages[-1], \"role\", None) not in (\"user\", \"toolResult\"):",
        "tests/agent_core/test_agent_loop.py::test_continue_from_a_registered_custom_tail_converts_instead_of_rejecting",
    ),
    (
        "T23 未登记 role 退回静默过滤（M8 的第二个靶面：续跑凑成一次「看起来成功」的请求）",
        MESSAGES,
        "        raise UnknownMessageRole(str(role), index)",
        "        continue",
        "tests/agent_core/test_agent_loop.py::test_continue_from_an_unregistered_custom_tail_fails_before_the_provider_call",
    ),
    (
        "T24 只登记未实现的工具被当成可调对象（TypeError 冒充模型可见内容）",
        TOOL_EXEC,
        "    if prepared.tool.execute is None:",
        "    if False:",
        "tests/agent_core/test_tool_execution.py::test_a_registered_tool_without_execute_is_an_error_not_a_type_error",
    ),
    (
        "T25 loop 替宿主把 system_prompt 折进请求（掩盖「宿主得自己维护 system 消息」这条前提）",
        LOOP,
        "    llm_context = normalize_context(AgentContext(messages=list(llm_messages)))",
        "    llm_context = normalize_context(AgentContext(messages=list(llm_messages), system_prompt=context.system_prompt))",
        "tests/agent_core/test_agent_loop.py::test_provider_context_carries_nothing_but_messages",
    ),
    (
        "T26 把 LLM 投影写回宿主 transcript（自定义 role 在落盘时被换成 user）",
        LOOP,
        "    llm_context = normalize_context(AgentContext(messages=list(llm_messages)))",
        "    context.messages[:] = list(llm_messages)\n    llm_context = normalize_context(AgentContext(messages=list(llm_messages)))",
        "tests/agent_core/test_agent_loop.py::test_events_carry_the_host_message_not_the_llm_projection",
    ),
    (
        "T27 should_stop_after_turn 失效（回合该停不停）",
        LOOP,
        "            if config.should_stop_after_turn is not None and await _maybe(\n                config.should_stop_after_turn(last_completed)\n            ):",
        "            if False:",
        "tests/agent_core/test_agent_loop.py::test_should_stop_after_turn_stops_right_after_turn_end",
    ),
    (
        "T28 prepare_next_turn 的快照被忽略",
        LOOP,
        "                if snapshot:",
        "                if False:",
        "tests/agent_core/test_agent_loop.py::test_prepare_next_turn_can_swap_context_without_rewriting_the_finished_turn",
    ),
    (
        "T29 transform_context 被整个跳过（顺序断言失去可观测性）",
        LOOP,
        "    if config.transform_context is not None:",
        "    if False:",
        "tests/agent_core/test_agent_loop.py::test_transform_context_affects_the_request_not_the_persisted_history",
    ),
    (
        "T30 continue 把整份历史当成新增消息返回（宿主会重复落盘）",
        LOOP,
        "    await _run_loop(context, new_messages, config, signal, emit, stream_fn)\n    return new_messages",
        "    await _run_loop(context, new_messages, config, signal, emit, stream_fn)\n    return list(context.messages)",
        "tests/agent_core/test_agent_loop.py::test_continue_from_tool_result_tail_runs_without_readding_history",
    ),
    (
        "T31 批次的 terminate 完全不参与续轮判定",
        LOOP,
        "                has_more_tool_calls = not batch.terminate",
        "                has_more_tool_calls = True",
        "tests/agent_core/test_agent_loop.py::test_all_terminate_ends_the_run_after_that_turn",
    ),
    (
        "T32 永远按串行跑批次（上游 987 那条「全 parallel 要真并发」就没了）",
        TOOL_EXEC,
        "    batch_is_sequential = getattr(config, \"tool_execution\", \"parallel\") == \"sequential\" or any(\n        by_name.get(call.name) is not None and by_name[call.name].execution_mode == \"sequential\" for call in calls\n    )",
        "    batch_is_sequential = True",
        "tests/agent_core/test_agent_loop.py::test_parallel_batch_emits_end_in_completion_order_but_results_in_source_order",
    ),
    (
        "A1 退回上游的全局默认流兜底（构造期守卫被摘）",
        AGENT,
        "        if stream_fn is None:\n            raise ValueError(",
        "        if False:\n            raise ValueError(",
        "tests/agent_core/test_agent.py::test_agent_refuses_a_global_default_stream_fn_at_construction",
    ),
    (
        "A2 state.messages 赋值不再拷一层（外部数组与 transcript 从此同体）",
        AGENT,
        "        self._messages = list(next_messages)",
        "        self._messages = next_messages",
        "tests/agent_core/test_agent.py::test_assigning_state_messages_copies_the_top_level_list",
    ),
    (
        "A3 state.tools 赋值不再拷一层",
        AGENT,
        "        self._tools = list(next_tools)",
        "        self._tools = next_tools",
        "tests/agent_core/test_agent.py::test_assigning_state_messages_copies_the_top_level_list",
    ),
    (
        "A4 system_prompt 不再由 transcript 派生",
        AGENT,
        "        return get_current_system_prompt(self._messages)",
        "        return None",
        "tests/agent_core/test_agent.py::test_initial_system_prompt_and_tools_become_the_leading_system_message",
    ),
    (
        "A5 已有开头 system 消息时仍再插一条（agent.ts:85 的条件被摘）",
        AGENT,
        "        if initial is not None and getattr(self._messages[0] if self._messages else None, \"role\", None) != \"system\":",
        "        if initial is not None:",
        "tests/agent_core/test_agent.py::test_an_existing_leading_system_message_is_not_replaced",
    ),
    (
        "A6 忙时 reset 不再被拒（历史会在跑的中途被清空）",
        AGENT,
        "        if self._active_run is not None:\n            raise RuntimeError(\"Agent is already processing. Wait for completion before resetting.\")",
        "        if False:\n            raise RuntimeError(\"Agent is already processing. Wait for completion before resetting.\")",
        "tests/agent_core/test_agent.py::test_reset_while_busy_raises_without_corrupting_the_transcript",
    ),
    (
        "A7 reset 连 system 基线一起清掉",
        AGENT,
        "        baseline = next((m for m in self._state.messages if getattr(m, \"role\", None) == \"system\"), None)\n        self._state.messages = [baseline] if baseline is not None else []",
        "        self._state.messages = []",
        "tests/agent_core/test_agent.py::test_reset_restores_the_transcript_baseline_and_clears_runtime_state",
    ),
    (
        "A8 忙时 prompt 不再被拒（第二条提示词会挤进正在跑的回合）",
        AGENT,
        "        if self._active_run is not None:\n            raise RuntimeError(\n                \"Agent is already processing a prompt.",
        "        if False:\n            raise RuntimeError(\n                \"Agent is already processing a prompt.",
        "tests/agent_core/test_agent.py::test_prompt_while_busy_raises",
    ),
    (
        "A9 忙时 continue_run 不再被拒",
        AGENT,
        "        if self._active_run is not None:\n            raise RuntimeError(\"Agent is already processing. Wait for completion before continuing.\")",
        "        if False:\n            raise RuntimeError(\"Agent is already processing. Wait for completion before continuing.\")",
        "tests/agent_core/test_agent.py::test_continue_run_while_busy_raises",
    ),
    (
        "A10 全是 system 的历史被当成可以续跑（上游 :383 的第二半被摘）",
        AGENT,
        "        if last is None or all(getattr(m, \"role\", None) == \"system\" for m in messages):",
        "        if last is None:",
        "tests/agent_core/test_agent.py::test_continue_run_rejects_a_transcript_with_nothing_to_continue_from",
    ),
    (
        "A11 assistant 尾部先消费 follow-up（优先级被换，作者插话排到后续之后）",
        AGENT,
        "            queued = self._steering.drain()\n            if queued:\n                await self._run_prompt_messages(queued, skip_initial_steering_poll=True)\n                return\n            queued = self._follow_up.drain()\n            if queued:\n                await self._run_prompt_messages(queued)\n                return",
        "            queued = self._follow_up.drain()\n            if queued:\n                await self._run_prompt_messages(queued)\n                return\n            queued = self._steering.drain()\n            if queued:\n                await self._run_prompt_messages(queued, skip_initial_steering_poll=True)\n                return",
        "tests/agent_core/test_agent.py::test_continue_run_prefers_steering_and_keeps_one_at_a_time_semantics",
    ),
    (
        "A12 跳过首轮排空的标志被摘（刚取出的 steering 会被再排空一次）",
        AGENT,
        "            if skip:\n                skip = False\n                return []",
        "            if False:\n                skip = False\n                return []",
        "tests/agent_core/test_agent.py::test_continue_run_prefers_steering_and_keeps_one_at_a_time_semantics",
    ),
    (
        "A13 脱离 run 的事件投递不再报错（重放能伪造「在跑」）",
        AGENT,
        "        if run is None:\n            raise RuntimeError(\"Agent listener invoked outside active run\")",
        "        if False:\n            raise RuntimeError(\"Agent listener invoked outside active run\")",
        "tests/agent_core/test_agent.py::test_dispatching_an_event_outside_an_active_run_is_an_error",
    ),
    (
        "A14 message_end 不再落进宿主 transcript",
        AGENT,
        "            state.streaming_message = None\n            state.messages.append(event.message)",
        "            state.streaming_message = None",
        "tests/agent_core/test_agent.py::test_message_events_drive_streaming_message_and_the_transcript",
    ),
    (
        "A15 pendingToolCalls 就地改写（宿主攥着的快照不再是那一刻的事实）",
        AGENT,
        "        elif kind == \"tool_execution_start\":\n            state.pending_tool_calls = set(state.pending_tool_calls) | {event.tool_call_id}\n        elif kind == \"tool_execution_end\":\n            state.pending_tool_calls = {i for i in state.pending_tool_calls if i != event.tool_call_id}",
        "        elif kind == \"tool_execution_start\":\n            state.pending_tool_calls.add(event.tool_call_id)\n        elif kind == \"tool_execution_end\":\n            state.pending_tool_calls.discard(event.tool_call_id)",
        "tests/agent_core/test_agent.py::test_a_held_pending_tool_snapshot_is_not_mutated_later",
    ),
    (
        "A16 工具结束后不销账（run 收尾前一直以为有工具在跑）",
        AGENT,
        "            state.pending_tool_calls = {i for i in state.pending_tool_calls if i != event.tool_call_id}",
        "            pass",
        "tests/agent_core/test_agent.py::test_tool_execution_state_tracks_pending_calls",
    ),
    (
        "A17 失败合成的消息把 usage 伪造成 0（上游 EMPTY_USAGE）",
        AGENT,
        "            stop_reason=StopReason.ABORTED if aborted else StopReason.ERROR,",
        "            usage=Usage(input=0, total_tokens=0),\n            stop_reason=StopReason.ABORTED if aborted else StopReason.ERROR,",
        "tests/agent_core/test_agent.py::test_a_run_failure_still_emits_the_full_lifecycle_without_fabricating_usage",
    ),
    (
        "A18 失败路径不发 agent_end（宿主 SSE 永远等不到终止依据）",
        AGENT,
        "        await self.dispatch(AgentEnd(messages=(message,)))",
        "        pass",
        "tests/agent_core/test_agent.py::test_a_run_failure_still_emits_the_full_lifecycle_without_fabricating_usage",
    ),
    (
        "A19 监听器改成逆序 await（journal 会看到晚于 SSE 的事实）",
        AGENT,
        "        for listener in list(self._listeners):  # 快照：允许监听器内部退订",
        "        for listener in list(reversed(self._listeners)):",
        "tests/agent_core/test_agent.py::test_listeners_are_awaited_in_subscription_order",
    ),
    (
        "A20 finish_run 不清 is_streaming（agent 永远看起来在跑）",
        AGENT,
        "        self._state.is_streaming = False\n        self._state.streaming_message = None\n        self._state.pending_tool_calls = set()\n        run = self._active_run",
        "        self._state.streaming_message = None\n        self._state.pending_tool_calls = set()\n        run = self._active_run",
        "tests/agent_core/test_agent.py::test_a_raising_listener_rejects_the_prompt_but_leaves_the_agent_idle",
    ),
    (
        "A21 finish_run 不结算 idle future（wait_for_idle 永久挂住）",
        AGENT,
        "        if run is not None and not run.future.done():\n            run.future.set_result(None)",
        "        if False:\n            run.future.set_result(None)",
        "tests/agent_core/test_agent.py::test_wait_for_idle_blocks_until_the_run_settles",
    ),
    (
        "A22 thinking_level=off 仍把字面量当 reasoning 发出去",
        AGENT,
        "            reasoning=None if self._state.thinking_level == \"off\" else self._state.thinking_level,",
        "            reasoning=self._state.thinking_level,",
        "tests/agent_core/test_agent.py::test_thinking_level_maps_to_reasoning_and_off_means_none",
    ),
    (
        "A23 session_id 不再透传给 provider",
        AGENT,
        "        if self.session_id:\n            extra[\"session_id\"] = self.session_id",
        "        if False:\n            extra[\"session_id\"] = self.session_id",
        "tests/agent_core/test_agent.py::test_session_id_is_forwarded_to_stream_options",
    ),
    (
        "A24 宿主注入的参数校验器没被转发（core 侧「没有校验器就当成合法」）",
        AGENT,
        "            argument_validator=self.argument_validator,",
        "            argument_validator=None,",
        "tests/agent_core/test_agent.py::test_tool_execution_mode_and_argument_validator_reach_the_loop",
    ),
    (
        "A25 tool_execution 配置没被转发（宿主标了串行照旧并行）",
        AGENT,
        "            tool_execution=self.tool_execution,",
        "            tool_execution=\"parallel\",",
        "tests/agent_core/test_agent.py::test_tool_execution_mode_and_argument_validator_reach_the_loop",
    ),
    (
        "A26 follow-up 队列没接到循环上",
        AGENT,
        "            get_follow_ups=self._follow_up.drain,",
        "            get_follow_ups=None,",
        "tests/agent_core/test_agent.py::test_continue_run_prefers_steering_and_keeps_one_at_a_time_semantics",
    ),
    (
        "A27 steering 队列没接到循环上（回合末尾的排空点被摘）",
        AGENT,
        "            get_steering_messages=drain_steering,",
        "            get_steering_messages=None,",
        "tests/agent_core/test_agent.py::test_one_at_a_time_mode_spreads_queued_messages_over_turns",
    ),
    (
        "A28 文本提示词不再包装成 user 消息",
        AGENT,
        "        if isinstance(message, str):\n            return [UserMessage(content=message)]",
        "        if isinstance(message, str):\n            return [message]",
        "tests/agent_core/test_agent.py::test_subscribe_receives_events_and_unsubscribe_stops_them",
    ),
    (
        "A29 每次 run 共用同一个 run_id（迟到回调的 fencing 失效）",
        AGENT,
        "        self._runs += 1",
        "        pass",
        "tests/agent_core/test_agent.py::test_listeners_receive_the_active_run_signal",
    ),
    (
        "A30 assistant 尾部两个队列都空时不再报错，改成硬续跑",
        AGENT,
        "            raise RuntimeError(\"Cannot continue from message role: assistant\")",
        "            await self._run_continuation()\n            return",
        "tests/agent_core/test_agent.py::test_continue_run_rejects_an_assistant_tail_with_empty_queues",
    ),
    (
        "A31 丢掉旧式 prepare_next_turn 的兜底（上游 877 那条兼容性没了）",
        AGENT,
        "            return await _maybe(self.prepare_next_turn(self.signal))",
        "            return None",
        "tests/agent_core/test_agent.py::test_legacy_prepare_next_turn_still_receives_the_signal",
    ),
    (
        "A32 with_context 形式不再优先",
        AGENT,
        "            if self.prepare_next_turn_with_context is not None:",
        "            if False:",
        "tests/agent_core/test_agent.py::test_prepare_next_turn_with_context_wins_over_the_legacy_form",
    ),
    (
        "A33 should_stop_after_turn 没被转发",
        AGENT,
        "            should_stop_after_turn=should_stop,",
        "            should_stop_after_turn=None,",
        "tests/agent_core/test_agent.py::test_should_stop_after_turn_is_forwarded_and_sees_the_run_signal",
    ),
    (
        "A34 abort() 不碰本次 run 的令牌（取消按钮是假的）",
        AGENT,
        "            self._active_run.token.cancel(\"agent.abort\")",
        "            pass",
        "tests/agent_core/test_agent.py::test_abort_cancels_the_active_run_and_still_leaves_the_agent_idle",
    ),
    (
        "A35 宿主注入的 convert_to_llm 没被转发（core 用自己的默认投影）",
        AGENT,
        "            convert_to_llm=self.convert_to_llm,",
        "            convert_to_llm=None,",
        "tests/agent_core/test_agent.py::test_convert_and_transform_hooks_are_forwarded",
    ),
    (
        "P1 工具集从 wire dicts 推导（转成 wire 之后声明已不在参数里）",
        PROVIDER,
        "        projection = projection or project_tools(get_current_tools(transcript))",
        "        projection = projection or project_tools(get_current_tools(_to_wire_messages(transcript)))",
        "tests/agent_runtime/test_provider_openai_compat.py::test_tools_are_taken_from_the_transcript_not_from_a_second_source",
    ),
    (
        "P2 请求不再声明 stream",
        PROVIDER,
        '            payload = {"model": model_id, "messages": _to_wire_messages(transcript), "stream": True}',
        '            payload = {"model": model_id, "messages": _to_wire_messages(transcript)}',
        "tests/agent_runtime/test_provider_openai_compat.py::test_payload_carries_the_transcript_in_wire_shape",
    ),
    (
        "P3 [DONE] 不再当终态，而是丢给 JSON 解析",
        PROVIDER,
        "        if data.strip() == \"[DONE]\":",
        "        if False:",
        "tests/agent_runtime/test_provider_openai_compat.py::test_finish_reason_maps_onto_the_core_stop_reason[stop-stop]",
    ),
    (
        "P4 不按空行分帧（拆包边界一丢，半截 JSON 就成了常态）",
        PROVIDER,
        "            if line == \"\":",
        "            if False:",
        "tests/agent_runtime/test_provider_openai_compat.py::test_two_frames_arriving_in_one_read_are_both_parsed",
    ),
    (
        "P5 交错的工具调用按到达位置分桶，而不是按 provider 给的 index",
        PROVIDER,
        "            index = raw.get(\"index\")\n            if not isinstance(index, int):\n                index = position",
        "            index = position",
        "tests/agent_runtime/test_provider_openai_compat.py::test_interleaved_tool_calls_are_kept_apart_by_index",
    ),
    (
        "P6 usage 缺失的字段被伪造成 0（计划 §100）",
        PROVIDER,
        '        input=number("prompt_tokens", "input_tokens"),',
        '        input=number("prompt_tokens", "input_tokens") or 0,',
        "tests/agent_runtime/test_provider_openai_compat.py::test_usage_fields_are_reported_independently",
    ),
    (
        "P7 total_tokens 缺失被伪造成 0",
        PROVIDER,
        "        total_tokens=number(\"total_tokens\"),",
        "        total_tokens=number(\"total_tokens\") or 0,",
        "tests/agent_runtime/test_provider_openai_compat.py::test_usage_maps_to_core_usage_and_missing_fields_stay_none",
    ),
    (
        "P8 拼不回 JSON 的工具参数照样发给执行器",
        PROVIDER,
        '        broken = [\n            index\n            for index, slot in parser.calls.items()\n            if slot["arguments"].strip() and _parse_arguments(slot["arguments"])[1]\n        ]',
        '        broken: list[int] = []',
        "tests/agent_runtime/test_provider_openai_compat.py::test_unparseable_tool_call_arguments_fail_instead_of_reaching_the_executor",
    ),
    (
        # 靶子换过：原靶子用的是 `wire_field` 那一档，`elif → else` 对它**语义等价**（改成 `else`
        # 只影响「能力未知(none)」的品牌）。真正能看见它的是「新品牌不该收到任何 reasoning 字段」。
        "P9 能力未知的品牌也收到 reasoning 字段",
        PROVIDER,
        "            elif capability.reasoning_source == \"wire_field\":",
        "            else:",
        "tests/agent_runtime/test_provider_openai_compat.py::test_an_unknown_capability_brand_gets_no_reasoning_field_even_when_an_effort_is_requested",
    ),
    (
        "P11 取消判据恒假：读侧一路把剩余帧读完（有界清理失效）",
        PROVIDER,
        "        return self._stop.is_set() or bool(self.token is not None and getattr(self.token, \"cancelled\", False))",
        "        return False",
        "tests/agent_runtime/test_provider_openai_compat.py::test_cancellation_mid_stream_stops_within_one_frame",
    ),
    (
        "P12 同一个恒假判据的另一半后果：开跑前就取消也要跑完一整轮",
        PROVIDER,
        "        return self._stop.is_set() or bool(self.token is not None and getattr(self.token, \"cancelled\", False))",
        "        return False",
        "tests/agent_runtime/test_provider_openai_compat.py::test_cancellation_before_the_first_frame_yields_aborted",
    ),
    (
        "P13 超时下限被摘掉（0 秒变成一个永不超时的连接）",
        PROVIDER,
        "        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 300.0))",
        "        self.timeout_seconds = float(timeout_seconds)",
        "tests/agent_runtime/test_provider_openai_compat.py::test_timeout_is_clamped_into_a_bounded_range",
    ),
    (
        "P14 未翻译的自定义 role 在 wire 边界被当成空 user 消息塞过去",
        PROVIDER,
        "    raise ValueError(f\"Provider Adapter 不认识 role {role!r}：自定义消息必须在进边界前被 convertToLlm 翻译掉\")",
        "    return {\"role\": \"user\", \"content\": \"\"}",
        "tests/agent_runtime/test_provider_openai_compat.py::test_a_custom_role_reaching_the_wire_is_refused_not_dropped",
    ),
    (
        "P15 失败信息把请求头一起回显（凭据会进 timeline 给浏览器）。锚点在第五十八次跟着"
        "「外发吃红过的预览」挪过一次位置；注意它钉的是「不把请求头抄进正文」，"
        "**挡不到** provider 把凭据回显进错误正文那条路 —— 那一格是 MX112 补的（astra 实测出的 P1）",
        PROVIDER,
        "                    f\"{guidance}（provider returned HTTP {response.status}: {error_preview(detail)}）\",",
        "                    f\"{guidance}（HTTP {response.status}: {error_preview(detail)} "
        "request_headers={headers}）\",",
        "tests/agent_runtime/test_provider_openai_compat.py::test_api_key_travels_only_as_a_header_and_never_in_payload_or_error_text",
    ),
    (
        "G2 中立挂起丢掉 metadata（作者的问题和选项在 core 路径上蒸发）",
        RUNTIME_TOOLS,
        "        metadata = {\"args\": dict(args or {}), **dict(deferred.metadata)}",
        "        metadata = {\"args\": dict(args or {})}  # 变异：挂起载荷丢掉作者的问句与选项",
        "tests/agent_runtime/test_extensions_and_flows.py::test_a_deferred_question_suspends_the_core_run_without_a_second_request",
    ),
    (
        "G4 挂起不再终止批次（模型循环会再问一次厂商）",
        RUNTIME_TOOLS,
        "            \"details\": {\"kind\": deferred.kind, SUSPEND_KEY: metadata},\n            \"usage\": None,\n            \"terminate\": True,",
        "            \"details\": {\"kind\": deferred.kind, SUSPEND_KEY: metadata},\n            \"usage\": None,\n            \"terminate\": None,",
        "tests/agent_runtime/test_tool_gateway.py::test_a_deferred_call_suspends_instead_of_failing",
    ),
    (
        "G5 挂起载荷被清空（宿主没有可落 durable interaction 的事实）",
        RUNTIME_TOOLS,
        "SUSPEND_KEY: metadata",
        "SUSPEND_KEY: {}",
        "tests/agent_runtime/test_tool_gateway.py::test_a_deferred_call_suspends_instead_of_failing",
    ),
    (
        "G6 should_stop_after_turn 永远不停（并行批次里那一笔挂起被忽略）",
        RUNTIME_TOOLS,
        "        suspension_payload(results) is not None\n        or stop_run_payload(results) is not None",
        "        False\n        or stop_run_payload(results) is not None",
        "tests/agent_runtime/test_tool_gateway.py::test_a_batch_with_one_suspension_stops_the_loop_after_the_turn",
    ),
    (
        "G8 投影绕过 model_tools，可见性规则出现第二份",
        RUNTIME_TOOLS,
        "    for definition in registry.visible_definitions(context):",
        "    for definition in registry.definitions():  # 变异：投影绕过可见性判定，出现第二把尺子",
        "tests/agent_runtime/test_tool_gateway.py::test_core_tools_cover_exactly_the_model_visible_set",
    ),
    (
        "G9 sequential 没传到 core（批次决定退回默认并行）",
        RUNTIME_TOOLS,
        "                execution_mode=(\n                    \"sequential\" if (definition.sequential or definition.requires_approval) else None\n                ),",
        "                execution_mode=None,",
        "tests/agent_runtime/test_tool_gateway.py::test_the_sequential_flag_reaches_the_core_batch_decision",
    ),
    (
        "G10 结果未知被改成可重放",
        RUNTIME_TOOLS,
        "                replay=\"never\",",
        "                replay=\"always\",",
        "tests/agent_runtime/test_tool_gateway.py::test_a_spec_carries_the_registered_schema_and_declaration_fields",
    ),
    (
        "G11 参数校验被跳过（模型收到一句没见过的空提示）",
        RUNTIME_TOOLS,
        "        validate_tool_arguments(definition, args)\n",
        "        pass\n",
        "tests/agent_runtime/test_extensions_and_flows.py::test_arguments_that_do_not_validate_come_back_with_the_legacy_retry_text",
    ),
    (
        "G12 批准后指纹不再复核（hook 改参数就能写进正典）",
        AGENT_TOOLS,
        "                if approved_args_hash != expected_args_hash:",
        "                if False:",
        "tests/agent_runtime/test_extensions_and_flows.py::test_a_before_hook_that_edits_approved_args_is_refused",
    ),
    (
        "G13 一个扩展登记漏了却仍然 always-on",
        RUNTIME_EXTENSIONS,
        "    Extension(\"conversation\", \"对话控制\", (\"conversation.question\",)),",
        "",
        "tests/agent_runtime/test_extensions_and_flows.py::test_every_registered_tool_is_claimed_by_one_extension",
    ),
    (
        "G14 前缀重叠时按元组顺序挑一个（同一个工具在两个开关下都出现）",
        RUNTIME_EXTENSIONS,
        "        raise ValueError(f\"工具 {definition.name} 的分类 {definition.category} 命中多个扩展：{[m.name for m in matched]}\")",
        "        matched = matched[:1]",
        "tests/agent_runtime/test_extensions_and_flows.py::test_a_category_that_collides_between_extensions_is_an_error",
    ),
    (
        "G15 关闭扩展的开关失效",
        RUNTIME_EXTENSIONS,
        "        if extension is not None and not extension.required and extension.name not in allowed:",
        "        if False:",
        "tests/agent_runtime/test_extensions_and_flows.py::test_turning_novel_off_leaves_only_basic_agent_tools",
    ),
    (
        "G16 core_tools_for 把 enabled 算出来又没用",
        RUNTIME_EXTENSIONS,
        "    keep = tool_names_for(registry, enabled=enabled) & {\n        definition.name for definition in registry.visible_definitions(context)\n    }",
        "    keep = {d.name for d in registry.visible_definitions(context)}",
        "tests/agent_runtime/test_extensions_and_flows.py::test_turning_novel_off_leaves_only_basic_agent_tools",
    ),
    (
        "S1 operation 身份丢掉参数指纹（复用 call id 的两笔写撞成同一笔）",
        AGENT_TOOLS,
        "    return f\"{session_id}:{turn_id}:{tool_call_id}:{_tool_args_hash(args)[:16]}\"",
        "    return f\"{session_id}:{turn_id}:{tool_call_id}\"",
        "tests/test_agent_p08_identity.py::test_a_reused_provider_call_id_executes_the_second_call_fresh",
    ),
    (
        "S2 已交接的 attempt 又被当成可冲突的取消对象（批准后点取消 → 409）",
        AGENT_STORE_ATTEMPTS,
        "            if status in HANDED_OFF_ATTEMPT_STATUSES:",
        "            if status in HANDED_OFF_ATTEMPT_STATUSES and False:",
        "tests/test_agent_p08_identity.py::test_canceling_a_handed_off_attempt_is_an_idempotent_no_op",
    ),
    (
        "S3 迁移表不参与落笔判定（回到「SQL 与表两份真相」）",
        AGENT_STORE_SETTLEMENT,
        "            assert_attempt_transition(str(attempt[\"status\"]), \"succeeded\")",
        "            pass",
        "tests/test_agent_p08_identity.py::test_the_table_decides_whether_a_run_may_finalize",
    ),
    (
        "S4 交接处的表检查被摘掉（表又变成只有两处写路径在查）",
        AGENT_STORE_INTERACTIONS,
        "            assert_attempt_transition(previous_status, \"resolved\")",
        "            pass",
        "tests/test_agent_p08_identity.py::test_the_transition_table_is_consulted_not_decoration",
    ),
    (
        "S5 表只查不拒（非法迁移照样落笔）",
        AGENT_STORE_ATTEMPTS,
        "    if next_status in ALLOWED_ATTEMPT_TRANSITIONS[current]:",
        "    if True:",
        "tests/test_agent_p08_identity.py::test_the_transition_table_is_consulted_not_decoration",
    ),
    (
        "S6 `resolved` 又回到没声明的状态词",
        AGENT_STORE_ATTEMPTS,
        "HANDED_OFF_ATTEMPT_STATUSES = {\"resolved\"}",
        "HANDED_OFF_ATTEMPT_STATUSES = set()",
        "tests/test_agent_p08_identity.py::test_every_status_the_writer_produces_is_declared",
    ),
    (
        "C1 恢复只信快照，不信 journal 的 applied（第二次恢复会重跑）",
        RESUME_MESSAGES,
        '        if effect == "applied":',
        '        if False:  # C1 只信快照：journal 说 applied 也不算已完成',
        "tests/test_agent_p08_checkpoint.py::test_resuming_the_same_pause_twice_writes_once",
    ),
    (
        "C2 重放不用 journal 里那份结果（重造一个空的）",
        RESUME_MESSAGES,
        '            terminal_results[call_id] = _json_result(\n                call,\n                operation_result,\n                details={\n                    "replayed": True,',
        '            terminal_results[call_id] = _json_result(\n                call,\n                {},\n                details={\n                    "replayed": True,',
        "tests/test_agent_p08_checkpoint.py::test_resume_replays_the_confirmed_result_instead_of_executing_again",
    ),
    (
        "C3 跨引擎 checkpoint 也放行",
        RUNTIME_CHECKPOINT,
        "    if engine_id != ENGINE_ID:",
        "    if False:",
        "tests/test_agent_p08_checkpoint.py::test_resume_refuses_a_checkpoint_it_cannot_match",
    ),
    (
        "C4 看不懂的 schema_version 也猜着恢复",
        RUNTIME_CHECKPOINT,
        "    if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version > MAX_KNOWN_SCHEMA_VERSION:",
        "    if not isinstance(schema_version, int) or isinstance(schema_version, bool):",
        "tests/test_agent_p08_checkpoint.py::test_resume_refuses_a_checkpoint_it_cannot_match",
    ),
    (
        "C5 工具集变了还照旧续跑",
        RUNTIME_CHECKPOINT,
        "    if tools_fingerprint and typed.tools_fingerprint and tools_fingerprint != typed.tools_fingerprint:",
        "    if False:",
        "tests/test_agent_p08_checkpoint.py::test_resume_refuses_a_checkpoint_it_cannot_match",
    ),
    (
        "C6 checkpoint 不在暂停那个事务里落（半条暂停）",
        AGENT_STORE_INTERACTIONS,
        '                        created_at=now,\n                    )\n                )\n            if checkpoint is not None:\n',
        '                        created_at=now,\n                    )\n                )\n            if False:  # C6：checkpoint 不在暂停那个事务里落\n',
        "tests/test_agent_p08_checkpoint.py::test_checkpoint_round_trips_with_its_version_and_engine",
    ),
    (
        "C7 store 收下没有引擎身份的 checkpoint",
        AGENT_STORE,
        "        if not engine_id:",
        "        if False:",
        "tests/test_agent_p08_checkpoint.py::test_a_rejected_checkpoint_rolls_back_the_entire_pause",
    ),
    (
        "C8 新表不登记进项目裁剪（备份里混进别的项目的 checkpoint）",
        STORY_BACKUP,
        # 全库快照之后，能“忘了登记一张新表”的只剩“按 project_id 裁剪”这一步（`_scope_agent_snapshot`）。
        '            if "project_id" in columns:\n                connection.execute(\n                    f"DELETE FROM {quoted} WHERE project_id IS NULL OR project_id <> ?",\n                    (project_id,),\n                )\n                handled.add(table)\n            elif "namespace" in columns:\n',
        '            if table == "agent_v2_checkpoints":  # C8：新表不进项目裁剪\n                handled.add(table)\n                continue\n            if "project_id" in columns:\n                connection.execute(\n                    f"DELETE FROM {quoted} WHERE project_id IS NULL OR project_id <> ?",\n                    (project_id,),\n                )\n                handled.add(table)\n            elif "namespace" in columns:\n',
        "tests/test_backup_restore_gates.py::test_a_project_backup_carries_no_checkpoint_from_another_project",
    ),
    (
        "C9 core 路径的处理器看不到 tool_call_id（P07 网关的漏项）",
        AGENT_TOOLS,
        "            replace(tool_context, tool_call_id=tool_call_id),",
        "            tool_context,  # 变异：core 路径的处理器看不到 tool_call_id",
        "tests/test_agent_p08_checkpoint.py::test_resume_executes_only_the_unexecuted_call_after_a_restart",
    ),
    (
        "E1 投影直接引用 core 的活对象（入队之后事件会说谎）",
        RUNTIME_PROJECTION,
        "        copied = json.loads(json.dumps(value, ensure_ascii=False, default=str))",
        "        copied = value",
        "tests/agent_runtime/test_event_projection.py::test_tool_argument_and_result_objects_are_copied_not_aliased",
    ),
    (
        "E2 provider 原生帧被当成文字增量外发（内部推理进浏览器）",
        RUNTIME_PROJECTION,
        '            if frame_type == "text_delta":\n                delta = str(frame.get("text_delta") or "") if isinstance(frame, Mapping) else ""',
        '            if True:  # E2\n                delta = str(frame)',
        "tests/agent_runtime/test_event_projection.py::test_thinking_is_projected_as_bounded_author_text_without_provider_frames_or_signatures",
    ),
    (
        "E3 没报的 usage 被伪造成 0（预算与计费会当真）",
        RUNTIME_PROJECTION,
        "            return None if field in self._unknown else value",
        "            return value",
        "tests/agent_runtime/test_event_projection.py::test_usage_that_was_not_reported_stays_unknown_instead_of_becoming_zero",
    ),
    (
        "E4 error/aborted 终态被当成成功收尾（伪成功）",
        RUNTIME_PROJECTION,
        "        if terminal is None:",
        "        if True:",
        "tests/agent_runtime/test_event_projection.py::test_terminal_states_are_not_flattened_into_success",
    ),
    (
        "E5 不认识的 core 事件被静默丢掉（浏览器少一段没人知道）",
        RUNTIME_PROJECTION,
        "            raise ValueError(",
        "            return [] or ValueError(",
        "tests/agent_runtime/test_event_projection.py::test_an_unknown_core_event_is_refused_rather_than_silently_dropped",
    ),
    (
        "E6 过期审批不再单独报事件（作者看到的是一次普通失败）",
        RUNTIME_PROJECTION,
        "        if _is_stale_rejection(event):",
        "        if False:",
        "tests/agent_runtime/test_event_projection.py::test_a_rejected_call_that_drifted_becomes_approval_stale",
    ),
    (
        "E7 挂起一律按审批发（问题卡片永远等不到）",
        RUNTIME_PROJECTION,
        "        if kind == \"approval\":",
        "        if True:",
        "tests/agent_runtime/test_event_projection.py::test_a_suspension_becomes_the_right_waiting_event",
    ),
    (
        "E8 投影自己吞掉文字增量（与服务的 1,024 合并抢活干）",
        RUNTIME_PROJECTION,
        "            if not delta:",
        "            if delta:",
        "tests/agent_runtime/test_event_projection.py::test_the_projector_buffers_nothing_so_the_service_coalescer_stays_unique",
    ),
    (
        "E9 工具调用数不再累计",
        RUNTIME_PROJECTION,
        "            self._tool_calls += 1",
        "            pass",
        "tests/agent_runtime/test_event_projection.py::test_turn_bookkeeping_counts_model_requests_and_tool_calls",
    ),
    (
        "E10 投影重复发 run_started（时间线出现第二个 run_started）",
        RUNTIME_PROJECTION,
        "        return []  # message_start / message_end / turn_* / agent_start：宿主服务与 finalize 负责",
        "        return [HarnessEvent(\"run_started\", \"running\", {})]",
        "tests/agent_runtime/test_event_projection.py::test_run_started_and_model_started_stay_service_events",
    ),
    (
        "E11 工具结果改回外发 core 的 ToolReturn 外壳（内部表示进浏览器 + 公开形状变了）",
        RUNTIME_PROJECTION,
        '        public_result = _public_result(event.result, text)',
        '        public_result = _public(event.result)  # E11',
        "tests/agent_runtime/test_core_provider_multiround.py::test_a_tool_result_reaches_the_author_as_the_handler_dict_not_the_internals",
    ),
    (
        "E12 增量载荷的键改名（后端还在发帧，界面读不到 —— 跨栈契约断裂）",
        RUNTIME_PROJECTION,
        "            return [HarnessEvent(\"assistant_message_delta\", \"running\", {\"text_delta\": delta})]",
        "            return [HarnessEvent(\"assistant_message_delta\", \"running\", {\"text\": delta})]",
        "tests/test_agent_contracts.py::test_the_delta_payload_key_matches_what_the_browser_reads",
    ),
    (
        "E13 外壳里没有文字时把外壳本身发出去（空结果也要守住内部表示）",
        RUNTIME_PROJECTION,
        "        if not text:\n            return {}\n",
        "        if not text:\n            return _public(result)\n",
        "tests/agent_runtime/test_event_projection.py::test_a_shell_result_carrying_no_text_at_all_still_sends_nothing_internal",
    ),
    # D 系列：core 的**依赖方向**守卫要挡住三种写法，缺一种就等于「core 不认识宿主」这句话
    # 只对一种 import 形状成立。2026-09-22 实测过：修之前只有 D1 那种绝对写法被抓，
    # D2/D3 与藏在函数体里的 D4 各让 10 条边界守卫全绿（探针 /tmp/p30_boundary_probe.py）。
    (
        "D1 core 用绝对导入越界到宿主存储",
        AGENT,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\nfrom backend.story_state import StoryStateStore  # noqa: F401\n",
        "tests/test_agent_core_boundaries.py::test_core_imports_no_application_storage_or_engine_symbols",
    ),
    (
        "D2 core 用相对导入越界（`from ..x import` 与绝对写法同一件事）",
        AGENT,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\nfrom ..story_state import StoryStateStore  # noqa: F401\n",
        "tests/test_agent_core_boundaries.py::test_core_imports_no_application_storage_or_engine_symbols",
    ),
    (
        "D3 core 用字面量 importlib 动态导入宿主模块（模块期真的执行）",
        AGENT,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\n"
        "import importlib as _il\n\n_il.import_module('backend.story_state')\n",
        "tests/test_agent_core_boundaries.py::test_core_imports_no_application_storage_or_engine_symbols",
    ),
    # H10：续跑历史里「挂起占位」必须让位给真结果。差分量具实测到 core 在同一笔
    # tool_call_id 上发两份结果（旧引擎一份），修完之后这条就是它的守卫。
    (
        "H10 结算过的挂起占位结果不再从续跑历史里去掉（同一笔调用发两份互相矛盾的结果）",
        RESUME_MESSAGES,
        # 这一格已从 runner 搬到 `assemble_resume_messages`：旧锚点是 `settled` 跳过循环，
        # 现在是「把终结结果与挂起占位都从句内移除，再在批次后面各补一份」。把移除改回保留，
        # 同一笔就同时拿到占位与真结果。
        '            # Remove both settled results and deferred placeholders here. The\n            # unique replacement results are appended after the call batch.\n            continue\n        kept_transcript.append(message)\n',
        '            # Remove both settled results and deferred placeholders here. The\n            # unique replacement results are appended after the call batch.\n            kept_transcript.append(message)  # H10：占位不再移除，同一笔发两份结果\n            continue\n        kept_transcript.append(message)\n',
        "tests/agent_runtime/test_core_service_flow.py::test_the_resumed_request_carries_exactly_one_result_per_approved_call",
    ),
    # H11/H12：旧数据那两格（专项进度 §21）。都是**量具实测**出来的，不是想出来的形状：
    # 读侧 traceback 分别给出「通用 agent_failed」与「批准了却收尾成功」。
    (
        "H11 批准了却没有 checkpoint 的那一批不再拦（作者看到成功，批准的那一笔没执行）",
        AGENT_SERVICE_PREPARATION,
        "        self._require_approved_batch_is_resumable(store, turn_id, interactions)\n",
        "",
        "tests/agent_runtime/test_core_service_flow.py::test_an_approved_card_left_without_its_checkpoint_refuses_to_finish_as_success",
    ),
    (
        "H14 旧库挂起批次不再补出恢复事实（批准要么被拒、要么被当成重开一跑）",
        AGENT_SERVICE_PREPARATION,
        "        self._materialize_legacy_checkpoint(store, session_id, turn_id, attempt, turn)\n",
        "",
        "tests/agent_runtime/test_core_service_flow.py::test_a_legacy_suspended_approval_executes_when_the_author_answers",
    ),
    (
        "H15 补写 checkpoint 不再限回合归属（别回合的批准被接到这一回合的执行上）",
        AGENT_SERVICE_RESUME,
        '                if isinstance(item, Mapping) and str(item.get("turn_id") or "") == turn_id]',
        '                if isinstance(item, Mapping)]',
        "tests/agent_runtime/test_core_service_flow.py::test_a_legacy_batch_from_another_turn_is_never_worn_as_this_turns_authority",
    ),
    (
        "H12 attempt/turn 级历史不再校验形状（旧 wire JSON 直接递给 core，抛无名的 ValueError）",
        AGENT_SERVICE_RESUME,
        "        try:\n            core_history_objects(raw)\n        except MigrationBlocked as blocked:",
        "        try:\n            pass\n        except MigrationBlocked as blocked:",
        "tests/agent_runtime/test_core_service_flow.py::test_a_stored_legacy_wire_history_is_not_handed_to_core_as_neutral_history",
    ),
    (
        "H13 迁移只重建「还在等」的批次，批准过但没落地的那几笔被抹掉（作者点过的批准没人负责）",
        RUNTIME_HISTORY,
        "    owed = unresolved + [row for row in approved_unlanded if row not in unresolved]",
        "    owed = list(unresolved)",
        "tests/agent_runtime/test_history_codec.py::test_an_approved_legacy_call_that_never_landed_is_still_owed",
    ),
    (
        "H16 临时凭据文件的私有性不再检查（别人也读得到的密钥文件也被当成「临时凭据」用）—— "
        "第六十一次跟着改了锚点：Windows 上判的是 DACL，旧的 `if mode & 0o077:` 那行已不在",
        CANARY,
        "        private, credential_check = _credential_file_is_private(path)",
        "        private, credential_check = True, \"H16：不查了\"",
        "tests/test_p10_provider_canary.py::test_a_loose_key_file_or_a_command_line_key_is_refused_before_any_request",
    ),
    (
        "H17 命令行明文密钥不再拒（凭据进 `ps`/shell history 也算一条可用路径）",
        CANARY,
        "    if args.api_key:",
        "    if False:",
        "tests/test_p10_provider_canary.py::test_a_loose_key_file_or_a_command_line_key_is_refused_before_any_request",
    ),
    (
        "H18 报告里不再声明凭据来源（日后有人把这条绿当成验收 4 的证据）",
        CANARY,
        '        "credential_source": credential_source,',
        '        "credential_source": "app-config",',
        "tests/test_p10_provider_canary.py::test_a_temporary_key_file_is_used_and_never_reaches_the_report",
    ),
    (
        "D4 同上但藏在函数体里（不在导入期执行，冷进程那层也看不见）",
        AGENT,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\n"
        "def _sneaky():\n    import importlib\n\n    return importlib.import_module('backend.story_state')\n",
        "tests/test_agent_core_boundaries.py::test_core_imports_no_application_storage_or_engine_symbols",
    ),
    (
        "W1 网关不再看取消标志（停止之后照样开写）",
        AGENT_TOOLS,
        "        if effectful and tool_context.is_cancelled is not None and tool_context.is_cancelled():",
        "        if False:",
        "tests/agent_runtime/test_fault_windows.py::test_a_durable_cancel_stops_an_unstarted_write_on_the_core_path",
    ),
    (
        "W2 取消被报成一次普通失败（作者据此会去重试同一笔）",
        AGENT_TOOLS,
        "            raise ToolCancelled(\"The Agent run was cancelled before this write started.\")",
        "            raise ToolRejected(\"The Agent run was cancelled before this write started.\")",
        "tests/agent_runtime/test_fault_windows.py::test_cancel_is_a_distinct_fact_from_a_failure_on_the_ledger",
    ),
    (
        "W3 取消把只读工具也拦了（配平工具结果、送回模型这条路被堵死）",
        AGENT_TOOLS,
        "        if effectful and tool_context.is_cancelled is not None and tool_context.is_cancelled():",
        "        if tool_context.is_cancelled is not None and tool_context.is_cancelled():",
        "tests/agent_runtime/test_fault_windows.py::test_a_cancelled_run_still_reads",
    ),
    (
        "W6 幂等短路不看参数指纹（复用 call id 的第二笔被吞）",
        AGENT_TOOLS,
        "    return f\"{session_id}:{turn_id}:{tool_call_id}:{_tool_args_hash(args)[:16]}\"",
        "    return f\"{session_id}:{turn_id}:{tool_call_id}\"",
        "tests/agent_runtime/test_fault_windows.py::test_a_changed_payload_on_a_reused_call_id_is_a_different_write",
    ),
    (
        "H1 未知 part_kind 被跳过而不是拒绝（历史静默变短）",
        RUNTIME_HISTORY,
        "            raise MigrationBlocked(\"unknown_part_kind\", f\"{kind or '(空)'}\")",
        "            dropped.append({\"field\": kind, \"reason\": \"变异：跳过\"})",
        "tests/agent_runtime/test_history_codec.py::test_an_unknown_part_kind_blocks_instead_of_guessing_a_role",
    ),
    (
        "H2 重试提示被当成成功的工具结果（§5.3 点名那条）",
        RUNTIME_HISTORY,
        "            is_error = part_kind == \"retry-prompt\" or str(part.get(\"outcome\") or \"success\") != \"success\"",
        "            is_error = str(part.get(\"outcome\") or \"success\") != \"success\"",
        "tests/agent_runtime/test_history_codec.py::test_a_retry_prompt_is_never_presented_as_a_successful_tool_result",
    ),
    (
        "H3 厂商报的 0 被改写成未知（计费与预算会算错）",
        RUNTIME_HISTORY,
        "        return value if isinstance(value, int) and not isinstance(value, bool) else None",
        "        return value if value else None",
        "tests/agent_runtime/test_history_codec.py::test_usage_zero_is_a_reported_zero_and_missing_is_none",
    ),
    (
        "H4 pending 批次不再产出（审批整批蒸发）",
        RUNTIME_HISTORY,
        "    if not owed and not any(pendings):",
        "    if True:",
        "tests/agent_runtime/test_history_codec.py::test_a_waiting_session_migrates_its_whole_pending_batch",
    ),
    (
        "H5 有交互却没批次时不再拒绝（未执行队列被当成空）",
        RUNTIME_HISTORY,
        "    if unresolved and not any(pendings):",
        "    if False:",
        "tests/agent_runtime/test_history_codec.py::test_a_pending_batch_without_reconstructable_args_is_blocked",
    ),
    (
        "H6 wire 专有字段不再记录（去掉了什么没人知道）",
        RUNTIME_HISTORY,
        "        for field_name in DROPPED_WIRE_FIELDS:",
        "        for field_name in ():",
        "tests/agent_runtime/test_history_codec.py::test_wire_only_fields_are_recorded_as_dropped_not_silently_removed",
    ),
    (
        "H7 过期审批被当成可续跑迁移",
        RUNTIME_HISTORY,
        "        if str(row.get(\"status\") or \"\") == \"expired\":",
        "        if str(row.get(\"status\") or \"\") == \"expired\" and False:",
        "tests/agent_runtime/test_history_codec.py::test_a_blocked_migration_reports_why_and_keeps_the_legacy_rows_readable",
    ),
    (
        "H8 字符串形状的 args 不再解析（真厂商形状下参数变空）",
        RUNTIME_HISTORY,
        "    return dict(parsed) if isinstance(parsed, Mapping) else {}",
        "    return {}",
        "tests/agent_runtime/test_history_codec.py::test_a_waiting_session_migrates_its_whole_pending_batch",
    ),
    (
        "H9 未记账的写不再拦（outcome_unknown 被迁成完成）",
        RUNTIME_HISTORY,
        "    assert_operations_safe(operations)",
        "    pass",
        "tests/agent_runtime/test_history_codec.py::test_an_unaccounted_mutation_blocks_the_migration",
    ),
    (
        "K1 会话引擎不再写一次即锁（被拒的换绑会改掉原值）",
        AGENT_STORE,
        "            if current and current != engine:",
        "            if False:",
        "tests/agent_runtime/test_history_store.py::test_engine_binding_is_write_once_and_refuses_a_switch",
    ),
    (
        "K2 任何字符串都能当引擎绑上去",
        AGENT_STORE,
        "        if engine not in self.KNOWN_ENGINES:",
        "        if False:",
        "tests/agent_runtime/test_history_store.py::test_only_the_two_known_engines_can_be_bound",
    ),
    (
        "K3 没变化也重写 envelope（updated_at 不再是对账凭据）",
        AGENT_STORE,
        "            if existing is not None and (\n                str(existing[\"payload_json\"]) == payload_json\n                and str(existing[\"status\"]) == status\n                and str(existing[\"reason\"]) == str(reason or \"\")\n            ):",
        "            if False:",
        "tests/agent_runtime/test_history_store.py::test_migrating_twice_writes_one_row_and_touches_nothing_the_second_time",
    ),
    (
        "K4 未知 envelope 状态能落库（切引擎时那一格没人管）",
        AGENT_STORE,
        "        if status not in HISTORY_ENVELOPE_STATUSES:",
        "        if False:",
        "tests/agent_runtime/test_history_store.py::test_an_envelope_carries_only_the_two_states_the_codec_can_prove",
    ),
    (
        "K5 envelope 的来路引擎可以写错",
        AGENT_STORE,
        "        if source_engine not in self.KNOWN_ENGINES or engine_id not in self.KNOWN_ENGINES:",
        "        if False:",
        "tests/agent_runtime/test_history_store.py::test_an_envelope_says_which_engine_it_came_from",
    ),
    (
        "K6 缺版本号的 envelope 也能落库（以后没人知道怎么迁）",
        AGENT_STORE,
        "        if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:\n            raise ValueError(\"envelope schema_version 必须是 >=1 的整数；缺版本号的 envelope 不可迁移\")",
        "        if False:\n            raise ValueError(\"变异：不该走到这里\")",
        "tests/agent_runtime/test_history_store.py::test_an_envelope_without_a_schema_version_cannot_be_migrated",
    ),
    (
        "K7 单个会话的阻塞把整批迁移带崩",
        RUNTIME_HISTORY,
        "        except MigrationBlocked as blocked:",
        "        except ZeroDivisionError as blocked:",
        "tests/agent_runtime/test_history_store.py::test_an_unaccounted_write_blocks_that_session_and_the_batch_continues",
    ),
    (
        "K8 没有旧状态的会话也被写了一行 envelope（伪造迁移记录）",
        RUNTIME_HISTORY,
        "    return bool(inputs.get(\"interactions\") or inputs.get(\"operations\"))",
        "    return True",
        "tests/agent_runtime/test_history_store.py::test_a_session_with_nothing_legacy_is_not_migrated",
    ),
    (
        "K9 外键级联不再带走 envelope（它要等清扫那一步才被删）",
        AGENT_STORE_SCHEMA,
        "                UNIQUE(project_id, session_id),\n                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE",
        "                UNIQUE(project_id, session_id)",
        "tests/test_agent_durability.py::test_agent_v2_rows_are_backed_up_and_removed_with_the_project",
    ),
    (
        "K11 项目清扫跳过未登记的表（删除报告不再覆盖新表；行仍被级联带走）",
        STORY_PROJECT_REPO,
        "            ordered_tables.extend(\n                table for table in tables if table not in ordered_tables\n            )",
        "            pass",
        "tests/test_agent_durability.py::test_agent_v2_rows_are_backed_up_and_removed_with_the_project",
    ),
    (
        "K10 envelope 没登记进备份清单（恢复后少一张表没人报）",
        STORY_BACKUP,
        # 备份计数现在按表名前缀动态枚举；「忘登记」等价于让这一格漏掉 envelope。
        '        for row in agent.execute(\n            "SELECT name FROM sqlite_master WHERE type = \'table\' ORDER BY name"\n        ).fetchall():\n            table = str(row[0])\n            if not table.startswith(("agent_", "agent_v2_")):\n                continue\n',
        '        for row in agent.execute(\n            "SELECT name FROM sqlite_master WHERE type = \'table\' ORDER BY name"\n        ).fetchall():\n            table = str(row[0])\n            if table == "agent_v2_history_envelopes":  # K10：新表没登记进备份计数\n                continue\n',
        "tests/test_agent_durability.py::test_agent_v2_rows_are_backed_up_and_removed_with_the_project",
    ),
    (
        "R1 没写过引擎也算绑过（新会话被当成旧会话，或反之）",
        RUNTIME_SELECTION,
        "    if bound:",
        "    if True:",
        "tests/agent_runtime/test_engine_selection.py::test_a_brand_new_session_is_decided_to_the_python_core",
    ),
    (
        "R2 不问旧状态就把会话判给新引擎",
        RUNTIME_SELECTION,
        "        if not has_legacy_state(store.migration_inputs(session_id)):",
        "        if True:",
        "tests/agent_runtime/test_engine_selection.py::test_an_unmigrated_legacy_session_is_asked_to_migrate_before_any_engine_runs",
    ),
    (
        "R3 判据自己另造一把尺子（只看有没有写操作）",
        RUNTIME_SELECTION,
        "        if not has_legacy_state(store.migration_inputs(session_id)):",
        "        if not bool(store.migration_inputs(session_id)[\"operations\"]):",
        "tests/agent_runtime/test_engine_selection.py::test_an_unmigrated_legacy_session_is_asked_to_migrate_before_any_engine_runs",
    ),
    (
        "R4 迁不动的会话也被交给新引擎（缺的审批当成没有）",
        RUNTIME_SELECTION,
        "    if str(envelope.get(\"status\") or \"\") == \"migrated\":",
        "    if True:",
        "tests/agent_runtime/test_engine_selection.py::test_a_blocked_migration_blocks_the_session_instead_of_inventing_an_engine",
    ),
    (
        "R5 读不动的 schema 版本照样放行",
        RUNTIME_SELECTION,
        "        if schema_version not in supported_schema_versions:",
        "        if False:",
        "tests/agent_runtime/test_engine_selection.py::test_a_newer_schema_version_blocks_instead_of_reading_it_lossily",
    ),
    (
        "R6 硬阻塞还是把会话派给了某个引擎",
        RUNTIME_SELECTION,
        "                action=\"blocked\",",
        "                action=\"run\",",
        "tests/agent_runtime/test_engine_selection.py::test_a_newer_schema_version_blocks_instead_of_reading_it_lossily",
    ),
    (
        "R7 判据顺手把会话绑走（问一次就改引擎）",
        RUNTIME_SELECTION,
        "    bound = store.bound_engine(session_id)",
        "    bound = store.bind_session_engine(session_id, engine=AGENT_CORE_ENGINE)[\"engine\"]",
        "tests/agent_runtime/test_engine_selection.py::test_deciding_writes_nothing",
    ),
    (
        "R8 绑定不再优先于 envelope：已绑 core 的会话会被一份旧迁移状态推翻",
        RUNTIME_SELECTION,
        "    if bound == AGENT_CORE_ENGINE:\n        return EngineDecision(engine=bound, action=\"run\", reason=\"bound\")",
        "    if False:\n        return EngineDecision(engine=bound, action=\"run\", reason=\"bound\")",
        "tests/agent_runtime/test_engine_selection.py::test_a_bound_core_session_keeps_running_even_when_its_envelope_disagrees",
    ),
    (
        "N1 「写完没核对」仍然算完成（守卫反过来只认真核对过的）",
        RUNTIME_RUNNER,
        "            and not face.loop_guard.verification_complete",
        "            and loop_guard.verification_complete",
        "tests/agent_runtime/test_core_runner.py::test_a_plan_that_wrote_without_re_reading_cannot_claim_done",
    ),
    (
        "N2 作者拒过的审批不再认账（同一张卡片反复弹）",
        AGENT_TOOLS,
        "                        if declined is not None:",
        "                        if False:",
        "tests/agent_runtime/test_core_runner.py::test_a_declined_approval_is_not_asked_again",
    ),
    (
        "N3 没批过的写在 core 路上被拒而不是挂起",
        AGENT_TOOLS,
        "            if authorization.requires_user_approval and confirmation_baseline is None:\n                if not binding or binding.get(\"status\") != \"resolved\":\n                    if tool_context.defer_unapproved:",
        "            if authorization.requires_user_approval and confirmation_baseline is None:\n                if not binding or binding.get(\"status\") != \"resolved\":\n                    if False:  # 变异：没批过的写不再挂起，被直接拒",
        "tests/agent_runtime/test_core_runner.py::test_an_unapproved_write_suspends_with_a_neutral_pending_batch",
    ),
    (
        "N4 挂起载荷不带参数（作者批准一个看不见的操作）",
        RUNTIME_TOOLS,
        "        metadata = {\"args\": dict(args or {}), **dict(deferred.metadata)}",
        "        metadata = dict(deferred.metadata)",
        "tests/agent_runtime/test_tool_gateway.py::test_a_deferred_call_suspends_instead_of_failing",
    ),
    (
        "N5 校验器补默认值，指纹与批准时不再是同一份",
        RUNTIME_TOOLS,
        "        return dict(args or {})",
        "        return definition.args_model.model_validate(dict(args or {})).model_dump(exclude_none=True)",
        "tests/agent_runtime/test_core_runner.py::test_validation_preserves_the_arguments_the_author_froze",
    ),
    (
        "N6 不数模型请求次数（usage 里的 requests 变成 0）",
        RUNTIME_RUNNER,
        "                    face.projector.note_request(message.usage)",
        "                    pass",
        "tests/agent_runtime/test_core_runner.py::test_usage_the_provider_never_reported_stays_unknown",
    ),
    (
        "N7 完成事件带空文本（作者看到「已完成」却没有答案）",
        RUNTIME_RUNNER,
        "                HarnessEvent(\"assistant_message_completed\", \"succeeded\", {\"text\": output})",
        "                HarnessEvent(\"assistant_message_completed\", \"succeeded\", {\"text\": \"\"})",
        "tests/agent_runtime/test_core_runner.py::test_a_plain_answer_projects_the_legacy_event_vocabulary",
    ),
    (
        "N8 计划事件改名（时间线上那一格从此没人写）",
        RUNTIME_RUNNER,
        "                \"execution_plan\",",
        "                \"execution_plan_v2\",",
        "tests/agent_runtime/test_core_runner.py::test_a_plain_answer_projects_the_legacy_event_vocabulary",
    ),
    (
        "N9 未核对的一回合照样报 usage（像跑完了一样）",
        RUNTIME_RUNNER,
        "                if projected.type == \"run_usage\":",
        "                if False:",
        "tests/agent_runtime/test_core_runner.py::test_a_plan_that_wrote_without_re_reading_cannot_claim_done",
    ),
    (
        "N10 中立 dict 直接喂进循环（续跑时 transcript 形状不对）",
        RUNTIME_RUNNER,
        "            messages.append(message_from_json(item))",
        "            messages.append(item)",
        "tests/agent_runtime/test_core_runner.py::test_history_that_arrives_as_neutral_dicts_is_read_back_as_core_messages",
    ),
    (
        "N11 provider 错误的终态被当成一次成功回答",
        RUNTIME_RUNNER,
        "        if terminal is not None and terminal.stop_reason is StopReason.ERROR:",
        "        if False:",
        "tests/agent_runtime/test_core_runner.py::test_a_provider_error_becomes_a_failed_outcome_without_an_answer",
    ),
    (
        "N12 取消的终态被当成一次成功回答",
        RUNTIME_RUNNER,
        "        if terminal is not None and terminal.stop_reason is StopReason.ABORTED:",
        "        if False:",
        "tests/agent_runtime/test_core_runner.py::test_a_cancelled_run_is_canceled_and_says_so",
    ),
    (
        "N13 runner 忘了声明「挂起语义」，未批的写退回拒绝路径",
        RUNTIME_RUNNER,
        "            defer_unapproved=True,",
        "            defer_unapproved=False,",
        "tests/agent_runtime/test_core_runner.py::test_an_unapproved_write_suspends_with_a_neutral_pending_batch",
    ),
    (
        "N14 事件全攒到回合结束才吐（浏览器要等整回合才看到第一个字）",
        RUNTIME_RUNNER,
        "                if projected.type == \"run_usage\":\n                    face.deferred_usage.append(projected)\n                    continue\n                await on_event(projected)",
        "                face.deferred_usage.append(projected)\n                continue",
        "tests/agent_runtime/test_core_runner.py::test_events_reach_the_browser_while_the_run_is_still_going",
    ),
    (
        "Q1 派单前不绑定引擎（失败那一回合还能被换引擎重跑）",
        AGENT_SERVICE_RESUME,
        "                store.bind_session_engine(session_id, engine=decision.bind)",
        "                pass",
        "tests/agent_runtime/test_core_service_flow.py::test_a_new_session_is_bound_to_the_python_core_and_stays_there",
    ),
    (
        "Q2 读不动的 envelope 被放过去（换个引擎绕开阻塞）",
        AGENT_SERVICE_RESUME,
        "        if decision.action == \"blocked\":",
        "        if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_a_session_with_an_unreadable_envelope_is_blocked_not_rehosted",
    ),
    (
        "Q3 续跑门永远不认账（批准之后那一笔永远不落）",
        AGENT_SERVICE_RESUME,
        "        return all(item.tool_call_id in resolved for item in checkpoint.pending_interactions)",
        "        return False",
        "tests/agent_runtime/test_core_service_flow.py::test_a_core_approval_round_trip_writes_once_and_resumes_on_the_same_engine",
    ),
    (
        # 靶子换过：作者点「拒绝」在装配阶段就结算成终态，走不到这条 except；能看见它的是
        # 「装配通过、执行时被网关拒绝」那一格（新用例，本轮实测变异 1 failed）。
        "Q4 续跑里被拒的那一笔把整回合炸掉，而不是回到模型",
        RUNTIME_CHECKPOINT,
        "        except (ToolArgsInvalid, ToolCancelled, ToolRejected) as settled:",
        "        except ZeroDivisionError as settled:",
        "tests/test_agent_p08_checkpoint.py::test_a_rejected_call_during_resume_becomes_an_error_result_for_the_model",
    ),
    (
        "Q5 被拒的一笔在 transcript 里成了成功结果（模型下一句就说写好了）",
        RESUME_MESSAGES,
        # 被拒的一笔是在 `assemble_resume_messages` 里被定成错误终结结果的；
        # runner 只是原样把那份 `ToolResultMessage` 交给模型，所以落锚点在这一层。
        '                details={"kind": "approval_denied", "interaction_id": str(interaction.get("interaction_id") or "")},\n                is_error=True,\n            )\n',
        '                details={"kind": "approval_denied", "interaction_id": str(interaction.get("interaction_id") or "")},\n                is_error=False,  # Q5：被拒的一笔在模型历史里成了成功\n            )\n',
        "tests/agent_runtime/test_core_service_flow.py::test_a_declined_approval_does_not_ask_the_author_twice",
    ),
    (
        "Q6 被拒的一笔在时间线上显示成成功（作者看到的与事实相反）",
        RUNTIME_RUNNER,
        # 被拒的一笔走的是 `resumed.replayed` 那一支的 ToolExecutionEnd（`message.tool_call_id`，
        # 不是 `call.id`）；这里把 is_error 恒置 False，事件就报成成功。
        '            await emit(\n                ToolExecutionEnd(\n                    tool_call_id=message.tool_call_id,\n                    tool_name=message.tool_name,\n                    result={"content": [{"type": "text", "text": text}], "details": dict(details)},\n                    is_error=bool(message.is_error),\n                )\n            )\n',
        '            await emit(\n                ToolExecutionEnd(\n                    tool_call_id=message.tool_call_id,\n                    tool_name=message.tool_name,\n                    result={"content": [{"type": "text", "text": text}], "details": dict(details)},\n                    is_error=False,  # Q6：被拒的一笔在时间线上成了成功\n                )\n            )\n',
        "tests/agent_runtime/test_core_service_flow.py::test_a_declined_approval_does_not_ask_the_author_twice",
    ),
    (
        "Q7 服务忘了把旧 harness 的指令递给 core（悄悄换上两句话默认）",
        AGENT_SERVICE_PREPARATION,
        "            instructions_for=endpoint.instructions,",
        "            # 变异：服务不把指令实现递给 core，于是换上两句话默认",
        "tests/agent_runtime/test_core_service_flow.py::test_the_core_run_does_not_ship_the_two_sentence_default_instructions",
    ),
    (
        "Q8 续跑执行的那几笔不上时间线（作者看不见落没落地）",
        RUNTIME_RUNNER,
        '            await emit(\n                ToolExecutionEnd(\n                    tool_call_id=call.id,\n                    tool_name=call.name,\n                    result=result,\n                    is_error=bool(result.get("is_error")),\n                )\n            )\n        for message in resumed.replayed:',
        '            await on_event(HarnessEvent("noop_settled", "running", {}))\n        for message in resumed.replayed:',
        "tests/test_agent_stub_provider.py::test_approving_a_card_after_a_configuration_change_never_dials_the_retired_one",
    ),
    (
        "Q9 把计数搬回授权之前（没发生的写也算一次写，收尾被门拦下）",
        AGENT_TOOLS,
        "            if (\n                _definition.name in {\"ask_story_direction\", \"draw_cards\"}",
        "            tool_context.loop_guard.before_call(\n                _definition.name, raw_args, mutating=_definition.access != 'read'\n            )\n            if (\n                _definition.name in {\"ask_story_direction\", \"draw_cards\"}",
        "tests/agent_runtime/test_core_service_flow.py::test_a_declined_approval_does_not_ask_the_author_twice",
    ),
    (
        "U2 会话列不作为历史来源（第二次提问看不见第一次的回答）",
        AGENT_SERVICE_RESUME,
        "                payload = self._readable_history(store, session_id, column, \"会话列里的历史\")",
        "                payload = []",
        "tests/test_agent_rebuild.py::test_service_carries_successful_session_history_into_the_next_turn",
    ),
    (
        "U3 把上一回合落库的那条 system 带进新回合（授权模式改了指令还是旧的）",
        AGENT_SERVICE_RESUME,
        "        return [item for item in payload if role_of(item) != \"system\"]",
        "        return list(payload)",
        "tests/test_agent_rebuild.py::test_service_carries_successful_session_history_into_the_next_turn",
    ),
    (
        "U4 core 不解析凭据（真实 provider 会 401，桩服务替你遮掉）",
        AGENT_SERVICE,
        "            api_key=endpoint[\"api_key\"],",
        "            api_key=\"\",",
        "tests/test_agent_stub_provider.py::test_the_core_engine_sends_the_resolved_credential",
    ),
    (
        "U5 配置不全也把请求发出去",
        MODEL_SETTINGS,
        "    if not base_url or not model or (not api_key and provider != \"local-openai\"):\n        raise ProviderUnavailable(\"模型服务设置不完整，请检查服务地址、模型名称和所需的 API 密钥。\")",
        "    if False:\n        raise ProviderUnavailable(\"模型服务设置不完整，请检查服务地址、模型名称和所需的 API 密钥。\")",
        "tests/test_agent_stub_provider.py::test_an_incomplete_provider_configuration_is_refused_without_inventing_an_answer",
    ),
    (
        "U6 没有正文的 core 回合被记成成功（空白完成回合）",
        AGENT_SERVICE_SETTLEMENT,
        "        if not final_text.strip():",
        "        if False:",
        "tests/test_agent_rebuild.py::test_a_core_run_with_no_final_text_is_not_marked_succeeded",
    ),
    (
        "V1 引擎说「被作者停下」不当取消处理",
        AGENT_SERVICE_STREAMING,
        "        if result.status == \"canceled\":\n            raise CoreRunCanceled()",
        "        if result.status == \"canceled\":\n            raise CoreRunFailed(\"agent_failed\", \"作者停止被当成失败\")",
        "tests/agent_runtime/test_core_service_flow.py::test_an_author_stop_on_a_core_turn_lands_as_canceled_once",
    ),
    (
        "V2 引擎报的失败码被丢掉（provider 故障落成模型说胡话）",
        AGENT_SERVICE_STREAMING,
        "        if result.status == \"failed\":",
        "        if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_a_core_failure_does_not_retry_on_the_old_engine",
    ),
    (
        "V3 投影器与 finalize 各写一条终态事件（时间线上两个结局）",
        AGENT_SERVICE_STREAMING,
        "        if event.type in {\"run_failed\", \"run_canceled\"}:",
        "        if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_a_core_failure_does_not_retry_on_the_old_engine",
    ),
    (
        "V4 失败码映射被摘掉，CoreRunFailed 落到 agent_failed",
        AGENT_SERVICE_SETTLEMENT,
        "        if isinstance(exc, CoreRunFailed):",
        "        if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_a_core_failure_does_not_retry_on_the_old_engine",
    ),
    (
        "X1 串行只靠工具作者自觉（忘了标的审批工具被并行跑）",
        RUNTIME_TOOLS,
        "                execution_mode=(\n                    \"sequential\" if (definition.sequential or definition.requires_approval) else None\n                ),",
        "                execution_mode=\"sequential\" if definition.sequential else None,",
        "tests/agent_runtime/test_tool_gateway.py::test_a_pause_capable_tool_is_sequential_even_if_its_registration_forgot_the_flag",
    ),
    (
        "X2 取消之后的批准不再被「这一回合没在等作者」挡住",
        AGENT_SERVICE_RESUME,
        "        if turn[\"status\"] != \"waiting_user\" or not pending or targets_another_batch:",
        "        if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_cancelling_a_suspended_core_batch_leaves_nothing_to_approve",
    ),
    (
        "Y2 旧 wire 形状没被认成「不是我的历史」，掉进未知 role 的崩溃",
        RUNTIME_HISTORY,
        "        if str(item.get(\"role\") or \"\") not in NEUTRAL_ROLES:",
        "        if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_an_old_session_continues_on_the_core_engine_after_dispatch_migrates_it",
    ),
    (
        "Y3 耗时锚点搬到工具投影之后（两引擎的 duration_ms 不再可比）",
        RUNTIME_RUNNER,
        '        projector = self.projector_factory()\n        author_prompt = prompt or ""\n        routing_prompt = _routing_prompt_for_retry(author_prompt, message_history)\n        history_evidence = (\n            ("current_author", "author_history_derived")\n            if author_prompt and routing_prompt != author_prompt\n            else ("current_author",) if author_prompt\n            else ("author_history_derived",) if routing_prompt\n            else ()\n        )\n        context, tools, exposure = await self._prepare_exposure(\n            context,\n            routing_prompt,\n            cancellation_token=cancellation_token,\n            history_evidence=history_evidence,',
        '        author_prompt = prompt or ""\n        routing_prompt = _routing_prompt_for_retry(author_prompt, message_history)\n        history_evidence = (\n            ("current_author", "author_history_derived")\n            if author_prompt and routing_prompt != author_prompt\n            else ("current_author",) if author_prompt\n            else ("author_history_derived",) if routing_prompt\n            else ()\n        )\n        context, tools, exposure = await self._prepare_exposure(\n            context,\n            routing_prompt,\n            cancellation_token=cancellation_token,\n            history_evidence=history_evidence,\n        projector = self.projector_factory()  # Y3：耗时锚点挪到工具投影之后',
        "tests/agent_runtime/test_core_runner.py::test_duration_ms_uses_the_same_anchor_as_the_old_harness",
    ),
    (
        "Y4 投影器不再把 text_delta 变成产品事件（浏览器只剩整段答案）",
        RUNTIME_PROJECTION,
        '            if frame_type == "text_delta":',
        '            if False:  # Y4',
        "tests/agent_runtime/test_core_service_flow.py::test_a_plain_answer_turn_puts_the_expected_event_sequence_on_the_wire",
    ),
    (
        "Z1 派单不再先迁：带旧原文的会话会撞上「本构建没有这个引擎」",
        AGENT_SERVICE_RESUME,
        "        if decision.action == \"migrate\":\n            migrate_sessions(store, only=session_id)",
        "        if False:\n            migrate_sessions(store, only=session_id)",
        "tests/agent_runtime/test_core_service_flow.py::test_an_old_session_continues_on_the_core_engine_after_dispatch_migrates_it",
    ),
    (
        "Z2 重绑不再检查目标引擎能不能跑：可以把会话绑回一个本构建没有的引擎",
        AGENT_STORE,
        "        if to_engine not in self.RUNNABLE_ENGINES:",
        "        if False:",
        "tests/agent_runtime/test_engine_selection.py::test_rebinding_to_an_engine_this_build_cannot_run_is_refused_by_name",
    ),
    (
        "Z3 恢复判据不再排除提问：作者答过的问题会被重放再问一遍",
        AGENT_SERVICE_RESUME,
        '        if any(str(item.get("kind") or "") not in {"question", "approval", "child_wait"} for item in rows):\n',
        '        if any(str(item.get("kind") or "") not in {"approval", "child_wait"} for item in rows):\n',
        "tests/agent_runtime/test_core_service_flow.py::test_a_question_answered_by_the_author_reopens_the_run_without_reasking",
    ),
    (
        "Z4 读不懂的历史列不再显式阻塞：会被当成「没有历史」静默忘掉",
        AGENT_SERVICE_RESUME,
        "            if not looks_like_legacy_wire_history(raw):",
        "            if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_an_unreadable_history_column_blocks_the_turn_instead_of_forgetting_it",
    ),
    (
        "Z5 已移除的模型引擎回到依赖清单",
        PYPROJECT,
        "    \"pydantic>=2.0.0\",\n",
        "    \"pydantic>=2.0.0\",\n    \"pydantic-ai-slim[openai]==2.43.0\",\n",
        "tests/test_agent_core_boundaries.py::test_removed_model_engine_is_not_a_declared_dependency",
    ),
    (
        "Z6 生产代码重新 import 已移除的模型引擎",
        HARNESS,
        "import re\nfrom dataclasses import dataclass, field",
        "import re\n\nfrom pydantic_ai.messages import TextPart  # noqa: F401 - 变异夹具：把旧引擎请回来\n\nfrom dataclasses import dataclass, field",
        "tests/test_agent_core_boundaries.py::test_no_production_module_imports_the_removed_model_engine",
    ),
    (
        "Z7 散文被当成机器可读的失败代码",
        RUNTIME_RUNNER,
        "            if not _MACHINE_CODE.fullmatch(code):",
        "            if False:",
        "tests/agent_runtime/test_core_service_flow.py::test_an_error_message_without_a_code_does_not_become_a_prose_code",
    ),
    (
        "Z8 轮数上限不再递给 core：循环没有边界（旧引擎 UsageLimits 那一格消失）",
        AGENT_SERVICE_PREPARATION,
        "            max_turns=endpoint.max_turns,",
        "            max_turns=None,",
        "tests/agent_runtime/test_core_service_flow.py::test_a_run_that_hits_the_turn_cap_fails_as_usage_limit_exceeded",
    ),
    (
        "Z9 网关不再把宿主的停止信号折成终止结果：熔断变成一次可重试的失败",
        RUNTIME_TOOLS,
        "    except (AgentLoopCircuitOpen, AgentPlanBudgetExceeded, AgentPlanPhaseViolation) as stop:",
        "    except ZeroDivisionError as stop:",
        "tests/agent_runtime/test_core_runner.py::test_a_host_stop_signal_ends_the_run_instead_of_becoming_a_retry",
    ),
    (
        "Z10 终态不看停止载荷：被熔断的一跑仍然报完成",
        RUNTIME_RUNNER,
        "        stopped = stop_run_payload(new_messages)",
        "        stopped = None",
        "tests/agent_runtime/test_core_runner.py::test_a_host_stop_signal_ends_the_run_instead_of_becoming_a_retry",
    ),
    (
        "Z11 429 不再单独分类：限流落到通用 provider_failed",
        PROVIDER,
        "    if status == 429:",
        "    if status == 418:",
        "tests/agent_runtime/test_provider_openai_compat.py::test_each_provider_failure_kind_keeps_its_own_machine_readable_code[429-body0-provider_rate_limited]",
    ),
    (
        "Z12 客户端身份三件不再上请求头",
        PROVIDER,
        "            **CLIENT_IDENTITY_HEADERS,\n",
        "",
        "tests/agent_runtime/test_provider_openai_compat.py::test_the_wire_carries_the_client_identity_headers",
    ),
    (
        "Z13 会话亲和头不再分品牌：所有 provider 都被塞 x-opencode-session",
        PROVIDER_OPENAI,
        "    if provider_name != \"opencode-go\":\n        return {}",
        "    if False:\n        return {}",
        "tests/agent_runtime/test_provider_openai_compat.py::test_a_brand_without_a_session_contract_gets_no_session_header",
    ),
    (
        "Z14 effort 为空时不再显式关思考：opencode-go 悄悄回到默认（开）",
        PROVIDER,
        "        if reasoning or capability_for(self.provider).reasoning_source == \"provider_specific\":",
        "        if reasoning:",
        "tests/agent_runtime/test_provider_openai_compat.py::test_opencode_go_disables_thinking_when_the_saved_effort_is_none",
    ),
    (
        "Z15 模型句柄不再带窗口与输出上限：max_tokens 从请求里消失",
        RUNTIME_RUNNER,
        "            model=self.model,",
        "            model=None,",
        "tests/agent_runtime/test_core_runner.py::test_the_author_output_reserve_reaches_the_model_request",
    ),
    (
        "Z16 full 模式不再解禁命令工具：可见性判定丢了那一格",
        AGENT_TOOLS,
        "            if not definition.model_visible and not command_enabled_by_full_access:",
        "            if not definition.model_visible:",
        "tests/test_agent_authorization.py::test_full_mode_exposes_only_the_hardened_command_tool",
    ),
    (
        "Z17 排队的回合不再比对配置漂移：按旧配置把请求发出去",
        MODEL_SETTINGS,
        "    if settings:\n        _refuse_if_provider_config_drifted(store, settings)",
        "    if False:\n        _refuse_if_provider_config_drifted(store, settings)",
        "tests/test_agent_release_hardening.py::test_a_queued_turn_refuses_to_run_under_a_changed_provider_configuration",
    ),
    (
        "MX1 移植清单里把一个四列符号表的判定格抹空（旧守卫看不见这一族）",
        PORT_MATRIX,
        '| `CompactionEntry` | type | `src/harness/session/types.ts:33` | 延后 |',
        '| `CompactionEntry` | type | `src/harness/session/types.ts:33` |  |',
        'tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition',
    ),
    (
        "MX2 判定列退回「临时判定」这个名字（列名自己声明未定）",
        PORT_MATRIX,
        '| 符号 | 值/类型 | 定义 file:line | 0.6.0 判定 | 判定依据 |',
        '| 符号 | 值/类型 | 定义 file:line | 临时判定 | 判定依据 |',
        'tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition',
    ),
    (
        "MX3 分支摘要第一行的依据退回悬空「同上」（它上方没有任何实质依据）",
        PORT_MATRIX,
        '| `BranchSummaryResult` | type | `src/harness/compaction/branch-summarization.ts:33` | **延后** | §1.1 compaction 行：分支摘要、完整分支导航延后 |',
        '| `BranchSummaryResult` | type | `src/harness/compaction/branch-summarization.ts:33` | **延后** | 同上 |',
        'tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition',
    ),
    (
        "MX4 文件块声明的例数与其逐条用例围栏不符（少列/多列一条都算）",
        PORT_MATRIX,
        '**`test/harness/execution-assistant.test.ts`** — 5 例 · 类别：harness runtime(assistant 执行) · 映射：— · 判定：**延后** · 依据：§1.1 agent-harness/runtime 行：只做语义映射',
        '**`test/harness/execution-assistant.test.ts`** — 6 例 · 类别：harness runtime(assistant 执行) · 映射：— · 判定：**延后** · 依据：§1.1 agent-harness/runtime 行：只做语义映射',
        'tests/test_agent_core_boundaries.py::test_port_matrix_maps_every_upstream_test_case',
    ),
    (
        "MX5 延后符号从本节引言里删掉（判定还在，但「偏差可解释」没了）",
        PORT_MATRIX,
        '`LaneConfiguration`、`LaneState`。0.6.0 不移植这些行为',
        '`LaneConfiguration`。0.6.0 不移植这些行为',
        'tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition',
    ),
    (
        "MX6 代码段里的裸 `|` 回到缺口表：那一行的判定值落到别的列上",
        PORT_MATRIX,
        '`grep -rniE "maxTurns\\|maxToolCalls\\|queueLimit" src`',
        '`grep -rniE "maxTurns|maxToolCalls\\|queueLimit" src`',
        'tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition',
    ),
    (
        "MX7 反向缺口块某一行的「计划缺口」被抹空（双向映射的另一半此前没有机器读过）",
        PORT_MATRIX,
        '| `test/agent.test.ts:962` `forwards sessionId to streamFunction options` | `sessionId` 是 provider 缓存亲和入参 | §4.1 的 AgentState 清单里没有 sessionId 位；§6.1 无落点 |',
        '| `test/agent.test.ts:962` `forwards sessionId to streamFunction options` | `sessionId` 是 provider 缓存亲和入参 |  |',
        "tests/test_agent_core_boundaries.py::test_port_matrix_maps_every_upstream_test_case",
    ),
    (
        "MX8 某一节的「判定分布」与自家表格不符（改了行没改汇总数）",
        PORT_MATRIX,
        '判定分布：不适用 36 · 宿主适配 1 · 延后 4',
        '判定分布：不适用 35 · 宿主适配 1 · 延后 4',
        "tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition",
    ),
    (
        "MX9 让 §1.8 的 chord 行与 §1.10 的镜像行给出不同判定（同一符号两个答案）",
        PORT_MATRIX,
        '| 导出符号 | 值/类型 | 定义 file:line | 0.6.0 判定 | 判定依据 |\n| --- | --- | --- | --- | --- |\n| `JsonValue` | type | `@earendil-works/chord:10` | **不适用** | P02 裁定（2026-09-22，契约范围 §2.1）：chord 这 11 个符号整体判**不适用**，且此判定不是复述 P01 的临时标记 —— `scripts/p01_core_closure.py` 实测 core 四个文件对 chord 的 import 为 0，取消与迟到回调 fencing 走**显式参数**：`backend.agent_core.cancellation#CancellationToken`（`run_id` 是迟到回调唯一能认出的身份），并禁用 `contextvars` 隐式传播（`tests/agent_core/test_cancellation.py` 钉住「令牌必须来自参数而非环境」）。上游这一族是 `harness/runtime/*` 的 Context 载体，Python 侧按裁定**不制造等价 Context 对象**。 `JsonValue` 同判：工具入参的形状校验由宿主注入的协议承担（`backend/agent_runtime/tools.py#validate` → `definition.args_model.model_validate`，计划 §78），不 import chord 的类型。 |\n',
        '| 导出符号 | 值/类型 | 定义 file:line | 0.6.0 判定 | 判定依据 |\n| --- | --- | --- | --- | --- |\n| `JsonValue` | type | `@earendil-works/chord:10` | **延后** | P02 裁定（2026-09-22，契约范围 §2.1）：chord 这 11 个符号整体判**延后**，且此判定不是复述 P01 的临时标记 —— `scripts/p01_core_closure.py` 实测 core 四个文件对 chord 的 import 为 0，取消与迟到回调 fencing 走**显式参数**：`backend.agent_core.cancellation#CancellationToken`（`run_id` 是迟到回调唯一能认出的身份），并禁用 `contextvars` 隐式传播（`tests/agent_core/test_cancellation.py` 钉住「令牌必须来自参数而非环境」）。上游这一族是 `harness/runtime/*` 的 Context 载体，Python 侧按裁定**不制造等价 Context 对象**。 `JsonValue` 同判：工具入参的形状校验由宿主注入的协议承担（`backend/agent_runtime/tools.py#validate` → `definition.args_model.model_validate`，计划 §78），不 import chord 的类型。 |\n',
        "tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition",
    ),
    (
        "MX10 §4.1 的全表面合计与逐符号表脱钩（改了行没改总数）",
        PORT_MATRIX,
        '| **全表面合计（按符号名去重）** | **619** | **202** | **416** | **43** | **186** | **68** | **322** |',
        '| **全表面合计（按符号名去重）** | **619** | **202** | **416** | **43** | **185** | **68** | **322** |',
        "tests/test_agent_core_boundaries.py::test_port_matrix_gives_every_row_a_final_disposition",
    ),
    (
        "MX11 注册新品牌时丢了默认模型这一格：半个品牌进表，设置页一选就 KeyError",
        MODEL_SETTINGS,
        '        if not checked_model:',
        '        if False:',
        'tests/agent_runtime/test_provider_registration.py::test_a_registration_that_fails_validation_leaves_no_half_enabled_brand',
    ),
    (
        "MX12 注册不再拒绝同名品牌：内置品牌的默认端点被静默改写",
        MODEL_SETTINGS,
        '        if normalized in PROVIDERS:',
        '        if False:',
        'tests/agent_runtime/test_provider_registration.py::test_a_duplicate_registration_is_refused_rather_than_silently_overwritten',
    ),
    (
        "MX13 回合不再把启用配置里的品牌递给注册面：新 Provider 永远选不中",
        AGENT_SERVICE,
        '            return self.stream_fn_factory(settings=settings, provider=provider, model=model)',
        '            return self.stream_fn_factory(settings=settings, provider="openai", model=model)',
        'tests/agent_runtime/test_provider_registration.py::test_a_new_provider_brand_is_admitted_by_registration_and_config_alone',
    ),
    (
        "MX14 端点解析只认写死的两个品牌：登记进来的品牌在配置那条路上永远选不中",
        MODEL_SETTINGS,
        '    if provider not in PROVIDER_DEFAULTS:',
        '    if provider not in {"openai", "deepseek"}:',
        'tests/agent_runtime/test_provider_registration.py::test_a_registered_brand_on_the_compatible_protocol_needs_no_injected_code',
    ),
    (
        "MX15 端点解析不再回传配置里的模型名：回合带着一个不是作者选的模型发请求",
        MODEL_SETTINGS,
        '        "model": model,\n        "base_url": base_url,',
        '        "model": "hardcoded-model",\n        "base_url": base_url,',
        'tests/agent_runtime/test_provider_registration.py::test_a_registered_brand_on_the_compatible_protocol_needs_no_injected_code',
    ),
    (
        "MX16 注册只落默认值表不落可选品牌集合：品牌存在于配置里却永远选不出来",
        MODEL_SETTINGS,
        '        PROVIDERS.add(normalized)',
        '        pass  # 少落一张表',
        'tests/agent_runtime/test_provider_registration.py::test_a_new_provider_brand_is_admitted_by_registration_and_config_alone',
    ),
    (
        'MX17 演示脚本不再按开关决定扩展集合：小说工具一直露脸，§8 第 2 条的「关掉小说」就没了',
        CORE_DEMO,
        '    enabled = tuple(extension.name for extension in EXTENSIONS) if with_novel else base_only()',
        '    enabled = tuple(extension.name for extension in EXTENSIONS)',
        'tests/agent_runtime/test_core_only_demo_script.py::test_the_standalone_script_completes_a_multi_turn_task_without_the_novel_extension',
    ),
    (
        'MX18 演示脚本不再拒绝小说工具：--with-novel 那一次也报成功，检查器成了永不红的绿灯',
        CORE_DEMO,
        '    if payload["novel_tools_visible_to_model"]:',
        '    if False:',
        'tests/agent_runtime/test_core_only_demo_script.py::test_the_script_fails_loudly_when_a_novel_tool_would_leak',
    ),
    (
        'MX19 演示计划里去掉第二次工具调用：只剩单轮，脚本与用例都不吭声',
        CORE_DEMO,
        '            _assistant_with_call("call-2", "list_directory", {}),\n            _final(',
        '            _final(',
        'tests/agent_runtime/test_core_only_demo_script.py::test_the_standalone_script_completes_a_multi_turn_task_without_the_novel_extension',
    ),
    (
        "MX20 投影把 thinking/工具增量也当文字外发：隐藏推理与厂商私有帧进公开 DTO",
        EVENT_PROJECTION,
        '                return self._queue_thinking(delta)',
        '                return [HarnessEvent("assistant_message_delta", "running", {"text_delta": str(frame)})]  # MX20',
        'tests/agent_runtime/test_public_dto_leak.py::test_a_successful_turn_exposes_author_thinking_but_no_raw_provider_content',
    ),
    (
        "MX21 终态失败消息把 api_key 拼进去：给作者读的错文成了凭据外漏口",
        RUNTIME_PROVIDER,
        '            error_message=_safe(provider_failure(code, message)),',
        '            error_message=_safe(provider_failure(code, f"{message} {self.api_key}")),',
        'tests/test_agent_stub_provider.py::test_an_http_provider_failure_reaches_the_author_as_a_code_and_a_chinese_sentence',
    ),
    (
        'MX22 跨树差分认不出「两侧其实是同一棵树」：旧数据恢复那条证据会自我确认',
        LEGACY_PROOF,
        '    if old.get("tree") == new.get("tree"):',
        '    if False:  # MX22',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_same_tree_read_twice_is_refused',
    ),
    (
        'MX23 旧侧不必是造库那棵树：基线换成任何一棵都收，「旧数据」三个字失去授权',
        LEGACY_PROOF,
        '    if old.get("tree") != old.get("seeded_by"):',
        '    if False:  # MX23',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_old_side_must_be_the_tree_that_wrote_the_vault',
    ),
    (
        'MX24 两棵树跑的桩条件不一致也照样比：比出来的「一致」什么都不是',
        LEGACY_PROOF,
        '    if old.get("conditions") != new.get("conditions"):',
        '    if False:  # MX24',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_drifted_conditions_are_refused',
    ),
    (
        'MX25 重发豁免不查 id 集合：整笔请求从旧库里消失也能当成「少一次重发」放过去',
        LEGACY_PROOF,
        '        if added or not removed or set(right) != set(left) or not pairing_clean:',
        '        if added or not removed or not pairing_clean:  # MX25',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_the_rerequest_allowance_only_covers_the_measured_shape',
    ),
    (
        'MX26 类型格的重发豁免绕过 id 配对这道门：那一笔到底落没落地没人看',
        LEGACY_PROOF,
        '        if not set(removed) <= allowed_removals or not pairing_clean:',
        '        if not set(removed) <= allowed_removals:  # MX26',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_the_rerequest_allowance_only_covers_the_measured_shape',
    ),
    (
        'MX27 允许规则只看重数不看顺序：事件序列换成倒序也算「两棵树一致」',
        LEGACY_PROOF,
        '    if path not in REREREQUEST_PATHS | DELTA_PATHS or (not added and not removed):\n        return None',
        '    if path not in REREREQUEST_PATHS | DELTA_PATHS:\n        return None\n    if not added and not removed:\n        return "重数相同（顺序不比）"  # MX27',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_the_rerequest_allowance_only_covers_the_measured_shape',
    ),
    (
        'MX28 id 配对三格永远算干净：豁免的那道门成了一句摆设',
        LEGACY_PROOF,
        '    return not any(pairing.get(key) for key in ("orphan_finished", "unanswered_requested", "finished_twice"))',
        '    return True  # MX28',
        'tests/agent_runtime/test_legacy_vault_comparator.py::test_the_rerequest_allowance_only_covers_the_measured_shape',
    ),
    (
        'MX29 文档声明的锚点基准被忽略：讲旧形状的历史锚点全按今天的工作树判，一夜之间 40 条假红',
        ANCHOR_CHECK,
        '    basis = declared.group(1) if declared else None',
        '    basis = None  # MX29',
        'tests/test_docs_anchor_check.py::test_a_declared_historical_basis_is_measured_against_that_commit',
    ),
    (
        'MX30 上游整包不核了：1234 条 `file.ts:NNN` 又回到「未 vendored 放行」，移植清单的行号再没人量',
        ANCHOR_CHECK,
        '    upstream = _lines_upstream(cited_file)\n    if upstream is None:\n        upstream = _resolves_upstream(cited_file, start, end or start, tokens)',
        '    upstream = None  # MX30 上游整包彻底不核',
        'tests/test_docs_anchor_check.py::test_upstream_cites_are_not_judged_against_a_same_named_local_file',
    ),
    (
        'MX31 逐格 `rev:path:line` 前缀不认：活文档里讲历史形状的那几条又变成「越界」',
        ANCHOR_CHECK,
        '    use_basis = per_cite_basis or basis',
        '    use_basis = basis  # MX31 逐格前缀不再覆盖基准',
        'tests/test_docs_anchor_check.py::test_a_per_cite_commit_prefix_overrides_the_worktree',
    ),
    (
        'MX32 文档引文档也去吃代码基准：`contracts.md:186` 被判成「旧树里没这份文件」',
        ANCHOR_CHECK,
        '    if cited_file.endswith(".md"):',
        '    if False:  # MX32',
        'tests/test_docs_anchor_check.py::test_a_document_cite_ignores_the_declared_code_basis',
    ),
    (
        'MX33 归属退化回整行取标识符：同一行另一个锚点的符号被算到这一格头上（假漂移的来源）',
        ANCHOR_CHECK,
        '        if best is not None:\n            buckets[best].add(token)',
        '        if best is not None:\n            for _b in range(len(buckets)):  # MX33 整行归属退化\n                buckets[_b].add(token)',
        'tests/test_docs_anchor_check.py::test_the_neighbouring_anchor_still_gets_its_own_symbol_checked',
    ),
    (
        'MX34 「谁验证了谁」这一遍被去掉：同一行里另一个锚点已经对上的符号，回头把这一格判成漂移',
        ANCHOR_CHECK,
        '            convicting = [token for token in sorted(own_per_anchor[index])\n'
        '                              if token not in satisfied and token not in symbol_subjects]',
        '            convicting = sorted(own_per_anchor[index])  # MX34',
        'tests/test_docs_anchor_check.py::test_a_symbol_already_verified_by_one_cite_cannot_convict_another',
    ),
    (
        'MX35 一个名字在文件里有几十处定义也能定罪：`requires_approval` 之类会把对的行号判成错',
        ANCHOR_CHECK,
        '        if len(hits) > 2:\n            continue',
        '        if len(hits) > 200:\n            continue  # MX35',
        'tests/test_docs_anchor_check.py::test_a_word_defined_everywhere_cannot_convict_a_line_number',
    ),
    (
        'MX36 验证集合被写成「整行全收」：任何符号只要在同行别处对得上就免罪，判据失去牙',
        ANCHOR_CHECK,
        '                    satisfied.add(token)',
        '                    satisfied.update(all_tokens)  # MX36',
        'tests/test_docs_anchor_check.py::test_the_neighbouring_anchor_still_gets_its_own_symbol_checked',
    ),
    (
        'MX37 上游多份同名时改成「取第一份」：49 格真歧义会被冒充成验过',
        ANCHOR_CHECK,
        '    if len(good) == 1:\n        root, path, lines = good[0]',
        '    if True:  # MX37\n        root, path, lines = good[0] if good else cands[0]',
        'tests/test_docs_anchor_check.py::test_only_one_candidate_verifying_is_a_real_check_not_a_guess',
    ),
    (
        'MX38 去掉裸名的本地兜底：本工程 `agentStream.ts` 这种上游没有的文件被判「未 vendored」',
        ANCHOR_CHECK,
        '    if bare:\n        local = resolve(cited_file)',
        '    if False:  # MX38\n        local = resolve(cited_file)',
        'tests/test_docs_anchor_check.py::test_a_bare_local_frontend_file_is_not_routed_to_the_reference_tree',
    ),
    (
        'MX39 本地精确路径抢在整包之前：裸写 `package.json:6` 又被本工程 5 行的根清单顶掉',
        ANCHOR_CHECK,
        '    if exact.is_file() and not bare:',
        '    if exact.is_file():  # MX39',
        'tests/test_docs_anchor_check.py::test_a_bare_package_json_cite_is_the_upstream_package_not_our_frontend_one',
    ),
    (
        'MX40 导入/导出注册位不再算正面证据：移植清单那 662 格「从哪行进来的」又退回无从判断',
        ANCHOR_CHECK,
        '                checked.append(f"{token}(注册位)")',
        '                pass  # MX40',
        'tests/test_docs_anchor_check.py::test_an_import_site_is_verified_as_a_registration_not_a_definition',
    ),
    (
        'MX41 注册位被拿去当反面证据：一条 import 里的几十个名字会诬陷同一行别格的锚点（实测 108 条假红）',
        ANCHOR_CHECK,
        '                checked.append(f"{token}(注册位)")\n            elif token in own and any(',
        '                checked.append(f"{token}(注册位)")\n            elif sites:\n                drifted.append(f"{token} 的导入/导出位在 :{sites[0]}")  # MX41\n            elif token in own and any(',
        'tests/test_docs_anchor_check.py::test_an_import_site_is_positive_evidence_only',
    ),
    (
        'MX42 ask 模式不再要求作者批准：写工具直接放行，验收 3 的「作者审批」整面失效',
        REPO / "backend/agent_authorization.py",
        '        return ToolAuthorization(normalized, False, True, "author_approval_required")',
        '        return ToolAuthorization(normalized, True, False, "author_approval_required")  # MX42',
        'tests/test_agent_authorization.py::test_authorization_modes_have_server_owned_tool_decisions',
    ),
    (
        'MX43 授权模式 PATCH 收下但不落地：界面切到「自动执行」，服务端记的还是旧值',
        AGENT_SERVICE,
        'store.update_session_authorization_mode(session_id, normalize_authorization_mode(mode))',
        'store.update_session_authorization_mode(session_id, normalize_authorization_mode(None))  # MX43',
        'tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped',
    ),
    (
        'MX44 auto 档不再自动执行低风险 propose：作者调档没用，每一笔还是要批',
        REPO / "backend/agent_authorization.py",
        '        return ToolAuthorization(normalized, True, False, "author_project_grant")',
        '        return ToolAuthorization(normalized, False, True, "author_project_grant")  # MX44',
        'tests/test_agent_authorization.py::test_auto_mode_does_not_create_a_waiting_review_interaction',
    ),
    (
        'MX45 作者点重试不再带当前配置：失败回合那份退休快照被原样重放，配置一改就再也重试不动',
        AGENT_SERVICE_RESUME,
        '        retry_attempt = store.create_retry_attempt(\n            turn_id,\n            trigger=retry_trigger,\n            retry_config=self._provider_snapshot(project_id),\n        )\n',
        '        retry_attempt = store.create_retry_attempt(\n            turn_id,\n            trigger=retry_trigger,\n        )\n',
        'tests/test_agent_durability.py::test_retry_after_a_changed_provider_configuration_dials_the_current_one',
    ),
    (
        'MX46 存储层收下 retry_config 却不合并：服务层刷了等于没刷',
        AGENT_STORE_ATTEMPTS,
        'config.update(dict(retry_config or {}))',
        'retry_config = None  # MX46：收下但不合并\n            config.update(dict(retry_config or {}))',
        'tests/test_agent_durability.py::test_retry_after_a_changed_provider_configuration_dials_the_current_one',
    ),
    (
        'MX47 重试只换 attempt 的 config、不抬回合行的 model：运行参数按旧、设置按新的分裂',
        AGENT_STORE_ATTEMPTS,
        'str(config.get("model") or turn["model"] or ""),',
        'str(turn["model"] or ""),  # MX47',
        'tests/test_agent_durability.py::test_retry_after_a_changed_provider_configuration_dials_the_current_one',
    ),
    (
        'MX48 批准续跑改成按「现在的」配置发出去：一个回合的半途偷偷换了设置，作者会看到批准过的东西被另一份配置执行',
        AGENT_STORE_INTERACTIONS,
        '        base_history = _json(previous_attempt["result_history_json"] if previous_attempt else "[]", [])\n'
        '        config = _json(previous_attempt["config_json"] if previous_attempt else "{}", {})',
        '        base_history = _json(previous_attempt["result_history_json"] if previous_attempt else "[]", [])\n'
        '        config = {}  # MX48：不再带这份快照，续跑于是按 live 设置发出去',
        # 这一条的靶子换过：`config = {}` 在样本用例（卡挂着时换了配置）里与未变异**语义等价**
        # —— 两侧都会因指纹不匹配而拒绝恢复，所以那条用例看不出差别。真正能看见它的是
        # 「配置没变的普通批准续跑」：丢掉冻结快照会让这次恢复被拒。
        'tests/agent_runtime/test_core_service_flow.py::test_a_core_approval_round_trip_writes_once_and_resumes_on_the_same_engine',
    ),
    (
        'MX49 重试那格的允许规则变成无条件放行：旧树那一侧根本不是登记过的形状也照样被放行',
        CONTRACT_PROBE,
        """    return (
        a.get("first_turn_failed") is True""",
        """    return True  # MX49：整段放行
    return (
        a.get("first_turn_failed") is True""",
        'tests/agent_runtime/test_contract_probe_guard.py::test_an_old_side_that_is_not_the_registered_shape_is_refused',
    ),
    (
        'MX50 撤掉那把绝对判据：两棵树都做不到时差分同形、0 条差异，只看差分的门会绿着放过',
        CONTRACT_PROBE,
        '    if recovered is not True:',
        '    if recovered is not True and False:  # MX50',
        'tests/agent_runtime/test_contract_probe_guard.py::test_both_sides_broken_does_not_go_green',
    ),
    (
        'MX51 两侧报告不再核对探针自身的字节：比的是量具自己被改过的那一版',
        CONTRACT_PROBE,
        '    if old_probe != new_probe:',
        '    if old_probe != new_probe and False:  # MX51',
        'tests/agent_runtime/test_contract_probe_guard.py::test_the_two_sides_must_have_been_measured_by_the_same_probe_bytes',
    ),
    (
        'MX54 批次算账退回按回合算：上一个 attempt 留下的过期行把这一 attempt 的合法批准否掉',
        AGENT_STORE_INTERACTIONS,
        '            batch_attempt = str(interaction.get("attempt_id") or "")',
        '            batch_attempt = ""  # MX54：退回 turn 范围',
        'tests/test_agent_durability.py::test_a_fresh_approval_is_not_poisoned_by_an_expired_row_of_an_earlier_attempt',
    ),
    (
        'MX55 重试不再改写「没答复的那一笔」：挂起占位以已回答的形状进入重试那一跑，回合可以什么都不做就报成功',
        AGENT_STORE_ATTEMPTS,
        '                base_history_value, {str(row["tool_call_id"]) for row in unanswered_rows}',
        '                base_history_value, set()  # MX55：什么都不改写',
        'tests/test_agent_durability.py::test_retry_does_not_replay_an_unanswered_approval_as_an_answer',
    ),
    (
        'MX56 批次账退回按回合算（canceled 那一支）：上一 attempt 的取消行把这一 attempt 的批准挡掉',
        AGENT_STORE_INTERACTIONS,
        '            batch_attempt = str(interaction.get("attempt_id") or "")',
        '            batch_attempt = ""  # MX56：同一条范围判据，canceled 那一支',
        'tests/test_agent_durability.py::test_a_fresh_approval_is_not_poisoned_by_a_canceled_row_of_an_earlier_attempt',
    ),
    (
        'MX57 批次账退回按回合算（stale 那一支）：上一 attempt 的过期预览把这一 attempt 的批准挡掉',
        AGENT_STORE_INTERACTIONS,
        '            batch_attempt = str(interaction.get("attempt_id") or "")',
        '            batch_attempt = ""  # MX57：同一条范围判据，stale 那一支',
        'tests/test_agent_durability.py::test_a_fresh_approval_is_not_poisoned_by_a_stale_row_of_an_earlier_attempt',
    ),
    (
        'MX58 审批过期那格的允许规则变成无条件放行：旧树连「过期收口」都没发生也照样被放行',
        CONTRACT_PROBE,
        '    return (\n        a.get("rows_poked") == 1',
        '    return True  # MX58：整段放行\n    return (\n        a.get("rows_poked") == 1',
        'tests/agent_runtime/test_contract_probe_guard.py::test_an_expiry_side_that_missed_the_shared_premise_is_not_allowed',
    ),
    (
        'MX59 撤掉过期那格的绝对判据：两棵树都做不到时差分同形、0 条差异，只看差分的门会绿着放过',
        CONTRACT_PROBE,
        '    if reapproved is not True:',
        '    if reapproved is not True and False:  # MX59',
        'tests/agent_runtime/test_contract_probe_guard.py::test_an_expiry_that_regresses_is_caught_by_the_absolute_verdict',
    ),
    (
        'MX60 过期那格只认点名的格名、不认子树：`after_expiry.status` 这一格根本进不了允许判据，前提检查成了死代码',
        CONTRACT_PROBE,
        '    return path.split(".", 1)[0] in _EXPIRY_PATHS',
        '    return path in _EXPIRY_PATHS  # MX60：子树不再同进同退',
        'tests/agent_runtime/test_contract_probe_guard.py::test_an_expiry_side_that_missed_the_shared_premise_is_not_allowed',
    ),
    (
        'MX61 过期那格不再要求「请求次数只许变多」：新树修完连模型都不叫了，也被登记成修复的连带结果',
        CONTRACT_PROBE,
        '        and b_calls >= a_calls',
        '        and True  # MX61：次数差的方向不看',
        'tests/agent_runtime/test_contract_probe_guard.py::test_an_expiry_that_stops_calling_the_model_is_not_registered_as_a_fix',
    ),
    (
        'MX62 撤掉锚点尺子的「行内含名」那一档：调用行 / 语句行 / 使用行重新整档落回「无从判断」，覆盖率倒退成自认看不见',
        ANCHOR_CHECK,
        '            elif token in own and any(re.search(rf"\\b{re.escape(token)}\\b", line) for line in lines[start - 1:stop]):',
        '            if False:  # MX62：这一档整个关掉',
        'tests/test_docs_anchor_check.py::test_a_name_only_used_in_the_file_still_verifies_the_line_it_sits_on',
    ),
    (
        'MX63 「行内含名」放宽成「文件里出现过」：指错行也照样绿，这一档的牙口全丢',
        ANCHOR_CHECK,
        '            elif token in own and any(re.search(rf"\\b{re.escape(token)}\\b", line) for line in lines[start - 1:stop]):',
        '            if token in own and any(re.search(rf"\\b{re.escape(token)}\\b", line) for line in lines):  # MX63：整文件放行',
        'tests/test_docs_anchor_check.py::test_a_used_name_elsewhere_in_the_file_is_not_evidence_for_this_line',
    ),    (
        'MX64 撤掉「作者拒绝」那一格的绝对判据：两棵树都把拒掉的笔画进效果面时，只看差形会 0 条意外',
        CONTRACT_PROBE,
        '    if denied is not True:',
        '    if denied is not True and False:  # MX64',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_denial_that_still_leaves_a_trace_is_caught_by_the_absolute_verdict',
    ),
    (
        'MX65 部分采集的报告不再被拒收：拿一个 `--only deny` 的形状当整棵树没退化的证据',
        CONTRACT_PROBE,
        '    if partial:',
        '    if partial and False:  # MX65',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_report_that_only_ran_some_scenarios_is_refused',
    ),
    (
        'MX66 作者拒绝那一格的允许规则变成无条件放行：新树没把拒绝记下来也照样算「登记过的差」',
        CONTRACT_PROBE,
        '    return (\n        a.get("denial_respected") is True',
        '    return True  # MX66：整段放行\n    return (\n        a.get("denial_respected") is True',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_deny_difference_that_is_not_one_of_the_two_registered_facts_is_refused',
    ),
    (
        'MX67 提前结束不再点名：那一格后面的格子全部缺失，比对端把它报成一串「新树少了这些状态」的退化',
        CONTRACT_PROBE,
        '        if a.get("harness_note") or b.get("harness_note"):',
        '        if (a.get("harness_note") or b.get("harness_note")) and False:  # MX67：不点名',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_scenario_that_ended_early_is_reported_as_not_measured',
    ),
    (
        'MX68 撤掉「第二念不许翻案」的绝对判据：两棵树都把拒掉的笔画出去时，差分同形、只看差分的门会绿着放过',
        CONTRACT_PROBE,
        '    if thought is not True:',
        '    if thought is not True and False:  # MX68',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_second_thought_that_reopens_a_refused_batch_is_caught_by_the_absolute_verdict',
    ),
    (
        'MX69 第二念那一格的允许规则变成无条件放行：新树续跑少发 / 多发都没人在看，「批准被拒在门外」也不再是前提',
        CONTRACT_PROBE,
        '    return (\n        a.get("second_thought_cannot_execute") is True',
        '    return True  # MX69：整段放行\n    return (\n        a.get("second_thought_cannot_execute") is True',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_second_thought_side_that_stops_calling_the_model_is_not_registered',
    ),
    (
        'MX70 关掉「公开 DTO 里没有 core 外壳」这一判据：两棵树都泄漏时，§8 第 3 条最后那句就没有任何证据了',
        CONTRACT_PROBE,
        'def _shell_leaks(node: Any, trail: str = "") -> list[str]:',
        'def _shell_leaks(node: Any, trail: str = "") -> list[str]:  # MX70\n    return []',
        'tests/agent_runtime/test_contract_probe_guard.py::test_a_provider_shell_in_a_public_payload_is_caught_even_when_the_old_tree_is_clean',
    ),
    (
        'MX71 符号查不到时退成「无从判断」：符号引用等于白写，门照样绿，记录里却指着一个不存在的东西',
        ANCHOR_CHECK,
        '    if not hits:\n        return "符号不存在", f"{where}{at} 在这份文件里找不到定义（{basis_note}）"',
        '    if not hits:\n        return "无从判断", f"{where}{at} 查不到（MX71 退档）"',
        'tests/test_docs_anchor_check.py::test_a_symbol_that_is_not_there_is_a_defect_not_an_unknowable',
    ),
    (
        'MX72 多处定义当唯一：`#artifact_version` 静默取第一处，「符号引用」就冒充了「已核对」',
        ANCHOR_CHECK,
        '    if len(hits) > 1:\n        return "符号多处定义", (f"{where}{at} 有 {len(hits)} 处{what}（第 {listed} 行），"',
        '    if False:  # MX72：多定义当唯一\n        return "符号多处定义", (f"{where}{at} 有 {len(hits)} 处{what}（第 {listed} 行），"',
        'tests/test_docs_anchor_check.py::test_a_multiply_defined_symbol_must_say_which_occurrence',
    ),
    (
        'MX73 符号引用只量工作树：文档声明了基准也当没看见，旧树里成立的符号全变成缺陷',
        ANCHOR_CHECK,
        '    lines, where, basis_note = _tree_for(cited_file, 1, None, [symbol], basis, per_cite_basis, at)',
        '    lines, where, basis_note = _tree_for(cited_file, 1, None, [symbol], None, None, at)  # MX73',
        'tests/test_docs_anchor_check.py::test_a_symbol_cite_is_measured_against_the_tree_the_doc_declares',
    ),
    (
        'MX74 不印当前行号：符号引用变成自我认证，没有人能核对它指的是不是那个东西',
        ANCHOR_CHECK,
        '    return "OK", f"{where}{at}({tier}) 现在在第 {hits[0]} 行（{basis_note}）"',
        '    return "OK", f"{where}{at}({tier}) 成立（{basis_note}）"  # MX74：不印行号',
        'tests/test_docs_anchor_check.py::test_a_symbol_cite_prints_the_live_line_instead_of_a_rotted_one',
    ),
    (
        'MX75 符号引用的主语被拿去判行号：同一行那个写错的行号会被它诬陷（假红，同 MX34 一族）',
        ANCHOR_CHECK,
        '                convicting = [token for token in sorted(own_per_anchor[index])\n'
        '                              if token not in satisfied and token not in symbol_subjects]',
        '                convicting = [token for token in sorted(own_per_anchor[index])\n'
        '                              if token not in satisfied]  # MX75',
        'tests/test_docs_anchor_check.py::test_a_symbol_with_its_own_cite_cannot_convict_a_line_cite_on_the_same_line',
    ),
    (
        'MX76 pytest 节点名 `path::symbol` 不认：文档里 25 条这种引用退回「尺子看不见」，7 条 stale 重新隐身',
        ANCHOR_CHECK,
        '    r"(?:#|::)(?![Ll]\\d+\\b)(?P<symbol>[A-Za-z_][A-Za-z0-9_]{2,})(?::(?P<occ>\\d{1,3}))?"',
        '    r"#(?![Ll]\\d+\\b)(?P<symbol>[A-Za-z_][A-Za-z0-9_]{2,})(?::(?P<occ>\\d{1,3}))?"  # MX76',
        'tests/test_docs_anchor_check.py::test_a_pytest_node_id_is_a_symbol_cite_too',
    ),
    (
        'MX77 去掉 `#L305` 那一格守卫：GitHub 的行锚点被当成代码符号查，参考锁定那份文档一夜之间全是假红',
        ANCHOR_CHECK,
        '    r"(?:#|::)(?![Ll]\\d+\\b)(?P<symbol>[A-Za-z_][A-Za-z0-9_]{2,})(?::(?P<occ>\\d{1,3}))?"',
        '    r"(?:#|::)(?P<symbol>[A-Za-z_][A-Za-z0-9_]{2,})(?::(?P<occ>\\d{1,3}))?"  # MX77',
        'tests/test_docs_anchor_check.py::test_an_url_line_anchor_and_a_doc_heading_are_not_read_as_symbol_cites',
    ),
    (
        'MX78 「名字在文件里出现过」当定义：符号引用的行号从此指到注释与命令行上，还照样印得像证据',
        ANCHOR_CHECK,
        '    hits = [i + 1 for i, row in enumerate(lines) if _definition_pattern(symbol).search(row)]',
        '    hits = [i + 1 for i, row in enumerate(lines) if symbol in row]  # MX78：出现即定义',
        'tests/test_docs_anchor_check.py::test_a_multiply_defined_symbol_must_say_which_occurrence',
    ),
    (
        'MX79 逗号续写退回只认斜杠：语料里 83 格第二个行号又重新隐身，一条引用只验一半',
        ANCHOR_CHECK,
        'TRAILING_RE = re.compile(r"^[/,，]\\s*[:：]?\\s*(?P<start>\\d{1,5})(?:\\s*[-–]\\s*(?P<end>\\d{1,5}))?")',
        'TRAILING_RE = re.compile(r"^/(?P<start>\\d{1,5})(?:\\s*[-–]\\s*(?P<end>\\d{1,5}))?")  # MX79',
        'tests/test_docs_anchor_check.py::test_a_comma_continuation_is_measured_as_its_own_cell',
    ),
    (
        'MX80 续写链只走一步：`x.py:3006/3018/3143` 的第三段又没人量了',
        ANCHOR_CHECK,
        '        while True:\n            cont = TRAILING_RE.match(text[at:])',
        '        for _once in range(1):  # MX80：只认第一个续写\n            cont = TRAILING_RE.match(text[at:])',
        'tests/test_docs_anchor_check.py::test_a_three_way_continuation_is_three_cells_not_one',
    ),
    (
        'MX81 中文逗号不吃：文档里「:478，500」这种写法仍然看不见',
        ANCHOR_CHECK,
        'TRAILING_RE = re.compile(r"^[/,，]\\s*[:：]?\\s*(?P<start>\\d{1,5})(?:\\s*[-–]\\s*(?P<end>\\d{1,5}))?")',
        'TRAILING_RE = re.compile(r"^[/,]\\s*[:：]?\\s*(?P<start>\\d{1,5})(?:\\s*[-–]\\s*(?P<end>\\d{1,5}))?")  # MX81',
        'tests/test_docs_anchor_check.py::test_a_three_way_continuation_is_three_cells_not_one',
    ),
    (
        'MX82 链上的字符坐标仍按第一个锚点末尾算：第三格的位置落回第二格里，主语归属错格（本轮修掉的旧 bug）',
        ANCHOR_CHECK,
        '            extra.append(Spot(at + cont.start(), at + cont.end(), spot.cited, int(cont.group("start")),',
        '            extra.append(Spot(spot.end + cont.start(), spot.end + cont.end(), spot.cited, int(cont.group("start")),  # MX82',
        'tests/test_docs_anchor_check.py::test_a_three_way_continuation_is_three_cells_not_one',
    ),
    (
        'MX83 安静阈值退回「与核数同量级」：10 核机器上 load1=9.9 又算窗口安静，§3.1 那条要求重新变成手写承诺',
        P06_PERF,
        '    return min(2.0, cores / 4)',
        '    return float(cores)  # MX83：阈值退化成核数',
        'tests/test_p06_quiet_window.py::test_the_old_gate_is_loose_on_purpose_and_the_new_threshold_is_not',
    ),
    (
        'MX84 窗口判定只看跑前那一次：中途有人起一次编译就再也看不见，而这正是「安静窗口」要挡的东西',
        P06_PERF,
        '    peak = max(samples) if samples else None',
        '    peak = samples[0] if samples else None  # MX84：只看第一次采样',
        'tests/test_p06_quiet_window.py::test_the_window_is_judged_on_the_peak_over_every_sample_not_the_first_one',
    ),
    (
        'MX85 阈值写错时静默退回默认：操作者以为自己设了一道门，实际跑的是另一道',
        P06_PERF,
        '        except ValueError:\n            return None',
        '        except ValueError:\n            return min(2.0, cores / 4)  # MX85：误配退回默认',
        'tests/test_p06_quiet_window.py::test_a_misconfigured_threshold_refuses_instead_of_silently_using_the_default',
    ),
    (
        'MX86 窗口不安静也照样发布：样本落盘却没有「这份不作判定」的自证，负载下的数字会被人当基线用',
        P06_PERF,
        '    elif not quiet["ok"]:\n        report["verdict_withheld"] = (f"环境阻塞：窗口内峰值负载 {quiet[\'peak_load1\']} "',
        '    elif False:  # MX86：不安静也发布\n        report["verdict_withheld"] = (f"环境阻塞：窗口内峰值负载 {quiet[\'peak_load1\']} "',
        'tests/test_p06_quiet_window.py::test_a_noisy_window_withholds_the_numbers_instead_of_publishing_verdicts',
    ),
    (
        'MX87 「export class」不算定义：TS 那边一处真定义被尺子判成「符号不存在」，假红会逼我把好引用改坏',
        ANCHOR_CHECK,
        r'        rf"|^\s*export\s+(?:default\s+)?(?:abstract\s+|declare\s+)?class\s+{re.escape(token)}\b"',
        r'        rf"|^\s*exportNOTTHERE\s+(?:default\s+)?(?:abstract\s+|declare\s+)??class\s+{re.escape(token)}\b"  # MX87：整臂失效（改可选组是等价变异）',
        'tests/test_docs_anchor_check.py::test_an_exported_ts_class_counts_as_a_definition',
    ),
    (
        'MX88 撤掉再导出位那一臂：移植清单里「这个名字从哪行进来的」那种符号引用重新变成缺陷（假红）',
        ANCHOR_CHECK,
        '        hits = _registration_sites(lines, symbol)\n        tier, what = "符号注册位", "再导出/导入位"',
        '        tier = "符号位"  # MX88：不看再导出位\n        tier, what = "符号位", "定义"',
        'tests/test_docs_anchor_check.py::test_a_barrel_reexport_is_a_registration_not_a_definition',
    ),
    (
        'MX89 让注册位盖过定义：符号引用从此优先指到 import 行上，「已核对定义」这句是假的',
        ANCHOR_CHECK,
        '    if not hits:\n        # 只看定义会漏掉 barrel',
        '    if True:  # MX89：注册位优先，定义反而不看\n        # 只看定义会漏掉 barrel',
        'tests/test_docs_anchor_check.py::test_a_symbol_cite_prints_the_live_line_instead_of_a_rotted_one',
    ),
    (
        'MX90 「调用处」重新接受注释：一句散文里提过这个名字，就能把写错的行号判成绿',
        ANCHOR_CHECK,
        '    return bool(_COMMENT_ONLY_RE.match(line))',
        '    return False  # MX90：注释也当代码行',
        'tests/test_docs_anchor_check.py::test_a_comment_mention_cannot_pass_for_a_call_site',
    ),
    (
        'MX91 体检没过照样开工：AGENTS.md 那句「跑电池前先体检」如果只活在散文里，'
        '坏锚点就会吃掉一整趟全量（八分钟、逐条改写 35 个被盯文件）并以「存活」收场',
        SELF_BATTERY,
        '    broken = check_anchors(wanted or None)\n    if broken:',
        '    broken = check_anchors(wanted or None)\n    if False:  # MX91：不拦',
        'tests/test_p02_mutation_proof_guard.py::test_a_full_run_refuses_before_writing_a_single_file',
    ),
    (
        'MX92 报路径的那一步自己会抛：体检在「印坏消息」的路上崩掉，最坏是崩在快照之后、还原之前',
        SELF_BATTERY,
        '    return str(path.relative_to(REPO)) if path.is_relative_to(REPO) else str(path)\n\n\ndef _harness_import_source',
        '    return str(path.relative_to(REPO))  # MX92：仓库外的路径直接抛\n\n\ndef _harness_import_source',
        'tests/test_p02_mutation_proof_guard.py::test_a_full_run_refuses_before_writing_a_single_file',
    ),
    (
        'MX93 符号引用通过时不点名按哪棵树量的：「已核对上游 c7cdb46」这句话没有主语，'
        '尺子换成只会看工作树也照样绿',
        ANCHOR_CHECK,
        '    return "OK", f"{where}{at}({tier}) 现在在第 {hits[0]} 行（{basis_note}）"',
        '    return "OK", f"{where}{at}({tier}) 现在在第 {hits[0]} 行（工作树）"  # MX93：基准写死',
        'tests/test_docs_anchor_check.py::test_a_symbol_cite_against_the_upstream_package_is_measured_there',
    ),
    (
        'MX94 还原字节却不还原时间戳：跑完电池之后 35 个生产文件的 mtime 全是「刚刚」，'
        '「这个文件比某次测量新吗」对每个碰过的文件都答是 —— 内容其实一个字节都没变',
        SELF_BATTERY,
        '    stamp = _STAMPS.get(path)\n    if stamp is not None:\n        os.utime(path, ns=stamp)',
        '    stamp = None  # MX94：只还原字节，不还原时间戳\n    if stamp is not None:\n        os.utime(path, ns=stamp)',
        'tests/test_p02_mutation_proof_guard.py::test_restoring_a_file_also_restores_its_timestamp',
    ),
    (
        'MX95 不把「上游形状」那格特殊对待：没有上游参考树的机器（CI）上，裸写的 `package.json:6` '
        '被折到仓库根那份 5 行的 npm workspaces 清单上报「越界」，这道门第一天就红',
        ANCHOR_CHECK,
        '    if "/" not in cited and Path(cited).suffix in {".json", ".ts", ".tsx", ".js", ".jsx", ".toml",\n'
        '                                                   ".yaml", ".yml"}:',
        '    if False:  # MX95：裸写的上游配置名不再算上游形状（第一版改的是上面那条 package.json 臂，'
        '那是等价变异 —— 这一臂同样会认它）',
        'tests/test_docs_anchor_check.py::test_the_whole_corpus_is_clean_even_without_the_upstream_tree',
    ),
    (
        'MX96 「不可核对」那一档开得太宽：上游树不在时连本地写全的 `backend/ai.py:1627` 也不验了，'
        '于是行号漂了没人红 —— 豁免必须只覆盖按定义没法判的那一格',
        ANCHOR_CHECK,
        '    if _is_upstream_shaped(cited_file) and not _upstream_tree_present() and not _readable_locally(cited_file):',
        '    if not _upstream_tree_present():  # MX96：整档一起放行',
        'tests/test_docs_anchor_check.py::test_a_bare_local_python_file_is_still_verified_without_the_upstream_tree',
    ),
    (
        'MX97 拆掉子进程环境的清字节码接线：CPython 用「秒级 mtime + 大小」判缓存是否有效，'
        '而等长改名是移植里最常见的变异 —— 接线一断，被杀死的变异就会被报成「守卫无效」',
        SELF_BATTERY,
        '            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": str(TMP_CACHE),\n'
        '                   "PYTHONIOENCODING": "utf-8"}',
        '            env = {**os.environ,\n'
        '                   "PYTHONIOENCODING": "utf-8"}  # MX97：不再禁写字节码、也不再指临时缓存目录',
        'tests/test_p02_mutation_proof_guard.py::test_a_mutation_run_never_reads_stale_bytecode',
    ),
    (
        'MX98 不删目标模块自己那份旧 .pyc：等长改名之后子进程仍然读缓存字节码（同上，测的是删除那一半）',
        SELF_BATTERY,
        '            stale = path.parent / "__pycache__"\n            if stale.is_dir():\n                for pyc in stale.glob(f"{path.stem}.*.pyc"):\n                    pyc.unlink()',
        '            pass  # MX98：不清目标模块的旧字节码',
        'tests/test_p02_mutation_proof_guard.py::test_a_mutation_run_never_reads_stale_bytecode',
    ),
    (
        'MX99 宿主适配层自己 import sqlite3：持久化出现第二条路，「Service/Store 是单一持久权威」就只剩一句态度',
        REPO / "backend/agent_runtime/checkpoint.py",
        'from ..agent_store import AgentConflict\nfrom ..agent_store_util import operation_effect',
        'import sqlite3  # MX99：适配层绕过持久权威自己开库\nfrom ..agent_store import AgentConflict\nfrom ..agent_store_util import operation_effect',
        'tests/test_agent_core_boundaries.py::test_only_the_persistence_layer_opens_a_database_connection',
    ),
    (
        'MX100 非持久层直接开数据库连接：core/runtime 那条「只经 Service/Store」的边界被绕过',
        REPO / "backend/agent_runtime/selection.py",
        'from __future__ import annotations',
        'from __future__ import annotations\n_conn = sqlite3.connect(":memory:")  # MX100：非持久层自己开了一条库',
        'tests/test_agent_core_boundaries.py::test_only_the_persistence_layer_opens_a_database_connection',
    ),
    (
        'MX101 （第五十五次改指）把 `storyide` 入口退回 #24 那个历史缺陷形状：`backend.cli:main` 换回 '
        '`run:main`，而 run.py 不会被装出去 —— 静态守卫必须当场红。头一版这支钉的是「strict xfail 会不会'
        '永远不 XPASS」；作者落实修法之后那个前提就没了，它会变成一支杀不掉任何东西的死探测。'
        '留着的办法是对准**真实的那条入口**',
        PYPROJECT,
        'storyide = "backend.cli:main"',
        'storyide = "run:main"  # MX101：退回那条装不出去的声明',
        'tests/test_agent_core_boundaries.py::test_declared_console_scripts_are_all_installable',
    ),
    (
        'MX104 把入口指向一个装得出去、却没有那个函数的地方（`backend.cli:nonsense`）：只查「模块在不在 '
        'packages 里」的守卫会放它过去，而命令一敲就是 AttributeError —— 入口点的**属性**也得核，'
        '这是 #24 的另一半',
        PYPROJECT,
        'storyide = "backend.cli:main"',
        'storyide = "backend.cli:nonsense"  # MX104：模块装得上、函数不存在',
        'tests/test_agent_core_boundaries.py::test_declared_console_scripts_are_all_installable',
    ),
    (
        'MX102 让「被引那一行有没有信息」恒真：成因那一桶会被掏空，第五十三次量出的 2 格又会冒充成写法问题。'
        '这个编号经过一次变更：头一版这里是两支（一支拆 `_verdict` 里的分支、一支掏空判据），'
        '拆分支那一支活着回来 —— 说明那道守卫是死码，已删；留下的就是钉判据的这一个',
        ANCHOR_CHECK,
        'return bool(region.strip()) and not _NO_INFO_RE.fullmatch(region)',
        'return True',
        'tests/test_docs_anchor_check.py::test_a_cite_landing_on_a_contentless_line_gets_its_own_cause',
    ),
    (
        'MX105 让交付延迟不再核对帧 id 与行 id：#23 的口径要求"事件必须通过 ID 对应"，'
        '去掉这一步就退回"第一个带名事件 vs 某一行"的假配对 —— 数字照样有，但配不上行',
        P06_PERF,
        '        valid_sequence = (\n            isinstance(cursor_sequence, int)\n'
        '            and not isinstance(cursor_sequence, bool)\n            and cursor_sequence >= 0\n'
        '            and payload_sequence is not None\n            and str(cursor_sequence) == str(payload_sequence)\n'
        '        )',
        '        valid_sequence = True  # MX105：不再核对游标 sequence',
        'tests/test_p06_quiet_window.py::test_generation_to_delivery_refuses_unmatched_ids',
    ),
    (
        'MX106 把桩慢速前提从资格判定里摘掉：那样 `P06_STUB_DELAY=0` 的趟次也会给出交付延迟的'
        '预算判定，而 §3.10 已经证明那种条件下量的是回合跑完 + 送达常数',
        P06_PERF,
        '    if float(stub_delay_ms) < MIN_STUB_DELAY_MS:',
        '    if False:',
        'tests/test_p06_quiet_window.py::test_stub_delay_is_a_precondition_not_a_budget',
    ),
    (
        'MX107 让墙钟↔单调钟的漂移核恒真：一趟跑到中途跳过 0.9 秒也照样发布交付判定，'
        '而跨钟相减的数那时已经不属于任何尺子',
        P06_PERF,
        '    if abs(float(drift_s)) > CLOCK_DRIFT_TOLERANCE_S:',
        '    if False:  # MX107：漂移不再核',
        'tests/test_p06_quiet_window.py::test_wall_to_monotonic_conversion_is_rechecked_and_bounded',
    ),
    (
        'MX108 让错配与时钟异常只数**成功**样本：被丢掉那一回合留下的坏消息跟着一起消失，'
        '"0 错配"就变成了作者没写下的东西（§23 要求异常留档，不许悄悄扔）',
        P06_PERF,
        '        "delivery_id_mismatches": sum(len(b.get("mismatches", [])) for b in d2d_all),',
        '        "delivery_id_mismatches": sum(len(b.get("mismatches", [])) for b in d2d_good),  # MX108',
        'tests/test_p06_quiet_window.py::test_anomalies_from_a_discarded_turn_are_still_counted',
    ),
    (
        'MX109 把「只有回合数 ≥2 才量得到漂移」那句自证摘掉：单回合趟的首末之差恒 0.0，'
        '于是"没量到"冒充成"没漂"，交付判定被放行',
        P06_PERF,
        '               and blk.get("clock_spread_measurable", True)]',
        '               and True]  # MX109：不看这一格到底量没量到',
        'tests/test_p06_quiet_window.py::test_a_single_turn_shape_cannot_claim_zero_drift',
    ),
    (
        'MX110 把正文 delta 并回进度那一格：#23 裁的是"作者可见进度"和"帧间隔"两格，'
        '并成一格后 300 ms 的模型节奏会把 12 ms 的状态帧送达一起带走',
        P06_PERF,
        '            sum(1 for name, _ in b.get("pairs", []) if name not in PROGRESS_EVENTS) for b in d2d_good),',
        '            sum(1 for name, _ in b.get("pairs", []) if name in PROGRESS_EVENTS) for b in d2d_good),  # MX110',
        'tests/test_p06_quiet_window.py::test_progress_visibility_and_frame_interval_stay_two_separate_cells',
    ),
    (
        'MX111 让失败信息出口不再红脱敏：astra 实测过的那条泄漏就回来了 —— provider 把凭据回显进'
        '错误正文时，那句话会一路进 durable 事件、时间线、浏览器（评审第 1 条 P1）',
        PROVIDER,
        '    return redact_secrets(message)[:MAX_ERROR_MESSAGE_CHARS].replace("\\n", " ")',
        '    return str(message)[:MAX_ERROR_MESSAGE_CHARS].replace("\\n", " ")  # MX111：不红',
        # 目标用例是**直接调 `_safe`** 的那一条：HTTP 正文那条路上 `error_preview` 自己也红，
        # 拿它当判据就成了两层同证（第一版 MX111 因此存活过 —— 存活的是「被另一层盖住」，不是守卫有效）。
        'tests/agent_runtime/test_provider_openai_compat.py::'
        'test_a_url_with_inline_credentials_does_not_leak_through_the_exception_text',
    ),
    (
        'MX112 把 provider 正文整段透传（去掉红 + 截断 + 摘要那一份预览）：诊断看起来更全，'
        '代价是任何回显进正文的凭据都变成公开面 —— 这一支钉的是「分类吃原文、外发吃红过的」那个顺序',
        PROVIDER,
        '                    f"{guidance}（provider returned HTTP {response.status}: {error_preview(detail)}）",',
        '                    f"{guidance}（provider returned HTTP {response.status}: {detail}）",  # MX112',
        'tests/agent_runtime/test_provider_openai_compat.py::'
        'test_a_provider_error_body_cannot_carry_a_credential_into_the_failure_text',
    ),
    (
        'MX113 撤掉宿主自己那道红：适配器红过一次不等于宿主不用管 —— `AgentEngineBlocked.detail`'
        '与工具事件正文走的是别的路，而把这句话写进持久日志的是宿主',
        AGENT_SERVICE_SETTLEMENT,
        '        code, message = AgentSettlementServiceMixin._classify_failure(exc)\n        return code, redact_secrets(message)',
        '        code, message = AgentSettlementServiceMixin._classify_failure(exc)\n        return code, message  # MX113：宿主不红',
        'tests/agent_runtime/test_core_service_flow.py::'
        'test_a_failure_message_cannot_carry_a_credential_into_events_timeline_or_the_turn_row',
    ),
    (
        'MX114 把 CI 里那份「取全历史」撤掉：浅克隆下锚点门会把 221 格好引用读成「文件不存在」，'
        '下一次有人就会为了过门去把对的引用改坏（评审 astra 第 2 条）',
        QUALITY,
                '      # frontend / compose 确实不读历史（前端门比的是产物摘要，不是 commit）。\n      - uses: actions/checkout@v4\n        with:\n          fetch-depth: 0\n',
                '      # frontend / compose 确实不读历史（前端门比的是产物摘要，不是 commit）。\n      - uses: actions/checkout@v4  # MX114：退回默认 depth 1\n',
        'tests/test_docs_anchor_check.py::'
        'test_every_ci_job_that_runs_the_python_suite_fetches_full_history',
    ),
    (
        'MX118 撤掉 python-floor 那份「取全历史」：那个 job 同样跑全量套件，而套件里的锚点尺子用例'
        '要读 `基准 <rev>:<path>` —— 浅克隆里 6 格全体误红（2026-09-24 推送后实测）。'
        '上一版守卫只盯跑锚点门那个 job，这一层是它看不见的',
        QUALITY,
        '        with: { fetch-depth: 0 }  # python-floor：跑套件，就要历史',
        '        # MX118：这一份退回默认 depth 1',
        'tests/test_docs_anchor_check.py::'
        'test_every_ci_job_that_runs_the_python_suite_fetches_full_history',
    ),
    (
        'MX115 让尺子不再区分「基准提交读不到」与「那份文件不存在」：浅克隆里的环境没法判'
        '会被印成一堆文档缺陷，而退出码也从「环境阻塞(2)」滑成「记录有问题(1)」',
        ANCHOR_CHECK,
        '        if not _commit_present(REPO, use_basis):',
        '        if False:  # MX115：不查基准在不在',
        'tests/test_docs_anchor_check.py::'
        'test_a_baseline_commit_that_is_not_in_the_clone_is_not_reported_as_a_missing_file',
    ),
    (
        'MX122 一帧只推第一条增量：混合帧（同帧既带 content 又带 reasoning_content）里后到的那条'
        '通道又被丢掉 —— 真实 provider 上作者的流式界面重新变成「不出字，最后蹦全文」（§70）',
        PROVIDER,
        '        for delta_kind, delta_text in frame_deltas:',
        '        for delta_kind, delta_text in frame_deltas[:1]:  # MX122：一帧只推一条',
        'tests/agent_runtime/test_provider_openai_compat.py::'
        'test_one_frame_with_both_channels_delivers_both_channels',
    ),
    (
        'MX116 让「不可核对」那一档不再先看本地折不折得出同名文件：本工程 `agentStream.ts` 这种'
        '上游整包与 vendored 样本里都没有的文件，会被一起说成「按定义没法判」——判不了不等于没缺陷，'
        '但把本来验得出的一格报成判不了同样是丢证据',
        ANCHOR_CHECK,
        '    if _is_upstream_shaped(cited_file) and not _upstream_tree_present() and not _readable_locally(cited_file):',
        '    if _is_upstream_shaped(cited_file) and not _upstream_tree_present():  # MX116',
        'tests/test_docs_anchor_check.py::test_a_bare_local_frontend_file_is_not_routed_to_the_reference_tree',
    ),
    (
        'MX117 拆掉上游整包之外的那一层「仓库内 vendored 副本」回退：没挂 /Volumes 的机器（CI、'
        '别人的笔记本）上，`packages/agent/src/agent.ts#Agent` 这一格从「验过」退回「不可核对」，'
        '而那 11 份字节与钉住的 commit 逐字节一致 —— 不接它就是白丢一档证据',
        ANCHOR_CHECK,
        '    found = _vendored_upstream(cited)\n    if found is not None:\n        return found[1], f"仓库内 vendored 副本 {UPSTREAM_COMMIT[:7]}"',
        '    found = None  # MX117：不接仓库内 vendored 副本\n    if found is not None:\n        return found[1], f"仓库内 vendored 副本 {UPSTREAM_COMMIT[:7]}"',
        'tests/test_docs_anchor_check.py::test_an_exported_ts_class_counts_as_a_definition',
    ),
    (
        'MX119 把 perf 预算的判定阈值设成 0：任何机器都算"条件满足"，2 核共享 runner 上读数会'
        '重新被当成未达 —— 作者 2026-09-25 裁的是相反方向（条件不符记 withheld，读数照记）',
        PERF_SPEC,
        'const BUDGET_JUDGING_MIN_CORES = 4;',
        'const BUDGET_JUDGING_MIN_CORES = 0;  // MX119',
        'tests/test_release_paths.py::test_the_perf_budget_verdict_cannot_widen_itself_into_slack',
    ),
    (
        'MX120 把「不作判定」那一档的兜底上界放大一亿倍：withheld 从此等于「多少都算过」，'
        '一道会自己放宽的门等于没有门',
        PERF_SPEC,
        'const DOC_OPEN_CEILING_MS = 3_000;',
        'const DOC_OPEN_CEILING_MS = 300_000_000;  // MX120',
        'tests/test_release_paths.py::test_the_perf_budget_verdict_cannot_widen_itself_into_slack',
    ),
    (
        'MX121 把对照臂那条断言搬进 else 分支：条件不符时它就不判了 —— 坏掉的 harness 正好藏在'
        '「不作判定」后面交白卷。对照臂的意义就是「量具有没有真在量」，位置即判据',
        PERF_SPEC,
        '\n    expect(controlP95,',
        '\n      expect(controlP95,  // MX121：搬进分支',
        'tests/test_release_paths.py::test_the_perf_budget_verdict_cannot_widen_itself_into_slack',
    ),
    (
        'MX103 让成因重新走 `_source_lines` 那条旧取树路：裸写的上游文件名不再按 packages/…/src/… 折回去，'
        '判据读得到的引用会被印成「未 vendored / 路径写错」—— 第五十四次那一桶 38 格全是这么造出来的',
        ANCHOR_CHECK,
        # 第五十八次跟着 `_cause_of` 里那行改了个名（判据与成因仍共用 `_tree_for`，那一半没动）
        '    probe = _tree_for(cited, start, stop, tokens, basis, rev, "")',
        '    source = _source_lines(cited, basis, rev)',
        'tests/test_docs_anchor_check.py::test_the_cause_bucket_uses_the_same_tree_path_as_the_verdict',
    ),
    (
        'MX123 把单条 getter 的作者档短路放回来：`private` 那条关系又能被 `get_story_fact` 一族的同一形状读回模型输入 —— '
        'DEC-007 写的是"含作者档模型"，凡带 record 身份的行两档都要问判定（DEV-20260927-041）',
        AGENT_TOOL_SCOPE,
        '    if not str(record_id or "").strip():\n        # 没有身份就没有可判的对象：项目级运行不绑章，那一格是空串而不是某条记录，\n',
        '    if not active["filtered"]:\n        return None  # MX123：作者档的短路回来\n'
        '    if not str(record_id or "").strip():\n        # 没有身份就没有可判的对象：项目级运行不绑章，那一格是空串而不是某条记录，\n',
        'tests/test_tool_scope_inventory.py::test_a_private_record_never_enters_model_input_in_either_tier',
    ),
    (
        'MX124 把清单面（`_scope_partition`）的作者档短路放回来：`list_story_relationships` 那一族又在作者档整份端出 '
        '`private` 的自由文本。与 MX123 是两个入口 —— 单条 getter 与批量清单各自一处，撤一处另一处仍然绿',
        AGENT_TOOL_SCOPE_FILTERS,
        '    # 空串、别的项目的 id、已被删掉的引用都不是"本项目的可判记录"：直接送进判定会换来\n',
        '    if not active["filtered"]:\n        return [payload for _type, _id, payload in rows], []  '
        '# MX124：作者档的短路回来\n'
        '    # 空串、别的项目的 id、已被删掉的引用都不是"本项目的可判记录"：直接送进判定会换来\n',
        'tests/test_tool_scope_inventory.py::test_a_private_record_never_enters_model_input_in_either_tier',
    ),
    (
        'MX125 让打包层重新按用途整段关闸：作者档的包里又能长出 `private` 那一行。这一格与 MX123/MX124 不同面 —— '
        '那两条量的是读工具，这一条量的是"包就是模型输入"（DEV-20260927-041 新量到的第五处）',
        CONTEXT_PREP,
        '    if purpose == "pov_missing":\n',
        '    if purpose != "pov_generation":\n        return rows, [], 0, 0, 0, 0  # MX125：作者档整段关闸，private 又进模型输入\n    if purpose == "pov_missing":\n',
        'tests/test_context_prep_service.py::test_a_private_record_stays_out_of_the_author_tier_package',
    ),
    (
        'MX126 把 `private` 那道门整个摘掉（判定自己不再挡）：三条判据同时红 —— 两档的读工具面、打包层，'
        '还有 DEC-007 第 1 片那八条里的这一条。归因落在门上，不在接线（接线由 MX123–MX125 分别量）',
        STORY_STATE,
        '        if visibility == "private":\n'
        '            return ["visibility is private: it never enters model input, author scope included"]\n',
        '        if visibility == "private":\n            return []  # MX126：第三道门自己不再说话\n',
        'tests/test_story_visibility_grants.py::test_private_keeps_a_relationship_out_of_model_input_even_for_the_author_view',
    ),
    (
        'MX127 把 `git status` 那一面的闸摘掉：状态行回的是文件名，而"有这一章、还改了"本身就是那一章的消息。'
        '这一条今天补，是因为片 24 接闸时没留证明，而那格判据在 POSIX 上还一度量的是空读数（DEV-20260927-042）',
        AGENT_TOOL_COMMANDS,
        '    stdout, withheld = _filter_git_status_by_scope(ctx, active, str(result.get("stdout") or ""))\n',
        '    stdout, withheld = str(result.get("stdout") or ""), []  # MX127：状态面又不问判定\n',
        'tests/test_agent_tool_scope.py::test_the_git_status_face_does_not_name_a_chapter_the_reader_has_not_reached',
    ),
    (
        'MX128 摘掉差异面板里某一族的中文标签：清单两侧仍然对齐（那道旧门照绿），作者读到的却是 `visibility_grants` '
        '这种键名 —— 面板那句 `?? item.name` 的兜底被当成了许可。片 36 就是这么漏过一次，守卫在 DEV-20260927-042 补上',
        HISTORY_PANEL,
        "  visibility_grants: '视角人物可见范围',\n",
        "  // MX128：这一族的标签被摘掉，面板该红而不是显示键名\n",
        'tests/test_story_history_gates.py::test_every_diff_collection_has_an_author_label',
    ),
    (
        'MX129 让检索摘要的窗口重新可以切在嵌块标记中间：`!-- storyide:fact:x -->` 认不出来，'
        '紧跟其后的被挡正文就绕过打包层那道裁块判定进了模型输入（OPEN-031 量到的就是这一族）',
        STORY_RAG,
        # 锚点已从“去掉 start 的边界修正”（与上面那个 `marker.start() <= position < block_end` 早返回冗余、杀不掉）
        # 收到真正决定窗口起点的那个早返回：把它从“块开头”改成“命中点”，窗口就切在标记中间。
        '            return content[marker.start():block_end], marker.start(), block_end\n',
        '            return content[position:block_end], position, block_end  # MX129：窗口起点切在嵌块标记中间\n',
        'tests/test_context_prep_service.py::test_a_retrieval_snippet_never_splits_a_canon_marker',
    ),
    (
        'MX130 把"退到标记开头"改成"退到标记结尾"：窗口里只剩块正文、标记整段没了 —— 一样是判定看不见的形状，'
        '而且它比 MX129 更像"我修过了"。这条钉的是**往哪边退**，不是退不退',
        STORY_RAG,
        '            return match.start()\n',
        '            return match.end()  # MX130：退错方向，标记整段掉出窗口\n',
        'tests/test_context_prep_service.py::test_a_retrieval_snippet_never_splits_a_canon_marker',
    ),
    (
        'MX131 移除 Agent/Story Job 共用的全局运行槽检查：Agent 占槽期间 Story Job 仍被领取，'
        '违反 N05 的共享容量合同',
        STORY_JOBS,
        '            if not has_execution_slot(\n                connection,\n                project_id=self.store.project_id,\n                parent_attempt_id=parent_attempt_id,\n                parent_lease_token=parent_lease_token,\n                agent_connection=agent_connection,\n                story_connection=connection,\n            ):\n',
        '            if has_execution_slot(\n                connection,\n                project_id=self.store.project_id,\n                parent_attempt_id=parent_attempt_id,\n                parent_lease_token=parent_lease_token,\n                agent_connection=agent_connection,\n                story_connection=connection,\n            ):\n',
        'tests/test_agent_admission.py::test_agent_and_story_job_claims_share_one_global_running_slot',
    ),
    (
        'MX132 heartbeat 不再比对票面（只要求"有张票"）：任何拿着旧票的人都能替现任 holder 续租约',
        STORY_JOBS,
        'UPDATE story_jobs SET lease_expires_at = ?, updated_at = ?\n                WHERE id = ? AND project_id = ? AND status = \'running\' AND lease_token = ?\n                  AND lease_expires_at > ?\n                """,\n                (expires, now, job_id',
        'UPDATE story_jobs SET lease_expires_at = ?, updated_at = ?\n                WHERE id = ? AND project_id = ? AND status = \'running\' AND lease_token IS NOT NULL\n                  AND lease_expires_at > ?\n                """,\n                (expires, now, job_id',
        'tests/test_job_late_result.py::test_a_heartbeat_only_moves_the_lease_of_the_worker_that_holds_it',
    ),
    (
        'MX133 把到期回收的比较反过来：过期租约永远回收不到，迟到的那一趟会一直被当成"还在跑"',
        STORY_JOBS,
        "AND (lease_expires_at IS NULL OR lease_expires_at <= ?)",
        "AND (lease_expires_at IS NULL OR lease_expires_at >= ?)",
        'tests/test_job_late_result.py::test_an_expired_lease_becomes_outcome_unknown_instead_of_a_silent_handover',
    ),
    (
        'MX134 retry 不再把"结果不明"单独挡住（换成一句通用拒答）：作者就分不清"不许重试"与"要人工核对"，'
        '而 §8 要的是 unknown 当一个状态、不当一个错误',
        STORY_JOBS,
        '            if row["status"] == "outcome_unknown":\n                raise JobError("outcome_unknown_requires_manual_review")',
        '            if row["status"] == "outcome_unknown":\n                raise JobError("job_not_retryable")',
        'tests/test_job_late_result.py::test_an_expired_lease_becomes_outcome_unknown_instead_of_a_silent_handover',
    ),
    (
        'MX135 retry 不带 attempt 前进：第二次跑看起来像第一次，作者与后续排障都读不出这是第几回',
        STORY_JOBS,
        'attempt=latest_attempt + 1,',
        'attempt=1,',
        'tests/test_job_late_result.py::test_retry_carries_the_bindings_forward_and_counts_the_attempt',
    ),
    (
        'MX136 把精确隐藏条数放回模型面（DEC-011 裁掉的那一枚）：`withheld` 又随被挡材料增减变长，'
        '而桩服务收到的真实请求体是这条性质唯一的端到端证据',
        AGENT_TOOL_SCOPE_FILTERS,
        '        "scope_limited": True,\n',
        '        "scope_limited": True,\n        "count": len(rows),  # MX136：精确条数回到模型面\n',
        'tests/test_agent_stub_provider.py::test_a_pov_tool_result_reaches_the_provider_without_naming_withheld_records',
    ),
    (
        'MX137 聚合里连"为什么挡"都抹掉：模型只剩一句空壳提示，就会把空结果读成「书里没有这一条」（§4.3）',
        AGENT_TOOL_SCOPE_FILTERS,
        '            {"record_type": t, "reason": r, "epistemic": e, "coverage_gap": g}\n',
        '            {"record_type": t, "epistemic": e, "coverage_gap": g}\n',
        'tests/test_agent_stub_provider.py::test_a_pov_tool_result_reaches_the_provider_without_naming_withheld_records',
    ),
    (
        'MX138 把"先按图知道的路径问一遍还在不在盘上"那一圈拿掉：悬空引用的留痕又变成'
        '"只有这一趟恰好检索到它才报" —— 相关度一收就静默（OPEN-035 的机制）',
        STORY_RAG,
        '    for candidate in _graph_note_paths(nodes, edges):\n        if not (vault_root / candidate).is_file():\n            dangling.add(candidate)\n',
        '    for candidate in ():  # MX138：不先扫全集，留痕退回被检索结果牵着\n        dangling.add(candidate)\n',
        'tests/test_story_rag_invalidation.py::test_a_dangling_reference_is_reported_even_with_no_seeds_at_all',
    ),
    (
                'MX139 把本地 dense 臂的"零重合当无信号"拿掉：`(余弦+1)/2` 又给任何查询发一张 ~0.5 的入场券，'
        '毫不相关的稿子被当成"交给模型的参考资料"（DEC-012 裁的就是这一格）',
        STORY_RAG_REPO,
        '                    "use_token_guard": 0 if tokens is None else 1,\n',
        '                    "use_token_guard": 0,  # MX139：本地 dense 臂不再把零重合当无信号\n',
        "tests/test_ai_jobs_rag.py::test_the_local_dense_arm_treats_zero_overlap_as_no_signal",
    ),
    (
        'MX141 child_wait 的「成功」分支被抹掉：孩子在跑完之后仍被读成「还没有可用结果」，父任务会卡在等待',
        REPO / "backend/agent_runtime/resume_messages.py",
        '    if status == "succeeded":\n        payload: dict[str, Any] = {',
        '    if False:\n        payload: dict[str, Any] = {',
        'tests/agent_runtime/test_resume_batch_contract.py::test_a_child_wait_resumes_only_with_the_childs_result',
    ),
    (
        'MX142 草稿的「一个写作任务」归属检查被删：另一个任务能接管同一份草稿（两个任务各自推进同一份稿子）',
        REPO / "backend/agent_chapter_drafts.py",
        '            if bound_task and incoming_task and bound_task != incoming_task:',
        '            if False and bound_task and incoming_task and bound_task != incoming_task:',
        'tests/agent_runtime/test_chapter_draft_progress.py::test_a_second_writing_task_cannot_take_the_same_draft',
    ),
    (
        'MX143 摘要等待不再受运行剩余期限约束：一次摘要可以拖过整跑的期限',
        AGENT_SERVICE_PROJECTION,
        '            if remaining < allowed:\n',
        '            if False:\n',
        'tests/agent_runtime/test_summary_deadline_budget.py::test_a_longer_summary_budget_is_capped_by_the_remaining_run_time',
    ),
    (
        'MX144 孤儿孩子不再归队：崩溃留下的 running 行永远没人领，父任务永远等不到结果',
        REPO / "backend/agent_store_child_runs.py",
        "                    OR (run.status = 'running' AND attempt.status = 'running'\n"
        "                        AND attempt.lease_expires_at <> '' AND attempt.lease_expires_at <= ?)",
        "                    OR (0 = 1 AND ? = '')",
        'tests/agent_runtime/test_child_run_driver.py::test_an_orphaned_running_child_is_reclaimed_with_a_new_attempt',
    ),
    (
        "MX201 运行时门对版本不符不再拦截（装错 wheel 照跑）",
        RUNTIME_HARNESS_RUNTIME,
        "    if found != HARNESS_REQUIRED_VERSION or missing_modules or missing_symbols:",
        "    if False:",
        "tests/agent_runtime/test_harness_runtime_guard.py::test_a_different_installed_version_is_refused_by_name",
    ),
    (
        "MX202 运行时门不再核对符号（同名不同实现放行）",
        RUNTIME_HARNESS_RUNTIME,
        "    missing_symbols = _missing_symbols()",
        "    missing_symbols = []",
        "tests/agent_runtime/test_harness_runtime_guard.py::test_a_missing_symbol_is_caught_even_when_the_version_matches",
    ),
    (
        "MX203 模型循环起跑前不再核对发行物（门只在测试里存在）",
        RUNTIME_RUNNER,
        "        verify_harness_runtime()\n",
        "        pass  # 变异：不再核对发行物\n",
        "tests/agent_runtime/test_harness_runtime_guard.py::test_the_model_loop_checks_the_guard_before_it_runs",
    ),
    (
        "MX204 dry-run 只看迁移后的状态：解不开的旧历史不再阻塞（报告里消失）",
        UPGRADE_MODULE,
        '    elif before["legacy_undecodable_session_ids"] or after["legacy_undecodable_session_ids"]:',
        '    elif after["legacy_undecodable_session_ids"]:',
        "tests/test_agent_preflight_dry_run.py::test_an_undecodable_legacy_history_blocks_instead_of_passing_as_empty",
    ),
    (
        "MX205 dry-run 把 Agent schema 版本读成「问不出来」（user_version 恒为 0 那个坑）",
        UPGRADE_MODULE,
        '        if "agent_v2_schema_meta" in tables:\n            row = connection.execute(\n',
        "        if False:\n            row = connection.execute(\n",
        "tests/test_agent_preflight_dry_run.py::test_the_dry_run_reports_what_would_change_and_writes_nothing",
    ),
    (
        "MX206 artifact.read 不再把契约错误翻成模型看得见的参数错误（改成一炸到底）",
        RUNTIME_ARTIFACT_READ,
        "        except ContractError as refusal:",
        "        except ZeroDivisionError as refusal:",
        "tests/agent_runtime/test_artifact_read_tool.py::test_a_reference_from_another_store_is_an_error_result_not_a_crash",
    ),
    (
        "MX207 artifact.read 去掉结果余量（读数会被宿主自己的闸门砍尾）",
        RUNTIME_ARTIFACT_READ,
        "        max_result_chars=int(max_chars) + ARTIFACT_READ_RESULT_HEADROOM,",
        "        max_result_chars=int(max_chars),",
        "tests/agent_runtime/test_artifact_read_tool.py::test_the_read_result_stays_inside_the_hosts_own_per_tool_limit",
    ),
]


def _shown(path: Path) -> str:
    """报路径时的写法：仓库外的路径 `relative_to(REPO)` 会**抛异常**。

    体检这个函数唯一的工作就是把坏消息印出来，它在印消息的路上崩掉等于该拦的那趟没拦住
    （最坏情形是崩在快照之后、还原之前，树上留下一处变异）。仓库外的条目本来就不该有，
    所以这里不判错、只保证「报得出」：绝对路径原样印。
    """
    return str(path.relative_to(REPO)) if path.is_relative_to(REPO) else str(path)


def _harness_import_source() -> Path | None:
    """解释器实际导入的 `yanxu_harness` 在哪棵树；`None` = 装不成。"""
    import importlib.util

    try:
        spec = importlib.util.find_spec("yanxu_harness")
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    origin = getattr(spec, "origin", None)
    if not origin:
        locations = getattr(spec, "submodule_search_locations", None) or []
        origin = locations[0] if locations else None
    return Path(origin).resolve() if origin else None


def frozen_harness_entries_are_in_scope() -> bool:
    """冻结副本条目只在「被测代码就是这棵副本」时才有意义。

    HA01 起运行时来自随仓库提供的发行物（`vendor/harness/`），项目内的
    `packages/agent-harness/` 只是迁移期的冻结历史。此时改写那棵树里的 `agent_loop.py`
    对被测代码**没有影响** —— 跑出来的不是「守卫无效」，而是「测量无效」，而后者冒充前者
    比没有守卫更糟（会把人引向删掉正确的守卫）。所以这一类条目默认不计入，并**明面印出**
    被排除的条数；想跑它们得让解释器真的导入这棵副本
    （`PYTHONPATH=packages/agent-harness/src`），那时本条自动成立。
    """
    source = _harness_import_source()
    if source is None:
        return False
    frozen = HARNESS_CORE.resolve()
    return source == frozen or frozen in source.parents


def _entry_in_scope(entry: tuple) -> bool:
    if frozen_harness_entries_are_in_scope():
        return True
    return HARNESS_CORE.resolve() not in entry[1].resolve().parents


def check_anchors(restrict: set[str] | None = None) -> int:
    """只读体检：锚点文字还在不在、目标测试还收得起来。一个字节都不写。

    返回值是**坏条目的条数**而不是 0/1 —— 全量重跑之前要拿这个数决定「这一趟根本不开工」，
    而点名重跑时只想看被点的那几条坏没坏，所以 `restrict` 给定时只体检那几条。

    为什么要这一格：本脚本的判据是「锚点找不到 → 视同未证明」，而那只有**跑**起来才知道，
    跑一次就要动生产文件（历史上它一次快照还原把 `ToolFailed` 带回生产）。锚点与测试节点名
    都是会随重构烂掉的东西，所以先有一条不写字的路：改完代码随时能问「电池还能不能跑」。
    """
    broken: list[str] = []
    repeated: list[str] = []
    entries = [e for e in MUTATIONS if restrict is None or e[0].split()[0] in restrict]
    skipped = [e for e in entries if not _entry_in_scope(e)]
    entries = [e for e in entries if _entry_in_scope(e)]
    if skipped:
        source = _harness_import_source()
        print(
            f"冻结副本条目 {len(skipped)} 条本次不计入：运行时来自 {source or '（未知）'}，"
            "改写 packages/agent-harness 不影响被测代码（HA01 起它只是历史与对照）。"
        )
    for name, path, old, new, target in entries:
        if not path.is_file():
            broken.append(f"{name}：目标文件不存在 {_shown(path)}")
            continue
        hits = path.read_text(encoding="utf-8").count(old)
        if not hits:
            broken.append(f"{name}：锚点文字已不在 {_shown(path)}（跑它会报「视同未证明」）")
        elif hits > 1:
            # 打补丁用的是 `replace(old, new, 1)`，多处同文只会改到**第一处**。故意的（像 MX9
            # 就是要让同文的第二行保持原样）就没问题，不是故意的就会把变异打到隔壁去 ——
            # 这一格只报数不改判据，但要把数摆在明面上。
            repeated.append(f"{name}（{_shown(path)} 出现 {hits} 次）")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": str(TMP_CACHE),
           "PYTHONIOENCODING": "utf-8"}
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--collect-only", "tests"],
        cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    if collected.returncode != 0:
        broken.append(f"收集测试本身就失败，节点名无法核对：{collected.stdout.strip()[-300:]}")
    else:
        nodes = {line.strip() for line in collected.stdout.splitlines() if "::" in line}
        for name, _path, _old, _new, target in entries:
            # 参数化用例收集出来是 `test_x[error]`，所以三种形态都算存在：
            # 精确节点、`test_x[...]`、以及整文件级 target。
            if (
                target in nodes
                or any(node.startswith(f"{target}[") for node in nodes)
                or any(node.startswith(f"{target}::") for node in nodes)
            ):
                continue
            broken.append(f"{name}：目标节点收不起来 → {target}")
    print(f"变异条数 {len(entries)}：锚点与节点名有问题 {len(broken)} 条、锚点同文出现多处的 {len(repeated)} 条")
    for line in broken:
        print("  BROKEN  ", line)
    for line in repeated:
        print("  多处同文 ", line)
    return len(broken)


_STAMPS: dict[Path, tuple[int, int]] = {}


def snapshot(paths: set[Path]) -> dict[Path, bytes]:
    stamps = {}
    for path in paths:
        st = path.stat()
        stamps[path] = (st.st_atime_ns, st.st_mtime_ns)
    _STAMPS.clear()
    _STAMPS.update(stamps)
    return {p: p.read_bytes() for p in paths}


def restore(path: Path, data: bytes) -> None:
    """按快照写回字节，**并把时间戳一起还原**。

    只还原字节会造出一个假信号：跑完之后这些生产文件的 mtime 全是「刚刚」，
    于是「这个文件比某次测量更新吗」对每个被碰过的文件都答「是」—— 内容其实一个字节都没变。
    本轮我差点据此把「运行时代码自那趟安静窗口之后没动过」判成「动过」。
    （`.pyc` 的失效判据同样是「秒级 mtime + 文件大小」，所以这条不只是观感问题。）
    """
    path.write_bytes(data)
    stamp = _STAMPS.get(path)
    if stamp is not None:
        os.utime(path, ns=stamp)


def main() -> int:
    if "--check-anchors" in sys.argv:
        return 1 if check_anchors() else 0  # 只读：不快照、不改文件、不跑测试
    flags = [a for a in sys.argv[1:] if a.startswith("-")]
    if len(set(flags) - {"-v"}) > 0:
        # 这把尺子会写生产文件，所以「不认识的参数」不许当成「那就默认全跑」。
        # 一次 `--help` 曾经真的开始改整棵树，被中途杀掉时 `finally` 没跑到，
        # 留下一处变异（E7 的 `if True:`）在树里，把 4 条用例判成了产品坏了。
        print("用法: .venv/bin/python scripts/p02_mutation_proof.py [--check-anchors] [-v] [编号...]\n"
              "  --check-anchors   只读体检：不快照、不改文件、不跑测试\n"
              "  -v                每条打印被测用例的输出尾巴\n"
              "  编号              只跑点名的条目（如 E7 H11），一次一条\n"
              f"不带任何参数 = 全量重跑 {len(MUTATIONS)} 条：会逐条改写 "
              f"{len({m[1] for m in MUTATIONS})} 个生产文件，请先确认树里没有别的写者。")
        return 2
    ap = [a for a in sys.argv[1:] if not a.startswith("-")]
    wanted = set(ap)  # 只跑点名的变异；一条一次进程，避免共享循环状态互相污染
    # 开工之前先跑那把只读体检。AGENTS.md 里「跑电池前先体检」这句话一直只是散文 ——
    # 本轮我就直接跑了全量，两条锚点已被同一轮的重构顶烂、变异压根没施加，
    # 却还是吃掉一整趟并逐条改写了 34 个生产文件。判据要落在代码里：坏一条就不开工。
    # 点名重跑只体检被点的那几条，否则别处的烂锚点会挡住这次针对性的验证。
    broken = check_anchors(wanted or None)
    if broken:
        print(f"锚点/节点名已坏 {broken} 条 —— 这一趟一个字节都没写；先修锚点再重跑。", file=sys.stderr)
        return 2
    scheduled = [m for m in MUTATIONS if _entry_in_scope(m)]
    if len(scheduled) != len(MUTATIONS):
        print(
            f"冻结副本条目 {len(MUTATIONS) - len(scheduled)} 条本次不计入：运行时是随仓库提供的发行物，"
            "改写 packages/agent-harness 不会影响被测代码。这些条目在独立仓库用自己的套件证明。"
        )
    original = snapshot({m[1] for m in scheduled})

    def _restore_and_exit(*_args):
        # SIGTERM/SIGKILL 不会走 `finally`（TaskStop、`kill`、Ctrl-C 之外的信号都在这里），
        # 而留一处未还原的变异在生产树里比整轮测量没跑更糟。
        for path, data in original.items():
            restore(path, data)
        print("收到终止信号：已按快照还原全部文件", file=sys.stderr)
        os._exit(130)

    signal.signal(signal.SIGTERM, _restore_and_exit)
    signal.signal(signal.SIGINT, _restore_and_exit)
    killed: list[str] = []
    survived: list[str] = []
    try:
        for name, path, old, new, target in scheduled:
            tag = name.split()[0]
            if wanted and tag not in wanted:
                continue
            text = path.read_text(encoding="utf-8")
            if old not in text:
                survived.append(f"{name}：锚点没找到，变异未施加（视同未证明）")
                continue
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            # 自检：变异必须真的在磁盘上，否则「测试通过」会被误报成守卫无效。
            # 本脚本第一版就把一个实际被杀死的变异报成了存活，所以这一步不是注释级别的。
            if new not in path.read_text(encoding="utf-8"):
                survived.append(f"{name}：变异未落盘（测量无效，不等于守卫无效）")
                continue
            # 必须清字节码：CPython 的 .pyc 失效判据是「秒级 mtime + 文件大小」，
            # 而 M5 的两个函数名**恰好等长**（各 26 字符），同一秒内改写会被判为缓存有效，
            # 于是 pytest 跑的是没被改过的字节码 —— 本脚本第一版就是这样把一个已被杀死的
            # 变异报成「守卫无效」的。等长改名不是罕见情况，是移植代码里最常见的改法。
            stale = path.parent / "__pycache__"
            if stale.is_dir():
                for pyc in stale.glob(f"{path.stem}.*.pyc"):
                    pyc.unlink()
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": str(TMP_CACHE),
                   "PYTHONIOENCODING": "utf-8"}
            result = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", target],
                cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=env,
            )
            if "-v" in sys.argv:
                print(f"--- {name} rc={result.returncode} ---")
                print((result.stdout or result.stderr)[-900:])
            summary = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
            if "no tests ran" in summary or "1 error" in summary and "failed" not in summary:
                # 选择器指错（节点名过期、拼错）时 pytest 什么也没跑，退出码非 0。
                # 让这种情况冒充「守卫无效」比没有守卫更糟 —— 它会把人引向删掉正确的守卫。
                survived.append(f"{name}：测量无效（没有测试被选中）→ {summary}")
                restore(path, original[path])
                continue
            if result.returncode != 0:
                killed.append(f"{name} → {summary}")
            else:
                survived.append(f"{name} 存活（守卫无效）→ {summary}")
            restore(path, original[path])
            assert hashlib.sha256(path.read_bytes()).hexdigest() == hashlib.sha256(original[path]).hexdigest()
    finally:
        for path, data in original.items():
            restore(path, data)

    if wanted:
        # 点名的编号打错一个字，以前是「一条都没跑但什么都不说」—— 那比报错更坏：
        # 我会把「没输出」读成「都验过了」。现在必须显式报「这些编号不存在」并非零退出。
        known = {name.split()[0] for name, *_rest in MUTATIONS}
        ghost = sorted(wanted - known)
        if ghost:
            print(f"这些编号在电池里不存在：{ghost}（打错的编号不许当成『已验证』）", file=sys.stderr)
            return 1
    print(f"杀死 {len(killed)} / 存活 {len(survived)}")
    for line in killed:
        print("  KILLED  ", line)
    for line in survived:
        print("  SURVIVED", line)
    restored = all(hashlib.sha256(p.read_bytes()).hexdigest() == hashlib.sha256(d).hexdigest()
                   for p, d in original.items())
    print("全部文件已按快照还原:", restored)
    return 0 if not survived and restored else 1


if __name__ == "__main__":
    sys.exit(main())
