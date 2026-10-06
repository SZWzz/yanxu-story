from backend.http.routers.story_records import list_story_entity_types


def _run_sync_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as completed:
        return completed.value
    raise AssertionError("the route suspended and requires asynchronous I/O")


def test_entity_kind_catalog_labels_all_stored_kinds_and_marks_creation_mode():
    result = _run_sync_route(list_story_entity_types())
    rows = {row["id"]: row for row in result["entity_types"]}

    assert set(rows) == {
        # AM09：`generic` 是承载项目自定义类型的有限后台 kind（由类型服务创建，旧入口不放行）。
        "generic",
        "world",
        "character",
        "organization",
        "faction",
        "place",
        "location",
        "term",
        "world_rule",
        "object",
        "item",
        "event",
        "thread",
        "fact",
    }
    assert rows["world"] == {
        "id": "world",
        "label": "世界",
        "creation_mode": "entity",
        "canonical_kind": "world",
    }
    assert rows["place"] == {
        "id": "place",
        "label": "地点",
        "creation_mode": "entity",
        "canonical_kind": "place",
    }
    assert rows["location"] == {
        "id": "location",
        "label": "地点",
        "creation_mode": "legacy_alias",
        "canonical_kind": "place",
    }
    assert rows["item"]["creation_mode"] == "legacy_alias"
    assert rows["item"]["canonical_kind"] == "object"
    assert rows["event"]["creation_mode"] == "specialized"
    assert rows["thread"]["creation_mode"] == "specialized"
    assert rows["fact"]["creation_mode"] == "specialized"
