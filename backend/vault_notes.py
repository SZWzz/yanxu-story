"""Note read/write/search/backlink operations over the vault."""

from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from . import note_index
from .note_index import extract_links_from_content
from .vault_paths import validate_path_security
from .vault_scan import (
    _drop_path_caches,
    _links_cache,
    _scan_cache_invalidate,
    _tag_cache,
    ensure_index_built,
    parse_tags,
)


# 一份**嵌在笔记正文里**的正典记录块长这样：`<!-- storyide:<类型>:<id> -->` 起头，紧跟块正文。
# 读它的人有两处（打包层的裁块判定、检索通道的摘要窗口），写它的人在 `story_knowledge.py` 里还是各写各的
# f-string —— 那一份漂移另列一片收，这里先把"读"这一侧收成一处。
EMBEDDED_MARKER_RE = re.compile(
    r"<!--\s*storyide:(fact|relationship|relationship_episode|event|thread|thread_node):([0-9A-Za-z_]+)\s*-->"
)


def get_note_content(notes_dir: str, note_path: str) -> Optional[str]:
    """Get the content of a specific note"""
    full_path = Path(notes_dir) / note_path

    if not full_path.exists() or not full_path.is_file():
        return None

    # Security check: ensure the path is within notes_dir and is a markdown note
    if not validate_path_security(notes_dir, full_path):
        return None
    if full_path.suffix.lower() != ".md":
        return None

    with open(full_path, 'r', encoding='utf-8') as f:
        return f.read()


def save_note(notes_dir: str, note_path: str, content: str) -> bool:
    """Save or update a note."""
    full_path = Path(notes_dir) / note_path
    if not note_path.endswith('.md'):
        full_path = full_path.with_suffix('.md')

    if not validate_path_security(notes_dir, full_path):
        return False

    full_path.parent.mkdir(parents=True, exist_ok=True)
    # newline=""：正文里就是正文的字节。默认的文本写模式在 Windows 上把每个 `\n` 翻成 `\r\n`，
    # 于是同一章在 Windows 与 macOS/Linux 的作者库里不是同一串字节 —— 指纹、大小、版本探测
    # 全跟上一次记录对不上（实测本机 3 条 `conflict_fingerprint` / `13 != 12` 就是这么来的）。
    # 与 backend/document_service.py#_atomic_write 同一口径。
    with open(full_path, 'w', encoding='utf-8', newline='') as f:
        f.write(content)

    # Refresh the per-file mtime caches with what we just wrote, so the next
    # scan doesn't re-parse this file. extract_links + parse_tags + save are
    # tiny relative to the file write.
    try:
        mtime = full_path.stat().st_mtime
        file_key = str(full_path)
        _tag_cache[file_key] = (mtime, parse_tags(content))
        _links_cache[file_key] = (mtime, extract_links_from_content(content))
    except Exception:
        pass  # caches are best-effort

    note_index.on_note_saved(notes_dir, full_path, content)
    _scan_cache_invalidate()
    return True


def delete_note(notes_dir: str, note_path: str) -> bool:
    """Delete a note."""
    full_path = Path(notes_dir) / note_path
    if not full_path.exists():
        return False
    if not validate_path_security(notes_dir, full_path):
        return False

    _drop_path_caches(full_path)
    full_path.unlink()
    note_index.on_note_deleted(notes_dir, full_path)
    _scan_cache_invalidate()
    return True


def move_note(notes_dir: str, old_path: str, new_path: str) -> tuple[bool, str]:
    """Move a note. Returns (success, error_message)."""
    old_full_path = Path(notes_dir) / old_path
    new_full_path = Path(notes_dir) / new_path

    if not validate_path_security(notes_dir, old_full_path):
        return False, "Invalid source path"
    if not validate_path_security(notes_dir, new_full_path):
        return False, "Invalid destination path"
    if not old_full_path.exists():
        return False, f"Source note does not exist: {old_path}"
    if new_full_path.exists():
        return False, f"A note already exists at: {new_path}"

    _drop_path_caches(old_full_path)

    try:
        new_full_path.parent.mkdir(parents=True, exist_ok=True)
        old_full_path.rename(new_full_path)
    except Exception as e:
        return False, f"Failed to move file: {str(e)}"

    note_index.on_note_renamed(notes_dir, old_full_path, new_full_path)
    _scan_cache_invalidate()
    return True, ""


