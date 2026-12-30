"""Deterministic prose sanitizer for blind-reader (reader-sim) input.

Pure Python standard library only; no model calls and no file I/O. Strips
non-prose author metadata — YAML frontmatter, HTML comments, Obsidian
comments, explicit author/beat notes and story-engine inline markers — while
preserving normal Chinese prose, dialogue quotes, chapter headings and the
readable names embedded in engine markers.

The function returns :class:`SanitizedProse` carrying the cleaned text, a
paragraph map back to the original paragraphs/start lines, and per-category
strip counts. It never mutates the source file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SanitizedProse:
    clean_text: str
    paragraph_map: list[dict[str, int]] = field(default_factory=list)
    stripped_counts: dict[str, int] = field(
        default_factory=lambda: {
            "frontmatter": 0,
            "html_comments": 0,
            "obsidian_comments": 0,
            "author_notes": 0,
            "engine_markers": 0,
        }
    )


_ENGINE_STORYIDE_RE = re.compile(
    r"<!--\s*/(?:storyide)\s*-->|<!--\s*storyide:[A-Za-z_]+:[^>\s]+\s*-->",
    re.IGNORECASE,
)
# A storyide block marker may be followed by prose on the same line; the regex
# only removes the comment token itself.
_AUTHOR_NOTE_OPEN_RE = re.compile(
    r"[\[［](?:作者注|作者备注|写作备注|note)(?=\s*[:：\]］]|\s+)",
    re.IGNORECASE,
)
_BEAT_LABEL_OPEN_RE = re.compile(
    r"【(?:节拍|伏笔|线索|备注|作者注)(?=\s*[:：】]|\s+)"
)
_BLOCKQUOTE_NOTE_LINE_RE = re.compile(
    r"^\s*>\s*\[(?:!note|note)\](?:[+-])?(?:\s|$)",
    re.IGNORECASE,
)
_WIKI_LINK_RE = re.compile(r"!?\[\[([^\]\n]+)\]\]")


def _strip_note_spans(working: str, active_close: str | None) -> tuple[str, str | None, int]:
    """Strip single- and multi-line author note / beat label spans on one line."""
    parts: list[str] = []
    pos = 0
    removed = 0
    length = len(working)
    while pos < length:
        if active_close is not None:
            close_idx = -1
            for idx in range(pos, length):
                if working[idx] in active_close:
                    close_idx = idx
                    break
            if close_idx == -1:
                return "".join(parts), active_close, removed
            pos = close_idx + 1
            active_close = None
            continue
        m_author = _AUTHOR_NOTE_OPEN_RE.search(working, pos)
        m_beat = _BEAT_LABEL_OPEN_RE.search(working, pos)
        if m_author is None and m_beat is None:
            parts.append(working[pos:])
            break
        if m_beat is None or (m_author is not None and m_author.start() <= m_beat.start()):
            match = m_author
            close_chars = "]］"
        else:
            match = m_beat
            close_chars = "】"
        assert match is not None
        parts.append(working[pos:match.start()])
        removed += 1
        close_idx = -1
        for idx in range(match.end(), length):
            if working[idx] in close_chars:
                close_idx = idx
                break
        if close_idx == -1:
            return "".join(parts), close_chars, removed
        pos = close_idx + 1
    return "".join(parts), active_close, removed


def _is_blank_line(line: str) -> bool:
    return not line.strip()


def _is_meta_only_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith("<!--") or stripped.startswith("%%"):
        return True
    if _BLOCKQUOTE_NOTE_LINE_RE.match(line):
        return True
    after, active_close, removed = _strip_note_spans(stripped, None)
    if removed > 0 and active_close is None and not after.strip():
        return True
    return False


def _original_paragraph_index(lines: list[str]) -> dict[int, tuple[int, int]]:
    """Map 0-based line index -> (original paragraph index, 1-based start line).

    Metadata-only lines (comments / author notes) are their own original
    paragraphs even when adjacent to prose without a blank line, so the map can
    still point back at the exact source block after comments are stripped.
    """

    mapping: dict[int, tuple[int, int]] = {}
    paragraph_index = -1
    current_start = 0
    in_paragraph = False
    previous_meta = False
    for index, line in enumerate(lines):
        if _is_blank_line(line):
            in_paragraph = False
            previous_meta = False
            continue
        meta = _is_meta_only_line(line)
        if not in_paragraph or meta or previous_meta:
            paragraph_index += 1
            current_start = index + 1
            in_paragraph = True
            previous_meta = meta
        else:
            previous_meta = False
        mapping[index] = (paragraph_index, current_start)
    return mapping


def _frontmatter_end(lines: list[str]) -> int:
    """Return exclusive end index of a leading YAML frontmatter block, or 0."""

    if not lines:
        return 0
    first = lines[0].lstrip("\ufeff").strip()
    if first != "---":
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            return index + 1
    return 0


def sanitize_prose_for_reader(raw_text: str) -> SanitizedProse:
    """Strip metadata from chapter prose for reader-facing delivery.

    Empty/whitespace or comment-only input yields ``clean_text == ""``.
    """

    raw = str(raw_text or "")
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    had_trailing_newline = normalized.endswith("\n")
    # split("\n") on a trailing newline produces a final empty element; drop it
    # so it is not counted as an original paragraph.
    if had_trailing_newline and lines and lines[-1] == "":
        lines = lines[:-1]

    counts = {
        "frontmatter": 0,
        "html_comments": 0,
        "obsidian_comments": 0,
        "author_notes": 0,
        "engine_markers": 0,
    }

    original_map = _original_paragraph_index(lines)
    frontmatter_end = _frontmatter_end(lines)
    if frontmatter_end > 0:
        counts["frontmatter"] += 1

    cleaned_lines: list[str] = []
    in_html_comment = False
    in_obsidian_comment = False
    in_note_blockquote = False
    active_note_close: str | None = None

    for index, line in enumerate(lines):
        if index < frontmatter_end:
            cleaned_lines.append("")
            continue

        working = line

        # 1) Story-engine inline anchors/markers: drop the hidden metadata token
        #    itself (readable prose names remain).
        engine_hits = _ENGINE_STORYIDE_RE.findall(working)
        if engine_hits:
            counts["engine_markers"] += len(engine_hits)
            working = _ENGINE_STORYIDE_RE.sub("", working)

        # 2) Multi-line / single-line HTML comments.
        out_parts: list[str] = []
        position = 0
        while position <= len(working):
            if in_html_comment:
                close = working.find("-->", position)
                if close == -1:
                    position = len(working) + 1
                    break
                position = close + 3
                in_html_comment = False
                continue
            open_index = working.find("<!--", position)
            if open_index == -1:
                out_parts.append(working[position:])
                break
            out_parts.append(working[position:open_index])
            close = working.find("-->", open_index + 4)
            if close == -1:
                counts["html_comments"] += 1
                in_html_comment = True
                position = len(working) + 1
                break
            counts["html_comments"] += 1
            position = close + 3
        working = "".join(out_parts)

        # 3) Obsidian / Markdown "%%" comments (possibly multi-line).
        out_parts = []
        position = 0
        while position <= len(working):
            if in_obsidian_comment:
                close = working.find("%%", position)
                if close == -1:
                    position = len(working) + 1
                    break
                position = close + 2
                in_obsidian_comment = False
                continue
            open_index = working.find("%%", position)
            if open_index == -1:
                out_parts.append(working[position:])
                break
            out_parts.append(working[position:open_index])
            close = working.find("%%", open_index + 2)
            if close == -1:
                counts["obsidian_comments"] += 1
                in_obsidian_comment = True
                position = len(working) + 1
                break
            counts["obsidian_comments"] += 1
            position = close + 2
        working = "".join(out_parts)

        # 4) Explicit author notes / beat labels / Obsidian note callouts.
        if _BLOCKQUOTE_NOTE_LINE_RE.match(working):
            working = ""
            in_note_blockquote = True
            counts["author_notes"] += 1
        elif in_note_blockquote:
            if working.lstrip().startswith(">"):
                working = ""
            else:
                in_note_blockquote = False
                working, active_note_close, note_removed = _strip_note_spans(
                    working, active_note_close
                )
                counts["author_notes"] += note_removed
        else:
            working, active_note_close, note_removed = _strip_note_spans(
                working, active_note_close
            )
            counts["author_notes"] += note_removed

        # 5) Obsidian wiki links / embeds: display alias is on the right of "|".
        def _display_name(match: re.Match[str]) -> str:
            inner = match.group(1)
            if "|" in inner:
                return inner.split("|", 1)[1].strip()
            return inner.split("#", 1)[0].strip()

        if "[[" in working:
            wiki_hits = _WIKI_LINK_RE.findall(working)
            if wiki_hits:
                counts["engine_markers"] += len(wiki_hits)
                working = _WIKI_LINK_RE.sub(_display_name, working)

        cleaned_lines.append(working.rstrip())

    total_strips = sum(counts.values())
    if total_strips == 0:
        # Zero-mutation guarantee for pure prose; whitespace-only returns "".
        clean_text = raw if (raw and raw.strip()) else ""
        paragraph_map = _paragraph_map_from_lines(lines, original_map)
        return SanitizedProse(
            clean_text=clean_text,
            paragraph_map=paragraph_map,
            stripped_counts=counts,
        )

    clean_paragraphs: list[str] = []
    paragraph_map: list[dict[str, int]] = []
    current_lines: list[str] = []
    current_original: tuple[int, int] | None = None

    def flush() -> None:
        nonlocal current_lines, current_original
        if not current_lines or current_original is None:
            current_lines = []
            current_original = None
            return
        clean_index = len(clean_paragraphs)
        clean_paragraphs.append("\n".join(current_lines))
        paragraph_map.append(
            {
                "clean_paragraph_index": clean_index,
                "original_paragraph_index": current_original[0],
                "original_start_line": current_original[1],
            }
        )
        current_lines = []
        current_original = None

    for index, line in enumerate(cleaned_lines):
        if not line.strip():
            flush()
            continue
        meta = original_map.get(index)
        if meta is None:
            meta = (len(clean_paragraphs), index + 1)
        if current_original is None:
            current_original = meta
        current_lines.append(line)
    flush()

    clean_text = "\n\n".join(clean_paragraphs)
    if clean_text and had_trailing_newline:
        clean_text += "\n"
    return SanitizedProse(
        clean_text=clean_text,
        paragraph_map=paragraph_map,
        stripped_counts=counts,
    )


def _paragraph_map_from_lines(
    lines: list[str], original_map: dict[int, tuple[int, int]]
) -> list[dict[str, int]]:
    paragraph_map: list[dict[str, int]] = []
    seen: dict[int, int] = {}
    for index, line in enumerate(lines):
        if _is_blank_line(line) or index not in original_map:
            continue
        orig_index, orig_start = original_map[index]
        if orig_index in seen:
            continue
        clean_index = len(paragraph_map)
        seen[orig_index] = clean_index
        paragraph_map.append(
            {
                "clean_paragraph_index": clean_index,
                "original_paragraph_index": orig_index,
                "original_start_line": orig_start,
            }
        )
    return paragraph_map
