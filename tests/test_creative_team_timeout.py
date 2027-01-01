"""Keep the creative team's persisted child, live progress, and receipt in agreement."""

import asyncio

import pytest

from backend.agent_child_runner import STOP_DEADLINE, STOP_DEADLINE_NEAR
from test_agent_creative_team import service_run


_TEAM = {"mode": "selected", "subagent_types": ["expert_deai"]}
_REPORT = '“她把票藏了起来。”这个停顿可以保留。\n{"completion":"complete","unverified":[]}'


@pytest.mark.parametrize("case", ["queued", "running", "late", "late_early_tick"])
def test_selected_review_deadline_fences_late_answers_and_preserves_actual_usage(tmp_path, monkeypatch, case):
    frames = []
    stores = []

    def setup(host, store, sid):
        stores.append(store)
        host.child_deadline_seconds = 0.25 if case == "queued" else 0.6
        monkeypatch.setattr(host, "_publish", lambda _pid, _sid, event: frames.append(event))
        if case == "queued":
            monkeypatch.setattr(store, "claim_child_attempt", lambda *_args, **_kw: None)
        elif case.startswith("late"):
            if case == "late_early_tick":
                monkeypatch.setattr("backend.agent_child_runner._deadline_passed", lambda row: False)
            factory = host.stream_fn_factory

            def slow_factory(**kwargs):
                script = factory(**kwargs)
                if script.output_text != _REPORT:
                    return script

                async def ignore_cancel(*args, **kw):
                    try:
                        await asyncio.sleep(5)
                    except asyncio.CancelledError:
                        pass
                    return await script(*args, **kw)

                return ignore_cancel

            monkeypatch.setattr(host, "stream_fn_factory", slow_factory)

    turn, rows, scripts = service_run(
        tmp_path, _TEAM, text="只看这段。", setup=setup, chapter=True, quotes=[{"text": "她把票藏了起来。"}],
        child_outputs=[{"waits_for_stop": True} if case == "running" else _REPORT],
    )
    result = turn["context"]["creative_team_result"]
    assert result["status"] == "failed" and result["members"][0]["status"] == "timed_out"
    row, = rows
    assert row["error_code"] == STOP_DEADLINE
    assert row["status"] == ("cancelled" if case == "queued" else "failed")
    assert not (row.get("result") or {}).get("findings")
    assert not scripts[0].calls
    store = stores[0]
    assert store.child_charged_requests(row["child_run_id"]) == (0 if case == "queued" else 1)
    if case != "queued":
        attempt = store.get_child_attempt(row["current_attempt_id"])
        assert attempt["status"] == "failed" and attempt["error_code"] == STOP_DEADLINE
    assert not store.get_root_budget(turn["id"])["outstanding_reserved"]
    progress = [frame["payload"] for frame in frames if frame["type"] == "child_progress"]
    assert progress[-1]["status"] == row["status"]
    assert progress[-1]["error_code"] == STOP_DEADLINE
    assert progress[-1]["activity"] == "协作任务超时"


def test_partial_report_before_deadline_is_incomplete_not_timed_out(tmp_path):
    def setup(host, store, sid):
        host.child_deadline_seconds = 1

    turn, rows, scripts = service_run(
        tmp_path, _TEAM, text="只看这段。", setup=setup, chapter=True, quotes=[{"text": "她把票藏了起来。"}],
        child_outputs=['“她把票藏了起来。”这个停顿可以保留。\n{"completion":"partial","unverified":["下一段"]}'],
    )
    assert rows[0]["error_code"] == STOP_DEADLINE_NEAR
    assert rows[0]["result"]["completion"] == "partial"
    member, = turn["context"]["creative_team_result"]["members"]
    assert member["status"] == "failed" and "提前收尾" in member["error"]
    assert not scripts[0].calls


def test_receipt_read_after_publication_cannot_turn_success_into_timeout(tmp_path, monkeypatch):
    def setup(host, store, sid):
        host.child_deadline_seconds = 0.6
        read = host.read_child_result
        first = True

        async def delayed_read(*args, **kwargs):
            nonlocal first
            if first:
                first = False
                await asyncio.sleep(0.8)
            return await read(*args, **kwargs)

        monkeypatch.setattr(host, "read_child_result", delayed_read)

    turn, rows, scripts = service_run(
        tmp_path, _TEAM, setup=setup, text="只看这段。", chapter=True, quotes=[{"text": "她把票藏了起来。"}],
        child_outputs=[_REPORT],
    )
    assert rows[0]["status"] == "succeeded"
    assert turn["context"]["creative_team_result"]["status"] == "complete"
    assert "这个停顿可以保留。" in str(scripts[0].calls[0])
    assert len(scripts[1].calls) == 1
