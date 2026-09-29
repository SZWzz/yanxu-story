"""Pure selection and decision contracts for Agent approval/question handling."""

import pytest


def test_approval_resolution_uses_the_selected_pending_call():
    from backend.agent_interaction_host import resolve_pending_decision

    resolved = resolve_pending_decision(
        [
            {"interaction_id": "approval-1", "tool_call_id": "call-1", "kind": "approval", "version": 2},
            {"interaction_id": "question-1", "tool_call_id": "call-2", "kind": "question", "version": 1},
        ],
        pending_kind="approval",
        interaction_id="approval-1",
        tool_call_id=None,
        approved=False,
        answer=None,
        reason="范围不合适",
    )

    assert resolved.selected["interaction_id"] == "approval-1"
    assert resolved.kind == "approval"
    assert resolved.tool_call_id == "call-1"
    assert resolved.event_type == "approval_resolved"
    assert resolved.event_payload == {"approved": False, "reason": "范围不合适"}
    assert resolved.decision == {"approved": False, "reason": "范围不合适"}


def test_question_resolution_requires_an_answer_and_preserves_answer_text():
    from backend.agent_interaction_host import resolve_pending_decision

    resolved = resolve_pending_decision(
        [{"interaction_id": "question-1", "tool_call_id": "call-1", "kind": "question"}],
        pending_kind="question",
        interaction_id=None,
        tool_call_id="call-1",
        approved=None,
        answer="让她先联系编辑。",
        reason="ignored for questions",
    )

    assert resolved.event_type == "user_question_answered"
    assert resolved.event_payload == {"answered": True}
    assert resolved.decision == {"answer": "让她先联系编辑。"}


def test_multiple_pending_items_require_an_explicit_selector():
    from backend.agent_interaction_host import resolve_pending_decision

    with pytest.raises(ValueError, match="interaction_id or tool_call_id is required"):
        resolve_pending_decision(
            [
                {"interaction_id": "approval-1", "tool_call_id": "call-1", "kind": "approval"},
                {"interaction_id": "approval-2", "tool_call_id": "call-2", "kind": "approval"},
            ],
            pending_kind="approval",
            interaction_id=None,
            tool_call_id=None,
            approved=True,
            answer=None,
            reason="",
        )
