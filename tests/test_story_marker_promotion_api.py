"""Plan B Task 3 的起手：稳定 ID 派生与回执的公开白名单投影。

协调器与持久回执都要用到这两块纯逻辑：

* receipt ID 必须**稳定**（同一父操作重试得到同一个），且**不能**把 project/document/operation
  这些不受限的用户标识直接拼进对外可见的字符串（§1.3 规则 1）；promotion ID 由它派生，
  这样"同一次作者保存只允许一次子写入"可以靠 ID 本身表达。
* 回执对外只能是白名单投影：内部字段（正文、字节指纹、调试对象）一律不外发（§1.2 的公开 DTO）。
"""

import re
from dataclasses import asdict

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


# ════════════════════════════════════════════════════════════════════════════
# Plan B Task 3 Step 1：真实首次保存（真 vault、真 parser、真 DocumentService）
# ════════════════════════════════════════════════════════════════════════════

from backend.document_service import DocumentService
from backend.story_documents import content_fingerprint
from backend.story_record_markdown import sync_story_rule_documents
from backend.story_state import StoryStateStore
from backend.story_save_receipts import (
    coordinate_saved_rule_document,
    read_rule_save_receipt,
    story_rule_receipt_id,
)

HANDWRITTEN_PEOPLE = (
    "# 人物设定\n"           # 0
    "\n"                    # 1
    "## 人物\n"              # 2
    "\n"                    # 3
    "### 甲\n"               # 4
    "- 类型：character\n"    # 5
    "- 简介：第一个手写条目\n"  # 6
    "\n"                    # 7
    "### 乙\n"               # 8
    "- 类型：character\n"    # 9
    "- 简介：第二个手写条目\n"  # 10
)

MARKER_RE = r"^<!-- storyide:entity:(?P<id>\S+) -->$"


def make_service(vault_root, project_id="alpha"):
    store = StoryStateStore(vault_root, project_id=project_id)
    root = vault_root / project_id
    root.mkdir(parents=True, exist_ok=True)
    return DocumentService(store=store, notes_root=root), root


def write(root, relative, content):
    """夹具写出的必须是产品自己会写出的那些字节：`newline=""` + UTF-8。"""

    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="")
    return target


def read(root, relative):
    return (root / relative).read_text(encoding="utf-8")


def read_raw(root, relative):
    """逐字节读回：产品读文本会规范化换行，夹具要证明**盘上字节**没被动过。"""

    with open(root / relative, "r", encoding="utf-8", newline="") as handle:
        return handle.read()


def author_save(service, root, relative, content, *, operation_id, protocol=True):
    """一次真实的作者保存 + 一次真实的规则同步，回传协调器要吃的那个 save_result。

    `protocol=True` 时作者保存的那次 `operation_result_extra` 里带上新协议声明
    （§1.3：root rule writer 在首次作者 save 的 `operation_result_extra` 写入版本与稳定
    receipt ID）—— 快照 CAS 所需的 `applied_entries` 也一起记进 journal。
    """

    target = root / relative
    if not target.is_file():
        write(root, relative, "")
    existing = service.documents.find_by_path(relative)
    if existing is None:
        existing = service.register_document(relative)
    document_id = existing["document_id"]
    previous = service.current_fingerprint(document_id)
    extra: dict[str, object] = {}
    if protocol:
        extra = {
            "story_rule_receipt_version": 1,
            "story_rule_receipt_id": story_rule_receipt_id(
                service.store.project_id, document_id, operation_id
            ),
        }
    saved = service.save(
        document_id,
        content,
        expected_fingerprint=previous,
        operation_id=operation_id,
        author="author",
        operation_result_extra=extra,
    )
    sync = sync_story_rule_documents(root, service.store)
    if protocol:
        # 与 §1.3 的接线一致：同步结果（含 applied_entries）随同一次作者操作一起提交，
        # 因此进 journal 的必须是可 JSON 化的普通对象，而不是内存 dataclass。
        service.finish_journaled_operation(
            operation_id,
            "applied",
            result={
                **saved,
                **extra,
                "applied_entries": {
                    key: [asdict(entry) for entry in rows]
                    for key, rows in sync["applied_entries"].items()
                },
            },
        )
    return {
        **saved,
        "applied_entries": sync["applied_entries"],
        **extra,
    }


