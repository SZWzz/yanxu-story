"""The plot host reuses real child admission, execution, and durable results."""

import asyncio
import json

import pytest

from backend import agent_plot_reviewer as reviewer
from backend.agent_service import AgentService
from backend.story_state import StoryStateStore
from core_script import core_script
from subagent_readback_fixtures import declared_tool_names


@pytest.fixture
def setup(tmp_path, monkeypatch):
    story = StoryStateStore(tmp_path, project_id="alpha")
    script = core_script(output_text='{"issues":[]}')
    host = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: script)
    store = host._store("alpha")
    sid = store.create_session(authorization_mode="full", context={"scope": "author"})["id"]
    turn = store.create_turn(sid, request_id="plot", prompt="父对话私有内容", context={"scope": "author"})
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="planner")
    store.finalize_success(
        attempt_id=attempt["id"],
        worker_id="planner",
        lease_token=attempt["lease_token"],
        assistant_text="可以审图。",
        result_history=[],
    )
    monkeypatch.setattr(reviewer, "_active", lambda *_: True)
    args = (host, "alpha", sid, turn["id"])
    yield args, store, script
    asyncio.run(host.shutdown())


def test_one_version_bound_review_uses_the_real_child_driver_and_never_wakes_the_parent(setup):
    args, store, script = setup
    host, pid, sid, tid = args
    prompt = "这是唯一的图证据：第 2 场渡船失火。"

    async def run():
        result = await reviewer.run_reviewer(*args, "v1", "logic", prompt)
        assert result["status"] == "completed", (result, store.list_child_runs(tid))
        assert result["text"] == '{"issues":[]}'
        assert await reviewer.run_reviewer(*args, "v1", "logic", prompt) == result
        assert (await reviewer.run_reviewer(*args, "v1", "logic", "替换版本"))["status"] != "completed"
        return result["child_run_id"]

    cid = asyncio.run(run())
    assert len(script.calls) == 1
    assert prompt in str(script.calls[0].messages)
    assert "父对话私有内容" not in str(script.calls[0].messages)
    (child,) = store.list_session_child_runs(sid)
    assert child["child_run_id"] == cid
    assert child["status"] == "succeeded" and child["budget_used"] == 1
    assert child["profile"] == "readonly-analysis"
    assert child["result"]["checked"][0]["version"] != "unknown"
    assert child["options"].get("execution_mode", "sync") != "background"
    assert prompt not in child["instruction"]
    assert child["tools"] and all(host.registry_factory().get(tool).access == "read" for tool in child["tools"])
    assert not any(tool.startswith(("delegate_", "run_", "read_file")) for tool in child["tools"])
    assert len(store.list_turns(sid)) == 1 and store.get_turn(tid)["status"] == "succeeded"
    assert len(store.list_attempts(tid)) == 1
    assert host.timeline(pid, sid)["turns"][0]["child_runs"][0]["status"] == "succeeded"
    assert not store.get_session(sid)["team_collaboration_enabled"]


def test_no_parent_id_uses_only_a_real_completed_turn_and_restores_long_output(setup):
    args, store, script = setup
    host, pid, sid, tid = args
    script.output_text = json.dumps({"issues": ["长" * 32_010]}, ensure_ascii=False)
    result = asyncio.run(reviewer.run_reviewer(host, pid, sid, "", "v2", "continuity", "只审这个版本"))
    assert result["status"] == "completed" and result["text"] == script.output_text
    assert store.list_child_runs(tid)[0]["result"]["result_ref"]