def create_note_metadata(notes_dir: str, note_path: str) -> Dict:
    """Get metadata for a note"""
    full_path = Path(notes_dir) / note_path

    if not full_path.exists() or not full_path.is_file():
        return {}

    # Security check: ensure the path is within notes_dir (same as get_note_content)
    if not validate_path_security(notes_dir, full_path):
        return {}

    stat = full_path.stat()

    # Count lines with proper file handle management
    with open(full_path, 'r', encoding='utf-8') as f:
        line_count = sum(1 for _ in f)

    return {
        "created": datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc).isoformat(),
        "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        "size": stat.st_size,
        "lines": line_count
    }


def search_notes(notes_dir: str, query: str) -> List[Dict]:
    """Full-text search through note contents. Narrow the candidate set via
    the inverted index, then run the snippet extractor on each candidate."""
    from html import escape
    results: List[Dict] = []

    ensure_index_built(notes_dir)
    note_index.ensure_search_index(notes_dir)
    candidates = note_index.get_search_candidates(query, notes_dir)

    idx = note_index.get_index(notes_dir)
    if candidates is None:
        # Nothing in the query is indexable, "???" for instance — the index
        # can't narrow it, so iterate every note.
        candidate_records = idx.all_note_records()
    else:
        candidate_records = [(p, idx.get_note_record(p)) for p in candidates]
        candidate_records = [(p, r) for (p, r) in candidate_records if r is not None and r.type == "note"]

    candidate_records.sort(key=lambda pr: pr[1].mtime, reverse=True)
    iterable = [{"path": p, "name": r.name} for (p, r) in candidate_records]

    for note in iterable:
        path = note["path"]
        md_file = Path(notes_dir) / path
        try:
            with open(md_file, 'r', encoding='utf-8') as f:
                content = f.read()

            matches = list(re.finditer(re.escape(query), content, re.IGNORECASE))
            if not matches:
                continue

            matched_lines = []
            for match in matches[:3]:
                start_index = match.start()
                end_index = match.end()
                matched_text = match.group()

                context_start = max(0, start_index - 15)
                context_end = min(len(content), end_index + 15)

                raw_before = content[context_start:start_index].replace('\n', ' ')
                raw_match = matched_text.replace('\n', ' ')
                raw_after = content[end_index:context_end].replace('\n', ' ')

                before = escape(raw_before)
                after = escape(raw_after)
                matched_clean = escape(raw_match)

                snippet = f'{before}<mark class="search-highlight">{matched_clean}</mark>{after}'
                prefix = '...' if context_start > 0 else ''
                suffix = '...' if context_end < len(content) else ''
                if prefix:
                    snippet = prefix + snippet
                if suffix:
                    snippet = snippet + suffix

                plain_snippet = f'{prefix}{raw_before}{raw_match}{raw_after}{suffix}'
                hl_start = len(prefix) + len(raw_before)
                hl_end = hl_start + len(raw_match)

                line_number = content.count('\n', 0, start_index) + 1
                matched_lines.append({
                    "line_number": line_number,
                    "context": snippet,
                    "plain_snippet": plain_snippet,
                    "highlights": [[hl_start, hl_end]],
                })

            relative_path = Path(path)
            results.append({
                "name": md_file.stem,
                "path": str(relative_path.as_posix()),
                "folder": str(relative_path.parent.as_posix()) if str(relative_path.parent) != "." else "",
                "matches": matched_lines,
            })
        except Exception:
            continue

    return results


