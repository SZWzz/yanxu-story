"""AM09：作者资料的四个文档整份/片段都受保护。

文档本身（`自定义资料.md` / `资料类型.md` / `资料扩展.md` / `资料模板.md`）由 AM12 落地读写映射；
这一轮先把**名字与分类**定死，并证明它跟既有正典文档不重名、不打架——否则保护会落在一份不存在的文档上。
"""

from __future__ import annotations

from backend.story_material_scope import AUTHOR_MATERIAL_DOCUMENTS, is_author_material_document
from backend.story_rule_documents import STORY_ENTRY_DEFINITIONS


def test_the_four_author_material_documents_are_declared():
    assert AUTHOR_MATERIAL_DOCUMENTS == (
        "自定义资料.md", "资料类型.md", "资料扩展.md", "资料模板.md",
    )


def test_document_classification_looks_at_the_final_path_segment():
    for name in AUTHOR_MATERIAL_DOCUMENTS:
        assert is_author_material_document(name) is True
        assert is_author_material_document(f".storyide/projects/alpha/notes/{name}") is True
        assert is_author_material_document(f"资料/{name}") is True
    for other in ("人物.md", "世界.md", "关系.md", "故事线.md", "", "   ", None):
        assert is_author_material_document(other) is False


def test_no_canon_document_is_mistaken_for_an_author_material_document():
    """四个新名字不能和“统一文本 owner”里已有的正典文档重名。"""

    canon_paths = {str(definition["path"]) for definition in STORY_ENTRY_DEFINITIONS.values()}

    assert canon_paths, "规则文档模块表是空的：这条守卫正在空跑"
    assert not (canon_paths & set(AUTHOR_MATERIAL_DOCUMENTS))
    assert all(is_author_material_document(path) is False for path in canon_paths)


def test_the_sync_registry_and_the_protection_list_agree():
    """协调器的文档登记表与被保护的四个名字必须一一对应（新增文档不能绕过保护）。"""

    from backend.story_material_sync import MATERIAL_DOCUMENTS

    registered = set(MATERIAL_DOCUMENTS.values())
    assert registered == set(AUTHOR_MATERIAL_DOCUMENTS)
    assert all(is_author_material_document(name) for name in registered)
    # 作者资料文档**不进**正典规则文档表：它们有自己的受管块与协调器，不共用正典解析器。
    canon_paths = {str(definition["path"]) for definition in STORY_ENTRY_DEFINITIONS.values()}
    assert not (canon_paths & registered)
