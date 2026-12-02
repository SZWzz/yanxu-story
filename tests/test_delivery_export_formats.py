"""交付导出 EPUB / DOCX（2026-11-24 创作者缺失功能 1）。

审计发现：交付面板 `FORMATS = ['markdown', 'html']`，`DELIVERY_FORMATS` 也只有这两个。
投稿、给编辑、自己排版都要 EPUB/DOCX。

**不引入 `python-docx` / `ebooklib`**：AGENTS.md 要求「优先标准库」，且这两个库会带
一串传递依赖。手写最小 OOXML / EPUB 约 120 行，可控。

判据钉的是「产物真的能被标准库读回」——不是「函数返回了 bytes」。
"""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import DELIVERY_FORMATS, NarrativeStore
from backend.story_state import StoryStateStore


def make_chapter(tmp_path, *, title="第一章", content="雾从河面升起。", status="completed"):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(note_path=f"{title}.md", title=title, content=content, status=status)
    return store, adapter, chapter


def make_delivery(tmp_path, fmt, *, chapters=(("第一章", "雾从河面升起。"), ("第二章", "天亮之前，雾散了。"))):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    for title, content in chapters:
        adapter.create(note_path=f"{title}.md", title=title, content=content, status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    return narrative.create_delivery(format=fmt, title="夜航船")


def test_epub_and_docx_are_declared_formats():
    assert {"epub", "docx"} <= DELIVERY_FORMATS


def test_epub_is_a_zip_with_mimetype_first_and_uncompressed(tmp_path):
    """EPUB 规范：`mimetype` 必须是**第一个**条目且不压缩，否则阅读器拒收。"""
    artifact = make_delivery(tmp_path, "epub")
    with open(artifact["artifact_path"], "rb") as handle:
        raw = handle.read()

    assert raw[:2] == b"PK", "EPUB 不是 ZIP"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype", f"第一个条目必须是 mimetype，实际是 {names[0]}"
        info = archive.getinfo("mimetype")
        assert info.compress_type == zipfile.ZIP_STORED, "mimetype 必须不压缩"
        assert archive.read("mimetype") == b"application/epub+zip"
        assert "META-INF/container.xml" in names
        assert "OEBPS/content.opf" in names
        # 每章一个 XHTML
        chapters = [name for name in names if name.startswith("OEBPS/chapter-")]
        assert len(chapters) == 2, f"应有 2 个章节文件，实际 {chapters}"


def test_epub_content_opf_is_valid_xml_and_lists_every_chapter(tmp_path):
    artifact = make_delivery(tmp_path, "epub")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        opf = ElementTree.fromstring(archive.read("OEBPS/content.opf"))
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))

    ns = {"opf": "http://www.idpf.org/2007/opf"}
    manifest = opf.findall(".//opf:manifest/opf:item", ns)
    spine = opf.findall(".//opf:spine/opf:itemref", ns)
    assert len(manifest) >= 2
    assert len(spine) == 2, "spine 要按顺序列出两章"
    # container.xml 要指向 content.opf
    assert "content.opf" in ElementTree.tostring(container, encoding="unicode")


def test_epub_keeps_chapter_titles_and_prose(tmp_path):
    artifact = make_delivery(tmp_path, "epub")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        text = "".join(
            archive.read(name).decode("utf-8")
            for name in archive.namelist()
            if name.startswith("OEBPS/chapter-")
        )
    assert "第一章" in text
    assert "雾从河面升起" in text
    assert "第二章" in text
    assert "雾散了" in text


def test_docx_is_a_zip_with_the_minimal_ooxml_parts(tmp_path):
    artifact = make_delivery(tmp_path, "docx")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        names = archive.namelist()
        assert "[Content_Types].xml" in names
        assert "word/document.xml" in names
        assert "_rels/.rels" in names


def test_docx_parts_are_valid_xml(tmp_path):
    """命名空间写错会让 Word 报「文件损坏」——所以这里真的解析一遍。"""
    artifact = make_delivery(tmp_path, "docx")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        for name in ("[Content_Types].xml", "_rels/.rels", "word/document.xml"):
            ElementTree.fromstring(archive.read(name))


def test_docx_keeps_chapter_titles_and_prose(tmp_path):
    artifact = make_delivery(tmp_path, "docx")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    assert "第一章" in document
    assert "雾从河面升起" in document
    assert "第二章" in document
    assert "雾散了" in document


def test_the_declared_mime_types_are_the_standard_ones(tmp_path):
    # 两种格式各用独立目录：同一 tmp_path 建两次章节会撞「chapter already exists」。
    epub = make_delivery(tmp_path / "epub", "epub")
    docx = make_delivery(tmp_path / "docx", "docx")
    # `mime` 落在 artifact 的 manifest 里（`_decode_delivery` 把它解出来）。
    assert epub["manifest"]["mime"] == "application/epub+zip"
    assert docx["manifest"]["mime"] == (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


def test_an_unknown_format_is_still_refused(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    with pytest.raises(Exception):
        narrative.preview_delivery(format="pdf")