def _markers_at(text, line, expected):
    lines = text.splitlines()
    assert lines[line] == expected


def test_first_handwritten_save_writes_the_markers_that_this_save_created(tmp_path):
    """真实首次保存：磁盘上当次就有两个 marker，且 ID 与本次新建的**逐个对应**。

    ID 只从 Plan A 的 `applied_entries` 取（不按名字反查），因为"稳定性"正是这条任务的
    全部意义：marker 里必须是这次真的写进数据库的那个身份。
    """

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-first")

    receipt = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    # (a) 当次磁盘已带两个正确 marker（各自紧贴自己那条条目的上一行）
    on_disk = read(root, "人物.md")
    ids = re.findall(MARKER_RE, on_disk, flags=re.MULTILINE)
    assert len(ids) == 2
    _markers_at(on_disk, 4, f"<!-- storyide:entity:{ids[0]} -->")
    assert on_disk.splitlines()[5] == "### 甲"
    _markers_at(on_disk, 9, f"<!-- storyide:entity:{ids[1]} -->")
    assert on_disk.splitlines()[10] == "### 乙"

    # (b) 逐个对应本次新建的真实 ID（顺序与条目一致，但取值来自 applied_entries）
    applied = result["applied_entries"]["entities"]
    assert [entry.action for entry in applied] == ["created", "created"]
    assert ids == [entry.record_id for entry in applied]

    document = receipt["promotion"]["documents"]["人物.md"]
    assert document["status"] == "applied"
    assert document["promotion_id"] == promotion_id_for(receipt["receipt_id"])
    assert document["content_fingerprint"] == content_fingerprint(on_disk)

    # 记录孩子操作：下一次保存/重放都要靠它判断"是不是已经写过了"
    child = service.operation_status(document["promotion_id"])
    assert child is not None and child["status"] == "applied"


def test_a_full_body_resave_changes_nothing_and_a_deleted_marker_comes_back_with_its_id(tmp_path):
    """第二次带完整正文保存 ⇒ 无 marker 变更；手删 marker 后再保存 ⇒ 补回**原 ID**。"""

    service, root = make_service(tmp_path)
    first = coordinate_saved_rule_document(
        service,
        author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-1"),
        HANDWRITTEN_PEOPLE,
        response_mode="editor",
    )
    original = re.findall(MARKER_RE, read(root, "人物.md"), flags=re.MULTILINE)
    assert len(original) == 2
    original_edits = first["promotion"]["documents"]["人物.md"]["edits"]

    full_body = read(root, "人物.md")
    second_result = author_save(service, root, "人物.md", full_body, operation_id="op-2")
    second = coordinate_saved_rule_document(service, second_result, full_body, response_mode="editor")

    assert read(root, "人物.md") == full_body  # 逐字不变
    assert second["promotion"]["documents"]["人物.md"]["edits"] == []
    assert first["promotion"]["documents"]["人物.md"]["edits"] == original_edits

    # 作者手删第一个 marker，再带着完整正文保存一次
    kept = full_body.splitlines()
    del kept[4]  # 甲 上方那一行 marker
    deleted = "\n".join(kept) + "\n"
    write(root, "人物.md", deleted)
    assert re.findall(MARKER_RE, deleted, flags=re.MULTILINE) == [original[1]]

    third_result = author_save(service, root, "人物.md", deleted, operation_id="op-3")
    third = coordinate_saved_rule_document(service, third_result, deleted, response_mode="editor")

    restored = re.findall(MARKER_RE, read(root, "人物.md"), flags=re.MULTILINE)
    assert restored == original  # 同一个原始 ID，不是新记录
    assert third["promotion"]["documents"]["人物.md"]["status"] == "applied"
    assert third["promotion"]["documents"]["人物.md"]["edits"] == [
        {"line": 5, "text": f"<!-- storyide:entity:{original[0]} -->\n"}
    ]


# ════════════════════════════════════════════════════════════════════════════
# Plan B Task 3 Step 2 与 §1.3 的故障窗口
# ════════════════════════════════════════════════════════════════════════════

