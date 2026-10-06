"""AM12：来源协调（受管块 + 指纹 CAS + 只有 applied 才算成功）。"""

from __future__ import annotations

import pytest

from backend.story_documents import content_fingerprint
from backend.story_material_markdown import parse_extension_block, block_for
from backend.story_material_sync import (
    material_link_state,
    read_material_document,
    sync_material_extension,
    sync_type_definition,
)
from backend.story_state_base import StoryStateError
from material_fixtures import material_notes, material_store

EXTENSION = "自定义资料.md"


def _vault(tmp_path):
    store = material_store(tmp_path)
    return store, material_notes(tmp_path)


def read_extension(notes) -> str:
    """按**种类**读文档（`read_material_document` 收的是 kind，不是文件名）。"""

    return read_material_document(notes, "material_extension")


def test_a_missing_document_is_not_linked_and_nothing_is_written(tmp_path):
    store, notes = _vault(tmp_path)

    state = material_link_state(notes, "material_extension")
    assert state["status"] == "not_linked"
    assert state["fingerprint"] is None

    with pytest.raises(StoryStateError, match="not linked"):
        sync_material_extension(
            store,
            notes,
            "ent_1",
            type_id="builtin:character",
            type_label="人物",
            field_values=[],
        )
    assert not (notes / EXTENSION).exists()


def test_syncing_creates_the_document_and_returns_a_receipt(tmp_path):
    store, notes = _vault(tmp_path)
    entity = store.create_entity(kind="character", name="示例人物")
    seen: list[dict] = []

    receipt = sync_material_extension(
        store,
        notes,
        entity["id"],
        type_id="builtin:character",
        type_label="人物",
        field_values=[
            {"field_id": "mfield_a", "label": "灵根", "value_type": "text", "value": "天风雷"},
        ],
        before_finalize=lambda operation: seen.append(operation),
        create_if_missing=True,
    )

    assert receipt["changed"] is True
    assert receipt["status"] == "applied"
    assert receipt["operation_id"]
    assert receipt["path"] == EXTENSION
    assert seen and seen[0].get("status") == "applied"

    content = read_extension(notes)
    assert content_fingerprint(content) == receipt["fingerprint"]
    parsed = parse_extension_block(block_for(content, "material_extension", entity["id"]))
    assert parsed["values"] == {"mfield_a": "天风雷"}
    assert material_link_state(notes, "material_extension")["status"] == "linked"


def test_a_second_sync_of_the_same_block_changes_nothing(tmp_path):
    store, notes = _vault(tmp_path)
    entity = store.create_entity(kind="character", name="示例人物")
    payload = dict(
        type_id="builtin:character",
        type_label="人物",
        field_values=[{"field_id": "mfield_a", "label": "灵根", "value_type": "text", "value": "天风雷"}],
    )
    first = sync_material_extension(store, notes, entity["id"], create_if_missing=True, **payload)

    second = sync_material_extension(
        store,
        notes,
        entity["id"],
        expected_fingerprint=first["fingerprint"],
        create_if_missing=True,
        **payload,
    )

    assert second["changed"] is False
    assert second["operation_id"] is None
    assert second["fingerprint"] == first["fingerprint"]


def test_a_stale_source_fingerprint_refuses_and_writes_nothing(tmp_path):
    store, notes = _vault(tmp_path)
    entity = store.create_entity(kind="character", name="示例人物")
    first = sync_material_extension(
        store, notes, entity["id"], type_id="builtin:character", type_label="人物",
        field_values=[], create_if_missing=True,
    )
    before = read_extension(notes)

    with pytest.raises(StoryStateError, match="changed since it was read"):
        sync_material_extension(
            store, notes, entity["id"], type_id="builtin:character", type_label="人物",
            field_values=[{"field_id": "mfield_a", "label": "灵根", "value_type": "text", "value": "改了"}],
            expected_fingerprint="sha256:stale",
        )

    assert read_extension(notes) == before
    assert first["fingerprint"] == content_fingerprint(before)


