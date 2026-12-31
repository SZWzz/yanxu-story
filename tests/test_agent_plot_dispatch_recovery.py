"""Reconcile the durable gap between author confirmation, submission and turn creation."""

import asyncio
import threading

import pytest
from fastapi import HTTPException

from backend.agent_plot_flow import dispatch_plot, recover_dispatches
from backend.agent_store import AgentConflict
from backend.http.routers import plot_graphs
from backend.story_plot_rules import PlotError
from test_plot_dispatch import approve, wait_terminal
from test_plot_dispatch import task as task


class InterruptedBeforeTurn(BaseException):
    """Simulate process death after durable admission, before owned-claim settlement."""


def interrupted(task, monkeypatch):
    host, plots, graph, script, _ = task
    row = approve(plots, graph)

    async def stop(*_):
        raise InterruptedBeforeTurn

    with monkeypatch.context() as patch:
        patch.setattr(host, "_wait_for_submission_predecessors", stop)
        with pytest.raises(InterruptedBeforeTurn):
            asyncio.run(dispatch_plot(host, "alpha", row))
    store = host._store("alpha")
    claim = store.get_submission_private(row["session_id"], f"plot-draft-{row['confirmation_id']}")
    assert claim["status"] == "preparing" and not claim["turn_id"] and not script.calls
    assert claim["request_payload"]["context"]["context_preparation_id"]
    return row, store, claim


def router(task, monkeypatch):
    host, plots, graph, _, _ = task
    monkeypatch.setattr(plot_graphs, "_service", lambda _: plots)
    monkeypatch.setattr(plot_graphs, "get_story_agent_service", lambda: host)
    return plot_graphs.Confirm(
        operation_id="yes", expected_revision=graph["revision"], session_id=graph["session_id"],
        route_id="r1", mode="rewrite",
    )


def test_duplicate_confirmation_during_preparation_preserves_the_original_claim(task, monkeypatch):
    row, store, claim = interrupted(task, monkeypatch)
    body = router(task, monkeypatch)
    monkeypatch.setattr(task[0], "preview_context", lambda *a, **kw: pytest.fail("replaced the original preview"))
    result = asyncio.run(plot_graphs.confirm("alpha", row["id"], row["id"], body))
    assert result["status"] == "confirmed_pending"
    assert store.get_submission_private(row["session_id"], claim["request_id"]) == claim
    assert not store.find_turn_by_request(row["session_id"], claim["request_id"])


@pytest.mark.parametrize("status", ["preparing", "waiting_predecessor", "compacting", "failed", "canceled", "outcome_unknown"])
def test_restart_observes_the_existing_submission_without_preview_or_replay(task, monkeypatch, status):
    host, plots, _, script, _ = task
    row, store, claim = interrupted(task, monkeypatch)
    if status in ("failed", "canceled", "outcome_unknown"):
        store.finish_submission(claim["submission_id"], lease_token=claim["lease_token"], status=status)
    elif status != "preparing":
        store.update_submission_phase(claim["submission_id"], lease_token=claim["lease_token"], status=status)
    calls = []

    def forbid_preview(*_, **kwargs):
        calls.append(kwargs)
        raise AssertionError("recovery must preserve the original preparation")

    monkeypatch.setattr(host, "preview_context", forbid_preview)
    asyncio.run(recover_dispatches(host, "alpha"))
    asyncio.run(recover_dispatches(host, "alpha"))
    assert not calls and not script.calls
    restored = plots.get(row["id"])
    if status in ("failed", "canceled"):
        assert restored["status"] == "review" and not restored.get("confirmation_id")
        new = plots.confirm(
            row["id"], expected_revision=row["revision"], session_id=row["session_id"],
            mode="rewrite", route_id="r1", operation_id="retry-with-new-author-confirmation",
        )
        assert new["confirmation_id"] and new["confirmation_id"] != row["confirmation_id"]
    elif status == "outcome_unknown":
        assert restored["outcome"] == "outcome_unknown" and not restored["confirmation_id"]
    else:
        assert restored["status"] == "confirmed_pending" and restored["confirmation_id"] == row["confirmation_id"]
    assert store.get_submission_private(row["session_id"], claim["request_id"])["status"] == status


def test_failed_preparation_demands_a_new_author_decision(task, monkeypatch):
    host, plots, graph, script, _ = task
    body = router(task, monkeypatch)

    async def fail(*_):
        raise RuntimeError("fixture preparation failed")

    monkeypatch.setattr(host, "_wait_for_submission_predecessors", fail)
    with pytest.raises(HTTPException) as error:
        asyncio.run(plot_graphs.confirm("alpha", graph["id"], graph["id"], body))
    assert error.value.status_code == 409 and error.value.detail["code"] == "plot_dispatch_failed"
    assert plots.get(graph["id"])["status"] == "review" and not script.calls


