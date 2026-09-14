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


def test_agent_ui_renders_codex_like_safe_reasoning_timeline() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    markup = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    zh = (ROOT / "locales/zh-CN.json").read_text(encoding="utf-8")
    en = (ROOT / "locales/en-US.json").read_text(encoding="utf-8")

    assert "agent-codex-trace" in markup
    assert "agent-runtime-reasoning" in markup
    assert "agentRuntimeReasoningSummary" in app
    assert "agentRuntimeEventTitle" in app
    assert "reasoning_summary" in app
    assert "agent_runtime_safe_trace" in zh
    assert "agent_runtime_safe_trace" in en


def test_agent_runtime_ui_keeps_queued_and_pending_steps_out_of_done_state() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")

    assert "agentRuntimeEventPhase" in app
    assert "agent_runtime_queued" in app
    assert "agent_runtime_pending" in app
    assert "agent_runtime_event_ready" in app
    event_status = app.split("agentRuntimeEventStatusLabel", 1)[1].split("agentRuntimeEventMarker", 1)[0]
    assert "['succeeded', 'completed', 'finished'].includes(phase)" in event_status
    assert "return this.agentRuntimeLabel('agent_runtime_succeeded', 'Completed');" in event_status
    assert "return this.agentRuntimeLabel('agent_runtime_pending', 'Pending');" in event_status


def test_agent_runtime_ui_hydrates_completed_traces_without_replacing_the_runtime_message() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")

    assert "filter(item => item.status !== 'succeeded')" not in app
    assert "agentRuntimeActive" in app
    assert "agentRuntimeFinalized" not in app


def test_agent_runtime_ui_closes_old_sources_when_session_or_project_changes() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")

    assert "this.closeAgentRuntimeSources();" in app
    assert "this.agentSessionId = result.id;" in app
    assert "closeAgentRuntimeSources();\n            this.storyProjectId = projectId;" in app


def test_agent_runtime_markup_uses_localized_accessible_status_labels() -> None:
    markup = (ROOT / "frontend/index.html").read_text(encoding="utf-8")

    assert ':data-state="agentRuntimePanelState()"' in markup
    assert ':aria-label="agentRuntimeLabel(\'agent_runtime_run\'' in markup
    assert ':aria-label="agentRuntimeLabel(\'agent_runtime_events\'' in markup
    assert 'aria-label="Agent Runtime run"' not in markup
    assert 'aria-label="Agent Runtime events"' not in markup


def test_agent_runtime_ui_exposes_busy_state_and_reduced_motion_for_interactive_actions() -> None:
    app = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    markup = (ROOT / "frontend/index.html").read_text(encoding="utf-8")

    assert "agentRuntimeActionIsBusy" in app
    assert ':aria-busy="agentRuntimeActive() ? \'true\' : \'false\'"' in markup
    assert ":disabled=\"agentRuntimeActionIsBusy" in markup
    assert "prefers-reduced-motion: reduce" in markup
