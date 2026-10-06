"""AM05：有界资料库投影（服务层）。

要钉住的是“数与页永远一致”：总数与类型计数来自**完整筛选**而不是当前页；
搜索覆盖 名字/简介/别名/标签；历史别名并到一个类型键但行保留自己的 kind；
一个页面只读一次标签（不是每条资料一问）。
"""

from __future__ import annotations

import pytest

from backend import story_material_library as library_module
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_library import MaterialLibraryService, kinds_for_type_key
from backend.story_material_preferences import MaterialPreferencesService
from backend.story_material_type_service import MaterialTypeService
from backend.story_state import StoryStateError
from material_fixtures import material_notes, material_store


def _setup(tmp_path):
    store = material_store(tmp_path)
    return store, MaterialLibraryService(store), MaterialPreferencesService(store)


def _entity(store, kind: str, name: str, **over):
    return store.create_entity(kind=kind, name=name, **over)


def _highlight(preferences, entity_id: str, order: int) -> None:
    before = preferences.read(entity_id)
    preferences.patch(
        entity_id,
        {"highlight_order": order},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )


def test_highlight_outside_the_first_page_is_returned(tmp_path):
    store, library, preferences = _setup(tmp_path)
    rows = [_entity(store, "character", f"人物{index:03d}") for index in range(60)]
    _highlight(preferences, rows[-1]["id"], 0)

    page = library.query(limit=50)
    assert page["total"] == 60
    assert page["has_more"] is True
    assert rows[-1]["id"] not in [item["id"] for item in page["items"]]

    highlights = library.highlights()
    assert [item["id"] for item in highlights["items"]] == [rows[-1]["id"]]
    assert highlights["total"] == 1


def test_legacy_aliases_share_one_type_key_but_keep_their_own_kind(tmp_path):
    store, library, _preferences = _setup(tmp_path)
    place = _entity(store, "place", "雾港")
    location = _entity(store, "location", "旧灯塔")
    obj = _entity(store, "object", "铜钥匙")
    item = _entity(store, "item", "旧钥匙")

    page = library.query()
    by_id = {item["id"]: item for item in page["items"]}

    assert by_id[place["id"]]["type_id"] == "builtin:place"
    assert by_id[location["id"]]["type_id"] == "builtin:place"
    assert by_id[location["id"]]["kind"] == "location"
    assert by_id[item["id"]]["type_id"] == "builtin:object"
    assert by_id[item["id"]]["kind"] == "item"
    assert page["type_counts"] == {"builtin:place": 2, "builtin:object": 2}

    # 排序另有专门的用例；这里只钉“同一个类型键把两个别名都收进来了”。
    assert sorted(item["id"] for item in library.query(type_key="builtin:place")["items"]) == sorted(
        [place["id"], location["id"]]
    )
    assert sorted(item["id"] for item in library.query(type_key="builtin:object")["items"]) == sorted(
        [obj["id"], item["id"]]
    )
    # 类型键覆盖哪些 kind 才是合同；列表顺序只用于 SQL 的 IN 过滤，不作断言（AM10 起由
    # story_material_type_rules 统一投影，顺序是排序后的确定性结果）。
    assert set(kinds_for_type_key("location")) == {"place", "location"}
    assert set(kinds_for_type_key("builtin:object")) == {"object", "item"}
    assert library.query(type_key="builtin:term")["total"] == 0


def test_search_covers_name_summary_aliases_and_tags(tmp_path):
    store, library, preferences = _setup(tmp_path)
    by_name = _entity(store, "character", "顾宁")
    by_summary = _entity(store, "character", "林澈", summary="线索在灯塔")
    by_alias = _entity(store, "place", "雾港", aliases=["旧港"])
    by_tag = _entity(store, "object", "铜钥匙")
    before = preferences.read(by_tag["id"])
    preferences.patch(by_tag["id"], {"tags": ["开仓库"]}, before["revision_id"])

    def found(needle: str) -> list[str]:
        return sorted(item["id"] for item in library.query(q=needle)["items"])

    assert found("顾宁") == [by_name["id"]]
    assert found("灯塔") == [by_summary["id"]]
    assert found("旧港") == [by_alias["id"]]
    assert found("开仓库") == [by_tag["id"]]
    assert found("不存在的词") == []
    assert library.query(q="灯塔")["total"] == 1


