"""TA01：执行授权必须来自服务端记录，不能来自路由 profile/规则。

这些用例覆盖 [工具访问简化方案](../docs/superpowers/plans/2026-10-11-agent-tool-access-simplification-plan.md)
TA01 的 RED 清单：

- 改 profile/rule 不能批准具体操作；
- 替换内容 / 过期版本 / 跨项目的提案不能采用；
- 作者显式「只候选/不要入库」必须在执行层拦住直写；
- 通用 `write_file`/`apply_patch` 不能绕过 Story Commit 直接改章节文稿；
- 普通 auto 直写与显式采用在**没有第二张批准卡**时仍可用（服务端记录）。

RED 先写：实现之前这些用例必须失败。
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolDeferred, ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore


def _run(coro):
    return asyncio.run(coro)


def _story_context(tmp_path: Path, *, authorization_mode: str = "auto"):
    """One real project, session, turn, attempt and tool context."""

    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    (notes / "chapter.md").write_text("# 第一章\n\n[[林默]]看见了[[顾遥]]。\n", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    body = (notes / "chapter.md").read_text(encoding="utf-8")
    store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode=authorization_mode)
    turn = journal.create_turn(session["id"], request_id="ta01", prompt="完善人物设定")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="ta01-worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=store,
        notes_root=notes,
        workspace_root=notes,
        authorization_mode=authorization_mode,
        operation_journal=journal,
        defer_unapproved=True,
        tool_call_id="call-1",
    )
    return store, journal, turn, context


def _manifest(context, **overrides):
    manifest = {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "profile_ids": [],
        "rule_ids": [],
        "intent_phases": [],
        "selected_tool_names": [],
    }
    manifest.update(overrides)
    return manifest


def _adoption_manifest(context, *tools: str):
    """Route-authored metadata that used to be the whole adoption authorization."""

    return _manifest(
        context,
        profile_ids=["materials_propose", "materials_apply"],
        rule_ids=["materials.apply.v1"],
        intent_phases=["propose", "apply"],
        selected_tool_names=list(tools) or ["apply_story_proposals"],
    )


def _pending_proposal(store, context, name: str = "顾宁"):
    """Stage a real, committable pending proposal through the registered tool."""

    registry = build_story_tool_registry()
    definition = registry.get("stage_entity_change")
    args = definition.args_model(
        action="create", kind="character", name=name, summary="夜访者"
    )
    result = _run(definition.handler(context, args))
    return store.get_proposal(result["proposal_id"])


def test_routing_metadata_alone_cannot_authorize_proposal_adoption(tmp_path):
    """manifest 里有 materials_apply profile 和 rule，不等于作者批准了这批提案。"""

    store, _journal, _turn, context = _story_context(tmp_path)
    proposal = _pending_proposal(store, context)
    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)},
    )

    with pytest.raises((ToolDeferred, ToolRejected)):
        _run(
            registry.invoke_tool_neutral(
                "apply_story_proposals", context, "call-adopt", {"proposal_ids": [proposal["id"]]}
            )
        )

    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert store.list_commits() == []


def test_route_profile_change_cannot_switch_an_unapproved_apply_into_a_write(tmp_path):
    """即使同时出现 materials_write 与 materials_apply 两个 profile，也没有写批准。"""

    store, _journal, _turn, context = _story_context(tmp_path)
    proposal = _pending_proposal(store, context, "林默")
    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={
            "tool_exposure_manifest": _manifest(
                context,
                profile_ids=["materials_write", "materials_apply"],
                rule_ids=["materials.write.v1", "materials.apply.v1"],
                intent_phases=["apply"],
                selected_tool_names=["apply_story_proposals", "write_entity_change"],
            )
        },
    )

    with pytest.raises((ToolDeferred, ToolRejected)):
        _run(
            registry.invoke_tool_neutral(
                "apply_story_proposals", context, "call-adopt", {"proposal_ids": [proposal["id"]]}
            )
        )

    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert store.list_commits() == []


def test_replaced_proposal_content_is_rejected_against_the_confirmed_version(tmp_path):
    """同一 proposal id、换了内容：确认时绑定的 payload hash 必须让它失败。"""

    store, _journal, _turn, context = _story_context(tmp_path)
    proposal = _pending_proposal(store, context)
    registry = build_story_tool_registry()
    raw_args = {"proposal_ids": [proposal["id"]]}
    preview = registry.preview_call(
        "apply_story_proposals", context, raw_args, operation_id="confirmed-apply"
    )
    baseline = preview.get("approval_baseline")
    assert isinstance(baseline, dict), "adoption preview must freeze the confirmed versions"
    assert baseline["proposal_versions"][proposal["id"]] == proposal["payload_hash"]

    # The author confirmed version X; the stored proposal is now version Y.
    with store._connect() as connection:
        connection.execute(
            "UPDATE proposals SET payload_hash = ? WHERE id = ?",
            ("0" * 64, proposal["id"]),
        )

    context = replace(
        context,
        context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)},
        approved_interactions={
            "call-adopt": {
                "status": "resolved",
                "args_hash": preview["approval_baseline"]["args_hash"],
                "preview": preview,
            }
        },
    )

    with pytest.raises((ToolDeferred, ToolRejected), match="proposal_version_changed"):
        _run(registry.invoke_tool_neutral("apply_story_proposals", context, "call-adopt", raw_args))

    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert store.list_commits() == []


def test_candidate_only_constraint_blocks_direct_canon_write(tmp_path):
    """作者说「只做提案/不要入库」时，已发现的直写工具也不得写正典。"""

    store, _journal, _turn, context = _story_context(tmp_path, authorization_mode="auto")
    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={
            "tool_exposure_manifest": _manifest(
                context,
                profile_ids=["materials_write"],
                rule_ids=["materials.write.v1"],
                intent_phases=["apply"],
                selected_tool_names=["write_entity_change"],
                author_constraints=["candidate_only"],
            )
        },
    )

    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "write_entity_change",
                context,
                "call-write",
                {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"},
            )
        )

    assert store.list_entities() == []
    assert store.list_commits() == []


def test_candidate_only_constraint_also_blocks_proposal_adoption(tmp_path):
    """「只做提案」同样不能通过采用路径落库。"""

    store, _journal, _turn, context = _story_context(tmp_path, authorization_mode="auto")
    proposal = _pending_proposal(store, context)
    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={
            "tool_exposure_manifest": _manifest(
                context,
                profile_ids=["materials_apply"],
                rule_ids=["materials.apply.v1"],
                intent_phases=["apply"],
                selected_tool_names=["apply_story_proposals"],
                author_constraints=["candidate_only"],
            )
        },
    )

    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "apply_story_proposals", context, "call-adopt", {"proposal_ids": [proposal["id"]]}
            )
        )

    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert store.list_commits() == []


def test_workspace_write_cannot_edit_a_registered_chapter_document(tmp_path):
    """`write_file` 不能直接改章节文稿、绕过 Story Commit。"""

    store, _journal, _turn, context = _story_context(tmp_path)
    registry = build_story_tool_registry()
    before = (context.notes_root / "chapter.md").read_text(encoding="utf-8")

    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "write_file",
                context,
                "call-write-file",
                {"path": "chapter.md", "content": "# 第一章\n\n完全不同的正文。\n"},
            )
        )

    assert (context.notes_root / "chapter.md").read_text(encoding="utf-8") == before
    assert store.list_commits() == []


def test_workspace_patch_cannot_edit_a_registered_chapter_document(tmp_path):
    """`apply_patch` 同样不能改章节文稿。"""

    _store, _journal, _turn, context = _story_context(tmp_path)
    registry = build_story_tool_registry()
    before = (context.notes_root / "chapter.md").read_text(encoding="utf-8")

    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "apply_patch",
                context,
                "call-patch",
                {"path": "chapter.md", "find": "[[林默]]", "replace": "[[示例人物]]"},
            )
        )

    assert (context.notes_root / "chapter.md").read_text(encoding="utf-8") == before


def test_auto_mode_still_writes_ordinary_material_without_a_second_card(tmp_path):
    """回归保护：auto 下作者的普通资料直写仍按会话授权执行。"""

    store, journal, turn, context = _story_context(tmp_path, authorization_mode="auto")
    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={
            "tool_exposure_manifest": _manifest(
                context,
                profile_ids=["materials_write"],
                rule_ids=["materials.write.v1"],
                intent_phases=["apply"],
                selected_tool_names=["write_entity_change"],
            )
        },
    )

    result = _run(
        registry.invoke_tool_neutral(
            "write_entity_change",
            context,
            "call-write",
            {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"},
        )
    )

    assert result["status"] == "committed"
    assert [item["name"] for item in store.list_entities()] == ["示例人物"]
    operations = journal.list_operations(turn["id"])
    assert operations and operations[0]["status"] == "applied"


def test_server_recorded_author_confirmation_allows_adoption_without_a_card(tmp_path):
    """作者显式确认后由服务端落记录：auto 采用不需要第二张批准卡。"""

    store, journal, turn, context = _story_context(tmp_path, authorization_mode="auto")
    proposal = _pending_proposal(store, context)
    confirmation = journal.record_author_confirmation(
        session_id=context.session_id,
        turn_id=context.turn_id,
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )
    assert confirmation["status"] == "active"
    assert confirmation["scope"]["proposal_versions"][proposal["id"]] == proposal["payload_hash"]

    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)},
    )

    result = _run(
        registry.invoke_tool_neutral(
            "apply_story_proposals", context, "call-adopt", {"proposal_ids": [proposal["id"]]}
        )
    )

    assert result["complete"] is True
    assert store.get_proposal(proposal["id"])["status"] == "committed"
    assert len(store.list_commits()) == 1


def test_author_confirmation_does_not_cover_a_different_proposal(tmp_path):
    """记录只覆盖它绑定的确切 ID 集合。"""

    store, journal, turn, context = _story_context(tmp_path, authorization_mode="auto")
    approved = _pending_proposal(store, context, "顾宁")
    other = _pending_proposal(store, context, "另一个")
    journal.record_author_confirmation(
        session_id=context.session_id,
        turn_id=context.turn_id,
        attempt_id=context.attempt_id,
        proposal_ids=[approved["id"]],
    )

    registry = build_story_tool_registry()
    context = replace(
        context,
        context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)},
    )

    with pytest.raises((ToolDeferred, ToolRejected)):
        _run(
            registry.invoke_tool_neutral(
                "apply_story_proposals", context, "call-adopt", {"proposal_ids": [other["id"]]}
            )
        )

    assert store.get_proposal(other["id"])["status"] == "pending"
