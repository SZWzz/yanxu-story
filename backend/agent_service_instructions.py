"""Select scoped memory and freeze chapter guidance for a run."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Sequence

from .agent_memory import AgentMemoryStore, partition_memory_sources
from .agent_service_run_state import (
    AgentEngineBlocked,
)
from .agent_store import AgentStore
from .context_builder import estimate_context_tokens

logger = logging.getLogger("storyide.agent")


MAX_ROUTED_AUTHOR_PREFERENCE_TOKENS = 256


def _author_preference_memory_prompt(sources: Sequence[Mapping[str, Any]]) -> str:
    """Select complete, active preference memories under the routed prompt cap."""

    selected: list[str] = []
    for source in sources:
        if source.get("memory_kind") != "preference" or source.get("status") != "active":
            continue
        text = str(source.get("summary") or source.get("text") or "").strip()
        if not text:
            continue
        block = "[作者已确认偏好]\n" + text
        candidate = "\n\n".join((*selected, block))
        if estimate_context_tokens(candidate) <= MAX_ROUTED_AUTHOR_PREFERENCE_TOKENS:
            selected.append(block)
    return "\n\n".join(selected)


def _layered_memory_chars(memory_snapshot: Mapping[str, Any] | None) -> int:
    """两层注入的字符数。

    它们住在系统提示里，不占上下文包的预算 —— 但要从里面扣出来，否则总量会顶破窗口。
    """

    if not isinstance(memory_snapshot, Mapping):
        return 0
    layered = memory_snapshot.get("layered")
    if not isinstance(layered, Mapping):
        return 0
    return sum(len(str(value)) for value in layered.values())


def prepare_memory(
    *,
    store: AgentStore,
    project_id: str,
    session_id: str,
    attempt_id: str,
    turn_id: str,
    run_id: str,
    turn_context: Mapping[str, Any],
    prepared_context_bundle: dict[str, Any],
    turn_scope: Mapping[str, Any],
    tool_routing_mode: str,
) -> dict[str, Any]:
    """Resolve frozen, scoped memory and record withheld material before building instructions."""
    memory_snapshot: dict[str, Any]
    try:
        agent_memory = AgentMemoryStore(store.story_store)
        frozen_memory_snapshot = turn_context.get("agent_memory_snapshot")
        prepared_memory_snapshot = prepared_context_bundle.pop("_agent_memory_snapshot", None)
        if (
            not isinstance(frozen_memory_snapshot, Mapping)
            or not isinstance(prepared_memory_snapshot, Mapping)
            or str(frozen_memory_snapshot.get("fingerprint") or "")
            != str(prepared_memory_snapshot.get("fingerprint") or "")
        ):
            raise AgentEngineBlocked(
                "memory_snapshot_unavailable",
                "the queued turn has no valid bound Agent memory snapshot",
            )
        prepared_memory_sources = frozen_memory_snapshot.get("sources")
        prepared_memory_sources = prepared_memory_sources if isinstance(prepared_memory_sources, list) else []
        frozen_omissions = frozen_memory_snapshot.get("omitted")
        frozen_omissions = frozen_omissions if isinstance(frozen_omissions, list) else []
        memory_sources = sorted(
            (dict(source) for source in prepared_memory_sources if isinstance(source, Mapping)),
            key=lambda source: (int(source.get("priority") or 0), str(source.get("source_id") or "")),
        )
        # Agent 记忆是**另一条**进模型的路：它不经过打包层那道 `_apply_scope`，
        # 所以这一段要自己过同一处判定（DEV-20260926-035 实测到未披露材料的正文
        # 从工作记忆/长期记忆两侧照样进 system 消息）。
        memory_blocked = [
            (
                {
                    "source_id": str(item.get("source_id") or ""),
                    "memory_id": str(item.get("memory_id") or ""),
                },
                {
                    "record_type": str(item.get("record_type") or ""),
                    "record_id": str(item.get("record_id") or ""),
                    "reason": str(item.get("detail") or item.get("reason") or "范围校验未通过"),
                },
            )
            for item in frozen_omissions
            if isinstance(item, Mapping) and str(item.get("reason") or "") == "pov_scope"
        ]
        memory_unjudged = sum(
            1
            for item in frozen_omissions
            if isinstance(item, Mapping)
            and str(item.get("reason") or "")
            in {
                "pov_unjudged",
                "pov_viewer_missing",
                "pov_scope_unavailable",
            }
        )
        if turn_scope.get("missing_viewer"):
            memory_unjudged += len(memory_sources)
            memory_sources = []
        elif not turn_scope.get("filtered"):
            # Author/project scope is not a POV projection. The shared
            # memory partitioner intentionally drops unreferenced prose,
            # so only call it for genuinely filtered reader scopes.
            pass
        else:
            memory_sources, runtime_blocked, runtime_unjudged, _memory_unjudged_rows = (
                partition_memory_sources(
                    store.story_store,
                    memory_sources,
                    viewer_entity_id=turn_scope["viewer_entity_id"] or None,
                    story_position_id=turn_scope["story_position_id"] or None,
                    reader_position_id=turn_scope["reader_position_id"] or None,
                )
            )
            memory_blocked.extend(runtime_blocked)
            memory_unjudged += runtime_unjudged
        if memory_blocked or memory_unjudged:
            # 与 `history_scope` 同一形状：挡了几条、为什么挡、几条判不动，都要能被事后读到，
            # 否则"这一段记忆没发出去"与"这一段记忆根本没生成"在事件流里长得一样
            store.append_event(
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="memory_scope",
                # 判不动的那些今天也是"裁掉"（DEC-005），不再是"照带但自报" ⇒ 光自报也算 withheld
                status="withheld" if (memory_blocked or memory_unjudged) else "reported",
                payload={
                    "scope": turn_scope,
                    "withheld": [
                        {
                            "source_id": str(row.get("source_id") or ""),
                            "record_type": str(verdict.get("record_type") or ""),
                            "record_id": str(verdict.get("record_id") or ""),
                            "reason": str(verdict.get("reason") or ""),
                        }
                        for row, verdict in memory_blocked
                    ],
                    "unjudged_prose": memory_unjudged,
                },
            )
        memory_blocks = [
            "\n".join(
                item
                for item in (
                    f"[{source.get('type', 'agent_memory')}] {source.get('label', 'Agent memory')}",
                    str(source.get("text") or "").strip(),
                )
                if item
            )
            for source in memory_sources
            if str(source.get("text") or "").strip()
        ]
        memory_prompt = "\n\n".join(memory_blocks)
        preference_memory_prompt = _author_preference_memory_prompt(memory_sources)
        frozen_layered = frozen_memory_snapshot.get("layered")
        frozen_layered = frozen_layered if isinstance(frozen_layered, Mapping) else {}
        memory_snapshot = {
            "agent_id": agent_memory.agent_id,
            "agent_memory_revision": int(frozen_memory_snapshot.get("memory_revision") or 0),
            "agent_memory_status": "available",
            # 账户层与项目层：有界、每轮在场、不经过检索。它们和 `agent_memory_prompt`
            # 是两条不同的通道 —— 前者是"作者是谁、这本书怎么工作"，后者是"作者确认过的情节笔记"。
            "agent_author_profile": str(frozen_layered.get("author_profile") or ""),
            "agent_project_notes": str(frozen_layered.get("project_notes") or ""),
            # In routed mode the full, legacy memory block is not model-visible.
            # CoreHarness adds only this prefiltered preference block when the
            # selected workflow explicitly carries the author_preference subject.
            "agent_memory_prompt": "" if tool_routing_mode == "routed" else memory_prompt,
            "agent_preference_memory_prompt": preference_memory_prompt,
            "agent_memory_source_count": len(memory_sources),
            # 挡了几条、几条判不动：不写进快照，作者与后面读事件的人都只能看到"发了一段记忆"
            "agent_memory_withheld": len(memory_blocked),
            "agent_memory_unjudged": memory_unjudged,
            "agent_memory_snapshot_fingerprint": str(frozen_memory_snapshot.get("fingerprint") or ""),
            "agent_memory_snapshot_budget": dict(frozen_memory_snapshot.get("budget") or {}),
        }
    except Exception as exc:
        # Agent memory is an enhancement around the core story Agent.
        # Keep the failure explicit in the private run snapshot while
        # allowing the turn to continue with canon/context tools.
        logger.warning(
            "Agent memory unavailable for project=%s exception_type=%s",
            project_id,
            type(exc).__name__,
        )
        memory_snapshot = {
            "agent_memory_status": "unavailable",
            "agent_memory_prompt": "",
            "agent_memory_source_count": 0,
        }
    return memory_snapshot


def chapter_instructions(
    store: AgentStore,
    turn: Mapping[str, Any],
    turn_context: Mapping[str, Any],
    prepared_context_bundle: Mapping[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Re-use the approved instruction snapshot when resuming a chapter."""
    target_chapter_id = str(
        turn.get("chapter_id") or (turn.get("context") or {}).get("chapter_id") or ""
    ).strip()
    chapter_bp_current: Mapping[str, Any] = {}
    chapter_bp_content: Mapping[str, Any] = {}
    if target_chapter_id and str(turn_context.get("workflow") or "") in {
        "",
        "continue_chapter",
        "rewrite_selection",
        "continuity_check",
    }:
        try:
            ch_bp = store.story_store.blueprint_service().current(f"chapter:{target_chapter_id}")
            if isinstance(ch_bp, Mapping):
                chapter_bp_current = ch_bp
            if isinstance(ch_bp.get("content"), Mapping):
                chapter_bp_content = ch_bp["content"]
        except Exception:
            chapter_bp_current = {}
            chapter_bp_content = {}

    frozen_instruction_prompts: dict[str, str]
    stored_frozen_prompts = turn_context.get("_frozen_instruction_prompts")
    compiled_style_rules: dict[str, Any] | None = None
    onstage_cognition_hints = ""
    chapter_scene_beats_prompt = ""
    chapter_continuity_prompt = ""
    if (
        isinstance(stored_frozen_prompts, Mapping)
        and "compiled_style_text" in stored_frozen_prompts
        and "onstage_cognition_hints" in stored_frozen_prompts
        and "chapter_scene_beats_prompt" in stored_frozen_prompts
    ):
        frozen_style_text = str(stored_frozen_prompts.get("compiled_style_text") or "").strip()
        if frozen_style_text:
            compiled_style_rules = {"compiled_text": frozen_style_text}
        onstage_cognition_hints = str(stored_frozen_prompts.get("onstage_cognition_hints") or "").strip()
        chapter_scene_beats_prompt = str(
            stored_frozen_prompts.get("chapter_scene_beats_prompt") or ""
        ).strip()
        chapter_continuity_prompt = str(stored_frozen_prompts.get("chapter_continuity_prompt") or "").strip()
        frozen_instruction_prompts = {
            "compiled_style_text": frozen_style_text,
            "onstage_cognition_hints": onstage_cognition_hints,
            "chapter_scene_beats_prompt": chapter_scene_beats_prompt,
            "chapter_continuity_prompt": chapter_continuity_prompt,
        }
    else:
        if str(turn_context.get("workflow") or "") in {
            "",
            "continue_chapter",
            "rewrite_selection",
            "continuity_check",
        }:
            try:
                from .story_style_compiler import compile_style_rules, infer_scene_type_for_chapter

                book_current = store.story_store.blueprint_service().current("book")
                book_content = book_current.get("content") if isinstance(book_current, Mapping) else {}
                style_profile = (
                    book_content.get("style_profile") if isinstance(book_content, Mapping) else None
                )
                ch_override = (
                    chapter_bp_content.get("style_override")
                    if isinstance(chapter_bp_content, Mapping)
                    else None
                )
                voice_cards = (
                    book_content.get("character_voice_cards") if isinstance(book_content, Mapping) else None
                )
                if (
                    isinstance(style_profile, Mapping)
                    or isinstance(ch_override, Mapping)
                    or (
                        isinstance(book_content, Mapping)
                        and str(book_content.get("style_requirements") or "").strip()
                    )
                    or (isinstance(voice_cards, list) and len(voice_cards) > 0)
                ):
                    default_scene = str(
                        (ch_override if isinstance(ch_override, Mapping) else {}).get("default_scene_type")
                        or (style_profile or {}).get("default_scene_type")
                        or "auto"
                    )
                    turn_prompt = str(turn.get("prompt") or "")
                    resolved_scene = (
                        default_scene
                        if default_scene not in {"", "auto"}
                        else infer_scene_type_for_chapter(
                            turn_prompt,
                            chapter_content=chapter_bp_content,
                            default_scene="general",
                        )
                    )
                    viewer_entity_id = str(
                        turn_context.get("viewer_entity_id")
                        or prepared_context_bundle.get("viewer_entity_id")
                        or ""
                    )
                    viewer_entity = (
                        store.story_store.get_entity(viewer_entity_id) if viewer_entity_id else None
                    )
                    viewer_name = str(viewer_entity.get("name") or "") if viewer_entity else ""
                    onstage_entity_ids: list[str] = []
                    if isinstance(chapter_bp_content, Mapping):
                        raw_onstage = [
                            chapter_bp_content.get("pov_entity_id"),
                            *(chapter_bp_content.get("participant_entity_ids") or ()),
                        ]
                        for raw_eid in raw_onstage:
                            eid = str(raw_eid or "").strip()
                            if eid and eid not in onstage_entity_ids:
                                onstage_entity_ids.append(eid)
                    entity_names: dict[str, str] = {}
                    for eid in onstage_entity_ids:
                        ent = store.story_store.get_entity(eid)
                        if ent and str(ent.get("name") or "").strip():
                            entity_names[eid] = str(ent["name"]).strip()
                    compiled_style_rules = compile_style_rules(
                        book_content,
                        chapter_content=chapter_bp_content,
                        scene_type=resolved_scene,
                        viewer_name=viewer_name,
                        onstage_entity_ids=onstage_entity_ids,
                        entity_names=entity_names,
                    )
            except Exception:
                compiled_style_rules = None

        if target_chapter_id and str(turn_context.get("workflow") or "") in {
            "",
            "continue_chapter",
            "rewrite_selection",
            "continuity_check",
        }:
            try:
                from .story_cognition_hints import (
                    compute_onstage_cognition_gaps,
                    format_scene_beats_prompt,
                )
                from .story_continuity_hints import format_continuity_prompt

                chapter_scene_beats_prompt = format_scene_beats_prompt(chapter_bp_content)
                chapter_continuity_prompt = format_continuity_prompt(
                    chapter_bp_content,
                    chapter_bp_current.get("predecessor_handoff"),
                    chapter_bp_current.get("continuity_status"),
                )
                if str(turn_context.get("scope") or "author") != "pov":
                    gaps = compute_onstage_cognition_gaps(store.story_store, chapter_id=target_chapter_id)
                    onstage_cognition_hints = str(gaps.get("prompt_block") or "")
            except Exception:
                onstage_cognition_hints = ""
                chapter_scene_beats_prompt = ""
                chapter_continuity_prompt = ""

        compiled_style_text = (
            str(compiled_style_rules.get("compiled_text") or "").strip()
            if isinstance(compiled_style_rules, Mapping)
            else ""
        )
        frozen_instruction_prompts = {
            "compiled_style_text": compiled_style_text,
            "onstage_cognition_hints": onstage_cognition_hints.strip(),
            "chapter_scene_beats_prompt": chapter_scene_beats_prompt.strip(),
            "chapter_continuity_prompt": chapter_continuity_prompt.strip(),
        }

    if turn_context.get("_plot_phase"):
        # A plot has a versioned predecessor (sometimes a staged manuscript).
        # The ordinary frozen prompt could cite a superseded settlement instead.
        chapter_continuity_prompt = ""
        frozen_instruction_prompts["chapter_continuity_prompt"] = ""
    return target_chapter_id, {
        **({"compiled_style_rules": compiled_style_rules} if compiled_style_rules else {}),
        **({"onstage_cognition_hints": onstage_cognition_hints} if onstage_cognition_hints else {}),
        **({"chapter_scene_beats_prompt": chapter_scene_beats_prompt} if chapter_scene_beats_prompt else {}),
        **({"chapter_continuity_prompt": chapter_continuity_prompt} if chapter_continuity_prompt else {}),
        "_frozen_instruction_prompts": frozen_instruction_prompts,
    }