def test_author_can_clarify_a_closed_review_without_reopening_the_audit(setup, monkeypatch):
    args, store, script = setup
    host, pid, sid, tid = args
    private_prompt = "只交给审查流程的剧情图快照"

    async def run():
        review = await reviewer.run_reviewer(*args, "closed", "logic", private_prompt)
        assert review["status"] == "completed"
        monkeypatch.setattr(reviewer, "_active", lambda *_: False)
        script.output_text = "上一次审查没有报告问题。"
        response = await host.send_child_message(
            *args[1:], review["child_run_id"], request_id="post-review", message="当时查到了哪些问题？"
        )
        await host._await_child_drivers()
        child = store.get_child_run(response["child"]["child_run_id"])
        assert child["status"] == "succeeded" and child["result"]["findings"] == script.output_text
        assert len(script.calls) == 2
        dispatched = str(script.calls[1].messages)
        assert review["text"] in dispatched and private_prompt not in dispatched

    asyncio.run(run())
    assert len(store.list_turns(sid)) == 1 and store.get_turn(tid)["status"] == "succeeded"
    assert not store.get_session(sid)["team_collaboration_enabled"]


@pytest.mark.parametrize("case", ["license", "stale", "budget", "cross_session", "missing_turn", "pov", "reader"])
def test_no_child_is_dispatched_when_scope_or_permission_is_missing(setup, case, monkeypatch):
    args, store, script = setup
    host, pid, sid, tid = args
    if case == "license":
        monkeypatch.setattr("backend.licensing_gate.capability_denied", lambda *_: True)
    elif case == "stale":
        monkeypatch.setattr(reviewer, "_active", lambda *_: False)
    elif case == "budget":
        host.agent_root_request_limit = 1
    elif case == "cross_session":
        sid = store.create_session()["id"]
    elif case == "missing_turn":
        sid = store.create_session()["id"]
        tid = ""
    else:
        store.update_turn(tid, context={"scope": case})
    result = asyncio.run(reviewer.run_reviewer(host, pid, sid, tid, "v3", "pacing", "不应发送"))
    assert result["status"] in {"unavailable", "canceled"}
    assert not script.calls and not store.list_child_runs(tid)


def test_cancel_only_its_own_audit_and_prevent_generic_driver_recovery(setup, monkeypatch):
    args, store, script = setup
    host, pid, sid, tid = args
    monkeypatch.setattr(type(store), "claim_child_attempt", lambda *_a, **_kw: None)

    async def run():
        first, second = [
            asyncio.create_task(reviewer.run_reviewer(*args, key, "logic", "仅限本轮材料")) for key in ("v4", "v5")
        ]
        while len(store.list_child_runs(tid)) < 2:
            await asyncio.sleep(0.01)
        assert not store.list_claimable_child_runs(orphan_grace_seconds=0)
        assert not await host.run_pending_child_runs(pid)
        other = store.create_session()["id"]
        await reviewer.cancel_reviewers(host, pid, other, tid, "v4")
        assert all(c["status"] == "planned" for c in store.list_child_runs(tid))
        await reviewer.cancel_reviewers(*args, "v4")
        assert (await first)["status"] == "canceled"
        assert not second.done()
        await reviewer.cancel_reviewers(host, pid, sid, "", "v5")
        assert (await second)["status"] == "canceled"

    asyncio.run(asyncio.wait_for(run(), 5))
    assert {row["status"] for row in store.list_child_runs(tid)} == {"cancelled"}
    assert not script.calls


def test_provider_failure_does_not_become_an_empty_success(setup):
    args, store, script = setup
    script.error = "model unavailable"
    result = asyncio.run(reviewer.run_reviewer(*args, "v6", "logic", "图快照"))
    assert result["status"] in {"failed", "unavailable"}
    assert not result["text"]
    assert store.get_child_run(result["child_run_id"])["status"] == "failed"


def test_provider_setup_failure_ends_the_claim_and_releases_unused_budget(setup, monkeypatch):
    args, store, script = setup
    host, _, _, tid = args

    def missing(**_kw):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(host, "stream_fn_factory", missing)
    outcome = asyncio.run(reviewer.run_reviewer(*args, "v7", "logic", "图快照"))
    assert outcome["status"] == "unavailable"
    (child,) = store.list_child_runs(tid)
    assert child["status"] == "failed" and not child["budget_used"] and not script.calls
    assert store.read_budget_reservation(f"grant:{tid}:{child['spawn_identity']}")["state"] != "reserved"


