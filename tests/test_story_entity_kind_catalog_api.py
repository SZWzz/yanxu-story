import pytest
from fastapi import HTTPException

from backend.http.routers import story_records


def _run_sync_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as completed:
        return completed.value
    raise AssertionError("the route suspended and requires asynchronous I/O")


class _Store:
    def create_entity(self, **kwargs):
        return {
            "id": "ent-legacy",
            "kind": kwargs["kind"],
            "name": kwargs["name"],
            "summary": kwargs["summary"],
        }


@pytest.mark.parametrize("kind", ["location", "item", "event", "thread", "fact"])
def test_generic_entity_api_rejects_alias_and_specialized_kinds(monkeypatch, kind):
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: _Store())
    monkeypatch.setattr(
        story_records,
        "get_project_notes_dir",
        lambda project_id=None, *, create=False: "unused-notes",
    )
    monkeypatch.setattr(
        story_records,
        "sync_story_record",
        lambda *args, **kwargs: {"status": "not_linked"},
    )

    with pytest.raises(HTTPException) as raised:
        _run_sync_route(
            story_records.create_story_entity(
                {"kind": kind, "name": "旧入口测试", "summary": ""}
            )
        )

    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "entity_kind_not_creatable"
