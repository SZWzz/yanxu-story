"""身份稳定的集成测试：实体的门在 `test_story_rule_identity_sync.py`。

本文件是 Plan A Task 3 的**关系 / 事实 / 故事线**部分：三者都靠名字解析端点或成员，
所以测的是"人的身份不漂 ⇒ 引用它的记录也不该改主子"，以及"解析不出来就别写"。
"""

from backend.story_knowledge import sync_story_rule_documents

from story_identity_fixtures import ids_by_name, identity_vault as identity_vault, write_doc


def relations_doc(*pairs: tuple[str, str], facts: tuple[tuple[str, str, str], ...] = ()) -> str:
    blocks = [
        f"### {a}与{b}\n- 主体：{a}\n- 关系：friend\n- 对象：{b}\n- 状态：active\n"
        for a, b in pairs
    ]
    fact_blocks = [
        f"### {subject}的{verb}\n- 主体：{subject}\n- 谓词：{verb}\n- 对象：{obj}\n"
        for subject, verb, obj in facts
    ]
    text = "# 关系与事实\n\n## 关系\n\n" + "\n".join(blocks)
    if fact_blocks:
        text += "\n## 事实\n\n" + "\n".join(fact_blocks)
    return text


def threads_doc(*threads: tuple[str, str]) -> str:
    blocks = [
        f"### {title}\n- 状态：open\n- 人物：{member}\n" for title, member in threads
    ]
    return "# 故事线\n\n## 故事线\n\n" + "\n".join(blocks)


def test_reordering_relations_keeps_their_ids_and_endpoints(identity_vault):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙", "丙"])
    write_doc(notes, "关系.md", relations_doc(("甲", "乙"), ("乙", "丙")))
    sync_story_rule_documents(notes, store)
    people = ids_by_name(store)
    before = {
        (row["source_entity_id"], row["target_entity_id"]): row["id"]
        for row in store.list_relationships()
    }
    assert len(before) == 2

    write_doc(notes, "关系.md", relations_doc(("乙", "丙"), ("甲", "乙")))
    result = sync_story_rule_documents(notes, store)

    after = {
        (row["source_entity_id"], row["target_entity_id"]): row["id"]
        for row in store.list_relationships()
    }
    assert after == before
    assert result["applied_entries"]["relationships"]
    assert result["created"]["relationships"] == 0
    assert result["deleted"]["relationships"] == 0
    assert people["甲"] != people["乙"]


def test_reordering_and_reversing_symmetric_relations_keeps_their_ids(identity_vault):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙", "丙"])
    write_doc(notes, "关系.md", relations_doc(("甲", "乙"), ("乙", "丙")))
    sync_story_rule_documents(notes, store)
    before = {
        frozenset((row["source_entity_id"], row["target_entity_id"])): row["id"]
        for row in store.list_relationships()
    }
    assert len(before) == 2

    write_doc(notes, "关系.md", relations_doc(("丙", "乙"), ("乙", "甲")))
    result = sync_story_rule_documents(notes, store)

    assert result["needs_decision"] == []
    assert result["errors"] == []
    assert result["tombstoned"]["relationships"] == 0
    assert {
        frozenset((row["source_entity_id"], row["target_entity_id"])): row["id"]
        for row in store.list_relationships()
    } == before


def test_renaming_an_entity_and_its_references_keeps_the_relation_and_fact_ids(identity_vault):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(notes, "关系.md", relations_doc(("甲", "乙"), facts=(("甲", "来自", "雾港"),)))
    sync_story_rule_documents(notes, store)
    relationship_id = store.list_relationships()[0]["id"]
    fact_id = store.list_facts()[0]["id"]
    person_id = ids_by_name(store)["甲"]

    # 同一次保存里：实体改名 + 引用文本跟着改
    write_people(["甲甲", "乙"])
    write_doc(notes, "关系.md", relations_doc(("甲甲", "乙"), facts=(("甲甲", "来自", "雾港"),)))
    result = sync_story_rule_documents(notes, store)

    assert ids_by_name(store)["甲甲"] == person_id
    relationships = store.list_relationships()
    assert [row["id"] for row in relationships] == [relationship_id]
    assert relationships[0]["source_entity_id"] == person_id
    facts = store.list_facts()
    assert [row["id"] for row in facts] == [fact_id]
    assert facts[0]["subject_entity_id"] == person_id
    assert result["applied_entries"]["facts"]


