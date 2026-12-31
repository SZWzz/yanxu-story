"""Host child grants and live work belong to one project and one scope."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

import pytest

from backend.agent_child_scope import build_scope_fact
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tool_schemas import ManageSubagentsArgs
from backend.agent_tool_scope import resolve_turn_scope
from backend.agent_tools import _manage_subagents, build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_child_final_polish import _make_author_context, _run, _seed_turn
from tests.agent_runtime.test_child_material_scope import _delegate, _delegator, _scene, _sent_to_provider, _service
from tests.core_script import core_script


def _project(service, story, notes):
    journal = AgentStore(story)
    session, turn, attempt = _seed_turn(journal)
    ctx = replace(_make_author_context(story, journal, notes, session, turn, attempt),
                  project_id=story.project_id)
    runner = service._child_delegator_for_run(
        project_id=ctx.project_id, session_id=session["id"], store=journal,
        context=ctx, registry=build_story_tool_registry(), settings={}, provider="fixture",
    )
    runner.child_run_id_factory = lambda: "restored-child"
    return replace(ctx, child_delegator=runner)


def _start(ctx, **options):
    started = _run(ctx.child_delegator.start({
        "instruction": "整理资料", "budget": 3, "call_id": "call-1", "model_action_id": "act-1", **options,
    }))
    assert started["status"] == "waiting", started
    return started["child_run_id"]


def _progress(ctx):
    result = _run(_manage_subagents(ctx, ManageSubagentsArgs(action="list")))
    item, = result["subagents"]
    return item.get("progress", {}).get("activity")


@pytest.fixture
def matching_runs(tmp_path):
    projects = {pid: StoryStateStore(tmp_path / pid, project_id=pid) for pid in ("alpha", "beta")}
    service = AgentService(projects.__getitem__, lambda pid: tmp_path / pid)
    alpha, beta = [_project(service, story, tmp_path / pid) for pid, story in projects.items()]
    child_id = _start(alpha)
    assert child_id == _start(beta)
    for ctx in [alpha, beta]:
        row = ctx.agent_store.claim_child_attempt(child_id, worker_id="runner")["run"]
        service._emit_child_progress(ctx.project_id, row, activity=ctx.project_id + " private")
    return service, alpha, beta, child_id


@pytest.mark.parametrize("finish", ["cancel", "cancel_all", "terminal", "settle"])
def test_matching_child_ids_do_not_clear_another_projects_progress(matching_runs, finish):
    service, alpha, beta, child_id = matching_runs
    if finish == "cancel":
        _run(service.cancel_child_run("alpha", alpha.session_id, alpha.turn_id, child_id))
    elif finish == "cancel_all":
        _run(service.cancel_child_runs("alpha", alpha.session_id, alpha.turn_id))
    elif finish == "terminal":
        service._emit_child_progress(
            "alpha", alpha.agent_store.get_child_run(child_id), extra={"status": "succeeded"},
        )
    else:
        _run(service._settle_child_wait(
            "alpha", alpha.agent_store, alpha.agent_store.get_child_run(child_id), {"status": "failed"},
        ))
    assert _progress(beta) == "beta private"
    assert alpha.child_delegator.live_progress_lookup(child_id) is None


def test_child_progress_lookup_never_crosses_projects_with_the_same_child_id(matching_runs):
    _, alpha, beta, _ = matching_runs
    assert _progress(alpha) == "alpha private"
    assert _progress(beta) == "beta private"


def test_queued_child_tool_keeps_the_registered_viewer_after_chapter_pov_changes(tmp_path):
    scene = _scene(tmp_path)
    scene.context = replace(scene.context, context_snapshot={
        "scope": "pov", "chapter_id": scene.chapter["id"], "story_position_id": scene.late["id"],
    })
    stream = core_script(
        call_tools=["get_story_fact"],
        args_for={"get_story_fact": {"id": scene.hidden_fact["id"]}},
        output_text=f"分析完成：{scene.legal_fact['id']} 已核。",
    )
    service = _service(scene, stream)
    started = _run(_delegator(scene, service).start(
        _delegate(scene, [scene.legal_fact["id"]], tools=("get_story_fact",)),
    ))
    row = scene.journal.get_child_run(started["child_run_id"])
    assert row["scope_fact"]["viewer_entity_id"] == scene.viewer
    assert row["scope_fact"]["viewer_entity_source"] == "chapter_pov"
    scene.story.update_chapter(scene.chapter["id"], pov_entity_id=scene.other)
    _run(service.run_pending_child_runs("alpha"))
    sent = _sent_to_provider(stream)
    assert "钥匙在灯座夹层" not in sent
    assert "requested material unavailable" in sent


def test_unavailable_frozen_child_viewer_never_defaults_to_another_character(tmp_path):
    scene = _scene(tmp_path)
    active = resolve_turn_scope(scene.story, {
        "scope": "pov", "chapter_id": scene.chapter["id"], "viewer_entity_id": "deleted-character",
        "viewer_entity_source": "caller", "_child_artifact_scope": {"child_run_id": "queued"},
    })
    assert active["missing_viewer"]
    assert not active["viewer_entity_id"]


def test_invalid_explicit_child_scope_cannot_fall_back_to_author(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _project(AgentService(lambda _: story, lambda _: tmp_path), story, tmp_path)
    ctx.child_delegator.scope_fact = {"scope": "pov", "viewer_entity_id": "limited-viewer"}
    result = _run(ctx.child_delegator.start({
        "instruction": "整理资料", "budget": 3, "call_id": "call-1", "model_action_id": "act-1",
    }))
    assert result["status"] == "refused"
    assert result["code"] == "child-scope-unprovable"
    assert ctx.agent_store.get_child_run("restored-child") is None


def test_continuation_checks_the_original_child_scope_fingerprint(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _project(AgentService(lambda _: story, lambda _: tmp_path), story, tmp_path)
    child_id = _start(ctx)
    narrow = build_scope_fact({"scope": "pov", "viewer_entity_id": "limited-viewer"})
    with sqlite3.connect(story.agent_db_path) as db:
        db.execute(
            "UPDATE agent_v2_child_runs SET status = 'succeeded', scope_fingerprint = ? "
            "WHERE project_id = ? AND child_run_id = ?",
            (narrow["fingerprint"], story.project_id, child_id),
        )
    ctx.child_delegator.child_run_id_factory = lambda: "next-child"
    result = _run(ctx.child_delegator.continue_from({
        "child_run_id": child_id, "instruction": "复核", "budget": 3,
        "call_id": "call-2", "model_action_id": "act-2",
    }))
    assert result["status"] == "refused"
    assert result["code"] == "child-scope-unprovable"
    assert ctx.agent_store.get_child_run("next-child") is None


def test_plain_delegation_cannot_link_an_unchecked_archive(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _project(AgentService(lambda _: story, lambda _: tmp_path), story, tmp_path)
    result = _run(ctx.child_delegator.start({
        "instruction": "查看之前结论", "budget": 3, "call_id": "call-1", "model_action_id": "act-1",
        "continued_from_child_run_id": "other-session-child",
    }))
    assert result["status"] == "refused"
    assert ctx.agent_store.get_child_run("restored-child") is None


def test_queued_continuation_cannot_replay_another_sessions_archive(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    stream = core_script(output_text="不应执行")
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: stream)
    ctx = _project(service, story, tmp_path)
    child_id = _start(ctx)
    ctx.agent_store.update_child_run(child_id, status="succeeded", result={"findings": "可见资料"})
    other = _project(service, story, tmp_path)
    other.child_delegator.child_run_id_factory = lambda: "other-session-child"
    other_id = _start(other)
    other.agent_store.update_child_run(other_id, status="succeeded", result={"findings": "其他会话结论"})
    ctx.child_delegator.child_run_id_factory = lambda: "next-child"
    result = _run(ctx.child_delegator.continue_from({
        "child_run_id": child_id, "instruction": "复核", "budget": 3,
        "call_id": "call-2", "model_action_id": "act-2",
    }))
    assert result["status"] == "waiting"
    with sqlite3.connect(story.agent_db_path) as db:
        db.execute(
            "UPDATE agent_v2_child_runs SET options_json = ? WHERE project_id = ? AND child_run_id = ?",
            (json.dumps({"continued_from_child_run_id": other_id}), story.project_id, "next-child"),
        )
    reports = _run(service.run_pending_child_runs("alpha"))
    report = next(item for item in reports if item["child_run_id"] == "next-child")
    assert not stream.entered
    assert report["payload"]["code"] == "child-scope-unprovable"


@pytest.mark.parametrize("withdrawal", ["before_admission", "while_queued", "none"])
def test_continuation_rechecks_material_access_before_reusing_the_archive(tmp_path, withdrawal):
    story = StoryStateStore(tmp_path, project_id="alpha")
    stream = core_script(output_text="资料已核对")
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: stream)
    ctx = _project(service, story, tmp_path)
    entity = story.create_entity(kind="character", name="陈灯", summary="已撤回的资料")
    child_id = _start(ctx, material_refs=[entity["id"]])
    report, = _run(service.run_pending_child_runs("alpha"))
    assert report["payload"]["status"] == "succeeded"
    if withdrawal == "before_admission":
        story.delete_entity(entity["id"], expected_revision_id=entity["revision_id"])
        assert not ctx.child_delegator.scope_validator(entity["id"])
    ctx.child_delegator.child_run_id_factory = lambda: "next-child"
    result = _run(ctx.child_delegator.continue_from({
        "child_run_id": child_id, "instruction": "复核", "budget": 3,
        "call_id": "call-2", "model_action_id": "act-2",
    }))
    if withdrawal == "before_admission":
        assert result["status"] == "refused"
        assert result["code"] == "material-out-of-scope"
        assert ctx.agent_store.get_child_run("next-child") is None
    else:
        assert result["status"] == "waiting"
        if withdrawal == "while_queued":
            story.delete_entity(entity["id"], expected_revision_id=entity["revision_id"])
        replay = core_script(output_text="完成复核")
        driver = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: replay)
        report, = _run(driver.run_pending_child_runs("alpha"))
        if withdrawal == "none":
            assert replay.entered
            assert report["payload"]["status"] == "succeeded"
            assert ctx.agent_store.child_charged_requests("next-child") > 0
        else:
            assert not replay.entered
            assert report["payload"]["code"] == "child-scope-unprovable"
            assert ctx.agent_store.get_child_run("next-child")["budget_reserved"] == 0


@pytest.mark.parametrize("damage", [
    "invalid_fact", "missing_fact", "different_fact", "missing_viewer", "missing_reader_position",
    "legacy_reader_without_position", "legacy",
])
def test_recovery_backfills_only_genuinely_legacy_child_scope(tmp_path, damage):
    story = StoryStateStore(tmp_path, project_id="alpha")
    stream = core_script(output_text="完成")
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: stream)
    ctx = _project(service, story, tmp_path)
    journal = ctx.agent_store
    turn = journal.get_turn(ctx.turn_id)
    journal.begin_submission(
        ctx.session_id, request_id=turn["request_id"], worker_id="fixture", request_hash="a" * 64,
        scope_snapshot={"context": {"scope": "reader" if damage == "legacy_reader_without_position" else "author"}},
    )
    entity = story.create_entity(kind="character", name="陈灯", summary="禁止外传")
    child_id = _start(ctx, material_refs=[entity["id"]])
    narrow = build_scope_fact({"scope": "pov", "viewer_entity_id": "limited-viewer"})
    incomplete_pov = build_scope_fact({"scope": "pov"})
    incomplete_reader = build_scope_fact({"scope": "reader"})
    # A narrow child can differ from the author who originally delegated it.
    # A stored fingerprint is evidence of the child-specific scope.
    saved, fingerprint = {
        "invalid_fact": ({**narrow, "viewer_entity_id": "changed"}, narrow["fingerprint"]),
        "missing_fact": (None, narrow["fingerprint"]),
        "different_fact": (build_scope_fact({"scope": "author"}), narrow["fingerprint"]),
        "missing_viewer": (incomplete_pov, incomplete_pov["fingerprint"]),
        "missing_reader_position": (incomplete_reader, incomplete_reader["fingerprint"]),
        "legacy_reader_without_position": (None, ""),
        "legacy": (None, ""),
    }[damage]
    with sqlite3.connect(story.agent_db_path) as db:
        db.execute(
            "UPDATE agent_v2_child_runs SET scope_fact_json = ?, scope_fingerprint = ? "
            "WHERE project_id = ? AND child_run_id = ?",
            (json.dumps(saved) if saved else "", fingerprint, "alpha", child_id),
        )
    report, = _run(service.run_pending_child_runs("alpha"))
    if damage == "legacy":
        assert report["payload"]["status"] == "succeeded"
        assert stream.entered
    else:
        assert report["payload"].get("code") == "child-scope-unprovable"
        assert not stream.entered
        assert journal.get_child_run(child_id)["budget_reserved"] == 0
