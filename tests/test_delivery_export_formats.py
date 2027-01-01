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

from path_links import linked_file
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


@pytest.mark.parametrize("fmt", ["epub", "docx"])
def test_binary_renderer_works_in_memory_and_preserves_escaped_text(fmt):
    from backend import story_delivery_renderers

    render = getattr(story_delivery_renderers, f"render_{fmt}")
    assert render is getattr(NarrativeStore, f"_render_{fmt}")
    raw = render(
        "星光 & <雨>", [("卷首 <一>", "一 & 二\n<街角>")],
        author="苏 & 陈", description="<故事>", language="zh-Hant",
        cover=(b"image data", "jpg", "image/jpeg"),
    )
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        chapter = "OEBPS/chapter-1.xhtml" if fmt == "epub" else "word/document.xml"
        metadata = "OEBPS/content.opf" if fmt == "epub" else "docProps/core.xml"
        cover = "OEBPS/cover.jpg" if fmt == "epub" else "word/media/cover.jpg"
        assert archive.read(cover) == b"image data"
        prose = list(ElementTree.fromstring(archive.read(chapter)).itertext())
        assert prose[-3:] == ["卷首 <一>", "一 & 二", "<街角>"]
        fields = set(ElementTree.fromstring(archive.read(metadata)).itertext())
        assert {"星光 & <雨>", "苏 & 陈", "<故事>", "zh-Hant"} <= fields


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


def test_epub_carries_a_navigation_document(tmp_path):
    """EPUB 3 要求有 `nav.xhtml`，并在 OPF 里声明 `properties="nav"`。

    2026-12-08 实测：`_render_epub` 只写 mimetype / container.xml / content.opf /
    chapter-N.xhtml，**没有 nav.xhtml**（`grep -c "nav.xhtml"` = 0）。缺了它，
    部分阅读器不给目录，有的直接报错。
    """
    artifact = make_delivery(tmp_path, "epub")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        names = archive.namelist()
        assert "OEBPS/nav.xhtml" in names, f"EPUB 缺导航文档；实际条目：{names}"
        nav = archive.read("OEBPS/nav.xhtml").decode("utf-8")
        opf = archive.read("OEBPS/content.opf").decode("utf-8")

    # 导航文档要真的列出两章，并且是 EPUB 3 的 nav 形状
    assert 'epub:type="toc"' in nav
    assert "第一章" in nav and "第二章" in nav
    # OPF 必须把 nav 声明成 properties="nav"，否则阅读器不认
    assert 'properties="nav"' in opf


def test_docx_starts_each_chapter_on_a_new_page(tmp_path):
    """每章另起一页，否则十章连成一片连续文字。

    2026-12-08 实测：`_render_docx` 只写 `w:p` / `w:r` / `w:t` / `w:b` / `w:sz`，
    `pageBreakBefore` 出现 0 次。
    """
    artifact = make_delivery(tmp_path, "docx")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        document = archive.read("word/document.xml").decode("utf-8")

    # 两章 → 至少一次分页（第一章在文档开头，不需要分页）
    assert document.count("<w:pageBreakBefore/>") >= 1, (
        "DOCX 没有章节分页；十章会连成一片连续文字"
    )


def test_docx_uses_heading_styles_for_chapter_titles(tmp_path):
    """章节标题要用 Heading 样式，否则 Word 的导航窗格和目录都认不出来。"""
    artifact = make_delivery(tmp_path, "docx")
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        names = archive.namelist()
        document = archive.read("word/document.xml").decode("utf-8")
        assert "word/styles.xml" in names, f"DOCX 缺 styles.xml；实际条目：{names}"
        styles = archive.read("word/styles.xml").decode("utf-8")

    assert 'w:styleId="Heading1"' in styles
    assert 'w:pStyle w:val="Heading1"' in document


