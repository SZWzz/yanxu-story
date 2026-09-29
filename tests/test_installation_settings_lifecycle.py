from __future__ import annotations

from fastapi.testclient import TestClient

from backend import main


def test_project_deletion_preserves_installation_wide_model_settings(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "vault"))

    with TestClient(main.app) as client:
        created = client.post(
            "/api/story/projects",
            json={"project_id": "alpha", "name": "项目设置边界"},
        )
        assert created.status_code == 200

        updated = client.put(
            "/api/story/model-settings?project_id=alpha",
            json={"provider": "glm", "model": "glm-5.2"},
        )
        assert updated.status_code == 200
        assert updated.json()["provider"] == "glm"

        deleted = client.request(
            "DELETE",
            "/api/story/projects/alpha",
            json={"confirm": True},
        )
        assert deleted.status_code == 200

        after = client.get("/api/story/model-settings?project_id=default")

    assert after.status_code == 200
    assert after.json()["provider"] == "glm"
    assert after.json()["model"] == "glm-5.2"
