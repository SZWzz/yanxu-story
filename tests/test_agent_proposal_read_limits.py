from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.agent_limits import serialized_size
from backend.agent_tool_schemas import (
    StageChapterChangeArgs, StageEntityChangeArgs, StageFactChangeArgs,
    StageRelationshipChangeArgs, StageThreadChangeArgs,
)
from backend.agent_tools import AgentToolContext, ToolLoopGuard, build_story_tool_registry
from backend.story_state import StoryStateStore


@pytest.mark.parametrize("limit,count", [(30, 13), (14, 13), (100, 100)])
@pytest.mark.parametrize("summary_chars", [1_000, 8_000])
def test_large_pending_proposals_remain_readable(tmp_path: Path, limit, count, summary_chars):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ids = set()
    for index in range(count):
        changes = {"title": f"故事线 {index}", "summary": "界" * summary_chars}
        proposal = store.create_proposal(
            kind="thread_create", payload={"action": "create", "changes": changes},
            after=changes, source_revision="test-revision",
        )
        ids.add(proposal["id"])
    before = store.list_proposals(status="pending")
    registry = build_story_tool_registry()
    context = AgentToolContext(
        project_id="alpha", session_id="session", turn_id="turn", run_id="run",
        attempt_id="attempt", store=store, notes_root=tmp_path,
        context_snapshot={"scope": "author"}, loop_guard=ToolLoopGuard(),
    )
    result = asyncio.run(registry.invoke_tool_neutral(
        "list_pending_proposals", context, "list-pending", {"limit": limit},
    ))
    assert "error" not in result
    assert {row["id"] for row in result["proposals"]} == ids
    assert len(result["proposals"]) == count
    assert serialized_size(result) <= registry.get("list_pending_proposals").max_result_chars
    assert result["details_omitted"] is True
    assert all(row["status"] == "pending" for row in result["proposals"])
    assert store.list_proposals(status="pending") == before
    assert store.list_threads() == []


@pytest.mark.parametrize("model,field,budget", [
    (StageEntityChangeArgs, "profile", 20_000),
    (StageEntityChangeArgs, "metadata", 20_000),
    (StageRelationshipChangeArgs, "metadata", 20_000),
    (StageFactChangeArgs, "metadata", 20_000),
    (StageThreadChangeArgs, "metadata", 20_000),
    (StageChapterChangeArgs, "contract", 30_000),
])
def test_nested_candidate_fields_validate_their_aggregate_budget(model, field, budget):
    assert getattr(model.model_validate({"action": "create", field: {"text": "候选"}}), field) == {"text": "候选"}
    with pytest.raises(ValidationError, match="aggregate tool argument limit"):
        model.model_validate({"action": "create", field: {
            "left": "界" * (budget // 2 + 1),
            "right": "界" * (budget // 2 + 1),
        }})


def test_invalid_thread_status_is_rejected_before_an_approval_can_be_created():
    with pytest.raises(ValidationError, match="open.*resolved"):
        StageThreadChangeArgs.model_validate({"action": "create", "title": "主线", "status": "active"})
    assert StageThreadChangeArgs.model_validate({"action": "create", "title": "主线", "status": "open"}).status == "open"
