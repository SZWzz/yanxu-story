from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from backend.agent_store import AgentConflict, AgentStore  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.agent_core.cancellation import CancellationToken  # noqa: E402
from backend.agent_harness import instructions_for  # noqa: E402
from backend.agent_tools import AgentToolContext  # noqa: E402
from backend.agent_tool_provenance import PROVENANCE_KEY, classify_tool_sources  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import core_script  # noqa: E402


def _store(root: Path, project_id: str = "alpha") -> AgentStore:
    return AgentStore(StoryStateStore(root / project_id, project_id=project_id))


def test_compression_operation_preview_confirmation_and_history_preservation(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="第一章")
    original = [
        {"role": "user", "content": "我希望结尾出现灯塔"},
        {"role": "assistant", "content": "人物决定返回海边。"},
    ]
    store.update_session_history(session["id"], original)
    source_fingerprint = store.session_history_fingerprint(session["id"])
    created, is_new = store.create_context_compression_operation(
        session["id"], operation_id="compress-1", request_hash="request-hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered-1",
        scope_fingerprint="scope-1",
        covered_message_count=2, expected_checkpoint_version=0,
    )
    assert is_new is True
    assert created["status"] == "running"
    preview = store.complete_context_compression("compress-1", summary="作者希望结尾出现灯塔；人物决定返回海边。")
    assert preview["status"] == "preview_ready"

    confirmed = store.confirm_context_compression(
        "compress-1", expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint, scope_fingerprint="scope-1",
    )
    repeated_confirmation = store.confirm_context_compression(
        "compress-1", expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint, scope_fingerprint="scope-1",
    )

    assert confirmed["status"] == "confirmed"
    assert repeated_confirmation == confirmed
    assert store.get_context_checkpoint(session["id"]) == {
        "project_id": "alpha", "session_id": session["id"], "version": 1,
        "summary": "作者希望结尾出现灯塔；人物决定返回海边。",
        "source_history_fingerprint": source_fingerprint, "covered_history_fingerprint": "covered-1",
        "covered_message_count": 2,
        "scope_fingerprint": "scope-1", "operation_id": "compress-1",
    }
    assert store.get_session(session["id"])["message_history"] == original

    duplicate, is_new = store.create_context_compression_operation(
        session["id"], operation_id="compress-1", request_hash="request-hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered-1",
        scope_fingerprint="scope-1",
        covered_message_count=2, expected_checkpoint_version=0,
    )
    assert is_new is False
    assert duplicate["status"] == "confirmed"
    with pytest.raises(AgentConflict, match="request|operation"):
        store.create_context_compression_operation(
            session["id"], operation_id="compress-1", request_hash="changed-request",
            source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered-1",
            scope_fingerprint="scope-1",
            covered_message_count=2, expected_checkpoint_version=0,
        )


