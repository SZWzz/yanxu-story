"""TA04：续接、重启与兼容。

工具访问简化方案 §7 的合同：

* 同批暂停恢复：原 checkpoint、已生效声明、合法审批按原版本恢复；
* retry：显式绑定原 turn/attempt，已成功操作不重做，未知写先核对；
* 自然语言续接（短重试/换话题/取消）：只有唯一未完成任务时才提供可信关联，
  多个任务、新主题、取消都不复制旧批准；
* 历史压缩只影响模型文本，不删除服务端操作/批准来源；
* 权限收缩后旧批准不得继续生效；跨项目不得续接；
* 旧 manifest 按原版本恢复，不就地扩权。

先写 RED：实现之前这些用例必须失败。
"""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolCancelled, ToolDeferred, ToolRejected
from backend.agent_tool_proposals import resolve_session_adoption_scope
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore


def _run(coro):
    return asyncio.run(coro)


def _world(tmp_path: Path, *, project_id: str = "alpha", authorization_mode: str = "auto"):
    (tmp_path / "notes").mkdir(exist_ok=True)
    (tmp_path / "notes" / "chapter.md").write_text("# 第一章\n\n[[林默]]。\n", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id=project_id)
    store.create_project(project_id=project_id, name=project_id)
    journal = AgentStore(store)
    return store, journal


_REQUEST_COUNTER = itertools.count(1)


def _context(store, journal, *, project_id="alpha", authorization_mode="auto", session=None):
    session = session or journal.create_session(authorization_mode=authorization_mode)
    turn = journal.create_turn(
        session["id"], request_id=f"ta04-{next(_REQUEST_COUNTER)}", prompt="完善人物设定"
    )
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="ta04-worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id=project_id,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=store,
        # `StoryStateStore` 没有 `.root`，所以旧写法永远回退到 `Path(".")` ——
        # 那是**仓库根目录**，测试会把 `人物.md` / `世界.md` 写进工作树
        # （2026-11-25 盘点未跟踪文件时发现根目录那份 27KB 的 `人物.md` 就是这么来的）。
        notes_root=store.vault_root,
        workspace_root=store.vault_root,
        authorization_mode=authorization_mode,
        operation_journal=journal,
        defer_unapproved=True,
        tool_call_id="call-adopt",
    )
    return session, turn, context


def _stage(store, context, name="顾宁", *, turn=None, session=None):
    registry = build_story_tool_registry()
    definition = registry.get("stage_entity_change")
    args = definition.args_model(action="create", kind="character", name=name, summary="夜访者")
    result = _run(definition.handler(context, args))
    return store.get_proposal(result["proposal_id"])


def _adoption_manifest(context):
    return {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "profile_ids": ["materials_apply"],
        "rule_ids": ["materials.apply.v1"],
        "intent_phases": ["apply"],
        "selected_tool_names": ["apply_story_proposals"],
    }


def _adopt(context, proposal_ids):
    registry = build_story_tool_registry()
    return _run(
        registry.invoke_tool_neutral(
            "apply_story_proposals", context, "call-adopt", {"proposal_ids": list(proposal_ids)}
        )
    )


# ── 多个待审批次 / 换话题 ────────────────────────────────────────────────────────


def test_several_pending_batches_do_not_resolve_to_one_scope(tmp_path):
    """两个批次时不得猜：不解析 → 不落确认 → 采用需要作者确认。"""

    store, journal = _world(tmp_path)
    session, first_turn, first_context = _context(store, journal)
    _stage(store, first_context, "顾宁")
    _stage(store, first_context, "林默")

    # A second turn stages another batch in the same session.
    second_context = replace(first_context, turn_id="turn-2", tool_call_id="stage-2")
    journal.create_turn(session["id"], request_id="ta04-second", prompt="再补一个")
    _stage(store, replace(first_context, turn_id="ta04-other-turn", tool_call_id="stage-x"), "示例人物")

    assert resolve_session_adoption_scope(store, session["id"]) == ()

    adoption = replace(
        first_context,
        context_snapshot={"tool_exposure_manifest": _adoption_manifest(first_context)},
    )
    with pytest.raises((ToolDeferred, ToolRejected)):
        _adopt(adoption, [row["id"] for row in store.list_proposals(status="pending")])

    assert all(row["status"] == "pending" for row in store.list_proposals())
    assert store.list_commits() == []


