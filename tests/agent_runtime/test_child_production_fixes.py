"""Regression tests for the 9 subagent production fixes (session 8d095f66)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_child_policy import (
    CHILD_POLICY_VERSION,
    DEFAULT_CHILD_CONCURRENCY,
    DEFAULT_CHILD_POLICY,
    DEFAULT_ROOT_REQUEST_LIMIT,
    STAGED_CHILD_POLICY,
    ChildRequest,
)
from backend.agent_child_runner import ReadonlyChildRunner, _as_request
from backend.agent_core.events import ToolExecutionEnd
from backend.agent_core.types import AssistantMessage, TextContent, ToolCall
from backend.agent_runtime.event_projection import EventProjector
from backend.agent_runtime.tools import SUSPEND_KEY
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tool_schemas import DelegateReadonlyAnalysisArgs
from backend.agent_tools import (
    AgentToolContext,
    _offloaded_tool_result,
    build_story_tool_registry,
)
from backend.execution_admission import MAX_ACTIVE_RUNS_GLOBAL, serialized_size_bytes
from backend.story_state import StoryStateStore
from yanxu_harness.tasks import BudgetUnit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402


def _setup_store(tmp_path: Path, project_id: str = "alpha") -> tuple[StoryStateStore, AgentStore, dict[str, Any], dict[str, Any], dict[str, Any]]:
    story = StoryStateStore(tmp_path / f"vault-{project_id}", project_id=project_id)
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], prompt="核查全书", request_id=f"req-{project_id}-{turn_seq()}")
    attempt = journal.claim_attempt(str(turn["current_attempt_id"]), worker_id="w-parent", lease_seconds=120.0)
    assert attempt is not None
    return story, journal, session, turn, attempt


_SEQ = 0


def turn_seq() -> int:
    global _SEQ
    _SEQ += 1
    return _SEQ


def _register_child(
    journal: AgentStore,
    turn: dict[str, Any],
    attempt: dict[str, Any],
    *,
    child_run_id: str,
    root_task_id: str,
    budget_reserved: float = 16.0,
    parent_budget: float | None = None,
    root_budget_limit: float | None = None,
    call_id: str | None = None,
) -> dict[str, Any]:
    row, created, code, reason = journal.register_child_run_admitted(
        child_run_id=child_run_id,
        parent_turn_id=turn["id"],
        parent_attempt_id=str(attempt["id"]),
        parent_run_id=str(attempt["run_id"]),
        parent_task_id=turn["id"],
        spawn_identity=f"spawn:{child_run_id}",
        call_id=call_id or f"call-{child_run_id}",
        instruction=f"检查 {child_run_id}",
        budget_reserved=budget_reserved,
        parent_budget=parent_budget,
        root_budget_limit=1000.0 if root_budget_limit is None else root_budget_limit,
        scope_fact={"scope": "author", "version": 1, "fingerprint": "sha256:" + "a" * 64},
        root_task_id=root_task_id,
    )
    assert created and code == "", (created, code, reason)
    return row


def _suspend_turn_waiting_child(
    journal: AgentStore,
    turn: dict[str, Any],
    attempt: dict[str, Any],
    *,
    child_run_id: str,
    call_id: str,
    worker_id: str = "w-parent",
    expires_in_seconds: float = 1800.0,
) -> dict[str, Any]:
    return journal.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=str(attempt["id"]),
        pending={
            "kind": "child_wait",
            "batch_id": f"batch-{child_run_id}",
            "version": 1,
            "items": [
                {
                    "kind": "child_wait",
                    "tool_name": "delegate_readonly_analysis",
                    "tool_call_id": call_id,
                    "args": {"instruction": "检查"},
                    "child_run_id": child_run_id,
                }
            ],
        },
        result_history=[],
        expires_in_seconds=expires_in_seconds,
        worker_id=worker_id,
        lease_token=str(attempt["lease_token"]),
    )


# ---------------------------------------------------------------------------
# Fix 1: Sibling children share the root execution slot; cross-root excluded
# ---------------------------------------------------------------------------


def test_sibling_children_share_root_slot_while_different_root_stays_exclusive(tmp_path: Path) -> None:
    assert MAX_ACTIVE_RUNS_GLOBAL == 1
    assert DEFAULT_CHILD_CONCURRENCY == 6
    assert DEFAULT_CHILD_POLICY.max_children_per_parent == 12
    assert STAGED_CHILD_POLICY.max_children_per_parent == 12

    story, journal, session, turn_a, attempt_a = _setup_store(tmp_path, "alpha")
    journal.ensure_root_budget(turn_a["id"], limit=1000.0)

    child_ids = [
        _register_child(journal, turn_a, attempt_a, child_run_id=f"c-{i}", root_task_id=turn_a["id"], budget_reserved=4.0)["child_run_id"]
        for i in range(7)
    ]
    _suspend_turn_waiting_child(journal, turn_a, attempt_a, child_run_id=child_ids[0], call_id="call-c-0")

    # Claim 6 siblings concurrently under MAX_ACTIVE_RUNS_GLOBAL == 1!
    claimed = [
        journal.claim_child_attempt(cid, worker_id=f"w-{idx}", lease_seconds=60.0)
        for idx, cid in enumerate(child_ids[:6])
    ]
    assert all(item is not None for item in claimed), f"expected 6 concurrent siblings, got {sum(1 for x in claimed if x)}"

    # The 7th sibling is blocked by DEFAULT_CHILD_CONCURRENCY == 6.
    seventh = journal.claim_child_attempt(child_ids[6], worker_id="w-6", lease_seconds=60.0)
    assert seventh is None

    # A different root_task_id in another turn/project is strictly blocked while root A is active.
    turn_b = journal.create_turn(session["id"], prompt="另一个回合", request_id="req-turn-b")
    attempt_b = journal.get_attempt(str(turn_b["current_attempt_id"]))
    assert attempt_b is not None
    assert journal.claim_attempt(str(turn_b["current_attempt_id"]), worker_id="w-b", lease_seconds=60.0) is None
    _register_child(journal, turn_b, attempt_b, child_run_id="c-other-root", root_task_id=turn_b["id"], budget_reserved=4.0)
    assert journal.claim_child_attempt("c-other-root", worker_id="w-other", lease_seconds=60.0) is None


# ---------------------------------------------------------------------------
# Fix 2: child_wait has no 30-min expiry + parent expiry cascades cancel
# ---------------------------------------------------------------------------


def test_child_wait_never_expires_and_parent_expiry_cascades_cancel(tmp_path: Path) -> None:
    _story, journal, session, turn, attempt = _setup_store(tmp_path, "expire")
    child = _register_child(journal, turn, attempt, child_run_id="cw-1", root_task_id=turn["id"], budget_reserved=4.0)
    persisted = _suspend_turn_waiting_child(
        journal, turn, attempt, child_run_id=child["child_run_id"], call_id="call-cw-1", expires_in_seconds=1.0
    )
    assert persisted["pending_interaction"]["expires_at"] is None
    interaction = journal.find_child_wait_interaction(turn["id"], call_id="call-cw-1")
    assert interaction is not None
    assert interaction["expires_at"] is None

    # Simulate a legacy child_wait row with a past expires_at: expire_due_interactions MUST skip it.
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="microseconds")
    with journal._connect() as conn:  # noqa: SLF001
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE agent_v2_interactions SET expires_at = ? WHERE id = ?",
            (past, interaction["id"]),
        )
    assert journal.expire_due_interactions() == []
    assert journal.get_turn(turn["id"])["status"] == "waiting_user"
    assert journal.get_child_run("cw-1")["status"] == "planned"

    # Mixed/approval expiry on another turn MUST cascade-cancel active child runs of that turn.
    session_2 = journal.create_session(authorization_mode="auto")
    turn_2 = journal.create_turn(session_2["id"], prompt="混合挂起", request_id="req-mix")
    claimed_2_attempt = journal.claim_attempt(str(turn_2["current_attempt_id"]), worker_id="w-2", lease_seconds=120.0)
    assert claimed_2_attempt is not None
    child_2 = _register_child(journal, turn_2, claimed_2_attempt, child_run_id="cw-2", root_task_id=turn_2["id"], budget_reserved=4.0)
    journal.persist_deferred_interaction(
        turn_id=turn_2["id"],
        attempt_id=str(claimed_2_attempt["id"]),
        pending={
            "kind": "approval",
            "batch_id": "batch-mix",
            "version": 1,
            "items": [
                {
                    "kind": "approval",
                    "tool_name": "write_chapter",
                    "tool_call_id": "call-approve-1",
                    "args": {"chapter_id": "ch1"},
                }
            ],
        },
        result_history=[],
        expires_in_seconds=1.0,
        worker_id="w-2",
        lease_token=str(claimed_2_attempt["lease_token"]),
    )
    with journal._connect() as conn:  # noqa: SLF001
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE agent_v2_interactions SET expires_at = ? WHERE turn_id = ? AND kind = 'approval'",
            (past, turn_2["id"]),
        )
    expired = journal.expire_due_interactions()
    assert len(expired) == 1
    assert expired[0]["turn"]["id"] == turn_2["id"]
    after_child = journal.get_child_run(child_2["child_run_id"])
    assert after_child["status"] == "cancelled"
    assert after_child["error_code"] == "parent_cancelled"


# ---------------------------------------------------------------------------
# Fix 3: Budget defaults + retain budget_reserved when charged > 0
# ---------------------------------------------------------------------------


def test_budget_policy_v5_defaults_and_used_budget_reserved_retained(tmp_path: Path) -> None:
    assert DEFAULT_ROOT_REQUEST_LIMIT == 1000.0
    assert DEFAULT_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value] == 64.0
    assert STAGED_CHILD_POLICY.budget_units[BudgetUnit.MODEL_REQUESTS.value] == 64.0
    assert DEFAULT_CHILD_POLICY.max_children_per_parent == 12
    assert STAGED_CHILD_POLICY.max_children_per_parent == 12
    assert ChildRequest(instruction="查").budget_amount == 48.0
    assert CHILD_POLICY_VERSION == "child-policy-v5"
    assert DelegateReadonlyAnalysisArgs(instruction="查").budget == 48.0
    assert DelegateReadonlyAnalysisArgs(instruction="查", budget=64.0).budget == 64.0
    assert _as_request({"instruction": "查"}).budget_amount == 48.0
    assert _as_request({"instruction": "查", "budget": 0}).budget_amount == 0.0

    _story, journal, _session, turn, attempt = _setup_store(tmp_path, "budget")
    _suspend_row = _register_child(
        journal, turn, attempt, child_run_id="b-used", root_task_id=turn["id"], budget_reserved=16.0
    )
    _suspend_turn_waiting_child(journal, turn, attempt, child_run_id="b-used", call_id="call-b-used")
    claimed = journal.claim_child_attempt("b-used", worker_id="w-1", lease_seconds=60.0)
    assert claimed is not None
    journal.charge_child_request("b-used", attempt_id=claimed["attempt"]["attempt_id"])
    done = journal.complete_child_attempt(
        claimed["attempt"]["attempt_id"],
        worker_id="w-1",
        lease_token=claimed["attempt"]["lease_token"],
        status="failed",
        usage={"model_requests": 1.0},
        error_code="child_partial_budget_exhausted",
        result={"findings": "部分结论", "sources": []},
    )
    assert done["budget_used"] == 1.0
    assert done["budget_reserved"] == 16.0, "已实际消耗的失败/部分完成行不应把 budget_reserved 清零"
    assert journal.reserved_child_budget(turn["id"]) == 0.0, "终态行不应计入活跃 reserved_child_budget"

    # 未消耗任何请求的取消行仍然释放 budget_reserved=0.0
    _register_child(journal, turn, attempt, child_run_id="b-unused", root_task_id=turn["id"], budget_reserved=16.0)
    claimed_unused = journal.claim_child_attempt("b-unused", worker_id="w-2", lease_seconds=60.0)
    assert claimed_unused is not None
    unused_done = journal.complete_child_attempt(
        claimed_unused["attempt"]["attempt_id"],
        worker_id="w-2",
        lease_token=claimed_unused["attempt"]["lease_token"],
        status="failed",
        usage={"model_requests": 0.0},
        error_code="child-deadline-exceeded",
        result={"findings": "", "sources": []},
    )
    assert unused_done["budget_reserved"] == 0.0

    # 终态但保留了 budget_reserved=16 的 b-used 不应影响新孩子的 parent_budget 准入计算。
    third = _register_child(
        journal, turn, attempt, child_run_id="b-third", root_task_id=turn["id"],
        budget_reserved=16.0, parent_budget=20.0,
    )
    assert third["child_run_id"] == "b-third"


# ---------------------------------------------------------------------------
# Fix 4: Automatic lease renewal during child execution
# ---------------------------------------------------------------------------


def test_child_runner_renews_attempt_lease_during_execution(tmp_path: Path) -> None:
    story, journal, session, turn, attempt = _setup_store(tmp_path, "renew")
    entity = story.create_entity(kind="character", name="甲", summary="说明")
    renew_calls: list[dict[str, Any]] = []
    real_renew = journal.renew_child_attempt

    def tracking_renew(attempt_id: str, *, worker_id: str, lease_token: str, lease_seconds: float = 120.0, now: str | None = None):
        renew_calls.append({"attempt_id": attempt_id, "worker_id": worker_id})
        return real_renew(attempt_id, worker_id=worker_id, lease_token=lease_token, lease_seconds=lease_seconds, now=now)

    journal.renew_child_attempt = tracking_renew  # type: ignore[method-assign]

    inner_stream = core_script(call_tools=["get_story_rules"], output_text=f"已完成核查 {entity['id']}。")

    async def slow_stream(model, context, options=None):
        await asyncio.sleep(0.12)
        return await inner_stream(model, context, options)

    context = AgentToolContext(
        project_id=story.project_id,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story,
        agent_store=journal,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path,
        operation_journal=journal,
        deployable_tool_names=frozenset({"get_story_rules"}),
        available_tool_names=frozenset({"get_story_rules"}),
        context_snapshot={"scope": "author"},
    )
    from backend.agent_child_scope import build_scope_fact

    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=tmp_path / "notes",
        stream_fn=slow_stream,
        model=None,
        parent_context=context,
        scope_refs=(entity["id"],),
        parent_remaining_budget=48.0,
        visible_tool_names=("get_story_rules", "artifact.read"),
        child_run_id_factory=lambda: "child-renew",
        material_reader=lambda ref: story.get_entity(str(ref)),
        call_id="renew-call-1",
        model_action_id="renew-action-1",
        scope_fact=build_scope_fact({"scope": "author"}),
    )
    runner.lease_renew_interval_seconds = 0.03  # type: ignore[attr-defined]
    started = asyncio.run(runner.start({"instruction": "检查规则", "budget": 4.0}))
    assert started["status"] == "waiting", started
    _suspend_turn_waiting_child(journal, turn, attempt, child_run_id=started["child_run_id"], call_id="renew-call-1")
    result = asyncio.run(runner.execute(started["child_run_id"]))
    assert result["status"] in {"succeeded", "failed"}
    assert len(renew_calls) >= 2, f"expected heartbeat + turn_hook renewals, got {renew_calls}"


# ---------------------------------------------------------------------------
# Fix 5: _offloaded_tool_result handles JSON double-escaping + 48k list tools
# ---------------------------------------------------------------------------


def test_offloaded_tool_result_survives_json_double_escaping_and_list_tools_are_48k(tmp_path: Path) -> None:
    registry = build_story_tool_registry()
    defs = {d.name: d for d in registry.definitions()}
    for name in (
        "list_story_chapters",
        "list_story_entities",
        "list_story_facts",
        "list_story_relationships",
        "list_story_threads",
    ):
        assert defs[name].max_result_chars == 48_000, f"{name} limit was {defs[name].max_result_chars}"

    story, journal, session, turn, attempt = _setup_store(tmp_path, "offload")
    ctx = AgentToolContext(
        project_id=story.project_id,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story,
        agent_store=journal,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path,
        operation_journal=journal,
    )
    # Build a quote-heavy JSON payload right over 20,000 chars AND another over 48,000 chars.
    fake_def_20k = SimpleNamespace(name="list_story_chapters", max_result_chars=20_000)
    heavy_20k = {
        "chapters": [
            {"id": f"ch_{i}", "title": f'第{i}章 "转义" \\引号\\ 换行\n内容', "summary": '"A" "B" "C" "D"' * 4}
            for i in range(180)
        ]
    }
    raw_20k = json.dumps(heavy_20k, ensure_ascii=False, separators=(",", ":"))
    assert len(raw_20k) > 20_000
    offloaded_20k = _offloaded_tool_result(heavy_20k, tool_context=ctx, definition=fake_def_20k, tool_call_id="call-20k")  # type: ignore[arg-type]
    assert offloaded_20k is not None, "20K quote-heavy JSON should offload instead of falling back to payload_too_large"
    assert offloaded_20k["details"]["bounded_output"]["artifact_id"]
    assert serialized_size_bytes(offloaded_20k) <= 20_000

    heavy_48k = {"chapters": heavy_20k["chapters"] * 3}
    offloaded_48k = _offloaded_tool_result(
        heavy_48k, tool_context=ctx, definition=defs["list_story_chapters"], tool_call_id="call-48k"
    )
    assert offloaded_48k is not None
    assert offloaded_48k["details"]["bounded_output"]["artifact_id"]
    assert serialized_size_bytes(offloaded_48k) <= 48_000


# ---------------------------------------------------------------------------
# Fix 6: append_child_transcript_entries returns complete & incomplete_reason
# ---------------------------------------------------------------------------


def test_append_child_transcript_entries_returns_complete_and_incomplete_reason(tmp_path: Path) -> None:
    _story, journal, _session, turn, attempt = _setup_store(tmp_path, "archive")
    _register_child(journal, turn, attempt, child_run_id="arch-1", root_task_id=turn["id"], budget_reserved=4.0)
    _suspend_turn_waiting_child(journal, turn, attempt, child_run_id="arch-1", call_id="call-arch-1")
    claimed = journal.claim_child_attempt("arch-1", worker_id="w-arch", lease_seconds=60.0)
    assert claimed is not None
    att = claimed["attempt"]
    mid = journal.append_child_transcript_entries(
        "arch-1",
        attempt_id=att["attempt_id"],
        worker_id="w-arch",
        lease_token=att["lease_token"],
        entries=[{"entry_id": "entry-1", "message": {"role": "assistant", "content": [{"type": "text", "text": "hello"}]}}],
    )
    assert mid["complete"] is False
    assert mid["incomplete_reason"] == ""
    done = journal.append_child_transcript_entries(
        "arch-1",
        attempt_id=att["attempt_id"],
        worker_id="w-arch",
        lease_token=att["lease_token"],
        entries=[],
        complete=True,
    )
    assert done["complete"] is True
    assert done["incomplete_reason"] == ""


# ---------------------------------------------------------------------------
# Fix 7: Strip leftover empty ```json ``` code fences from completion findings
# ---------------------------------------------------------------------------


def test_completion_facts_strips_empty_json_code_fence(tmp_path: Path) -> None:
    story, journal, session, turn, attempt = _setup_store(tmp_path, "fence")
    entity = story.create_entity(kind="character", name="乙", summary="说明")
    ctx = AgentToolContext(
        project_id=story.project_id,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=str(attempt["run_id"]),
        attempt_id=str(attempt["id"]),
        store=story,
        agent_store=journal,
        notes_root=tmp_path / "notes",
        workspace_root=tmp_path,
        operation_journal=journal,
    )
    runner = ReadonlyChildRunner(
        registry=build_story_tool_registry(),
        journal=journal,
        story_store=story,
        notes_root=tmp_path / "notes",
        stream_fn=None,
        model=None,
        parent_context=ctx,
        scope_refs=(entity["id"],),
        parent_remaining_budget=48.0,
        visible_tool_names=(),
        child_run_id_factory=lambda: "child-fence",
    )
    raw = '核查完毕。\n\n```json\n{"completion": "complete"}\n```\n\n'
    outcome = SimpleNamespace(status="completed", output=raw)
    facts = runner._completion_facts(  # noqa: SLF001
        outcome=outcome,
        history=[],
        used=1.0,
        granted=4.0,
        finalization=SimpleNamespace(final_request_used=False, violations=(), withheld_tools=()),
        archive_head={"complete": True},
    )
    assert "```" not in facts["findings"], repr(facts["findings"])
    assert facts["findings"] == "核查完毕。"


# ---------------------------------------------------------------------------
# Fix 8: child_wait emits child_wait_registered, NOT user_question_required
# ---------------------------------------------------------------------------


def test_event_projector_emits_child_wait_registered_instead_of_user_question_required() -> None:
    projector = EventProjector()
    events = projector.project(
        ToolExecutionEnd(
            tool_call_id="call-delegate-1",
            tool_name="delegate_readonly_analysis",
            result={
                "content": [TextContent(text="子代理任务已经登记，等它回来之后继续。")],
                "details": {
                    "kind": "deferred",
                    SUSPEND_KEY: {
                        "kind": "child_wait",
                        "child_run_id": "child-123",
                        "args": {"instruction": "检查设定"},
                    },
                },
            },
            is_error=False,
        )
    )
    assert [ev.type for ev in events] == ["child_wait_registered"]
    assert events[0].status == "waiting_user"
    assert events[0].payload["calls"][0]["tool_call_id"] == "call-delegate-1"


# ---------------------------------------------------------------------------
# Fix 10: Historical expired child_wait interaction must NOT poison driver
# ---------------------------------------------------------------------------


def test_expired_historical_child_wait_does_not_poison_new_child_driver(tmp_path: Path) -> None:
    """A historical child whose parent interaction expired must never crash or block new child runs."""
    story, journal, session, turn1, attempt1 = _setup_store(tmp_path, "expired_poison")
    # 1. Historical terminal child whose parent interaction is already 'expired'.
    _register_child(
        journal,
        child_run_id="child-old-expired",
        turn=turn1,
        attempt=attempt1,
        root_task_id=turn1["id"],
        call_id="call-old-1",
    )
    _suspend_turn_waiting_child(
        journal, turn1, attempt1, child_run_id="child-old-expired", call_id="call-old-1"
    )
    with journal._connect() as conn:  # noqa: SLF001
        conn.execute(
            "UPDATE agent_v2_interactions SET status = 'expired', resolved_at = '2026-01-01T00:00:00+00:00' "
            "WHERE project_id = ? AND turn_id = ?",
            (story.project_id, turn1["id"]),
        )
        conn.execute(
            "UPDATE agent_v2_turns SET status = 'expired' WHERE project_id = ? AND id = ?",
            (story.project_id, turn1["id"]),
        )
        conn.execute(
            "UPDATE agent_v2_attempts SET status = 'expired' WHERE project_id = ? AND turn_id = ?",
            (story.project_id, turn1["id"]),
        )
        conn.execute(
            "UPDATE agent_v2_child_runs SET status = 'failed', error_code = 'child_partial_budget_exhausted' "
            "WHERE project_id = ? AND child_run_id = 'child-old-expired'",
            (story.project_id,),
        )

    # list_unsettled_terminal_child_runs must ignore expired/non-pending interactions!
    assert journal.list_unsettled_terminal_child_runs() == []

    # 2. Brand-new turn with a planned child must still be claimed & executed cleanly.
    turn2 = journal.create_turn(
        session_id=session["id"],
        request_id="req-new-2",
        prompt="新回合委派子代理",
        context={"scope": "author"},
        provider="openai",
        model="fake-model",
    )
    attempt2 = journal.get_attempt(turn2["current_attempt_id"])
    assert attempt2 is not None
    journal.claim_attempt(attempt2["id"], worker_id="w-parent", lease_seconds=120.0)
    attempt2 = journal.get_attempt(attempt2["id"])
    assert attempt2 is not None
    _register_child(
        journal,
        child_run_id="child-new-1",
        turn=turn2,
        attempt=attempt2,
        root_task_id=turn2["id"],
        call_id="call-new-1",
    )
    _suspend_turn_waiting_child(
        journal, turn2, attempt2, child_run_id="child-new-1", call_id="call-new-1"
    )

    from backend.agent_service import AgentService

    service = AgentService(
        store_provider=lambda _pid: story,
        notes_root_provider=lambda _pid: tmp_path / "notes",
        workspace_root_provider=lambda _pid: tmp_path,
        registry_factory=build_story_tool_registry,
        stream_fn_factory=lambda *a, **kw: core_script(output_text="新子代理顺利完成。"),
    )
    reports = asyncio.run(service.run_pending_child_runs(story.project_id))
    assert any(r.get("child_run_id") == "child-new-1" for r in reports), reports
    refreshed = journal.get_child_run("child-new-1")
    assert refreshed is not None and refreshed["status"] in {"succeeded", "failed"}
