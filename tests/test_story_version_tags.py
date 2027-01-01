"""Tags stay with the version the author reviewed, including punctuation in a name."""

import pytest
from fastapi.testclient import TestClient

from backend import main


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as api:
        assert api.post("/api/story/projects", json={"project_id": "alpha", "name": "信鸥"}).is_success
        yield api


def _save(client, message):
    response = client.post("/api/story/commits?project_id=alpha", json={"message": message})
    assert response.is_success, response.text
    return response.json()["id"]


def _mark(client, version, name, expected=""):
    return client.post(
        f"/api/story/commits/{version}/tags?project_id=alpha",
        json={"name": name, "expected_commit_id": expected},
    )


def _tags(client):
    return {row["name"]: row["commit_id"] for row in client.get("/api/story/commits?project_id=alpha").json()["tags"]}


def test_tag_names_with_reserved_path_characters_can_be_removed(client):
    version = _save(client, "一校")
    for name in ("一校 / 二校", "../", "..", "作品？& #"):
        assert _mark(client, version, name).is_success
        response = client.delete(
            "/api/story/commit-tags",
            params={"project_id": "alpha", "name": name, "expected_commit_id": version},
        )
        assert response.is_success, response.text
        assert response.json() == {"name": name, "deleted": True}
    assert not _tags(client)


def test_a_stale_tag_view_cannot_move_or_erase_a_mark(client):
    original = _save(client, "一校")
    revised = _save(client, "二校")
    assert _mark(client, original, "付印").is_success
    assert _mark(client, revised, "付印").status_code in (400, 409)
    assert _tags(client) == {"付印": original}
    assert _mark(client, revised, "付印", original).is_success
    response = client.delete(
        "/api/story/commit-tags/付印", params={"project_id": "alpha", "expected_commit_id": original},
    )
    assert response.status_code in (400, 409)
    assert _tags(client) == {"付印": revised}
    assert client.delete("/api/story/commit-tags/付印?project_id=alpha").is_success
    assert not _tags(client)


def test_longer_names_do_not_silently_move_tags_with_a_shared_prefix(client):
    original = _save(client, "一校")
    next_version = _save(client, "二校")
    name = "稿" * 60
    assert _mark(client, original, name).is_success
    assert _mark(client, next_version, name + "甲").status_code in (400, 422)
    assert client.delete("/api/story/commit-tags/" + name + "甲?project_id=alpha").status_code in (400, 422)
    assert _tags(client) == {name: original}
