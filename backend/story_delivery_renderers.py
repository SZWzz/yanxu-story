"""Render validated chapter text and optional cover bytes as EPUB or DOCX in memory."""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape as html_escape
import io
import uuid
import zipfile


def render_epub(
    title: str,
    chapters: list[tuple[str, str]],
    *,
    author: str = "",
    description: str = "",
    language: str = "zh-CN",
    cover: tuple[bytes, str, str] | None = None,
) -> bytes:
    """最小 EPUB 3（含出版元数据、CSS、导航与可选封面图）。

    **`mimetype` 必须是第一个条目且不压缩** —— 这是 EPUB 规范的硬要求，
    写错则所有阅读器拒收。所以它单独 `writestr` 且 `ZIP_STORED`。
    """
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lang = (language or "zh-CN").strip() or "zh-CN"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            zipfile.ZipInfo("mimetype"),
            "application/epub+zip",
            compress_type=zipfile.ZIP_STORED,
        )
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        archive.writestr(
            "OEBPS/style.css",
            "body { font-family: serif; line-height: 1.8; margin: 1.2em; }\n"
            "h1, h2 { text-align: center; margin: 1.4em 0 1em; }\n"
            "p { text-indent: 2em; margin: 0.45em 0; }\n"
            ".cover { text-align: center; margin: 0; padding: 0; }\n"
            ".cover img { max-width: 100%; height: auto; }\n",
        )
        items: list[str] = [
            '<item id="style" href="style.css" media-type="text/css"/>',
        ]
        spine: list[str] = []
        nav_entries: list[str] = []

        if cover is not None:
            cover_bytes, cover_ext, cover_mime = cover
            cover_name = f"cover.{cover_ext}"
            archive.writestr(f"OEBPS/{cover_name}", cover_bytes)
            archive.writestr(
                "OEBPS/cover.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{html_escape(lang)}">'
                f'<head><title>{html_escape(title)}</title>'
                '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
                f'<body class="cover"><img src="{cover_name}" alt="{html_escape(title)}"/></body></html>',
            )
            items.append(
                f'<item id="cover-image" href="{cover_name}" media-type="{cover_mime}" properties="cover-image"/>'
            )
            items.append(
                '<item id="cover-page" href="cover.xhtml" media-type="application/xhtml+xml"/>'
            )
            spine.append('<itemref idref="cover-page"/>')

        for index, (chapter_title, content) in enumerate(chapters, start=1):
            name = f"chapter-{index}.xhtml"
            body = "".join(
                f"<p>{html_escape(paragraph)}</p>"
                for paragraph in content.split("\n")
                if paragraph.strip()
            )
            archive.writestr(
                f"OEBPS/{name}",
                '<?xml version="1.0" encoding="UTF-8"?>'
                f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{html_escape(lang)}">'
                f"<head><title>{html_escape(chapter_title)}</title>"
                '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
                f"<body><h2>{html_escape(chapter_title)}</h2>{body}</body></html>",
            )
            items.append(
                f'<item id="chapter{index}" href="{name}" media-type="application/xhtml+xml"/>'
            )
            spine.append(f'<itemref idref="chapter{index}"/>')
            nav_entries.append(
                f'<li><a href="{name}">{html_escape(chapter_title)}</a></li>'
            )
        archive.writestr(
            "OEBPS/nav.xhtml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            f'xmlns:epub="http://www.idpf.org/2007/ops" lang="{html_escape(lang)}">'
            f"<head><title>{html_escape(title)}</title></head>"
            '<body><nav epub:type="toc" id="toc">'
            f"<h1>{html_escape(title)}</h1><ol>{''.join(nav_entries)}</ol>"
            "</nav></body></html>",
        )
        items.append(
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        )
        meta_extras = ""
        if author.strip():
            meta_extras += f"<dc:creator>{html_escape(author.strip())}</dc:creator>"
        if description.strip():
            meta_extras += f"<dc:description>{html_escape(description.strip())}</dc:description>"
        archive.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="bookid">urn:uuid:{uuid.uuid4()}</dc:identifier>'
            f"<dc:title>{html_escape(title)}</dc:title>"
            f"<dc:language>{html_escape(lang)}</dc:language>"
            f"{meta_extras}"
            f'<meta property="dcterms:modified">{modified}</meta>'
            "</metadata>"
            f'<manifest>{"".join(items)}</manifest>'
            f'<spine>{"".join(spine)}</spine></package>',
        )
    return buffer.getvalue()


