"""Plan A Task 4 的一半：**读入口不许有副作用**。

清场"判据"的替换要等作者对门 2（删除语义：立即清场 vs 跨保存剪贴恢复）的裁定，所以那半不做；
但"读就是读"这条边界不受该裁定约束，而且它正是反向同步与 Plan B 回执 GET 都必须守住的：
读入口只读文件、只解析，绝不写库、绝不改盘、也绝不"顺便自愈"。
"""

from backend.story_knowledge import sync_story_rule_documents
from backend.story_rule_documents import parse_story_rule_document, read_story_rule_documents

from story_identity_fixtures import identity_vault, write_doc  # noqa: F401

DOC = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n\n### 乙\n- 类型：character\n'

WRITERS = (
    "create_entity",
    "update_entity",
    "delete_entity",
    "create_relationship",
    "update_relationship",
    "delete_relationship",
    "create_fact",
    "update_fact",
    "delete_fact",
    "create_thread",
    "update_thread",
    "delete_thread",
)


def _snapshot(store, notes):
    return (
        (notes / "人物.md").read_bytes(),
        [dict(row) for row in store.list_entities(status=None)],
        [dict(row) for row in store.list_relationships()],
        [dict(row) for row in store.list_facts()],
        [dict(row) for row in store.list_threads()],
    )


def test_reading_a_rule_document_neither_writes_nor_self_heals(identity_vault, monkeypatch):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    # 先做一次真实同步：磁盘与库里都有内容，读入口的干净才是有意义的
    sync_story_rule_documents(notes, store)
    before = _snapshot(store, notes)

    def reject(*args, **kwargs):
        raise AssertionError("read path reached a writer")

    for name in WRITERS:
        if hasattr(store, name):
            monkeypatch.setattr(store, name, reject)

    view = read_story_rule_documents(notes, store.project_id)
    parsed = parse_story_rule_document(notes, store.project_id, "entities")

    assert view["documents"]["entities"]["entry_count"] == 2
    assert parsed["entry_count"] == 2
    assert _snapshot(store, notes) == before


def test_reading_a_document_that_does_not_exist_changes_nothing(identity_vault, monkeypatch):
    store, notes, write_people = identity_vault
    write_people(["甲"])
    sync_story_rule_documents(notes, store)
    before = _snapshot(store, notes)

    def reject(*args, **kwargs):
        raise AssertionError("read path reached a writer")

    for name in WRITERS:
        if hasattr(store, name):
            monkeypatch.setattr(store, name, reject)

    # 世界.md / 关系.md / 故事线.md 都不存在：读入口只能报告缺失，不许顺手建文件或建记录
    view = read_story_rule_documents(notes, store.project_id)

    assert view["documents"]["world"]["exists"] is False
    assert not (notes / "世界.md").exists()
    assert _snapshot(store, notes) == before
