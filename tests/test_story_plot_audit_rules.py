"""P7. A reviewer sees this version's selected route and has no write authority."""

from copy import deepcopy
import json

import pytest

from backend.story_plot_audit_rules import (
    audit_scope,
    auto_repair,
    needs_review,
    parse_review,
    review_prompt,
    review_roles,
)
from backend.story_plot_rules import validate


def graph(count=3):
    ids = [f"s{i + 1}" for i in range(count)]
    content = validate(
        None,
        {
            "nodes": [{"id": key, "title": f"渡口 {key}"} for key in ids],
            "routes": [{"id": "r", "title": "主线", "node_ids": ids}],
            "selected_route_id": "r",
            "edges": [],
        },
    )
    return {**content, "revision": 2, "source": {"kind": "adopted", "note_path": "私有路径"}}


def edge(a, b, kind="cause"):
    return {"id": f"e{a}-{b}", "from": f"s{a}", "to": f"s{b}", "route_id": "r", "kind": kind, "reason": "线索"}


def issue(nid="s1", **extra):
    return {
        "node_id": nid,
        "severity": "high",
        "message": "提前知道船号",
        "suggestion": "先查看票根",
        "patch": {"action": "核对票根"},
        **extra,
    }


def test_local_scope_covers_direct_neighbors_and_transitive_causes_without_leaking_other_routes():
    before = graph(9)
    before["routes"].append({"id": "other", "title": "分支", "node_ids": ["s9", "s4"]})
    before["routes"][0]["node_ids"].pop()
    before["edges"] = [edge(1, 2), edge(2, 4), edge(4, 6, "echo"), edge(6, 8)]
    assert audit_scope(before) == [f"s{i}" for i in range(1, 9)]
    after = deepcopy(before)
    after["revision"] += 1
    after["nodes"][8]["title"] = "没有选用"
    after["nodes"][2]["locked"] = True
    after["nodes"][2]["modified_by"] = "author"
    assert audit_scope(after, before) == []
    after["nodes"][3]["goal"] = "追船"
    assert audit_scope(after, before) == ["s1", "s2", "s3", "s4", "s5", "s6", "s8"]
    after["selected_route_id"] = "other"
    assert audit_scope(after, before) == ["s9", "s4"]


def test_reordering_removing_and_rebinding_affect_old_and_new_boundaries():
    before = graph(8)
    after = deepcopy(before)
    order = after["routes"][0]["node_ids"]
    order.insert(5, order.pop(2))
    assert audit_scope(after, before) == ["s2", "s4", "s6", "s3", "s7"]
    order.remove("s3")
    assert audit_scope(after, before) == ["s2", "s4"]
    after["source"]["kind"] = "proposal"
    assert audit_scope(after, before) == order
    before["edges"].append(edge(1, 8))
    after = deepcopy(before)
    after["edges"].clear()
    assert {"s1", "s8"} <= set(audit_scope(after, before))


def test_sibling_cause_does_not_expand_local_review_backwards_from_a_common_outcome():
    before = graph(8)
    before["edges"] = [edge(1, 4), edge(8, 4)]
    after = deepcopy(before)
    after["nodes"][0]["title"] = "早班船"
    assert audit_scope(after, before) == ["s1", "s2", "s4"]


def test_risk_controls_auto_mode_and_assigns_complementary_roles():
    short = graph()
    scope = audit_scope(short)
    assert not needs_review(short, scope)
    assert review_roles(short, scope) == ["logic"]
    prompt = review_prompt(short, scope, "logic", ["logic"], {"handoff": "只剩一张票"})
    assert all(k in prompt for k in ("因果", "人物", "节奏", "只剩一张票", "只读", "issues"))
    short["nodes"][1]["knowledge_delta"] = "得知船号"
    assert needs_review(short, scope)
    assert review_roles(short, scope) == ["logic", "continuity"]
    specialist = review_prompt(short, scope, "continuity", review_roles(short, scope), {})
    assert "只读工具" in specialist and "转派" in specialist and "得知船号" in specialist
    medium = graph(4)
    assert needs_review(medium, audit_scope(medium))
    assert review_roles(medium, audit_scope(medium)) == ["logic", "continuity"]
    assert review_roles(graph(6), audit_scope(graph(6))) == ["logic", "continuity", "pacing"]
    assert not needs_review(graph(6), [])
    assert not review_roles(graph(6), [])