def test_a_text_object_fact_is_a_different_identity_from_an_entity_object_fact(identity_vault):
    """事实的键不能把实体 ID 与文字值合并：`对象：乙` 与 `对象：雾港` 是两条不同的事实。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(
        notes,
        "关系.md",
        relations_doc(
            ("甲", "乙"),
            facts=(("甲", "来自", "雾港"), ("甲", "认识", "乙")),
        ),
    )
    sync_story_rule_documents(notes, store)

    facts = store.list_facts()
    assert len(facts) == 2
    keys = {(row["predicate"], row["object_entity_id"], row["object_value"]) for row in facts}
    assert keys == {("来自", None, "雾港"), ("认识", ids_by_name(store)["乙"], None) or True}
    assert any(row["object_value"] == "雾港" and row["object_entity_id"] is None for row in facts)
    assert any(row["object_entity_id"] == ids_by_name(store)["乙"] for row in facts)


def test_removing_linked_records_and_their_member_together_preserves_all_tombstones(identity_vault):
    from backend.story_knowledge import sync_story_record

    store, notes, write_people = identity_vault
    person = store.create_entity(kind="character", name="甲")
    other = store.create_entity(kind="character", name="乙")
    thread = store.create_thread(title="守塔人", entity_ids=[person["id"]])
    relationship = store.create_relationship(
        source_entity_id=person["id"], target_entity_id=other["id"], relation_type="friend",
    )
    fact = store.create_fact(subject_entity_id=person["id"], predicate="喜欢", object_value="灯塔")
    for kind, row in (("entity", person), ("thread", thread), ("relationship", relationship), ("fact", fact)):
        sync_story_record(notes, store, kind, row)
    originals = {
        name: (notes / name).read_text(encoding="utf-8") for name in ("人物.md", "故事线.md", "关系.md")
    }
    write_people([])
    write_doc(notes, "故事线.md", threads_doc())
    write_doc(notes, "关系.md", "# 关系与事实\n\n## 关系\n\n## 事实\n")
    result = sync_story_rule_documents(notes, store)

    assert result["errors"] == []
    assert result["tombstoned"] == {"entities": 1, "threads": 1, "relationships": 1, "facts": 1}
    assert store.list_threads() == []
    for name, content in originals.items():
        write_doc(notes, name, content)
    revived = sync_story_rule_documents(notes, store)
    assert revived["errors"] == []
    assert revived["needs_decision"] == []
    assert store.get_thread(thread["id"])["entity_ids"] == [person["id"]]
    assert store.get_relationship(relationship["id"])["source_entity_id"] == person["id"]
    assert store.get_fact(fact["id"])["subject_entity_id"] == person["id"]


def test_reordering_threads_keeps_their_ids(identity_vault):
    """只换顺序、不改名字：两条身份都必须留在原记录上。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(notes, "故事线.md", threads_doc(("灯塔的秘密", "甲"), ("雾港的账本", "乙")))
    sync_story_rule_documents(notes, store)
    before = {row["title"]: row["id"] for row in store.list_threads()}
    assert len(before) == 2

    write_doc(notes, "故事线.md", threads_doc(("雾港的账本", "乙"), ("灯塔的秘密", "甲")))
    result = sync_story_rule_documents(notes, store)

    after = {row["title"]: row["id"] for row in store.list_threads()}
    assert after == before
    assert result["needs_decision"] == []
    assert result["applied_entries"]["threads"]


