"""0.6.0 P08 第 3 片：core event → 产品事件投影。

浏览器、时间线、SSE 与 `agent_store.append_event` 吃的是 `agent_harness.HarnessEvent` 那一套
词汇（24 个产品事件类型）。本模块把 Python core 的事件翻译成同一套，**而不是另起一套**：
现网那条 `_record_harness_event` → 落库 → SSE 的管线（含 1,024 字符增量合并、
`bounded_value` 上限、终态与历史同事务）因此一行都不用改，也不会出现「两条引擎两套事件语义」。

三条边界都是上面那条链的既有事实，不是这里新立的规矩：

* `run_started` / `model_started` / `run_queued` / `assistant_message_completed` /
  `artifact_*` 由宿主服务与 `finalize_success` 发 —— 投影重复发就是时间线里的第二个 `run_started`。
* 失败与取消在 core 里是**终态消息**（`stop_reason=error|aborted`），不是异常。所以「这次到底
  成没成」必须由投影显式说出，不能跟着 `agent_end` 一起被当成成功。
* `code → 作者可读中文` 的映射归服务（`agent_service.py:1907-1917`）；这里只带 `code` 与原始
  `message`，`retryable` 沿用服务那一条规则（`code != "invalid_model_output"`）。
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping, Sequence

from ..agent_capability_status import normalize_status_record
from ..agent_core.events import (
    AgentEnd,
    AgentStart,
    MessageEnd,
    MessageStart,
    MessageUpdate,
    ToolExecutionEnd,
    ToolExecutionStart,
    ToolExecutionUpdate,
    TurnEnd,
    TurnStart,
)
from ..agent_core.types import AssistantMessage, StopReason, ThinkingContent, Usage
from ..agent_harness import HarnessEvent
from ..agent_limits import bounded_value
from .tools import SUSPEND_KEY

__all__ = ["EventProjector", "PUBLIC_VALUE_CHARS"]

# 与 `agent_harness._public_value` 同一个上限：投影不开了第二把尺子。
PUBLIC_VALUE_CHARS = 4_000
THINKING_DELTA_EVENT_CHARS = 512
MAX_THINKING_CHARS = 80_000
_NON_RETRYABLE_CODES = frozenset({"invalid_model_output"})
_HANDLED_EVENT_TYPES = frozenset(
    event_type.__name__ for event_type in (
        AgentStart, AgentEnd, TurnStart, TurnEnd, MessageStart, MessageEnd,
        MessageUpdate, ToolExecutionStart, ToolExecutionUpdate, ToolExecutionEnd,
    )
)


def _public(value: Any) -> Any:
    """有界 + 脱离引用：`bounded_value` 在没超限时**原样返回**，所以直接把 core 的活对象放进事件，
    等于让一条已经入队的事件继续指着会被改的字典（P04 §5 点名的正是这个）。
    先 JSON 往返一次：既保证落库/ SSE 拿到的是 plain data，也保证投影拿到的是副本。
    """
    try:
        copied = json.loads(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        copied = str(value)
    return bounded_value(copied, PUBLIC_VALUE_CHARS)


def _text_of(message: Any) -> str:
    blocks = getattr(message, "content", None) or []
    return "".join(getattr(block, "text", "") or "" for block in blocks if getattr(block, "type", None) == "text")


def _is_stale_rejection(event: ToolExecutionEnd) -> bool:
    text = _text_of_result(event.result)
    return event.is_error and ("approval_stale" in text.lower() or "approved preview is stale" in text.lower())


def _text_of_result(result: Any) -> str:
    if isinstance(result, Mapping):
        parts = []
        for block in result.get("content") or []:
            parts.append(getattr(block, "text", "") or (block.get("text", "") if isinstance(block, Mapping) else str(block)))
        return " ".join(parts)
    return str(result or "")


def _public_result(result: Any, text: str) -> Any:
    """外发 handler 自己的结果，而不是 core 的 ToolReturn 外壳。

    外壳是 `{content:[TextContent(text=<json>)], details, usage, terminate}`：把它发出去既改了
    pre-P10 的公开形状（旧树发的是 handler 那个 dict），也把内部表示送到浏览器 —— 同一格守卫
    见 `tests/agent_runtime/test_core_provider_multiround.py`。
    """
    if isinstance(result, Mapping) and "content" in result and "details" in result:
        if not text:
            return {}
        try:
            decoded = json.loads(text)
        except ValueError:
            return text  # 工具回的就是一段话：发那段话，不发 repr
        return _public(decoded) if isinstance(decoded, Mapping) else text
    return _public(result)


def _business_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or len(candidate) > 240 or any(ord(char) < 32 or ord(char) == 127 for char in candidate):
        return None
    return candidate


def _unknown_story_apply_result(applied: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "story_proposal_apply",
        "state": "unknown",
        "requested_count": None,
        "committed_count": None,
        "already_committed_count": None,
        "failed_count": None,
        "not_attempted_count": None,
        "complete": False,
        "applied": applied or [],
        "failed": [],
        "not_attempted_proposal_ids": [],
    }


def _project_story_apply_business_result(result: Any) -> dict[str, Any]:
    """Project only verifiable apply facts; tool success alone is not business success."""
    if not isinstance(result, Mapping):
        return _unknown_story_apply_result()

    raw_applied = result.get("applied")
    raw_not_attempted = result.get("not_attempted_proposal_ids")
    applied: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    not_attempted: list[str] = []
    malformed = not isinstance(raw_applied, (list, tuple)) or len(raw_applied) > 64
    malformed = malformed or not isinstance(raw_not_attempted, (list, tuple)) or len(raw_not_attempted) > 64

    if isinstance(raw_applied, (list, tuple)):
        for item in raw_applied[:64]:
            if not isinstance(item, Mapping):
                malformed = True
                continue
            proposal_id = _business_id(item.get("proposal_id"))
            status = item.get("status")
            if proposal_id is None or status not in {"committed", "already_committed"}:
                malformed = True
                continue
            row: dict[str, Any] = {"proposal_id": proposal_id, "status": status, "commit_id": None}
            if status == "committed":
                commit_id = _business_id(item.get("commit_id"))
                if commit_id is None:
                    malformed = True
                    continue
                row["commit_id"] = commit_id
            applied.append(row)

    raw_failed = result.get("failed")
    if raw_failed is not None:
        if not isinstance(raw_failed, Mapping):
            malformed = True
        else:
            proposal_id = _business_id(raw_failed.get("proposal_id"))
            code = raw_failed.get("code")
            if (
                proposal_id is None
                or not isinstance(code, str)
                or not 1 <= len(code) <= 100
                or not all(char.isalnum() or char in "_.-" for char in code)
            ):
                malformed = True
            else:
                failed.append({"proposal_id": proposal_id, "code": code})

    if isinstance(raw_not_attempted, (list, tuple)):
        for value in raw_not_attempted[:64]:
            proposal_id = _business_id(value)
            if proposal_id is None:
                malformed = True
                continue
            not_attempted.append(proposal_id)

    identities = [row["proposal_id"] for row in applied]
    identities.extend(row["proposal_id"] for row in failed)
    identities.extend(not_attempted)
    if len(identities) != len(set(identities)):
        malformed = True

    counts = [
        result.get("requested_count"),
        result.get("committed_count"),
        result.get("already_committed_count"),
        result.get("failed_count"),
    ]
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 64 for value in counts):
        malformed = True
        requested_count = committed_count = already_committed_count = failed_count = None
    else:
        requested_count, committed_count, already_committed_count, failed_count = counts

    complete_flag = result.get("complete")
    if not isinstance(complete_flag, bool):
        malformed = True
    if not malformed:
        assert requested_count is not None and committed_count is not None
        assert already_committed_count is not None and failed_count is not None
        counts_match = (
            committed_count == sum(row["status"] == "committed" for row in applied)
            and already_committed_count == sum(row["status"] == "already_committed" for row in applied)
            and failed_count == len(failed)
            and requested_count == len(applied) + len(failed) + len(not_attempted)
        )
        expected_complete = counts_match and failed_count == 0 and not not_attempted
        if not counts_match or complete_flag != expected_complete:
            malformed = True

    if malformed:
        return _unknown_story_apply_result(applied)

    assert requested_count is not None and committed_count is not None
    assert already_committed_count is not None and failed_count is not None
    return {
        "schema_version": 1,
        "kind": "story_proposal_apply",
        "state": "complete" if complete_flag else "partial",
        "requested_count": requested_count,
        "committed_count": committed_count,
        "already_committed_count": already_committed_count,
        "failed_count": failed_count,
        "not_attempted_count": len(not_attempted),
        "complete": complete_flag,
        "applied": applied,
        "failed": failed,
        "not_attempted_proposal_ids": not_attempted,
    }


class EventProjector:
    """一次运行的事件投影。有状态是必要的：usage/请求数/工具数要累计到 `agent_end` 才说得清。"""

    def __init__(self, *, started_at: float | None = None) -> None:
        self._started_at = time.monotonic() if started_at is None else started_at
        self._requests = 0
        self._tool_calls = 0
        self._input_tokens = 0
        self._max_input_tokens = 0
        self._cache_read_tokens = 0
        self._output_tokens = 0
        self._total_tokens = 0
        self._cost_total = 0.0
        self._thinking_chars = 0
        self._message_thinking_text = ""
        # 「哪一项有任何一次没报」——报不出来的项就是未知，不是 0。
        self._unknown: set[str] = set()

    # -- 宿主侧记账 --------------------------------------------------------------

    def note_request(self, usage: Usage | None) -> None:
        """一次模型请求。`Usage` 里 `None` 是「厂商没报」，与「报了 0」是两种事实（计划 §4.2）。

        累计口径：**有任何一次没报，这个总量就是未知**。把下界当总数报给宿主，等于伪造一次
        计费与预算事实 —— 那正是 §4.2 禁的事。`requests`/`tool_calls` 是宿主自己数出来的，
        不依赖厂商报不报。
        """
        self._requests += 1
        if usage is None:
            self._unknown.add("input")
            self._unknown.add("cache_read")
            self._unknown.add("output")
            self._unknown.add("total")
            self._unknown.add("cost")
            return
        if usage.input is None:
            self._unknown.add("input")
        else:
            self._input_tokens += usage.input
            self._max_input_tokens = max(self._max_input_tokens, usage.input)
        if usage.cache_read is None:
            self._unknown.add("cache_read")
        else:
            self._cache_read_tokens += usage.cache_read
        if usage.output is None:
            self._unknown.add("output")
        else:
            self._output_tokens += usage.output
        if usage.total_tokens is None:
            self._unknown.add("total")
        else:
            self._total_tokens += usage.total_tokens
        try:
            self._cost_total += float(usage.cost) if usage.cost is not None else 0.0
        except (TypeError, ValueError):
            self._cost_total = 0.0
        if usage.cost is None:
            self._unknown.add("cost")

    # -- 投影 -------------------------------------------------------------------

    def project(self, event: Any) -> list[HarnessEvent]:
        kind = type(event).__name__
        if kind not in _HANDLED_EVENT_TYPES:
            # 静默丢掉 = 浏览器少一段而没人知道；core 以后加事件必须在这里显式表态。
            raise ValueError(f"EventProjector 不认识 core 事件 {kind}（type={getattr(event, 'type', '?')!r}）；要么映射，要么显式丢弃")

        if isinstance(event, ToolExecutionStart):
            self._tool_calls += 1
            return [
                HarnessEvent(
                    "tool_requested",
                    "requested",
                    {
                        "tool_name": event.tool_name,
                        "tool_call_id": event.tool_call_id,
                        "args": _public(dict(event.args or {})),
                    },
                )
            ]

        if isinstance(event, ToolExecutionEnd):
            return self._tool_finished(event)

        if isinstance(event, MessageStart):
            self._message_thinking_text = ""
            return []

        if isinstance(event, MessageUpdate):
            frame = event.assistant_message_event
            frame_type = frame.get("type") if isinstance(frame, Mapping) else getattr(frame, "type", None)
            if frame_type == "text_delta":
                delta = str(frame.get("text_delta") or "") if isinstance(frame, Mapping) else ""
                if not delta:
                    return []
                return [HarnessEvent("assistant_message_delta", "running", {"text_delta": delta})]
            if frame_type == "thinking_delta":
                raw_delta = frame.get("thinking_delta") if isinstance(frame, Mapping) else None
                delta = raw_delta if isinstance(raw_delta, str) else ""
                return self._queue_thinking(delta)
            return []  # 原始 provider 帧与工具增量不投影

        if isinstance(event, MessageEnd):
            return self._sync_message_thinking(event.message)

        if isinstance(event, AgentEnd):
            synced: list[HarnessEvent] = []
            if event.messages:
                synced = self._sync_message_thinking(event.messages[-1])
            return [*synced, *self._agent_end(event)]

        return []  # message_start / message_end / turn_* / agent_start：宿主服务与 finalize 负责

    def _sync_message_thinking(self, message: Any) -> list[HarnessEvent]:
        blocks = getattr(message, "content", None) or []
        complete = "".join(
            block.thinking
            for block in blocks
            if isinstance(block, ThinkingContent)
            and block.redacted is not True
            and isinstance(block.thinking, str)
        )
        if complete.startswith(self._message_thinking_text):
            return self._queue_thinking(complete[len(self._message_thinking_text):])
        return []

    def _queue_thinking(self, delta: str) -> list[HarnessEvent]:
        remaining = MAX_THINKING_CHARS - self._thinking_chars
        accepted = delta[:max(0, remaining)]
        if not accepted:
            return []
        self._thinking_chars += len(accepted)
        self._message_thinking_text += accepted
        return [
            HarnessEvent(
                "assistant_thinking_delta",
                "running",
                {
                    "activity": "thinking",
                    "thinking_delta": accepted[index:index + THINKING_DELTA_EVENT_CHARS],
                },
            )
            for index in range(0, len(accepted), THINKING_DELTA_EVENT_CHARS)
        ]

    def _tool_finished(self, event: ToolExecutionEnd) -> list[HarnessEvent]:
        details = event.result.get("details") if isinstance(event.result, Mapping) else None
        if isinstance(details, Mapping) and details.get(SUSPEND_KEY) is not None:
            return self._suspension(event, details)

        text = _text_of_result(event.result)
        failed = bool(event.is_error)
        public_result = _public_result(event.result, text)
        if event.tool_name == "request_tool_capabilities" and isinstance(details, Mapping):
            # The service records queued receipts before it dispatches the next
            # model request. The bounded model text can omit receipt identities.
            statuses = details.get("capability_statuses")
            if isinstance(statuses, list):
                rows = [row for source in statuses[:3] if (row := normalize_status_record(source))]
                if rows:
                    visible = public_result if isinstance(public_result, Mapping) else {}
                    public_result = {**visible, "groups": rows}
        if event.tool_name == "apply_story_proposals":
            business_result = _project_story_apply_business_result(public_result)
            if isinstance(public_result, Mapping):
                public_result = {**public_result, "business_result": business_result}
            else:
                public_result = {"business_result": business_result}
        payload = {
            "tool_name": event.tool_name,
            "tool_call_id": event.tool_call_id,
            "outcome": "failed" if failed else "success",
            "result": _public(public_result),
            "error": _public(text) if failed else None,
        }
        events = [HarnessEvent("tool_finished", "failed" if failed else "succeeded", payload)]
        if _is_stale_rejection(event):
            events.append(
                HarnessEvent(
                    "approval_stale",
                    "failed",
                    {"code": "approval_stale", "message": "审批预览已过期，目标内容发生变化，请重新审批。"},
                )
            )
        return events

    def _suspension(self, event: ToolExecutionEnd, details: Mapping[str, Any]) -> list[HarnessEvent]:
        metadata = dict(details.get(SUSPEND_KEY) or {})
        args = dict(metadata.get("args") or {}) if isinstance(metadata.get("args"), Mapping) else {}
        kind = str(metadata.get("kind") or "")
        if kind == "approval":
            return [
                HarnessEvent(
                    "approval_required",
                    "waiting_user",
                    {
                        "approvals": [
                            {
                                "tool_name": event.tool_name,
                                "tool_call_id": event.tool_call_id,
                                "args": _public(args),
                            }
                        ]
                    },
                )
            ]
        event_type = "child_wait_registered" if kind == "child_wait" else "user_question_required"
        return [
            HarnessEvent(
                event_type,
                "waiting_user",
                {
                    "calls": [
                        {
                            "tool_name": event.tool_name,
                            "tool_call_id": event.tool_call_id,
                            "args": _public(args),
                            "metadata": _public(metadata),
                        }
                    ]
                },
            )
        ]

    def _agent_end(self, event: AgentEnd) -> list[HarnessEvent]:
        terminal = _terminal_message(event.messages)
        events: list[HarnessEvent] = []
        if terminal is None:
            events.append(HarnessEvent("run_usage", "reported", self.usage_payload()))
            return events
        if terminal.stop_reason is StopReason.ABORTED:
            return [HarnessEvent("run_canceled", "canceled", {"message": terminal.error_message or "已取消"})]
        code, _, detail = (terminal.error_message or "agent_failed").partition(":")
        events.append(
            HarnessEvent(
                "run_failed",
                "failed",
                {
                    "code": code.strip() or "agent_failed",
                    "message": detail.strip() or "模型服务失败，未生成可确认的回答。",
                    "retryable": (code.strip() or "agent_failed") not in _NON_RETRYABLE_CODES,
                    "partial_text": _text_of(terminal),
                    "degraded": False,
                },
            )
        )
        return events

    def usage_payload(self) -> dict[str, Any]:
        def known(field: str, value: Any) -> Any:
            return None if field in self._unknown else value

        return {
            # 这两项是宿主数出来的事实，与厂商报不报 usage 无关。
            "requests": self._requests,
            "tool_calls": self._tool_calls,
            "input_tokens": known("input", self._input_tokens),
            "cache_read_tokens": known("cache_read", self._cache_read_tokens),
            # Context use is the largest individual provider request, not the sum
            # of requests made while the Agent calls tools and continues its turn.
            "max_input_tokens": known("input", self._max_input_tokens),
            "output_tokens": known("output", self._output_tokens),
            "total_tokens": known("total", self._total_tokens),
            "cost": known("cost", f"{self._cost_total:g}"),
            "duration_ms": int((time.monotonic() - self._started_at) * 1000),
        }


def _terminal_message(messages: Sequence[Any]) -> AssistantMessage | None:
    """最后一个 assistant 消息；只有 error/aborted 才算终态失败。"""
    for message in reversed(list(messages)):
        if isinstance(message, AssistantMessage):
            if message.stop_reason in (StopReason.ERROR, StopReason.ABORTED):
                return message
            return None
    return None
