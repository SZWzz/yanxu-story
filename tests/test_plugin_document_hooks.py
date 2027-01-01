"""The editor's own write/read path must run plugin content hooks.

The legacy `/api/notes/*` routes already dispatch `on_note_save`/`on_note_load`, but the
editor writes through `PUT /api/documents/{id}/content` and reads through
`GET /api/documents/{id}?include=content`. Before this test those routes skipped the
plugin host entirely, so a transform plugin (encrypt on save, decrypt on load) worked for
imports and exports but not for daily writing.
"""

from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient

from backend import main
from backend.http.routers import documents as documents_router


class _RecordingManager:
    def __init__(self, *, save_prefix: str = "", load_prefix: str = ""):
        self.calls: list[tuple[str, str, str]] = []
        self.save_prefix = save_prefix
        self.load_prefix = load_prefix

    def dispatch(self, hook: str, **kwargs):
        content = kwargs.get("content")
        self.calls.append((hook, kwargs.get("note_path"), content))
        if hook == "on_note_save":
            return f"{self.save_prefix}{content}"
        if hook == "on_note_load":
            return f"{self.load_prefix}{content}"
        return None


def _notes_client(monkeypatch, tmp_path, project_id: str):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": project_id}
    )
    assert created.status_code == 200, created.text
    notes = tmp_path / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return client, notes


def _register_one(client, notes, project_id: str, name: str):
    target = notes / name
    target.write_text("# 原文\n", encoding="utf-8")
    scanned = client.post("/api/documents/scan", params={"project_id": project_id})
    assert scanned.status_code == 200, scanned.text
    listed = client.get("/api/documents", params={"project_id": project_id, "limit": 500})
    document = next(
        row for row in listed.json()["documents"] if row["path"] == name
    )
    fingerprint = hashlib.sha256(target.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    return document["document_id"], fingerprint


def test_document_save_dispatches_on_note_save_and_stores_the_transformed_content(
    monkeypatch, tmp_path
):
    client, notes = _notes_client(monkeypatch, tmp_path, "hook-save")
    document_id, fingerprint = _register_one(client, notes, "hook-save", "章节.md")
    manager = _RecordingManager(save_prefix="[plugin]\n")
    monkeypatch.setattr(documents_router, "get_plugin_manager", lambda: manager)

    saved = client.put(
        f"/api/documents/{document_id}/content?project_id=hook-save",
        json={
            "content": "# 作者新写\n",
            "expected_fingerprint": fingerprint,
            "operation_id": "plugin-save-1",
        },
    )

    assert saved.status_code == 200, saved.text
    assert (notes / "章节.md").read_text(encoding="utf-8") == "[plugin]\n# 作者新写\n"
    assert manager.calls == [("on_note_save", "章节.md", "# 作者新写\n")]


def test_document_read_dispatches_on_note_load_without_changing_the_stored_fingerprint(
    monkeypatch, tmp_path
):
    client, notes = _notes_client(monkeypatch, tmp_path, "hook-load")
    document_id, fingerprint = _register_one(client, notes, "hook-load", "章节.md")
    manager = _RecordingManager(load_prefix="# 解密后\n")
    monkeypatch.setattr(documents_router, "get_plugin_manager", lambda: manager)

    read = client.get(
        f"/api/documents/{document_id}",
        params={"project_id": "hook-load", "include": "content"},
    )

    assert read.status_code == 200, read.text
    document = read.json()["document"]
    assert document["content"] == "# 解密后\n# 原文\n"
    # 指纹指向按文稿规则统一换行后的原文，插件只改变展示内容。
    assert document["content_fingerprint"] == fingerprint
    assert manager.calls == [("on_note_load", "章节.md", "# 原文\n")]