def test_invalidated_snapshot_blocks_the_first_model_request_even_after_a_successful_claim(setup, monkeypatch):
    args, store, script = setup
    host, _, _, tid = args
    original = host.stream_fn_factory

    def revoke(**params):
        monkeypatch.setattr(reviewer, "_active", lambda *_: False)
        return original(**params)

    monkeypatch.setattr(host, "stream_fn_factory", revoke)
    outcome = asyncio.run(reviewer.run_reviewer(*args, "v8", "logic", "图快照"))
    assert outcome["status"] == "canceled"
    assert not script.calls and not store.list_child_runs(tid)[0]["budget_used"]


def test_two_simultaneous_deliveries_charge_one_child_and_do_not_wake_the_parent(setup):
    args, store, script = setup

    async def run():
        return await asyncio.gather(*(reviewer.run_reviewer(*args, "v9", "logic", "图快照") for _ in range(2)))

    a, b = asyncio.run(run())
    assert a == b and a["status"] == "completed"
    assert len(script.calls) == 1
    assert len(store.list_child_runs(args[3])) == 1


def test_pushes_terminal_progress_even_when_planning_already_finished(setup, monkeypatch):
    args, store, script = setup
    frames = []
    monkeypatch.setattr(args[0], "_publish", lambda _pid, _sid, event: frames.append(event))
    result = asyncio.run(reviewer.run_reviewer(*args, "v10", "logic", "取证用的剧情内容"))
    assert result["status"] == "completed"
    progress = [frame["payload"] for frame in frames if frame["type"] == "child_progress"]
    assert progress[0]["status"] == "running"
    assert progress[-1]["status"] == "succeeded" and progress[-1]["charged"] == 1
    assert "取证用的剧情内容" not in str(progress)


def test_cancel_during_model_request_fences_late_output_and_replays_cancellation(setup):
    args, store, script = setup
    script.waits_for_stop = True

    async def run():
        task = asyncio.create_task(reviewer.run_reviewer(*args, "v11", "logic", "审查中"))
        while not script.calls:
            await asyncio.sleep(0.01)
        await reviewer.cancel_reviewers(*args, "v11")
        assert (await task)["status"] == "canceled"
        assert (await reviewer.run_reviewer(*args, "v11", "logic", "审查中"))["status"] == "canceled"

    asyncio.run(asyncio.wait_for(run(), timeout=10))
    assert len(script.calls) == 1
    (child,) = store.list_child_runs(args[-1])
    assert child["status"] == "cancelled"


def test_failure_after_charging_retains_unknown_and_prevents_replay(setup, monkeypatch):
    args, store, script = setup
    host, pid, _, tid = args

    async def crash(_project_id, journal, row, **kw):
        journal.charge_child_request(row["child_run_id"], attempt_id=kw["attempt"]["attempt_id"])
        raise RuntimeError("lost result")

    monkeypatch.setattr(host, "_run_one_child_run", crash)

    async def run():
        for _ in range(2):
            result = await reviewer.run_reviewer(*args, "v12", "logic", "未知结果")
            assert result["status"] == "outcome_unknown" and not result["text"]
        assert not await host.run_pending_child_runs(pid)

    asyncio.run(run())
    (child,) = store.list_child_runs(tid)
    assert child["attempt_count"] == 1 and child["budget_used"] == 1
    assert child["status"] == "outcome_unknown"


def test_author_disabled_deadline_is_not_replaced_by_a_hidden_time_limit(setup):
    args, store, _ = setup
    host = args[0]
    host.child_deadline_seconds = host.agent_run_deadline_seconds = None
    result = asyncio.run(reviewer.run_reviewer(*args, "v13", "logic", "复审"))
    assert result["status"] == "completed"
    assert store.get_child_run(result["child_run_id"])["deadline_at"] == ""