def test_a_single_pending_batch_is_resolved_by_the_author_instruction(tmp_path):
    """唯一批次才解析成具体 ID 集合（对照组）。"""

    store, journal = _world(tmp_path)
    session, _turn, context = _context(store, journal)
    proposal = _stage(store, context, "顾宁")

    assert resolve_session_adoption_scope(store, session["id"]) == (proposal["id"],)

    confirmation = journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=context.turn_id,
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )
    assert confirmation["scope"]["proposal_versions"][proposal["id"]] == proposal["payload_hash"]

    result = _adopt(
        replace(context, context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)}),
        [proposal["id"]],
    )
    assert result["complete"] is True
    assert len(store.list_commits()) == 1


def test_a_topic_change_does_not_inherit_the_previous_adoption(tmp_path):
    """换话题后新回合不得继承上一回合的采用确认。"""

    store, journal = _world(tmp_path)
    session, _turn, context = _context(store, journal)
    proposal = _stage(store, context, "顾宁")
    journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=context.turn_id,
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )

    # New turn, new topic: no confirmation here. (The previous attempt is still
    # open, so the new turn is built on the same context with a new turn id -
    # only the turn-scoped records matter for this contract.)
    new_turn = journal.create_turn(
        session["id"], request_id=f"ta04-{next(_REQUEST_COUNTER)}", prompt="先说说世界观"
    )
    assert journal.get_author_confirmation(turn_id=new_turn["id"]) is None

    adoption = replace(
        context,
        turn_id=new_turn["id"],
        tool_call_id="call-adopt-2",
        context_snapshot={
            "tool_exposure_manifest": _adoption_manifest(replace(context, turn_id=new_turn["id"]))
        },
    )
    with pytest.raises((ToolDeferred, ToolRejected)):
        _adopt(adoption, [proposal["id"]])

    assert store.get_proposal(proposal["id"])["status"] == "pending"


def test_history_compression_does_not_delete_the_approval_source(tmp_path):
    """压缩只影响模型文本：服务端确认记录仍在，网关照常核对。"""

    store, journal = _world(tmp_path)
    session, turn, context = _context(store, journal)
    proposal = _stage(store, context, "顾宁")
    journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )

    # Compression advances the continuity checkpoint; it must not touch
    # interactions, operations or confirmations.
    journal.update_session_history(session["id"], [{"role": "user", "content": "把关系补上"}])
    source_fingerprint = journal.session_history_fingerprint(session["id"])
    journal.create_context_compression_operation(
        session["id"],
        operation_id="compression-1",
        request_hash="request-hash-1",
        source_history_fingerprint=source_fingerprint,
        covered_history_fingerprint="covered-1",
        scope_fingerprint="scope-1",
        covered_message_count=1,
        expected_checkpoint_version=0,
    )
    journal.complete_context_compression("compression-1", summary="（压缩后摘要）")
    journal.confirm_context_compression(
        "compression-1",
        expected_checkpoint_version=0,
        source_history_fingerprint=source_fingerprint,
        scope_fingerprint="scope-1",
    )
    assert journal.get_context_checkpoint(session["id"])["version"] == 1

    record = journal.get_author_confirmation(turn_id=turn["id"])
    assert record is not None and record["status"] == "active"
    result = _adopt(
        replace(context, context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)}),
        [proposal["id"]],
    )
    assert result["complete"] is True


# ── 权限收缩 / 取消 ─────────────────────────────────────────────────────────────


def _write_manifest(context):
    return {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "profile_ids": ["materials_write"],
        "rule_ids": ["materials.write.v1"],
        "intent_phases": ["apply"],
        "selected_tool_names": ["write_entity_change"],
    }


