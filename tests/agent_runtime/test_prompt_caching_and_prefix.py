"""Phase 1A (P0): prompt prefix stability and provider prompt caching."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_core.messages import to_tool_declaration
from backend.agent_core.types import (
    AssistantMessage,
    Model,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_harness import (
    DEFAULT_INSTRUCTIONS,
    ExecutionPlan,
    PROMPT_CACHE_BOUNDARY_MARKER,
    canonical_instructions_for_fingerprint,
    instructions_for,
)
from backend.agent_runtime.provider import (
    OpenAICompatStreamFn,
    _Parser,
    _anthropic_messages_payload,
)
from backend.agent_tools import AgentToolContext


def _make_context(
    tmp_path: Path,
    *,
    authorization_mode: str = "auto",
    snapshot: dict | None = None,
) -> AgentToolContext:
    skills_dir = tmp_path / ".storyide" / "skills" / "demo-skill"
    skills_dir.mkdir(parents=True, exist_ok=True)
    skill_md = skills_dir / "SKILL.md"
    if not skill_md.exists():
        skill_md.write_text(
            "---\nname: demo-skill\ndescription: Demo skill for prefix stability tests.\n---\nBody.\n",
            encoding="utf-8",
        )
    return AgentToolContext(
        project_id="proj-cache",
        session_id="sess-cache-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="att-1",
        store=SimpleNamespace(),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode=authorization_mode,
        context_snapshot={
            "scope": "author",
            "agent_author_profile": "偏好克制冷峻的叙事风格。",
            "agent_project_notes": "主角左手曾受伤，不宜写双手重击。",
            **(snapshot or {}),
        },
    )


def _split_prefix_suffix(prompt: str) -> tuple[str, str]:
    assert PROMPT_CACHE_BOUNDARY_MARKER in prompt
    prefix, suffix = prompt.split(PROMPT_CACHE_BOUNDARY_MARKER, 1)
    return prefix, suffix


def test_static_prefix_is_byte_identical_across_volatile_turn_changes(tmp_path: Path) -> None:
    overlay = "[专属指令 SOUL.md]\n保持人物对白简洁。"
    base_prompt = instructions_for(
        _make_context(
            tmp_path,
            authorization_mode="ask",
            snapshot={
                "required_context_model_input": "第一章摘要：雾起。",
                "chapter_scene_beats_prompt": "拍点A：码头交锋。",
                "_tool_routing_eligible_groups": ["materials.read"],
                "_tool_routing_selected_names": ["list_story_chapters"],
                "agent_compressed_context_summary": "旧轮压缩摘要 v1。",
                "agent_compressed_context_version": 1,
            },
        ),
        plan=ExecutionPlan(mode="direct"),
        agent_overlay=overlay,
    )
    changed_prompt = instructions_for(
        _make_context(
            tmp_path,
            authorization_mode="full",
            snapshot={
                "required_context_model_input": "第二章摘要：雨停。",
                "chapter_scene_beats_prompt": "拍点B：书房摊牌。",
                "_tool_routing_eligible_groups": ["materials.read", "materials.write"],
                "_tool_routing_selected_names": ["write_chapter", "manage_chapter"],
                "agent_compressed_context_summary": "新轮压缩摘要 v2。",
                "agent_compressed_context_version": 2,
                "_creation_guidance": {
                    "control": {"status": "active"},
                    "phase": "chapter_planning",
                },
            },
        ),
        plan=ExecutionPlan(mode="plan_execute", steps=("inspect chapter", "verify result")),
        agent_overlay=overlay,
    )

    prefix_a, suffix_a = _split_prefix_suffix(base_prompt)
    prefix_b, suffix_b = _split_prefix_suffix(changed_prompt)

    assert prefix_a == prefix_b
    assert suffix_a != suffix_b

    # All volatile blocks must stay strictly after the boundary marker.
    for marker in (
        "Authorization mode:",
        "<prepared-story-context>",
        "Chapter micro scene beats",
        "<agent-compressed-context",
        "Execution mode:",
        "Deployable tool capabilities (",
    ):
        assert marker in suffix_b
        assert marker not in prefix_b


def test_stable_sections_appear_before_dynamic_boundary(tmp_path: Path) -> None:
    overlay = "[专属指令 SOUL.md]\n重视伏笔回收。"
    prompt = instructions_for(
        _make_context(tmp_path, authorization_mode="auto"),
        agent_overlay=overlay,
    )
    prefix, suffix = _split_prefix_suffix(prompt)

    assert DEFAULT_INSTRUCTIONS[:40] in prefix
    assert "Instruction precedence:" in prefix
    assert "Inline workspace links:" in prefix
    assert overlay in prefix
    assert "<author-profile>" in prefix
    assert "<project-notes>" in prefix
    assert "demo-skill" in prefix
    assert "Use view_skill to load the full procedure when relevant." in prefix

    assert "Authorization mode: auto." in suffix
    assert "Authorization mode:" not in prefix


def test_canonical_instructions_fingerprint_preserves_stability_across_auth_modes(tmp_path: Path) -> None:
    texts = [
        instructions_for(_make_context(tmp_path, authorization_mode=mode))
        for mode in ("ask", "auto", "full")
    ]
    fingerprints = {canonical_instructions_for_fingerprint(text) for text in texts}
    assert len(fingerprints) == 1

    mutated = texts[0].replace("偏好克制冷峻的叙事风格。", "偏好轻松幽默的叙事风格。")
    assert canonical_instructions_for_fingerprint(mutated) != next(iter(fingerprints))


def test_anthropic_payload_caches_static_prefix_last_tool_and_penultimate_message() -> None:
    static_part = "Static instructions block.\n" + ("S" * 120)
    dynamic_part = "Authorization mode: auto.\nPrepared context."
    system_text = f"{static_part}\n\n{PROMPT_CACHE_BOUNDARY_MARKER}\n{dynamic_part}"

    tool_a = to_tool_declaration(SimpleNamespace(name="alpha", description="First", parameters={"type": "object"}, constrained_sampling=None))
    tool_b = to_tool_declaration(SimpleNamespace(name="beta", description="Second", parameters={"type": "object"}, constrained_sampling=None))

    transcript = [
        SystemMessage(content=system_text, tools_added=[tool_a, tool_b]),
        UserMessage(content="第一轮问题"),
        AssistantMessage(
            content=[
                TextContent(text="我先查询"),
                ToolCall(id="call-1", name="alpha", arguments={}),
            ],
            stop_reason=StopReason.TOOL_USE,
        ),
        ToolResultMessage(tool_call_id="call-1", tool_name="alpha", content=[TextContent(text="结果")]),
        UserMessage(content="请继续"),
    ]
    # Note: ToolResultMessage followed by UserMessage merges into the final user message,
    # so messages[-2] is the assistant message with TextContent + ToolCall.
    payload = _anthropic_messages_payload("claude-sonnet-4", transcript)

    assert isinstance(payload["system"], list)
    assert len(payload["system"]) == 2
    assert payload["system"][0]["type"] == "text"
    assert payload["system"][0]["text"] == static_part
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload["system"][1]["type"] == "text"
    assert payload["system"][1]["text"] == dynamic_part
    assert "cache_control" not in payload["system"][1]

    # Only the last tool carries cache_control.
    assert "cache_control" not in payload["tools"][0]
    assert payload["tools"][1]["cache_control"] == {"type": "ephemeral"}

    # Penultimate message's last content block carries cache_control.
    assert len(payload["messages"]) >= 2
    penultimate_blocks = payload["messages"][-2]["content"]
    assert isinstance(penultimate_blocks, list)
    assert "cache_control" not in penultimate_blocks[0]
    assert penultimate_blocks[-1]["cache_control"] == {"type": "ephemeral"}

    # Final message must not be cached.
    final_content = payload["messages"][-1]["content"]
    if isinstance(final_content, list):
        assert all("cache_control" not in b for b in final_content if isinstance(b, dict))


def test_anthropic_payload_caches_penultimate_string_message_and_respects_disable_flag() -> None:
    system_text = "L" * 1100  # >= 1024 without boundary marker
    transcript = [
        SystemMessage(content=system_text),
        UserMessage(content="你好"),
        AssistantMessage(content=[TextContent(text="你好！")], stop_reason=StopReason.STOP),
        UserMessage(content="再说一句"),
    ]
    payload = _anthropic_messages_payload("claude-sonnet-4", transcript)
    assert isinstance(payload["system"], list)
    assert len(payload["system"]) == 1
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload["messages"][-2]["content"][-1]["cache_control"] == {"type": "ephemeral"}

    # String penultimate message with non-empty content converts to a cached text block.
    transcript_str = [
        SystemMessage(content=system_text),
        UserMessage(content="第一句"),
        AssistantMessage(content=[TextContent(text="答复")], stop_reason=StopReason.STOP),
    ]
    payload_str = _anthropic_messages_payload("claude-sonnet-4", transcript_str)
    assert payload_str["messages"][-2]["content"] == [
        {"type": "text", "text": "第一句", "cache_control": {"type": "ephemeral"}}
    ]

    # Empty string penultimate message must never emit an empty text block.
    transcript_empty = [
        SystemMessage(content=system_text),
        UserMessage(content=""),
        AssistantMessage(content=[TextContent(text="答复")], stop_reason=StopReason.STOP),
    ]
    payload_empty = _anthropic_messages_payload("claude-sonnet-4", transcript_empty)
    assert payload_empty["messages"][-2]["content"] == ""

    # Disabling prompt cache returns the plain string system shape.
    disabled = _anthropic_messages_payload("claude-sonnet-4", transcript, enable_prompt_cache=False)
    assert disabled["system"] == system_text
    assert all(
        "cache_control" not in m
        for m in disabled["messages"]
        if isinstance(m, dict)
    )


def test_anthropic_payload_keeps_plain_string_for_tiny_system_without_marker() -> None:
    transcript = [
        SystemMessage(content="遵守作者约束。"),
        UserMessage(content="检查"),
    ]
    payload = _anthropic_messages_payload("claude-sonnet-4", transcript)
    assert payload["system"] == "遵守作者约束。"


def test_anthropic_frame_parses_cache_read_and_cache_write_usage() -> None:
    fn = OpenAICompatStreamFn(
        base_url="https://api.anthropic.com/v1",
        provider="anthropic",
        endpoint_kind="anthropic-messages",
        model_name="claude-sonnet-4",
    )
    parser = _Parser(model_id="claude-sonnet-4", provider="anthropic", api="anthropic-messages")
    stream = SimpleNamespace(_fail=lambda *_a, **_kw: None)

    start_norm, term1, fail1 = fn._anthropic_frame(
        stream,
        parser,
        {
            "type": "message_start",
            "message": {
                "usage": {
                    "input_tokens": 120,
                    "cache_read_input_tokens": 900,
                    "cache_creation_input_tokens": 450,
                }
            },
        },
    )
    assert not term1 and not fail1 and start_norm is not None
    parser.apply(start_norm)

    delta_norm, term2, fail2 = fn._anthropic_frame(
        stream,
        parser,
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 35},
        },
    )
    assert not term2 and not fail2 and delta_norm is not None
    parser.apply(delta_norm)

    final = parser.snapshot(terminal=True)
    assert final.usage.input == 120
    assert final.usage.output == 35
    assert final.usage.cache_read == 900
    assert final.usage.cache_write == 450


@pytest.mark.parametrize("endpoint_kind", ["openai-chat-completions", "openai-responses"])
def test_openai_official_endpoint_sets_prompt_cache_key_only_when_session_id_present(endpoint_kind: str) -> None:
    long_session_id = "s-" + ("a" * 80)
    official = OpenAICompatStreamFn(
        base_url="https://api.openai.com/v1",
        provider="openai",
        endpoint_kind=endpoint_kind,
        model_name="gpt-5-mini",
        session_id=long_session_id,
    )
    transcript = [SystemMessage(content="rules"), UserMessage(content="hi")]
    payload = official.build_payload(Model(id="gpt-5-mini"), transcript, {})
    assert payload["prompt_cache_key"] == f"yanxu:{long_session_id}"[:64]
    assert len(payload["prompt_cache_key"]) == 64

    no_session = OpenAICompatStreamFn(
        base_url="https://api.openai.com/v1",
        provider="openai",
        endpoint_kind=endpoint_kind,
        model_name="gpt-5-mini",
        session_id="",
    )
    assert "prompt_cache_key" not in no_session.build_payload(Model(id="gpt-5-mini"), transcript, {})

    relay = OpenAICompatStreamFn(
        base_url="https://relay.example.com/v1",
        provider="openai",
        endpoint_kind=endpoint_kind,
        model_name="gpt-5-mini",
        session_id="sess-1",
    )
    assert "prompt_cache_key" not in relay.build_payload(Model(id="gpt-5-mini"), transcript, {})

    other_provider = OpenAICompatStreamFn(
        base_url="https://api.openai.com/v1",
        provider="openai-compatible",
        endpoint_kind=endpoint_kind,
        model_name="gpt-5-mini",
        session_id="sess-1",
    )
    assert "prompt_cache_key" not in other_provider.build_payload(Model(id="gpt-5-mini"), transcript, {})

    spoofed_host = OpenAICompatStreamFn(
        base_url="https://api.openai.com.relay.example.com/v1",
        provider="openai",
        endpoint_kind=endpoint_kind,
        model_name="gpt-5-mini",
        session_id="sess-1",
    )
    assert "prompt_cache_key" not in spoofed_host.build_payload(Model(id="gpt-5-mini"), transcript, {})
