"""Plan B Task 3 的起手：稳定 ID 派生与回执的公开白名单投影。

协调器与持久回执都要用到这两块纯逻辑：

* receipt ID 必须**稳定**（同一父操作重试得到同一个），且**不能**把 project/document/operation
  这些不受限的用户标识直接拼进对外可见的字符串（§1.3 规则 1）；promotion ID 由它派生，
  这样"同一次作者保存只允许一次子写入"可以靠 ID 本身表达。
* 回执对外只能是白名单投影：内部字段（正文、字节指纹、调试对象）一律不外发（§1.2 的公开 DTO）。
"""

from backend.story_save_receipts import (
    promotion_id_for,
    project_public_receipt,
    story_rule_receipt_id,
)


def test_receipt_id_is_stable_and_does_not_expose_raw_identifiers():
    first = story_rule_receipt_id("proj-alpha", "doc_1", "op_9")

    assert first == story_rule_receipt_id("proj-alpha", "doc_1", "op_9")
    assert first.startswith("story-rule-receipt:")
    for raw in ("proj-alpha", "doc_1", "op_9"):
        assert raw not in first


def test_receipt_id_separates_projects_documents_and_operations():
    base = story_rule_receipt_id("a", "doc", "op")

    assert base != story_rule_receipt_id("b", "doc", "op")
    assert base != story_rule_receipt_id("a", "doc2", "op")
    assert base != story_rule_receipt_id("a", "doc", "op2")


def test_promotion_id_is_derived_from_the_receipt_id():
    receipt_id = story_rule_receipt_id("p", "d", "o")
    promotion_id = promotion_id_for(receipt_id)

    assert promotion_id.startswith("story-marker:")
    assert promotion_id == promotion_id_for(receipt_id)
    assert promotion_id != promotion_id_for(story_rule_receipt_id("p", "d", "o2"))


def test_public_receipt_keeps_the_whitelist_and_drops_internals():
    receipt = {
        "status": "synced",
        "receipt_id": "story-rule-receipt:x",
        "author_operation_id": "op",
        "trigger_module": "entities",
        "needs_decision": [],
        "warnings": ["w"],
        "promotion": {
            "documents": {
                "人物.md": {
                    "document_id": "doc_1",
                    "promotion_id": "story-marker:y",
                    "status": "applied",
                    "source_fingerprint": "fp1",
                    "content_fingerprint": "fp2",
                    "edits": [{"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"}],
                    "source_content": "作者正文不该外发",
                    "byte_fingerprint": "bytes",
                }
            },
            "skipped": [],
        },
        "internal_debug": {"secret": "不该外发"},
    }

    public = project_public_receipt(receipt)

    assert public["status"] == "synced"
    assert public["receipt_id"] == "story-rule-receipt:x"
    assert public["trigger_module"] == "entities"
    document = public["promotion"]["documents"]["人物.md"]
    assert document["edits"] == [{"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"}]
    assert "source_content" not in document
    assert "byte_fingerprint" not in document
    assert "internal_debug" not in public
    assert "不该外发" not in repr(public)


from backend.story_save_receipts import promotion_decision


def test_promotion_starts_only_on_the_parent_snapshot():
    assert promotion_decision(
        receipt_state="none", current_text="甲", saved_snapshot="甲", plan_bytes=10, budget_bytes=100
    ) == "start"
    assert promotion_decision(
        receipt_state="none", current_text="甲改", saved_snapshot="甲", plan_bytes=10, budget_bytes=100
    ) == "source_mismatch"
    assert promotion_decision(
        receipt_state="none", current_text="甲", saved_snapshot=None, plan_bytes=10, budget_bytes=100
    ) == "source_mismatch"


def test_an_oversized_plan_is_refused_before_anything_is_written():
    assert promotion_decision(
        receipt_state="none", current_text="甲", saved_snapshot="甲", plan_bytes=101, budget_bytes=100
    ) == "receipt_too_large"


