"""Tests for pure-stdlib manuscript import (.txt / .docx / .md with chapter splitting)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main


def _build_docx(paragraphs: list[tuple[str, str | None]]) -> bytes:
    """Create a minimal valid DOCX with optional paragraph styles (e.g., Heading1)."""
    body_parts: list[str] = []
    for text, style in paragraphs:
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        escaped = (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        body_parts.append(f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{escaped}</w:t></w:r></w:p>')
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body_parts)}</w:body></w:document>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def _setup_client(monkeypatch, tmp_path: Path) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    for pid, name in (("imp-a", "导入测试甲"), ("imp-b", "导入测试乙")):
        res = client.post("/api/story/projects", json={"project_id": pid, "name": name})
        assert res.status_code in (200, 201), res.text
    return client


def test_import_preview_and_commit_utf8_txt_chinese_chapters(monkeypatch, tmp_path: Path) -> None:
    client = _setup_client(monkeypatch, tmp_path)
    manuscript = (
        "序言\n"
        "这是一段开篇导语。\n\n"
        "第一章 雨夜来客\n"
        "雨点打在青石板上。\n\n"
        "第二章 孤灯\n"
        "油灯将灭未灭。\n"
    )
    prev = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("novel.txt", manuscript.encode("utf-8"), "text/plain")},
        data={"split_mode": "auto"},
    )
    assert prev.status_code == 200, prev.text
    data = prev.json()
    assert data["encoding"] == "utf-8"
    assert len(data["items"]) == 3
    assert data["items"][0]["title"] == "序言"
    assert "第一章" in data["items"][1]["title"]
    assert "第二章" in data["items"][2]["title"]
    assert data["items"][1]["char_count"] > 0

    commit = client.post(
        "/api/notes/import/commit",
        params={"project_id": "imp-a"},
        json={
            "target_dir": "正文",
            "register_chapters": True,
            "items": data["items"],
        },
    )
    assert commit.status_code == 200, commit.text
    result = commit.json()
    assert result["created"] == 3
    assert result["registered_chapters"] == 3

    # Verify isolation: imp-a has the files, imp-b does not
    notes_a = Path(main.get_project_notes_dir("imp-a"))
    notes_b = Path(main.get_project_notes_dir("imp-b"))
    assert (notes_a / "正文").is_dir()
    assert len(list((notes_a / "正文").glob("*.md"))) == 3
    assert not (notes_b / "正文").exists()

    chapters_a = client.get("/api/story/chapters", params={"project_id": "imp-a"}).json()["chapters"]
    chapters_b = client.get("/api/story/chapters", params={"project_id": "imp-b"}).json()["chapters"]
    assert len(chapters_a) == 3
    assert len(chapters_b) == 0


def test_import_preview_gb18030_txt_and_chapter_english_pattern(monkeypatch, tmp_path: Path) -> None:
    client = _setup_client(monkeypatch, tmp_path)
    manuscript = "Chapter 1 Dawn\nThe fog lifted slowly.\n\nChapter 2 Harbor\nA bell rang.\n"
    prev = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("eng.txt", manuscript.encode("utf-8"), "text/plain")},
        data={"split_mode": "auto"},
    )
    assert prev.status_code == 200, prev.text
    assert [it["title"] for it in prev.json()["items"]] == ["Chapter 1 Dawn", "Chapter 2 Harbor"]

    cn_text = "第1卷 启程\n出发前夜。\n\n第1章 风起\n长风吹过山谷。\n"
    prev_gb = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("legacy.txt", cn_text.encode("gb18030"), "text/plain")},
        data={"split_mode": "auto"},
    )
    assert prev_gb.status_code == 200, prev_gb.text
    body = prev_gb.json()
    assert body["encoding"] == "gb18030"
    assert len(body["items"]) == 2
    assert "长风吹过山谷" in body["items"][1]["content"]

    single = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("legacy.txt", cn_text.encode("gb18030"), "text/plain")},
        data={"split_mode": "single"},
    )
    assert single.status_code == 200, single.text
    assert len(single.json()["items"]) == 1


def test_import_preview_docx_and_rejects_malicious_or_invalid_zip(monkeypatch, tmp_path: Path) -> None:
    client = _setup_client(monkeypatch, tmp_path)
    docx_bytes = _build_docx([
        ("第一章 渡口", "Heading1"),
        ("摆渡人点亮了灯笼。", None),
        ("第二章 对岸", "Heading1"),
        ("岸上有旧友等待。", None),
    ])
    prev = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("draft.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"split_mode": "auto"},
    )
    assert prev.status_code == 200, prev.text
    items = prev.json()["items"]
    assert len(items) == 2
    assert "渡口" in items[0]["title"]
    assert "摆渡人点亮了灯笼" in items[0]["content"]
    assert "对岸" in items[1]["title"]

    # Invalid docx (not a zip)
    bad = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("broken.docx", b"not a zip file", "application/octet-stream")},
    )
    assert bad.status_code == 400, bad.text

    # Zip with path traversal entry
    trav = io.BytesIO()
    with zipfile.ZipFile(trav, "w") as zf:
        zf.writestr("../../evil.xml", "<x/>")
        zf.writestr("word/document.xml", "<w:document/>")
    trav_res = client.post(
        "/api/notes/import/preview",
        params={"project_id": "imp-a"},
        files={"file": ("evil.docx", trav.getvalue(), "application/octet-stream")},
    )
    assert trav_res.status_code == 400, trav_res.text

    # Zip bomb ratio check via direct module call
    from backend.manuscript_import import parse_manuscript_upload

    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", ("A" * (6 * 1024 * 1024)).encode("utf-8"))
    with pytest.raises(ValueError):
        parse_manuscript_upload("bomb.docx", bomb_buf.getvalue(), split_mode="auto")
