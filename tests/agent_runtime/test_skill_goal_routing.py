"""Agent 技能维护与目标工具的路由守卫。

场景来自作者对内置技能路由的复核：

* 常见口语（安装附件、创建/更新/修改一个具体技能）必须打开技能维护工具，而不是
  静默留在只有只读技能的 ``skill_use`` 或完全无路由；
* 附件存在本身即安装意图，即便正文只有 ``附件：demo.zip`` 这样不含动作词的占位；
* 历史、否定、假设与问法不能因为新短语而误开写工具；
* 会话目标工具必须有路由目录归属、真实副作用和扩展归属，持久目标轮次能拿到三件套。
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest

from backend.agent_tool_routing import (
    ALWAYS_ON_TOOL_NAMES,
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    analyze_agent_tool_routing,
    route_agent_tools,
)
from backend.agent_tools import AgentToolContext, build_story_tool_registry

GOAL_TOOLS = ("get_goal", "create_goal", "update_goal")
SKILL_WRITE_TOOLS = ("manage_skill", "install_attached_skill_archive")
DEFAULT_GOAL_PROMPT = (
    "You are continuing work toward a persistent goal (round {round} of {max_rounds}).\n"
    "Goal: {objective}\n"
    "Rounds already started: {rounds_started}.\n"
    "Continue the work. When the objective is achieved, call update_goal with "
    'action="complete" and a short summary. If the same concrete blocker persists and '
    'you cannot make progress, call update_goal with action="blocked" and a specific '
    "blocked_reason. Do not claim completion without evidence."
)
PERSISTENT_GOAL_PROMPT = DEFAULT_GOAL_PROMPT.format(
    round=2, max_rounds=5, objective="完成第一卷的修订", rounds_started=1
)


def _definitions():
    return build_story_tool_registry().visible_definitions()


def _route(prompt: str):
    return route_agent_tools(prompt, _definitions(), mode="routed")


def _maintenance_tools(decision) -> set[str]:
    return set(SKILL_WRITE_TOOLS) & set(decision.tool_names)


# ── 技能维护：口语表述 ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("prompt", [
    "帮我安装这个技能",
    "安装技能",
    "安装这个 skill",
    "上传一个技能 zip",
    "上传 skill",
    "上传一个 skill",
    "skill 压缩包",
    "skill zip",
    "新建一个技能",
    "新建技能",
    "帮我写个技能",
    "帮我写一个 skill",
    "创建一个 skill",
    "创建一个新的技能",
    "创建一个新的项目技能",
    "创建 skill",
    "撰写一个技能",
    "请帮我更新 story-long-write 技能",
    "把 story-review 这个技能改一下",
    "帮我把技能 story-review 更新了",
    "修改技能说明",
    "更新技能说明",
    "更新项目技能",
    "更新项目的 figma-codegen",
    "维护这个技能",
    "请帮我改一下 story-review 技能",
])
def test_colloquial_skill_maintenance_requests_open_write_tools(prompt: str) -> None:
    decision = _route(prompt)

    assert "skill_maintenance" in decision.profile_ids, (prompt, decision.profile_ids)
    assert decision.phase == "apply"
    assert set(SKILL_WRITE_TOOLS) <= set(decision.tool_names), (prompt, decision.tool_names)
    # 维护分支必须带上只读技能工具，模型先看目录/内容再改。
    assert {"list_skills", "view_skill", "inspect_attached_skill_archive"} <= set(decision.tool_names)


@pytest.mark.parametrize("prompt", [
    "找一个现有技能",
    "运行技能里的脚本",
    "读取技能的使用说明",
    "查找技能",
    "读取技能说明",
    "skill.md",
    "帮我看看这个技能",
    "这个技能怎么用",
    "我该怎样找到技能说明",
    "怎么查看技能说明",
])
def test_read_only_skill_discovery_stays_closed_to_write_tools(prompt: str) -> None:
    decision = _route(prompt)

    assert "skill_maintenance" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert not _maintenance_tools(decision), (prompt, decision.tool_names)
    # 只读目录/说明始终可见；明确要「找/读/查技能」的表述仍归 skill_use。
    assert {"list_skills", "view_skill"} <= set(decision.tool_names)
    if prompt in {"找一个技能", "读取技能的使用说明", "查找技能", "读取技能说明"}:
        assert "skill_use" in decision.profile_ids, (prompt, decision.profile_ids)


@pytest.mark.parametrize("prompt", [
    "不要创建技能",
    "不要安装这个技能",
    "昨天安装技能了",
    "上次我让你更新 story-long-write 技能",
    "如果安装这个技能会怎样",
    "假设我创建一个技能会怎样",
    "怎么创建技能",
    "如何安装这个技能",
    "请解释怎么创建技能",
    "说明一下如何更新技能说明",
    "创建技能是什么意思",
    "安装技能会怎样？",
    "能不能新建一个技能？",
    "该不该修改技能说明？",
])
def test_skill_maintenance_guards_hold_for_negative_history_hypothetical_and_question(prompt: str) -> None:
    decision = _route(prompt)

    assert "skill_maintenance" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert not _maintenance_tools(decision), (prompt, decision.tool_names)


def test_read_only_skill_catalog_survives_no_match_fallback() -> None:
    decision = _route("你好")

    assert set(ALWAYS_ON_TOOL_NAMES) <= set(decision.tool_names)
    assert {"list_skills", "view_skill"} <= set(decision.tool_names)
    assert not _maintenance_tools(decision)


# ── 技能维护：附件本身即安装意图 ───────────────────────────────────────────────


def _workspace(tmp_path: Path):
    from backend.agent_store import AgentStore
    from backend.story_state import StoryStateStore

    (tmp_path / "chapter.md").write_text("# 第一章\n\n[[林默]]看见了[[顾遥]]。\n", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="skill-archive", prompt="附件：demo.zip")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="route-worker")
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        operation_journal=journal,
        defer_unapproved=True,
    )


def _attachment_context(context: AgentToolContext, *, filename: str = "demo.zip"):
    from dataclasses import replace

    return replace(
        context,
        context_snapshot={
            **context.context_snapshot,
            "skill_archive_attachments": [
                {"archive_id": "a" * 32, "sha256": "b" * 64, "filename": filename}
            ],
        },
    )


def test_attachment_analysis_routes_skill_maintenance_without_action_words() -> None:
    # 只有附件的占位文本不含“技能/安装/管理”等动作词，也能由附件事实直接路由。
    without_attachment = analyze_agent_tool_routing("附件：demo.zip")
    with_attachment = analyze_agent_tool_routing("附件：demo.zip", skill_archive_attached=True)

    assert "skill_maintenance" not in without_attachment.profile_ids
    assert "skill_maintenance" in with_attachment.profile_ids
    explicit = [
        row for row in with_attachment.rule_match_evidence
        if row.profile_id == "skill_maintenance" and row.evidence_level == "explicit"
    ]
    assert explicit, with_attachment.rule_match_evidence
    assert explicit[0].rule_id.startswith("skills.maintenance")
    assert explicit[0].object_domain == "project.skills"


@pytest.mark.parametrize("prompt", ["附件：demo.zip", "请帮我看看这个", "demo.zip", "这个压缩包是什么"])
def test_attachment_presence_routes_skill_write_tools_even_without_action_text(prompt: str) -> None:
    definitions = _definitions()
    plain = route_agent_tools(prompt, definitions, mode="routed")
    with_attachment = route_agent_tools(prompt, definitions, mode="routed", skill_archive_attached=True)

    assert not _maintenance_tools(plain), (prompt, plain.tool_names)
    assert "skill_maintenance" in with_attachment.profile_ids, prompt
    assert with_attachment.phase == "apply"
    assert set(SKILL_WRITE_TOOLS) <= set(with_attachment.tool_names)
    assert "inspect_attached_skill_archive" in with_attachment.tool_names


@pytest.mark.parametrize("prompt", [
    "请安装附件中的 Skill 压缩包：demo.zip",
    "附件：demo.zip",
    "请帮我看看这个",
])
def test_prepare_exposure_sees_attachment_route_and_declares_install_tools(tmp_path: Path, prompt: str) -> None:
    from backend.agent_runtime.runner import CoreHarness

    context = _attachment_context(_workspace(tmp_path), filename="demo.zip")
    harness = CoreHarness(
        build_story_tool_registry(),
        stream_fn=None,
        routing_mode="routed",
        routing_strategy="rules",
    )

    exposed, tools, manifest = asyncio.run(harness._prepare_exposure(context, prompt))

    names = {tool.name for tool in tools}
    assert {"inspect_attached_skill_archive", "install_attached_skill_archive"} <= names, (prompt, names)
    assert "manage_skill" in names
    assert "skill_maintenance" in manifest.routing_trace["rule_coverage"]["matched_profile_ids"]
    assert "materials.write" not in names
    assert exposed.context_snapshot["skill_archive_attachments"]


def test_without_attachment_same_prompt_does_not_open_install_tools(tmp_path: Path) -> None:
    from backend.agent_runtime.runner import CoreHarness

    context = _workspace(tmp_path)
    harness = CoreHarness(
        build_story_tool_registry(),
        stream_fn=None,
        routing_mode="routed",
        routing_strategy="rules",
    )

    _exposed, tools, _manifest = asyncio.run(harness._prepare_exposure(context, "附件：demo.zip"))

    names = {tool.name for tool in tools}
    assert "install_attached_skill_archive" not in names
    assert "manage_skill" not in names


def test_attachment_does_not_cancel_a_real_skill_read_request_but_keeps_write_route_available() -> None:
    # 作者带着压缩包同时要求先看现有技能：只读用法仍可用，但维护能力也已打开。
    decision = route_agent_tools(
        "读取技能的使用说明", _definitions(), mode="routed", skill_archive_attached=True
    )

    assert {"skill_use", "skill_maintenance"} <= set(decision.profile_ids)
    assert set(SKILL_WRITE_TOOLS) <= set(decision.tool_names)


def test_attachment_route_has_explicit_evidence_and_object_scope() -> None:
    decision = route_agent_tools(
        "附件：demo.zip", _definitions(), mode="routed", skill_archive_attached=True
    )

    rows = [item for item in decision.rule_match_evidence if item.profile_id == "skill_maintenance"]
    assert rows and any(item.evidence_level == "explicit" and not item.rejected_reason for item in rows)
    assert any(
        item.profile_id == "skill_maintenance" and item.object_domain == "project.skills"
        for item in decision.object_evidence
    )
    assert "skills.write" in decision.capability_ids
    assert "skills.read" in decision.capability_ids


def test_attachment_route_survives_semantic_none_under_rules_first() -> None:
    decision = route_agent_tools(
        "附件：demo.zip",
        _definitions(),
        mode="routed",
        semantic_priority="rules_first",
        semantic_status="none",
        semantic_fallback_reason="semantic_none",
        skill_archive_attached=True,
    )

    assert "skill_maintenance" in decision.profile_ids
    assert set(SKILL_WRITE_TOOLS) <= set(decision.tool_names)


# ── 目标工具：目录、副作用、扩展 ───────────────────────────────────────────────


def test_goal_tools_are_catalogued_with_their_real_side_effects() -> None:
    registry = build_story_tool_registry()
    definitions = {definition.name: definition for definition in registry.definitions()}

    assert definitions["get_goal"].access == "read"
    assert definitions["get_goal"].side_effects == ()
    for name in ("create_goal", "update_goal"):
        assert definitions[name].access == "write"
        assert definitions[name].side_effects == ("agent_goal_write",)

    cascades = {item.name: item for item in registry.visible_definitions()}
    for name in GOAL_TOOLS:
        assert name in cascades


def test_goal_tools_have_exactly_one_routing_capability_and_extension() -> None:
    from backend.agent_runtime.extensions import extension_of

    from backend.agent_tool_routing import build_tool_capability_index

    registry = build_story_tool_registry()
    visible = registry.visible_definitions()
    index = build_tool_capability_index(visible)

    assert {index[name].id for name in GOAL_TOOLS} == {"goal.read", "goal.control"}
    assert index["get_goal"].id == "goal.read"
    assert {index[name].id for name in ("create_goal", "update_goal")} == {"goal.control"}
    for name in GOAL_TOOLS:
        extension = extension_of(registry.get(name))
        assert extension is not None and extension.name == "goal", name


def test_goal_profiles_and_capabilities_preserve_catalog_invariants() -> None:
    from backend.agent_tool_routing import validate_routing_catalog

    assert validate_routing_catalog(
        ROUTING_CAPABILITIES, ROUTING_PROFILES, build_story_tool_registry().visible_definitions()
    ) == ()
    profiles = {item.id: item for item in ROUTING_PROFILES}
    assert profiles["goal_read"].phase == "read"
    assert profiles["goal_read"].required_capabilities == ("goal.read",)
    assert profiles["goal_control"].phase == "apply"
    assert profiles["goal_control"].required_capabilities == ("goal.control",)
    assert profiles["goal_control"].object_domains == ("agent.goal",)
    capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
    assert capabilities["goal.read"].tool_names == ("get_goal",)
    assert set(capabilities["goal.control"].tool_names) == {"create_goal", "update_goal"}
    assert "agent_goal_write" in capabilities["goal.control"].effect_tags
    assert capabilities["goal.control"].mutation_domains == ("agent.goal",)


@pytest.mark.parametrize("prompt", [
    "查看当前会话目标",
    "读取当前目标状态",
    "看看这个会话的目标进度",
])
def test_goal_read_requests_expose_only_get_goal(prompt: str) -> None:
    decision = _route(prompt)

    assert "goal_read" in decision.profile_ids, (prompt, decision.profile_ids)
    assert "goal_control" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert "get_goal" in decision.tool_names
    assert not {"create_goal", "update_goal"} & set(decision.tool_names)
    # 只读目标不能顺带打开小说写作或其它写工具。
    assert decision.phase == "read"


@pytest.mark.parametrize("prompt", [
    "为当前会话创建一个目标",
    "新建一个会话目标",
    "更新会话目标",
    "修改当前目标",
    "暂停当前目标",
    "恢复目标",
    "完成当前目标",
    "取消目标",
    "把当前目标标记为完成",
    "update_goal",
    "create_goal",
])
def test_goal_control_requests_expose_all_goal_tools(prompt: str) -> None:
    decision = _route(prompt)

    assert "goal_control" in decision.profile_ids, (prompt, decision.profile_ids)
    assert decision.phase == "apply"
    assert set(GOAL_TOOLS) <= set(decision.tool_names), (prompt, decision.tool_names)
    assert "write_chapter" not in decision.tool_names


def test_goal_round_prompt_routes_goal_tools() -> None:
    decision = route_agent_tools(PERSISTENT_GOAL_PROMPT, _definitions(), mode="routed")

    assert "goal_control" in decision.profile_ids
    assert "goal_read" in decision.profile_ids
    assert decision.phase == "apply"
    assert set(GOAL_TOOLS) <= set(decision.tool_names)


@pytest.mark.parametrize("prompt", [
    # 章节目标/人物目标属于故事资料，不是会话目标。
    "为第二章提出一个目标和冲突",
    "规划这一章的目标",
    "把顾宁的目标和经历加入人物资料",
    "这一章可以怎么发展",
    "帮我处理一下",
])
def test_ordinary_story_goal_language_does_not_open_session_goal_tools(prompt: str) -> None:
    decision = _route(prompt)

    assert "goal_read" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert "goal_control" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert not set(GOAL_TOOLS) & set(decision.tool_names), (prompt, decision.tool_names)


def test_goal_tools_are_not_always_on_for_unrelated_chat() -> None:
    decision = _route("你好")

    assert not set(GOAL_TOOLS) & set(decision.tool_names)
    assert set(decision.tool_names) == set(ALWAYS_ON_TOOL_NAMES)


@pytest.mark.parametrize("prompt", [
    "不要查看当前会话目标",
    "昨天更新了会话目标",
    "如果暂停当前目标会怎样",
    "如何查看当前会话目标",
    "怎么更新会话目标",
])
def test_goal_control_guards_hold_for_negative_history_and_question(prompt: str) -> None:
    decision = _route(prompt)

    assert "goal_read" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert "goal_control" not in decision.profile_ids, (prompt, decision.profile_ids)
    assert not set(GOAL_TOOLS) & set(decision.tool_names)


def test_goal_profiles_are_not_selected_by_skill_or_workspace_prompts() -> None:
    for prompt in ("帮我安装这个技能", "新建一个技能", "读取设置页文件", "删除这条记忆"):
        decision = _route(prompt)
        assert not {"goal_read", "goal_control"} & set(decision.profile_ids), (prompt, decision.profile_ids)


def test_goal_trace_records_catalogued_profile_and_object_scope() -> None:
    from backend.agent_runtime.runner import _routing_trace_record
    from types import SimpleNamespace

    prompt = "暂停当前目标"
    decision = route_agent_tools(prompt, _definitions(), mode="routed")
    record = _routing_trace_record(
        context=SimpleNamespace(attempt_id="attempt-goal", authorization_mode="auto"),
        decision=decision,
        semantic_outcome=None,
        semantic_called=False,
        router=SimpleNamespace(),
        routing_mode="routed",
        routing_strategy="rules",
        semantic_strategy="off",
        history_evidence=["current_author"],
        duration_ms=1,
        catalog_version="capability-catalog-v3",
        rule_analysis=analyze_agent_tool_routing(prompt),
    )

    assert "goal_control" in record["rule_coverage"]["matched_profile_ids"]
    assert "goal_control" in record["final"]["profile_ids"]
    # 目标对象域是目录里的正式域，能随对象证据被带出，不是私有字符串。
    assert any(
        item.profile_id == "goal_control" and item.object_domain == "agent.goal"
        for item in decision.object_evidence
    )


# ── 技能 sidecar 守卫（本轮的根因是可被判定的）──────────────────────────────────


def _repo_skills_root() -> Path:
    return Path(__file__).resolve().parents[2] / "skills"


def test_builtin_skill_routing_sidecars_match_skill_bytes_and_validate() -> None:
    import json

    from backend.agent_skill_routing import SKILL_ROUTING_SIDECAR, normalize_skill_routing

    roots = _repo_skills_root()
    found = sorted(roots.glob(f"*/{SKILL_ROUTING_SIDECAR}"))
    assert found, "expected builtin skill routing sidecars"
    for sidecar in found:
        raw = json.loads(sidecar.read_text(encoding="utf-8"))
        skill = sidecar.parent / "SKILL.md"
        actual = hashlib.sha256(skill.read_bytes()).hexdigest()
        assert raw["skill_fingerprint"] == actual, f"stale sidecar: {sidecar}"
        normalized = normalize_skill_routing(
            raw["category"], raw.get("category_description"), raw.get("when_to_use"), raw.get("avoid_when")
        )
        assert normalized["category"] != "unclassified"
        assert normalized["when_to_use"]
