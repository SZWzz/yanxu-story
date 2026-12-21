"""Book-analysis blueprint extraction & reference proper-noun leak guard.

Extracts structural pacing templates and isolated proper-noun lists from
author-selected analysis notes without transferring copyrighted prose, and scans
draft chapters to prevent reference proper nouns from leaking into canon drafts.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

_PROPER_NOUN_LINE_RE = re.compile(
    r"(?:人物|角色|主角|配角|反派|势力|宗门|组织|地点|地名|世界|境界|功法|宝物|器物|参考专名|专名|隔离词|禁混入)\s*[：:]\s*(.+)$"
)
_SPLIT_TERMS_RE = re.compile(r"[、,，/；;|]+")
_STRUCTURE_SECTION_RE = re.compile(r"^#{1,3}\s+.*?(结构|节奏|三章|大纲|幕次|推进)")
_NOUN_SECTION_RE = re.compile(r"^#{1,3}\s+.*?(专名|角色|人物|势力|地点|隔离|实体)")


def _clean_noun_tokens(raw_segment: str) -> list[str]:
    items: list[str] = []
    for part in _SPLIT_TERMS_RE.split(raw_segment):
        token = part.strip(" \t\r\n「」『』《》【】()（）·.-*")
        # Strip trailing parenthetical annotations like "顾长安（主角）"
        token = re.sub(r"[（(][^）)]*[）)]$", "", token).strip()
        if 2 <= len(token) <= 24:
            items.append(token)
    return items


def extract_analysis_template(
    markdown_text: str,
    *,
    source_analysis_path: str = "",
) -> dict[str, Any]:
    """Extract structural beats and reference proper nouns from an analysis Markdown note."""

    text = str(markdown_text or "")
    lines = text.splitlines()

    template_name = ""
    if source_analysis_path:
        template_name = Path(source_analysis_path).stem
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# "):
            template_name = stripped[2:].strip()[:120]
            break
    if not template_name:
        template_name = "拆书结构模板"

    structure_lines: list[str] = []
    forbidden_nouns: list[str] = []
    seen_nouns: set[str] = set()

    def _push_noun(noun: str) -> None:
        if noun and noun not in seen_nouns and len(forbidden_nouns) < 128:
            seen_nouns.add(noun)
            forbidden_nouns.append(noun)

    mode = "none"
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if _NOUN_SECTION_RE.search(stripped):
                mode = "nouns"
            elif _STRUCTURE_SECTION_RE.search(stripped):
                mode = "structure"
            else:
                mode = "other"
            continue

        noun_match = _PROPER_NOUN_LINE_RE.search(stripped.lstrip("-* "))
        if noun_match:
            for token in _clean_noun_tokens(noun_match.group(1)):
                _push_noun(token)
            continue

        if mode == "nouns" and (stripped.startswith("-") or stripped.startswith("*")):
            for token in _clean_noun_tokens(stripped.lstrip("-* ")):
                _push_noun(token)
            continue

        if mode == "structure" or (
            mode == "none" and (stripped.startswith("-") or re.match(r"^\d+[.、]", stripped))
        ):
            if len(structure_lines) < 24:
                structure_lines.append(stripped)

    if not structure_lines:
        structure_lines = [
            line.strip()
            for line in lines
            if line.strip() and not line.strip().startswith("#")
        ][:8]

    suggested_structure = "\n".join(structure_lines)[:6000]
    return {
        "source_analysis_path": source_analysis_path,
        "template_name": template_name,
        "suggested_structure": suggested_structure,
        "reference_isolation": {
            "source_analysis_path": source_analysis_path,
            "template_name": template_name,
            "forbidden_proper_nouns": forbidden_nouns,
            "local_replacement_hints": {},
        },
    }


def scan_reference_proper_noun_leaks(
    body: str,
    *,
    book_content: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Scan chapter prose deterministically for isolated reference proper nouns."""

    content = book_content if isinstance(book_content, Mapping) else {}
    isolation = (
        content.get("reference_isolation")
        if isinstance(content.get("reference_isolation"), Mapping)
        else {}
    )
    raw_nouns = isolation.get("forbidden_proper_nouns")
    if not isinstance(raw_nouns, list) or not raw_nouns or not str(body or "").strip():
        return []
    nouns = [str(n).strip() for n in raw_nouns if isinstance(n, str) and len(str(n).strip()) >= 2]
    if not nouns:
        return []
    hints = (
        isolation.get("local_replacement_hints")
        if isinstance(isolation.get("local_replacement_hints"), Mapping)
        else {}
    )

    findings: list[dict[str, Any]] = []
    paragraphs = str(body).splitlines()
    reported: set[str] = set()
    for p_idx, paragraph in enumerate(paragraphs, start=1):
        stripped = paragraph.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for noun in nouns:
            if noun in reported or noun not in stripped:
                continue
            reported.add(noun)
            replacement = str(hints.get(noun) or "").strip()
            msg = f"【参考专名泄漏检查】第 {p_idx} 段命中隔离词「{noun}」"
            if replacement:
                msg += f"，建议替换为本书设定中的「{replacement}」"
            findings.append(
                {
                    "rule_id": "blueprint.reference_noun_leak",
                    "severity": "warning",
                    "message": msg,
                    "source": {
                        "paragraph_index": p_idx,
                        "matched_noun": noun,
                        "suggested_replacement": replacement or None,
                        "template_name": str(isolation.get("template_name") or ""),
                        "excerpt": stripped[:140],
                    },
                }
            )
    return findings