from backend import story_save_receipts as receipts_module
from backend.story_save_receipts import RECEIPT_KIND

COMPETING_BODY = (
    "# 人物设定\n"           # 0
    "\n"                    # 1
    "## 人物\n"              # 2
    "\n"                    # 3
    "### 丙\n"               # 4
    "- 类型：character\n"    # 5
    "\n"                    # 6
    "### 丁\n"               # 7
    "- 类型：character\n"    # 8
)


def _rewrite_operation_result(service, operation_id, payload):
    """把 journal 里的结果记录改成测试需要的形状（模拟损坏/不完整的记录）。"""

    with service.store.transaction() as connection:
        connection.execute(
            "UPDATE document_operations SET result_json = ? "
            "WHERE project_id = ? AND operation_id = ?",
            (payload, service.store.project_id, operation_id),
        )


def _force_operation_status(service, operation_id, status):
    """夹具专用：把一行 journal 直接摆到测试要的中间态。

    产品代码没有、也不该有"无条件改写终态"的入口（§1.3 规则 7），所以故障窗口的
    前置条件只能由夹具**直接摆出来**，而不是走 CAS。
    """

    with service.store.transaction() as connection:
        connection.execute(
            "UPDATE document_operations SET status = ? "
            "WHERE project_id = ? AND operation_id = ?",
            (status, service.store.project_id, operation_id),
        )
    assert service.operation_status(operation_id)["status"] == status


def test_a_second_author_body_injected_before_the_promotion_write_is_never_overwritten(
    tmp_path, monkeypatch
):
    """计划准备后、promotion 写前注入另一份作者正文 ⇒ cas_conflict/source_mismatch，新正文逐字不变。

    两份正文的 `entry_count` 刻意相同（都是两条）：这正是"只比条数"会漏掉的那一幕 ——
    必须靠 source/byte 指纹与 save_path 的 CAS 拦住，而不是靠数量。
    """

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-a")
    original = service.save_path.__func__

    def racing_save_path(self, relative_path, content, **kwargs):
        # 另一个作者保存正好挤在"读了快照"和"写 marker"之间落地。
        write(root, relative_path, COMPETING_BODY)
        return original(self, relative_path, content, **kwargs)

    monkeypatch.setattr(DocumentService, "save_path", racing_save_path)

    receipt = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    document = receipt["promotion"]["documents"]["人物.md"]
    assert document["status"] in {"cas_conflict", "source_mismatch"}
    assert read(root, "人物.md") == COMPETING_BODY  # 逐字不变
    assert "storyide:entity:" not in read(root, "人物.md")
    # 子操作没有成为"已知的失败写"以外的任何终态，所以下一次重试仍然可以补写
    child = service.operation_status(document["promotion_id"])
    assert child is not None and child["status"] in {"failed", "outcome_unknown", "running"}


def test_an_injected_write_failure_only_fails_the_promotion(tmp_path, monkeypatch):
    """注入写入异常 ⇒ promotion 进入可见的未知态，作者那次保存的结果与绑定不变。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-w")
    before = read(root, "人物.md")
    assert before == HANDWRITTEN_PEOPLE

    def broken_atomic_write(target, content):
        raise OSError("injected write failure")

    monkeypatch.setattr(DocumentService, "_atomic_write", staticmethod(broken_atomic_write))

    receipt = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    document = receipt["promotion"]["documents"]["人物.md"]
    assert document["status"] in {"pending", "outcome_unknown"}
    assert read(root, "人物.md") == before  # 作者正文没被吃掉
    child = service.operation_status(document["promotion_id"])
    assert child is not None and child["status"] in {"failed", "outcome_unknown"}
    # 父操作仍是那条已 applied 的作者保存：绑定的文档与指纹没被改写
    parent = service.operation_status("op-w")
    assert parent["status"] == "applied"
    assert parent["document_id"] == result["document_id"]


def test_a_self_check_error_refuses_to_write_markers(tmp_path, monkeypatch):
    """重解析自检不可用/不通过 ⇒ invalid_plan，且**一行都不写**。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-s")
    before = read(root, "人物.md")

    monkeypatch.setattr(receipts_module, "story_rule_reparser", lambda *a, **k: None)

    receipt = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    document = receipt["promotion"]["documents"]["人物.md"]
    assert document["status"] == "invalid_plan"
    assert read(root, "人物.md") == before
    assert "self_check" in " ".join(receipt["warnings"])