def test_a_failing_database_step_does_not_leave_a_pretend_success(tmp_path):
    store, notes = _vault(tmp_path)
    entity = store.create_entity(kind="character", name="示例人物")

    def explode(_operation):
        raise RuntimeError("db step failed")

    with pytest.raises(RuntimeError, match="db step failed"):
        sync_material_extension(
            store, notes, entity["id"], type_id="builtin:character", type_label="人物",
            field_values=[{"field_id": "mfield_a", "label": "灵根", "value_type": "text", "value": "天风雷"}],
            before_finalize=explode,
            create_if_missing=True,
        )

    # 补偿之后文档不应带着一个“没落库的值”。
    if (notes / EXTENSION).exists():
        content = read_extension(notes)
        assert "天风雷" not in content


def test_handwritten_text_outside_the_block_survives_a_resync(tmp_path):
    store, notes = _vault(tmp_path)
    first_entity = store.create_entity(kind="character", name="示例人物")
    second_entity = store.create_entity(kind="place", name="雾港")
    sync_material_extension(
        store, notes, first_entity["id"], type_id="builtin:character", type_label="人物",
        field_values=[{"field_id": "mfield_a", "label": "灵根", "value_type": "text", "value": "天风雷"}],
        create_if_missing=True,
    )

    # 作者在文档末尾手写一段。
    handwritten = "\n作者的旁注：这一条还没定下来。\n"
    path = notes / EXTENSION
    path.write_text(read_extension(notes) + handwritten, encoding="utf-8", newline="")

    sync_material_extension(
        store, notes, second_entity["id"], type_id="builtin:place", type_label="地点",
        field_values=[{"field_id": "mfield_b", "label": "交通", "value_type": "text", "value": "渡船"}],
        create_if_missing=True,
    )

    content = read_extension(notes)
    assert handwritten.strip() in content
    assert "天风雷" in content
    assert "渡船" in content


def test_type_definitions_write_to_their_own_document(tmp_path):
    store, notes = _vault(tmp_path)

    receipt = sync_type_definition(
        store,
        notes,
        {"id": "mtype_1", "label": "种族", "base_kind": "generic", "active": True},
        create_if_missing=True,
    )

    assert receipt["path"] == "资料类型.md"
    content = read_material_document(notes, "material_type")
    assert "<!-- storyide:material_type:mtype_1 -->" in content
    assert "### 种族" in content


def test_the_value_write_path_goes_through_the_document_owner(tmp_path):
    """有 notes_root 时：值写进库，也写进 `自定义资料.md`，回执带 document_sync。"""

    from backend.story_material_field_service import MaterialFieldService

    store, notes = _vault(tmp_path)
    fields = MaterialFieldService(store, notes)
    entity = store.create_entity(kind="object", name="充能器")
    field = fields.create_field("builtin:object", "充能", "number")

    saved = fields.write_values(entity["id"], {field["id"]: "0"}, entity["revision_id"])

    assert saved["values"] == {field["id"]: "0"}
    assert saved["document_sync"]["changed"] is True
    content = read_extension(notes)
    assert "天风雷" not in content
    parsed = parse_extension_block(block_for(content, "material_extension", entity["id"]))
    assert parsed["values"] == {field["id"]: "0"}
    # 文档里的指纹与磁盘一致。
    from backend.story_documents import content_fingerprint

    assert content_fingerprint(content) == content_fingerprint(read_extension(notes))


def test_a_failing_database_step_leaves_no_value_and_no_pretend_success(tmp_path):
    from backend.story_material_field_service import MaterialFieldService

    store, notes = _vault(tmp_path)
    fields = MaterialFieldService(store, notes)
    entity = store.create_entity(kind="object", name="充能器")
    field = fields.create_field("builtin:object", "充能", "number")

    with pytest.raises(Exception) as raised:
        fields.write_values(entity["id"], {field["id"]: "1"}, "stale-revision")
    assert "revision_conflict" in str(raised.value)

    assert fields.read_values(entity["id"])["values"] == {}
    if (notes / EXTENSION).exists():
        assert "充能" not in read_extension(notes)
