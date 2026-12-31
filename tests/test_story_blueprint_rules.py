"""蓝图规则：作用域、白名单/预算、hash 与 live chapter 映射（B03，纯函数）。"""

from __future__ import annotations

import base64
import json

import pytest

from backend.story_blueprint_rules import (
    BLUEPRINT_SCHEMA_VERSION,
    BOOK_FIELDS,
    CONTENT_BYTES_MAX,
    GOALS_MAX,
    TEXT_MAX,
    BlueprintCursorStale,
    BlueprintValidationError,
    assert_cursor_list,
    assert_proposal_budget,
    blueprint_content_hash,
    book_scope_key,
    chapter_blueprint_projection,
    chapter_contract_patch,
    chapter_scope_key,
    decode_cursor,
    empty_book_content,
    encode_cursor,
    list_fingerprint,
    normalize_book_content,
    normalize_chapter_content,
    parse_scope_key,
)


def test_scope_keys_cover_book_and_exactly_one_chapter():
    assert parse_scope_key("book") == {"kind": "book"}
    assert parse_scope_key("chapter:ch_1") == {"kind": "chapter", "chapter_id": "ch_1"}
    assert book_scope_key() == "book"
    assert chapter_scope_key("ch_1") == "chapter:ch_1"

    for bad in (None, "", "   ", "chapter:", "chapters:1", "book:1"):
        with pytest.raises(BlueprintValidationError):
            parse_scope_key(bad)
    with pytest.raises(BlueprintValidationError):
        parse_scope_key("chapter:" + "x" * 300)


def test_empty_book_content_is_a_read_only_default():
    content = empty_book_content()
    assert content["kind"] == "book"
    assert all(content[field] == "" for field in BOOK_FIELDS)
    assert content["references"] == []
    assert content["thread_plans"] == []
    assert content["chapter_notes"] == []
    # 缺省与显式空对象是同一份内容，否则「没写过」会有两个 hash。
    assert normalize_book_content(None) == content
    assert normalize_book_content({}) == content


def test_content_hash_ignores_key_order_but_covers_reference_order():
    first = normalize_book_content({"premise": "中文前提", "themes": "𝔘𝔫𝔦𝔠𝔬𝔡𝔢 主题"})
    reordered = normalize_book_content({"themes": "𝔘𝔫𝔦𝔠𝔬𝔡𝔢 主题", "premise": "中文前提"})

    assert blueprint_content_hash(first) == blueprint_content_hash(reordered)
    assert len(blueprint_content_hash(first)) == 64
    assert blueprint_content_hash(first) == blueprint_content_hash(first)

    changed = normalize_book_content({"premise": "中文前提", "themes": "𝔘𝔫𝔦𝔠𝔬𝔡𝔢 主题 "})
    assert blueprint_content_hash(changed) != blueprint_content_hash(first)

    one = normalize_book_content({"references": [
        {"kind": "entity", "id": "e1"}, {"kind": "thread", "id": "t1"},
    ]})
    two = normalize_book_content({"references": [
        {"kind": "thread", "id": "t1"}, {"kind": "entity", "id": "e1"},
    ]})
    assert blueprint_content_hash(one) != blueprint_content_hash(two)


def test_budgets_refuse_instead_of_truncating():
    with pytest.raises(BlueprintValidationError) as too_long:
        normalize_book_content({"premise": "x" * (TEXT_MAX + 1)})
    assert too_long.value.code == "field_too_long"

    with pytest.raises(BlueprintValidationError) as too_many_goals:
        normalize_chapter_content({
            "goals": [{"id": f"g{index}", "text": "目标"} for index in range(GOALS_MAX + 1)],
        })
    assert too_many_goals.value.code == "field_too_long"

    with pytest.raises(BlueprintValidationError) as too_bad_ref:
        normalize_book_content({"references": [{"kind": "chapter", "id": "ch_1"}]})
    assert too_bad_ref.value.code == "reference_invalid"

    # 每项都合规也可能总量超标：总预算先于放行检查。
    heavy = {field: "𝔘" * TEXT_MAX for field in BOOK_FIELDS}
    with pytest.raises(BlueprintValidationError) as too_big:
        normalize_book_content(heavy)
    assert too_big.value.code == "content_too_large"
    assert str(CONTENT_BYTES_MAX) in too_big.value.message

    with pytest.raises(BlueprintValidationError) as proposal:
        assert_proposal_budget({"kind": "book", "premise": "x" * 31_000})
    assert proposal.value.code == "proposal_too_large"