def test_like_wildcards_are_literal(tmp_path):
    store, library, _preferences = _setup(tmp_path)
    literal = _entity(store, "character", "百分号%人物")
    plain = _entity(store, "character", "普通人物")

    assert [item["id"] for item in library.query(q="%")["items"]] == [literal["id"]]
    assert plain["id"] not in [item["id"] for item in library.query(q="%")["items"]]
    assert library.query(q="_")["total"] == 0


def test_status_scope_is_explicit(tmp_path):
    store, library, _preferences = _setup(tmp_path)
    active = _entity(store, "character", "在场")
    stale = _entity(store, "character", "待核实", status="stale")
    archived = _entity(store, "character", "归档", status="archived")

    unarchived = library.query()
    assert sorted(item["id"] for item in unarchived["items"]) == sorted([active["id"], stale["id"]])
    assert unarchived["total"] == 2

    only_archived = library.query(status="archived")
    assert [item["id"] for item in only_archived["items"]] == [archived["id"]]

    everything = library.query(status="all")
    assert everything["total"] == 3
    assert sum(everything["type_counts"].values()) == 3


def test_counts_come_from_the_whole_filter_not_the_page(tmp_path):
    store, library, _preferences = _setup(tmp_path)
    for index in range(30):
        _entity(store, "character", f"人物{index:03d}")
    for index in range(20):
        _entity(store, "place", f"地点{index:03d}", summary="沿海")

    page = library.query(limit=10)
    assert len(page["items"]) == 10
    assert page["total"] == 50
    assert page["type_counts"] == {"builtin:character": 30, "builtin:place": 20}

    filtered = library.query(q="沿海", limit=5)
    assert filtered["total"] == 20
    assert filtered["type_counts"] == {"builtin:place": 20}

    deep = library.query(limit=10, offset=45)
    assert deep["has_more"] is False
    assert len(deep["items"]) == 5


def test_sort_by_name_and_updated_are_stable(tmp_path):
    store, library, _preferences = _setup(tmp_path)
    beta = _entity(store, "character", "b人物")
    alpha = _entity(store, "character", "a人物")
    zeta = _entity(store, "character", "z人物")

    by_name = library.query(sort="name")
    assert [item["id"] for item in by_name["items"]] == [alpha["id"], beta["id"], zeta["id"]]

    by_updated = library.query(sort="updated")
    assert [item["id"] for item in by_updated["items"]][0] in {alpha["id"], beta["id"], zeta["id"]}
    assert len(by_updated["items"]) == 3


def test_the_projection_stays_bounded_and_reads_tags_once_per_page(tmp_path, monkeypatch):
    store, library, preferences = _setup(tmp_path)
    for index in range(60):
        entity = _entity(store, "character", f"人物{index:03d}", summary="简介")
        before = preferences.read(entity["id"])
        preferences.patch(
            entity["id"],
            {"tags": [f"标签{index}"], "display_fields": ["goals"]},
            before["revision_id"],
        )

    tag_reads: list[int] = []
    original_tags = library_module.tags_for_entities

    def counted(connection, store_, entity_ids):
        tag_reads.append(len(list(entity_ids)))
        return original_tags(connection, store_, entity_ids)

    # 服务是按名字 import 的，所以要打在服务模块上，不能打仓储模块。
    monkeypatch.setattr(library_module, "tags_for_entities", counted)

    page = library.query(limit=50)
    assert tag_reads == [50], "一整页只该读一次标签"
    assert page["items"][0]["tags"] == ["标签0"]
    assert page["items"][0]["display_fields"] == ["goals"]

    keys = set(page["items"][0])
    assert "profile" not in keys and "facts" not in keys and "cognitions" not in keys
    assert {"id", "kind", "type_id", "type_label", "name", "summary", "aliases", "status",
            "revision_id", "tags", "highlight_order", "display_fields"} <= keys

    tag_reads.clear()
    library.query(limit=200)
    assert tag_reads == [60]