@pytest.mark.parametrize("role", ["logic", "continuity", "pacing"])
def test_reviewers_write_concrete_editor_notes_for_the_author(role):
    g = graph(6)
    scope = audit_scope(g)
    prompt = review_prompt(g, scope, role, review_roles(g, scope), {})
    instructions, data = prompt.rsplit("\n", 1)
    assert all(word in instructions for word in ("小说编辑", "作者", "读者", "具体改法", "不重复", "不编造"))
    assert all(word in instructions for word in ("ID", "字段名", "工具名", "术语", "检查过程"))
    # The example demonstrates a reader's question and an actionable edit.
    # It must still be a valid finding once the caller supplies a real scene ID.
    example, _ = json.JSONDecoder().raw_decode(instructions[instructions.index('{"node_id"') :])
    assert "？" in example["message"] and "拆信" in example["suggestion"]
    example["node_id"] = json.loads(data)["nodes"][0]["id"]
    findings = parse_review(json.dumps({"issues": [example]}), g, scope, role)
    assert findings == [dict(example, role=role)]


def test_generalist_editor_instructions_leave_room_for_full_scene_and_evidence_budgets():
    g = graph()
    instructions, _ = review_prompt(g, audit_scope(g), "logic", ["logic"], {}).rsplit("\n", 1)
    assert len(instructions) + len('\n,"evidence":') + 11_000 + 4_000 <= 16_000


def test_prompt_only_includes_approved_evidence_and_scoped_nodes_with_explicit_size_bound():
    g = graph(64)
    for node in g["nodes"]:
        node["action"] = "查看船票" * 180
    g["nodes"][3]["title"] = "范围之外"
    evidence = {"blueprint": "寻找妹妹", "previous": "渡口" * 9000}
    prompt = review_prompt(g, ["s1", "s2"], "logic", ["logic"], evidence)
    assert "范围之外" not in prompt and "私有路径" not in prompt
    assert "寻找妹妹" in prompt and "s1" in prompt
    prompt = review_prompt(g, audit_scope(g), "logic", ["logic", "continuity", "pacing"], evidence)
    assert len(prompt) <= 16_000 and "s64" in prompt and "节选" in prompt
    with pytest.raises(ValueError):
        review_prompt(g, ["missing"], "logic", ["logic"], evidence)


def test_dense_plot_keeps_all_scene_ids_and_joins_but_cannot_replace_partial_context():
    g = graph(64)
    for node in g["nodes"]:
        node.update(action="查看船票" * 40, goal="寻找妹妹" * 20, outcome="登船" * 40, obstacle="没钱" * 20)
    g["edges"] = [edge(i, i + 1) for i in range(1, 64)]
    scope = audit_scope(g)
    evidence = {"handoff": "前一章" * 2000}
    prompt = review_prompt(g, scope, "logic", review_roles(g, scope), evidence)
    data = json.loads(prompt.splitlines()[-1])
    assert len(prompt) <= 16_000 and "节选" in prompt
    assert {n["id"] for n in data["nodes"]} == set(scope) and len(data["edges"]) == 63
    assert auto_repair(g, [issue()], scope) is None


def test_findings_are_attributed_by_host_and_checked_against_scope_and_route():
    g = graph()
    output = json.dumps({"issues": [issue()]}, ensure_ascii=False)
    assert parse_review(output, g, ["s1"], "logic") == [issue(role="logic")]
    assert parse_review('{"issues":[]}', g, ["s1"], "logic") == []
    with pytest.raises(ValueError):
        parse_review(output, g, ["s2"], "logic")
    g["routes"][0]["node_ids"].remove("s1")
    with pytest.raises(ValueError):
        parse_review(output, g, ["s1"], "logic")


