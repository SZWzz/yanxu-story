"""Construct one safe, terminal transcript from a suspended batch's durable facts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..agent_core.types import ToolCall, ToolResultMessage, TextContent, block_from_json, message_from_json
from ..agent_store_util import operation_effect
from ..agent_tools import _tool_args_hash


@dataclass(frozen=True)
class ResumeMessages:
    """A checkpoint transcript split into durable terminal results and approved work."""

    transcript: tuple[Any, ...]
    terminal_results: tuple[ToolResultMessage, ...]
    execute_calls: tuple[ToolCall, ...]
    calls: tuple[ToolCall, ...]
    blocked_reasons: tuple[str, ...] = ()


def _role(message: Any) -> str:
    return str(message.get("role") or "") if isinstance(message, Mapping) else str(getattr(message, "role", "") or "")


def _call_id(message: Any) -> str:
    return str(message.get("tool_call_id") or "") if isinstance(message, Mapping) else str(getattr(message, "tool_call_id", "") or "")


def _details(message: Any) -> Mapping[str, Any]:
    value = message.get("details") if isinstance(message, Mapping) else getattr(message, "details", None)
    return value if isinstance(value, Mapping) else {}


def _terminal_result(message: Any) -> bool:
    return _role(message) in {"toolResult", "tool"} and "storyide_suspend" not in _details(message)


def _result_signature(message: ToolResultMessage) -> str:
    value = {
        "tool_call_id": message.tool_call_id,
        "tool_name": message.tool_name,
        "content": [
            {key: item for key, item in vars(block).items() if key not in {"text_signature", "thinking_signature"}}
            if hasattr(block, "__dict__") else str(block)
            for block in message.content
        ],
        "is_error": bool(message.is_error),
        "details": message.details,
    }
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def _as_tool_result(message: Any) -> ToolResultMessage:
    if isinstance(message, ToolResultMessage):
        return message
    if isinstance(message, Mapping):
        converted = message_from_json(message)
        if isinstance(converted, ToolResultMessage):
            return converted
    raise ValueError("checkpoint contains a malformed terminal tool result")


def _json_result(
    call: ToolCall,
    value: Any,
    *,
    details: Mapping[str, Any] | None = None,
    is_error: bool = False,
) -> ToolResultMessage:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return ToolResultMessage(
        tool_call_id=call.id,
        tool_name=call.name,
        content=[TextContent(text=text)],
        details=dict(details or {}),
        is_error=is_error,
    )


def _child_wait_result(
    call: ToolCall, interaction: Mapping[str, Any], decision: Mapping[str, Any]
) -> ToolResultMessage | str:
    """子任务等待的终态结果，或者一条「还不能继续」的理由。"""

    status = str(decision.get("child_status") or "")
    details = {
        "kind": "child_result",
        "interaction_id": str(interaction.get("interaction_id") or ""),
    }
    result = decision.get("result") if isinstance(decision.get("result"), Mapping) else {}
    # RB03：完成度/缺项/额度是**与终态并列**的事实 —— 父任务要能看到「查到什么、哪些没查、
    # 为什么停、用了几次」，而不是只收到一句 error。
    outcome_fields: dict[str, Any] = {
        "completion": str(result.get("completion") or "unknown"),
        "stop_reason": str(result.get("stop_reason") or ""),
        "checked": list(result.get("checked") or []),
        "unverified": list(result.get("unverified") or []),
        "budget": dict(result.get("budget") or {}),
    }
    if status == "succeeded":
        payload: dict[str, Any] = {
            "status": "ok",
            "findings": str(result.get("findings") or ""),
            "sources": list(result.get("sources") or []),
            "source": dict(decision.get("source") or {}),
            "version": dict(decision.get("version") or {}),
            **outcome_fields,
        }
        for key in ("truncated", "result_ref", "result_sha256", "result_chars"):
            if result.get(key) is not None:
                payload[key] = result[key]
        if not payload["findings"]:
            return f"child run for tool call {call.id} returned without findings"
        return _json_result(call, payload, details=details)
    if status in {"failed", "cancelled", "refused", "outcome_unknown"}:
        payload = {
            "error": {
                "code": str(decision.get("code") or f"child_{status}"),
                "message": str(decision.get("reason") or "只读子任务没有给出可用结果。"),
            },
            **outcome_fields,
        }
        raw_clarification = result.get("clarification")
        if isinstance(raw_clarification, Mapping):
            c_question = str(raw_clarification.get("question") or "").strip()[:600]
            if c_question:
                c_options = [
                    str(opt).strip()[:200]
                    for opt in (raw_clarification.get("options") or ())
                    if str(opt).strip()
                ][:6]
                payload["clarification"] = {"question": c_question, "options": c_options}
        # 部分结果是有来源的材料：带上它，但**不**改变"这一笔没有完整成功"这个事实。
        partial_findings = str(result.get("findings") or "")
        if partial_findings:
            payload["partial"] = {
                "findings": partial_findings,
                "sources": list(result.get("sources") or []),
                "version": dict(decision.get("version") or {}),
                "completion": outcome_fields["completion"],
                "stop_reason": outcome_fields["stop_reason"],
                "unverified": outcome_fields["unverified"],
                "budget": outcome_fields["budget"],
            }
            if "clarification" in payload:
                payload["partial"]["clarification"] = payload["clarification"]
        return _json_result(
            call,
            payload,
            details={**details, "kind": f"child_{status}"},
            is_error=True,
        )
    return f"child run for tool call {call.id} has not returned a usable result"


def _interaction_index(interactions: Sequence[Mapping[str, Any]], call_ids: set[str]) -> tuple[dict[str, Mapping[str, Any]], list[str]]:
    found: dict[str, Mapping[str, Any]] = {}
    blocked: list[str] = []
    for item in interactions:
        call_id = str(item.get("tool_call_id") or "")
        if call_id not in call_ids:
            continue
        if call_id in found:
            blocked.append(f"tool call {call_id} has multiple interaction records")
        else:
            found[call_id] = item
    return found, blocked


def assemble_resume_messages(
    *,
    checkpoint: Any,
    operations: Sequence[Mapping[str, Any]],
    interactions: Sequence[Mapping[str, Any]],
) -> ResumeMessages:
    """Resolve every suspended call from checkpoint, journal, or author decision.

    This function only reads its inputs. It never calls a tool, commits a domain
    change, or turns an unresolved/unknown operation into a success result.
    """

    calls: list[ToolCall] = []
    for raw in getattr(checkpoint, "tool_calls", ()):
        try:
            call = raw if isinstance(raw, ToolCall) else block_from_json(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(call, ToolCall):
            calls.append(call)
    transcript = [
        message_from_json(message) if isinstance(message, Mapping) else message
        for message in getattr(checkpoint, "messages", ())
    ]
    call_ids = [call.id for call in calls]
    blocked: list[str] = []
    if not calls or any(not call_id for call_id in call_ids):
        blocked.append("checkpoint has no complete suspended tool-call batch")
    if len(set(call_ids)) != len(call_ids):
        blocked.append("checkpoint contains duplicate tool-call IDs")

    calls_by_id = {call.id: call for call in calls}
    call_id_set = set(calls_by_id)
    interactions_by_call, duplicate_interactions = _interaction_index(interactions, call_id_set)
    blocked.extend(duplicate_interactions)
    operations_by_call: dict[str, Mapping[str, Any]] = {}
    mismatched: set[str] = set()
    for operation in operations:
        call_id = str(operation.get("tool_call_id") or "")
        if call_id not in call_id_set:
            continue
        # A provider can reuse an ID. Validate every row before choosing a
        # receipt, including earlier attempts with the same terminal status.
        call = calls_by_id[call_id]
        if (
            operation.get("tool_name") != call.name
            or operation.get("args_hash") != _tool_args_hash(call.arguments)
        ):
            mismatched.add(call_id)
            blocked.append(f"tool call {call_id} does not match the recorded operation")
            continue
        previous = operations_by_call.get(call_id)
        if previous is not None and (
            previous.get("status") != operation.get("status")
            or operation_effect(previous) != operation_effect(operation)
        ):
            mismatched.add(call_id)
            blocked.append(f"tool call {call_id} has conflicting operation states")
            continue
        operations_by_call[call_id] = operation

    existing: dict[str, list[ToolResultMessage]] = {call_id: [] for call_id in call_ids}
    kept_transcript: list[Any] = []
    for message in transcript:
        call_id = _call_id(message)
        if call_id in call_id_set and _role(message) in {"toolResult", "tool"}:
            if _terminal_result(message):
                try:
                    existing[call_id].append(_as_tool_result(message))
                except ValueError as exc:
                    blocked.append(str(exc))
            # Remove both settled results and deferred placeholders here. The
            # unique replacement results are appended after the call batch.
            continue
        kept_transcript.append(message)

    executed = {str(call_id) for call_id in getattr(checkpoint, "executed_tool_call_ids", ())}
    terminal_results: dict[str, ToolResultMessage] = {}
    execute_calls: list[ToolCall] = []
    for call in calls:
        call_id = call.id
        interaction = interactions_by_call.get(call_id)
        operation = operations_by_call.get(call_id)
        operation_status = str((operation or {}).get("status") or "")
        interaction_status = str((interaction or {}).get("status") or "")
        kind = str((interaction or {}).get("kind") or "")

        if call_id in mismatched:
            continue
        if interaction is not None and kind == "approval" and interaction.get("tool_name") != call.name:
            blocked.append(f"tool call {call_id} does not match the approved tool")
            continue
        if interaction is not None and interaction_status != "resolved":
            blocked.append(f"tool call {call_id} is waiting for an author decision")
            continue
        if operation_status in {"planned", "running", "outcome_unknown", "unknown"}:
            blocked.append(f"tool call {call_id} has an unknown operation outcome")
            continue

        recorded = existing.get(call_id) or []
        if any(result.tool_name != call.name for result in recorded):
            blocked.append(f"tool call {call_id} does not match the recorded tool result")
            continue
        operation_result = (operation or {}).get("result")
        effect = operation_effect(operation or {})
        if effect == "applied":
            terminal_results[call_id] = _json_result(
                call,
                operation_result,
                details={
                    "replayed": True,
                    "operation_id": str((operation or {}).get("operation_id") or ""),
                    "args_hash": str((operation or {}).get("args_hash") or ""),
                },
            )
            continue
        if operation_status == "reconciled" and effect == "not_applied":
            if any(not result.is_error for result in recorded):
                blocked.append(f"tool call {call_id} has a success result contradicting the ledger")
                continue
            # Reconciliation proved the old write did not land. Keep the
            # receipt immutable and let the resolved approval re-enter the
            # gateway, which creates a fresh attempt-scoped operation row.
            operation_status = ""
        elif operation_status == "reconciled":
            blocked.append(f"tool call {call_id} has an unreconciled applied state")
            continue
        if operation_status in {"failed", "stale"}:
            error = (operation or {}).get("error")
            code = str(error.get("code") or "tool_execution_failed") if isinstance(error, Mapping) else "tool_execution_failed"
            terminal_results[call_id] = _json_result(
                call,
                {"error": {"code": "approval_stale" if operation_status == "stale" else code}},
                details={"kind": "approval_stale" if operation_status == "stale" else "tool_execution_failed"},
                is_error=True,
            )
            continue
        if recorded:
            signatures = {_result_signature(result) for result in recorded}
            if len(signatures) != 1:
                blocked.append(f"tool call {call_id} has conflicting terminal results")
                continue
            terminal_results[call_id] = recorded[0]
            continue
        if call_id in executed:
            blocked.append(f"tool call {call_id} was marked executed without a durable result")
            continue

        if interaction is None:
            blocked.append(f"tool call {call_id} has no durable decision or terminal result")
            continue
        decision = interaction.get("decision")
        decision = decision if isinstance(decision, Mapping) else {}
        if kind == "question":
            if "answer" not in decision:
                blocked.append(f"question tool call {call_id} has no durable author answer")
                continue
            terminal_results[call_id] = _json_result(
                call,
                {"status": "answered", "answer": str(decision.get("answer") or "")},
                details={"kind": "question_answer", "interaction_id": str(interaction.get("interaction_id") or "")},
            )
            continue
        if kind == "approval" and decision.get("approved") is False:
            reason = str(decision.get("reason") or "该工具调用已被作者拒绝。")
            terminal_results[call_id] = _json_result(
                call,
                {"error": {"code": "approval_denied", "message": reason}},
                details={"kind": "approval_denied", "interaction_id": str(interaction.get("interaction_id") or "")},
                is_error=True,
            )
            continue
        if kind == "approval" and decision.get("approved") is True:
            execute_calls.append(call)
            continue
        if kind == "child_wait":
            # 只读子任务：父任务在委派那一刻挂起（释放自己的执行槽），结果是**子运行**回来之后由
            # 服务端写进这条交互记录的。这里只读它，并把三种结局分成「带回结果的终态」与
            # 「明确的失败」——没有结果的等待必须继续阻塞，不许当成「孩子说没事」。
            child = _child_wait_result(call, interaction, decision)
            if isinstance(child, str):
                blocked.append(child)
                continue
            terminal_results[call_id] = child
            continue
        blocked.append(f"tool call {call_id} has an unsupported or incomplete interaction decision")

    child_wait_ids = [
        call.id
        for call in calls
        if call.id in terminal_results
        and str((interactions_by_call.get(call.id) or {}).get("kind") or "") == "child_wait"
    ]
    if len(child_wait_ids) >= 2:
        _BATCH_INLINE_CAP = 48_000
        _BATCH_INLINE_FLOOR = 2_000
        parsed_entries: list[tuple[str, dict[str, Any], str, int]] = []
        total_inline_chars = 0
        for cid in child_wait_ids:
            msg = terminal_results[cid]
            if not msg.content or not isinstance(msg.content[0], TextContent):
                continue
            try:
                body = json.loads(msg.content[0].text)
            except (TypeError, ValueError):
                continue
            if not isinstance(body, dict):
                continue
            if body.get("status") == "ok" and isinstance(body.get("findings"), str):
                target_kind = "ok"
                length = len(body["findings"])
            elif isinstance(body.get("partial"), dict) and isinstance(body["partial"].get("findings"), str):
                target_kind = "partial"
                length = len(body["partial"]["findings"])
            else:
                continue
            parsed_entries.append((cid, body, target_kind, length))
            total_inline_chars += length
        if total_inline_chars > _BATCH_INLINE_CAP and parsed_entries:
            for cid, body, target_kind, length in parsed_entries:
                share = max(_BATCH_INLINE_FLOOR, (_BATCH_INLINE_CAP * length) // total_inline_chars)
                if length <= share:
                    continue
                if target_kind == "ok":
                    body["findings"] = body["findings"][:share]
                    body["truncated"] = True
                else:
                    body["partial"]["findings"] = body["partial"]["findings"][:share]
                    body["partial"]["truncated"] = True
                    body["truncated"] = True
                old_msg = terminal_results[cid]
                terminal_results[cid] = ToolResultMessage(
                    tool_call_id=old_msg.tool_call_id,
                    tool_name=old_msg.tool_name,
                    content=[TextContent(text=json.dumps(body, ensure_ascii=False, separators=(",", ":"), default=str))],
                    details=dict(old_msg.details),
                    is_error=old_msg.is_error,
                )

    return ResumeMessages(
        transcript=tuple(kept_transcript),
        terminal_results=tuple(terminal_results[call.id] for call in calls if call.id in terminal_results),
        execute_calls=tuple(execute_calls) if not blocked else (),
        calls=tuple(calls),
        blocked_reasons=tuple(dict.fromkeys(blocked)),
    )
