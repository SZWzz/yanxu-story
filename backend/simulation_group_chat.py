"""Author-driven group-chat helpers extracted from ``agent_simulation_runner.py``."""

from __future__ import annotations

import time
from typing import Any, Mapping, Sequence

from yanxu_harness.events import EventVisibility

from .group_chat_context import effective_group_chat_tools, has_read_permission
from .story_simulation_rules import (
    SimulationCastMember,
    SimulationValidationError,
    non_director_actor_ids,
)

# Hermes Desktop group-chat bounds: one author send starts at most three serial
# member rounds and at most ten member calls. Mentions scope the opening round;
# later rounds return to the room unless a member stays silent for a full round.
GROUP_CHAT_MAX_ROUNDS = 3
GROUP_CHAT_MAX_CALLS = 10
GROUP_CHAT_MAX_TURNS_PER_ACTOR = 2
GROUP_CHAT_MODES = {"group_chat", "collaboration"}


class GroupChatBusy(RuntimeError):
    """A group chat already has an author-driven run in progress."""


class _Cancelled(Exception):
    pass


class GroupChatConflict(RuntimeError):
    """A client message id was reused with different text."""


def _chat_mode_required(binding: Mapping[str, Any]) -> None:
    mode = str(binding.get("room_mode") or "simulation").strip().lower()
    if mode not in GROUP_CHAT_MODES:
        raise SimulationValidationError(
            "group_chat_required",
            "剧情推演场次不使用群聊消息；请进入推演剧场推进回合。",
        )


def _simulation_mode_required(binding: Mapping[str, Any]) -> None:
    """A group chat only advances on an explicit author message."""
    mode = str(binding.get("room_mode") or "simulation").strip().lower()
    if mode in GROUP_CHAT_MODES:
        raise SimulationValidationError(
            "group_chat_requires_message",
            "作者群聊只能由你发送消息驱动；自动推演请到「推演剧场」。",
        )


def parse_actor_mentions(text: str, cast: Sequence[SimulationCastMember]) -> list[str]:
    """Resolve explicit @handles to the room roster without touching unknown tags."""
    candidates: list[tuple[str, str]] = []
    for member in cast:
        for token in (member.name, member.actor_id):
            clean = token.strip()
            if clean:
                candidates.append((clean, member.actor_id))
    candidates.sort(key=lambda item: len(item[0]), reverse=True)
    found: list[str] = []
    body = str(text or "")
    idx = 0
    while idx < len(body):
        if body[idx] != "@":
            idx += 1
            continue
        tail = body[idx + 1 :]
        for token, actor_id in candidates:
            if tail.startswith(token) and actor_id not in found:
                after = tail[len(token):]
                # A name is a complete mention, not a prefix of ordinary prose.
                if after and not after[0].isspace() and after[0] not in ",.;:!?，。；：！？、）)]】」』〉》\"'":
                    continue
                found.append(actor_id)
                idx += len(token)
                break
        idx += 1
    return found


def _resolve_handoff_targets(
    reply: Mapping[str, Any],
    public_text: str,
    cast: Sequence[SimulationCastMember],
    *,
    sender_id: str,
) -> tuple[list[str], str]:
    """Merge structured ``handoff_to`` with inline ``@name`` mentions, deduped and self-excluded."""
    by_id = {m.actor_id: m.actor_id for m in cast}
    by_name = {m.name.strip(): m.actor_id for m in cast if m.name.strip()}
    raw_handoff = reply.get("handoff_to")
    raw_list: list[str] = []
    if isinstance(raw_handoff, str) and raw_handoff.strip():
        raw_list = [raw_handoff.strip()]
    elif isinstance(raw_handoff, (list, tuple)):
        raw_list = [str(item).strip() for item in raw_handoff if str(item).strip()]
    resolved: list[str] = []
    for token in raw_list:
        aid = by_id.get(token) or by_name.get(token)
        if aid and aid != sender_id and aid not in resolved:
            resolved.append(aid)
    for mentioned in parse_actor_mentions(public_text, cast):
        if mentioned != sender_id and mentioned not in resolved:
            resolved.append(mentioned)
    task_text = str(reply.get("handoff_task") or "").strip()[:300]
    return resolved, task_text


