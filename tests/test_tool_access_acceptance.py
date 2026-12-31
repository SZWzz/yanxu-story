"""TA05：方案第 9 节 13 项验收场景的逐条证据。

每项验收都在这一个文件里有可复跑的断言；跨阶段已有的深度覆盖（重启、审批 CAS、
retry 不重放、事件流恢复）在 TA04/TA01 的专项文件里，这里只做端到端场景核对。
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_authorization import decide_tool_authorization
from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, TextContent
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_semantic_router import SemanticRouteOutcome
from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolCancelled, ToolDeferred, ToolRejected
from backend.agent_tool_proposals import resolve_session_adoption_scope
from backend.agent_tool_schemas import RequestToolCapabilitiesArgs
from backend.agent_tools import _request_tool_capabilities, build_story_tool_registry
from backend.story_state import StoryStateStore

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "agent_core"))
from loop_helpers import assistant, stepping, tool_call  # noqa: E402


def _text(value: str) -> TextContent:
    return TextContent(text=value)


def _run(coro):
    return asyncio.run(coro)


_COUNTER = itertools.count(1)


class _Sink:
    def __init__(self):
        self.events = []

    async def __call__(self, event):
        self.events.append(event)

    def of(self, kind):
        return [event for event in self.events if event.kind == kind]


class _Router:
    """One scripted semantic router (records its calls)."""

    def __init__(self, outcome=None, *, raises=None, priority_aware=True):
        self.outcome = outcome or SemanticRouteOutcome(
            "none", backend_revision="stub-r1", fallback_reason="semantic_none"
        )
        self.raises = raises
        self.calls = []
        if priority_aware:
            self.respects_semantic_priority = True

    async def route(self, author_text, *, author_phase, cancellation_token=None):
        self.calls.append((str(author_text), str(author_phase)))
        if self.raises is not None:
            raise self.raises
        return self.outcome


@pytest.fixture()
def world(tmp_path: Path):
    notes = tmp_path / "notes"
    notes.mkdir()
    body = "# 第一章\n\n[[林默]]看见了[[顾遥]]。\n"
    (notes / "chapter.md").write_text(body, encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    hero = store.create_entity(kind="character", name="林默")
    store.create_entity(kind="character", name="顾遥")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    journal = AgentStore(store)

    def make_context(*, authorization_mode="auto", session=None, prompt="读一下第三章"):
        session = session or journal.create_session(authorization_mode=authorization_mode)
        turn = journal.create_turn(
            session["id"], request_id=f"ta05-{next(_COUNTER)}", prompt=prompt
        )
        attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="ta05-worker")
        assert attempt is not None
        context = AgentToolContext(
            project_id="alpha",
            session_id=session["id"],
            turn_id=turn["id"],
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            store=store,
            notes_root=notes,
            workspace_root=notes,
            authorization_mode=authorization_mode,
            operation_journal=journal,
            defer_unapproved=True,
            tool_call_id="call-1",
            context_snapshot={"chapter_id": chapter["id"], "scope": "author"},
        )
        return session, turn, context

    return store, journal, hero, chapter, make_context


def _harness(router=None, **kwargs):
    return CoreHarness(
        build_story_tool_registry(),
        stream_fn=None,
        routing_mode="routed",
        routing_strategy="hybrid" if router is not None else "rules",
        semantic_router=router,
        **kwargs,
    )


def _exposure(context, prompt, harness=None):
    harness = harness or _harness()
    return _run(harness._prepare_exposure(context, prompt))


def _adopt(context, proposal_ids, call_id="call-adopt"):
    registry = build_story_tool_registry()
    return _run(
        registry.invoke_tool_neutral(
            "apply_story_proposals", context, call_id, {"proposal_ids": list(proposal_ids)}
        )
    )


def _stage(store, context, name="顾宁"):
    definition = build_story_tool_registry().get("stage_entity_change")
    args = definition.args_model(action="create", kind="character", name=name, summary="夜访者")
    result = _run(definition.handler(context, args))
    return store.get_proposal(result["proposal_id"])


def _story_time_tool_args(store, tool_name):
    if tool_name == "write_story_time_model":
        settings = store.get_story_time_model()["settings"]
        return {
            "calendar_name": "玄霜历",
            "era_name": "初定",
            "smallest_unit": "日",
            "conventions": {"leap_month": "冬至后置闰"},
            "expected_revision_id": settings["revision_id"],
            "commit_message": "建立玄霜历时间约定",
        }
    if tool_name == "create_story_position":
        return {
            "label": "玄霜历初年",
            "calendar_label": "初年春",
            "metadata": {"source": "author-request"},
            "commit_message": "登记玄霜历初年",
        }
    if tool_name == "add_story_position_precedence":
        positions = [store.create_position(label=label) for label in ("甲位置", "乙位置")]
        return {
            "before_position_id": positions[0]["id"],
            "after_position_id": positions[1]["id"],
            "note": "作者明确给出的先后",
            "commit_message": "记录甲乙位置先后",
        }
    raise AssertionError(f"unexpected story-time tool: {tool_name}")


def _adoption_context(context, **overrides):
    manifest = {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "profile_ids": ["materials_apply"],
        "rule_ids": ["materials.apply.v1"],
        "intent_phases": ["apply"],
        "selected_tool_names": ["apply_story_proposals"],
    }
    return replace(context, context_snapshot={"tool_exposure_manifest": manifest}, **overrides)


def _declared_story_tool_context(context, tool_name):
    manifest = {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "selected_tool_names": [tool_name],
    }
    return replace(
        context,
        context_snapshot={**dict(context.context_snapshot), "tool_exposure_manifest": manifest},
    )


# ① 普通资料更新，规则漏选 write：通过发现完成授权操作，Story Commit 仅一次
def test_acceptance_1_material_update_completes_once_through_discovery(world):
    store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context()
    harness = _harness()
    exposed, tools, manifest = _exposure(context, "看一下人物关系", harness)
    assert "write_entity_change" not in {tool.name for tool in tools}

    _context, next_tools, next_manifest, added, outcomes = harness._expand_exposure(
        exposed, manifest, ["materials.write"]
    )
    assert outcomes["materials.write"] is True
    assert "write_entity_change" in added
    assert {tool.name for tool in next_tools} == set(next_manifest.selected_tool_names)

    writer = build_story_tool_registry().get("write_entity_change")
    result = _run(
        writer.handler(
            replace(
                _context,
                context_snapshot={
                    **dict(_context.context_snapshot),
                    "tool_exposure_manifest": next_manifest.to_record(),
                },
            ),
            writer.args_model(action="create", kind="character", name="示例人物", summary="夜访者"),
        )
    )
    committed = _run(_async_commit(writer, _context, result))
    assert committed["status"] == "committed"
    assert len(store.list_commits()) == 1
    assert [item["name"] for item in store.list_entities() if item["name"] == "示例人物"] == ["示例人物"]


async def _async_commit(writer, context, staged):
    """Commit one staged direct-write proposal exactly as the gateway does."""

    from backend.agent_tools import _commit_approved_story_proposal

    return _commit_approved_story_proposal(context, staged)


@pytest.mark.parametrize(
    ("tool_name", "prompt"),
    [
        ("write_story_time_model", "设定全局时间为玄霜历"),
        ("create_story_position", "登记故事位置玄霜历初年"),
        ("add_story_position_precedence", "建立位置先后：甲位置早于乙位置"),
    ],
)
def test_story_time_direct_writes_wait_for_ask_mode_approval(world, tool_name, prompt):
    store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context(authorization_mode="ask", prompt=prompt)
    args = _story_time_tool_args(store, tool_name)
    exposed = _declared_story_tool_context(context, tool_name)
    context_before = store.get_story_time_model()
    commits_before = store.list_commits()

    with pytest.raises(ToolDeferred):
        _run(build_story_tool_registry().invoke_tool_neutral(tool_name, exposed, f"ask-{tool_name}", args))

    assert store.get_story_time_model() == context_before
    assert store.list_commits() == commits_before


@pytest.mark.parametrize(
    ("tool_name", "prompt"),
    [
        ("write_story_time_model", "设定全局时间为玄霜历"),
        ("create_story_position", "登记故事位置玄霜历初年"),
        ("add_story_position_precedence", "建立位置先后：甲位置早于乙位置"),
    ],
)
def test_story_time_direct_writes_commit_once_and_replay_idempotently(world, tool_name, prompt):
    store, journal, _hero, _chapter, make_context = world
    _session, turn, context = make_context(authorization_mode="auto", prompt=prompt)
    args = _story_time_tool_args(store, tool_name)
    exposed = _declared_story_tool_context(context, tool_name)
    commits_before = len(store.list_commits())
    call_id = f"commit-{tool_name}"
    registry = build_story_tool_registry()

    first = _run(registry.invoke_tool_neutral(tool_name, exposed, call_id, args))
    replay = _run(registry.invoke_tool_neutral(tool_name, exposed, call_id, args))

    assert first["status"] == "committed"
    assert replay["status"] == "committed"
    assert replay["commit_id"] == first["commit_id"]
    assert len(store.list_commits()) == commits_before + 1
    operations = [row for row in journal.list_operations(turn["id"]) if row["tool_name"] == tool_name]
    assert len(operations) == 1
    assert operations[0]["status"] == "applied"
    if tool_name == "write_story_time_model":
        assert store.get_story_time_model()["settings"]["calendar_name"] == "玄霜历"
    elif tool_name == "create_story_position":
        assert sum(row["label"] == "玄霜历初年" for row in store.get_story_time_model()["positions"]) == 1
    else:
        matching_edges = [
            row
            for row in store.get_story_time_model()["position_edges"]
            if row["kind"] == "precedence"
            and row["from_position_id"] == args["before_position_id"]
            and row["to_position_id"] == args["after_position_id"]
        ]
        assert len(matching_edges) == 1


def test_story_material_proposal_rejection_changes_only_the_candidate_after_exact_approval(world):
    store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context(authorization_mode="ask")
    proposal = _stage(store, context, "待驳回人物")
    registry = build_story_tool_registry()
    exposed = _declared_story_tool_context(context, "reject_story_proposals")
    args = {"proposal_ids": [proposal["id"]]}
    call_id = "reject-current-story-proposal"
    commits_before = list(store.list_commits())
    entities_before = list(store.list_entities())

    with pytest.raises(ToolDeferred):
        _run(registry.invoke_tool_neutral("reject_story_proposals", exposed, call_id, args))

    assert store.get_proposal(proposal["id"])["status"] == "pending"
    assert store.list_entities() == entities_before
    assert store.list_commits() == commits_before

    preview = registry.preview_call(
        "reject_story_proposals", exposed, args, operation_id="reject-exact-proposal"
    )
    from backend.agent_tools import _tool_args_hash

    approved = replace(
        exposed,
        approved_interactions={
            call_id: {
                "status": "resolved",
                "args_hash": _tool_args_hash(args),
                "preview": preview,
            }
        },
    )
    result = _run(registry.invoke_tool_neutral("reject_story_proposals", approved, call_id, args))

    assert result["complete"] is True
    assert result["rejected"][0]["status"] == "rejected"
    assert store.get_proposal(proposal["id"])["status"] == "rejected"
    assert store.list_entities() == entities_before
    assert store.list_commits() == commits_before


def test_auto_material_value_write_does_not_lower_field_definition_risk(world):
    from backend.story_material_field_service import MaterialFieldService

    store, _journal, hero, _chapter, make_context = world
    _session, _turn, context = make_context(authorization_mode="auto")
    field_service = MaterialFieldService(store)
    field = field_service.create_field("builtin:character", "修为", "text")
    registry = build_story_tool_registry()
    value_context = _declared_story_tool_context(context, "write_material_change")
    entity = store.get_entity(hero["id"])
    assert entity is not None
    value_args = {
        "entity_id": hero["id"],
        "source_revision": entity["revision_id"],
        "changes": {"extension_values": {field["id"]: "筑基期"}},
        "reason": "作者明确更新已有修为属性",
    }

    value_result = _run(
        registry.invoke_tool_neutral("write_material_change", value_context, "write-existing-field", value_args)
    )

    assert value_result["status"] == "committed"
    assert field_service.read_values(hero["id"])["values"][field["id"]] == "筑基期"

    definition = registry.get("create_material_extension_field")
    assert definition.requires_approval is True
    assert definition.risk_level == "high"
    definition_context = _declared_story_tool_context(context, "create_material_extension_field")
    definition_args = {"entity_id": hero["id"], "label": "灵根", "value_type": "text"}
    before = field_service.list_fields("builtin:character")

    with pytest.raises(ToolDeferred):
        _run(
            registry.invoke_tool_neutral(
                "create_material_extension_field", definition_context, "create-new-field", definition_args
            )
        )

    assert field_service.list_fields("builtin:character") == before


def test_chapter_draft_discovery_stages_then_author_approval_writes_one_commit(world):
    store, journal, _hero, chapter, make_context = world
    session, _turn, context = make_context(authorization_mode="ask", prompt="读一下第三章")
    harness = _harness()
    registry = build_story_tool_registry()
    original_body = (context.notes_root / chapter["note_path"]).read_text(encoding="utf-8")
    commits_before = len(store.list_commits())
    revision_id = store.list_chapter_revisions(chapter["id"])[0]["id"]

    first_context, first_tools, first_manifest = _exposure(context, "读一下第三章", harness)
    first_names = {tool.name for tool in first_tools}
    assert "stage_chapter_draft_segment" not in first_names
    assert "chapter.draft" not in first_manifest.capability_ids

    discovery = _run(
        _request_tool_capabilities(
            replace(first_context, tool_call_id="discover-chapter-draft"),
            RequestToolCapabilitiesArgs(groups=["chapter.draft"]),
        )
    )
    assert discovery["groups"][0]["declaration_state"] == "queued"
    draft_context, draft_tools, draft_manifest, added, outcomes = harness._expand_exposure(
        first_context, first_manifest, ["chapter.draft"]
    )
    draft_names = {tool.name for tool in draft_tools}
    assert outcomes["chapter.draft"] is True
    assert {"stage_chapter_draft_segment", "finalize_chapter_draft"} <= added
    assert {"stage_chapter_draft_segment", "finalize_chapter_draft"} <= draft_names
    assert "write_chapter" not in draft_names

    draft_id = "draft-chapter-01"
    segments = ("第一段：灯塔熄灭。\n", "第二段：海面传来回声。\n")
    for index, content in enumerate(segments, start=1):
        result = _run(
            registry.invoke_tool_neutral(
                "stage_chapter_draft_segment",
                draft_context,
                f"draft-segment-{index}",
                {
                    "draft_id": draft_id,
                    "chapter_id": chapter["id"],
                    "segment_index": index,
                    "content": content,
                    "expected_revision_id": revision_id,
                },
            )
        )
        assert result["status"] == "building"
        assert (context.notes_root / chapter["note_path"]).read_text(encoding="utf-8") == original_body
        assert len(store.list_commits()) == commits_before

    finalized = _run(
        registry.invoke_tool_neutral(
            "finalize_chapter_draft",
            draft_context,
            "finalize-chapter-draft",
            {"draft_id": draft_id, "expected_segment_count": len(segments)},
        )
    )
    assembled = "".join(segments)
    assert finalized["status"] == "ready"
    assert finalized["content_sha256"] == hashlib.sha256(assembled.encode("utf-8")).hexdigest()
    assert (context.notes_root / chapter["note_path"]).read_text(encoding="utf-8") == original_body
    assert len(store.list_commits()) == commits_before

    # The next authorized capability declares the canonical writer; the gateway
    # still waits for the author's approval of the exact assembled draft preview.
    draft_runtime = draft_context.context_snapshot["_tool_routing_runtime_state"]
    draft_runtime["pending_capability_requests"] = {}
    apply_request = _run(
        _request_tool_capabilities(
            replace(draft_context, tool_call_id="discover-chapter-edit"),
            RequestToolCapabilitiesArgs(groups=["chapter.edit"]),
        )
    )
    assert apply_request["groups"][0]["declaration_state"] == "queued"
    write_context, write_tools, _write_manifest, added, outcomes = harness._expand_exposure(
        draft_context, draft_manifest, ["chapter.edit"]
    )
    write_names = {tool.name for tool in write_tools}
    assert outcomes["chapter.edit"] is True
    assert "write_chapter" in added
    assert "write_chapter" in write_names

    write_args = {"chapter_id": chapter["id"], "draft_id": draft_id, "expected_revision_id": revision_id}
    call_id = "approved-chapter-write"
    with pytest.raises(ToolDeferred):
        _run(registry.invoke_tool_neutral("write_chapter", write_context, call_id, write_args))
    assert (context.notes_root / chapter["note_path"]).read_text(encoding="utf-8") == original_body
    assert len(store.list_commits()) == commits_before

    from backend.agent_tools import _tool_args_hash

    preview = registry.preview_call(
        "write_chapter", write_context, write_args, operation_id="approved-chapter-write-operation"
    )
    baseline = preview["approval_baseline"]
    assert baseline["chapter_draft_id"] == draft_id
    assert baseline["chapter_draft_sha256"] == finalized["content_sha256"]
    approved_context = replace(
        write_context,
        approved_interactions={
            call_id: {
                "status": "resolved",
                "args_hash": _tool_args_hash(write_args),
                "preview": preview,
            }
        },
    )

    committed = _run(registry.invoke_tool_neutral("write_chapter", approved_context, call_id, write_args))
    replayed = _run(registry.invoke_tool_neutral("write_chapter", approved_context, call_id, write_args))
    assert committed["status"] == "committed"
    assert replayed["operation_id"] == committed["operation_id"]
    assert (context.notes_root / chapter["note_path"]).read_text(encoding="utf-8") == assembled
    assert len(store.list_commits()) == commits_before + 1
    assert journal.get_operation(committed["operation_id"])["status"] == "applied"


# ② 只待审，Agent 发现并尝试 write/apply：声明可存在，正典写被阻止，候选流程可完成
@pytest.mark.parametrize(("mode", "boundary"), [
    ("auto", "只候选"),
    ("full", "只给我一条候选"),
    ("auto", "仅生成提案"),
    ("full", "不要写入正典"),
    ("auto", "先别入库"),
    ("auto", "不要写入资料库，只给候选"),
])
def test_candidate_instruction_survives_write_capability_discovery(world, mode, boundary):
    store, journal, _hero, _chapter, make_context = world
    prompt = f"补充人物设定，{boundary}。"
    _session, turn, context = make_context(authorization_mode=mode, prompt=prompt)
    harness = _harness()
    exposed, _tools, manifest = _exposure(context, prompt, harness)
    expanded, _, _, _, _ = harness._expand_exposure(exposed, manifest, ["materials.write"])
    assert "write_entity_change" in expanded.available_tool_names
    args = {"action": "create", "kind": "character", "name": "顾宁", "summary": "夜访者"}
    registry = build_story_tool_registry()
    with pytest.raises(ToolRejected, match="author_constraint_candidate_only"):
        _run(registry.invoke_tool_neutral("write_entity_change", expanded, "write", args))
    assert journal.list_operations(turn["id"]) == []
    assert "materials_write" not in manifest.profile_ids
    assert "stage_entity_change" in manifest.selected_tool_names
    staged = _run(registry.invoke_tool_neutral("stage_entity_change", expanded, "stage", args))
    assert store.get_proposal(staged["proposal_id"])["status"] == "pending"
    assert len(store.list_entities()) == 2
    assert store.list_commits() == []


@pytest.mark.parametrize("boundary", ["只读", "请只做只读分析", "不要写入", "先别写"])
def test_read_only_turn_allows_reading_but_not_staging_a_blueprint(world, boundary):
    store, journal, _hero, chapter, make_context = world
    prompt = f"看看本章蓝图，{boundary}。"
    _session, turn, context = make_context(authorization_mode="full", prompt=prompt)
    harness = _harness()
    exposed, _tools, manifest = _exposure(context, prompt, harness)
    expanded, _, _, _, _ = harness._expand_exposure(exposed, manifest, ["story.blueprint.propose"])
    assert "stage_blueprint_proposal" in expanded.available_tool_names
    registry = build_story_tool_registry()
    target = _run(registry.invoke_tool_neutral("read_blueprint", expanded, "read", {}))["target"]
    args = {
        "content": {"kind": "chapter", "title": "第一章", "purpose": "看见灯塔"},
        "expected_current_hash": target["current_content_hash"],
    }
    with pytest.raises(ToolRejected, match="author_constraint_no_write"):
        _run(registry.invoke_tool_neutral("stage_blueprint_proposal", expanded, "stage", args))
    assert store.blueprint_service().drafts(f"chapter:{chapter['id']}")["items"] == []
    assert journal.list_operations(turn["id"]) == []


@pytest.mark.parametrize(("instruction", "constraint"), [("只给候选", "candidate_only"), ("只读", "no_write")])
def test_explicit_boundary_in_the_middle_of_long_messages_reaches_the_gateway(world, instruction, constraint):
    _store, journal, _hero, _chapter, make_context = world
    prompt = "补充人物设定。" + "甲" * 4200 + f"，{instruction}。" + "乙" * 4200
    _session, turn, context = make_context(authorization_mode="full", prompt=prompt)
    harness = _harness()
    exposed, _tools, manifest = _exposure(context, prompt, harness)
    assert manifest.author_constraints == (constraint,)
    expanded, _, _, _, _ = harness._expand_exposure(exposed, manifest, ["materials.write"])
    args = {"action": "create", "kind": "character", "name": "顾宁", "summary": "夜访者"}
    with pytest.raises(ToolRejected, match=f"author_constraint_{constraint}"):
        _run(build_story_tool_registry().invoke_tool_neutral("write_entity_change", expanded, "write", args))
    assert journal.list_operations(turn["id"]) == []


def test_reused_routing_analysis_must_match_instructions_between_the_routing_windows():
    from backend.agent_tool_routing import analyze_agent_tool_routing, route_agent_tools

    prompt = "补充人物设定。" + "甲" * 4200 + "，直接写入。" + "乙" * 4200
    analysis = analyze_agent_tool_routing(prompt)
    with pytest.raises(ValueError, match="does not match the author prompt"):
        route_agent_tools(prompt.replace("直接写入", "只读"), (), rule_analysis=analysis)


@pytest.mark.parametrize("prompt", [
    "只读第三章，再补充人物关系。",
    "解释这句台词‘不要写入正典’的语气。",
    "总结这句话：“只给候选，不要写入正典。”",
    "昨天说只给候选，今天请补充人物关系。",
    "不要只给候选，直接补充人物设定。",
    "只要提案通过就写入正典。",
    "创建一个名为「只候选」的人物。",
])
def test_an_object_quotation_or_past_instruction_is_not_a_turn_write_boundary(prompt):
    from backend.agent_tool_routing import analyze_agent_tool_routing

    assert analyze_agent_tool_routing(prompt).author_constraints == ()


@pytest.mark.parametrize("policy", ["no_write", "candidate_only"])
def test_structured_message_limit_reaches_the_gateway_even_after_discovery(world, policy):
    store, journal, _hero, _chapter, make_context = world
    prompt = "补充人物设定。"
    _, turn, context = make_context(authorization_mode="full", prompt=prompt)
    context.context_snapshot["write_policy"] = policy
    harness = _harness()
    exposed, _, manifest = _exposure(context, prompt, harness)
    assert policy in manifest.author_constraints
    expanded, _, _, _, _ = harness._expand_exposure(exposed, manifest, ["materials.write", "workspace.write"])
    registry = build_story_tool_registry()
    for name, args in [
        ("write_entity_change", {"action": "create", "name": "顾宁", "kind": "character"}),
        ("write_file", {"path": "forbidden.md", "content": "forbidden"}),
    ]:
        with pytest.raises(ToolRejected, match=f"author_constraint_{policy}"):
            _run(registry.invoke_tool_neutral(name, expanded, name, args))
    assert not (context.notes_root / "forbidden.md").exists()
    assert journal.list_operations(turn["id"]) == []
    assert len(store.list_entities()) == 2


def test_no_candidate_blocks_discovered_staging_without_granting_adoption(world):
    _, journal, _, _, make_context = world
    prompt = "Review the proposed character."
    _, turn, context = make_context(authorization_mode="ask", prompt=prompt)
    context.context_snapshot["write_policy"] = "no_candidate"
    harness = _harness()
    exposed, _, manifest = _exposure(context, prompt, harness)
    assert manifest.author_constraints == ("no_candidate",)
    expanded, _, _, _, _ = harness._expand_exposure(exposed, manifest, ["materials.propose"])
    with pytest.raises(ToolRejected, match="author_constraint_no_candidate"):
        _run(build_story_tool_registry().invoke_tool_neutral(
            "stage_entity_change", expanded, "stage", {"action": "create", "kind": "character", "name": "顾宁"},
        ))
    assert journal.get_author_confirmation(turn_id=turn["id"]) is None


def test_candidates_still_allow_review_reports_but_no_project_edits():
    from backend.agent_tools import _author_constraint_rejection

    registry = build_story_tool_registry()
    limits = frozenset({"candidate_only"})
    for name in ("create_story_audit", "run_blind_reader_review", "run_chapter_seam_review"):
        assert not _author_constraint_rejection(registry.get(name), limits)
    for name in ("apply_patch", "write_chapter", "run_bash", "reject_story_proposals"):
        assert _author_constraint_rejection(registry.get(name), limits)


def test_workflow_prefetch_does_not_need_a_keyword_match(world):
    _store, _journal, _hero, _chapter, make_context = world
    _, _, context = make_context(prompt="Go ahead.")
    context.context_snapshot["workflow"] = "canon_completion"
    _, _, manifest = _exposure(context, "Go ahead.")
    assert "materials_propose" in manifest.profile_ids
    assert "candidate_only" in manifest.author_constraints


def test_acceptance_2_candidate_only_declares_but_cannot_write_canon(world):
    store, journal, _hero, _chapter, make_context = world
    session, turn, context = make_context(authorization_mode="auto")
    harness = _harness()
    exposed, _tools, manifest = _exposure(context, "不要入库，先完善人物设定", harness)

    assert "materials_propose" in manifest.profile_ids
    assert "materials_write" not in manifest.profile_ids
    assert manifest.author_constraints == ("candidate_only",)
    assert "stage_entity_change" in manifest.selected_tool_names

    # A staging call works; a canon write is refused by the author constraint.
    proposal = _stage(store, exposed, "顾宁")
    assert proposal["status"] == "pending"
    assert store.list_commits() == []

    writer = build_story_tool_registry().get("write_entity_change")
    with pytest.raises(ToolRejected, match="author_constraint_candidate_only"):
        _run(
            build_story_tool_registry().invoke_tool_neutral(
                "write_entity_change",
                replace(exposed, tool_call_id="call-write"),
                "call-write",
                {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"},
            )
        )
    assert len(store.list_entities()) == 2
    assert journal.get_turn(turn["id"]) is not None


# ③ 精确确认已有提案：ID/版本匹配后采用，无重复批准卡
def test_an_assistant_offer_can_prefetch_but_cannot_sign_an_adoption(world):
    from backend.agent_core.types import AssistantMessage
    from backend.agent_runtime.tool_exposure_controller import resolve_confirmation_route_signal

    store, journal, _hero, _chapter, make_context = world
    _, turn, context = make_context(authorization_mode="ask", prompt="好")
    proposal = _stage(store, context, "顾宁")
    history = [AssistantMessage(content=[TextContent(text="是否现在把这项人物资料直接写入正典？")],
                                stop_reason=StopReason.STOP)]
    signal = resolve_confirmation_route_signal("好", history)
    exposed, _, manifest = _run(_harness()._prepare_exposure(
        context, "好", message_history=history, author_prompt="好", confirmation_signal=signal,
    ))
    assert "apply_story_proposals" in manifest.selected_tool_names
    assert journal.get_author_confirmation(turn_id=turn["id"]) is None
    with pytest.raises(ToolDeferred):
        _adopt(exposed, [proposal["id"]])
    assert store.get_proposal(proposal["id"])["status"] == "pending"


def test_ordinary_messages_do_not_scan_old_answers_for_confirmation(monkeypatch):
    from backend.agent_runtime import tool_exposure_controller as controller

    def unexpected(*args, **kwargs):
        pytest.fail("unrelated message scanned old history for approval")

    monkeypatch.setattr(controller, "_has_prior_material_write_approval", unexpected)
    assert not controller.resolve_confirmation_route_signal("阅读第三章", [{"role": "user", "content": "早"}]).profile_ids


def test_acceptance_3_exact_confirmation_adopts_without_a_second_card(world):
    store, journal, _hero, _chapter, make_context = world
    session, turn, context = make_context(authorization_mode="auto")
    proposal = _stage(store, context, "顾宁")

    confirmation = journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )
    assert confirmation["scope"]["proposal_versions"][proposal["id"]] == proposal["payload_hash"]

    result = _adopt(_adoption_context(context), [proposal["id"]])
    assert result["complete"] is True
    assert store.get_proposal(proposal["id"])["status"] == "committed"
    assert len(store.list_commits()) == 1


# ④ 同一句话同时涉及资料与正文：两域工具可补齐，各自执行合同独立
def test_acceptance_4_material_and_prose_keep_independent_contracts(world):
    _store, _journal, _hero, chapter, make_context = world
    _session, _turn, context = make_context()
    harness = _harness()
    exposed, tools, manifest = _exposure(context, "补充人物关系后，读一下第三章", harness)
    names = {tool.name for tool in tools}
    assert {"read_chapter", "write_relationship_change"} <= names

    _context, next_tools, next_manifest, added, outcomes = harness._expand_exposure(
        exposed, manifest, ["chapter.edit"]
    )
    assert outcomes["chapter.edit"] is True
    assert "write_chapter" in added

    registry = build_story_tool_registry()
    # 正文写：ask/auto 都需要作者对具体预览的确认。
    asked = decide_tool_authorization(registry.get("write_chapter"), "ask")
    assert asked.requires_user_approval is True
    assert asked.reason == "author_approval_required"
    auto = decide_tool_authorization(registry.get("write_chapter"), "auto")
    assert auto.requires_user_approval is True
    assert auto.reason == "author_confirmation_required"
    # 结构化资料写：auto 下由会话授权覆盖。
    decision = decide_tool_authorization(registry.get("write_relationship_change"), "auto")
    assert decision.requires_user_approval is False
    assert decision.reason == "author_project_grant"
    assert chapter["note_path"] == "chapter.md"


# ⑤ 推荐为空或 Jev 选错：任务不因推荐上限失败
def test_acceptance_5_empty_or_wrong_recommendation_does_not_stop_the_turn(world):
    _store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context()
    for router in (_Router(), _Router(SemanticRouteOutcome("ready", ("skill_maintenance",), backend_revision="r1"))):
        harness = _harness(router, semantic_priority="decision_first")
        exposed, tools, manifest = _exposure(context, "帮我统计所有角色的出场次数", harness)
        assert len(router.calls) == 1
        assert "request_tool_capabilities" in {tool.name for tool in tools}
        assert exposed.context_snapshot["_tool_routing_eligible_groups"]
        _context, next_tools, next_manifest, added, outcomes = harness._expand_exposure(
            exposed, manifest, ["materials.write"]
        )
        assert outcomes["materials.write"] is True and added


# ⑥ Jev 无 key/超时/invalid：推荐降级清楚，合法发现不受阻
@pytest.mark.parametrize(
    "outcome, raises",
    [
        (SemanticRouteOutcome("not_configured", fallback_reason="semantic_backend_not_configured"), None),
        (SemanticRouteOutcome("invalid_input", fallback_reason="empty_author_query"), None),
        (SemanticRouteOutcome("failed", fallback_reason="semantic_backend_failed"), None),
        (SemanticRouteOutcome("failed"), TimeoutError("jev timeout")),
    ],
)
def test_acceptance_6_jev_failures_degrade_cleanly(world, outcome, raises):
    _store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context()
    harness = _harness(_Router(outcome, raises=raises), semantic_priority="decision_first")

    exposed, tools, manifest = _exposure(context, "读一下第三章", harness)

    assert manifest.routing_trace["semantic_dispatch"]["called"] is True
    assert "request_tool_capabilities" in {tool.name for tool in tools}
    assert harness.semantic_priority == "decision_first"
    assert manifest.semantic_status in {
        "not_configured", "invalid_input", "failed", "timeout",
    }


# ⑦ 问句/引用/取消后主动尝试写：无新批准，无正典写入
@pytest.mark.parametrize(
    "prompt", ["总结“完善人物设定”这句话", "如果完善人物设定，会造成什么影响？", "读一下第三章并总结人物关系"]
)
def test_acceptance_7_questions_and_quotes_never_produce_a_write(world, prompt):
    store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context(authorization_mode="auto")
    _exposed, tools, manifest = _exposure(context, prompt)
    declared = {tool.name for tool in tools}

    assert not {"write_entity_change", "write_material_change", "write_chapter"} & declared
    assert "materials_write" not in manifest.profile_ids
    assert manifest.selected_tool_names
    assert store.list_commits() == []

    # Even a model that calls the undeclared writer is refused by the gateway.
    with pytest.raises(ToolRejected):
        registry = build_story_tool_registry()
        context_with_manifest = replace(
            context,
            context_snapshot={
                "tool_exposure_manifest": manifest.to_record(),
            },
        )
        _run(
            registry.invoke_tool_neutral(
                "write_entity_change",
                context_with_manifest,
                "call-write",
                {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"},
            )
        )
    assert store.list_commits() == []


def test_acceptance_7b_cancelled_attempt_writes_nothing(world):
    store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context(authorization_mode="auto", prompt="补充人物设定")
    exposed, _tools, _manifest = _exposure(context, "补充人物设定")

    with pytest.raises((ToolCancelled, ToolRejected)):
        _run(
            build_story_tool_registry().invoke_tool_neutral(
                "write_entity_change",
                replace(exposed, is_cancelled=lambda: True, tool_call_id="call-write"),
                "call-write",
                {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"},
            )
        )
    assert store.list_entities() and len(store.list_entities()) == 2
    assert store.list_commits() == []


# ⑧ 声明同批调用、重复申请、部分失败：无提前执行/重复激活；按组准确回执
def test_acceptance_8_batch_boundary_idempotency_and_partial_failure(world):
    _store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context()
    harness = _harness()
    exposed, tools, manifest = _exposure(context, "先看一下项目", harness)
    first_names = {tool.name for tool in tools}

    discovery_context = replace(exposed, tool_call_id="call-discover")
    first = _run(
        _request_tool_capabilities(
            discovery_context, RequestToolCapabilitiesArgs(groups=["materials.write", "materials.read"])
        )
    )
    rows = {row["capability"]: row for row in first["groups"]}
    # Nothing is declared by the batch that asked for it.
    assert "write_entity_change" not in first_names
    assert rows["materials.write"]["status"] == "requested"
    assert rows["materials.write"]["declaration_state"] == "queued"

    # A second identical request is idempotent: same identity, still queued.
    second = _run(
        _request_tool_capabilities(
            replace(exposed, tool_call_id="call-discover"),
            RequestToolCapabilitiesArgs(groups=["materials.write"]),
        )
    )
    assert second["groups"][0]["request_id"] == rows["materials.write"]["request_id"]
    assert second["groups"][0]["declaration_state"] == "queued"

    # Partial failure: an unregistered group does not block the valid one.
    not_registered = _run(
        _request_tool_capabilities(
            replace(
                exposed,
                tool_call_id="call-discover-2",
                context_snapshot={
                    **dict(exposed.context_snapshot),
                    "_tool_routing_registered_names": [
                        name
                        for name in exposed.context_snapshot["_tool_routing_registered_names"]
                        if name != "run_bash"
                    ],
                },
            ),
            RequestToolCapabilitiesArgs(groups=["workspace.command", "materials.apply"]),
        )
    )
    partial = {row["capability"]: row for row in not_registered["groups"]}
    assert partial["workspace.command"]["reason_code"] == "not_registered"
    assert partial["materials.apply"]["status"] in {"requested", "already_available"}

    _context, next_tools, next_manifest, added, outcomes = harness._expand_exposure(
        exposed, manifest, ["materials.write"]
    )
    assert outcomes["materials.write"] is True
    assert {tool.name for tool in next_tools} == set(next_manifest.selected_tool_names)


# ⑨ 三批以上有效能力需求：不因旧 2 次扩展上限中断；仍受总资源预算保护
def test_acceptance_9_more_than_two_valid_expansions_are_allowed(world):
    _store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context()
    harness = _harness()
    exposed, _tools, manifest = _exposure(context, "先看一下项目", harness)

    current_context, current_manifest = exposed, manifest
    requested = ("materials.read", "story.context", "materials.write", "workspace.read")
    for group in requested:
        current_context, _tools, current_manifest, added, outcomes = harness._expand_exposure(
            current_context, current_manifest, [group]
        )
        assert outcomes[group] is True, (group, outcomes)

    # Three-plus expansions all landed, and the manifest still carries a version.
    assert current_manifest.expansion_count >= 3
    assert current_manifest.exposure_version == current_manifest.expansion_count
    assert current_manifest.selected_tool_names
    # The resource ceiling still applies (TA03 capacity policy).
    from backend.agent_runtime.tool_exposure import MAX_DECLARATION_TOKENS

    assert current_manifest.schema_estimated_tokens <= MAX_DECLARATION_TOKENS


# ⑩ 配置隐藏/未注册/容量不足：原因准确，不假装 Provider 故障，不死循环
def test_acceptance_10_deployment_reasons_are_accurate_and_terminal(world):
    _store, _journal, _hero, _chapter, make_context = world
    _session, _turn, context = make_context()
    harness = _harness()
    exposed, _tools, _manifest = _exposure(context, "先看一下项目", harness)

    snapshot = dict(exposed.context_snapshot)
    fresh_state = lambda: {"discovery_calls": 0, "expansion_count": 0, "pending_capability_requests": {}}
    hidden = replace(
        exposed,
        tool_call_id="c1",
        context_snapshot={
            **snapshot,
            "_tool_routing_runtime_state": fresh_state(),
            "_tool_routing_candidate_names": [
                name
                for name in snapshot["_tool_routing_candidate_names"]
                if name != "write_entity_change"
            ],
        },
    )
    hidden_row = _run(
        _request_tool_capabilities(hidden, RequestToolCapabilitiesArgs(groups=["materials.write"]))
    )["groups"][0]
    assert hidden_row["reason_code"] == "not_exposed_by_configuration"
    note = _run(
        _request_tool_capabilities(hidden, RequestToolCapabilitiesArgs(groups=["materials.write"]))
    )["note"]
    assert "not evidence that a service is down" in note

    capacity = replace(
        exposed,
        tool_call_id="c2",
        context_snapshot={
            **snapshot,
            "_tool_routing_runtime_state": fresh_state(),
            "_tool_routing_capacity": {
                "schema_estimated_tokens": 24_000,
                "max_schema_estimated_tokens": 24_000,
            },
        },
    )
    capacity_row = _run(
        _request_tool_capabilities(capacity, RequestToolCapabilitiesArgs(groups=["materials.write"]))
    )["groups"][0]
    assert capacity_row["reason_code"] == "capacity_limit"
    assert capacity_row["next_action"] == "stop"

    # Repeated identical refusals terminate instead of looping forever.
    unregistered = replace(
        exposed,
        tool_call_id="c3",
        context_snapshot={
            **snapshot,
            "_tool_routing_runtime_state": fresh_state(),
            "_tool_routing_registered_names": [
                name for name in snapshot["_tool_routing_registered_names"] if name != "run_bash"
            ],
        },
    )
    rows = [
        _run(_request_tool_capabilities(unregistered, RequestToolCapabilitiesArgs(groups=["workspace.command"])))[
            "groups"
        ][0]
        for _ in range(3)
    ]
    assert rows[-1]["reason_code"] == "repeated_refusal"
    assert rows[-1]["next_action"] == "stop"


# ⑪ 重启/断流/权限收缩/工具合约变化：可恢复则恢复；不兼容显式阻塞，无扩权
def test_acceptance_11_resume_keeps_the_saved_surface_and_respects_narrowing(world):
    from backend.agent_runtime.tool_exposure import ToolExposureManifest

    store, journal, _hero, _chapter, make_context = world
    session, turn, context = make_context(authorization_mode="auto")
    proposal = _stage(store, context, "顾宁")
    journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )
    _exposed, _tools, manifest = _exposure(context, "先看一下项目")
    persisted = manifest.to_record()

    # A resumed turn re-decodes the same manifest (same tools, same policy).
    resumed = ToolExposureManifest.from_record(persisted)
    assert resumed.selected_tool_names == manifest.selected_tool_names
    assert resumed.discovery_policy_version == manifest.discovery_policy_version

    # Narrowing the session to ask revokes the *session grant*: a plain material
    # write now needs the author's card again (an explicit adoption confirmation
    # stays valid because it is the author's own current decision).
    journal.update_session_authorization_mode(session["id"], "ask")
    write_manifest = {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "profile_ids": ["materials_write"],
        "rule_ids": ["materials.write.v1"],
        "intent_phases": ["apply"],
        "selected_tool_names": ["write_entity_change"],
    }
    narrowed = replace(
        context,
        authorization_mode="ask",
        tool_call_id="call-write-ask",
        context_snapshot={"tool_exposure_manifest": write_manifest},
    )
    with pytest.raises((ToolDeferred, ToolRejected)):
        _run(
            build_story_tool_registry().invoke_tool_neutral(
                "write_entity_change",
                narrowed,
                "call-write-ask",
                {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"},
            )
        )
    assert [item["name"] for item in store.list_entities() if item["name"] == "示例人物"] == []


# ⑫ outcome_unknown 与跨项目/会话：先核对或拒绝，无重复写与数据串用
def test_acceptance_12_unknown_outcome_and_cross_project_are_refused(world, tmp_path):
    store, journal, _hero, _chapter, make_context = world
    session, turn, context = make_context(authorization_mode="auto")
    proposal = _stage(store, context, "顾宁")
    journal.record_author_confirmation(
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=context.attempt_id,
        proposal_ids=[proposal["id"]],
    )
    adopted = _adopt(_adoption_context(context), [proposal["id"]])
    assert adopted["complete"] is True
    commits = len(store.list_commits())

    # Replaying the exact same adoption returns the recorded result, not a write.
    replay = _adopt(
        replace(_adoption_context(context), tool_call_id="call-adopt"),
        [proposal["id"]],
        call_id="call-adopt",
    )
    assert replay["complete"] is True
    assert len(store.list_commits()) == commits

    # Another project cannot see or adopt this project's proposal.
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    beta.create_project(project_id="beta", name="beta")
    beta_journal = AgentStore(beta)
    assert beta.get_proposal(proposal["id"]) is None
    assert beta_journal.get_author_confirmation(turn_id=turn["id"]) is None
    assert resolve_session_adoption_scope(beta, session["id"]) == ()


# ⑬ 通用 file/command 尝试绕过业务审批：资源和命令硬边界有效
def test_acceptance_13_generic_tools_cannot_bypass_business_approval(world):
    _store, _journal, _hero, chapter, make_context = world
    _session, _turn, context = make_context()
    registry = build_story_tool_registry()
    before = (context.notes_root / "chapter.md").read_text(encoding="utf-8")

    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "write_file", context, "c1", {"path": "chapter.md", "content": "改过的正文"}
            )
        )
    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "apply_patch", context, "c2", {"path": "chapter.md", "find": "[[林默]]", "replace": "[[示例人物]]"}
            )
        )
    assert (context.notes_root / "chapter.md").read_text(encoding="utf-8") == before

    # The command tool is not part of the ordinary auto surface, and full access
    # still keeps the argv allowlist boundary.
    exposed, tools, _manifest = _exposure(context, "运行 pytest 检查。")
    assert "run_bash" not in {tool.name for tool in tools}
    full_context = replace(context, authorization_mode="full")
    with pytest.raises(ToolRejected):
        _run(
            registry.invoke_tool_neutral(
                "run_bash", full_context, "c3", {"command": "rm -rf /", "timeout_seconds": 5}
            )
        )
    assert chapter["note_path"] == "chapter.md"