def test_renaming_a_thread_in_place_keeps_its_id(identity_vault):
    """原位改名（顺序不动）：判为同一条记录改名，不分叉。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(notes, "故事线.md", threads_doc(("灯塔的秘密", "甲"), ("雾港的账本", "乙")))
    sync_story_rule_documents(notes, store)
    before = {row["title"]: row["id"] for row in store.list_threads()}

    write_doc(notes, "故事线.md", threads_doc(("灯塔的谜", "甲"), ("雾港的账本", "乙")))
    result = sync_story_rule_documents(notes, store)

    after = {row["title"]: row["id"] for row in store.list_threads()}
    assert set(after) == {"灯塔的谜", "雾港的账本"}
    assert after["灯塔的谜"] == before["灯塔的秘密"]
    assert result["needs_decision"] == []


def test_an_ambiguous_relations_document_writes_nothing(identity_vault, monkeypatch):
    """关系与事实共用一份正文 ⇒ 其中之一歧义就**两者都不许写**。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(
        notes,
        "关系.md",
        relations_doc(("甲", "乙"), facts=(("甲", "来自", "雾港"), ("甲", "喜欢", "乙"))),
    )
    sync_story_rule_documents(notes, store)

    def reject(*args, **kwargs):
        raise AssertionError("ambiguous relations document reached a writer")

    for name in (
        "create_relationship",
        "update_relationship",
        "delete_relationship",
        "create_fact",
        "update_fact",
        "delete_fact",
    ):
        monkeypatch.setattr(store, name, reject)

    # 关系侧干净；事实侧只换掉其中一条、且换进来的这条**位置键与消失的那条不同**
    # （喜欢 按唯一自然键先被认领），剩下的 1:1 才真正不可判定 ⇒ 整份文档冻结。
    write_doc(
        notes,
        "关系.md",
        relations_doc(("甲", "乙"), facts=(("甲", "喜欢", "乙"), ("甲", "认识", "乙"))),
    )
    result = sync_story_rule_documents(notes, store)

    assert result["needs_decision"]
    assert result["applied_entries"]["relationships"] == []
    assert result["applied_entries"]["facts"] == []


def test_endpoints_that_cannot_be_resolved_block_the_relations_module(identity_vault, monkeypatch):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(notes, "关系.md", relations_doc(("甲", "乙")))
    sync_story_rule_documents(notes, store)
    before = store.list_relationships()

    def reject(*args, **kwargs):
        raise AssertionError("unresolvable endpoint reached a writer")

    monkeypatch.setattr(store, "create_relationship", reject)
    monkeypatch.setattr(store, "update_relationship", reject)

    # 端点不存在：不许按位置/字面新建一条关系
    write_doc(notes, "关系.md", relations_doc(("甲", "不存在的人")))
    result = sync_story_rule_documents(notes, store)

    assert any("不存在的人" in error for error in result["errors"]), result["errors"]
    assert store.list_relationships() == before
    assert result["applied_entries"]["relationships"] == []


def test_relations_and_threads_are_blocked_when_the_entity_module_froze(identity_vault, monkeypatch):
    """上游冻结时不许拿旧人名索引继续写：报 `blocked_dependency`。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    write_doc(notes, "关系.md", relations_doc(("甲", "乙")))
    sync_story_rule_documents(notes, store)
    before = store.list_relationships()

    def reject(*args, **kwargs):
        raise AssertionError("blocked dependency still reached a writer")

    monkeypatch.setattr(store, "create_relationship", reject)
    monkeypatch.setattr(store, "update_relationship", reject)

    # 实体侧进入不可判定形态（改名 + 插入同一次保存），关系文档本身没变
    write_people(["戊", "丁", "乙"])
    result = sync_story_rule_documents(notes, store)

    assert result["needs_decision"]
    assert result["documents"]["relations"].get("sync_status") == "blocked_dependency", result["documents"]
    assert store.list_relationships() == before
    assert result["applied_entries"]["relationships"] == []
