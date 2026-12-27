"""Pure-stdlib manuscript parser for importing .txt / .md / .docx drafts with chapter splitting."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_DOCX_ENTRIES = 500
MAX_DOCX_XML_BYTES = 5 * 1024 * 1024
MAX_DOCX_TOTAL_UNCOMPRESSED = 40 * 1024 * 1024

_SUPPORTED_EXTENSIONS = {".txt", ".md", ".markdown", ".docx"}
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# Matches common Chinese / English chapter & volume headings on standalone lines.
_CHAPTER_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"第[零一二三四五六七八九十百千万两0-9]+[章节回卷部集幕](?:\s*[：:.\-—·]?\s*.{0,60})?"
    r"|Chapter\s+[0-9IVXLCDM]+(?:\s*[：:.\-—·]?\s*.{0,60})?"
    r"|(?:序言|序章|前言|楔子|引子|尾声|后记|番外)(?:\s*[：:.\-—·]?\s*.{0,60})?"
    r")\s*$",
    re.IGNORECASE,
)

_MD_HEADING_RE = re.compile(r"^\s*#{1,2}\s+(.+?)\s*$")
_UNSAFE_SEGMENT_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _decode_text(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="strict"), "utf-8"
    try:
        return raw.decode("utf-8", errors="strict"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030", errors="strict"), "gb18030"
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), "utf-8"


def _extract_docx_lines(raw: bytes) -> list[tuple[str, bool]]:
    """Extract (text, is_heading) paragraphs safely from a DOCX archive."""
    if not raw.startswith(b"PK"):
        raise ValueError("不是有效的 DOCX 文件（ZIP 文件头缺失）。")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("DOCX 文件已损坏或不是有效的压缩包。") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            raise ValueError("DOCX 压缩包条目过多，已拒绝解析。")
        total_uncompressed = 0
        for info in infos:
            norm = posixpath.normpath(info.filename.replace("\\", "/"))
            if (
                norm.startswith("/")
                or norm == ".."
                or norm.startswith("../")
                or "/../" in norm
                or re.match(r"^[A-Za-z]:", info.filename)
            ):
                raise ValueError("DOCX 包含非法路径条目，已拒绝解析。")
            total_uncompressed += max(0, info.file_size)
            if total_uncompressed > MAX_DOCX_TOTAL_UNCOMPRESSED:
                raise ValueError("DOCX 解压体积超出安全上限，已拒绝解析。")

        if "word/document.xml" not in zf.namelist():
            raise ValueError("DOCX 缺少 word/document.xml。")

        doc_info = zf.getinfo("word/document.xml")
        if doc_info.file_size > MAX_DOCX_XML_BYTES:
            raise ValueError("DOCX 正文 XML 过大，已拒绝解析。")

        # Read with bounded size in case ZIP header lied about file_size.
        with zf.open(doc_info, "r") as handle:
            xml_bytes = handle.read(MAX_DOCX_XML_BYTES + 1)
        if len(xml_bytes) > MAX_DOCX_XML_BYTES:
            raise ValueError("DOCX 正文 XML 解压后超出安全上限。")

    # Basic XML entity expansion guard (stdlib ElementTree does not expand
    # external entities, and we reject DTD declarations outright).
    if b"<!DOCTYPE" in xml_bytes[:4096].upper() or b"<!ENTITY" in xml_bytes[:4096].upper():
        raise ValueError("DOCX XML 包含不允许的 DTD/实体声明。")

    try:
        root = ElementTree.fromstring(xml_bytes)
    except ElementTree.ParseError as exc:
        raise ValueError("DOCX 正文 XML 解析失败。") from exc

    p_tag = f"{{{_WORD_NS}}}p"
    p_style_tag = f"{{{_WORD_NS}}}pStyle"
    val_attr = f"{{{_WORD_NS}}}val"
    t_tag = f"{{{_WORD_NS}}}t"
    tab_tag = f"{{{_WORD_NS}}}tab"
    br_tag = f"{{{_WORD_NS}}}br"

    lines: list[tuple[str, bool]] = []
    for p in root.iter(p_tag):
        is_heading = False
        style_el = p.find(f".//{p_style_tag}")
        if style_el is not None:
            style_val = str(style_el.attrib.get(val_attr) or "").strip().lower()
            if style_val.startswith("heading") or style_val in {"title", "subtitle"}:
                is_heading = True
        chunks: list[str] = []
        for elem in p.iter():
            if elem.tag == t_tag and elem.text:
                chunks.append(elem.text)
            elif elem.tag == tab_tag:
                chunks.append("\t")
            elif elem.tag == br_tag:
                chunks.append("\n")
        text = "".join(chunks).replace("\r\n", "\n").replace("\r", "\n")
        for subline in text.split("\n"):
            lines.append((subline, is_heading))
    return lines


def sanitize_filename_stem(raw_title: str, *, fallback: str = "section") -> str:
    cleaned = _UNSAFE_SEGMENT_RE.sub("-", str(raw_title or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-")
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    return cleaned[:80]


def _count_chars(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _is_chapter_heading(line: str, *, is_md: bool = False, is_docx_heading: bool = False) -> tuple[bool, str]:
    stripped = line.strip()
    if not stripped:
        return False, ""
    if is_md:
        md_match = _MD_HEADING_RE.match(stripped)
        if md_match:
            return True, md_match.group(1).strip()
    if len(stripped) <= 80 and _CHAPTER_HEADING_RE.match(stripped):
        return True, stripped
    if is_docx_heading and len(stripped) <= 80:
        return True, stripped
    return False, ""


def _build_item(index: int, title: str, content: str) -> dict[str, Any]:
    clean_title = (title or "").strip() or f"第{index}部分"
    clean_content = content.strip("\n")
    stem = sanitize_filename_stem(clean_title, fallback=f"part-{index:02d}")
    filename = f"{index:02d}-{stem}.md" if not stem.endswith(".md") else f"{index:02d}-{stem}"
    return {
        "index": index,
        "title": clean_title,
        "filename": filename,
        "content": clean_content,
        "char_count": _count_chars(clean_content),
    }


def _split_lines(
    lines: list[tuple[str, bool]],
    *,
    default_title: str,
    split_mode: str,
    is_md: bool,
) -> list[dict[str, Any]]:
    mode = (split_mode or "auto").strip().lower()
    if mode not in {"auto", "single"}:
        mode = "auto"

    if mode == "single":
        full_text = "\n".join(text for text, _ in lines).strip("\n")
        return [_build_item(1, default_title, full_text)] if full_text.strip() else []

    sections: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    current_body: list[str] = []

    for text, is_docx_heading in lines:
        matched, heading_title = _is_chapter_heading(text, is_md=is_md, is_docx_heading=is_docx_heading)
        if matched:
            if current_title is not None or any(line.strip() for line in current_body):
                sections.append((current_title or default_title, current_body))
            current_title = heading_title
            current_body = []
        else:
            current_body.append(text)

    if current_title is not None or any(line.strip() for line in current_body):
        sections.append((current_title or default_title, current_body))

    if not sections:
        return []

    return [
        _build_item(idx, title, "\n".join(body))
        for idx, (title, body) in enumerate(sections, start=1)
    ]


def parse_manuscript_upload(
    filename: str,
    raw: bytes,
    *,
    split_mode: str = "auto",
) -> dict[str, Any]:
    """Parse an uploaded .txt, .md, or .docx manuscript into preview items."""
    if not raw:
        raise ValueError("上传的文件为空。")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超过 20 MB 上限。")

    safe_name = Path(str(filename or "manuscript.txt").replace("\\", "/")).name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in _SUPPORTED_EXTENSIONS:
        raise ValueError(f"不支持的文件格式：{suffix or '未知'}（仅支持 .txt / .md / .docx）。")

    default_title = Path(safe_name).stem.strip() or "导入文稿"
    if suffix == ".docx":
        lines = _extract_docx_lines(raw)
        encoding = "docx"
        is_md = False
    else:
        text, encoding = _decode_text(raw)
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = [(line, False) for line in normalized.split("\n")]
        is_md = suffix in {".md", ".markdown"}

    items = _split_lines(lines, default_title=default_title, split_mode=split_mode, is_md=is_md)
    if not items:
        raise ValueError("未能从文件中提取到有效正文内容。")

    return {
        "source_filename": safe_name,
        "format": suffix.lstrip("."),
        "encoding": encoding,
        "split_mode": (split_mode or "auto").strip().lower(),
        "total_chars": sum(item["char_count"] for item in items),
        "items": items,
    }
