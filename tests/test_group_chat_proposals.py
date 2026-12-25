"""Tests for permission-gated staged proposal creation from author group chats."""

from __future__ import annotations

from typing import Any

from backend.group_chat_context import READ_ONLY_TOOLS, effective_group_chat_tools
from backend.group_chat_proposals import stage_group_chat_proposals


class _FakeBlueprintService:
    def __init__(self) -> None:
        self.staged: list[dict[str, Any]] = []

    def current(self, scope_key: str) -> dict[str, Any]:
        return {
            "scope_key": scope_key,
            "content_hash": "hash_book_1",
            "adopted_revision_id": "rev_book_1",
            "book_revision_id": "rev_book_1",
        }

    def stage_proposal(self, *, target_snapshot, content, source, operation_id) -> dict[str, Any]:
        rec = {
            "draft_id": f"bp_draft_{len(self.staged) + 1}",
            "scope_key": target_snapshot["scope_key"],
            "content": dict(content),
            "source": dict(source),
            "operation_id": operation_id,
            "status": "proposed",
        }
        self.staged.append(rec)
        return rec


class _FakeStoryStore:
    def __init__(self) -> None:
        self.proposals: list[dict[str, Any]] = []
        self.entities: dict[str, dict[str, Any]] = {
            "ent_1": {
                "id": "ent_1",
                "kind": "world_rule",
                "name": "守灯台规则",
                "summary": "旧简介",
                "revision_id": "rev_e1",
                "updated_at": "2026-12-23T00:00:00+00:00",
            }
        }
        self.bp = _FakeBlueprintService()

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        return self.entities.get(entity_id)

    def get_chapter(self, chapter_id: str) -> dict[str, Any] | None:
        return {"id": chapter_id, "current_revision_id": "rev_ch_1"}

    def blueprint_service(self) -> _FakeBlueprintService:
        return self.bp

    def create_proposal(self, **kwargs: Any) -> dict[str, Any]:
        idem = kwargs.get("idempotency_key")
        for existing in self.proposals:
            if idem and existing.get("idempotency_key") == idem:
                return existing
        item = {
            "id": f"proposal_{len(self.proposals) + 1}",
            "status": "pending",
            **kwargs,
        }
        self.proposals.append(item)
        return item


def test_default_agent_does_not_auto_receive_proposal_permissions() -> None:
    tools = effective_group_chat_tools((), {"allowed_tools": []}, is_default=True)
    assert tools == list(READ_ONLY_TOOLS)
    assert "propose_story_changes" not in tools
    assert "propose_blueprint_changes" not in tools


def test_stage_story_proposals_creates_pending_records_and_never_mutates_live() -> None:
    store = _FakeStoryStore()
    results = stage_group_chat_proposals(
        project_id="proj-1",
        group_id="sim_1",
        run_id="run_1",
        round_index=0,
        actor_id="agent_yi",
        actor_name="小艺",
        effective_tools=["propose_story_changes"],
        story_store=store,
        chapter_id="ch_1",
        raw_proposals=[
            {
                "type": "entity_create",
                "kind": "world_rule",
                "name": "因果代价结算规则",
                "summary": "每次动用守灯台须支付四项代价之一。",
                "commit_message": "补齐代价结算规则",
            },
            {
                "type": "entity_update",
                "entity_id": "ent_1",
                "summary": "补充守灯台本体引用",
                "commit_message": "完善守灯台规则简介",
            },
            {
                "type": "thread_create",
                "title": "因果反噬线",
                "summary": "未结代价将在本卷后段结算。",
                "payoff_max_chapter": 12,
                "commit_message": "登记因果反噬伏笔",
            },
        ],
    )
    assert [r["status"] for r in results] == ["staged", "staged", "staged"]
    assert len(store.proposals) == 3
    assert store.proposals[0]["kind"] == "entity_create"
    assert store.proposals[1]["kind"] == "entity_update"
    assert store.proposals[2]["kind"] == "thread_create"
    assert all(p["status"] == "pending" for p in store.proposals)
    # Live entity remains untouched until author explicitly adopts.
    assert store.entities["ent_1"]["summary"] == "旧简介"

    # Re-running with the same run/round/actor is idempotent.
    results_again = stage_group_chat_proposals(
        project_id="proj-1",
        group_id="sim_1",
        run_id="run_1",
        round_index=0,
        actor_id="agent_yi",
        actor_name="小艺",
        effective_tools=["propose_story_changes"],
        story_store=store,
        chapter_id="ch_1",
        raw_proposals=[
            {
                "type": "entity_create",
                "kind": "world_rule",
                "name": "因果代价结算规则",
                "summary": "每次动用守灯台须支付四项代价之一。",
                "commit_message": "补齐代价结算规则",
            },
        ],
    )
    assert results_again[0]["status"] == "staged"
    assert len(store.proposals) == 3


def test_stage_proposals_denies_without_permission_and_reports_invalid_honestly() -> None:
    store = _FakeStoryStore()
    denied = stage_group_chat_proposals(
        project_id="proj-1",
        group_id="sim_1",
        run_id="run_2",
        round_index=0,
        actor_id="agent_ro",
        actor_name="只读员",
        effective_tools=["read_story_entities"],
        story_store=store,
        raw_proposals=[
            {"type": "entity_create", "kind": "world_rule", "name": "不应落库"},
            {"type": "blueprint_proposal", "scope_key": "book", "content": {"premise": "不应落库"}},
        ],
    )
    assert [r["status"] for r in denied] == ["denied", "denied"]
    assert store.proposals == []
    assert store.bp.staged == []

    allowed = stage_group_chat_proposals(
        project_id="proj-1",
        group_id="sim_1",
        run_id="run_3",
        round_index=0,
        actor_id="agent_bp",
        actor_name="规划员",
        effective_tools=["propose_story_changes", "propose_blueprint_changes"],
        story_store=store,
        raw_proposals=[
            {"type": "entity_create", "kind": "invalid_kind", "name": "坏类型"},
            {"type": "blueprint_proposal", "scope_key": "book", "content": {"premise": "新前提"}},
        ],
    )
    assert allowed[0]["status"] == "failed"
    assert allowed[1]["status"] == "staged"
    assert allowed[1]["proposal_id"] == "bp_draft_1"
    assert len(store.bp.staged) == 1
