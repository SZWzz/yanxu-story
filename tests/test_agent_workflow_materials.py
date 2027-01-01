"""P10. Preparation only reads the current project and model-visible records."""
from __future__ import annotations

from dataclasses import replace
import json

import pytest

from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.story_creation_guidance import read_creation_guide
from backend.story_state import StoryStateError, StoryStateStore


@pytest.fixture
def ctx(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="海上的月亮")
    agent = AgentStore(store)
    session = agent.create_session()["id"]
    notes = tmp_path / "notes"
    notes.mkdir()
    guide = read_creation_guide(store, notes, session)
    return AgentToolContext(
        project_id="alpha", session_id=session, turn_id="t", run_id="r", attempt_id="a",
        store=store, agent_store=agent, notes_root=notes,
        context_snapshot={
            "scope": "author", "_intent_source": "author", "_intent_task": "chat",
            "_intent_policy_version": 1, "_creative_workflow_version": 1,
            "_creation_request": {"instance": guide["instance"], "version": 0},
        },
    )


def _prepare(ctx, workflow="book_creation", guide=None):
    from backend.agent_workflow_materials import prepare_workflow_materials

    actual = guide or read_creation_guide(ctx.store, ctx.notes_root, ctx.session_id)
    return prepare_workflow_materials(ctx, actual, workflow)


def _stage(ctx, premise, **extra):
    service = ctx.store.blueprint_service()
    book = service.current("book")
    return service.stage_proposal(
        target_snapshot=book["target_ref"],
        content=book["content"] | {"premise": premise, **extra},
        source={"kind": "agent_tool_call", "session_id": ctx.session_id},
        operation_id="offer-" + ctx.session_id + "-" + str(len(service.drafts("book")["items"])),
    )["proposal"]


def _adopt(ctx, premise, **extra):
    service = ctx.store.blueprint_service()
    book = service.current("book")
    draft = _stage(ctx, premise, **extra)
    return service.adopt(
        draft_id=draft["id"], expected_draft_revision=draft["revision"],
        expected_current_hash=book["content_hash"], expected_adopted_revision_id=book["adopted_revision_id"],
        operation_id="adopt-" + draft["id"],
    )["revision_id"]


def test_empty_project_does_not_create_records(ctx):
    with ctx.store.transaction() as db:
        start = db.total_changes
        result = _prepare(ctx)
        assert result["book"]["alignment"] == "empty"
        assert not result["book"].get("excerpt") and not result["book"].get("pending")
        assert result["materials"]["visible_counts"] == dict(entities=0, relationships=0, facts=0, threads=0)
        assert db.total_changes == start


def test_book_settings_separate_adopted_pending_and_visible_characters(ctx):
    lead = ctx.store.create_entity(kind="character", name="小满")
    ctx.store.create_entity(kind="character", name="归档", status="archived")
    ctx.store.create_entity(kind="location", name="钟楼")
    _adopt(ctx, "修钟师", themes="选择", author_notes="PRIVATE_NOTE",
           style_profile={"voice_exemplars": ["PRIVATE_SAMPLE"]})
    _stage(ctx, "另一方向", themes="候选主题", style_profile={}, author_notes="")
    assert "settings" not in _prepare(ctx, "book_blueprint")["book"]
    ctx.context_snapshot["_creation_request"]["book_steps"] = 1
    data = _prepare(ctx, "book_blueprint")
    book = data["book"]
    assert book["excerpt"]["themes"] == "选择"
    assert book["settings"] == {"present": ["premise", "themes", "notes", "style"]}
    assert book["pending"]["excerpt"]["themes"] == "候选主题"
    assert book["pending"]["settings"] == {"present": ["premise", "themes"]}
    assert "materials" not in data and "PRIVATE_" not in str(data)
    assert _prepare(ctx, "material_building")["materials"]["voices"] == {"active": 1, "configured": 0}
    ctx.store.update_character_profile(
        lead["id"], {"dialogue_example": "PRIVATE_VOICE"}, expected_revision_id=lead["revision_id"],
    )
    assert _prepare(ctx, "book_blueprint") == data
    materials = _prepare(ctx, "material_building")
    assert materials["materials"]["voices"] == {"active": 1, "configured": 1}
    assert "PRIVATE_" not in str(materials)


