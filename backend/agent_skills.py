"""Project-scoped runtime for the vendor-neutral Agent Skills format.

The runtime deliberately treats a Skill as procedural knowledge, not as a new
authority boundary.  Skills can describe how to use StoryIDE tools, but only
the existing Tool Registry can perform an operation or grant approval.
"""

from __future__ import annotations

import hashlib
import os
import platform as platform_module
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from difflib import unified_diff
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .agent_limits import bounded_value
from .story_state import StoryStateError


class SkillError(StoryStateError):
    """A Skill is missing, malformed, unsafe, or outside the project boundary."""


class _SkillSkipped(Exception):
    """Internal control flow for catalog entries hidden by runtime conditions."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_MAX_NAME_CHARS = 64
_MAX_DESCRIPTION_CHARS = 1_024
_MAX_COMPATIBILITY_CHARS = 500
_MAX_FRONTMATTER_CHARS = 32_000
_MAX_SKILL_CHARS = 200_000
_MAX_RESOURCE_CHARS = 100_000
_MAX_CATALOG_ITEMS = 200
_MAX_SKILL_INDEX_CHARS = 12_000


def _normalize_platform(value: str | None) -> str:
    raw = str(value or platform_module.system()).strip().casefold()
    if raw in {"darwin", "mac", "macos", "osx"}:
        return "macos"
    if raw.startswith("win"):
        return "windows"
    if raw.startswith("linux"):
        return "linux"
    return raw or "unknown"


def _as_string_list(value: Any, *, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        values = value.split()
    elif isinstance(value, (list, tuple, set)):
        values = list(value)
    else:
        raise SkillError(f"skill {field_name} must be a string or list")
    result: list[str] = []
    for item in values:
        text = str(item).strip()
        if text:
            result.append(text)
    return tuple(dict.fromkeys(result))


def _read_text(path: Path, *, max_chars: int) -> str:
    """Read a bounded UTF-8 file without allowing an unbounded allocation."""

    byte_limit = max_chars * 4 + 4
    try:
        with path.open("rb") as handle:
            data = handle.read(byte_limit + 1)
    except OSError as exc:
        raise SkillError(f"skill file could not be read: {path.name}") from exc
    if len(data) > byte_limit:
        raise SkillError(f"skill file exceeds the {max_chars} character limit")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillError("skill file must be valid UTF-8") from exc
    if len(text) > max_chars:
        raise SkillError(f"skill file exceeds the {max_chars} character limit")
    return text


def _parse_frontmatter(content: str, *, directory_name: str) -> tuple[dict[str, Any], str]:
    normalized = content.removeprefix("\ufeff")
    lines = normalized.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SkillError("SKILL.md must start with YAML frontmatter")
    closing_index = next(
        (index for index, line in enumerate(lines[1:], start=1) if line.strip() in {"---", "..."}),
        None,
    )
    if closing_index is None:
        raise SkillError("SKILL.md frontmatter is not closed")
    try:
        loaded = yaml.safe_load("".join(lines[1:closing_index])) or {}
    except yaml.YAMLError as exc:
        raise SkillError("SKILL.md frontmatter is invalid YAML") from exc
    if not isinstance(loaded, Mapping):
        raise SkillError("SKILL.md frontmatter must be a mapping")
    frontmatter = {str(key): value for key, value in loaded.items()}
    name = str(frontmatter.get("name") or "").strip()
    if (
        not name
        or len(name) > _MAX_NAME_CHARS
        or not _SKILL_NAME_RE.fullmatch(name)
        or name != directory_name
        or "--" in name
    ):
        raise SkillError("skill name must be lowercase kebab-case and match its directory")
    description = str(frontmatter.get("description") or "").strip()
    if not description or len(description) > _MAX_DESCRIPTION_CHARS:
        raise SkillError("skill description must be between 1 and 1024 characters")
    compatibility = frontmatter.get("compatibility")
    if compatibility is not None and len(str(compatibility)) > _MAX_COMPATIBILITY_CHARS:
        raise SkillError("skill compatibility exceeds 500 characters")
    metadata = frontmatter.get("metadata")
    if metadata is not None and not isinstance(metadata, Mapping):
        raise SkillError("skill metadata must be a mapping")
    allowed_tools = frontmatter.get("allowed-tools")
    if allowed_tools is not None:
        _as_string_list(allowed_tools, field_name="allowed-tools")
    platforms = frontmatter.get("platforms")
    if platforms is not None:
        _as_string_list(platforms, field_name="platforms")
    return frontmatter, "".join(lines[closing_index + 1 :])


def _read_frontmatter_file(path: Path) -> str:
    """Read only the header needed for catalog discovery, not the Skill body."""

    byte_limit = _MAX_FRONTMATTER_CHARS * 4 + 4
    try:
        with path.open("rb") as handle:
            data = handle.read(byte_limit + 1)
    except OSError as exc:
        raise SkillError(f"skill file could not be read: {path.name}") from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillError("skill file must be valid UTF-8") from exc
    lines = text.removeprefix("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SkillError("SKILL.md must start with YAML frontmatter")
    closing_index = next(
        (index for index, line in enumerate(lines[1:], start=1) if line.strip() in {"---", "..."}),
        None,
    )
    if closing_index is None:
        if len(data) > byte_limit:
            raise SkillError("SKILL.md frontmatter exceeds the metadata limit")
        raise SkillError("SKILL.md frontmatter is not closed")
    return "".join(lines[: closing_index + 1])


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(64 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise SkillError(f"skill file could not be hashed: {path.name}") from exc
    return digest.hexdigest()


def _safe_relative_path(raw_path: str, *, label: str = "skill path") -> Path:
    text = str(raw_path or "").strip()
    candidate = Path(text)
    if not text or candidate.is_absolute() or ".." in candidate.parts or "\x00" in text or "\\" in text:
        raise SkillError(f"{label} must stay inside the skill directory")
    return candidate


@dataclass(frozen=True)
class _SkillRecord:
    name: str
    description: str
    directory: Path
    skill_file: Path
    display_path: str
    source: str
    frontmatter: Mapping[str, Any]
    fingerprint: str
    allowed_tools: tuple[str, ...]
    platforms: tuple[str, ...]
    requires_tools: tuple[str, ...]

    @property
    def metadata(self) -> Mapping[str, Any]:
        value = self.frontmatter.get("metadata")
        return value if isinstance(value, Mapping) else {}

    def descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "path": self.display_path,
            "source": self.source,
            "license": str(self.frontmatter.get("license") or "") or None,
            "compatibility": str(self.frontmatter.get("compatibility") or "") or None,
            "version": str(self.frontmatter.get("version") or self.metadata.get("version") or "") or None,
            "metadata": bounded_value(dict(self.metadata), 2_000),
            "allowed_tools": list(self.allowed_tools),
            "platforms": list(self.platforms),
            "requires_tools": list(self.requires_tools),
            "fingerprint": self.fingerprint,
        }


# 作者放进这个项目的技能住在这些目录里：`SkillRuntime` 的发现路径与文件/检索面的排除路径**共用这一份**
PROJECT_SKILL_ROOT_RELATIVES: tuple[str, ...] = (
    ".storyide/skills",
    ".agents/skills",
    ".claude/skills",
    "skills",
)


def project_skill_roots(workspace_root: str | Path) -> tuple[Path, ...]:
    """把上面那份相对形状翻译成绝对根。

    为什么单独成一个函数：技能文本"不进 POV 模型输入"这条规则（DEC-005）要在清单、正文、
    系统索引、**文件遍历与检索语料**五种入口上成立。目录名各写一遍就是改一处漏一处 ——
    与"范围判定只留一个 owner"是同一条纪律。
    """
    root = Path(workspace_root).expanduser().resolve(strict=False)
    return tuple(root / relative for relative in PROJECT_SKILL_ROOT_RELATIVES)


class SkillRuntime:
    """Discover and load Agent Skills without expanding tool authority."""

    def __init__(
        self,
        workspace_root: Path,
        *,
        available_tools: Iterable[str] | None = None,
        platform: str | None = None,
        skill_roots: Iterable[Path] | None = None,
        builtin_roots: Iterable[Path] | None = None,
        max_skill_chars: int = _MAX_SKILL_CHARS,
        max_resource_chars: int = _MAX_RESOURCE_CHARS,
    ) -> None:
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        if not self.workspace_root.exists() or not self.workspace_root.is_dir():
            raise SkillError("skill workspace is not available")
        self.platform = _normalize_platform(platform)
        self.available_tools = None if available_tools is None else frozenset(str(item) for item in available_tools)
        self.max_skill_chars = max(1_000, int(max_skill_chars))
        self.max_resource_chars = max(1_000, int(max_resource_chars))
        project_roots = list(skill_roots or project_skill_roots(self.workspace_root))
        app_root = Path(__file__).resolve().parent.parent / "skills"
        roots = project_roots + list(builtin_roots or (app_root,))
        self._roots: list[tuple[Path, str]] = []
        seen: set[Path] = set()
        for root in roots:
            resolved = Path(root).expanduser().resolve(strict=False)
            if resolved in seen:
                continue
            seen.add(resolved)
            source = "builtin" if resolved == app_root else "project"
            self._roots.append((resolved, source))

    def _display_path(self, path: Path, *, source: str) -> str:
        try:
            return path.resolve(strict=False).relative_to(self.workspace_root).as_posix()
        except ValueError:
            return f"builtin/{path.name}"

    def _load_record(self, directory: Path, *, source: str) -> _SkillRecord:
        if directory.is_symlink() or not directory.is_dir():
            raise SkillError("skill directory is not a real directory")
        skill_file = directory / "SKILL.md"
        if skill_file.is_symlink() or not skill_file.is_file():
            raise SkillError("skill directory is missing SKILL.md")
        frontmatter_header = _read_frontmatter_file(skill_file)
        frontmatter, _body = _parse_frontmatter(frontmatter_header, directory_name=directory.name)
        metadata = frontmatter.get("metadata") if isinstance(frontmatter.get("metadata"), Mapping) else {}
        hermes_metadata = metadata.get("hermes") if isinstance(metadata, Mapping) else {}
        if not isinstance(hermes_metadata, Mapping):
            hermes_metadata = {}
        platforms = _as_string_list(frontmatter.get("platforms"), field_name="platforms")
        requires_tools = _as_string_list(
            hermes_metadata.get("requires_tools", frontmatter.get("requires_tools")),
            field_name="requires_tools",
        )
        normalized_platforms = tuple(_normalize_platform(item) for item in platforms)
        if normalized_platforms and self.platform not in normalized_platforms:
            raise _SkillSkipped("platform_incompatible")
        if self.available_tools is not None and any(item not in self.available_tools for item in requires_tools):
            raise _SkillSkipped("required_tool_unavailable")
        return _SkillRecord(
            name=str(frontmatter["name"]),
            description=str(frontmatter["description"]).strip(),
            directory=directory.resolve(),
            skill_file=skill_file.resolve(),
            display_path=self._display_path(directory, source=source),
            source=source,
            frontmatter=frontmatter,
            fingerprint=_sha256_file(skill_file),
            allowed_tools=_as_string_list(frontmatter.get("allowed-tools"), field_name="allowed-tools"),
            platforms=normalized_platforms,
            requires_tools=requires_tools,
        )

    def _records(self) -> tuple[list[_SkillRecord], list[dict[str, str]]]:
        records: list[_SkillRecord] = []
        skipped: list[dict[str, str]] = []
        seen_names: set[str] = set()
        for root, source in self._roots:
            if not root.is_dir() or root.is_symlink():
                continue
            try:
                children = sorted(root.iterdir(), key=lambda item: item.name.casefold())
            except OSError:
                continue
            for directory in children:
                if not directory.is_dir() or directory.is_symlink() or directory.name in seen_names:
                    continue
                # Higher-priority roots shadow lower-priority roots even when
                # the higher-priority entry is invalid or platform-ineligible.
                seen_names.add(directory.name)
                try:
                    record = self._load_record(directory, source=source)
                except _SkillSkipped as exc:
                    skipped.append(
                        {
                            "name": directory.name,
                            "path": self._display_path(directory, source=source),
                            "source": source,
                            "reason": exc.reason,
                        }
                    )
                    continue
                except SkillError as exc:
                    skipped.append(
                        {
                            "name": directory.name,
                            "path": self._display_path(directory, source=source),
                            "source": source,
                            "reason": "invalid_skill",
                            "error": str(exc),
                        }
                    )
                    continue
                records.append(record)
                if len(records) >= _MAX_CATALOG_ITEMS:
                    return records, skipped
        return records, skipped

    def list_skills(self) -> dict[str, Any]:
        records, skipped = self._records()
        descriptors = [record.descriptor() for record in records]
        return {
            "skills": descriptors,
            "skipped": skipped,
            "count": len(descriptors),
            "fingerprint": _sha256_text("\n".join(f"{item['name']}:{item['fingerprint']}" for item in descriptors)),
        }

    def _find_record(self, name: str) -> _SkillRecord:
        requested = str(name or "").strip()
        if not _SKILL_NAME_RE.fullmatch(requested or ""):
            raise SkillError("skill name must be lowercase kebab-case")
        records, _skipped = self._records()
        for record in records:
            if record.name == requested:
                return record
        raise SkillError(f"skill not found: {requested}")

    def view_skill(self, name: str, relative_path: str | None = None) -> dict[str, Any]:
        record = self._find_record(name)
        relative = _safe_relative_path(relative_path or "SKILL.md")
        target = (record.directory / relative).resolve(strict=False)
        try:
            target.relative_to(record.directory)
        except ValueError as exc:
            raise SkillError("skill path must stay inside the skill directory") from exc
        if not target.is_file():
            raise SkillError(f"skill file not found: {relative.as_posix()}")
        content = _read_text(
            target,
            max_chars=self.max_skill_chars if relative.as_posix() == "SKILL.md" else self.max_resource_chars,
        )
        result = {
            "name": record.name,
            "description": record.description,
            "path": relative.as_posix(),
            "skill_path": record.display_path,
            "source": record.source,
            "fingerprint": _sha256_text(content),
            "content": content,
            "kind": "skill" if relative.as_posix() == "SKILL.md" else "resource",
        }
        if relative.as_posix() == "SKILL.md":
            result["metadata"] = record.descriptor()
        return result

    def system_prompt_index(self, *, include_project_skills: bool = True) -> str:
        """拼进系统指令的那份索引。`include_project_skills=False` 时把作者放进这个项目的技能整格摘掉。

        DEC-005：项目技能的名字与描述都是作者写的自由文本，没有任何可判挂点 ⇒ 判不动就不进模型输入。
        平台自带的（`source == "builtin"`）不受这一条牵连。
        """
        catalog = self.list_skills()
        skills = [
            item
            for item in catalog["skills"]
            if include_project_skills or str(item.get("source") or "") != "project"
        ]
        if not skills:
            return ""
        lines = [
            "Available Agent Skills (metadata only; use view_skill to load one when relevant):",
        ]
        for item in skills:
            line = f"- {item['name']}: {item['description']}"
            if item.get("requires_tools"):
                line += f" [requires: {', '.join(item['requires_tools'])}]"
            lines.append(line)
        return "\n".join(lines)[:_MAX_SKILL_INDEX_CHARS]

    def _canonical_directory(self, name: str) -> Path:
        if not _SKILL_NAME_RE.fullmatch(str(name or "")):
            raise SkillError("skill name must be lowercase kebab-case")
        skills_root = (self.workspace_root / ".storyide" / "skills").resolve(strict=False)
        directory = (skills_root / name).resolve(strict=False)
        try:
            directory.relative_to(self.workspace_root)
        except ValueError as exc:
            raise SkillError("canonical skill path must stay inside the project workspace") from exc
        return directory

    def _canonical_target(self, name: str, relative_path: str) -> Path:
        directory = self._canonical_directory(name)
        relative = _safe_relative_path(relative_path)
        target = (directory / relative).resolve(strict=False)
        try:
            target.relative_to(directory)
        except ValueError as exc:
            raise SkillError("skill path must stay inside the canonical skill directory") from exc
        return target

    def _visible_content(self, name: str) -> str | None:
        try:
            record = self._find_record(name)
        except SkillError:
            return None
        return _read_text(record.skill_file, max_chars=self.max_skill_chars)

    def _validate_skill_content(self, name: str, content: str) -> None:
        if not isinstance(content, str) or not content.strip():
            raise SkillError("skill content is required")
        if len(content) > self.max_skill_chars:
            raise SkillError("skill content exceeds the configured limit")
        _parse_frontmatter(content, directory_name=name)

    def preview_manage(
        self,
        *,
        action: str,
        name: str,
        content: str = "",
        relative_path: str = "",
        file_content: str = "",
        expected_hash: str | None = None,
    ) -> dict[str, Any]:
        operation = str(action or "").strip().casefold()
        directory = self._canonical_directory(name)
        if operation == "delete":
            if not directory.is_dir() or directory.is_symlink():
                raise SkillError("canonical skill does not exist")
            target_relative = ""
            target = directory
            skill_file = directory / "SKILL.md"
            before = _read_text(skill_file, max_chars=self.max_skill_chars) if skill_file.is_file() else None
        else:
            target_relative = "SKILL.md" if operation in {"create", "update", "edit"} else relative_path
            target = self._canonical_target(name, target_relative or "")
            before = _read_text(target, max_chars=self.max_resource_chars) if target.is_file() else None
        if expected_hash is not None:
            actual_hash = _sha256_text(before) if before is not None else None
            if actual_hash != expected_hash:
                raise SkillError("skill changed since preview (hash mismatch)")
        if operation == "create" and directory.exists():
            raise SkillError("canonical skill already exists")
        if operation in {"create", "update", "edit"}:
            self._validate_skill_content(name, content)
            after = content
        elif operation == "write_file":
            if target_relative == "SKILL.md":
                raise SkillError("use update to replace SKILL.md")
            if not isinstance(file_content, str) or len(file_content) > self.max_resource_chars:
                raise SkillError("skill support file exceeds the configured limit")
            after = file_content
        elif operation == "remove_file":
            after = None
            if not target.is_file():
                raise SkillError("skill support file does not exist")
        elif operation == "delete":
            after = None
        else:
            raise SkillError("unsupported skill management action")
        diff = ""
        if before is not None and after is not None:
            diff = "".join(unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"{target_relative} (before)",
                tofile=f"{target_relative} (after)",
            ))[:12_000]
        elif before is None and after is not None:
            diff = "".join(unified_diff([], after.splitlines(keepends=True), fromfile="/dev/null", tofile=target_relative))[:12_000]
        elif before is not None:
            diff = "".join(unified_diff(before.splitlines(keepends=True), [], fromfile=target_relative, tofile="/dev/null"))[:12_000]
        return {
            "operation": "manage_skill",
            "summary": f"{operation} Skill {name}",
            "target": f".storyide/skills/{name}/{target_relative}".rstrip("/"),
            "skill_name": name,
            "action": operation,
            "risk": "high",
            "before_hash": _sha256_text(before) if before is not None else None,
            "after_hash": _sha256_text(after) if after is not None else None,
            "diff": diff,
            "reversible": True,
        }

    def apply_manage(
        self,
        *,
        action: str,
        name: str,
        content: str = "",
        relative_path: str = "",
        file_content: str = "",
        expected_hash: str | None = None,
    ) -> dict[str, Any]:
        preview = self.preview_manage(
            action=action,
            name=name,
            content=content,
            relative_path=relative_path,
            file_content=file_content,
            expected_hash=expected_hash,
        )
        operation = preview["action"]
        directory = self._canonical_directory(name)
        target_relative = "SKILL.md" if operation in {"create", "update", "edit"} else relative_path
        target = self._canonical_target(name, target_relative) if operation != "delete" else directory
        if operation == "delete":
            if not directory.is_dir():
                raise SkillError("canonical skill does not exist")
            trash_root = self.workspace_root / ".storyide" / "trash" / "skills"
            trash_root.mkdir(parents=True, exist_ok=True)
            trash_directory = trash_root / f"{name}-{uuid.uuid4().hex}"
            try:
                shutil.move(str(directory), str(trash_directory))
            except OSError as exc:
                raise SkillError("skill could not be moved to recoverable trash") from exc
            return {
                **preview,
                "status": "deleted",
                "after_hash": None,
                "trash_path": str(trash_directory),
                "reversible": True,
            }
        if operation == "remove_file":
            if not target.is_file():
                raise SkillError("skill support file does not exist")
            target.unlink()
            return {**preview, "status": "deleted", "after_hash": None}
        next_content = content if operation in {"create", "update", "edit"} else file_content
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".skill-tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                handle.write(next_content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        except OSError as exc:
            raise SkillError("skill file could not be written") from exc
        finally:
            if temporary is not None and temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass
        return {**preview, "status": "applied", "after_hash": _sha256_text(next_content)}
