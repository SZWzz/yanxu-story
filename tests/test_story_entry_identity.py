"""Plan A · Task 1：纯分配器的趟次、复制身份、歧义与所有权边界。

修订计划 §1.1/§1.2 与 §3 Task 1。这些用例只碰纯函数：没有 vault、没有 store、没有文件。
`pos()` 是位置键格式的唯一出处。
"""

from backend.story_entry_identity import assign_entries_to_records


def pos(index: int) -> str:
    return f"position:entities:人物.md:{index}"


def entry(name: str, *, key: str, marker: tuple[str, str] | None = None, kind: str = "character"):
    row = {"name": name, "kind": kind, "source_entry_key": key}
    if marker:
        row["marker"] = {"kind": marker[0], "id": marker[1]}
    return row


def record(name: str, *, key: str, record_id: str, kind: str = "character"):
    return {"id": record_id, "name": name, "kind": kind, "key": key}


def assign(entries, records, *, owned=None):
    owned_ids = {row["id"] for row in records} if owned is None else set(owned)
    return assign_entries_to_records(
        entries,
        records,
        owned_record_ids=frozenset(owned_ids),
        record_type="entity",
        stored_key=lambda row: row["key"],
        entry_natural_key=lambda row: (row["kind"], row["name"]),
        record_natural_key=lambda row: (row["kind"], row["name"]),
    )


def kept(decision, entries, records):
    """{条目名: 记录 id}，便于断言"身份跟谁走"。"""

    return {entries[i]["name"]: records[r]["id"] for i, r in sorted(decision.matched.items())}


# ── §1.2 趟次 ──────────────────────────────────────────────────────────────
def test_rename_plus_insert_has_no_executable_create_or_delete():
    """修订计划给出的判据：歧义时连 created/stale 都必须是空的。"""

    entries = [
        entry("戊", key=pos(0)),
        entry("丁", key=pos(1)),
        entry("乙", key=pos(2)),
    ]
    records = [
        record("甲", key=pos(0), record_id="ent_a"),
        record("乙", key=pos(1), record_id="ent_b"),
    ]
    decision = assign(entries, records, owned={"ent_a", "ent_b"})

    assert decision.matched == {2: 1}
    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision


def test_insert_at_top_creates_only_the_new_entry():
    entries = [entry("丁", key=pos(0)), entry("甲", key=pos(1)), entry("乙", key=pos(2))]
    records = [record("甲", key=pos(0), record_id="ent_a"), record("乙", key=pos(1), record_id="ent_b")]

    decision = assign(entries, records)

    assert kept(decision, entries, records) == {"甲": "ent_a", "乙": "ent_b"}
    assert decision.created == [0]
    assert decision.stale == []
    assert decision.needs_decision == []


def test_move_within_one_save_keeps_every_identity():
    entries = [entry("乙", key=pos(0)), entry("丙", key=pos(1)), entry("甲", key=pos(2))]
    records = [
        record("甲", key=pos(0), record_id="ent_a"),
        record("乙", key=pos(1), record_id="ent_b"),
        record("丙", key=pos(2), record_id="ent_c"),
    ]

    decision = assign(entries, records)

    assert kept(decision, entries, records) == {"甲": "ent_a", "乙": "ent_b", "丙": "ent_c"}
    assert decision.created == [] and decision.stale == [] and decision.needs_decision == []


def test_clean_rename_keeps_the_same_record():
    entries = [entry("丁", key=pos(0))]
    records = [record("甲", key=pos(0), record_id="ent_a")]

    decision = assign(entries, records)

    assert decision.matched == {0: 0}
    assert decision.created == [] and decision.stale == [] and decision.needs_decision == []


def test_rename_and_move_is_frozen_because_the_position_key_moved():
    entries = [entry("丁", key=pos(5))]
    records = [record("甲", key=pos(0), record_id="ent_a")]

    decision = assign(entries, records)

    assert decision.matched == {}
    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision[0]["reason"] == "one_record_lost_its_name"


def test_pure_delete_returns_the_stale_candidate_without_touching_the_rest():
    entries = [entry("乙", key=pos(0)), entry("丙", key=pos(1))]
    records = [
        record("甲", key=pos(0), record_id="ent_a"),
        record("乙", key=pos(1), record_id="ent_b"),
        record("丙", key=pos(2), record_id="ent_c"),
    ]

    decision = assign(entries, records)

    assert kept(decision, entries, records) == {"乙": "ent_b", "丙": "ent_c"}
    assert decision.stale == [0]
    assert decision.created == [] and decision.needs_decision == []


# ── §1.2 规则 1/2/3：marker、复制、未知 ────────────────────────────────────
def test_marked_record_survives_a_rename():
    entries = [entry("甲甲", key="entity:ent_a", marker=("entity", "ent_a"))]
    records = [record("甲", key="entity:ent_a", record_id="ent_a")]

    decision = assign(entries, records)

    assert decision.matched == {0: 0}
    assert decision.created == [] and decision.stale == [] and decision.needs_decision == []