def test_a_persisted_intent_stays_visible_pending():
    for state in ("intent", "running"):
        assert promotion_decision(
            receipt_state=state, current_text="甲", saved_snapshot="甲", plan_bytes=1, budget_bytes=100
        ) == "pending"


def test_an_applied_receipt_is_replayed_not_recomputed():
    assert promotion_decision(
        receipt_state="applied",
        current_text="完全不同的正文",
        saved_snapshot=None,
        plan_bytes=10**9,
        budget_bytes=1,
    ) == "replay"


def test_unknown_only_recovers_with_complete_child_evidence():
    assert promotion_decision(
        receipt_state="unknown",
        child_operation_state="applied",
        child_result_complete=True,
        current_text="甲",
        saved_snapshot="甲",
        plan_bytes=1,
        budget_bytes=100,
    ) == "replay"
    assert promotion_decision(
        receipt_state="unknown",
        child_operation_state="applied",
        child_result_complete=False,
        current_text="甲",
        saved_snapshot="甲",
        plan_bytes=1,
        budget_bytes=100,
    ) == "outcome_unknown"
    assert promotion_decision(
        receipt_state="unknown",
        child_operation_state="running",
        current_text="甲",
        saved_snapshot="甲",
        plan_bytes=1,
        budget_bytes=100,
    ) == "outcome_unknown"


from types import SimpleNamespace

from backend.story_save_receipts import bound_entries_from_applied, collection_for_record_type


def test_record_types_map_to_their_parsed_collections():
    assert collection_for_record_type("entity", "world") == "world"
    assert collection_for_record_type("entity", "entities") == "entities"
    assert collection_for_record_type("relationship", "relations") == "relationships"
    assert collection_for_record_type("fact", "relations") == "facts"
    assert collection_for_record_type("thread", "threads") == "threads"
    assert collection_for_record_type("nonsense", "relations") is None


def test_bound_entries_use_the_receipt_index_and_carry_the_real_record_id():
    entries = {
        "entities": [{"name": "甲", "source_line": 4}, {"name": "乙", "source_line": 7}],
    }
    applied = [
        SimpleNamespace(entry_index=1, record_type="entity", record_id="ent_b", action="created"),
        SimpleNamespace(entry_index=0, record_type="entity", record_id="ent_a", action="updated"),
    ]

    bound = bound_entries_from_applied(applied, entries, module="entities")

    assert [(item.record_id, item.entry_index, item.entry["name"]) for item in bound] == [
        ("ent_b", 1, "乙"),
        ("ent_a", 0, "甲"),
    ]
    assert all(item.collection == "entities" and item.record_type == "entity" for item in bound)


def test_out_of_range_or_unknown_entries_are_skipped_not_guessed():
    entries = {"entities": [{"name": "甲"}]}
    applied = [
        SimpleNamespace(entry_index=5, record_type="entity", record_id="ent_x", action="created"),
        SimpleNamespace(entry_index=0, record_type="nonsense", record_id="x", action="created"),
        SimpleNamespace(entry_index=0, record_type="entity", record_id="", action="created"),
        SimpleNamespace(entry_index=0, record_type="entity", record_id="ent_a", action="unchanged"),
    ]

    bound = bound_entries_from_applied(applied, entries, module="entities")

    assert [(item.record_id, item.entry_index) for item in bound] == [("ent_a", 0)]


def test_world_entries_land_in_the_world_collection():
    entries = {"world": [{"name": "雾港", "source_line": 4}]}
    applied = [SimpleNamespace(entry_index=0, record_type="entity", record_id="ent_w", action="created")]

    bound = bound_entries_from_applied(applied, entries, module="world")

    assert [(item.collection, item.record_id) for item in bound] == [("world", "ent_w")]


from backend.story_marker_promotion import DocumentPromotionPlan
from backend.story_save_receipts import bounded_promotion_payload, plan_bytes