def test_unknown_confirmation_cannot_replay_even_after_the_error_response_is_lost(task, monkeypatch):
    host, plots, _, script, _ = task
    row, store, claim = interrupted(task, monkeypatch)
    body = router(task, monkeypatch)
    store.finish_submission(claim["submission_id"], lease_token=claim["lease_token"], status="outcome_unknown")
    with pytest.raises(HTTPException) as error:
        asyncio.run(plot_graphs.confirm("alpha", row["id"], row["id"], body))
    assert error.value.status_code == 409 and error.value.detail["code"] == "plot_dispatch_unknown"
    with pytest.raises(PlotError) as replay:
        asyncio.run(plot_graphs.confirm("alpha", row["id"], row["id"], body))
    assert replay.value.status_code == 409
    assert plots.operation(body.operation_id)["confirmation_id"] == row["confirmation_id"]
    assert plots.get(row["id"])["outcome"] == "outcome_unknown"
    assert not script.calls and not host.timeline("alpha", row["session_id"])["turns"]


def test_cancel_during_admission_releases_confirmation_and_propagates_cancellation(task, monkeypatch):
    host, plots, graph, script, _ = task
    row = approve(plots, graph)

    async def cancel(*_):
        raise asyncio.CancelledError()

    monkeypatch.setattr(host, "_wait_for_submission_predecessors", cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(dispatch_plot(host, "alpha", row))
    assert plots.get(row["id"])["status"] == "review"
    assert not script.calls and not host.timeline("alpha", row["session_id"])["turns"]


def test_previously_running_dispatch_with_lost_turn_is_never_replayed(task):
    host, plots, graph, script, _ = task
    row = approve(plots, graph)
    plots.transition(graph["id"], row["confirmation_id"], "drafting", turn_id="lost-turn")
    asyncio.run(recover_dispatches(host, "alpha"))
    assert plots.get(graph["id"])["outcome"] == "outcome_unknown"
    assert not script.calls and not host.timeline("alpha", graph["session_id"])["turns"]


def test_read_observes_late_lease_expiry_but_never_resubmits(task, monkeypatch):
    _, _, _, script, _ = task
    row, store, claim = interrupted(task, monkeypatch)
    router(task, monkeypatch)
    assert plot_graphs.graph("alpha", row["id"])["status"] == "confirmed_pending"
    monkeypatch.setattr(store, "_store_now", lambda: "2999-01-01T00:00:00Z")
    result = plot_graphs.graph("alpha", row["id"])
    assert result["outcome"] == "outcome_unknown" and not result["confirmation_id"]
    assert store.get_submission(row["session_id"], claim["request_id"])["status"] == "outcome_unknown"
    assert not script.calls


def test_same_confirmation_survives_preview_failure_before_admission(task, monkeypatch):
    host, plots, graph, script, _ = task
    body = router(task, monkeypatch)

    def fail(*_, **kwargs):
        raise RuntimeError("preview unavailable")

    async def run():
        with monkeypatch.context() as patch:
            patch.setattr(host, "preview_context", fail)
            with pytest.raises(HTTPException) as error:
                await plot_graphs.confirm("alpha", graph["id"], graph["id"], body)
            assert error.value.status_code == 503 and error.value.detail["code"] == "plot_dispatch_pending"
        pending = plot_graphs.graph("alpha", graph["id"])
        assert pending["status"] == "confirmed_pending" and not script.calls
        result = await plot_graphs.confirm("alpha", graph["id"], graph["id"], body)
        assert result["confirmation_id"] == pending["confirmation_id"]
        await wait_terminal(host, graph)
        assert await plot_graphs.confirm("alpha", graph["id"], graph["id"], body) == plots.get(graph["id"])

    asyncio.run(run())
    assert len(script.calls) == 1


def test_simultaneous_confirmations_dispatch_only_one_turn(task, monkeypatch):
    host, plots, graph, script, _ = task
    body = router(task, monkeypatch)
    original = host.preview_context
    both = threading.Barrier(2, timeout=10)

    def together(*args, **kwargs):
        preview = original(*args, **kwargs)
        both.wait()
        return preview

    async def run():
        with monkeypatch.context() as patch:
            patch.setattr(host, "preview_context", together)
            replies = await asyncio.gather(*(
                plot_graphs.confirm("alpha", graph["id"], graph["id"], body) for _ in range(2)
            ))
        assert replies[0]["confirmation_id"] == replies[1]["confirmation_id"]
        await wait_terminal(host, graph)

    asyncio.run(run())
    assert plots.get(graph["id"])["status"] == "draft_ready"
    assert len(script.calls) == len(host.timeline("alpha", graph["session_id"])["turns"]) == 1


def test_public_start_cannot_claim_a_plot_request_id(task):
    host, plots, graph, script, _ = task
    row = approve(plots, graph)
    request_id = f"plot-draft-{row['confirmation_id']}"
    with pytest.raises(AgentConflict, match="剧情起草请求"):
        asyncio.run(host.start_message_submission(
            "alpha", row["session_id"], request_id=f" {request_id} ", content="试图抢占起草请求"
        ))
    assert not host._store("alpha").get_submission(row["session_id"], request_id)
    assert not script.calls


def test_public_retry_cannot_reopen_an_unknown_plot_request(task, monkeypatch):
    host, _, _, script, _ = task
    row, store, claim = interrupted(task, monkeypatch)
    store.finish_submission(claim["submission_id"], lease_token=claim["lease_token"], status="outcome_unknown")
    original = store.get_submission_private(row["session_id"], claim["request_id"])
    with pytest.raises(AgentConflict, match="剧情起草请求"):
        asyncio.run(host.retry_message_submission("alpha", row["session_id"], claim["request_id"]))
    assert store.get_submission_private(row["session_id"], claim["request_id"]) == original
    assert not script.calls