@pytest.mark.parametrize("blank", ["", " \t\n"])
def test_blank_optional_replacement_preserves_advice_but_drops_whole_patch(blank):
    g = graph()
    g["nodes"][0]["subtext"] = "作者留白"
    first = issue(patch={"action": "改写动作", "subtext": blank})
    second = issue("s2", severity="low")
    output = json.dumps({"issues": [first, second]})
    findings = parse_review(output, g, ["s1", "s2"], "logic")
    assert findings == [
        dict({k: v for k, v in first.items() if k != "patch"}, role="logic"),
        dict(second, role="logic"),
    ]
    assert auto_repair(g, findings, ["s1", "s2"]) is None


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "[]",
        '{"issues":[],"issues":[]}',
        '{"issues":[],"write":true}',
        json.dumps({"issues": [issue()] * 7}),
        '{"issues":[null]}',
        '{"issues":{}}',
        '{"issues":[]}' + " " * 16_001,
        "[" * 2000,
        {"message": " "},
        {"message": "错" * 1000},
        {"message": "\ud800"},
        {"suggestion": None},
        {"role": "pacing"},
        {"severity": ["high"]},
        {"node_id": ["s1"]},
        {"node_id": "missing"},
        {"patch": {"title": ""}},
        {"patch": {"subtext": "", "locked": ""}},
        {"patch": {"subtext": "", "action": "a" * 513}},
        {"patch": {"subtext": "", "goal": None}},
        {"patch": {"subtext": "", "title": ""}},
        {"patch": []},
        {"patch": {"goal": None}},
        {"patch": {"action": "a" * 1025}},
        {"patch": {"title": "票", "goal": "找票", "action": "捡票", "outcome": "得票"}},
        {"patch": {"title": "恶意\x00文本"}},
        {"patch": {"title": "修改", "actor_ids": ["foreign"]}},
        {"patch": {"selected_route_id": "r2"}},
        {"patch": {"locked": False}},
        {"patch": {"modified_by": "agent"}},
        {"patch": {"thread_id": "external"}},
        {"patch": {"id": "s2"}},
        {"patch": {"source_beat_id": "bad"}},
        {"patch": {"kind": "gap"}},
    ],
)
def test_invalid_output_fails_entire_review_instead_of_reporting_clean(bad):
    text = json.dumps({"issues": [issue(), issue(**bad)]}) if isinstance(bad, dict) else bad
    with pytest.raises(ValueError):
        parse_review(text, graph(), ["s1"], "logic")


def test_only_unambiguous_high_severity_agent_text_is_repaired_and_graph_is_not_mutated():
    g = graph(8)
    g["nodes"][1]["modified_by"] = "author"
    g["nodes"][2]["locked"] = True
    g["routes"].append({"id": "r2", "title": "保留的另一版", "node_ids": ["s4"]})
    findings = [issue(f"s{i}") for i in (1, 2, 3, 4, 5, 8)]
    findings.extend(
        [issue("s5", patch={"action": "先登船"}), issue("s6", severity="medium"), issue("s7", severity="low")]
    )
    original = deepcopy(g)
    result = auto_repair(g, findings, audit_scope(g)[:-1])
    assert g == original
    validated = validate(None, result, g)
    assert validated["nodes"][0] == {**g["nodes"][0], "action": "核对票根"}
    assert validated["nodes"][1:] == g["nodes"][1:]
    assert validated["routes"] == g["routes"] and validated["edges"] == g["edges"]
    assert auto_repair(g, findings[1:], audit_scope(g)[:-1]) is None
    assert auto_repair(g, [issue(patch={"locked": "true"})], ["s1"]) is None
    assert auto_repair(g, [issue(patch={"title": "渡口 s1"})], ["s1"]) is None


def test_conflicting_reviewers_or_pending_author_decision_prevent_silent_replacement():
    g = graph()
    competing = issue(severity="medium", patch={"action": "藏好票根"})
    assert auto_repair(g, [issue(), competing], ["s1"]) is None
    assert auto_repair(g, [competing, issue()], ["s1"]) is None
    unrelated = issue(severity="low", patch={"goal": "拿到票根"})
    assert auto_repair(g, [issue(), unrelated], ["s1"])["nodes"][0] == {**g["nodes"][0], "action": "核对票根"}
    g["proposals"] = [{"reason": "另一个方案"}]
    assert auto_repair(g, [issue()], ["s1"]) is None
