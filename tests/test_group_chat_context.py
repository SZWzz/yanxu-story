"""Unit tests for permission-gated group chat read-only context and roster helpers."""

from __future__ import annotations

from typing import Any

from backend.group_chat_context import (
    READ_ONLY_TOOLS,
    build_group_chat_roster,
    build_readonly_project_snapshot,
    effective_group_chat_tools,
    format_roster_prompt,
    has_read_permission,
)
from backend.story_simulation_rules import SimulationCastMember


class _FakeBlueprintService:
    def current(self, scope_key: str) -> dict[str, Any]:
        assert scope_key == "book"
        return {"content": {"title": "灯塔计划", "premise": "守灯人守护潮线秘密", "themes": ["代价", "记忆"]}}

    def outline(self, *, limit: int = 20) -> dict[str, Any]:
        return {
            "items": [
                {"chapter_order": 1, "title": "第一章 旧船", "goal": "引出旧信"},
                {"chapter_order": 2, "title": "第二章 灯下无光", "goal": "揭示代价"},
            ]
        }


class _FakeStoryStore:
    def __init__(self, project_id: str, *, fail_chapters: bool = False) -> None:
        self.project_id = project_id
        self.fail_chapters = fail_chapters

    def list_chapters(self) -> list[dict[str, Any]]:
        if self.fail_chapters:
            raise RuntimeError("sqlite_busy")
        if self.project_id == "proj-a":
            return [
                {
                    "id": "ch_1",
                    "title": "第一章 旧船",
                    "note_path": "第一卷/第一章.md",
                    "status": "drafting",
                    "contract": {"goals": [{"id": "g1", "text": "引出银钥匙"}], "author_notes": "注意代价"},
                    "content": "顾宁在甲板上捡起银钥匙。" * 250,
                }
            ]
        return [{"id": "ch_b", "title": "项目B机密", "note_path": "B/1.md", "status": "draft", "contract": {}}]

    def list_entities(self, *, limit: int = 120) -> list[dict[str, Any]]:
        if self.project_id == "proj-a":
            return [
                {"id": "ent_1", "kind": "character", "name": "顾宁", "summary": "守灯人", "aliases": ["宁姐"]},
                {"id": "ent_2", "kind": "item", "name": "银钥匙", "summary": ""},
            ]
        return [{"id": "ent_b", "kind": "character", "name": "B专属角色", "summary": "机密"}]

    def list_facts(self, *, limit: int = 80) -> list[dict[str, Any]]:
        return [
            {
                "id": "f1",
                "subject_entity_id": "ent_1",
                "predicate": "持有",
                "object_value": "顾宁持有旧信",
            }
        ]

    def list_threads(self, *, limit: int = 60) -> list[dict[str, Any]]:
        return [{"id": "th_1", "title": "银钥匙下落", "status": "open", "payoff_max_chapter": 3}]

    def blueprint_service(self) -> _FakeBlueprintService:
        return _FakeBlueprintService()

    def evaluate_thread_payoff_windows(self, *, chapter_id: str | None = None) -> dict[str, Any]:
        return {
            "overdue_count": 1,
            "approaching_count": 0,
            "items": [{"thread_id": "th_1", "title": "银钥匙下落", "urgency_status": "overdue"}],
        }


def test_default_agent_gets_readonly_tools_when_unconfigured() -> None:
    assert effective_group_chat_tools((), {"allowed_tools": []}, is_default=True) == list(READ_ONLY_TOOLS)
    assert effective_group_chat_tools((), {"allowed_tools": ["read_chapters"]}, is_default=True) == ["read_chapters"]
    assert effective_group_chat_tools((), {"allowed_tools": []}, is_default=False) == []
    assert has_read_permission(["read_chapters"]) is True
    assert has_read_permission(["blackboard_post"]) is False