def test_window_and_scope_arguments_are_validated(tmp_path):
    _store, library, _preferences = _setup(tmp_path)

    for bad in (0, -1, 201, True, "50"):
        with pytest.raises(StoryStateError):
            library.query(limit=bad)
    with pytest.raises(StoryStateError):
        library.query(offset=-1)
    with pytest.raises(StoryStateError, match="unsupported material status"):
        library.query(status="recent")
    with pytest.raises(StoryStateError, match="unsupported material sort"):
        library.query(sort="random")


def test_another_project_never_leaks_into_the_counts(tmp_path):
    store, library, _preferences = _setup(tmp_path)
    _entity(store, "character", "顾宁")

    beta_store = material_store(tmp_path, project_id="beta")
    beta_library = MaterialLibraryService(beta_store)
    assert beta_library.query()["total"] == 0
    assert beta_library.query()["type_counts"] == {}

    beta_store.create_entity(kind="character", name="只有在 beta 存在")
    assert beta_library.query()["total"] == 1
    alpha = library.query()
    assert alpha["total"] == 1
    assert [item["name"] for item in alpha["items"]] == ["顾宁"]


def test_highlights_honour_the_same_filters(tmp_path):
    store, library, preferences = _setup(tmp_path)
    place = _entity(store, "place", "雾港")
    other = _entity(store, "place", "旧港", summary="内陆")
    character = _entity(store, "character", "顾宁")
    for order, entity in enumerate((place, other, character)):
        _highlight(preferences, entity["id"], order)

    assert [item["id"] for item in library.highlights()["items"]] == [
        place["id"], other["id"], character["id"],
    ]
    assert [item["id"] for item in library.highlights(type_key="builtin:place")["items"]] == [
        place["id"], other["id"],
    ]
    assert [item["id"] for item in library.highlights(q="内陆")["items"]] == [other["id"]]
    assert library.highlights(limit=2)["has_more"] is True
    assert [item["id"] for item in library.highlights(limit=2, offset=2)["items"]] == [
        character["id"],
    ]


def test_display_values_are_read_once_per_page(tmp_path, monkeypatch):
    """勾到列表里的那两个字段：整页**一条查询**读回值，没有值的条目不编造。"""

    store, library, preferences = _setup(tmp_path)
    fields = MaterialFieldService(store, material_notes(tmp_path))
    filled = _entity(store, "character", "顾宁")
    empty = _entity(store, "character", "林澈")
    unit = _entity(store, "character", "示例人物")
    field = fields.create_field("builtin:character", "灵根", "text")
    other = fields.create_field("builtin:character", "口气", "text")

    for entity, value in ((filled, "天风雷"), (unit, "无")):
        before = fields.read_values(entity["id"])
        fields.write_values(entity["id"], {field["id"]: value}, before["revision_id"])
    for entity in (filled, unit):
        now = preferences.read(entity["id"])
        preferences.patch(
            entity["id"], {"display_fields": [field["id"], other["id"]]}, now["revision_id"]
        )

    calls: list[int] = []
    original = library_repository_display()
    monkeypatch.setattr(original[0], original[1], lambda *args, **kwargs: calls.append(1) or original[2](*args, **kwargs))
    label_calls: list[int] = []
    original_labels = library_repository_labels()
    monkeypatch.setattr(
        original_labels[0],
        original_labels[1],
        lambda *args, **kwargs: label_calls.append(1) or original_labels[2](*args, **kwargs),
    )

    page = library.query(limit=50)
    by_id = {item["id"]: item for item in page["items"]}

    assert len(calls) == 1, "一整页只该读一次显示字段值"
    assert len(label_calls) == 1, "一整页只该读一次显示字段标签"
    # 标签是字段定义：没填值的条目也照样拿得到（界面才能显示“勾了但没填”）。
    assert page["display_field_labels"] == {
        field["id"]: "灵根",
        other["id"]: "口气",
    }
    assert by_id[empty["id"]]["display_values"] == {}
    assert by_id[filled["id"]]["display_values"] == {field["id"]: "天风雷"}
    assert by_id[unit["id"]]["display_values"] == {field["id"]: "无"}
    assert by_id[empty["id"]]["display_values"] == {}
    assert by_id[filled["id"]]["display_fields"] == [field["id"], other["id"]]