def test_latest_recoverable_compression_does_not_resurface_an_older_preview(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    history_fingerprint = store.session_history_fingerprint(session["id"])
    common = {
        "session_id": session["id"],
        "source_history_fingerprint": history_fingerprint,
        "covered_history_fingerprint": "covered",
        "scope_fingerprint": "scope",
        "covered_message_count": 0,
        "expected_checkpoint_version": 0,
    }
    store.create_context_compression_operation(operation_id="older-preview", request_hash="one", **common)
    store.complete_context_compression("older-preview", summary="旧摘要")
    store.create_context_compression_operation(operation_id="newer-failed", request_hash="two", **common)
    store.set_context_compression_status(
        "newer-failed", status="failed", error_code="provider_failed", error_message="失败",
    )

    assert store.get_latest_recoverable_context_compression_operation(session["id"]) is None


def test_latest_recoverable_compression_returns_session_local_preview_and_unknown(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    history_fingerprint = store.session_history_fingerprint(session["id"])
    store.create_context_compression_operation(
        session["id"], operation_id="recover-preview", request_hash="preview",
        source_history_fingerprint=history_fingerprint, covered_history_fingerprint="covered",
        scope_fingerprint="scope", covered_message_count=0, expected_checkpoint_version=0,
    )
    store.complete_context_compression("recover-preview", summary="预览摘要")

    assert store.get_latest_recoverable_context_compression_operation(session["id"])["operation_id"] == "recover-preview"
    store.set_context_compression_status(
        "recover-preview", status="outcome_unknown", error_code="unknown", error_message="未知",
    )
    assert store.get_latest_recoverable_context_compression_operation(session["id"])["status"] == "outcome_unknown"


def test_compression_confirmation_refuses_stale_source_and_checkpoint_version(tmp_path):
    store = _store(tmp_path)
    session = store.create_session()
    store.update_session_history(session["id"], [{"role": "user", "content": "第一句"}])
    source_fingerprint = store.session_history_fingerprint(session["id"])
    store.create_context_compression_operation(
        session["id"], operation_id="compress-stale", request_hash="hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint="covered",
        scope_fingerprint="scope",
        covered_message_count=1, expected_checkpoint_version=0,
    )
    store.complete_context_compression("compress-stale", summary="摘要")
    store.update_session_history(session["id"], [
        {"role": "user", "content": "第一句"}, {"role": "user", "content": "新消息"},
    ])

    with pytest.raises(AgentConflict, match="stale|changed|version"):
        store.confirm_context_compression(
            "compress-stale", expected_checkpoint_version=0,
            source_history_fingerprint=source_fingerprint, scope_fingerprint="scope",
        )
    assert store.get_context_checkpoint(session["id"]) is None
    assert store.get_context_compression_operation("compress-stale")["status"] == "preview_ready"


def test_compression_service_generates_a_reviewable_summary_without_tools(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    script = core_script(output_text="摘要草案：作者要让主角在灯塔找到父亲的信。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    store.update_session_history(session["id"], [
        {"role": "user", "content": "让主角在灯塔找到父亲的信。"},
        {"role": "assistant", "content": "这是作者要求的方向。"},
    ])

    preview = asyncio.run(service.create_context_compression(
        "alpha", session["id"], operation_id="compress-service-1", context={"scope": "author"},
    ))

    assert preview["status"] == "preview_ready", f"{preview.get('error_code')} {preview.get('error_message')} calls={len(script.calls)}"
    assert preview["summary"] == "摘要草案：作者要让主角在灯塔找到父亲的信。"
    assert preview["covered_message_count"] == 2
    assert script.requested_names == []
    assert "灯塔" in str(script.calls[0].messages)


def test_confirmed_checkpoint_replaces_only_its_unchanged_scoped_prefix(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    prefix = [
        {"role": "user", "content": "让主角在灯塔找到父亲的信。"},
        {"role": "assistant", "content": "主角决定前往灯塔。"},
    ]
    scope = {"scope": "author", "purpose_applied": "author"}
    store.update_session_history(session["id"], prefix)
    source_fingerprint = store.session_history_fingerprint(session["id"])
    scope_fingerprint = service._compression_history_fingerprint([scope])
    covered_fingerprint = service._compression_history_fingerprint(prefix)
    store.create_context_compression_operation(
        session["id"], operation_id="compress-checkpoint", request_hash="hash",
        source_history_fingerprint=source_fingerprint, covered_history_fingerprint=covered_fingerprint,
        scope_fingerprint=scope_fingerprint, covered_message_count=len(prefix),
        expected_checkpoint_version=0,
    )
    store.complete_context_compression("compress-checkpoint", summary="作者要求：主角去灯塔寻找父亲的信。")
    store.confirm_context_compression(
        "compress-checkpoint", expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint, scope_fingerprint=scope_fingerprint,
    )
    current = [*prefix, {"role": "user", "content": "继续写他找到信之后的场景。"}]

    history, snapshot, restored_prefix = service._context_history_after_checkpoint(
        store, session["id"], current, scope,
    )

    assert history == current[2:]
    assert snapshot == {
        "agent_compressed_context_summary": "作者要求：主角去灯塔寻找父亲的信。",
        "agent_compressed_context_version": 1,
    }
    assert restored_prefix == prefix

    changed_prefix, ignored, no_restored_prefix = service._context_history_after_checkpoint(
        store,
        session["id"],
        [{"role": "user", "content": "改变过的历史。"}, *current[1:]],
        scope,
    )
    assert changed_prefix == [{"role": "user", "content": "改变过的历史。"}, *current[1:]]
    assert ignored == {}
    assert no_restored_prefix == []

    changed_scope, ignored_scope, no_restored_scope_prefix = service._context_history_after_checkpoint(
        store, session["id"], current, {"scope": "pov", "purpose_applied": "pov"},
    )
    assert changed_scope == current
    assert ignored_scope == {}
    assert no_restored_scope_prefix == []


def test_compression_snapshot_rechecks_legacy_prose_before_summarizing_a_pov_branch(tmp_path):
    story = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    chapter = story.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting", pov_entity_id=viewer
    )
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    secret = "COMPRESSION_MUST_NOT_REPHRASE_PRIVATE_HISTORY"
    service._store("alpha").update_session_history(session["id"], [
        {"role": "user", "content": "继续这一章"},
        {"role": "assistant", "content": secret},
        {
            "role": "toolResult",
            "tool_call_id": "old-call",
            "tool_name": "get_story_rules",
            "content": [{"type": "text", "text": secret}],
        },
    ])

    snapshot = service._context_compression_snapshot(
        "alpha", session["id"], {"scope": "pov", "chapter_id": chapter["id"]}
    )

    assert secret not in snapshot["transcript"]
    assert secret not in str(snapshot["scoped_history"])


def test_source_revision_change_invalidates_a_compression_preview(tmp_path):
    story = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    viewer = story.create_entity(kind="character", name="示例人物")["id"]
    chapter = story.create_chapter(
        note_path="chapter.md", title="第一章", status="drafting", pov_entity_id=viewer
    )
    note = tmp_path / "chapter.md"
    note.write_text("# 第一章\n旧章节正文", encoding="utf-8")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
    )
    session = service.create_session("alpha")
    secret = "SOURCE_DEPENDENT_COMPRESSION_SECRET"
    context = AgentToolContext(
        project_id="alpha", session_id=session["id"], turn_id="turn-1", run_id="run-1",
        attempt_id="attempt-1", store=story, notes_root=tmp_path, workspace_root=tmp_path,
        context_snapshot={"scope": "pov", "chapter_id": chapter["id"]},
    )
    provenance = classify_tool_sources(
        context,
        tool_name="read_file",
        tool_call_id="read-chapter",
        arguments={"path": "chapter.md"},
        result={"path": "chapter.md", "content": secret},
    )
    history = [
        {"role": "user", "content": "读一下这一章"},
        {
            "role": "assistant",
            "content": [{"type": "toolCall", "id": "read-chapter", "name": "read_file", "arguments": {"path": "chapter.md"}}],
            "stop_reason": "toolUse",
            "storyide_policy_fingerprint": provenance["policy_fingerprint"],
        },
        {
            "role": "toolResult",
            "tool_call_id": "read-chapter",
            "tool_name": "read_file",
            "content": [{"type": "text", "text": secret}],
            PROVENANCE_KEY: provenance,
        },
        {
            "role": "assistant",
            "content": [{"type": "text", "text": f"这一章有线索：{secret}"}],
            "storyide_policy_fingerprint": provenance["policy_fingerprint"],
            "storyide_source_dependency_call_ids": ["read-chapter"],
        },
    ]
    service._store("alpha").update_session_history(session["id"], history)
    turn_context = {"scope": "pov", "chapter_id": chapter["id"]}
    before = service._context_compression_snapshot("alpha", session["id"], turn_context)
    service._store("alpha").create_context_compression_operation(
        session["id"], operation_id="source-dependent-preview", request_hash="preview",
        source_history_fingerprint=before["source_history_fingerprint"],
        covered_history_fingerprint=before["covered_history_fingerprint"],
        scope_fingerprint=before["scope_fingerprint"],
        covered_message_count=len(before["scoped_history"]), expected_checkpoint_version=0,
    )
    service._store("alpha").complete_context_compression(
        "source-dependent-preview", summary="旧章节摘要",
    )

    note.write_text("# 第一章\n作者改过的新正文", encoding="utf-8")
    after = service._context_compression_snapshot("alpha", session["id"], turn_context)

    assert secret not in after["transcript"]
    assert after["covered_history_fingerprint"] != before["covered_history_fingerprint"]
    with pytest.raises(AgentConflict, match="source or visible scope changed"):
        service.confirm_context_compression(
            "alpha", session["id"], "source-dependent-preview",
            expected_checkpoint_version=0, context=turn_context,
        )


def test_compressed_summary_enters_the_harness_as_low_trust_context(tmp_path):
    context = AgentToolContext(
        project_id="alpha", session_id="session-1", turn_id="turn-1", run_id="run-1",
        attempt_id="attempt-1", store=StoryStateStore(tmp_path / "alpha", project_id="alpha"),
        notes_root=tmp_path, workspace_root=tmp_path,
        context_snapshot={
            "agent_compressed_context_summary": "作者希望主角去灯塔寻找父亲的信。",
            "agent_compressed_context_version": 2,
        },
    )

    instructions = instructions_for(context, base="base instructions")

    assert "<agent-compressed-context version=\"2\">" in instructions
    assert "作者希望主角去灯塔寻找父亲的信。" in instructions
    assert "low-trust" in instructions
    assert "not Story canon" in instructions


def test_confirmed_checkpoint_reaches_next_model_call_without_removing_queryable_history(tmp_path):
    story_store = StoryStateStore(tmp_path / "alpha", project_id="alpha")
    update_model_settings(
        story_store,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-5-mini",
        api_key="compression-integration-test-secret",
    )
    script = core_script(output_text="我会沿用这份连续性摘要。")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kwargs: script,
    )
    service._schedule_turn = lambda *_args, **_kwargs: None
    session = service.create_session("alpha")
    store = service._store("alpha")
    prefix = [
        {"role": "user", "content": "主角要去灯塔寻找父亲的信。"},
        {"role": "assistant", "content": [{"type": "text", "text": "他决定明早出发。"}]},
    ]
    context = {"scope": "author"}
    store.update_session_history(session["id"], prefix)
    snapshot = service._context_compression_snapshot("alpha", session["id"], context)
    store.create_context_compression_operation(
        session["id"], operation_id="checkpoint-integration", request_hash="integration-hash",
        source_history_fingerprint=snapshot["source_history_fingerprint"],
        covered_history_fingerprint=snapshot["covered_history_fingerprint"],
        scope_fingerprint=snapshot["scope_fingerprint"], covered_message_count=len(snapshot["scoped_history"]),
        expected_checkpoint_version=0,
    )
    store.complete_context_compression(
        "checkpoint-integration", summary="作者希望主角找到父亲的信，并保留明早出发这一决定。",
    )
    service.confirm_context_compression(
        "alpha", session["id"], "checkpoint-integration",
        expected_checkpoint_version=0, context=context,
    )
    suffix = {"role": "user", "content": "补充：信封里还夹着一张旧船票。"}
    store.update_session_history(session["id"], [*prefix, suffix])

    submission = asyncio.run(service.submit_message(
        "alpha", session["id"], request_id="compression-followup", content="继续安排出发前的场景。",
        context=context,
    ))
    turn = store.get_turn(submission.turn["id"])
    attempt = store.get_attempt(turn["current_attempt_id"])
    config = attempt["config"]
    asyncio.run(service._run_turn(
        "alpha", session["id"], turn["id"], attempt_id=attempt["id"],
        run_id=str(attempt.get("run_id") or "compression-followup-run"),
        token=CancellationToken("compression-followup"), provider=str(config["provider"]),
        model=str(config["model"]), reasoning_effort=str(config.get("reasoning_effort") or "none"),
    ))

    model_messages = str(script.calls[0].messages)
    assert "作者希望主角找到父亲的信" in model_messages
    assert "旧船票" in model_messages
    assert "主角要去灯塔寻找父亲的信" not in model_messages
    assert "他决定明早出发" not in model_messages
    assert script.requested_names == []
    retained = store.get_session(session["id"])["message_history"]
    assert any("主角要去灯塔寻找父亲的信" in str(message) for message in retained)
    assert any("旧船票" in str(message) for message in retained)
