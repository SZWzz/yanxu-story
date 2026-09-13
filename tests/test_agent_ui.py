from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_agent_ui_consumes_persistent_runtime_events_with_resume_cursor() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    markup = (ROOT / "frontend/index.html").read_text(encoding="utf-8")

    assert "runtime-runs" in app
    assert "event_cursor" in app
    assert "after_sequence" in app
    assert "EventSource" in app
    assert "lastEventId" in app
    assert "agentRuntimePolling" in app
    assert "approval" in markup
    assert "activity_trace" in app
    assert 'intent: runtimeIntent' in app
    assert 'arguments: nextArguments' in app
    assert "preview.affected" in markup
    assert "preview.risks" in markup
    assert "preview.source_revision" in markup
    assert "reconcileAgentRuntimeProposal" in markup


def test_agent_ui_exposes_runtime_author_actions_without_reusing_legacy_confirm() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")

    assert "approvals/${encodeURIComponent(approval.id)}/${decision}" in app
    assert "['approve', 'reject']" in app
    assert "runtime-runs" in app
    assert "run_outcome_unknown" in app
    assert "agentRuntimeEnabled" in app


def test_agent_ui_sends_author_selected_runtime_action_separately_from_legacy_confirm() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")

    assert 'intent: runtimeIntent' in app
    assert 'arguments: nextArguments' in app
    assert "confirm" in app