def test_a_marked_record_survives_replaced_metadata():
    """作者把 metadata 换掉了（来源键为空）⇒ marker 仍要认领，不许新建第二条。"""

    entries = [entry("甲", key="entity:ent_a", marker=("entity", "ent_a"))]
    records = [record("甲", key="", record_id="ent_a")]

    decision = assign(entries, records, owned=set())

    assert decision.matched == {0: 0}
    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision == []


def test_a_copy_claims_its_own_record_and_never_the_original():
    entries = [
        entry("甲", key="entity:ent_a", marker=("entity", "ent_a")),
        entry("甲副本", key="entity:ent_a:copy:2", marker=("entity", "ent_a")),
    ]
    records = [
        record("甲", key="entity:ent_a", record_id="ent_a"),
        record("甲", key="entity:ent_a:copy:2", record_id="ent_copy"),
    ]

    decision = assign(entries, records)

    assert kept(decision, entries, records) == {"甲": "ent_a", "甲副本": "ent_copy"}
    assert decision.created == [] and decision.stale == [] and decision.needs_decision == []


def test_two_copies_claim_their_own_records_simultaneously():
    entries = [
        entry("甲副本二", key="entity:ent_a:copy:2", marker=("entity", "ent_a")),
        entry("甲副本三", key="entity:ent_a:copy:3", marker=("entity", "ent_a")),
    ]
    records = [
        record("甲", key="entity:ent_a", record_id="ent_a"),
        record("甲", key="entity:ent_a:copy:2", record_id="ent_copy_2"),
        record("甲", key="entity:ent_a:copy:3", record_id="ent_copy_3"),
    ]

    decision = assign(entries, records)

    assert kept(decision, entries, records) == {"甲副本二": "ent_copy_2", "甲副本三": "ent_copy_3"}
    assert decision.needs_decision == []


def test_a_marker_without_a_record_is_frozen():
    entries = [entry("甲", key="entity:ent_missing", marker=("entity", "ent_missing"))]
    records = [record("乙", key=pos(0), record_id="ent_b")]

    decision = assign(entries, records)

    assert decision.matched == {}
    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision[0]["reason"] == "marker_record_missing"


def test_a_marker_of_the_wrong_type_is_frozen():
    entries = [entry("甲", key="thread:thread_a", marker=("thread", "thread_a"))]
    records = [record("甲", key=pos(0), record_id="ent_a")]

    decision = assign(entries, records)

    assert decision.matched == {}
    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision[0]["reason"] == "marker_type_mismatch"


def test_two_blocks_claiming_the_same_record_are_frozen():
    entries = [
        entry("甲", key="entity:ent_a", marker=("entity", "ent_a")),
        entry("甲二", key="entity:ent_a", marker=("entity", "ent_a")),
    ]
    records = [record("甲", key="entity:ent_a", record_id="ent_a")]

    decision = assign(entries, records)

    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision[0]["reason"] == "record_claimed_twice"


# ── §1.2 规则 5：同名按数值位置 ────────────────────────────────────────────
def test_duplicate_names_pair_by_numeric_position_not_lexicographic():
    """`:10` 必须排在 `:2` 之后 —— 字符串字典序会把它排在前面。"""

    entries = [entry("丙", key=pos(0)), entry("丙", key=pos(1))]
    records = [
        record("丙", key=pos(10), record_id="ent_ten"),
        record("丙", key=pos(2), record_id="ent_two"),
    ]

    decision = assign(entries, records)

    assert decision.matched == {0: 1, 1: 0}
    assert decision.created == [] and decision.stale == []
    assert any("duplicate" in warning for warning in decision.warnings)


# ── §1.1/§1.2 规则 8：所有权边界 ───────────────────────────────────────────
def test_records_outside_the_owned_set_are_neither_matched_nor_stale():
    entries = [entry("甲", key=pos(0))]
    records = [record("甲", key=pos(0), record_id="ent_other_document")]

    decision = assign(entries, records, owned=set())

    assert decision.matched == {}
    assert decision.created == [0]
    assert decision.stale == []
    assert decision.needs_decision == []


def test_a_record_without_a_source_key_is_warned_and_never_cleaned():
    """来源不全的存量记录：报审查，不进清场；同时它无法证明身份 ⇒ 模块冻结。"""

    entries = [entry("乙", key=pos(0))]
    records = [record("甲", key="", record_id="ent_legacy")]

    decision = assign(entries, records, owned={"ent_legacy"})

    assert decision.stale == []
    assert any("source key" in warning for warning in decision.warnings)
    assert decision.needs_decision
    assert decision.created == []