def test_delivery_can_export_a_subset_of_chapters(tmp_path):
    """投稿/给编辑常常只要一卷或一章，不该被迫导整本。

    2026-12-08 实测：`create_delivery` 走 `_ordered_delivery_chapters()`，返回全部章节，
    没有 `chapter_ids` 参数 —— 想先导第一卷给人看，做不到。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    first = adapter.create(note_path="第一章.md", title="第一章", content="雾从河面升起。", status="completed")
    adapter.create(note_path="第二章.md", title="第二章", content="天亮之前，雾散了。", status="completed")
    adapter.create(note_path="第三章.md", title="第三章", content="船靠了岸。", status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)

    artifact = narrative.create_delivery(
        format="markdown", title="第一卷", chapter_ids=[first["id"]]
    )
    with open(artifact["artifact_path"], encoding="utf-8") as handle:
        text = handle.read()

    assert "雾从河面升起" in text
    assert "雾散了" not in text, "选章导出把没选的章节也带上了"
    assert "船靠了岸" not in text
    assert len(artifact["manifest"]["chapters"]) == 1


def test_delivery_refuses_an_unknown_chapter_id(tmp_path):
    """选了一个不属于本项目的章：拒绝，不静默导出别的。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="第一章.md", title="第一章", content="雾从河面升起。", status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)

    with pytest.raises(Exception):
        narrative.create_delivery(format="markdown", chapter_ids=["chapter_not_here"])


def test_delivery_without_chapter_ids_still_exports_everything(tmp_path):
    """不传 `chapter_ids` 时行为不变：整本导出。"""
    artifact = make_delivery(tmp_path, "markdown")
    with open(artifact["artifact_path"], encoding="utf-8") as handle:
        text = handle.read()
    assert "雾从河面升起" in text and "雾散了" in text


def _minimal_png_bytes() -> bytes:
    """Valid 1x1 PNG magic header + minimal IHDR/IDAT/IEND."""
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_epub_publication_metadata_style_and_cover(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="第一章.md", title="第一章", content="雾从河面升起。", status="completed")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "cover.png").write_bytes(_minimal_png_bytes())

    narrative = NarrativeStore(store, notes_root=tmp_path)
    artifact = narrative.create_delivery(
        format="epub",
        title="夜航船",
        author="林青",
        description="一部关于雾夜旧河的短篇集。",
        language="zh-CN",
        cover_path="assets/cover.png",
    )
    assert artifact["manifest"]["author"] == "林青"
    assert artifact["manifest"]["description"] == "一部关于雾夜旧河的短篇集。"
    assert artifact["manifest"]["language"] == "zh-CN"
    assert artifact["manifest"]["cover_path"] == "assets/cover.png"

    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype"
        assert archive.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert "OEBPS/style.css" in names
        assert "OEBPS/cover.png" in names
        assert "OEBPS/cover.xhtml" in names
        opf_raw = archive.read("OEBPS/content.opf").decode("utf-8")
        opf = ElementTree.fromstring(opf_raw)

    assert 'property="dcterms:modified"' in opf_raw
    assert "<dc:creator>林青</dc:creator>" in opf_raw
    assert "<dc:description>一部关于雾夜旧河的短篇集。</dc:description>" in opf_raw
    assert "<dc:language>zh-CN</dc:language>" in opf_raw
    assert 'properties="cover-image"' in opf_raw

    ns = {"opf": "http://www.idpf.org/2007/opf"}
    spine = opf.findall(".//opf:spine/opf:itemref", ns)
    assert spine[0].attrib["idref"] == "cover-page"


def test_docx_core_props_title_page_and_cover(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="第一章.md", title="第一章", content="雾从河面升起。", status="completed")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "cover.png").write_bytes(_minimal_png_bytes())

    narrative = NarrativeStore(store, notes_root=tmp_path)
    artifact = narrative.create_delivery(
        format="docx",
        title="夜航船",
        author="林青",
        description="雾夜旧河故事。",
        language="zh-CN",
        cover_path="assets/cover.png",
    )
    with zipfile.ZipFile(artifact["artifact_path"]) as archive:
        names = archive.namelist()
        assert "docProps/core.xml" in names
        assert "word/media/cover.png" in names
        core = archive.read("docProps/core.xml").decode("utf-8")
        doc = archive.read("word/document.xml").decode("utf-8")
        rels = archive.read("_rels/.rels").decode("utf-8")
        doc_rels = archive.read("word/_rels/document.xml.rels").decode("utf-8")
        ctypes = archive.read("[Content_Types].xml").decode("utf-8")
        for xml_name in (
            "[Content_Types].xml",
            "_rels/.rels",
            "docProps/core.xml",
            "word/document.xml",
            "word/styles.xml",
            "word/_rels/document.xml.rels",
        ):
            ElementTree.fromstring(archive.read(xml_name))

    assert "林青" in core
    assert "雾夜旧河故事" in core
    assert "dcterms:modified" in core
    assert "docProps/core.xml" in rels
    assert "docProps/core.xml" in ctypes
    assert "media/cover.png" in doc_rels
    assert "<w:drawing>" in doc
    assert doc.count("<w:pageBreakBefore/>") >= 1