def library_repository_labels():
    from backend import story_material_library as library_module
    from backend import story_material_library_repository as repo_module

    return (library_module, "display_field_labels", repo_module.display_field_labels)


def library_repository_display():
    from backend import story_material_library as library_module
    from backend import story_material_library_repository as repo_module

    return (library_module, "display_values_for_page", repo_module.display_values_for_page)


def test_custom_type_filter_uses_the_binding_not_the_base_kind(tmp_path):
    """按作者自定义类型筛选：只看绑到那个类型的条目，不是“同 base_kind 都算”。"""

    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    kindred = types.create_type("种族", base_kind="organization")
    faith = types.create_type("信仰", base_kind="organization")
    bound_kindred = types.create_material(kindred["id"], "雾海族")
    bound_faith = types.create_material(faith["id"], "灯塔教")
    plain = store.create_entity(kind="organization", name="无类型商会")

    page = MaterialLibraryService(store).query(type_key=kindred["id"], limit=50)

    assert [item["id"] for item in page["items"]] == [bound_kindred["id"]]
    assert page["total"] == 1
    assert page["type_counts"] == {kindred["id"]: 1}
    assert plain["id"] not in {item["id"] for item in page["items"]}
    assert bound_faith["id"] not in {item["id"] for item in page["items"]}


def test_bound_entries_report_the_author_type_in_the_projection(tmp_path):
    store = material_store(tmp_path)
    types = MaterialTypeService(store, material_notes(tmp_path))
    row = types.create_type("种族", base_kind="organization")
    entry = types.create_material(row["id"], "雾海族")
    character = store.create_entity(kind="character", name="顾宁")

    page = MaterialLibraryService(store).query(limit=50)
    by_id = {item["id"]: item for item in page["items"]}

    # 绑定了作者类型的条目：投影就用作者的类型名，而不是它底下的 builtin 投影。
    assert by_id[entry["id"]]["type_id"] == row["id"]
    assert by_id[entry["id"]]["type_label"] == "种族"
    assert by_id[entry["id"]]["base_kind"] == "organization"
    # 没绑定的预设条目照旧。
    assert by_id[character["id"]]["type_id"] == "builtin:character"
    assert by_id[character["id"]]["type_label"] == "人物"
    # 计数也按作者类型分组。
    assert page["type_counts"] == {row["id"]: 1, "builtin:character": 1}


def test_unknown_or_cross_project_type_is_refused(tmp_path):
    store = material_store(tmp_path)
    other = material_store(tmp_path, project_id="beta")
    row = MaterialTypeService(other, material_notes(tmp_path, "notes-beta")).create_type(
        "种族", base_kind="generic"
    )

    with pytest.raises(StoryStateError):
        MaterialLibraryService(store).query(type_key=row["id"])


def test_bound_entries_carry_the_author_type_icon_and_color(tmp_path):
    """作者给类型挑的图标/颜色要跟着绑定条目走；预设条目不冒充有图标。"""

    store = material_store(tmp_path)
    types = MaterialTypeService(store, material_notes(tmp_path))
    row = types.create_type("种族", base_kind="organization")
    bound = types.create_material(row["id"], "雾海族")
    plain = store.create_entity(kind="character", name="顾宁")
    types.patch_type(row["id"], {"icon": "star", "color_token": "accent"}, row["revision_id"])

    page = MaterialLibraryService(store).query(limit=50)
    by_id = {item["id"]: item for item in page["items"]}

    assert by_id[bound["id"]]["icon"] == "star"
    assert by_id[bound["id"]]["color_token"] == "accent"
    # 预设条目形状一致，但值是 null（不是“猜一个图标”）。
    assert by_id[plain["id"]]["icon"] is None
    assert by_id[plain["id"]]["color_token"] is None
