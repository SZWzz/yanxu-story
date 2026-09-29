from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.utils import save_uploaded_image


def test_upload_route_delegates_to_the_attachment_service():
    import ast

    from backend.http.routers import workspace
    from backend.attachment_service import save_uploaded_image as service_owner

    source_path = Path(workspace.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [
        (node.module or "", {alias.name for alias in node.names})
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]

    assert any(
        module.endswith("attachment_service") and "save_uploaded_image" in names
        for module, names in imports
    )
    assert callable(service_owner)


@pytest.mark.parametrize("destination_kind", ["symlink", "traversal"])
def test_upload_rejects_an_escaping_parent_before_creating_attachment_directory(
    tmp_path, destination_kind
):
    notes = tmp_path / "vault"
    notes.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    if destination_kind == "symlink":
        (notes / "chapter").symlink_to(outside, target_is_directory=True)
        note_path = "chapter/note.md"
    else:
        note_path = "../outside/note.md"

    result = save_uploaded_image(str(notes), note_path, "image.png", b"png-data")

    assert result is None
    assert not (outside / "_attachments").exists()


def test_upload_keeps_regular_attachment_and_drawing_paths_usable(tmp_path):
    notes = tmp_path / "vault"
    notes.mkdir()

    attachment = save_uploaded_image(str(notes), "chapter/note.md", "地图.png", b"attachment")
    drawing = save_uploaded_image(
        str(notes),
        "",
        "drawing.png",
        b"drawing",
        sibling_folder="chapter",
    )

    assert attachment is not None and attachment.startswith("chapter/_attachments/地图-")
    assert drawing is not None and drawing.startswith("chapter/drawing-")
    assert (notes / attachment).read_bytes() == b"attachment"
    assert (notes / drawing).read_bytes() == b"drawing"


def test_upload_media_route_does_not_create_outside_attachments(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path / "vault"))
    outside = tmp_path / "outside"
    outside.mkdir()

    with TestClient(main.app) as client:
        created = client.post(
            "/api/story/projects",
            json={"project_id": "alpha", "name": "附件边界"},
        )
        assert created.status_code == 200
        notes = Path(main.get_project_notes_dir("alpha", create=True))
        (notes / "chapter").symlink_to(outside, target_is_directory=True)

        response = client.post(
            "/api/upload-media?project_id=alpha",
            data={"note_path": "chapter/note.md"},
            files={"file": ("image.png", b"png-data", "image/png")},
        )

    assert response.status_code >= 400
    assert not (outside / "_attachments").exists()
