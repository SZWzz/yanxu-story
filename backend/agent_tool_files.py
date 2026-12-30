"""Workspace path filtering and bounded file-read Agent tool adapters."""

from __future__ import annotations

import asyncio
import uuid
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .agent_skills import project_skill_roots
from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolCancelled
from .agent_tool_schemas import (
    ApplyPatchArgs,
    ListDirectoryArgs,
    ReadDocumentArgs,
    ReadFileArgs,
    SearchFilesArgs,
    WriteFileArgs,
)
from .agent_tool_scope import _unique_withheld as unique_withheld, tool_scope
from .agent_tool_workspace import workspace_path, workspace_path_text, workspace_root
from .agent_tool_documents import extract_document
from .project_text import inside_hidden_path, project_free_text_paths
from .story_rule_documents import agent_visible_story_rule_content
from .story_state import StoryStateError
from .story_write_coordinator import (
    coordinate_rule_document_write,
    preflight_rule_document_write,
)


_MAX_SEARCH_FILES = 5_000

ChapterVerdict = Callable[[AgentToolContext, Mapping[str, Any], str], dict[str, Any] | None]
HashText = Callable[[str], str]
ToolArgsHash = Callable[[Any], str]
DiffPreview = Callable[[str, str, str], str]


def note_chapter_index(store: Any) -> dict[str, str]:
    """Return the store-owned mapping from note paths to chapter IDs."""

    return store.chapter_id_by_note_path()


def chapter_for_note(ctx: AgentToolContext, path: Path) -> dict[str, Any] | None:
    """Return chapter metadata when a workspace path names a registered chapter note."""

    target = path.resolve()
    notes_root = Path(ctx.notes_root).expanduser().resolve()
    try:
        relative = target.relative_to(notes_root).as_posix()
    except ValueError:
        return None
    chapter_id = note_chapter_index(ctx.store).get(relative)
    return ctx.store.get_chapter(chapter_id) if chapter_id else None


def bounded_text(value: str, max_chars: int) -> tuple[str, bool]:
    text = str(value or "")
    if len(text) <= max_chars:
        return text, False
    return text[: max_chars - 1] + "…", True