def test_no_execution_slot_respects_child_deadline_and_does_not_requeue(setup, monkeypatch):
    args, store, script = setup
    args[0].child_deadline_seconds = 0.2
    monkeypatch.setattr(type(store), "claim_child_attempt", lambda *_a, **_kw: None)
    result = asyncio.run(asyncio.wait_for(reviewer.run_reviewer(*args, "v14", "logic", "限时复审"), 5))
    assert result["status"] == "timed_out"
    assert store.get_child_run(result["child_run_id"])["status"] == "cancelled"
    assert not script.calls and not store.list_pending_child_runs()


def test_reviewer_settlement_preserves_the_parent_dispatch_limit(setup):
    """A recheck may issue its grants immediately after the previous children settle."""
    from backend.agent_runtime.typed_budget import root_budget_owner

    args, _, _ = setup
    host, pid, sid, tid = args
    host.agent_root_dispatch_limit = 23

    async def run():
        ledger = await host._budget_ledger(pid)
        await ledger.ensure_root(
            root_task_id=tid,
            session_id=sid,
            limit=host.agent_root_request_limit,
            dispatch_limit=host.agent_root_dispatch_limit,
        )
        owner = root_budget_owner(pid, tid)
        before = await ledger._port.read_budget_policy(owner)
        result = await reviewer.run_reviewer(*args, "v1", "logic", "检查前章与本章衔接。")
        assert result["status"] == "completed"
        after = await ledger._port.read_budget_policy(owner)
        assert after.limits == before.limits and after.digest == before.digest

    asyncio.run(run())


def test_reuse_only_published_review_from_the_same_role_prompt_parent_and_scope(setup, monkeypatch):
    args, store, script = setup
    host, pid, sid, tid = args

    async def run():
        original = await reviewer.run_reviewer(*args, "prior", "logic", "已审版本")
        assert original["status"] == "completed"
        monkeypatch.setattr(reviewer, "_active", lambda *_: False)  # A retry has its own active review ID.
        assert await reviewer.reusable_review(*args, "prior", "logic", "已审版本") == original
        assert not await reviewer.reusable_review(*args, "prior", "pacing", "已审版本")
        assert not await reviewer.reusable_review(*args, "prior", "logic", "新资料")
        assert not await reviewer.reusable_review(host, pid, sid, "other", "prior", "logic", "已审版本")
        assert not await reviewer.reusable_review(host, pid, "other", tid, "prior", "logic", "已审版本")
        assert not await reviewer.reusable_review(*args, "other", "logic", "已审版本")
        source = store.get_child_run(original["child_run_id"])
        monkeypatch.setattr(store, "get_child_run", lambda _: dict(source, scope_fingerprint="untrusted"))
        assert not await reviewer.reusable_review(*args, "prior", "logic", "已审版本")
        monkeypatch.setattr(store, "get_child_run", lambda _: dict(source, status="outcome_unknown"))
        assert not await reviewer.reusable_review(*args, "prior", "logic", "已审版本")

    asyncio.run(run())
    assert len(script.calls) == 1


@pytest.mark.parametrize("utc_lags_timer", [False, True])
def test_reviewer_deadline_during_analysis_is_durable_and_charges_only_dispatched_calls(setup, monkeypatch, utc_lags_timer):
    args, store, script = setup
    host, pid, sid, tid = args
    host.child_deadline_seconds = 0.45
    if utc_lags_timer:
        # The loop may fire within a clock tick before the wall-clock deadline.
        monkeypatch.setattr("backend.agent_child_runner._deadline_passed", lambda row: False)
    script.waits_for_stop = True
    frames = []
    monkeypatch.setattr(host, "_publish", lambda _pid, _sid, event: frames.append(event))

    async def run():
        first = await reviewer.run_reviewer(*args, "slow", "logic", "只核对本图")
        assert first["status"] == "timed_out"
        assert await reviewer.run_reviewer(*args, "slow", "logic", "只核对本图") == first
        return first["child_run_id"]

    cid = asyncio.run(asyncio.wait_for(run(), 5))
    row = store.get_child_run(cid)
    assert row["status"] == "failed" and row["error_code"] == "child_deadline_exceeded"
    attempt = store.get_child_attempt(row["current_attempt_id"])
    assert attempt["status"] == "failed" and attempt["error_code"] == row["error_code"]
    assert len(script.calls) == row["budget_used"] == 1
    budget = store.get_root_budget(tid)
    assert budget["used"] == 1 and not budget["outstanding_reserved"]
    assert not store.list_pending_child_runs()
    progress = [frame["payload"] for frame in frames if frame["type"] == "child_progress"]
    assert progress[-1]["status"] == "failed" and progress[-1]["charged"] == 1
    assert progress[-1]["error_code"] == "child_deadline_exceeded"
    assert progress[-1]["activity"] == "剧情图审查超时"
    assert (pid, cid) not in host._live_child_progress


