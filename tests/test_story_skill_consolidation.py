"""Built-in creative Skills are consolidated by stage, plus a standalone brainstorm Skill."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from backend.agent_skills import SkillRuntime


REPO = Path(__file__).resolve().parents[1]
EXPECTED = {
    "story",
    "story-brainstorm",
    "story-plan",
    "story-write",
    "story-review",
    "story-analyze",
    "story-research",
    "humanized-chinese-prose",
    "story-import",
    "story-cover",
    "webnovel-corpus",
}
REMOVED = {
    "story-setup",
    "story-deslop",
    "story-long-write",
    "story-short-write",
    "story-long-analyze",
    "story-short-analyze",
    "story-long-scan",
    "story-short-scan",
    "story-web-research",
}


def _runtime() -> SkillRuntime:
    workspace = tempfile.mkdtemp(prefix="story-skill-catalog-")
    return SkillRuntime(workspace, builtin_roots=[REPO / "skills"], deployable_tools={"get_current_context", "read_chapter"})


def test_builtin_creative_skill_catalog_is_consolidated_by_stage() -> None:
    catalog = _runtime().list_skills()
    names = {item["name"] for item in catalog["skills"]}

    assert names == EXPECTED
    assert names.isdisjoint(REMOVED)
    assert catalog["skipped"] == []


def test_story_brainstorm_is_a_self_contained_bundle_with_scenario_references() -> None:
    runtime = _runtime()
    catalog = runtime.list_skills()
    descriptor = next(item for item in catalog["skills"] if item["name"] == "story-brainstorm")
    assert descriptor["category"] == "story-planning"
    assert descriptor["when_to_use"]

    main = runtime.view_skill("story-brainstorm")["content"]
    assert "对话" in main
    assert "都不是，我自己说" in main
    assert "story-plan" in main
    assert "ask_user_question" in main
    assert "不会自动写入正典" in main or "不写正典" in main or "不改设定" in main

    # The standalone source declares its allowed-tools; the bundle must carry them.
    assert descriptor["allowed_tools"] == [
        "get_current_context", "get_story_project", "list_skills", "view_skill",
        "list_story_chapters", "read_chapter", "read_blueprint", "search_story",
        "search_story_context", "read_file", "read_document", "ask_user_question",
    ]
    assert "不是权限授予" in main

    question_map = runtime.view_skill("story-brainstorm", "references/question-map.md")["content"]
    for group in ("核心创意与定位", "世界观与设定", "角色塑造", "情节与结构",
                  "主题与情感", "风格与技法", "冲突与张力", "市场与落地"):
        assert group in question_map
    assert "不是问卷" in question_map
    assert "适用条件" in question_map

    existing = runtime.view_skill("story-brainstorm", "references/existing-story.md")["content"]
    for scenario in ("开新卷", "支线", "卡文", "推翻", "问意见"):
        assert scenario in existing
    assert "不重问" in existing

    options = runtime.view_skill("story-brainstorm", "references/option-bank.md")["content"]
    assert "2025中国网络文学蓝皮书" in options
    assert "chinawriter.com.cn" in options
    assert "nppa.gov.cn" in options
    assert "2026-12-21" in options
    assert "都不是，我自己说" in options


def test_story_plan_and_write_keep_the_blueprint_vs_draft_boundary() -> None:
    runtime = _runtime()
    plan = runtime.view_skill("story-plan")["content"]
    write = runtime.view_skill("story-write")["content"]

    assert "不写正文" in plan
    assert "stage_blueprint_proposal" in plan
    assert "chapter:<id>" in plan
    assert "story-brainstorm" in plan

    assert "humanized-chinese-prose" in write
    assert "anti-ai-patterns-zh.md" in write
    assert "write_chapter" in write
    assert "ask_story_direction" in write
    # The former long+short structure/reference files follow the new stage boundary.
    assert runtime.view_skill("story-plan", "references/planning.md")["content"]
    assert runtime.view_skill("story-plan", "references/craft.md")["content"]
    assert runtime.view_skill("story-write", "references/chapter.md")["content"]
    assert "short" in write.lower() or "短篇" in write


def test_prose_skill_absorbs_explicit_diagnosis_without_rewriting_by_default() -> None:
    runtime = _runtime()
    body = runtime.view_skill("humanized-chinese-prose")["content"]

    assert "节奏" in body
    assert "先指出" in body or "不要直接改" in body or "only asked to *see*" in body
    assert "humanized-chinese-prose" in body
    assert "你自己说" not in body  # prose skill is not the brainstorm entry


def test_analyze_and_research_each_keep_both_long_and_short_guidance() -> None:
    runtime = _runtime()
    analyze = runtime.view_skill("story-analyze")["content"]
    assert "长篇" in analyze and "短篇" in analyze
    assert runtime.view_skill("story-analyze", "references/long.md")["content"]
    assert runtime.view_skill("story-analyze", "references/short.md")["content"]

    research = runtime.view_skill("story-research")["content"]
    assert "长篇" in research and "短篇" in research
    assert runtime.view_skill("story-research", "references/method.md")["content"]
    assert runtime.view_skill("story-research", "references/sources.md")["content"]


def test_story_navigation_absorbs_first_use_preparation() -> None:
    body = _runtime().view_skill("story")["content"]
    assert "写作准备" in body or "准备好了吗" in body
    for name in ("story-brainstorm", "story-plan", "story-write", "story-review",
                 "story-analyze", "story-research", "story-import", "story-cover",
                 "webnovel-corpus", "humanized-chinese-prose"):
        assert name in body


@pytest.mark.parametrize("skill_name", [
    "story-brainstorm", "story-plan", "story-write", "story-review",
    "story-research", "humanized-chinese-prose",
])
def test_new_and_merged_routed_skills_have_current_fingerprint_bound_sidecars(skill_name: str) -> None:
    import hashlib

    directory = REPO / "skills" / skill_name
    skill = directory / "SKILL.md"
    payload = json.loads((directory / ".storyide-routing.json").read_text(encoding="utf-8"))
    assert payload["skill_fingerprint"] == hashlib.sha256(skill.read_bytes()).hexdigest()
    assert payload["when_to_use"]
    assert payload["avoid_when"]


# Every bundled entry (not only the ones with a routing sidecar) must say which
# category it belongs to and which tools it may use, so the settings detail view
# and routing index never show "未归类 / 未声明" for a first-party Skill.
ALLOWED_TOOLS_BY_SKILL = {
    "story": (
        "get_current_context", "get_story_project", "get_story_rules", "list_skills",
        "view_skill", "list_story_chapters", "read_chapter", "read_blueprint",
        "search_story", "search_story_context", "read_document", "read_file",
        "write_file",
    ),
    "story-brainstorm": (
        "get_current_context", "get_story_project", "list_skills", "view_skill",
        "list_story_chapters", "read_chapter", "read_blueprint", "search_story",
        "search_story_context", "read_file", "read_document", "ask_user_question",
    ),
    "story-plan": (
        "get_current_context", "get_story_project", "list_skills", "view_skill",
        "list_story_chapters", "read_chapter", "read_blueprint", "search_story",
        "search_story_context", "manage_chapter", "stage_blueprint_proposal",
        "ask_user_question",
    ),
    "story-write": (
        "get_current_context", "list_skills", "view_skill", "list_story_chapters",
        "read_chapter", "read_blueprint", "search_story", "search_story_context",
        "write_chapter", "manage_chapter", "ask_story_direction",
    ),
    "story-review": (
        "get_current_context", "list_skills", "view_skill", "list_story_chapters",
        "read_chapter", "read_blueprint", "search_story", "search_story_context",
        "read_file", "read_document", "write_file",
    ),
    "story-analyze": (
        "get_current_context", "list_story_chapters", "read_chapter",
        "search_story", "search_story_context", "read_file", "read_document",
        "write_file",
    ),
    "story-research": (
        "get_current_context", "get_story_project", "search_story",
        "search_story_context", "read_file", "read_document", "web_search",
        "web_fetch", "write_file",
    ),
    "humanized-chinese-prose": (
        "get_current_context", "read_chapter", "write_chapter",
    ),
    "story-import": (
        "get_current_context", "list_story_chapters", "read_chapter", "read_blueprint",
        "search_story", "search_story_context", "get_story_entity", "get_story_fact",
        "get_story_relationship", "get_story_thread", "read_file", "read_document",
        "write_file", "manage_chapter", "write_chapter", "write_entity_change",
        "write_relationship_change", "write_fact_change", "write_thread_change",
    ),
    "story-cover": (
        "get_current_context", "get_story_project", "search_story", "search_story_context",
        "read_blueprint", "read_chapter", "read_file", "read_document", "write_file",
    ),
    "webnovel-corpus": (
        "get_current_context", "view_skill", "read_file", "read_document", "write_file",
        "run_bash",
    ),
}


def test_every_builtin_skill_declares_category_and_allowed_tools() -> None:
    from backend.agent_skill_routing import SKILL_CATEGORY_DEFINITIONS

    runtime = _runtime()
    catalog = runtime.list_skills()
    by_name = {item["name"]: item for item in catalog["skills"]}
    assert set(by_name) == EXPECTED

    for name, expected_tools in ALLOWED_TOOLS_BY_SKILL.items():
        item = by_name[name]
        assert item["category"] != "unclassified", name
        assert item["category"] in SKILL_CATEGORY_DEFINITIONS, name
        assert item["category_description"], name
        assert item["when_to_use"], name
        assert item["avoid_when"], name
        # allowed-tools is a compatibility declaration, not a dependency gate:
        # every new stage entry leaves requires_tools empty so a missing batch
        # cannot hide it. humanized-chinese-prose alone keeps its existing
        # hermes.requires_tools contract checked by test_skill_readiness_routing.
        if name == "humanized-chinese-prose":
            assert item["requires_tools"] == ["get_current_context", "read_chapter"]
        else:
            assert item["requires_tools"] == [], name
        assert tuple(item["allowed_tools"]) == expected_tools, name
        # No declaration may name a tool the registry does not know.
    from backend.agent_tools import build_story_tool_registry

    registry = build_story_tool_registry()
    known = {definition.name for definition in registry.definitions()}
    for name in ALLOWED_TOOLS_BY_SKILL:
        assert set(ALLOWED_TOOLS_BY_SKILL[name]) <= known, name



def test_builtin_skill_sidecar_covers_every_catalog_entry() -> None:
    import hashlib

    for name in EXPECTED:
        directory = REPO / "skills" / name
        sidecar = json.loads((directory / ".storyide-routing.json").read_text(encoding="utf-8"))
        assert sidecar["skill_fingerprint"] == hashlib.sha256((directory / "SKILL.md").read_bytes()).hexdigest(), name
        assert sidecar["when_to_use"] and sidecar["avoid_when"], name