def test_an_over_budget_plan_only_fails_the_promotion(tmp_path, monkeypatch):
    """计划超限 ⇒ 先返回 receipt_too_large，不写文件；作者那次保存仍然成功。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-big")
    before = read(root, "人物.md")
    monkeypatch.setattr(receipts_module, "PLAN_BUDGET_BYTES", 32)

    receipt = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    document = receipt["promotion"]["documents"]["人物.md"]
    assert document["status"] == "receipt_too_large"
    assert read(root, "人物.md") == before
    assert service.operation_status("op-big")["status"] == "applied"
    receipt_id = story_rule_receipt_id(
        service.store.project_id, result["document_id"], "op-big"
    )
    assert service.operation_status(receipt_id) is None  # 超限的计划根本不进 journal


def test_a_replay_returns_the_persisted_receipt_and_never_recomputes_line_numbers(
    tmp_path, monkeypatch
):
    """规则 6：replay 只返回已持久化回执；正文后来被改过也不重算行号、不重写 marker。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-r")
    first = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )
    promoted = read(root, "人物.md")
    edits = first["promotion"]["documents"]["人物.md"]["edits"]
    assert len(edits) == 2

    # 作者随后又存了一次：正文里第一条条目的行号全变了。
    grown = "# 新增前言\n\n" + promoted
    write(root, "人物.md", grown)
    calls = []
    original = DocumentService.save_path

    def counting_save_path(self, *args, **kwargs):
        calls.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DocumentService, "save_path", counting_save_path)
    restarted_service, restarted_root = make_service(tmp_path)
    assert restarted_root == root

    replayed = coordinate_saved_rule_document(
        restarted_service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    assert replayed == first  # 逐字返回持久化回执
    assert replayed["promotion"]["documents"]["人物.md"]["edits"] == edits
    assert replayed["promotion"]["documents"]["人物.md"]["source_fingerprint"] == (
        content_fingerprint(HANDWRITTEN_PEOPLE)
    )
    assert calls == []  # 没有第二次子写入
    assert read(root, "人物.md") == grown  # 别人的新版本没被动过


def test_an_intent_restart_is_pending_and_never_inserts_markers_again(tmp_path, monkeypatch):
    """规则 5/6：父操作仍未定论时只报 pending/outcome_unknown，且绝不重插 marker。"""

    calls = []
    original = DocumentService.save_path

    def counting_save_path(self, *args, **kwargs):
        calls.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DocumentService, "save_path", counting_save_path)

    for status, expected in (("running", "pending"), ("outcome_unknown", "outcome_unknown")):
        vault_root = tmp_path / status
        service, root = make_service(vault_root)
        result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-i")
        coordinate_saved_rule_document(
            service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
        )
        promoted = read(root, "人物.md")
        assert promoted.count("storyide:entity:") == 2

        # 崩在作者那一次保存的终局里：journal 停在 running / outcome_unknown
        _force_operation_status(service, "op-i", status)
        calls.clear()
        restarted_service, restarted_root = make_service(vault_root)
        assert restarted_root == root

        again = coordinate_saved_rule_document(
            restarted_service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
        )

        assert again["promotion"]["documents"]["人物.md"]["status"] == expected
        assert calls == []  # 没有第二次子写入
        assert read(root, "人物.md") == promoted  # 没被再插一行
        assert read(root, "人物.md").count("storyide:entity:") == 2


