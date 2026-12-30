"""Bounded, project-local tools for searching and opening Agent conversation history."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .agent_store import AgentStore
from .agent_tool_contracts import AgentToolContext
from .agent_tool_schemas import OpenAgentHistoryArgs, SearchAgentHistoryArgs
from .agent_tool_scope import scope_history_for_turn, tool_scope


def _text_content(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        str(block.get("text") or "")
        for block in content
        if isinstance(block, Mapping) and str(block.get("type") or "") == "text"
    )


def _scoped_session_history(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    session_id: str,
) -> list[dict[str, Any]] | None:
    session = AgentStore(ctx.store).get_session(session_id)
    if session is None:
        return None
    history = session.get("message_history")
    if not isinstance(history, list):
        return []
    scoped, _actions = scope_history_for_turn(
        ctx.store,
        [dict(item) for item in history if isinstance(item, Mapping)],
        purpose_applied=str(active.get("purpose_applied") or "pov_missing"),
        viewer_entity_id=str(active.get("viewer_entity_id") or "") or None,
        story_position_id=str(active.get("story_position_id") or "") or None,
        reader_position_id=str(active.get("reader_position_id") or "") or None,
        scope=str(active.get("scope") or "pov"),
        chapter_id=str(ctx.context_snapshot.get("chapter_id") or "") or None,
        notes_root=str(Path(ctx.notes_root)),
        workspace_root=str(Path(ctx.workspace_root or ctx.notes_root)),
        context=ctx.context_snapshot,
    )
    return scoped


def _speaker_texts(history: list[dict[str, Any]], speaker: str) -> list[str]:
    role = "user" if speaker == "user" else "assistant"
    return [
        text
        for item in history
        if str(item.get("role") or "") == role
        if (text := _text_content(item))
    ]


async def search_agent_history(
    ctx: AgentToolContext,
    args: SearchAgentHistoryArgs,
) -> dict[str, Any]:
    """Search only visible user/assistant messages, then recheck current POV policy."""

    active = tool_scope(ctx, allow_missing_pov=True)
    store = AgentStore(ctx.store)
    result = store.search_history(args.query, session_id=args.session_id, limit=args.limit)
    if result.get("status") != "ok":
        return {"project_id": ctx.project_id, "scope": active, **result}

    scoped_history_by_session: dict[str, list[dict[str, Any]] | None] = {}
    visible: list[dict[str, Any]] = []
    withheld_count = 0
    for row in result.get("results", []):
        session_id = str(row.get("session_id") or "")
        speaker = str(row.get("speaker") or "")
        if speaker not in {"user", "assistant"}:
            continue
        if active.get("filtered") or active.get("missing_viewer"):
            if session_id not in scoped_history_by_session:
                scoped_history_by_session[session_id] = _scoped_session_history(ctx, active, session_id)
            scoped = scoped_history_by_session[session_id]
            excerpt = str(row.get("excerpt") or "").removeprefix("…").removesuffix("…")
            if scoped is None or not excerpt or not any(
                excerpt in text for text in _speaker_texts(scoped, speaker)
            ):
                withheld_count += 1
                continue
        visible.append(dict(row))

    return {
        "project_id": ctx.project_id,
        "query": args.query,
        "scope": active,
        "results": visible,
        "withheld_count": withheld_count,
        "retrieval": {"channel": "lexical_history", "facts_are_not_canon": True},
    }


async def open_agent_history(
    ctx: AgentToolContext,
    args: OpenAgentHistoryArgs,
) -> dict[str, Any]:
    """Open one project-local historical turn after applying the current scope."""

    active = tool_scope(ctx, allow_missing_pov=True)
    store = AgentStore(ctx.store)
    result = store.open_history(
        args.session_id,
        args.turn_id,
        speaker=args.speaker,
        max_chars=args.max_chars,
    )
    if result.get("status") != "ok":
        return {"project_id": ctx.project_id, "scope": active, **result}
    if not (active.get("filtered") or active.get("missing_viewer")):
        return {**result, "scope": active, "facts_are_not_canon": True}

    scoped = _scoped_session_history(ctx, active, args.session_id)
    if scoped is None:
        return {"project_id": ctx.project_id, "scope": active, "status": "not_found"}
    messages = result.get("messages")
    original_messages = messages if isinstance(messages, list) else [result]
    visible: list[dict[str, Any]] = []
    withheld_count = 0
    for message in original_messages:
        if not isinstance(message, Mapping):
            continue
        speaker = str(message.get("speaker") or "")
        content = str(message.get("content") or "")
        if speaker not in {"user", "assistant"}:
            continue
        if content and any(content in text for text in _speaker_texts(scoped, speaker)):
            visible.append(dict(message))
        else:
            withheld_count += 1
    if not visible:
        return {
            "project_id": ctx.project_id,
            "scope": active,
            "status": "withheld_by_scope",
            "withheld_count": withheld_count,
        }
    if messages is None and len(visible) == 1:
        return {
            **visible[0],
            "scope": active,
            "facts_are_not_canon": True,
            "withheld_count": withheld_count,
        }
    return {
        "project_id": ctx.project_id,
        "session_id": args.session_id,
        "turn_id": args.turn_id,
        "status": "ok",
        "messages": visible,
        "truncated": bool(result.get("truncated")),
        "scope": active,
        "facts_are_not_canon": True,
        "withheld_count": withheld_count,
    }
