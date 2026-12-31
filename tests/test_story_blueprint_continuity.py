"""Phase 1 regression tests: blueprint continuity, serial handoff, and pre-write injection."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_harness import instructions_for
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_blueprint_rules import (
    CONTINUITY_FIELD_MAX,
    CONTINUITY_ITEM_MAX,
    CONTINUITY_LIST_MAX,
    CONTINUITY_NOTE_MAX,
    CONTINUITY_TRANSITION_MODES,
    BlueprintValidationError,
    blueprint_content_hash,
    chapter_blueprint_projection,
    chapter_contract_patch,
    normalize_chapter_content,
    normalize_chapter_continuity,
)
from backend.story_continuity_hints import (
    evaluate_continuity_status,
    format_continuity_prompt,
    previous_chapter_in_sequence,
    resolve_predecessor_handoff,
)
from backend.story_state import StoryStateStore


def _make_store_with_chapters(tmp_path: Path, project_id: str = "alpha", count: int = 3):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    chapters_dir = tmp_path / "章节"
    chapters_dir.mkdir(exist_ok=True)
    chapters = []
    for idx in range(1, count + 1):
        note_path = f"章节/{idx:02d}.md"
        (tmp_path / note_path).write_text(f"# 第{idx}章\n\n正文。\n", encoding="utf-8")
        chapters.append(store.create_chapter(note_path=note_path, title=f"第{idx}章"))
    return store, chapters


def _invoke_tool(name: str, context: AgentToolContext, args: dict):
    registry = build_story_tool_registry()
    tool = registry.get(name)
    assert tool is not None, f"tool {name} not registered"
    result = tool.handler(context, tool.args_model(**args))
    return asyncio.run(result) if asyncio.iscoroutine(result) else result


def _adopt_chapter_blueprint(service, chapter_id: str, content: dict, op_prefix: str):
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content=content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current["target_ref"]["book_revision_id"],
        operation_id=f"{op_prefix}:save",
    )
    return service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=saved["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id=f"{op_prefix}:adopt",
    )


def test_normalize_chapter_continuity_validation_and_empty_omission():
    assert normalize_chapter_continuity(None) == {}
    assert normalize_chapter_continuity({}) == {}
    assert normalize_chapter_continuity({
        "entry_state": {"time_anchor": "   ", "location": "", "pov_knowledge": ["  "], "open_threads": []},
        "exit_state": {"hook": "  "},
        "inherits_from": {"chapter_id": "", "blueprint_revision_id": None, "settlement_id": "   "},
        "transition_mode": "direct",
        "transition_note": "  ",
    }) == {}

    for bad in ("not-a-dict", ["a"], 123):
        with pytest.raises(BlueprintValidationError):
            normalize_chapter_continuity(bad)

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({"transition_mode": "teleport"})

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({"transition_note": "长" * (CONTINUITY_NOTE_MAX + 1)})

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({"entry_state": {"time_anchor": "时" * (CONTINUITY_FIELD_MAX + 1)}})

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({
            "entry_state": {"open_threads": [f"线索{i}" for i in range(CONTINUITY_LIST_MAX + 1)]}
        })

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({
            "exit_state": {"pov_knowledge": ["知" * (CONTINUITY_ITEM_MAX + 1)]}
        })

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({"entry_state": "bad"})

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({"entry_state": {"pov_knowledge": "not-a-list"}})

    with pytest.raises(BlueprintValidationError):
        normalize_chapter_continuity({"inherits_from": {"chapter_id": 42}})

    normalized = normalize_chapter_continuity({
        "entry_state": {
            "time_anchor": " 雨夜三更 ",
            "location": "渡口茶棚",
            "pov_knowledge": ["沈青已拿到半枚印信", " "],
            "open_threads": ["黑衣人去向"],
            "emotional_state": "戒备",
        },
        "exit_state": {
            "time_anchor": "黎明前",
            "location": "城南码头",
            "pov_knowledge": ["确认账册被调包"],
            "open_threads": ["幕后指使者"],
            "emotional_state": "决意追查",
            "hook": "船底响起三声叩击",
        },
        "inherits_from": {"chapter_id": "ch_1", "blueprint_revision_id": "bp_1"},
        "transition_mode": "time_skip",
        "transition_note": "跳过雨夜赶路",
    })
    assert normalized["transition_mode"] == "time_skip"
    assert normalized["transition_mode"] in CONTINUITY_TRANSITION_MODES
    assert normalized["transition_note"] == "跳过雨夜赶路"
    assert normalized["entry_state"]["time_anchor"] == "雨夜三更"
    assert normalized["entry_state"]["pov_knowledge"] == ["沈青已拿到半枚印信"]
    assert normalized["exit_state"]["hook"] == "船底响起三声叩击"
    assert normalized["inherits_from"] == {
        "chapter_id": "ch_1",
        "blueprint_revision_id": "bp_1",
        "settlement_id": None,
    }


def test_legacy_chapter_hash_invariance_and_roundtrip_projection(tmp_path):
    legacy_raw = {"title": "第1章", "purpose": "开篇", "goals": [{"id": "g1", "text": "立住悬念"}]}
    legacy = normalize_chapter_content(legacy_raw)
    empty_cont = normalize_chapter_content({
        **legacy_raw,
        "continuity": {"transition_mode": "direct", "entry_state": {"location": "   "}},
    })
    assert "continuity" not in legacy
    assert "continuity" not in empty_cont
    assert blueprint_content_hash(legacy) == blueprint_content_hash(empty_cont)

    # Tolerant projection of corrupted continuity must not 500
    projected_bad, diags = chapter_blueprint_projection({
        "id": "ch_bad",
        "title": "坏章",
        "contract": {"blueprint": {"continuity": {"transition_mode": "invalid_mode"}}},
    })
    assert "continuity" not in projected_bad
    assert any(d["code"] == "invalid_continuity" for d in diags)

    # Full save_draft -> adopt -> current round-trip
    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    service = store.blueprint_service()
    ch1 = chapters[0]
    rich_content = {
        "kind": "chapter",
        "title": "第1章",
        "purpose": "立住悬念",
        "goals": [{"id": "g1", "text": "找到半枚印信"}],
        "continuity": {
            "transition_mode": "direct",
            "entry_state": {"time_anchor": "初秋黄昏", "location": "旧码头"},
            "exit_state": {
                "time_anchor": "初秋子夜",
                "location": "渡口茶棚",
                "pov_knowledge": ["半枚青铜印信在沈青袖中"],
                "open_threads": ["账册下落"],
                "emotional_state": "警觉",
                "hook": "门外靴声停住",
            },
        },
    }
    patch = chapter_contract_patch(normalize_chapter_content(rich_content))
    assert "continuity" in patch["blueprint"]

    receipt = _adopt_chapter_blueprint(service, ch1["id"], rich_content, "roundtrip")
    current = service.current(f"chapter:{ch1['id']}")
    assert current["adopted_revision_id"] == receipt["revision_id"]
    assert current["content"]["continuity"]["exit_state"]["hook"] == "门外靴声停住"
    assert current["content"]["continuity"]["entry_state"]["location"] == "旧码头"


def test_predecessor_handoff_sequence_explicit_target_settlement_and_isolation(tmp_path):
    alpha, alpha_chs = _make_store_with_chapters(tmp_path, project_id="alpha", count=3)
    beta, beta_chs = _make_store_with_chapters(tmp_path, project_id="beta", count=1)
    ch1, ch2, ch3 = alpha_chs
    svc = alpha.blueprint_service()

    assert previous_chapter_in_sequence(alpha, ch1["id"]) is None
    assert previous_chapter_in_sequence(alpha, ch2["id"])["id"] == ch1["id"]
    assert previous_chapter_in_sequence(alpha, ch3["id"])["id"] == ch2["id"]

    # Adopt blueprint for ch1 with exit_state
    rev1 = _adopt_chapter_blueprint(
        svc,
        ch1["id"],
        {
            "kind": "chapter",
            "title": "第1章",
            "continuity": {
                "exit_state": {
                    "time_anchor": "子夜",
                    "location": "茶棚",
                    "open_threads": ["神秘字条"],
                    "hook": "灯突然灭了",
                }
            },
        },
        "ch1",
    )

    handoff_ch2 = resolve_predecessor_handoff(alpha, ch2["id"])
    assert handoff_ch2["available"] is True
    assert handoff_ch2["source_kind"] == "blueprint_exit"
    assert handoff_ch2["chapter_id"] == ch1["id"]
    assert handoff_ch2["blueprint_revision_id"] == rev1["revision_id"]
    assert handoff_ch2["explicit_target"] is False
    assert handoff_ch2["exit_state"]["location"] == "茶棚"

    # Explicit non-adjacent inherits_from from ch3 -> ch1
    handoff_ch3 = resolve_predecessor_handoff(
        alpha, ch3["id"], inherits_from={"chapter_id": ch1["id"]}
    )
    assert handoff_ch3["explicit_target"] is True
    assert handoff_ch3["chapter_id"] == ch1["id"]
    assert handoff_ch3["exit_state"]["hook"] == "灯突然灭了"

    # Settlement lookup priority: author_edited > auto_settled > blueprint_exit
    def _settlement_lookup(cid: str):
        if cid == ch1["id"]:
            return {
                "id": "settle_1",
                "origin": "author_edited",
                "actual_exit_state": {"time_anchor": "丑时", "location": "码头仓库"},
            }
        return None

    settled_handoff = resolve_predecessor_handoff(
        alpha, ch2["id"], settlement_lookup=_settlement_lookup
    )
    assert settled_handoff["available"] is True
    assert settled_handoff["source_kind"] == "author_edited"
    assert settled_handoff["settlement_id"] == "settle_1"
    assert settled_handoff["exit_state"]["location"] == "码头仓库"

    # Project isolation: beta cannot see alpha's ch1 via explicit inherits_from
    beta_handoff = resolve_predecessor_handoff(
        beta, beta_chs[0]["id"], inherits_from={"chapter_id": ch1["id"]}
    )
    assert beta_handoff["available"] is False
    assert beta_handoff["chapter_id"] is None
    assert beta_handoff["source_kind"] == "none"


def test_evaluate_continuity_status_all_states():
    no_pred = {"available": False, "chapter_id": None, "blueprint_revision_id": None, "settlement_id": None, "exit_state": None}
    assert evaluate_continuity_status({}, no_pred)["state"] == "no_predecessor"

    pred = {
        "available": True,
        "source_kind": "blueprint_exit",
        "chapter_id": "ch1",
        "chapter_title": "第1章",
        "blueprint_revision_id": "bp_v2",
        "settlement_id": None,
        "exit_state": {
            "time_anchor": "子夜",
            "location": "茶棚",
            "pov_knowledge": ["印信失踪"],
            "open_threads": ["黑衣人"],
            "emotional_state": "紧张",
            "hook": "叩门声",
        },
    }

    unlinked = evaluate_continuity_status({}, pred)
    assert unlinked["state"] == "unlinked"
    assert "上一章" in unlinked["reason"] and "章首情况" in unlinked["reason"]

    changed = evaluate_continuity_status(
        {
            "continuity": {
                "transition_mode": "direct",
                "inherits_from": {"chapter_id": "ch1", "blueprint_revision_id": "bp_v1"},
                "entry_state": {"time_anchor": "子夜", "location": "茶棚", "open_threads": ["黑衣人"]},
            }
        },
        pred,
    )
    assert changed["state"] == "predecessor_changed"
    assert changed["reason"] == "上一章的蓝图已更新，请核对本章的章首情况。"
    assert "章末安排" in changed["warnings"][0]

    pred_settled = {**pred, "source_kind": "author_edited", "settlement_id": "set_2"}
    updated = evaluate_continuity_status(
        {
            "continuity": {
                "transition_mode": "direct",
                "inherits_from": {"chapter_id": "ch1", "blueprint_revision_id": "bp_v2", "settlement_id": "set_1"},
                "entry_state": {"time_anchor": "子夜", "location": "茶棚", "open_threads": ["黑衣人"]},
            }
        },
        pred_settled,
    )
    assert updated["state"] == "settlement_updated"
    assert "上一章的章末回顾已更新" in updated["reason"]
    assert "章首情况" in updated["warnings"][0]

    jump = evaluate_continuity_status(
        {
            "continuity": {
                "transition_mode": "time_skip",
                "transition_note": "",
                "entry_state": {"time_anchor": "三日后", "location": "京城"},
            }
        },
        pred,
    )
    assert jump["state"] == "explicit_jump"
    assert jump["warnings"]

    drift = evaluate_continuity_status(
        {
            "continuity": {
                "transition_mode": "direct",
                "inherits_from": {"chapter_id": "ch1", "blueprint_revision_id": "bp_v2"},
                "entry_state": {"time_anchor": "子夜"},
            }
        },
        pred,
    )
    assert drift["state"] == "entry_drift"
    assert "章首情况" in drift["reason"]
    assert "地点、未决线索" in drift["warnings"][0]

    aligned = evaluate_continuity_status(
        {
            "continuity": {
                "transition_mode": "direct",
                "inherits_from": {"chapter_id": "ch1", "blueprint_revision_id": "bp_v2"},
                "entry_state": {"time_anchor": "子夜", "location": "茶棚", "open_threads": ["黑衣人"]},
            }
        },
        pred,
    )
    assert aligned["state"] == "aligned"


def test_continuity_hints_identify_a_selected_chapter_even_if_it_is_not_the_previous_one():
    handoff = {
        "chapter_id": "ch1",
        "chapter_title": "渡口",
        "explicit_target": True,
        "settlement_stale": True,
        "exit_state": {"time_anchor": "子夜"},
    }
    content = {"continuity": {"entry_state": {"location": "茶棚"}}}
    status = evaluate_continuity_status(content, handoff)
    assert status["state"] == "entry_drift"
    assert "渡口" in status["warnings"][0]
    assert "重新生成章末回顾" in status["warnings"][0]
    assert "时间" in status["reason"]
    assert all("上一章" not in text and "时间锚" not in text for text in [status["reason"], *status["warnings"]])


def test_draft_freshness_marks_proposal_stale_when_predecessor_blueprint_changes(tmp_path):
    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    ch1, ch2 = chapters
    svc = store.blueprint_service()

    rev1 = _adopt_chapter_blueprint(
        svc,
        ch1["id"],
        {"kind": "chapter", "title": "第1章", "continuity": {"exit_state": {"location": "旧码头"}}},
        "ch1_v1",
    )
    target2 = svc.current(f"chapter:{ch2['id']}")["target_ref"]
    staged = svc.stage_proposal(
        target_snapshot=target2,
        content={
            "kind": "chapter",
            "title": "第2章",
            "continuity": {
                "inherits_from": {
                    "chapter_id": ch1["id"],
                    "blueprint_revision_id": rev1["revision_id"],
                },
                "entry_state": {"location": "旧码头"},
            },
        },
        source={"kind": "agent_tool_call", "id": "call_1", "hash": "h1", "session_id": "s1"},
        operation_id="op:stage:ch2",
    )
    assert staged["proposal"]["freshness"]["state"] == "fresh"

    # Now revise chapter 1's adopted blueprint
    _adopt_chapter_blueprint(
        svc,
        ch1["id"],
        {"kind": "chapter", "title": "第1章", "continuity": {"exit_state": {"location": "城西酒肆"}}},
        "ch1_v2",
    )

    draft_after = svc.draft(staged["proposal"]["id"])
    assert draft_after["freshness"]["state"] == "stale"
    assert "第1章" in draft_after["freshness"]["reason"]
    assert "衔接" in draft_after["freshness"]["reason"]

    # Chapter 2 current also reports diagnostic when adopted with stale pointer
    cur2_fresh = svc.current(f"chapter:{ch2['id']}")
    assert cur2_fresh["predecessor_handoff"]["chapter_id"] == ch1["id"]
    assert cur2_fresh["predecessor_handoff"]["exit_state"]["location"] == "城西酒肆"


def test_read_blueprint_exposes_predecessor_handoff_in_chapter_bound_session_without_loosening_scope(tmp_path):
    store, chapters = _make_store_with_chapters(tmp_path, count=2)
    ch1, ch2 = chapters
    svc = store.blueprint_service()
    _adopt_chapter_blueprint(
        svc,
        ch1["id"],
        {
            "kind": "chapter",
            "title": "第1章",
            "continuity": {"exit_state": {"time_anchor": "三更", "location": "钟楼", "hook": "钟绳断裂"}},
        },
        "ch1",
    )

    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": ch2["id"]},
    )

    read = _invoke_tool("read_blueprint", ctx, {})
    assert read["scope_key"] == f"chapter:{ch2['id']}"
    assert read["predecessor_handoff"]["available"] is True
    assert read["predecessor_handoff"]["chapter_id"] == ch1["id"]
    assert read["predecessor_handoff"]["exit_state"]["location"] == "钟楼"
    assert read["continuity_status"]["state"] == "unlinked"

    # Cross-chapter direct read is STILL rejected!
    with pytest.raises(ToolRejected, match="blueprint_scope_mismatch"):
        _invoke_tool("read_blueprint", ctx, {"scope_key": f"chapter:{ch1['id']}"})


def test_format_continuity_prompt_and_agent_instructions(tmp_path):
    assert format_continuity_prompt({}, None, None) == ""
    assert format_continuity_prompt({}, {"available": False, "chapter_id": None}, None) == ""

    handoff = {
        "available": True,
        "source_kind": "blueprint_exit",
        "chapter_id": "ch1",
        "chapter_title": "第1章",
        "blueprint_revision_id": "bp_2",
        "settlement_id": None,
        "exit_state": {
            "time_anchor": "子夜",
            "location": "渡口茶棚",
            "pov_knowledge": ["已知账册被窃"],
            "open_threads": ["黑衣人逃向城南"],
            "emotional_state": "绷紧",
            "hook": "灯笼熄灭",
        },
    }
    ch_content = {
        "continuity": {
            "transition_mode": "time_skip",
            "transition_note": "一夜追击至破晓",
            "entry_state": {
                "time_anchor": "破晓",
                "location": "城南废祠",
                "pov_knowledge": ["已知账册被窃", "发现脚印中断"],
                "open_threads": ["黑衣人逃向城南"],
                "emotional_state": "疲惫但警觉",
            },
            "exit_state": {
                "hook": "神龛下传出喘息",
            },
        }
    }
    status = {"state": "predecessor_changed", "reason": "上游章节蓝图已改版。", "warnings": ["上游已变更"]}

    prompt = format_continuity_prompt(ch_content, handoff, status)
    assert "【跨章承接约束】" in prompt
    assert "时间跳跃" in prompt
    assert "一夜追击至破晓" in prompt
    assert "开篇硬约束" in prompt
    assert "城南废祠" in prompt
    assert "神龛下传出喘息" in prompt
    assert "上游章节蓝图已改版" in prompt

    store, _ = _make_store_with_chapters(tmp_path, count=1)
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "workflow": "continue_chapter",
            "chapter_continuity_prompt": prompt,
        },
    )
    instr = instructions_for(ctx)
    assert "【跨章承接约束】" in instr
    assert "城南废祠" in instr
