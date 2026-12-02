"""Independent acceptance regressions; temporary vaults and scripted providers only.

Run from the repository root:
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py

These assert the required behavior and intentionally fail on the reviewed tree.
No production source is patched on disk. RSS contention is injected in memory.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import signal
from pathlib import Path

import pytest

from backend.agent_service import AgentService
from backend.agent_tools import build_story_tool_registry

ROOT = Path(__file__).resolve().parents[3]


def _load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


helpers = _load("acceptance_child_helpers", "tests/agent_runtime/test_child_readonly_runner.py")


def test_author_only_material_never_enters_a_child_model_request(tmp_path):
    async def run():
        story, journal, _, _, context = helpers._setup(tmp_path)
        hidden = story.create_entity(
            kind="generic", name="作者私密资料", summary="CHILD_SCOPE_LEAK_SENTINEL"
        )
        assert story.record_scope(record_type="entity", record_id=hidden["id"])["allowed"] is False
        stream = helpers.core_script(output_text="分析完成")
        service = AgentService(
            lambda _: story,
            lambda _: tmp_path / "notes",
            stream_fn_factory=lambda **_: stream,
            registry_factory=build_story_tool_registry,
        )
        delegator = service._child_delegator_for_run(
            project_id="alpha", session_id=context.session_id, store=journal,
            context=context, registry=build_story_tool_registry(), settings={}, provider="",
        )
        await delegator.start({
            "instruction": "分析这条资料", "material_refs": [hidden["id"]],
            "tools": ["get_material_detail"], "budget": 2,
            "call_id": "scope-probe", "model_action_id": "scope-action",
        })
        await service.run_pending_child_runs("alpha")
        sent = "\n".join(
            str(getattr(message, "content", ""))
            for call in stream.calls for message in call.messages
        )
        assert "CHILD_SCOPE_LEAK_SENTINEL" not in sent, "author-only content reached the child provider"

    asyncio.run(run())


def test_failed_child_remains_failed_when_its_durable_result_is_read_again(tmp_path, monkeypatch):
    async def run():
        _, journal, turn, _, context = helpers._setup(tmp_path)
        runner, _ = helpers._runner(tmp_path, journal, context)

        async def failed(_plan, _request):
            return "failed", 1.0

        monkeypatch.setattr(runner, "_run_child", failed)
        first = await runner.delegate(helpers._request())
        row = journal.list_child_runs(turn["id"])[0]
        assert first["status"] == row["status"] == "failed"
        replay = await runner.execute(row["child_run_id"])
        assert replay["status"] == "failed", replay

    asyncio.run(run())


@pytest.mark.parametrize("limit", ["budget", "children"])
def test_existing_delegation_replays_even_when_new_delegations_hit_the_limit(tmp_path, limit):
    async def run():
        _, journal, turn, _, context = helpers._setup(tmp_path)
        runner, _ = helpers._runner(
            tmp_path, journal, context,
            parent_remaining_budget=2.0 if limit == "budget" else float("inf"),
        )
        requests = [helpers._request(budget=2.0, call_id=f"call-{i}", model_action_id="batch")
                    for i in range(1 if limit == "budget" else 4)]
        first = None
        for request in requests:
            started = await runner.start(request)
            assert started["status"] == "waiting", started
            first = first or started
        replay = await runner.start(requests[0])
        assert len(journal.list_child_runs(turn["id"])) == len(requests)
        assert replay["status"] == "waiting", replay
        assert replay["child_run_id"] == first["child_run_id"]

    asyncio.run(run())


def test_rss_probe_finishes_and_writes_insufficient_after_exhausting_attempts(tmp_path, monkeypatch):
    if not hasattr(signal, "setitimer"):
        pytest.skip("bounded hang detector uses POSIX setitimer")
    module = _load("acceptance_rss_probe", "scripts/p01_rss_controlled.py")
    calls = []

    def invalid(label, _root, _python, run_index):
        calls.append((label, run_index))
        return {"tree": label, "valid": False, "invalid_reason": "injected contention"}

    monkeypatch.setattr(module, "_run_once", invalid)

    class Deadline(Exception):
        pass

    def expire(*_):
        raise Deadline()

    previous = signal.signal(signal.SIGALRM, expire)
    output = tmp_path / "rss-report.json"
    timed_out = False
    try:
        signal.setitimer(signal.ITIMER_REAL, 0.2)
        try:
            module.main([
                "--baseline", str(ROOT), "--candidate", str(ROOT),
                "--max-attempts", "1", "--out", str(output),
            ])
        except Deadline:
            timed_out = True
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
    assert not timed_out, f"attempts exhausted but loop did not terminate: {calls}"
    assert output.is_file()
    assert '"status": "insufficient"' in output.read_text(encoding="utf-8")


def test_committed_turn_timeline_reproduces_the_published_client_p95():
    evidence = ROOT / "docs/implementation/evidence"
    raw = json.loads((evidence / "turn-timeline-2026-10-17.json").read_text(encoding="utf-8"))
    page = (evidence / "p06-adoption-perf-2026-10-17.md").read_text(encoding="utf-8")
    match = re.search(r"\| 客户端整回合 \| [^|]+ \| \*\*([0-9.]+)\*\* \|", page)
    assert match, "published end-to-end summary must be locatable"
    values = sorted(row["client_turn_ms"] for row in raw["turns"])
    # Same order-statistic definition as p06's _quantiles; n=80 is diagnostic only.
    recomputed = values[int(round(0.95 * (len(values) - 1)))]
    published = float(match.group(1))
    assert recomputed == published, {"raw_n": len(values), "recomputed": recomputed, "published": published}