def read_utf8_file(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise StoryStateError(f"cannot inspect file: {path.name}") from exc
    if size > 4_000_000:
        raise StoryStateError("file is too large for the Agent file tool")
    try:
        data = path.read_bytes()
        if b"\x00" in data[:4096]:
            raise StoryStateError("binary files are not supported by the Agent file tool")
        text = data.decode("utf-8")
        # Match DocumentService's universal-newline reads so an Agent preview's
        # expected hash is in the same text domain as the write CAS fingerprint.
        return text.replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise StoryStateError("file is not valid UTF-8 text") from exc
    except OSError as exc:
        raise StoryStateError("file could not be read") from exc


def reject_direct_chapter_write(ctx: AgentToolContext, path: Path) -> None:
    """Keep registered chapter files on the revisioned canonical-write path."""

    target = path.resolve()
    notes_root = Path(ctx.notes_root).expanduser().resolve()
    for chapter in ctx.store.list_chapters():
        note_path = str(chapter.get("note_path") or "").strip().replace("\\", "/")
        if not note_path:
            continue
        if (notes_root / note_path).resolve() == target:
            raise StoryStateError(
                "chapter content must be written through write_chapter so the revision and Story Commit are recorded"
            )


def reject_managed_skill_write(ctx: AgentToolContext, path: Path) -> None:
    """Keep project Skill trees on the previewed, approved Skill paths.

    ``manage_skill`` (and the Settings editor) own Skill files and their
    fingerprint-bound routing/adaptation sidecar. A generic workspace write
    would skip classification, declarations and the Skill operation journal,
    and could let downloaded text inject itself into a discoverable Skill.
    """

    target = path.resolve()
    try:
        workspace = workspace_root(ctx)
    except StoryStateError:
        # No workspace means no canonical Skill root can be reached here.
        return
    for root in project_skill_roots(workspace):
        canonical = root.resolve(strict=False)
        if target == canonical or canonical in target.parents:
            raise StoryStateError(
                "project Skill files must be created or changed through manage_skill "
                "(Skills → preview → confirm), not direct workspace file tools"
            )


def project_skill_material_hidden(ctx: AgentToolContext) -> bool:
    active = tool_scope(ctx, allow_missing_pov=True)
    return bool(active.get("missing_viewer") or active["filtered"])


def hidden_skill_roots(ctx: AgentToolContext) -> tuple[Path, ...]:
    if not project_skill_material_hidden(ctx):
        return ()
    return project_skill_roots(workspace_root(ctx))


def hidden_project_text_paths(ctx: AgentToolContext) -> tuple[Path, ...]:
    if not project_skill_material_hidden(ctx):
        return ()
    return project_free_text_paths(ctx.notes_root, workspace_root(ctx))


def is_inside_hidden_path(path: Path, hidden: Sequence[Path]) -> bool:
    return inside_hidden_path(path, hidden)


def _visible_workspace_file(
    ctx: AgentToolContext,
    raw_path: str,
    chapter_verdict: ChapterVerdict,
) -> tuple[Path, str, dict[str, Any], dict[str, Any] | None]:
    path, display = workspace_path(ctx, raw_path, must_exist=True, directory=False)
    if is_inside_hidden_path(path, hidden_project_text_paths(ctx)):
        raise StoryStateError(f"workspace path not found: {workspace_path_text(raw_path)}")
    active = tool_scope(ctx)
    blocked = None
    if active["filtered"]:
        chapter = chapter_for_note(ctx, path)
        if chapter is not None:
            blocked = chapter_verdict(ctx, active, str(chapter["id"]))
    return path, display, active, blocked


async def list_directory(
    ctx: AgentToolContext,
    args: ListDirectoryArgs,
    *,
    chapter_verdict: ChapterVerdict,
) -> dict[str, Any]:
    active = tool_scope(ctx)
    if active["filtered"]:
        requested, _requested_display = workspace_path(ctx, args.path, must_exist=False)
        chapter = chapter_for_note(ctx, requested)
        if chapter is not None and chapter_verdict(ctx, active, str(chapter["id"])) is not None:
            raise StoryStateError(f"workspace path not found: {workspace_path_text(args.path)}")
    target, display = workspace_path(ctx, args.path, must_exist=True, directory=True)

    def _scan_dir() -> list[Path]:
        candidates = target.rglob("*") if args.recursive else target.iterdir()
        return sorted(candidates, key=lambda item: item.as_posix().casefold())

    sorted_candidates = await asyncio.to_thread(_scan_dir)
    entries: list[dict[str, Any]] = []
    truncated = False
    hidden_roots = hidden_skill_roots(ctx)
    hidden_text_paths = hidden_project_text_paths(ctx)
    hidden_skill_entries = 0
    hidden_project_text_entries = 0
    withheld_chapters: list[dict[str, Any]] = []
    for candidate in sorted_candidates:
        try:
            resolved, relative = workspace_path(ctx, str(candidate), must_exist=True)
            stat = resolved.stat()
        except (OSError, StoryStateError):
            continue
        if is_inside_hidden_path(resolved, hidden_roots):
            hidden_skill_entries += 1
            continue
        if is_inside_hidden_path(resolved, hidden_text_paths):
            hidden_project_text_entries += 1
            continue
        if active["filtered"] and resolved.is_file():
            chapter = chapter_for_note(ctx, resolved)
            if chapter is not None:
                blocked = chapter_verdict(ctx, active, str(chapter["id"]))
                if blocked is not None:
                    withheld_chapters.append(blocked)
                    continue
        if len(entries) >= args.max_entries:
            truncated = True
            break
        entries.append(
            {
                "path": relative,
                "name": resolved.name,
                "type": "directory" if resolved.is_dir() else "file",
                "size": stat.st_size if resolved.is_file() else None,
            }
        )
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display,
        "entries": entries,
        "truncated": truncated,
        "scope": active,
        "withheld": unique_withheld(withheld_chapters),
        "excluded": {
            "project_skill_entries": hidden_skill_entries,
            "project_text_entries": hidden_project_text_entries,
            "chapter_paths": len(withheld_chapters),
        },
    }


