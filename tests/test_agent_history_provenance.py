from __future__ import annotations

import json
import hashlib
from pathlib import Path

from backend.agent_tool_contracts import AgentToolContext
from backend.agent_core.types import TextContent, ToolResultMessage, message_from_json, message_to_json
from backend.agent_tool_provenance import (
    PROVENANCE_KEY,
    classify_tool_sources,
    policy_descriptor,
    policy_fingerprint,
)
from backend.agent_tool_scope import scope_history_for_turn
from backend.agent_runtime.provider import _to_wire_message
from backend.agent_runtime.history import _envelope_payload, core_history_objects, migrate_history
from backend.story_state import StoryStateStore


SECRET = "AUTHOR_HISTORY_ONLY_SECRET_64bf02"


def _story(tmp_path: Path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    viewer = store.create_entity(kind="character", name="示例人物")["id"]
    store.create_entity(kind="character", name="示例人物乙")
    return store, viewer


def _tool_result(name: str, text: str, *, call_id: str = "read-1") -> dict:
    return {
        "role": "toolResult",
        "tool_call_id": call_id,
        "tool_name": name,
        "content": [{"type": "text", "text": text}],
        "details": {"kind": "ok"},
    }


def test_author_assistant_prose_and_unclassified_tool_result_do_not_cross_into_pov(tmp_path):
    store, viewer = _story(tmp_path)
    history = [
        {"role": "user", "content": "接着按方案一写。"},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": f"我讀到秘密：{SECRET}"},
                {
                    "type": "toolCall",
                    "id": "read-1",
                    "name": "read_file",
                    "arguments": {"path": "人物.md"},
                },
            ],
            "stop_reason": "toolUse",
            "storyide_policy_fingerprint": "author-branch",
        },
        _tool_result("read_file", json.dumps({"path": "人物.md", "content": SECRET}, ensure_ascii=False)),
    ]

    projected, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer,
        story_position_id=None,
    )

    serialized = json.dumps(projected, ensure_ascii=False)
    assert SECRET not in serialized
    assert "接着按方案一写。" in serialized
    assert "我讀到秘密" not in serialized
    assert [item["role"] for item in projected] == ["user", "assistant", "toolResult"]
    assert projected[1]["content"] == [
        {"type": "text", "text": "[历史回答因知识范围变化而省略]"},
        {
            "type": "toolCall",
            "id": "read-1",
            "name": "read_file",
            "arguments": {"path": "人物.md"},
        },
    ]
    assert projected[2]["tool_call_id"] == "read-1"
    assert "withheld_by_history_scope" in projected[2]["content"][0]["text"]
    assert {item["kind"] for item in actions} >= {"history_withheld"}


def test_unknown_story_tool_result_is_withheld_when_history_has_no_record_identity(tmp_path):
    store, viewer = _story(tmp_path)
    history = [
        {
            "role": "assistant",
            "content": [
                {
                    "type": "toolCall",
                    "id": "rules-1",
                    "name": "get_story_rules",
                    "arguments": {},
                }
            ],
            "stop_reason": "toolUse",
            "storyide_policy_fingerprint": "author-branch",
        },
        _tool_result("get_story_rules", SECRET, call_id="rules-1"),
    ]

    projected, _actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer,
        story_position_id=None,
    )

    assert SECRET not in json.dumps(projected, ensure_ascii=False)
    assert projected[1]["tool_call_id"] == "rules-1"


def test_author_branch_keeps_assistant_reference_for_follow_up(tmp_path):
    store, _viewer = _story(tmp_path)
    history = [{"role": "assistant", "content": "可以，按方案一来。"}]

    projected, _actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="author_view",
        viewer_entity_id=None,
        story_position_id=None,
    )

    assert projected == history


def test_file_provenance_keeps_only_relative_identity_and_hashes(tmp_path):
    store, _viewer = _story(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    secret = "FILE_PROVENANCE_BODY_MUST_NOT_BE_STORED"
    (notes / "人物.md").write_text(secret, encoding="utf-8")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={"scope": "author"},
    )

    provenance = classify_tool_sources(
        context,
        tool_name="read_file",
        tool_call_id="read-1",
        arguments={"path": "人物.md"},
        result={"path": "人物.md", "content": secret},
    )

    assert provenance["classification"] == "project_free_text"
    assert provenance["relative_path"] == "人物.md"
    assert provenance["source_revision"] == hashlib.sha256(secret.encode("utf-8")).hexdigest()
    assert provenance["knowledge_policy"]["purpose"] == "author_view"
    assert provenance["policy_fingerprint"] == policy_fingerprint(provenance["knowledge_policy"])
    assert secret not in json.dumps(provenance, ensure_ascii=False)
    assert PROVENANCE_KEY == "storyide_source_provenance"


def test_chapter_file_provenance_resolves_the_stable_chapter_id(tmp_path):
    store, _viewer = _story(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "chapter.md").write_text("# 第一章\n正文", encoding="utf-8")
    chapter = store.create_chapter(note_path="chapter.md", title="第一章", status="drafting")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={"scope": "pov", "chapter_id": chapter["id"]},
    )

    provenance = classify_tool_sources(
        context,
        tool_name="read_file",
        tool_call_id="read-chapter",
        arguments={"path": "chapter.md"},
        result={"path": "chapter.md", "content": "# 第一章\n正文"},
    )

    assert provenance["classification"] == "chapter_note"
    assert provenance["source_identity"]["chapter_id"] == chapter["id"]