def test_a_running_child_after_a_successful_marker_write_stays_pending(tmp_path, monkeypatch):
    """子操作 running 且没有终态回执 ⇒ pending，且**不重新插 marker**。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-c")
    first = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )
    promoted = read(root, "人物.md")
    receipt_id = first["receipt_id"]
    promotion_id = first["promotion"]["documents"]["人物.md"]["promotion_id"]

    # 把子操作与回执都退回"写过了但没定论"的样子
    _force_operation_status(service, promotion_id, "running")
    _force_operation_status(service, receipt_id, "running")
    # 终态回执内容清掉：只剩"计划已落盘"的意图记录
    _rewrite_operation_result(
        service,
        receipt_id,
        '{"kind": "promotion_intent", "receipt_id": "%s"}' % receipt_id,
    )

    calls = []
    original = DocumentService.save_path

    def counting_save_path(self, *args, **kwargs):
        calls.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DocumentService, "save_path", counting_save_path)

    again = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    assert again["promotion"]["documents"]["人物.md"]["status"] == "pending"
    assert calls == []
    assert read(root, "人物.md") == promoted
    assert read(root, "人物.md").count("storyide:entity:") == 2


def test_an_unknown_child_without_complete_evidence_only_fails_the_promotion(tmp_path):
    """规则 5/7：unknown 且记录不完整 ⇒ outcome_unknown，不恢复、不重插。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-u")
    first = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )
    promoted = read(root, "人物.md")
    receipt_id = first["receipt_id"]
    promotion_id = first["promotion"]["documents"]["人物.md"]["promotion_id"]

    # 子操作写完了，但记录不完整；回执自己停在 unknown
    _force_operation_status(service, promotion_id, "applied")
    _force_operation_status(service, receipt_id, "outcome_unknown")
    _rewrite_operation_result(
        service, promotion_id, '{"content_fingerprint": "fp", "receipt_id": ""}'
    )

    again = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    document = again["promotion"]["documents"]["人物.md"]
    assert document["status"] == "outcome_unknown"
    assert read(root, "人物.md") == promoted  # 没有重插
    assert read(root, "人物.md").count("storyide:entity:") == 2
    # 回执没被"顺手"改成 applied
    assert service.operation_status(receipt_id)["status"] == "outcome_unknown"


def test_unknown_is_never_overwritten_by_a_routine_completion(tmp_path):
    """规则 7：终态 CAS 只允许 running→终态；unknown 只能走独立恢复入口。"""

    service, _root = make_service(tmp_path)
    receipt_id = "story-rule-receipt:test-cas"
    service.documents.begin_rule_receipt(
        receipt_id,
        document_id="doc_x",
        path="人物.md",
        parent_operation_id="op_x",
        intent={"kind": "promotion_intent"},
    )
    assert service.documents.update_operation_state(
        receipt_id, "outcome_unknown", expected_kind=RECEIPT_KIND
    ) is not None

    # 普通完成：不允许把 unknown 覆盖成 applied
    assert service.documents.update_operation_state(
        receipt_id, "applied", result_json="{}", expected_kind=RECEIPT_KIND
    ) is None
    assert service.operation_status(receipt_id)["status"] == "outcome_unknown"

    # 独立恢复入口才允许（调用方必须已自行核对子操作 applied 与完整记录）
    assert service.documents.recover_operation_state(
        receipt_id, "applied", result_json="{}", expected_kind=RECEIPT_KIND
    ) is not None
    assert service.operation_status(receipt_id)["status"] == "applied"
    # 其它 journal kind 的行为不变：无条件 finish_operation 仍是原样
    service.documents.begin_operation(
        "other-op", document_id=None, path="x.md", kind="save", args_hash="h"
    )
    service.documents.finish_operation("other-op", "applied", result_json="{}")
    assert service.operation_status("other-op")["status"] == "applied"


def test_the_conditional_terminal_write_is_pinned_to_this_attempts_args_hash(tmp_path):
    """规则 7 的另一半：普通完成只允许**同一个 args hash** 的 running 行进终态。"""

    service, _root = make_service(tmp_path)
    receipt_id = "story-rule-receipt:test-args"
    service.documents.begin_rule_receipt(
        receipt_id,
        document_id="doc_x",
        path="人物.md",
        parent_operation_id="op_x",
        intent={"kind": "promotion_intent"},
    )
    stored = service.operation_status(receipt_id)

    assert service.documents.update_operation_state(
        receipt_id,
        "applied",
        result_json="{}",
        expected_kind=RECEIPT_KIND,
        expected_args_hash="换过一次计划的别的 hash",
    ) is None
    assert service.operation_status(receipt_id)["status"] == "running"

    assert service.documents.update_operation_state(
        receipt_id,
        "applied",
        result_json="{}",
        expected_kind=RECEIPT_KIND,
        expected_args_hash=stored["args_hash"],
    ) is not None
    assert service.operation_status(receipt_id)["status"] == "applied"