def _plan(*, source_content: str = "作者正文", edits=(), bindings=()):
    return DocumentPromotionPlan(
        module="entities",
        path="人物.md",
        project_id="p",
        source_content=source_content,
        source_fingerprint="fp-source",
        byte_fingerprint="fp-bytes",
        edits=tuple(edits),
        expected_bindings=tuple(bindings),
    )


def test_the_persisted_payload_never_carries_the_document_body():
    plan = _plan(
        source_content="很长很长的作者正文" * 50,
        edits=({"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"},),
        bindings=({"collection": "entities", "entry_index": 0, "record_id": "ent_a"},),
    )

    payload = bounded_promotion_payload(plan)

    assert "source_content" not in payload
    assert "很长很长的作者正文" not in repr(payload)
    assert payload["edits"] == [{"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"}]
    assert payload["expected_bindings"] == [
        {"collection": "entities", "entry_index": 0, "record_id": "ent_a"}
    ]
    assert payload["source_fingerprint"] == "fp-source" and payload["byte_fingerprint"] == "fp-bytes"


def test_the_budget_measures_the_plan_not_the_document():
    edits = ({"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"},)

    tiny = _plan(source_content="x", edits=edits)
    huge = _plan(source_content="x" * 200_000, edits=edits)

    # 与正文大小**无关**：同一份计划、正文差 20 万字符，预算口径完全一样。
    assert plan_bytes(tiny) == plan_bytes(huge)
    assert plan_bytes(tiny) == len(
        __import__("json").dumps(bounded_promotion_payload(tiny), ensure_ascii=False).encode("utf-8")
    )
    assert plan_bytes(tiny) < 400


def test_an_oversized_plan_is_reported_through_the_decision_core():
    plan = _plan(edits=tuple({"line": i, "text": "<!-- storyide:entity:ent_%d -->\n" % i} for i in range(200)))

    assert plan_bytes(plan) > 1024
    assert promotion_decision(
        receipt_state="none",
        current_text="作者正文",
        saved_snapshot="作者正文",
        plan_bytes=plan_bytes(plan),
        budget_bytes=1024,
    ) == "receipt_too_large"


def test_a_legacy_operation_is_told_the_protocol_does_not_exist():
    """旧 operation（没有 receipt 版本声明）必须明确 legacy_receipt_unavailable，且**优先于**其它分支。"""

    assert promotion_decision(
        receipt_state="none",
        current_text="甲",
        saved_snapshot="甲",
        plan_bytes=1,
        budget_bytes=100,
        receipt_protocol_version=None,
    ) == "legacy_receipt_unavailable"
    # 即使调用方硬塞一个 applied，也不许假装回执存在
    assert promotion_decision(
        receipt_state="applied",
        current_text="甲",
        saved_snapshot="甲",
        plan_bytes=1,
        budget_bytes=100,
        receipt_protocol_version=None,
    ) == "legacy_receipt_unavailable"
    # 新协议（默认）行为不变
    assert promotion_decision(
        receipt_state="applied",
        current_text="甲",
        saved_snapshot="甲",
        plan_bytes=1,
        budget_bytes=100,
    ) == "replay"


from backend.story_save_receipts import expected_binding_problems


from backend.story_marker_promotion import BoundRuleEntry


def _binding(collection, entry_index, record_type, record_id):
    return BoundRuleEntry(collection, entry_index, {"name": "x"}, record_type, record_id)


def test_matching_bindings_produce_no_problems():
    expected = [{"collection": "entities", "entry_index": 0, "record_type": "entity", "record_id": "ent_a"}]
    actual = [_binding("entities", 0, "entity", "ent_a")]

    assert expected_binding_problems(expected, actual) == []


