from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project


def test_model_settings_are_process_local_and_redacted(tmp_path: Path):
    session = open_project(tmp_path / "settings")
    saved = api_request(session, "PUT", "/api/v1/settings/model", {"base_url": "http://127.0.0.1:11434/v1", "model": "local", "api_key": "secret-key"})
    assert saved.status == 200
    assert saved.json["settings"]["has_api_key"] is True
    assert "secret-key" not in str(saved.json)

    loaded = api_request(session, "GET", "/api/v1/settings/model")
    assert loaded.json["settings"]["api_key_hint"].endswith("-key")
    assert "secret-key" not in str(loaded.json)

    cleared = api_request(session, "PUT", "/api/v1/settings/model", {"clear_api_key": True})
    assert cleared.json["settings"]["has_api_key"] is False