def test_a_lost_finalization_recovers_the_receipt_without_reinserting_markers(tmp_path, monkeypatch):
    """规则 5 的另一半：子写入 applied 且记录完整、回执却没落终态 ⇒ 恢复回执，不重插 marker。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-fin")
    first = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )
    promoted = read(root, "人物.md")
    receipt_id = first["receipt_id"]

    # finalization 丢了：回执停在 running，但子操作已经 applied（写确实落地了）
    _force_operation_status(service, receipt_id, "running")
    _rewrite_operation_result(service, receipt_id, '{"kind": "promotion_intent"}')
    calls = []
    original = DocumentService.save_path

    def counting_save_path(self, *args, **kwargs):
        calls.append(args)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DocumentService, "save_path", counting_save_path)

    again = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    assert calls == []  # 没有第二次子写入
    document = again["promotion"]["documents"]["人物.md"]
    assert document["status"] == "applied"
    assert document["edits"] == first["promotion"]["documents"]["人物.md"]["edits"]
    assert read(root, "人物.md") == promoted
    assert read(root, "人物.md").count("storyide:entity:") == 2
    # 回执这一次真的落到了终态
    assert service.operation_status(receipt_id)["status"] == "applied"
    assert read_rule_save_receipt(service, result["document_id"], "op-fin")["status"] == "synced"


def test_byte_level_drift_is_refused_before_any_write(tmp_path):
    """§1.1：文本指纹相同、字节不同（CRLF 漂移）也必须拒绝，不许拿旧计划去写。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-crlf")
    # 计划准备之前，盘上那一份被换成了 CRLF：文本指纹把它规范化掉了，字节指纹没有。
    write(root, "人物.md", HANDWRITTEN_PEOPLE.replace("\n", "\r\n"))

    receipt = coordinate_saved_rule_document(
        service, result, HANDWRITTEN_PEOPLE, response_mode="editor"
    )

    document = receipt["promotion"]["documents"]["人物.md"]
    assert document["status"] == "source_mismatch"
    assert read_raw(root, "人物.md") == HANDWRITTEN_PEOPLE.replace("\n", "\r\n")  # 逐字不变
    assert read(root, "人物.md").count("storyide:entity:") == 0


def test_read_rule_save_receipt_is_read_only_and_tells_legacy_operations_apart(tmp_path):
    """规则 6：读回执不跑同步、不修文件；旧协议 operation 明确 legacy_receipt_unavailable。"""

    service, root = make_service(tmp_path)
    result = author_save(service, root, "人物.md", HANDWRITTEN_PEOPLE, operation_id="op-get")
    assert read_rule_save_receipt(service, result["document_id"], "op-get") is None

    coordinate_saved_rule_document(service, result, HANDWRITTEN_PEOPLE, response_mode="editor")
    stored = read_rule_save_receipt(service, result["document_id"], "op-get")
    assert stored["status"] == "synced"
    assert stored["promotion"]["documents"]["人物.md"]["status"] == "applied"

    before = read(root, "人物.md")
    assert read_rule_save_receipt(service, result["document_id"], "op-get") == stored
    assert read(root, "人物.md") == before

    # 旧 operation：journal 里没有新协议声明，也没有 receipt 行
    legacy = author_save(
        service, root, "人物.md", before, operation_id="op-legacy", protocol=False
    )
    receipt = coordinate_saved_rule_document(service, legacy, before, response_mode="editor")
    assert receipt["promotion"]["documents"]["人物.md"]["status"] == "legacy_receipt_unavailable"
    assert receipt["status"] == "blocked_dependency"

    # 普通文稿：不是四份根规则文档 ⇒ 根本没有回执
    write(root, "普通笔记.md", "# 随便\n")
    other = service.register_document("普通笔记.md")
    assert (
        coordinate_saved_rule_document(
            service,
            {"status": "applied", "document_id": other["document_id"], "operation_id": "op-n"},
            "# 随便\n",
            response_mode="editor",
        )
        is None
    )
