"""AM11：字段**值**与条目绑定（空/零区分、字节预算、CAS 一次、共享字段首写绑定）。"""

from __future__ import annotations

import pytest

from backend.story_material_field_rules import MATERIAL_WRITE_MAX_BYTES
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_rules import MaterialError
from backend.story_state_base import StoryRevisionError
from material_fixtures import material_notes, material_store


def _service(tmp_path):
    store = material_store(tmp_path)
    return store, MaterialFieldService(store, material_notes(tmp_path))


def _binding_count(store, entity_id: str) -> int:
    with store._connect() as connection:
        return int(connection.execute(
            "SELECT COUNT(*) FROM story_material_field_bindings WHERE project_id = ? AND entity_id = ?",
            (store.project_id, entity_id),
        ).fetchone()[0])


def test_zero_and_empty_values_are_distinct(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    field = fields.create_field("builtin:object", "充能", "number")

    saved = fields.write_values(entity["id"], {field["id"]: "0"}, entity["revision_id"])
    assert saved["values"][field["id"]] == "0"

    cleared = fields.write_values(entity["id"], {field["id"]: None}, saved["revision_id"])
    assert field["id"] not in cleared["values"]
    # 清除值不动绑定。
    assert [row["id"] for row in cleared["definitions"]] == [field["id"]]


def test_blank_text_removes_the_value_but_keeps_the_binding(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    field = fields.create_field("builtin:object", "外观", "text")

    saved = fields.write_values(entity["id"], {field["id"]: "  旧铜  "}, entity["revision_id"])
    assert saved["values"][field["id"]] == "旧铜"

    blanked = fields.write_values(entity["id"], {field["id"]: "   "}, saved["revision_id"])
    assert field["id"] not in blanked["values"]
    assert [row["id"] for row in blanked["definitions"]] == [field["id"]]


def test_a_missing_key_keeps_the_value(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    first = fields.create_field("builtin:object", "外观", "text")
    second = fields.create_field("builtin:object", "作用", "text")

    saved = fields.write_values(
        entity["id"], {first["id"]: "旧铜", second["id"]: "开锁"}, entity["revision_id"]
    )
    partial = fields.write_values(entity["id"], {first["id"]: None}, saved["revision_id"])

    assert partial["values"] == {second["id"]: "开锁"}


def test_numbers_are_decimal_and_bounded(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    field = fields.create_field("builtin:object", "充能", "number")
    revision = entity["revision_id"]

    ok = fields.write_values(entity["id"], {field["id"]: "1.500"}, revision)
    assert ok["values"][field["id"]] == "1.5"

    for bad in ("1e3", "1E3", "NaN", "Infinity", "-inf", "abc", "1,5", ""):
        with pytest.raises(MaterialError) as raised:
            fields.write_values(entity["id"], {field["id"]: bad}, ok["revision_id"])
        assert raised.value.code == "invalid"
    with pytest.raises(MaterialError, match="digits"):
        fields.write_values(entity["id"], {field["id"]: "1" * 19}, ok["revision_id"])
    with pytest.raises(MaterialError, match="decimal places"):
        fields.write_values(entity["id"], {field["id"]: "1.1234567"}, ok["revision_id"])
    with pytest.raises(MaterialError, match="does not accept booleans"):
        fields.write_values(entity["id"], {field["id"]: True}, ok["revision_id"])
    with pytest.raises(MaterialError, match="at most 32 characters"):
        fields.write_values(entity["id"], {field["id"]: "1" * 33}, ok["revision_id"])

    # 被拒的那些一个字节都没写进去。
    assert fields.read_values(entity["id"])["values"] == {field["id"]: "1.5"}


def test_long_text_is_bounded_by_its_own_limit(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    short = fields.create_field("builtin:place", "环境", "text")
    long = fields.create_field("builtin:place", "详述", "long_text")
    revision = entity["revision_id"]

    with pytest.raises(MaterialError, match="at most 500"):
        fields.write_values(entity["id"], {short["id"]: "雾" * 501}, revision)
    saved = fields.write_values(entity["id"], {long["id"]: "雾" * 4000}, revision)
    assert len(saved["values"][long["id"]]) == 4000
    with pytest.raises(MaterialError, match="at most 4000"):
        fields.write_values(entity["id"], {long["id"]: "雾" * 4001}, saved["revision_id"])


def test_the_whole_payload_is_refused_before_any_row_is_written(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "详述", "long_text")
    oversized = "雾" * (MATERIAL_WRITE_MAX_BYTES // 3 + 1000)  # 三字节一个汉字

    with pytest.raises(MaterialError) as raised:
        fields.write_values(entity["id"], {field["id"]: oversized}, entity["revision_id"])
    assert raised.value.code == "payload_too_large"
    assert raised.value.status == 413

    assert fields.read_values(entity["id"])["values"] == {}
    assert _binding_count(store, entity["id"]) == 0


def test_write_values_advances_the_entity_revision_exactly_once(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    first = fields.create_field("builtin:object", "外观", "text")
    second = fields.create_field("builtin:object", "作用", "text")

    saved = fields.write_values(
        entity["id"], {first["id"]: "旧铜", second["id"]: "开锁"}, entity["revision_id"]
    )
    # 未知的 field_id 不是“缺键”：它必须被拒绝，而不是被静默丢掉。
    with pytest.raises(MaterialError, match="unknown material field"):
        fields.write_values(entity["id"], {"mfield_missing": None}, saved["revision_id"])

    assert saved["revision_id"] != entity["revision_id"]
    assert store.get_entity(entity["id"])["revision_id"] == saved["revision_id"]
    # 一次写入只推进一次：再读一次还是同一个 revision。
    assert fields.read_values(entity["id"])["revision_id"] == saved["revision_id"]


def test_a_stale_entity_revision_is_refused(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    field = fields.create_field("builtin:object", "外观", "text")
    saved = fields.write_values(entity["id"], {field["id"]: "旧铜"}, entity["revision_id"])

    with pytest.raises(StoryRevisionError) as raised:
        fields.write_values(entity["id"], {field["id"]: "新铜"}, entity["revision_id"])
    assert raised.value.status == 409
    assert fields.read_values(entity["id"])["values"] == {field["id"]: "旧铜"}

    again = fields.write_values(entity["id"], {field["id"]: "新铜"}, saved["revision_id"])
    assert again["values"][field["id"]] == "新铜"


def test_the_first_non_empty_write_binds_a_shared_field(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    field = fields.create_field("builtin:object", "外观", "text")

    # 缺键与 null 都不偷偷绑定。
    kept = fields.write_values(entity["id"], {field["id"]: None}, entity["revision_id"])
    assert _binding_count(store, entity["id"]) == 0
    assert kept["definitions"] == []

    bound = fields.write_values(entity["id"], {field["id"]: "旧铜"}, kept["revision_id"])
    assert _binding_count(store, entity["id"]) == 1
    assert [row["id"] for row in bound["definitions"]] == [field["id"]]


def test_attach_fields_is_bounded_idempotent_and_type_checked(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    place = store.create_entity(kind="place", name="雾港")
    object_fields = [fields.create_field("builtin:object", f"字段{index}", "text") for index in range(33)]
    place_field = fields.create_field("builtin:place", "交通", "text")

    with pytest.raises(MaterialError, match="at most 32"):
        fields.attach_fields(
            entity["id"], [field["id"] for field in object_fields], entity["revision_id"]
        )
    # 整份拒绝：一条绑定都没落。
    assert _binding_count(store, entity["id"]) == 0

    attached = fields.attach_fields(
        entity["id"], [field["id"] for field in object_fields[:32]], entity["revision_id"]
    )
    assert len(attached["definitions"]) == 32
    again = fields.attach_fields(
        entity["id"], [object_fields[0]["id"]], attached["revision_id"]
    )
    assert len(again["definitions"]) == 32

    with pytest.raises(MaterialError, match="does not apply"):
        fields.attach_fields(place["id"], [object_fields[0]["id"]], place["revision_id"])


def test_inactive_fields_refuse_writes_but_keep_old_values(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    field = fields.create_field("builtin:object", "外观", "text")
    saved = fields.write_values(entity["id"], {field["id"]: "旧铜"}, entity["revision_id"])

    fields.patch_field(field["id"], {"active": False}, field["revision_id"])

    assert fields.read_values(entity["id"])["values"] == {field["id"]: "旧铜"}
    with pytest.raises(MaterialError) as raised:
        fields.write_values(entity["id"], {field["id"]: "新铜"}, saved["revision_id"])
    assert raised.value.code == "field_inactive"


def test_renaming_a_field_keeps_its_values(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "交通", "text")
    saved = fields.write_values(entity["id"], {field["id"]: "渡船"}, entity["revision_id"])

    fields.patch_field(field["id"], {"label": "通行"}, field["revision_id"])

    after = fields.read_values(entity["id"])
    assert after["values"] == {field["id"]: "渡船"}
    assert after["definitions"][0]["label"] == "通行"
    assert after["definitions"][0]["id"] == field["id"]
    assert saved["values"] == after["values"]


def test_a_commit_round_trips_field_definitions_and_values(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    field = fields.create_field("builtin:object", "充能", "number")
    saved = fields.write_values(entity["id"], {field["id"]: "0"}, entity["revision_id"])

    commit = store.create_commit(message="字段基线")
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["material_fields"][0]["label"] == "充能"
    assert snapshot["material_values"][0]["value_json"] == '"0"'

    changed = fields.write_values(entity["id"], {field["id"]: "7"}, saved["revision_id"])
    assert changed["values"][field["id"]] == "7"

    store.restore_commit(commit["id"])

    restored = fields.read_values(entity["id"])
    assert restored["values"] == {field["id"]: "0"}
    assert [row["id"] for row in restored["definitions"]] == [field["id"]]


def test_the_entity_tombstone_snapshot_carries_private_fields(tmp_path):
    from backend.story_entry_tombstones import SNAPSHOT_TABLES, _snapshot

    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    private = fields.create_field("builtin:object", "锈迹", "text", entity["id"])
    fields.write_values(entity["id"], {private["id"]: "轻锈"}, entity["revision_id"])

    with store._connect() as connection:
        snapshot = _snapshot(connection, store.project_id, "entity", store.get_entity(entity["id"]))

    assert snapshot["story_material_fields"][0]["id"] == private["id"]
    assert snapshot["story_material_values"][0]["field_id"] == private["id"]
    assert snapshot["story_material_field_bindings"][0]["field_id"] == private["id"]
    for table in (
        "story_material_fields", "story_material_options",
        "story_material_field_bindings", "story_material_values",
    ):
        assert table in SNAPSHOT_TABLES
