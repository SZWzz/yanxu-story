"""Vault walks, tag/link extraction, and the caches behind them."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import note_index
from .note_index import NoteRecord, extract_links_from_content
from .vault_paths import get_media_type

logger = logging.getLogger("uvicorn.error")


# ============================================================================
# In-memory caches
#
# Two layers:
#   _tag_cache / _links_cache : per-file, mtime-keyed. Avoid re-parsing the
#     same file on warm scans. Used by get_tags_and_links_cached.
#   _SCAN_WALK_CACHE          : per-scan TTL cache. Avoids repeated full-
#     directory walks when several endpoints fire in quick succession.
#
# All three are invalidated on every mutation (save/delete/move). The
# note_index in note_index.py is the system of record for derived data
# (links, backlinks, tags-by-name, search) — these caches just exist to
# avoid double-reading files we already parsed.
# ============================================================================

_tag_cache: Dict[str, Tuple[float, List[str]]] = {}


_links_cache: Dict[str, Tuple[float, Dict[str, List[str]]]] = {}


_SCAN_WALK_CACHE_LOCK = threading.Lock()


_SCAN_WALK_CACHE_TTL_SECONDS = 1.0


# key: (resolved_notes_dir, include_media) -> (cached_at_monotonic_seconds, (notes, folders))
_SCAN_WALK_CACHE: Dict[Tuple[str, bool], Tuple[float, Tuple[List[Dict], List[str]]]] = {}


def _scan_cache_get(key: Tuple[str, bool]) -> Optional[Tuple[List[Dict], List[str]]]:
    now = time.monotonic()
    with _SCAN_WALK_CACHE_LOCK:
        entry = _SCAN_WALK_CACHE.get(key)
        if not entry:
            return None
        cached_at, value = entry
        if (now - cached_at) > _SCAN_WALK_CACHE_TTL_SECONDS:
            _SCAN_WALK_CACHE.pop(key, None)
            return None
        return value


def _scan_cache_set(key: Tuple[str, bool], value: Tuple[List[Dict], List[str]]) -> None:
    with _SCAN_WALK_CACHE_LOCK:
        _SCAN_WALK_CACHE[key] = (time.monotonic(), value)


def _scan_cache_invalidate() -> None:
    """Drop the TTL scan cache. Called from every mutation handler."""
    with _SCAN_WALK_CACHE_LOCK:
        _SCAN_WALK_CACHE.clear()


def _drop_path_caches(full_path: Path) -> None:
    """Evict the per-file mtime caches for a single note."""
    key = str(full_path)
    _tag_cache.pop(key, None)
    _links_cache.pop(key, None)


def _drop_prefix_caches(folder_full_path: Path) -> None:
    """Evict per-file mtime caches for every entry under a folder."""
    prefix = str(folder_full_path)
    for k in [k for k in _tag_cache if k.startswith(prefix)]:
        _tag_cache.pop(k, None)
    for k in [k for k in _links_cache if k.startswith(prefix)]:
        _links_cache.pop(k, None)


def get_tags_and_links_cached(
    file_path: Path,
    rel_path: Optional[str] = None,
    notes_dir: Optional[str] = None,
) -> Tuple[List[str], Dict[str, List[str]]]:
    """Fused tags + raw-links extraction, mtime-cached. Tries in-process
    per-file caches first, then the NoteIndex (when rel_path is provided),
    then reads the file."""
    try:
        mtime = file_path.stat().st_mtime
        file_key = str(file_path)

        tag_cached = _tag_cache.get(file_key)
        link_cached = _links_cache.get(file_key)
        tags_ok = tag_cached is not None and tag_cached[0] == mtime
        links_ok = link_cached is not None and link_cached[0] == mtime

        if tags_ok and links_ok:
            return tag_cached[1], link_cached[1]

        if rel_path is not None:
            indexed = note_index.try_get_extraction(rel_path, mtime, notes_dir)
            if indexed is not None:
                idx_tags, idx_links = indexed
                _tag_cache[file_key] = (mtime, idx_tags)
                _links_cache[file_key] = (mtime, idx_links)
                return idx_tags, idx_links

        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        tags = tag_cached[1] if tags_ok else parse_tags(content)
        links = link_cached[1] if links_ok else extract_links_from_content(content)

        if not tags_ok:
            _tag_cache[file_key] = (mtime, tags)
        if not links_ok:
            _links_cache[file_key] = (mtime, links)

        return tags, links
    except Exception:
        return [], {"wikilinks": [], "mdlinks": []}


def parse_tags(content: str) -> List[str]:
    """
    Extract tags from YAML frontmatter in markdown content.

    Supported formats:
    ---
    tags: [python, tutorial, backend]
    ---

    or

    ---
    tags:
      - python
      - tutorial
      - backend
    ---

    Args:
        content: Markdown content with optional YAML frontmatter

    Returns:
        List of tag strings (lowercase, no duplicates)
    """
    tags = []

    # Check if content starts with frontmatter
    if not content.strip().startswith('---'):
        return tags

    try:
        # Extract frontmatter (between first two --- markers)
        lines = content.split('\n')
        if lines[0].strip() != '---':
            return tags

        # Find closing ---
        end_idx = None
        for i in range(1, len(lines)):
            if lines[i].strip() == '---':
                end_idx = i
                break

        if end_idx is None:
            return tags

        frontmatter_lines = lines[1:end_idx]

        # Parse tags field
        in_tags_list = False
        for line in frontmatter_lines:
            stripped = line.strip()

            # Check for inline array format: tags: [tag1, tag2, tag3]
            if stripped.startswith('tags:'):
                rest = stripped[5:].strip()
                if rest.startswith('[') and rest.endswith(']'):
                    # Parse JSON-compatible inline arrays first. The tag
                    # service writes this form so quoted CJK tags remain
                    # round-trippable; retain the simple comma fallback for
                    # legacy YAML such as [python, tutorial].
                    try:
                        parsed = json.loads(rest)
                    except (TypeError, ValueError):
                        parsed = None
                    if isinstance(parsed, list):
                        tags.extend([str(tag).strip().lower() for tag in parsed if str(tag).strip()])
                    else:
                        tags_str = rest[1:-1]  # Remove [ and ]
                        raw_tags = [t.strip().strip('"\'') for t in tags_str.split(',')]
                        tags.extend([t.lower() for t in raw_tags if t])
                    break
                elif rest:
                    # Single tag without brackets
                    tags.append(rest.strip().strip('"\'').lower())
                    break
                else:
                    # Multi-line list format
                    in_tags_list = True
            elif in_tags_list:
                if stripped.startswith('-'):
                    # List item
                    tag = stripped[1:].strip()
                    if tag:
                        tags.append(tag.lower())
                elif stripped and not stripped.startswith('#'):
                    # End of tags list
                    break

        # Remove duplicates and return
        return sorted(list(set(tags)))

    except Exception as e:
        logger.error("Error parsing tags: %s", e)
        return []


def get_all_tags(notes_dir: str) -> Dict[str, int]:
    """All tags in the vault with note counts."""
    ensure_index_built(notes_dir)
    return note_index.get_all_tags(notes_dir)


def get_notes_by_tag(notes_dir: str, tag: str) -> List[Dict]:
    """All notes carrying `tag` (case-insensitive)."""
    ensure_index_built(notes_dir)
    idx = note_index.get_index(notes_dir)
    records = [idx.get_note_record(p) for p in note_index.get_paths_for_tag(tag.lower(), notes_dir)]
    matching = [
        {
            "name": r.name,
            "path": r.path,
            "folder": r.folder,
            "modified": r.modified,
            "size": r.size,
            "tags": list(r.tags),
        }
        for r in records
        if r is not None and r.type == "note"
    ]
    matching.sort(key=lambda n: n["modified"], reverse=True)
    return matching


def scan_notes_fast_walk(notes_dir: str, use_cache: bool = True, include_media: bool = False) -> Tuple[List[Dict], List[str]]:
    """Fast scanner using os.walk (pure Python + stdlib).

    Args:
        notes_dir: Base notes directory
    """
    notes_path = Path(notes_dir)

    cache_key = (str(notes_path.resolve()), include_media)
    if use_cache:
        cached = _scan_cache_get(cache_key)
        if cached is not None:
            return cached

        if not include_media:
            media_cache_key = (str(notes_path.resolve()), True)
            media_cached = _scan_cache_get(media_cache_key)
            if media_cached is not None:
                media_notes, media_folders = media_cached
                normalized_notes = []
                for note in media_notes:
                    if not Path(note.get("path", "")).match("*.md"):
                        continue
                    normalized_note = dict(note)
                    normalized_note["type"] = "note"
                    normalized_notes.append(normalized_note)

                normalized_value = (normalized_notes, media_folders)
                _scan_cache_set(cache_key, normalized_value)
                return normalized_value

    # Walk the vault once. Tag/link extraction is parallelized below across
    # the markdown files we collected here.
    notes: List[Dict] = []
    folders_set = set()
    md_to_extract: List[Tuple[int, Path, str]] = []  # (index, full_path, rel_path)

    for root, dirnames, filenames in os.walk(notes_path):
        root_path = Path(root)
        rel_folder = root_path.relative_to(notes_path).as_posix()
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith('.') and not (rel_folder == '.' and d == 'plugins')
        ]
        if rel_folder != "." and not rel_folder.startswith('.'):
            folders_set.add(rel_folder)

        for filename in filenames:
            if filename.startswith('.'):
                continue

            full_path = root_path / filename
            try:
                st = full_path.stat()
            except OSError:
                continue

            relative_path = full_path.relative_to(notes_path)
            media_type = get_media_type(filename) if include_media else None
            is_markdown = full_path.suffix.lower() == '.md'
            should_include = is_markdown or (include_media and media_type is not None)
            if not should_include:
                continue

            folder = relative_path.parent.as_posix()
            rel_str = relative_path.as_posix()
            notes.append({
                "name": full_path.stem,
                "path": rel_str,
                "folder": "" if folder == "." else folder,
                "modified": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                "size": st.st_size,
                "type": media_type if media_type else "note",
                "tags": [],
                "_mtime": st.st_mtime,  # internal — popped before returning
            })
            if is_markdown:
                md_to_extract.append((len(notes) - 1, full_path, rel_str))

    # Tag + raw-link extraction in parallel. Search-index terms are built
    # later, lazily, on the first /api/search call.
    sources_raw: Dict[str, Dict[str, List[str]]] = {}
    if md_to_extract:
        path_pairs = [(full, rel) for (_, full, rel) in md_to_extract]
        if len(md_to_extract) >= 50:
            workers = min(8, (os.cpu_count() or 4))
            with ThreadPoolExecutor(max_workers=workers) as ex:
                extraction = list(ex.map(
                    lambda pair: get_tags_and_links_cached(pair[0], pair[1], notes_dir),
                    path_pairs,
                ))
        else:
            extraction = [get_tags_and_links_cached(full, rel, notes_dir) for (full, rel) in path_pairs]

        for (idx, _full, rel_str), (tags, links) in zip(md_to_extract, extraction):
            notes[idx]["tags"] = tags
            sources_raw[rel_str] = links

    # Push the result into the NoteIndex. Short-circuits on warm scans.
    notes_meta = [
        NoteRecord(
            path=n["path"],
            name=n["name"],
            folder=n["folder"],
            modified=n["modified"],
            size=n["size"],
            type=n["type"],
            mtime=n["_mtime"],
            tags=tuple(n["tags"]),
        )
        for n in notes
    ]
    note_index.populate_from_scan(notes_meta, folders_set, sources_raw, notes_dir)

    for n in notes:
        n.pop("_mtime", None)

    value = (sorted(notes, key=lambda x: x.get('modified', ''), reverse=True), sorted(folders_set))
    if use_cache:
        _scan_cache_set(cache_key, value)
    return value


def ensure_index_built(notes_dir: str) -> None:
    """Trigger a fresh scan when the NoteIndex hasn't been populated yet.
    Scans with include_media=True so every index consumer (stats, notes,
    backlinks, search) shares one fingerprint and never thrashes."""
    if not note_index.get_index(notes_dir).is_built():
        scan_notes_fast_walk(notes_dir, use_cache=False, include_media=True)
