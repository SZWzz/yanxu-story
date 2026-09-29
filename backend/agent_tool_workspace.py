"""Shared workspace path policy for Agent read, write, and command tools."""

from __future__ import annotations

from pathlib import Path

from .agent_tool_contracts import AgentToolContext
from .story_state import StoryStateError


def workspace_root(ctx: AgentToolContext) -> Path:
    """Return the project document root used by workspace tools."""

    root = Path(ctx.workspace_root or ctx.notes_root).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise StoryStateError("project workspace is not available")
    return root


def workspace_path_text(raw_path: str) -> str:
    """Return the canonical path text shared by missing/withheld responses."""

    return str(raw_path or ".").strip() or "."


def workspace_path(
    ctx: AgentToolContext,
    raw_path: str,
    *,
    must_exist: bool = False,
    directory: bool | None = None,
) -> tuple[Path, str]:
    """Resolve a path while rejecting workspace escape and dotfiles."""

    root = workspace_root(ctx)
    text = workspace_path_text(raw_path)
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=False)
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise StoryStateError("workspace path must stay inside the project workspace") from exc
    if any(part.startswith(".") for part in relative.parts):
        raise StoryStateError("hidden workspace paths are not available to the Agent")
    if must_exist and not resolved.exists():
        raise StoryStateError(f"workspace path not found: {text}")
    if directory is True and not resolved.is_dir():
        raise StoryStateError(f"workspace path is not a directory: {text}")
    if directory is False and not resolved.is_file():
        raise StoryStateError(f"workspace path is not a file: {text}")
    display = relative.as_posix() if relative.parts else "."
    return resolved, display
