"""Focused tests for read-only delivery cover listing and preview endpoints."""

from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _setup_client(monkeypatch, tmp_path: Path) -> tuple[TestClient, Path]:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": "cover-proj", "name": "封面测试作品"})
    assert res.status_code in (200, 201), res.text
    return client, vault


def test_list_and_preview_valid_covers_skips_hidden_and_fake_images(monkeypatch, tmp_path: Path) -> None:
    client, _vault = _setup_client(monkeypatch, tmp_path)
    notes_root = Path(main.get_project_notes_dir("cover-proj", create=True))
    assets = notes_root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "cover.png").write_bytes(PNG_1X1)
    (assets / "fake.png").write_bytes(b"not a real png")
    hidden = notes_root / ".storyide"
    hidden.mkdir(exist_ok=True)
    (hidden / "secret.png").write_bytes(PNG_1X1)

    res = client.get("/api/story/deliveries/covers", params={"project_id": "cover-proj"})
    assert res.status_code == 200, res.text
    covers = res.json()["covers"]
    assert [c["path"] for c in covers] == ["assets/cover.png"]

    preview = client.get(
        "/api/story/deliveries/cover-preview",
        params={"project_id": "cover-proj", "path": "assets/cover.png"},
    )
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/png"
    assert preview.content == PNG_1X1


def test_cover_preview_rejects_traversal_and_fake_image(monkeypatch, tmp_path: Path) -> None:
    client, _vault = _setup_client(monkeypatch, tmp_path)
    notes_root = Path(main.get_project_notes_dir("cover-proj", create=True))
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG_1X1)
    (notes_root / "fake.png").write_bytes(b"plain text")

    for bad_path in ("../outside.png", str(outside), "fake.png"):
        res = client.get(
            "/api/story/deliveries/cover-preview",
            params={"project_id": "cover-proj", "path": bad_path},
        )
        assert res.status_code in (400, 404), f"{bad_path} -> {res.status_code}: {res.text}"


def test_delivery_covers_are_isolated_per_project_notes_root(monkeypatch, tmp_path: Path) -> None:
    client, _vault = _setup_client(monkeypatch, tmp_path)
    res_b = client.post("/api/story/projects", json={"project_id": "cover-proj-b", "name": "第二个作品"})
    assert res_b.status_code in (200, 201), res_b.text

    notes_a = Path(main.get_project_notes_dir("cover-proj", create=True))
    notes_b = Path(main.get_project_notes_dir("cover-proj-b", create=True))
    assert notes_a.resolve() != notes_b.resolve()

    (notes_a / "assets").mkdir(parents=True, exist_ok=True)
    (notes_a / "assets" / "a-only.png").write_bytes(PNG_1X1)
    (notes_b / "assets").mkdir(parents=True, exist_ok=True)
    (notes_b / "assets" / "b-only.png").write_bytes(PNG_1X1)

    covers_a = client.get("/api/story/deliveries/covers", params={"project_id": "cover-proj"}).json()["covers"]
    covers_b = client.get("/api/story/deliveries/covers", params={"project_id": "cover-proj-b"}).json()["covers"]
    assert [c["path"] for c in covers_a] == ["assets/a-only.png"]
    assert [c["path"] for c in covers_b] == ["assets/b-only.png"]

    leak = client.get(
        "/api/story/deliveries/cover-preview",
        params={"project_id": "cover-proj-b", "path": "assets/a-only.png"},
    )
    assert leak.status_code in (400, 404), leak.text


def test_upload_delivery_cover_validates_and_supports_epub_docx_export(monkeypatch, tmp_path: Path) -> None:
    client, _vault = _setup_client(monkeypatch, tmp_path)
    res_b = client.post("/api/story/projects", json={"project_id": "cover-proj-b", "name": "上传封面作品"})
    assert res_b.status_code in (200, 201), res_b.text

    # Reject invalid magic bytes
    bad = client.post(
        "/api/story/deliveries/covers/upload",
        params={"project_id": "cover-proj-b"},
        files={"file": ("fake.png", b"not-an-image", "image/png")},
    )
    assert bad.status_code == 400, bad.text

    # Reject oversized payload (> 5 MiB)
    too_big = PNG_1X1 + b"\x00" * (5 * 1024 * 1024)
    big = client.post(
        "/api/story/deliveries/covers/upload",
        params={"project_id": "cover-proj-b"},
        files={"file": ("huge.png", too_big, "image/png")},
    )
    assert big.status_code in (400, 413), big.text

    # Valid upload with traversal filename gets sanitized into covers/
    ok = client.post(
        "/api/story/deliveries/covers/upload",
        params={"project_id": "cover-proj-b"},
        files={"file": ("../../my cover!.png", PNG_1X1, "image/png")},
    )
    assert ok.status_code == 200, ok.text
    uploaded = ok.json()
    assert uploaded["path"].startswith("covers/")
    assert ".." not in uploaded["path"]
    assert uploaded["media_type"] == "image/png"
    assert uploaded["size_bytes"] == len(PNG_1X1)

    # Not visible to project A
    covers_a = client.get("/api/story/deliveries/covers", params={"project_id": "cover-proj"}).json()["covers"]
    assert uploaded["path"] not in [c["path"] for c in covers_a]

    # Visible and previewable in project B
    covers_b = client.get("/api/story/deliveries/covers", params={"project_id": "cover-proj-b"}).json()["covers"]
    assert uploaded["path"] in [c["path"] for c in covers_b]
    preview = client.get(
        "/api/story/deliveries/cover-preview",
        params={"project_id": "cover-proj-b", "path": uploaded["path"]},
    )
    assert preview.status_code == 200
    assert preview.content == PNG_1X1

    # Can export EPUB and DOCX using the uploaded cover on a non-default project
    ch = client.post(
        "/api/story/chapters?project_id=cover-proj-b",
        json={"note_path": "chapters/c1.md", "title": "第一章", "content": "海风吹过灯塔。"},
    )
    assert ch.status_code == 200, ch.text
    ch_id = ch.json()["id"]
    upd = client.patch(f"/api/story/chapters/{ch_id}?project_id=cover-proj-b", json={"status": "completed"})
    assert upd.status_code == 200, upd.text
    for fmt in ("epub", "docx"):
        dres = client.post(
            "/api/story/deliveries?project_id=cover-proj-b",
            json={"format": fmt, "cover_path": uploaded["path"]},
        )
        assert dres.status_code == 200, f"{fmt}: {dres.text}"