def test_reviewer_queue_deadline_replays_timeout_instead_of_author_cancel(setup, monkeypatch):
    args, store, script = setup
    args[0].child_deadline_seconds = 0.2
    monkeypatch.setattr(type(store), "claim_child_attempt", lambda *_a, **_kw: None)

    async def run():
        first = await reviewer.run_reviewer(*args, "busy", "logic", "排队")
        assert await reviewer.run_reviewer(*args, "busy", "logic", "排队") == first
        return first["child_run_id"]

    cid = asyncio.run(asyncio.wait_for(run(), 5))
    assert store.get_child_run(cid)["error_code"] == "child_deadline_exceeded"
    assert not store.get_root_budget(args[-1])["outstanding_reserved"]
    assert not script.calls


def test_only_one_batch_of_extra_reads_then_the_declared_review_json(setup):
    args, store, script = setup
    script.call_tools = ["get_story_rules"]
    result = asyncio.run(reviewer.run_reviewer(*args, "two", "logic", "审查因果"))
    assert result["status"] == "completed" and result["text"] == script.output_text
    assert len(script.calls) == 2
    assert declared_tool_names(script.calls[0]) and not declared_tool_names(script.calls[1])
    assert store.get_child_run(result["child_run_id"])["budget_used"] == 2
    assert 'complete|partial|none' not in str(script.calls[1].messages)


def test_short_window_snapshot_review_does_not_require_unrelated_child_output_schema(setup):
    args, _, script = setup
    args[0].child_deadline_seconds = 10
    result = asyncio.run(reviewer.run_reviewer(*args, "short", "logic", "审查因果"))
    assert result["status"] == "completed" and result["text"] == script.output_text
    assert not declared_tool_names(script.calls[0])


def test_late_provider_output_cannot_complete_an_expired_review(setup, monkeypatch):
    args, store, script = setup
    host = args[0]
    host.child_deadline_seconds = 0.45

    async def ignore_cancellation(*positional, **kwargs):
        try:
            await asyncio.sleep(2)
        except asyncio.CancelledError:
            pass
        return await script(*positional, **kwargs)

    monkeypatch.setattr(host, "stream_fn_factory", lambda **_: ignore_cancellation)
    result = asyncio.run(asyncio.wait_for(reviewer.run_reviewer(*args, "late", "logic", "只读核对"), 5))
    assert result["status"] == "timed_out" and not result["text"]
    child = store.get_child_run(result["child_run_id"])
    assert child["status"] == "failed" and child["error_code"] == "child_deadline_exceeded"
    assert not (child.get("result") or {}).get("findings")


def test_frozen_review_of_an_applied_graph_never_reads_the_replacement_chapter(setup):
    args, store, script = setup
    response = asyncio.run(reviewer.run_reviewer(*args, "frozen", "logic", "写入前的快照", frozen=True))
    assert response["status"] == "completed"
    tools = declared_tool_names(script.calls[0])
    assert not tools
    run = store.get_child_run(response["child_run_id"])
    assert run["budget_requested"] == 1 and run["budget_used"] == 1
    assert "read_chapter" not in run["tools"]
    assert "只核对" in run["instruction"]
    assert "写入前的快照" in str(script.calls[0].messages)