def test_cover_path_security_rejects_traversal_symlink_oversize_and_fake_image(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="第一章.md", title="第一章", content="正文。", status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)

    # 1. Path traversal
    with pytest.raises(Exception):
        narrative.create_delivery(format="epub", cover_path="../outside.png")

    # 2. Absolute path
    with pytest.raises(Exception):
        narrative.create_delivery(format="epub", cover_path="/etc/passwd")

    # 3. Symlink escaping notes_root
    outside = tmp_path.parent / f"{tmp_path.name}-secret.png"
    outside.write_bytes(_minimal_png_bytes())
    cover = linked_file(tmp_path / "sym_cover.png", outside)
    with pytest.raises(Exception):
        narrative.create_delivery(format="epub", cover_path=cover.relative_to(tmp_path).as_posix())

    # 4. Forged extension / non-image bytes
    (tmp_path / "fake.png").write_bytes(b"NOT A REAL PNG FILE")
    with pytest.raises(Exception):
        narrative.create_delivery(format="epub", cover_path="fake.png")

    # 5. Oversized file (> 5 MiB)
    (tmp_path / "huge.png").write_bytes(_minimal_png_bytes() + b"\x00" * (5 * 1024 * 1024 + 10))
    with pytest.raises(Exception):
        narrative.create_delivery(format="epub", cover_path="huge.png")


def test_delivery_txt_format_and_allow_drafts(tmp_path):
    assert "txt" in DELIVERY_FORMATS
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="第一章.md", title="第一章", content="雾从河面升起。", status="drafting")
    adapter.create(note_path="第二章.md", title="第二章", content="天亮之前，雾散了。", status="completed")
    narrative = NarrativeStore(store, notes_root=tmp_path)

    blocked = narrative.preview_delivery(format="txt")
    assert blocked["status"] == "blocked"
    assert any(item["code"] == "chapter_not_completed" for item in blocked["issues"])

    wip = narrative.preview_delivery(format="txt", allow_drafts=True)
    assert wip["status"] == "ready"
    assert not any(item["code"] == "chapter_not_completed" for item in wip["issues"])
    assert any(item["code"] == "chapter_not_completed" for item in wip["preflight"]["warnings"])

    artifact = narrative.create_delivery(format="txt", title="夜航船", allow_drafts=True)
    assert artifact["manifest"]["mime"] == "text/plain; charset=utf-8"
    with open(artifact["artifact_path"], encoding="utf-8") as handle:
        text = handle.read()
    assert "夜航船" in text
    assert "第一章" in text and "雾从河面升起。" in text
    assert "第二章" in text and "天亮之前，雾散了。" in text


def test_project_publication_metadata_persists_in_story_sqlite(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from backend import main

    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": "pub-a", "name": "出版测试"})
    assert res.status_code in (200, 201), res.text

    put_res = client.put(
        "/api/story/project",
        params={"project_id": "pub-a"},
        json={
            "publication": {
                "title": "雾夜旧河",
                "author": "林青",
                "description": "一条河的百年秘密。",
                "language": "zh-CN",
                "cover_path": "covers/main.png",
            }
        },
    )
    assert put_res.status_code == 200, put_res.text
    pub = put_res.json()["publication"]
    assert pub["title"] == "雾夜旧河"
    assert pub["author"] == "林青"
    assert pub["cover_path"] == "covers/main.png"

    get_res = client.get("/api/story/project", params={"project_id": "pub-a"})
    assert get_res.status_code == 200, get_res.text
    assert get_res.json()["publication"] == pub