def test_chapter_projection_keeps_goal_ids_and_reports_invalid_legacy_data():
    chapter = {
        "id": "ch_1",
        "title": "第一章",
        "pov_entity_id": "p1",
        "participant_entity_ids": ["p2"],
        "contract": {
            "goals": [
                {"id": "goal-1", "text": "目标一"},
                {"text": "没有 ID 的旧目标"},
                "坏数据",
            ],
            "blueprint": {
                "direction": "走向说明",
                "outline": [{"id": "b1", "text": "节拍一"}],
                "references": [{"kind": "不支持", "id": "x"}],
            },
        },
    }

    content, diagnostics = chapter_blueprint_projection(chapter)

    assert content["title"] == "第一章"
    assert content["goals"][0] == {"id": "goal-1", "text": "目标一"}
    assert content["goals"][1]["text"] == "没有 ID 的旧目标"
    assert content["goals"][1]["id"] != "goal-1"
    assert content["direction"] == "走向说明"
    assert content["outline"] == [{"id": "b1", "text": "节拍一"}]
    assert content["pov_entity_id"] == "p1"
    assert content["participant_entity_ids"] == ["p2"]

    codes = {item["code"] for item in diagnostics}
    assert {"goal_without_id", "invalid_goal", "invalid_references"} <= codes


def test_scene_beats_keep_the_author_s_words_without_changing_legacy_shapes():
    scene = {
        "id": "s1", "title": "饭后", "beat_kind": "余韵", "subtext": "再坐一会",
        "action": "父亲坐了下来。\n两人没有说话。", "outcome": "女儿把包挂上椅背。", "emotion": "松了口气",
    }
    content = normalize_chapter_content({
        "title": "晚饭",
        "scene_beats": [scene, {"id": "s2", "title": "天亮了"}, {"id": "s3", "beat_kind": "Quiet Moment"}],
    })
    for key, value in scene.items():
        assert content["scene_beats"][0][key] == value
    assert content["scene_beats"][1]["beat_kind"] == "scene"
    assert content["scene_beats"][2]["beat_kind"] == "Quiet Moment"
    live, diagnostics = chapter_blueprint_projection({"title": "晚饭", "contract": chapter_contract_patch(content)})
    assert not diagnostics
    assert live == content

    legacy = normalize_chapter_content({
        "title": "晚饭",
        "scene_beats": [{"id": "old", "title": "沉默", "beat_kind": "opening", "subtext": "留下来"}],
    })
    assert blueprint_content_hash(legacy) == "0bef014d06a3bea8d921c02b4a482b9403537627678b0bb7130713036d4fd83a"


@pytest.mark.parametrize("field", ["beat_kind", "action", "outcome", "emotion"])
def test_scene_beats_reject_invalid_or_oversized_plot_fields_without_truncation(field):
    for value in (["invalid"], "字" * 4097, "a\x00b"):
        with pytest.raises(BlueprintValidationError):
            normalize_chapter_content({"scene_beats": [{"id": "s1", field: value}]})


def test_chapter_contract_patch_carries_goals_and_the_planning_block():
    content = normalize_chapter_content({
        "title": "第一章",
        "goals": [{"id": "g1", "text": "目标"}],
        "direction": "走向",
        "references": [{"kind": "entity", "id": "e1"}],
    })

    patch = chapter_contract_patch(content)

    assert patch["goals"] == [{"id": "g1", "text": "目标"}]
    assert patch["blueprint"]["schema_version"] == BLUEPRINT_SCHEMA_VERSION
    assert patch["blueprint"]["direction"] == "走向"
    assert patch["blueprint"]["references"] == [{"kind": "entity", "id": "e1"}]
    # 采用前没有 adopted 指针；指针由采用事务写入，不由内容自带。
    assert "adopted_revision_id" not in patch["blueprint"]


def test_cursors_are_versioned_scoped_and_stale_is_explicit():
    fingerprint = list_fingerprint([{"id": "a"}])
    cursor = encode_cursor({"p": "alpha", "s": "chapters", "fp": fingerprint, "after": "章节/1.md"})
    payload = decode_cursor(cursor)
    assert payload["after"] == "章节/1.md"

    assert_cursor_list(payload, project_id="alpha", scope_key="chapters", fingerprint=fingerprint)

    moved = list_fingerprint([{"id": "b"}])
    with pytest.raises(BlueprintCursorStale):
        assert_cursor_list(payload, project_id="alpha", scope_key="chapters", fingerprint=moved)
    with pytest.raises(BlueprintValidationError):
        assert_cursor_list(payload, project_id="beta", scope_key="chapters", fingerprint=fingerprint)
    with pytest.raises(BlueprintValidationError):
        assert_cursor_list(payload, project_id="alpha", scope_key="other", fingerprint=fingerprint)

    with pytest.raises(BlueprintValidationError):
        decode_cursor("not-a-cursor")
    older = base64.urlsafe_b64encode(json.dumps({"v": 99, "p": "alpha"}).encode()).decode()
    with pytest.raises(BlueprintValidationError):
        decode_cursor(older)
    with pytest.raises(BlueprintValidationError):
        decode_cursor(None)