def test_changed_chapter_source_revision_invalidates_same_policy_history(tmp_path):
    store, viewer = _story(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    note = notes / "chapter.md"
    note.write_text("# 第一章\n旧正文", encoding="utf-8")
    chapter = store.create_chapter(note_path="chapter.md", title="第一章", status="drafting")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot={
            "scope": "pov",
            "chapter_id": chapter["id"],
            "viewer_entity_id": viewer,
            "story_position_id": "scene-1",
        },
    )
    provenance = classify_tool_sources(
        context,
        tool_name="read_file",
        tool_call_id="read-chapter",
        arguments={"path": "chapter.md"},
        result={"path": "chapter.md", "content": "旧正文"},
    )
    source_policy = policy_descriptor(
        purpose_applied="pov_generation",
        viewer_entity_id=viewer,
        story_position_id="scene-1",
        reader_position_id="scene-1",
        scope="pov",
        chapter_id=chapter["id"],
    )
    history = [
        {
            "role": "assistant",
            "content": [{
                "type": "toolCall",
                "id": "read-chapter",
                "name": "read_file",
                "arguments": {"path": "chapter.md"},
            }],
            "stop_reason": "toolUse",
            "storyide_policy_fingerprint": policy_fingerprint(source_policy),
        },
        {
            **_tool_result("read_file", "CHAPTER_REVISION_SECRET_3ee1", call_id="read-chapter"),
            PROVENANCE_KEY: provenance,
        },
        {
            "role": "assistant",
            "content": [{"type": "text", "text": "章节原文包含 CHAPTER_REVISION_SECRET_3ee1"}],
            "storyide_policy_fingerprint": policy_fingerprint(source_policy),
            "storyide_source_dependency_call_ids": ["read-chapter"],
        },
    ]

    note.write_text("# 第一章\n已修改的新正文", encoding="utf-8")
    projected, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer,
        story_position_id="scene-1",
        reader_position_id="scene-1",
        scope="pov",
        chapter_id=chapter["id"],
        notes_root=notes,
        workspace_root=notes,
    )

    assert "CHAPTER_REVISION_SECRET_3ee1" not in json.dumps(projected, ensure_ascii=False)
    assert "withheld_by_history_scope" in projected[1]["content"][0]["text"]
    assert projected[2]["content"] == [{"type": "text", "text": "[历史回答依赖的资料版本已变化或无法核对，正文已省略]"}]
    assert any(item["kind"] == "history_withheld" for item in actions)


def test_assistant_prose_is_reused_only_on_its_exact_viewer_and_chapter_branch(tmp_path):
    store, viewer_a = _story(tmp_path)
    viewer_b = store.create_entity(kind="character", name="林默")["id"]
    chapter_a = "chapter-a"
    position_a = "scene-a"
    source_policy = policy_descriptor(
        purpose_applied="pov_generation",
        viewer_entity_id=viewer_a,
        story_position_id=position_a,
        reader_position_id=position_a,
        scope="pov",
        chapter_id=chapter_a,
    )
    history = [
        {
            "role": "assistant",
            "content": [{"type": "text", "text": f"角色知道：{SECRET}"}],
            "storyide_policy_fingerprint": policy_fingerprint(source_policy),
        }
    ]

    same_branch, _ = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer_a,
        story_position_id=position_a,
        reader_position_id=position_a,
        scope="pov",
        chapter_id=chapter_a,
    )
    changed_viewer, _ = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer_b,
        story_position_id=position_a,
        reader_position_id=position_a,
        scope="pov",
        chapter_id=chapter_a,
    )
    changed_chapter, _ = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer_a,
        story_position_id=position_a,
        reader_position_id=position_a,
        scope="pov",
        chapter_id="chapter-b",
    )
    changed_position, _ = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer_a,
        story_position_id="scene-b",
        reader_position_id="scene-b",
        scope="pov",
        chapter_id=chapter_a,
    )

    assert SECRET in json.dumps(same_branch, ensure_ascii=False)
    assert SECRET not in json.dumps(changed_viewer, ensure_ascii=False)
    assert SECRET not in json.dumps(changed_chapter, ensure_ascii=False)
    assert SECRET not in json.dumps(changed_position, ensure_ascii=False)


def test_bare_record_rows_are_resolved_to_their_store_owned_record_type(tmp_path):
    store, viewer = _story(tmp_path)
    other = store.create_entity(kind="character", name="示例人物乙")["id"]
    fact = store.create_fact(
        subject_entity_id=other,
        predicate="hid",
        object_value=SECRET,
        status="active",
    )
    # The stored row has an id, but no `type` / `record_type` field.
    history = [_tool_result("create_story_audit", json.dumps({"facts": [fact]}, ensure_ascii=False))]

    projected, _actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=viewer,
        story_position_id=None,
    )

    assert SECRET not in json.dumps(projected, ensure_ascii=False)
    assert "withheld_by_history_scope" in projected[0]["content"][0]["text"]


def test_internal_provenance_stays_out_of_the_provider_wire_message():
    result = ToolResultMessage(
        tool_call_id="call-1",
        tool_name="read_file",
        content=[TextContent(text="visible body")],
        source_provenance={"relative_path": "人物.md", "content_sha256": "digest-only"},
    )

    wire = _to_wire_message(result)

    assert wire == {"role": "tool", "tool_call_id": "call-1", "content": "visible body"}
    assert "relative_path" not in json.dumps(wire, ensure_ascii=False)

    stored = message_to_json(result)
    restored = message_from_json(stored)
    assert stored[PROVENANCE_KEY] == restored.source_provenance


def test_history_envelope_marks_optional_provenance_support_and_reads_older_shapes():
    migrated = migrate_history(session={"id": "legacy-session", "message_history_json": "[]"})
    envelope = _envelope_payload(migrated)

    assert envelope["provenance_version"] == 1
    assert [message.role for message in core_history_objects([{"role": "user", "content": "旧历史"}])] == ["user"]
