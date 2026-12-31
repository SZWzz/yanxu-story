"""Only an explicit, boolean approval decision may grant a tool invocation."""

import asyncio
from types import SimpleNamespace

import pytest

from backend.agent_runtime.harness_ports import (
    AgentStoreApprovalStore,
    HostLedgerReader,
    approval_from_interaction,
)
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from yanxu_harness.errors import ContractError
from yanxu_harness.tools.policy import ApprovalStatus


def _row(kind="approval", *, call_id="call", status="resolved", decision=None):
    return {
        "id": f"interaction-{call_id}", "kind": kind, "status": status,
        "tool_call_id": call_id, "tool_name": "echo", "version": 1,
        "args_hash": "sha256:args", "decision": decision,
    }


def _project(row):
    return approval_from_interaction(
        row, namespace="alpha", tool_version="1", policy_version="host-ledger/1"
    )


@pytest.mark.parametrize("row", [
    _row("question", decision={"approved": True}),
    _row("child_wait", decision={"approved": True}),
    _row("question", status="pending"),
    _row(decision={"approved": "false"}),
    _row(decision={"approved": "true"}),
    _row(decision={"approved": 1}),
    _row(decision={"approved": 0}),
    _row(decision={"approved": None}),
    _row(decision={}),
    _row(decision=[["approved", True]]),
])
def test_non_approval_and_malformed_decisions_have_no_approval_binding(row):
    with pytest.raises(ContractError):
        _project(row)


def test_mixed_host_ledger_only_exposes_well_formed_approvals():
    missing_kind = _row(decision={"approved": True})
    missing_kind.pop("kind")
    rows = [
        missing_kind,
        _row("question", status="pending"),
        _row("child_wait", decision={"approved": True}),
        _row(decision={"approved": "false"}),
        _row(decision=None),
        _row(call_id="yes", decision={"approved": True}),
        _row(call_id="no", decision={"approved": False}),
        _row(call_id="open", status="pending"),
    ]
    ledger = SimpleNamespace(
        list_interactions=lambda *args, **kwargs: rows,
        resolve_interaction=lambda **kwargs: pytest.fail("an unrelated interaction was resolved"),
    )
    reader = HostLedgerReader(ledger, namespace="alpha")
    approvals = AgentStoreApprovalStore(ledger, turn_id="turn", namespace="alpha")
    expected = tuple(_project(row) for row in rows[-3:])
    assert reader.approvals("turn") == expected
    assert reader.pending_approvals("turn") == (expected[-1],)
    assert approvals.all() == expected
    assert asyncio.run(approvals.get(expected[0].binding.key())).is_approved()
    key = _project(_row(status="pending")).binding.key()
    assert asyncio.run(approvals.get(key)) is None
    with pytest.raises(ContractError, match="no host interaction"):
        asyncio.run(approvals.decide(key, ApprovalStatus.APPROVED, "author"))


@pytest.mark.parametrize("status", ["approved", "false", True])
def test_decide_requires_an_approval_status_enum(status):
    pending = _row(status="pending")
    ledger = SimpleNamespace(
        list_interactions=lambda *args, **kwargs: [pending],
        resolve_interaction=lambda **kwargs: pytest.fail("an untyped decision reached the ledger"),
    )
    approvals = AgentStoreApprovalStore(ledger, turn_id="turn", namespace="alpha")
    with pytest.raises(ContractError, match="only an author decision"):
        asyncio.run(approvals.decide(_project(pending).binding.key(), status, "author"))


def test_invalid_approval_decisions_never_resolve_or_schedule_a_resume(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="approval", prompt="测试")
    attempt_id = turn["current_attempt_id"]
    assert store.claim_attempt(attempt_id, worker_id="worker")
    store.persist_deferred_interaction(
        turn_id=turn["id"], attempt_id=attempt_id,
        pending={"kind": "approval", "items": [{"tool_call_id": "call", "tool_name": "echo"}]},
        result_history=[],
    )
    args = {"turn_id": turn["id"], "tool_call_id": "call", "version": 1}
    for decision in ({"approved": "false"}, {"approved": 1}, {"approved": 0}, {"approved": None}, {}):
        with pytest.raises(ValueError, match="approved"):
            store.resolve_interaction(**args, decision=decision)
        assert store.get_turn(turn["id"])["status"] == "waiting_user"
        assert store.list_interactions(turn["id"])[0]["status"] == "pending"
    resolved = store.resolve_interaction(**args, decision={"approved": False})
    assert resolved["decision"]["approved"] is False
    assert resolved["resume_attempt"]