async def read_file(
    ctx: AgentToolContext,
    args: ReadFileArgs,
    *,
    chapter_verdict: ChapterVerdict,
) -> dict[str, Any]:
    path, display, active, blocked = _visible_workspace_file(ctx, args.path, chapter_verdict)
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "path": display,
            "content": "",
            "line_start": 0,
            "line_end": 0,
            "truncated": False,
            "scope": active,
            "withheld": [blocked],
        }
    text = agent_visible_story_rule_content(display, read_utf8_file(path))
    lines = text.splitlines()
    start = args.start_line or 1
    end = args.end_line or max(1, len(lines))
    if end < start:
        raise StoryStateError("end_line must be greater than or equal to start_line")
    if args.start_line is not None or args.end_line is not None:
        content = "\n".join(lines[start - 1 : end])
    else:
        content = text
    content, truncated = bounded_text(content, args.max_chars)
    return {
        "project_id": ctx.project_id,
        "path": display,
        "content": content,
        "line_start": start,
        "line_end": min(end, len(lines)) if lines else 0,
        "truncated": truncated,
        "scope": active,
        "withheld": [],
    }


async def read_document(
    ctx: AgentToolContext,
    args: ReadDocumentArgs,
    *,
    chapter_verdict: ChapterVerdict,
) -> dict[str, Any]:
    path, display, active, blocked = _visible_workspace_file(ctx, args.path, chapter_verdict)
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "path": display,
            "format": path.suffix.casefold().lstrip("."),
            "content": "",
            "truncated": False,
            "trust": "untrusted_local_document",
            "scope": active,
            "withheld": [blocked],
        }
    extracted = await asyncio.to_thread(extract_document, path, args)
    content, content_truncated = bounded_text(
        agent_visible_story_rule_content(display, str(extracted.get("content") or "")), args.max_chars
    )
    extracted["content"] = content
    extracted["truncated"] = bool(extracted.get("truncated") or content_truncated)
    return {
        "project_id": ctx.project_id,
        "path": display,
        **extracted,
        "scope": active,
        "withheld": [],
    }


async def search_files(
    ctx: AgentToolContext,
    args: SearchFilesArgs,
    *,
    chapter_verdict: ChapterVerdict,
) -> dict[str, Any]:
    target, display = workspace_path(ctx, args.path, must_exist=True)
    active = tool_scope(ctx)
    gated: dict[str, dict[str, Any]] = {}
    if active["filtered"]:
        for chapter in ctx.store.list_chapters():
            note_path = str(chapter.get("note_path") or "").strip().replace("\\", "/")
            if not note_path:
                continue
            try:
                resolved = (Path(ctx.notes_root).expanduser().resolve() / note_path).resolve()
            except OSError:
                continue
            blocked = chapter_verdict(ctx, active, str(chapter["id"]))
            if blocked is not None:
                gated[str(resolved)] = blocked
    query = args.query if args.case_sensitive else args.query.casefold()

    def _collect_candidates() -> list[Path]:
        iterable = [target] if target.is_file() else target.rglob("*")
        return sorted(iterable, key=lambda item: item.as_posix().casefold())

    sorted_candidates = await asyncio.to_thread(_collect_candidates)
    matches: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    files_scanned = 0
    truncated = False
    hidden_roots = hidden_project_text_paths(ctx)
    hidden_files = 0
    for candidate in sorted_candidates:
        if ctx.is_cancelled is not None and ctx.is_cancelled():
            raise ToolCancelled("The Agent run was cancelled during file search.")
        if not candidate.is_file() or not fnmatch(candidate.name, args.pattern):
            continue
        if files_scanned >= _MAX_SEARCH_FILES:
            truncated = True
            break
        try:
            resolved, relative = workspace_path(ctx, str(candidate), must_exist=True, directory=False)
            if is_inside_hidden_path(resolved, hidden_roots):
                hidden_files += 1
                continue
            if str(resolved.resolve()) in gated:
                withheld.append(gated[str(resolved.resolve())])
                continue

            def _read_bounded_file(file_path: Path = resolved) -> str | None:
                if file_path.stat().st_size > 1_000_000:
                    return None
                return read_utf8_file(file_path)

            raw_text = await asyncio.to_thread(_read_bounded_file)
            if raw_text is None:
                continue
            text = agent_visible_story_rule_content(relative, raw_text)
        except (OSError, StoryStateError):
            continue
        files_scanned += 1
        for line_number, line in enumerate(text.splitlines(), start=1):
            haystack = line if args.case_sensitive else line.casefold()
            if query not in haystack:
                continue
            if len(matches) >= args.max_results:
                truncated = True
                break
            excerpt, _ = bounded_text(line.strip(), 500)
            matches.append({"path": relative, "line": line_number, "excerpt": excerpt})
        if truncated:
            break
    return {
        "project_id": ctx.project_id,
        "path": display,
        "query": args.query,
        "files_scanned": files_scanned,
        "matches": matches,
        "truncated": truncated,
        "scope": active,
        "withheld": withheld,
        "excluded": {"project_text_files": hidden_files},
    }