def _order_group_chat_targets(
    target_ids: Sequence[str],
    cast_by_id: Mapping[str, SimulationCastMember],
    meta_by_id: Mapping[str, Mapping[str, Any] | None],
) -> list[str]:
    """Place members with read-only data permissions ahead of analysis-only members."""
    readers: list[str] = []
    others: list[str] = []
    seen: set[str] = set()
    for aid in target_ids:
        if aid in seen or aid not in cast_by_id:
            continue
        seen.add(aid)
        member = cast_by_id[aid]
        saved = meta_by_id.get(aid)
        is_default = bool((saved or {}).get("is_default")) or aid == "default"
        tools = effective_group_chat_tools(member.allowed_tools, saved, is_default=is_default)
        if has_read_permission(tools):
            readers.append(aid)
        else:
            others.append(aid)
    return readers + others


def _chat_run_state_from_events(
    events: Sequence[Mapping[str, Any]],
    *,
    cast: Sequence[SimulationCastMember],
    manifest: Mapping[str, Any] | None = None,
    run_id: str = "",
    binding: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Recover a manual group-chat loop for this run from durable transcript rows."""
    cast_by_id = {m.actor_id: m for m in cast}
    if run_id:
        relevant = [e for e in events if e["value"].get("run_id") == run_id]
    else:
        author_rows = [e for e in events if e["value"].get("event_type") == "author_message"]
        if not author_rows:
            return {}
        run_id = str(author_rows[-1]["value"].get("run_id") or "")
        relevant = [e for e in events if e["value"].get("run_id") == run_id]
    if not run_id or not relevant:
        return {}
    author_rows = [e for e in relevant if e["value"].get("event_type") == "author_message"]
    author = author_rows[0]["value"] if author_rows else {}
    failed_rows = [e for e in relevant if e["value"].get("event_type") == "run_failed"]
    cancelled_rows = [e for e in relevant if e["value"].get("event_type") == "run_cancelled"]
    failed = failed_rows[-1]["value"] if failed_rows else {}
    round_index = int(failed.get("round_index") or 0) if failed else 0
    done = {
        (int(e["value"].get("round_index") or 0), str(e["value"].get("actor_id") or ""))
        for e in relevant
        if e["value"].get("event_type") in {"actor_message", "member_skipped"}
    }
    calls = len([e for e in relevant if e["value"].get("event_type") in {"actor_message", "member_skipped", "run_failed"}])
    pending = [str(aid) for aid in (failed.get("pending_actor_ids") or ()) if str(aid) in cast_by_id]
    if not pending and failed:
        pending = [str(failed.get("actor_id") or "")]
    status = "failed" if failed and not cancelled_rows else ("cancelled" if cancelled_rows else "completed")
    participant_ids = list(non_director_actor_ids(cast) or [m.actor_id for m in cast])
    targets = [aid for aid in (author.get("mention_actor_ids") or ()) if aid in cast_by_id] or participant_ids
    if not targets:
        targets = participant_ids
    rounds_completed = len({int(e["value"].get("round_index") or 0) for e in relevant
                            if e["value"].get("event_type") == "actor_message"}) if status == "completed" else max(0, round_index)
    all_silent = bool(relevant) and status == "completed" and not any(
        e["value"].get("event_type") == "actor_message" for e in relevant
    )
    return {
        "run_id": run_id,
        "status": status,
        "round_index": round_index,
        "pending_actor_ids": pending,
        "completed_keys": done,
        "calls_made": calls,
        "rounds_completed": rounds_completed,
        "quiet": all_silent,
        "targets": targets,
        "author_text": str(author.get("public_text") or ""),
        "author_message_id": str(author.get("message_id") or ""),
    }


def _build_chat_failure_payload(
    *,
    run_id: str,
    round_index: int,
    actor_id: str,
    actor_name: str,
    role_kind: str,
    error_text: str,
    pending_ids: Sequence[str],
) -> dict[str, Any]:
    return {
        "event_type": "run_failed",
        "run_id": run_id,
        "round_index": round_index,
        "actor_id": actor_id,
        "name": actor_name,
        "role_kind": role_kind,
        "error": error_text,
        "pending_actor_ids": list(pending_ids),
        "public_text": "",
        "visibility": EventVisibility.PUBLIC.value,
        "created_at": time.time(),
    }
