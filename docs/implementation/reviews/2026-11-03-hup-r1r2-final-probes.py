"""Independent cancellation and receipt-disappearance checks; temporary stores only."""
from __future__ import annotations

import asyncio

import pytest


@pytest.fixture(autouse=True)
def isolated_configuration(monkeypatch, tmp_path):
    for key, filename in (
        ("STORYIDE_PROVIDER_CONFIG_FILE", "providers.json"),
        ("OPENCODE_AUTH_FILE", "opencode.json"),
        ("STORYIDE_MCP_CONFIG_FILE", "mcp.json"),
        ("STORYIDE_MCP_SECRETS_FILE", "mcp-secrets.json"),
    ):
        monkeypatch.setenv(key, str(tmp_path / filename))
    for key in ("STORYIDE_API_KEY", "STORYIDE_PROVIDER_CONFIG_KEY", "STORYIDE_MCP_CONFIG_KEY"):
        monkeypatch.delenv(key, raising=False)


def test_cancelling_an_admitted_resume_releases_capacity_without_writing(tmp_path, monkeypatch):
    from backend.agent_runtime.runner import CoreHarness
    from test_hup_planstep_approval import _story
    from test_hup_recheck_2026_11_03 import _approved_pending_step, _product_turn_and_run

    story, vault = _story(tmp_path)
    async def scenario():
        journal, service, plans, control, plan_id, resumed = await _approved_pending_step(story, vault)
        async def cancelled(*args, **kwargs):
            raise asyncio.CancelledError()
        monkeypatch.setattr(CoreHarness, "resume", cancelled)
        try:
            with pytest.raises(asyncio.CancelledError):
                await service.run_plan("alpha", plan_id, max_steps=1)
            _, run, turn, attempt = await _product_turn_and_run(journal, control, plan_id)
            assert turn["status"] == "cancelled"
            assert attempt["status"] == "cancelled"
            assert run.state["status"] == "cancelled"
            assert not resumed.entered
            assert not (vault / "notes/plan-step.md").exists()
            other_session = journal.create_session()
            other = journal.create_turn(other_session["id"], request_id="after-cancellation", prompt="next")
            assert journal.claim_attempt(other["current_attempt_id"], worker_id="other-worker") is not None
        finally:
            control.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=60))


def test_a_receipt_disappearing_after_preflight_never_authorizes_a_handler(tmp_path, monkeypatch):
    import backend.agent_runtime.harness_gateway as gateway_module
    from backend.agent_runtime.harness_gateway import HarnessToolPath
    from backend.agent_tools import build_story_tool_registry
    from test_hup_recheck_2026_11_03 import _tool_context, _first_write
    from yanxu_harness.tools.outcomes import ToolRejected

    story, vault, journal, control, ledger, context, turn, _ = _tool_context(tmp_path)
    async def scenario():
        await ledger.ensure_root(root_task_id="receipt-root", session_id=context.session_id, limit=1)
        registry = build_story_tool_registry()
        invoke = registry.invoke_tool_neutral
        entries = []
        async def counted(*args, **kwargs):
            entries.append(args[0])
            return await invoke(*args, **kwargs)
        registry.invoke_tool_neutral = counted
        path = HarnessToolPath(registry)
        arguments = {"path": "notes/receipt.md", "content": "confirmed write"}
        _, row = await _first_write(path, context, arguments, journal, turn)
        preflight = gateway_module._applied_receipt_for
        def disappearing(*args, **kwargs):
            result = preflight(*args, **kwargs)
            assert result is True
            # Fault injection only in this throwaway store: the effect remains on
            # disk, but its operation receipt disappears between the two reads.
            with journal._connect() as connection:
                connection.execute("DELETE FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?", (row["operation_id"], "alpha"))
            return result
        monkeypatch.setattr(gateway_module, "_applied_receipt_for", disappearing)
        with pytest.raises(ToolRejected):
            await path.invoke("write_file", context, "same-write-call", arguments)
        assert entries == ["write_file"]
        assert (vault / "notes/receipt.md").read_text(encoding="utf-8") == "confirmed write"
    try:
        asyncio.run(asyncio.wait_for(scenario(), timeout=60))
    finally:
        control.close()