def test_voice_coverage_works_before_book_and_counts_only_visible_characters(ctx):
    for name in ("有设定", "未设定", "隐藏"):
        person = ctx.store.create_entity(kind="character", name=name)
        if name != "未设定":
            ctx.store.update_character_profile(
                person["id"], {"catchphrases": ["PRIVATE_VOICE"]}, expected_revision_id=person["revision_id"],
            )
    with ctx.store._connect() as db:
        db.execute(
            "INSERT INTO story_material_bindings(project_id,entity_id,type_id,created_at) VALUES(?,?,?,?)",
            (ctx.project_id, person["id"], "custom", "now"),
        )
    result = _prepare(ctx, "material_building")
    assert result["materials"]["voices"] == {"active": 2, "configured": 1}
    assert "PRIVATE_VOICE" not in str(result)


def test_new_book_steps_keep_escaped_evidence_bounded_and_optional(ctx, monkeypatch):
    from backend.story_creation_guidance import bind_creation_intent, creation_guidance_instructions

    _adopt(ctx, "钟" * 300, themes='"' * 200, synopsis="\n" * 300 + "门", structure="山" * 500)
    _stage(ctx, "旧钟" * 300, themes="雨" * 400)
    snapshot = {"scope": "author"}
    bind_creation_intent(ctx.store, ctx.session_id, "请生成全书蓝图", snapshot)
    assert snapshot["_creation_request"]["book_steps"] == 1
    assert "声音卡" in creation_guidance_instructions(snapshot)
    result = _prepare(replace(ctx, context_snapshot=snapshot))
    assert len(json.dumps(result["book"]["excerpt"], ensure_ascii=False)) <= 980
    assert len(json.dumps(result, ensure_ascii=False)) <= 3400
    monkeypatch.setenv("STORYIDE_BOOK_SETTINGS_DISABLED", "1")
    disabled = {"scope": "author"}
    bind_creation_intent(ctx.store, ctx.session_id, "请生成全书蓝图", disabled)
    assert "book_steps" not in disabled["_creation_request"]


def test_workflow_planning_text_never_follows_a_visible_record_into_pov_history(ctx):
    from backend.agent_tool_provenance import PROVENANCE_KEY, classify_tool_sources
    from backend.agent_tool_scope import scope_history_for_turn

    viewer = ctx.store.create_entity(kind="character", name="阿南")["id"]
    _adopt(ctx, "AUTHOR_ONLY_TWIST")
    # A record identity in the same envelope must not make author prose safe.
    result = {"entity_id": viewer, "evidence": _prepare(ctx, "book_blueprint")}
    source = classify_tool_sources(
        ctx, tool_name="creative_workflow", tool_call_id="flow", arguments={"action": "prepare"}, result=result,
    )
    history = [{
        "role": "toolResult", "tool_call_id": "flow", "tool_name": "creative_workflow",
        "content": [{"type": "text", "text": json.dumps(result)}], PROVENANCE_KEY: source,
    }]
    projected, _ = scope_history_for_turn(
        ctx.store, history, purpose_applied="pov_generation", viewer_entity_id=viewer, story_position_id=None,
    )
    assert "AUTHOR_ONLY_TWIST" not in str(projected)
    assert source["classification"] == "project_free_text"
    assert "AUTHOR_ONLY_TWIST" not in str(source)


def test_hidden_and_archived_records_cannot_advance_author_workflow(ctx):
    _adopt(ctx, "漂移的灯塔")
    ctx.store.create_entity(kind="generic", name="hidden")
    ctx.store.create_entity(kind="character", name="archived", status="archived")
    guide = read_creation_guide(ctx.store, ctx.notes_root, ctx.session_id)
    assert not guide["facts"]["materials"]
    assert guide["phase"] == "materials_discussion"