def _extract_backlink_references(
    notes_dir: str,
    source_path: str,
    target_path: str,
    target_path_lower: str,
    target_path_no_ext_lower: str,
    wikilink_refs: set,
) -> List[Dict]:
    """Read one source file and pull line-level references that point to target.

    Same regex + resolution rules as the legacy get_backlinks loop body; just
    factored out so both the index-driven and the legacy code paths use the
    exact same context-extraction logic.
    """
    source_folder = str(Path(source_path).parent).replace('\\', '/')
    if source_folder == '.':
        source_folder = ''

    full_path = Path(notes_dir) / source_path
    try:
        with open(full_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except Exception:
        return []

    lines = content.split('\n')
    found_links: List[Dict] = []

    for line_num, line in enumerate(lines, 1):
        for match in re.finditer(r'\[\[([^\]|]+)(?:\|[^\]]+)?\]\]', line):
            link_target = match.group(1).strip().lower()
            link_target_no_ext = link_target.replace('.md', '')
            if link_target in wikilink_refs or link_target_no_ext in wikilink_refs:
                start = max(0, match.start() - 30)
                end = min(len(line), match.end() + 30)
                context = line[start:end]
                if start > 0:
                    context = '...' + context
                if end < len(line):
                    context = context + '...'
                found_links.append({
                    "line_number": line_num,
                    "context": context,
                    "type": "wikilink",
                })

        for match in re.finditer(r'\[([^\]]+)\]\((?!https?://|mailto:|#|data:)([^\)]+)\)', line):
            link_path = match.group(2).split('#')[0]
            if not link_path:
                continue
            link_path = urllib.parse.unquote(link_path)
            if link_path.startswith('./'):
                link_path = link_path[2:]
            link_path_with_md = link_path if link_path.endswith('.md') else link_path + '.md'

            resolved_path = None
            if source_folder and not link_path.startswith('/'):
                relative_path = f"{source_folder}/{link_path_with_md}"
                if relative_path.lower() == target_path_lower:
                    resolved_path = target_path
                elif f"{source_folder}/{link_path}".lower() == target_path_no_ext_lower:
                    resolved_path = target_path
            if not resolved_path:
                if link_path_with_md.lower() == target_path_lower:
                    resolved_path = target_path
                elif link_path.lower() == target_path_no_ext_lower:
                    resolved_path = target_path

            if resolved_path:
                start = max(0, match.start() - 30)
                end = min(len(line), match.end() + 30)
                context = line[start:end]
                if start > 0:
                    context = '...' + context
                if end < len(line):
                    context = context + '...'
                found_links.append({
                    "line_number": line_num,
                    "context": context,
                    "type": "markdown",
                })

    return found_links


def get_backlinks(notes_dir: str, target_note_path: str) -> List[Dict]:
    """All notes that link TO `target_note_path`. The index narrows the
    candidate set; we only read the candidate files for line context."""
    target_path = target_note_path
    target_path_lower = target_path.lower()
    target_path_no_ext_lower = target_path_lower.replace('.md', '')
    wikilink_refs = {
        target_path_lower,
        target_path_no_ext_lower,
        Path(target_path).stem.lower(),
    }

    ensure_index_built(notes_dir)
    idx = note_index.get_index(notes_dir)
    candidates = note_index.get_backlink_candidates(target_path, notes_dir)
    records = [(p, idx.get_note_record(p)) for p in candidates]
    records = [(p, r) for (p, r) in records if r is not None and r.type == "note" and p != target_path]
    records.sort(key=lambda pr: pr[1].mtime, reverse=True)

    backlinks: List[Dict] = []
    for source_path, record in records:
        refs = _extract_backlink_references(
            notes_dir,
            source_path,
            target_path,
            target_path_lower,
            target_path_no_ext_lower,
            wikilink_refs,
        )
        if refs:
            backlinks.append({
                "path": source_path,
                "name": record.name.replace('.md', ''),
                "references": refs[:3],
            })
    return backlinks