def test_equal_counts_with_different_identities_are_still_refused():
    """两个下标都对得上、条数也相同，但指向的记录不同 —— 这正是"只比条目数"会漏掉的错位。"""

    expected = [
        {"collection": "entities", "entry_index": 0, "record_type": "entity", "record_id": "ent_a"},
        {"collection": "entities", "entry_index": 1, "record_type": "entity", "record_id": "ent_b"},
    ]
    actual = [
        _binding("entities", 0, "entity", "ent_b"),
        _binding("entities", 1, "entity", "ent_a"),
    ]

    problems = expected_binding_problems(expected, actual)

    assert len(problems) == 4  # 两条 missing + 两条 unexpected
    assert any(item.startswith("binding_missing:") for item in problems)
    assert any(item.startswith("binding_unexpected:") for item in problems)


def test_missing_and_unexpected_bindings_are_reported_by_name():
    expected = [{"collection": "entities", "entry_index": 0, "record_type": "entity", "record_id": "ent_a"}]
    actual = [_binding("entities", 0, "entity", "ent_a"), _binding("entities", 1, "entity", "ent_b")]

    assert expected_binding_problems(expected, actual) == [
        "binding_unexpected: entities[1] -> entity:ent_b"
    ]
    assert expected_binding_problems(actual, expected) == [
        "binding_missing: entities[1] -> entity:ent_b"
    ]


def test_duplicates_on_either_side_are_refused():
    duplicate = [
        {"collection": "entities", "entry_index": 0, "record_type": "entity", "record_id": "ent_a"},
        {"collection": "entities", "entry_index": 0, "record_type": "entity", "record_id": "ent_a"},
    ]

    problems = expected_binding_problems(duplicate, [_binding("entities", 0, "entity", "ent_a")])

    assert problems == ["binding_duplicate: expected:entities[0]"]


from backend.story_save_receipts import build_rule_save_receipt


def test_built_receipt_has_the_public_shape_and_keeps_its_semantics_through_projection():
    receipt = build_rule_save_receipt(
        project_id="p",
        document_id="doc_1",
        author_operation_id="op_1",
        trigger_module="entities",
        warnings=["w"],
        promotion_documents={
            "人物.md": {
                "document_id": "doc_1",
                "status": "applied",
                "source_fingerprint": "fp1",
                "content_fingerprint": "fp2",
                "edits": [{"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"}],
                "source_content": "正文只留在内部回执里",
                "byte_fingerprint": "bytes",
            }
        },
    )

    public = project_public_receipt(receipt)

    assert public["status"] == "synced"
    assert public["trigger_module"] == "entities"
    assert public["warnings"] == ["w"]
    assert public["receipt_id"] == receipt["receipt_id"]
    document = public["promotion"]["documents"]["人物.md"]
    assert document["edits"][0]["line"] == 5
    assert "source_content" not in document and "byte_fingerprint" not in document
    assert "正文只留在内部回执里" not in repr(public)


def test_promotion_id_is_always_derived_from_the_receipt_id():
    receipt = build_rule_save_receipt(
        project_id="p",
        document_id="doc_1",
        author_operation_id="op_1",
        trigger_module="entities",
        promotion_documents={"人物.md": {"promotion_id": "调用方自带的必须被覆盖"}},
    )

    document = receipt["promotion"]["documents"]["人物.md"]

    assert document["promotion_id"] == promotion_id_for(receipt["receipt_id"])
    assert document["promotion_id"] != "调用方自带的必须被覆盖"


def test_blocked_dependency_is_only_present_when_given():
    plain = build_rule_save_receipt(
        project_id="p", document_id="d", author_operation_id="o", trigger_module="threads"
    )
    blocked = build_rule_save_receipt(
        project_id="p",
        document_id="d",
        author_operation_id="o",
        trigger_module="threads",
        status="blocked_dependency",
        blocked_dependency="entities",
    )

    assert "blocked_dependency" not in plain
    assert "promotion" not in plain  # 没有 promotion 时不留空壳
    assert blocked["blocked_dependency"] == "entities"
    assert blocked["status"] == "blocked_dependency"