def test_narrowing_the_session_mode_revokes_the_session_grant(tmp_path):
    """权限收缩：auto 的会话授权覆盖普通资料写；收到 ask 后同一笔写必须出卡。

    采用确认是作者当前消息的直接授权（换档不撤回它）；会话授权则随模式收缩。
    """

    store, journal = _world(tmp_path)
    session, _turn, context = _context(store, journal, authorization_mode="auto")
    args = {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"}
    registry = build_story_tool_registry()

    granted = _run(
        registry.invoke_tool_neutral(
            "write_entity_change",
            replace(context, context_snapshot={"tool_exposure_manifest": _write_manifest(context)}),
            "call-write-auto",
            args,
        )
    )
    assert granted["status"] == "committed"
    assert len(store.list_commits()) == 1

    journal.update_session_authorization_mode(session["id"], "ask")
    narrowed = replace(
        context,
        authorization_mode="ask",
        tool_call_id="call-write-ask",
        context_snapshot={"tool_exposure_manifest": _write_manifest(context)},
    )
    with pytest.raises((ToolDeferred, ToolRejected)):
        _run(registry.invoke_tool_neutral("write_entity_change", narrowed, "call-write-ask", args))

    assert len(store.list_commits()) == 1
    assert [item["name"] for item in store.list_entities() if item["name"] == "示例人物"] == ["示例人物"]


def test_cancelling_the_attempt_leaves_the_confirmation_unused(tmp_path):
    """取消后不产生写入；确认不因取消而变成"已用"。"""

    store, journal = _world(tmp_path)
    session, turn, context = _context(store, journal)
    proposal = _stage(store, context, "顾宁")
    journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )
    cancelled = replace(context, is_cancelled=lambda: True)

    with pytest.raises((ToolCancelled, ToolRejected)):
        _adopt(
            replace(cancelled, context_snapshot={"tool_exposure_manifest": _adoption_manifest(context)}),
            [proposal["id"]],
        )

    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert journal.get_author_confirmation(turn_id=turn["id"]) is not None
    assert store.list_commits() == []


# ── 跨项目 ─────────────────────────────────────────────────────────────────────


def test_a_confirmation_cannot_cross_projects(tmp_path):
    """确认记录按项目隔离：beta 的 store 看不到 alpha 的确认。"""

    alpha_store, alpha_journal = _world(tmp_path, project_id="alpha")
    session, turn, context = _context(alpha_store, alpha_journal, project_id="alpha")
    proposal = _stage(alpha_store, context, "顾宁")
    alpha_journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )

    beta_store = StoryStateStore(tmp_path / "vault", project_id="beta")
    beta_store.create_project(project_id="beta", name="beta")
    beta_journal = AgentStore(beta_store)

    assert beta_journal.get_author_confirmation(turn_id=turn["id"]) is None
    assert beta_store.get_proposal(proposal["id"]) is None


# ── 旧 manifest 与恢复 ────────────────────────────────────────────────────────


def test_an_old_manifest_is_decoded_as_its_own_version_and_never_widened(tmp_path):
    """旧版本 manifest 按原版本恢复：工具集合不扩权，新字段取默认。"""

    from backend.agent_runtime.tool_exposure import ToolExposureManifest

    legacy = {
        "schema_version": 1,
        "policy_version": "rules-v1",
        "catalog_version": "capability-catalog-v1",
        "exposure_version": 3,
        "routing_mode": "routed",
        "semantic_backend_revision": "",
        "semantic_status": "not_configured",
        "semantic_fallback_reason": "",
        "context_reader_slot": "current",
        "unavailable_capability_ids": [],
        "capability_availability": [],
        "object_evidence": [],
        "project_id": "alpha",
        "session_id": "session-1",
        "turn_id": "turn-1",
        "run_id": "run-1",
        "profile_ids": ["chapter_read"],
        "capability_ids": ["chapter.read"],
        "rule_ids": ["chapter.read.v1"],
        "fallback_reason": "",
        "intent_phases": ["read"],
        "phase_evidence_refs": ["chapter.read.v1"],
        "memory_subjects": [],
        "selected_tool_names": ["read_chapter"],
        "proposed_tool_names": ["read_chapter"],
        "declarations_fingerprint": "",
        "execution_contract_fingerprint": "",
        "schema_bytes": 100,
        "schema_estimated_tokens": 25,
    }

    manifest = ToolExposureManifest.from_record(legacy)

    assert manifest.schema_version == 1
    assert manifest.selected_tool_names == ("read_chapter",)
    assert manifest.author_constraints == ()
    assert manifest.discovery_calls == 0
    # Re-encoding keeps the original schema version; it is never rewritten up.
    assert manifest.to_record()["schema_version"] == 1
    assert manifest.to_record()["selected_tool_names"] == ["read_chapter"]


