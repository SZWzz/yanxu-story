"""Plan A · Task 4（作者 2026-10-03 裁定：保留跨保存"剪下再粘回"的恢复能力）。

要求：把条目剪下保存、之后再粘回，必须拿回**原记录、原 ID 与挂在它上面的附件/关系**；
因此反向同步的"清场"不再等于物理删除，而是可恢复删除（tombstone）。
依据：设计 §2 目标 2、§4.2 已选语义，以及 `docs/superpowers/specs/2026-10-03-recoverable-entry-deletion-design.md`。

用真 parser + 真临时 store，不走 HTTP；文档一律 `newline=""` 落盘（见 `story_identity_fixtures`）。
"""

from backend.story_knowledge import sync_story_rule_documents

from story_identity_fixtures import (
    asset_holder,
    entity_block,
    ids_by_name,
    identity_vault,  # noqa: F401  （fixture 靠模块命名空间暴露给 pytest）
    write_doc,
)


def _people_with_markers(notes, pairs) -> str:
    """写出带显式 marker 的人物.md（模拟 GUI 生成的块），返回正文。"""

    blocks = "\n".join(
        f"<!-- storyide:entity:{record_id} -->\n{entity_block(name)}" for name, record_id in pairs
    )
    text = f"# 人物设定\n\n## 人物\n\n{blocks}"
    write_doc(notes, "人物.md", text)
    return text


def test_cut_then_paste_back_returns_the_same_record_and_its_attachments(identity_vault):
    """手写条目：剪下保存不许物理清除；粘回保存必须拿回原 ID、立绘与关系。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙", "丙"])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    portrait = store.add_asset(
        record_type="entity",
        record_id=before["甲"],
        role="portrait",
        media_path="media/甲.png",
        label="甲",
    )
    relation = store.create_relationship(
        source_entity_id=before["甲"],
        target_entity_id=before["乙"],
        relation_type="friend",
    )

    # ① 剪下「甲」保存：清场必须是可恢复删除，不是物理删除
    write_people(["乙", "丙"])
    cut = sync_story_rule_documents(notes, store)
    assert cut["deleted"]["entities"] == 0
    assert "甲" not in ids_by_name(store)  # 不再是活记录（进了 tombstone），但可恢复

    # ② 粘回保存：原 ID、原立绘、原关系都回来
    write_people(["甲", "乙", "丙"])
    sync_story_rule_documents(notes, store)

    after = ids_by_name(store)
    assert after["甲"] == before["甲"]
    assert after["乙"] == before["乙"]
    assert after["丙"] == before["丙"]
    assert asset_holder(store, portrait["id"]) == "甲"
    assert relation["id"] in {row["id"] for row in store.list_relationships(status=None)}


def test_cut_then_paste_back_a_marked_block_restores_the_record_by_marker(identity_vault):
    """带 marker 的块：剪下（连 marker 一起）再粘回，按 marker 拿回同一条记录。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    ids = ids_by_name(store)

    _people_with_markers(notes, [("甲", ids["甲"]), ("乙", ids["乙"])])
    sync_story_rule_documents(notes, store)
    assert ids_by_name(store) == ids  # 显式 marker 不换身份

    # 剪下「甲」（含 marker 行）
    _people_with_markers(notes, [("乙", ids["乙"])])
    cut = sync_story_rule_documents(notes, store)
    assert cut["deleted"]["entities"] == 0
    assert "甲" not in ids_by_name(store)

    # 粘回（marker 逐字还是原来那个 id）
    _people_with_markers(notes, [("甲", ids["甲"]), ("乙", ids["乙"])])
    sync_story_rule_documents(notes, store)

    assert ids_by_name(store) == ids