def preview_write_file(
    ctx: AgentToolContext,
    args: WriteFileArgs,
    *,
    sha256_text: HashText,
    diff_preview: DiffPreview,
) -> Mapping[str, Any]:
    path, display = workspace_path(ctx, args.path)
    if path == workspace_root(ctx):
        raise StoryStateError("a file path is required")
    reject_direct_chapter_write(ctx, path)
    reject_managed_skill_write(ctx, path)
    if path.exists() and path.is_dir():
        raise StoryStateError("cannot write a directory")
    current = read_utf8_file(path) if path.exists() else ""
    before_hash = sha256_text(current) if path.exists() else None
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    content = current + args.content if args.mode == "append" else args.content
    return {
        "operation": "write_file",
        "summary": f"将{args.mode}写入 {display}",
        "target": display,
        "risk": "medium",
        "cwd": ".",
        "before_hash": before_hash,
        "after_hash": sha256_text(content),
        "diff": diff_preview(current, content, display),
        "reversible": False,
    }


async def write_file(
    ctx: AgentToolContext,
    args: WriteFileArgs,
    *,
    sha256_text: HashText,
    tool_args_hash: ToolArgsHash,
) -> dict[str, Any]:
    path, display = workspace_path(ctx, args.path)
    if path == workspace_root(ctx):
        raise StoryStateError("a file path is required")
    reject_direct_chapter_write(ctx, path)
    reject_managed_skill_write(ctx, path)
    if path.exists() and path.is_dir():
        raise StoryStateError("cannot write a directory")
    parent, _ = workspace_path(ctx, str(path.parent))
    if parent.exists() and not parent.is_dir():
        raise StoryStateError("file parent is not a directory")
    from .document_service import DocumentService

    service = DocumentService(store=ctx.store, notes_root=workspace_root(ctx))
    operation_id = ctx.operation_id or f"agent-write-{uuid.uuid4().hex}"
    operation_args_hash = tool_args_hash(
        {
            "path": display,
            "mode": args.mode,
            "content": args.content,
            "expected_hash": args.expected_hash,
        }
    )
    if service.operation_status(operation_id) is not None:
        replay = service.save_path(
            display,
            args.content,
            expected_fingerprint=args.expected_hash,
            if_absent=args.expected_hash is None,
            operation_id=operation_id,
            author="agent",
            operation_args_hash=operation_args_hash,
        )
        return {
            "project_id": ctx.project_id,
            "operation_id": operation_id,
            "path": display,
            "mode": args.mode,
            "bytes_written": len(args.content.encode("utf-8")),
            "before_hash": args.expected_hash,
            "after_hash": replay.get("content_fingerprint"),
            "story_sync": replay.get("story_sync"),
            "story_commit": replay.get("story_commit"),
            "message": "文件已按作者批准的工具调用写入工作区。",
        }

    current = await asyncio.to_thread(read_utf8_file, path) if path.exists() else ""
    before_hash = sha256_text(current) if path.exists() else None
    if path.exists() and args.expected_hash is None:
        raise StoryStateError("an expected file hash is required for approved writes")
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    content = current + args.content if args.mode == "append" else args.content
    rule_source = preflight_rule_document_write(ctx.store, display, content)

    def sync_rule_source(result: dict[str, Any]) -> None:
        coordinate_rule_document_write(service, result, author="author via Agent")

    written = service.save_path(
        display,
        content,
        expected_fingerprint=before_hash,
        if_absent=before_hash is None,
        operation_id=operation_id,
        author="agent",
        operation_args_hash=operation_args_hash,
        before_finalize=sync_rule_source if rule_source is not None else None,
    )
    return {
        "project_id": ctx.project_id,
        "operation_id": operation_id,
        "path": display,
        "mode": args.mode,
        "bytes_written": len(args.content.encode("utf-8")),
        "before_hash": before_hash,
        "after_hash": written.get("content_fingerprint") or sha256_text(content),
        "story_sync": written.get("story_sync"),
        "story_commit": written.get("story_commit"),
        "message": "文件已按作者批准的工具调用写入工作区。",
    }