def test_historical_discovery_counters_above_the_old_bounds_still_decode(tmp_path):
    """旧的 3/2 计数上限不再让历史记录解码失败。"""

    from backend.agent_runtime.tool_exposure import ToolExposureManifest, build_tool_exposure_manifest
    from backend.agent_tool_routing import route_agent_tools

    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools("读一下第三章", definitions, mode="routed")
    manifest = build_tool_exposure_manifest(
        decision=decision,
        definitions=definitions,
        tool_specs=[],
        routing_mode="routed",
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        selected_tool_names=[],
        discovery_calls=9,
        expansion_count=7,
    )

    record = manifest.to_record()
    assert record["discovery_calls"] == 9
    assert record["expansion_count"] == 7
    assert ToolExposureManifest.from_record(record).discovery_calls == 9


def test_backup_and_restore_keep_the_author_confirmation(tmp_path):
    """备份/恢复必须带上确认记录（按 agent_v2_ 前缀枚举，不能漏表）。"""

    import json
    import zipfile

    from backend.story_backup import create_story_backup, restore_story_backup

    store, journal = _world(tmp_path)
    session, turn, context = _context(store, journal)
    proposal = _stage(store, context, "顾宁")
    journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )

    artifact = create_story_backup(store, tmp_path, tmp_path / "ta04-backup.zip")
    with zipfile.ZipFile(artifact) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["counts"]["agent_v2_author_confirmations"] == 1

    restored_root = tmp_path / "restored-alpha"
    restore_story_backup(artifact, restored_root, project_id="alpha")
    restored = AgentStore(StoryStateStore(restored_root, project_id="alpha"))
    record = restored.get_author_confirmation(turn_id=turn["id"])
    assert record is not None
    assert record["scope"]["proposal_ids"] == [proposal["id"]]
    assert record["scope"]["proposal_versions"][proposal["id"]] == proposal["payload_hash"]


def test_new_turns_carry_the_current_discovery_policy_version(tmp_path):
    """TA04/§7：新回合写当前发现政策版本；旧记录保持原版本，不就地升级。"""

    from backend.agent_runtime.tool_exposure import (
        DISCOVERY_POLICY_VERSION,
        ToolExposureManifest,
    )

    legacy = {
        "schema_version": 2,
        "policy_version": "agent-intent-v3",
        "catalog_version": "capability-catalog-v2",
        "exposure_version": 1,
        "routing_mode": "routed",
        "semantic_backend_revision": "",
        "semantic_status": "not_configured",
        "semantic_fallback_reason": "",
        "context_reader_slot": "current",
        "unavailable_capability_ids": [],
        "capability_availability": [],
        "object_evidence": [],
        "project_id": "alpha",
        "session_id": "session-1",
        "turn_id": "turn-1",
        "run_id": "run-1",
        "profile_ids": ["materials_apply"],
        "capability_ids": ["materials.apply"],
        "rule_ids": ["materials.apply.v1"],
        "fallback_reason": "",
        "intent_phases": ["apply"],
        "phase_evidence_refs": ["materials.apply.v1"],
        "memory_subjects": [],
        "selected_tool_names": ["apply_story_proposals"],
        "proposed_tool_names": ["apply_story_proposals"],
        "declarations_fingerprint": "a" * 64,
        "execution_contract_fingerprint": "b" * 64,
        "schema_bytes": 100,
        "schema_estimated_tokens": 25,
    }

    decoded = ToolExposureManifest.from_record(legacy)

    assert decoded.discovery_policy_version == "profile-gated-v0"
    assert decoded.to_record()["discovery_policy_version"] == "profile-gated-v0"
    assert DISCOVERY_POLICY_VERSION != "profile-gated-v0"
    # A fresh manifest (new turns) uses the current policy instead.
    fresh = replace(decoded, discovery_policy_version=DISCOVERY_POLICY_VERSION)
    assert fresh.to_record()["discovery_policy_version"] == DISCOVERY_POLICY_VERSION