def render_docx(
    title: str,
    chapters: list[tuple[str, str]],
    *,
    author: str = "",
    description: str = "",
    language: str = "zh-CN",
    cover: tuple[bytes, str, str] | None = None,
) -> bytes:
    """最小 OOXML（含 core.xml、扉页、Heading1、分页与可选封面图）。"""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def paragraph(
        text: str,
        *,
        bold: bool = False,
        size: int = 24,
        style: str = "",
        page_break_before: bool = False,
    ) -> str:
        run_props = f'<w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr>' if bold else f'<w:rPr><w:sz w:val="{size}"/></w:rPr>'
        ppr = ""
        if style or page_break_before:
            ppr = "<w:pPr>"
            if style:
                ppr += f'<w:pStyle w:val="{style}"/>'
            if page_break_before:
                ppr += "<w:pageBreakBefore/>"
            ppr += "</w:pPr>"
        return (
            "<w:p>" + ppr + "<w:r>" + run_props
            + f'<w:t xml:space="preserve">{html_escape(text)}</w:t></w:r></w:p>'
        )

    body: list[str] = []
    extra_doc_rels = ""
    extra_content_types = ""
    if cover is not None:
        _cover_bytes, cover_ext, cover_mime = cover
        cover_file = f"cover.{cover_ext}"
        extra_content_types += f'<Default Extension="{cover_ext}" ContentType="{cover_mime}"/>'
        extra_doc_rels += (
            '<Relationship Id="rId2" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            f'Target="media/{cover_file}"/>'
        )
        body.append(
            "<w:p><w:r><w:drawing>"
            '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'distT="0" distB="0" distL="0" distR="0">'
            '<wp:extent cx="4572000" cy="6096000"/>'
            '<wp:docPr id="1" name="Cover"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:nvPicPr><pic:cNvPr id="0" name="cover"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill>'
            '<a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId2"/>'
            '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="4572000" cy="6096000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            "</pic:pic></a:graphicData></a:graphic></wp:inline>"
            "</w:drawing></w:r></w:p>"
        )

    # 扉页：书名 + 可选作者 + 可选简介
    body.append(paragraph(title, bold=True, size=36, style="Title"))
    if author.strip():
        body.append(paragraph(f"作者：{author.strip()}", size=24))
    if description.strip():
        body.append(paragraph(description.strip(), size=22))

    for index, (chapter_title, content) in enumerate(chapters):
        body.append(
            paragraph(
                chapter_title,
                bold=True,
                size=28,
                style="Heading1",
                page_break_before=True if (index > 0 or author.strip() or description.strip() or cover is not None) else False,
            )
        )
        for line in content.split("\n"):
            if line.strip():
                body.append(paragraph(line))

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body)}</w:body></w:document>'
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title">'
        '<w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:spacing w:before="240" w:after="240"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:outlineLvl w:val="0"/><w:spacing w:before="240" w:after="120"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>'
        "</w:styles>"
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{html_escape(title)}</dc:title>"
        f"<dc:creator>{html_escape(author.strip())}</dc:creator>"
        f"<dc:description>{html_escape(description.strip())}</dc:description>"
        f"<dc:language>{html_escape((language or 'zh-CN').strip() or 'zh-CN')}</dc:language>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:modified>'
        "</cp:coreProperties>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f"{extra_content_types}"
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        "</Relationships>"
    )
    document_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        f"{extra_doc_rels}"
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("docProps/core.xml", core_xml)
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", styles)
        archive.writestr("word/_rels/document.xml.rels", document_rels)
        if cover is not None:
            archive.writestr(f"word/media/cover.{cover[1]}", cover[0])
    return buffer.getvalue()
