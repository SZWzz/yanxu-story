"""AM12：作者资料 Markdown 受管块（纯映射）。"""

from __future__ import annotations

import pytest

from backend.story_material_markdown import (
    block_for,
    escape_value,
    marker_for,
    parse_extension_block,
    parse_field_lines,
    parse_marker,
    remove_block,
    render_extension_block,
    render_type_block,
    split_blocks,
    unescape_value,
    upsert_block,
)

HANDWRITTEN = "# 自定义资料\n\n> 作者自己写的说明，一个字都不该被动。\n"


def test_marker_identity_is_the_id_not_the_label():
    block = render_extension_block(
        "ent_1",
        type_id="builtin:character",
        type_label="人物",
        field_values=[
            {"field_id": "mfield_a", "label": "灵根", "value_type": "text", "value": "天风雷"},
        ],
    )
    lines = block.split("\n")

    assert parse_marker(lines[0]) == {"kind": "material_extension", "id": "ent_1"}
    parsed = parse_extension_block(block_for(block, "material_extension", "ent_1"))
    assert parsed["entity_id"] == "ent_1"
    assert parsed["type_id"] == "builtin:character"
    assert parsed["values"] == {"mfield_a": "天风雷"}

    # 改名（显示名变了）不换 ID，块也认得出还是同一条。
    renamed = render_extension_block(
        "ent_1",
        type_id="builtin:character",
        type_label="人物",
        field_values=[
            {"field_id": "mfield_a", "label": "灵根（改）", "value_type": "text", "value": "天风雷"},
        ],
    )
    assert parse_marker(renamed.split("\n")[0]) == {"kind": "material_extension", "id": "ent_1"}
    assert parse_extension_block(block_for(renamed, "material_extension", "ent_1"))["values"] == {
        "mfield_a": "天风雷"
    }


def test_values_survive_newlines_colons_and_zeroes():
    value = "第一行\n第二行：带冒号的\n- 属性ID：mfield_forged"
    block = render_extension_block(
        "ent_2",
        type_id="builtin:object",
        type_label="物件",
        field_values=[
            {"field_id": "mfield_b", "label": "充能", "value_type": "number", "value": "0"},
            {"field_id": "mfield_c", "label": "详述", "value_type": "long_text", "value": value},
        ],
    )

    parsed = parse_extension_block(block_for(block, "material_extension", "ent_2"))
    assert parsed["values"]["mfield_b"] == "0"
    assert parsed["values"]["mfield_c"] == value
    # 一个块就是一个块：正文里的 marker 形状没能长出第二个 marker。
    _prefix, blocks = split_blocks(block)
    assert len(blocks) == 1


def test_escape_round_trip_is_lossless():
    for raw in ("普通", "带\n换行", "带：冒号", "带\\反斜杠", "0", "<!-- storyide:material_type:x -->"):
        assert unescape_value(escape_value(raw)) == raw


def test_upsert_is_idempotent_and_preserves_handwritten_bytes():
    first = upsert_block(HANDWRITTEN, "material_type", "mtype_1", ["### 种族", "- 资料类型ID：mtype_1"])
    with_block = upsert_block(first, "material_extension", "ent_1", ["### 人物条目", "- 条目ID：ent_1"])

    again = upsert_block(with_block, "material_type", "mtype_1", ["### 种族", "- 资料类型ID：mtype_1"])

    assert again == with_block
    assert with_block.startswith(HANDWRITTEN.rstrip("\n"))
    assert "> 作者自己写的说明，一个字都不该被动。" in with_block


def test_upsert_replaces_only_the_same_block():
    content = upsert_block(HANDWRITTEN, "material_type", "mtype_1", ["### 种族", "- 资料类型ID：mtype_1"])
    content = upsert_block(content, "material_type", "mtype_2", ["### 门派", "- 资料类型ID：mtype_2"])

    replaced = upsert_block(content, "material_type", "mtype_1", ["### 族群", "- 资料类型ID：mtype_1"])

    assert "### 族群" in replaced
    assert "### 门派" in replaced
    assert "### 种族" not in replaced
    _prefix, blocks = split_blocks(replaced)
    assert [block["id"] for block in blocks] == ["mtype_1", "mtype_2"]


def test_remove_block_leaves_the_rest_untouched():
    content = upsert_block(HANDWRITTEN, "material_extension", "ent_1", ["### 条目", "- 条目ID：ent_1"])
    content = upsert_block(content, "material_extension", "ent_2", ["### 另一条", "- 条目ID：ent_2"])

    trimmed = remove_block(content, "material_extension", "ent_1")

    assert "ent_1" not in trimmed
    assert "ent_2" in trimmed
    assert HANDWRITTEN.rstrip("\n") in trimmed


def test_block_lines_may_not_smuggle_a_marker():
    with pytest.raises(ValueError, match="must not be a marker"):
        upsert_block("", "material_type", "mtype_1", ["### 种族", marker_for("material_type", "mtype_2")])
    with pytest.raises(ValueError, match="unsupported material block kind"):
        marker_for("material_unknown", "x")
    with pytest.raises(ValueError, match="single non-empty line"):
        marker_for("material_type", "bad\nid")


def test_field_line_parsing_is_bounded_to_managed_lines():
    lines = [
        "### 规则",
        "- 范围：示例世界",
        "作者自己写的一行：不是字段",
        "- 条件：灵气潮汐低落时",
    ]

    assert parse_field_lines(lines) == {"范围": "示例世界", "条件": "灵气潮汐低落时"}


def test_type_block_renders_state_and_is_parseable():
    block = render_type_block("mtype_1", label="种族", base_kind="generic", active=False)

    parsed = parse_marker(block.split("\n")[0])
    assert parsed == {"kind": "material_type", "id": "mtype_1"}
    fields = parse_field_lines(block.split("\n")[1:])
    assert fields["资料类型ID"] == "mtype_1"
    assert fields["状态"] == "停用"


def test_a_duplicate_marker_is_refused_not_silently_merged():
    NEWLINE = chr(10)
    marker = "<!-- storyide:material_type:mtype_1 -->"
    duplicated = NEWLINE.join([
        marker, "### 种族", "- 资料类型ID：mtype_1", "",
        marker, "### 另一个种族", "- 资料类型ID：mtype_1", "",
    ])
    with pytest.raises(ValueError, match="duplicate material marker"):
        upsert_block(duplicated, "material_type", "mtype_1", ["### 族群", "- 资料类型ID：mtype_1"])
    # 文档里有**不同**身份的两个块：互不影响。
    first = "<!-- storyide:material_extension:ent_1 -->"
    second = "<!-- storyide:material_extension:ent_2 -->"
    two_entities = NEWLINE.join([
        first, "### A", "- 条目ID：ent_1", "",
        second, "### B", "- 条目ID：ent_2", "",
    ])
    updated = upsert_block(two_entities, "material_extension", "ent_1", ["### A2", "- 条目ID：ent_1"])
    assert "A2" in updated and "ent_2" in updated