def test_snapshot_respects_permissions_and_project_isolation() -> None:
    store_a = _FakeStoryStore("proj-a")

    only_chapters = build_readonly_project_snapshot(
        "proj-a",
        allowed_tools=["read_chapters"],
        story_store=store_a,
        chapter_id="ch_1",
        max_section_chars=500,
    )
    assert "第一章 旧船" in only_chapters
    assert "已截断" in only_chapters
    assert "银钥匙" in only_chapters  # chapter contract goal
    assert "顾宁持有旧信" not in only_chapters  # no read_story_entities
    assert "灯塔计划" not in only_chapters  # no read_blueprint
    assert "overdue" not in only_chapters and "超期" not in only_chapters  # no check_continuity
    assert "B专属角色" not in only_chapters

    none_text = build_readonly_project_snapshot(
        "proj-a",
        allowed_tools=[],
        story_store=store_a,
    )
    assert none_text == ""


def test_snapshot_reports_read_failure_honestly_and_includes_manifest() -> None:
    store_fail = _FakeStoryStore("proj-a", fail_chapters=True)
    snap = build_readonly_project_snapshot(
        "proj-a",
        allowed_tools=["read_chapters", "check_continuity", "read_blueprint"],
        story_store=store_fail,
        manifest={"resources": {"银币": 3}},
        cognition_gaps={"gap_count": 1, "items": [{"record_label": "失踪名单"}]},
    )
    assert "读取失败" in snap
    assert "sqlite_busy" in snap
    assert "银币" in snap
    assert "失踪名单" in snap
    assert "灯塔计划" in snap


def test_roster_includes_specialty_and_readable_permissions() -> None:
    cast = (
        SimulationCastMember(actor_id="default", role_kind="director", name="小砚", persona_prompt="负责盘点章节与资料。"),
        SimulationCastMember(actor_id="ag_yi", role_kind="analyst", name="小艺", persona_prompt="专查代价条款与设定漏洞。"),
    )
    roster = build_group_chat_roster(
        cast,
        reader_actor_id="ag_yi",
        agent_lookup=lambda aid: (
            {"agent_id": "default", "is_default": True, "allowed_tools": []}
            if aid == "default"
            else {"agent_id": "ag_yi", "is_default": False, "allowed_tools": []}
        ),
    )
    prompt = format_roster_prompt(roster)
    assert "小砚" in prompt
    assert "章节" in prompt and "故事资料" in prompt
    assert "小艺" in prompt
    assert "仅群聊公开消息" in prompt
    assert "（你）" in prompt


def test_entities_section_keeps_all_47_entities_without_truncating_categories() -> None:
    class _FullInventoryStore(_FakeStoryStore):
        def list_entities(self, *, limit: int = 120) -> list[dict[str, Any]]:
            rows: list[dict[str, Any]] = []
            for i in range(11):
                rows.append({"id": f"p{i}", "kind": "place", "name": f"地点{i}", "summary": "很长的地点描述" * 10})
            for i in range(3):
                rows.append({"id": f"r{i}", "kind": "world_rule", "name": f"规则{i}", "summary": "很长的规则说明" * 10})
            for i in range(18):
                rows.append({"id": f"c{i}", "kind": f"character", "name": f"人物{i}", "summary": "很长的人物背景" * 10})
            for i in range(10):
                rows.append({"id": f"i{i}", "kind": "item", "name": f"道具{i}", "summary": ""})
            for i in range(5):
                rows.append({"id": f"f{i}", "kind": "faction", "name": f"势力{i}", "summary": "势力背景" * 8})
            return rows

    snap = build_readonly_project_snapshot(
        "proj-a",
        allowed_tools=["read_story_entities"],
        story_store=_FullInventoryStore("proj-a"),
        max_section_chars=1800,
    )
    assert "道具0" in snap and "道具9" in snap
    assert "势力0" in snap and "势力4" in snap
    assert "缺简介" in snap
    assert "已截断" not in snap


def test_group_chat_reasoning_effort_preserves_configured_level() -> None:
    from backend.http.routers.simulations import _effective_group_chat_reasoning_effort

    # Never silently downgrade user-configured reasoning depth: streaming SSE prevents false timeouts.
    assert _effective_group_chat_reasoning_effort("high", {}, "group_chat") == "high"
    assert _effective_group_chat_reasoning_effort("xhigh", {}, "group_chat") == "xhigh"
    assert _effective_group_chat_reasoning_effort("medium", {}, "group_chat") == "medium"
    assert _effective_group_chat_reasoning_effort("high", {"reasoning_effort": "low"}, "group_chat") == "low"
    assert _effective_group_chat_reasoning_effort("high", {}, "simulation") == "high"