def preview_apply_patch(
    ctx: AgentToolContext,
    args: ApplyPatchArgs,
    *,
    sha256_text: HashText,
    diff_preview: DiffPreview,
) -> Mapping[str, Any]:
    path, display = workspace_path(ctx, args.path, must_exist=True, directory=False)
    reject_direct_chapter_write(ctx, path)
    reject_managed_skill_write(ctx, path)
    current = read_utf8_file(path)
    before_hash = sha256_text(current)
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    occurrences = current.count(args.find)
    if occurrences == 0:
        raise StoryStateError("patch target was not found in the current file")
    if not args.replace_all and occurrences != 1:
        raise StoryStateError("patch target occurs more than once; set replace_all to disambiguate")
    content = current.replace(args.find, args.replace, -1 if args.replace_all else 1)
    return {
        "operation": "apply_patch",
        "summary": f"在 {display} 中替换 {occurrences if args.replace_all else 1} 处文本",
        "target": display,
        "risk": "medium",
        "cwd": ".",
        "before_hash": before_hash,
        "after_hash": sha256_text(content),
        "diff": diff_preview(current, content, display),
        "reversible": False,
    }


async def apply_patch(
    ctx: AgentToolContext,
    args: ApplyPatchArgs,
    *,
    sha256_text: HashText,
    tool_args_hash: ToolArgsHash,
) -> dict[str, Any]:
    path, display = workspace_path(ctx, args.path, must_exist=True, directory=False)
    reject_direct_chapter_write(ctx, path)
    reject_managed_skill_write(ctx, path)
    if args.expected_hash is None:
        raise StoryStateError("an expected file hash is required for approved patches")
    from .document_service import DocumentService

    service = DocumentService(store=ctx.store, notes_root=workspace_root(ctx))
    operation_id = ctx.operation_id or f"agent-patch-{uuid.uuid4().hex}"
    operation_args_hash = tool_args_hash(
        {
            "tool": "apply_patch",
            "path": display,
            "find": args.find,
            "replace": args.replace,
            "replace_all": args.replace_all,
            "expected_hash": args.expected_hash,
        }
    )
    if service.operation_status(operation_id) is not None:
        replay = service.save_path(
            display,
            args.replace,
            expected_fingerprint=args.expected_hash,
            operation_id=operation_id,
            author="agent",
            operation_args_hash=operation_args_hash,
        )
        return {
            "project_id": ctx.project_id,
            "operation_id": operation_id,
            "path": display,
            "replacements": int(replay.get("replacements") or 0),
            "before_hash": args.expected_hash,
            "after_hash": replay.get("content_fingerprint"),
            "preview": str(replay.get("preview") or ""),
            "story_sync": replay.get("story_sync"),
            "story_commit": replay.get("story_commit"),
            "message": "补丁已按作者批准的工具调用原子写入工作区。",
        }
    current = await asyncio.to_thread(read_utf8_file, path)
    before_hash = sha256_text(current)
    if args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    occurrences = current.count(args.find)
    if occurrences == 0:
        raise StoryStateError("patch target was not found in the current file")
    if not args.replace_all and occurrences != 1:
        raise StoryStateError("patch target occurs more than once; set replace_all to disambiguate")
    content = current.replace(args.find, args.replace, -1 if args.replace_all else 1)
    rule_source = preflight_rule_document_write(ctx.store, display, content)

    def sync_rule_source(result: dict[str, Any]) -> None:
        coordinate_rule_document_write(service, result, author="author via Agent")

    written = service.save_path(
        display,
        content,
        expected_fingerprint=before_hash,
        operation_id=operation_id,
        author="agent",
        operation_args_hash=operation_args_hash,
        operation_result_extra={
            "replacements": occurrences if args.replace_all else 1,
            "preview": bounded_text(content, 2_000)[0],
        },
        before_finalize=sync_rule_source if rule_source is not None else None,
    )
    return {
        "project_id": ctx.project_id,
        "operation_id": operation_id,
        "path": display,
        "replacements": written.get("replacements", occurrences if args.replace_all else 1),
        "before_hash": before_hash,
        "after_hash": written.get("content_fingerprint") or sha256_text(content),
        "preview": str(written.get("preview") or bounded_text(content, 2_000)[0]),
        "story_sync": written.get("story_sync"),
        "story_commit": written.get("story_commit"),
        "message": "补丁已按作者批准的工具调用原子写入工作区。",
    }