def test_preparation_projects_only_model_visible_records(ctx, tmp_path):
    _adopt(ctx, "漂移的灯塔", author_notes="HIDDEN-AUTHOR", style_requirements="短句")
    store = ctx.store
    sibling = StoryStateStore(tmp_path, project_id="beta")
    sibling.create_project(project_id="beta", name="HIDDEN-PROJECT")
    sibling.create_entity(kind="character", name="HIDDEN-OTHER")
    store.create_entity(kind="generic", name="HIDDEN-ONLY")
    store.create_entity(kind="character", name="HIDDEN-ARCHIVED", status="archived")
    a = store.create_entity(kind="character", name="阿南", summary="HIDDEN-NOTES")
    b = store.create_entity(kind="character", name="阿北")
    store.create_relationship(source_entity_id=a["id"], target_entity_id=b["id"],
                              relation_type="friend", visibility="private", notes="HIDDEN-PRIVATE")
    store.create_fact(subject_entity_id=a["id"], predicate="目标", object_value="HIDDEN-FACT")
    store.create_thread(title="HIDDEN-THREAD")
    guide = read_creation_guide(store, ctx.notes_root, ctx.session_id)
    with store.transaction() as db:
        start = db.total_changes
        result = _prepare(ctx, "material_building", guide)
        assert db.total_changes == start
    assert result["book"]["excerpt"]["premise"] == "漂移的灯塔"
    assert result["book"]["excerpt"]["style_requirements"] == "短句"
    assert result["materials"]["visible_counts"] == dict(entities=2, relationships=0, facts=1, threads=1)
    assert {row["name"] for row in result["materials"]["entities"]} == {"阿南", "阿北"}
    assert "HIDDEN" not in json.dumps(result)
    assert "materials" not in _prepare(ctx, "book_blueprint")
    assert guide["phase"] == "chapter_planning"
    assert "materials" not in _prepare(ctx)


def test_manual_copy_is_for_review_only_even_if_unadopted(ctx):
    service = ctx.store.blueprint_service()
    book = service.current("book")
    service.save_draft(
        scope_key="book", content={"premise": "SECRET-MANUAL"},
        base_content_hash=book["content_hash"], base_adopted_revision_id=None,
        base_book_revision_id=None, operation_id="manual",
    )
    result = _prepare(ctx, "book_blueprint")
    assert result["book"]["manual_draft"] == {"status": "editing", "review_required": True}
    assert not result["book"].get("adopted_revision_id")
    assert "SECRET" not in str(result)


def test_edited_revision_is_not_presented_as_current(ctx):
    revision = _adopt(ctx, "SECRET-EXTERNAL")
    with ctx.store._connect() as db:
        db.execute("UPDATE story_blueprint_revisions SET content_hash='broken' WHERE id=?", (revision,))
    result = _prepare(ctx, "book_blueprint")
    assert result["book"]["alignment"] == "external-change"
    assert result["book"]["review_required"] is True
    assert "SECRET" not in str(result)


def test_evidence_fingerprint_ignores_hidden_rows_and_tracks_live_records(ctx):
    result = _prepare(ctx, "material_building")
    assert result["fingerprint"]
    ctx.store.create_entity(kind="generic", name="SECRET-ONLY")
    entity = ctx.store.create_entity(kind="character", name="SECRET-BOUND")
    with ctx.store._connect() as db:
        db.execute(
            "INSERT INTO story_material_bindings(project_id,entity_id,type_id,created_at) VALUES(?,?,?,?)",
            ("alpha", entity["id"], "custom", "now"),
        )
    assert result == _prepare(ctx, "material_building")
    ctx.store.create_entity(kind="character", name="可见")
    assert result["fingerprint"] != _prepare(ctx, "material_building")["fingerprint"]


def test_pending_is_unadopted_and_scoped_to_its_session(ctx):
    revision = _adopt(ctx, "已定方向")
    proposal = _stage(ctx, "本对话待定方向")
    other = replace(ctx, session_id=ctx.agent_store.create_session()["id"])
    _stage(other, "OTHER-SESSION")
    result = _prepare(ctx, "book_blueprint")
    assert result["book"]["adopted_revision_id"] == revision
    assert result["book"]["excerpt"]["premise"] == "已定方向"
    pending = result["book"]["pending"]
    assert pending["id"] == proposal["id"] and pending["status"] == "proposed"
    assert pending["excerpt"]["premise"] == "本对话待定方向"
    assert "OTHER-SESSION" not in str(result)
    stolen = read_creation_guide(ctx.store, ctx.notes_root, other.session_id)
    with pytest.raises(StoryStateError):
        _prepare(ctx, guide=stolen)


def test_reject_stale_guide_and_pending_revision(ctx):
    stale = read_creation_guide(ctx.store, ctx.notes_root, ctx.session_id)
    _adopt(ctx, "已采用")
    with pytest.raises(StoryStateError):
        _prepare(ctx, guide=stale)
    _stage(ctx, "未确认")
    guide = read_creation_guide(ctx.store, ctx.notes_root, ctx.session_id)
    with pytest.raises(StoryStateError):
        _prepare(ctx, guide=guide | {"blueprint": guide["blueprint"] | {"draft_revision": 17}})
    _adopt(ctx, "已换版")
    with pytest.raises(StoryStateError):
        _prepare(ctx, guide=guide)


@pytest.mark.parametrize("change", [
    {"scope": "reader"}, {"scope": "pov"}, {"viewer_entity_id": "v"},
    {"excluded_source_ids": ["restricted"]}, {"work_scope": "selection"},
    {"_child_artifact_scope": {"child_run_id": "r"}}, {"reader_position_id": "now"},
    {"_creation_request": {"instance": "former-instance"}},
])
def test_restricted_scope_or_recreated_project_cannot_prepare(ctx, change):
    with pytest.raises(StoryStateError):
        _prepare(replace(ctx, context_snapshot=ctx.context_snapshot | change))


def test_project_and_capability_ceilings_are_checked_before_reads(ctx):
    for replacement in (
        dict(project_id="beta"), dict(allowed_tool_names=frozenset({"creative_workflow"})),
        dict(deployable_tool_names=frozenset({"creative_workflow", "read_blueprint"})),
    ):
        with pytest.raises(StoryStateError):
            _prepare(replace(ctx, **replacement))


def test_budget_includes_json_escaping_and_prioritizes_referenced_entities(ctx):
    lead = ctx.store.create_entity(kind="character", name="星砂")
    _adopt(ctx, "潮汐" * 1000, synopsis='"' * 1200, structure="波" * 3200,
           style_requirements="利落", references=[{"kind": "entity", "id": lead["id"]}])
    _stage(ctx, "候选" * 1200, synopsis="雾" * 1300, structure="地球" * 900)
    for i in range(20):
        ctx.store.create_entity(kind="character", name=f"次要角色{i}" + '"' * 40)
    result = _prepare(ctx)
    assert len(json.dumps(result, ensure_ascii=False)) <= 3400
    assert result["materials"]["visible_counts"]["entities"] == 21
    assert result["materials"]["entities"][0]["name"] == "星砂"
    assert result["materials"]["entities_truncated"]
    assert result["book"]["excerpt"]["truncated"]
    assert result["book"]["pending"]["excerpt"]["truncated"]


def _materials_handoff(revision):
    return (f"根据当前采用的全书蓝图（版本 {revision}），先核对已有资料，再列出开篇需要的最小资料清单。"
            "每行一项，按「【已有】名称｜要补充的内容及依据」「【拟新增】名称｜用途及依据」"
            "「【未定】名称｜待确认的问题」排列。仅列实际需要的项目。先别保存，等我选定范围。")


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", [{}, {"write_policy": "no_write"}], ids=["accepted-prefill", "read-only-task"])
async def test_materials_handoff_prefers_one_workflow_without_losing_read_discovery(ctx, policy):
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import build_story_tool_registry
    from backend.story_creation_guidance import (
        bind_creation_intent, creation_guide_action, creation_guidance_instructions, creative_workflow,
        settle_creation_request,
    )

    revision = _adopt(ctx, "船只在黎明离港")
    creation_guide_action(ctx.store, ctx.notes_root, {
        "session_id": ctx.session_id, "action": "start", "expected_version": 0, "operation_id": "start",
    })
    snapshot = {"scope": "author", **policy}
    prompt = _materials_handoff(revision)
    bind_creation_intent(ctx.store, ctx.session_id, prompt, snapshot)
    snapshot["_creation_guidance"] = settle_creation_request(
        ctx.store, ctx.notes_root, ctx.session_id, "prepare", snapshot["_creation_request"])
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, _, manifest = await harness._prepare_exposure(replace(ctx, context_snapshot=snapshot), prompt)
    assert {"creative_workflow", "request_tool_capabilities"} <= set(manifest.initial_tool_names)
    assert not {"get_current_context", "read_blueprint", "search_story"} & set(manifest.initial_tool_names)
    assert "workflow='material_building'" in creation_guidance_instructions(exposed.context_snapshot)
    prepared = creative_workflow(exposed, "prepare", "material_building")
    assert prepared["evidence"]["materials"]["visible_counts"]["entities"] == 0
    assert "【已有】" in prepared["instruction"]
    _, _, expanded, _, outcomes = harness._expand_exposure(exposed, manifest, ["materials.read.entities"])
    assert outcomes["materials.read.entities"] and "list_story_entities" in expanded.selected_tool_names
    assert "stage_story_changeset" not in expanded.selected_tool_names


def test_old_handoff_after_a_blueprint_change_stops_even_if_the_guide_is_new(ctx):
    from backend.story_creation_guidance import bind_creation_intent, creative_workflow

    first = _adopt(ctx, "第一版")
    second = _adopt(ctx, "第二版")
    snapshot = {"scope": "author", "write_policy": "no_write"}
    bind_creation_intent(ctx.store, ctx.session_id, _materials_handoff(first), snapshot)
    for workflow in ("material_building", "book_creation", "book_blueprint"):
        result = creative_workflow(replace(ctx, context_snapshot=snapshot), "prepare", workflow)
        assert result["checkpoint"] == {"handoff": "author", "reason": "source_changed", "revision": second, "writes": 0}
        assert result["step"] == "review_book" and "evidence" not in result
    quoted = {"scope": "author", "write_policy": "no_write"}
    bind_creation_intent(ctx.store, ctx.session_id, "请分析这段话“" + _materials_handoff(first) + "”", quoted)
    assert not quoted.get("_creation_request", {}).get("materials_revision")


@pytest.mark.asyncio
async def test_author_can_prepare_materials_in_one_tool_call_without_discovery_or_writes(ctx):
    from backend.agent_core.types import StopReason
    from backend.agent_service import AgentService
    from tests.agent_runtime.test_core_service_flow import _said, _settle, _text, stepping, tool_call

    revision = _adopt(ctx, "船只在黎明离港")
    stream = stepping(
        _said(tool_call("prepare", "creative_workflow", {"action": "prepare", "workflow": "material_building"}),
              stop=StopReason.TOOL_USE),
        _said(_text("准备完毕。")),
    )
    service = AgentService(lambda _: ctx.store, lambda _: ctx.notes_root, stream_fn_factory=lambda **_: stream)
    try:
        session = service.create_session("alpha", authorization_mode="ask")["id"]
        submission = await service.submit_message(
            "alpha", session, provider="fake", request_id="prepare", content="先整理开篇资料清单，暂不建档。",
            context={"scope": "author", "write_policy": "no_write"},
        )
        turn = await _settle(service, session, {"succeeded", "failed"}, submission.turn["id"])
        assert turn["status"] == "succeeded"
        payload, = (e["payload"] for e in service.timeline("alpha", session)["events"]
                    if e["type"] == "tool_finished")
        assert payload["outcome"] == "success", str(payload)[:350]
        assert payload["result"]["step"] == "discuss_materials"
        evidence = payload["result"]["evidence"]
        assert evidence["book"]["adopted_revision_id"] == revision
        assert evidence["book"]["excerpt"]["premise"] == "船只在黎明离港"
        assert evidence["materials"]["visible_counts"]["entities"] == 0
        assert not ctx.store.list_entities() and not ctx.store.list_chapters()
        assert not ctx.agent_store.list_operations(turn["id"])
    finally:
        await service.shutdown()
