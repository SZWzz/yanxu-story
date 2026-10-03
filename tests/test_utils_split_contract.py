"""D1/D2/D4 guards for the ``backend/utils.py`` split.

Plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md
Inventory: docs/implementation/backend-monolith-inventory.md (DEV-20261002-012)

The split must be behaviour-free: callers keep importing ``backend.utils``, and
every name they could reach there must still be there and must be the *same
object* the new owner module exposes (D2 identity, not a wrapper).

D1: ``FROZEN_SURFACE`` is every top-level binding the pre-split module had,
    captured from sha256(LF-normalized) startswith ``a5358affd2a4``.
D4: no new owner module may import the facade back (that would recreate the
    ``note_index <-> utils`` cycle the split is removing).
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

FROZEN_SURFACE = frozenset(
    {
        "ALL_MEDIA_EXTENSIONS",
        "Any",
        "Callable",
        "Dict",
        "EMBEDDED_MARKER_RE",
        "List",
        "MEDIA_EXTENSIONS",
        "NoteRecord",
        "Optional",
        "PaginationResult",
        "Path",
        "T",
        "ThreadPoolExecutor",
        "Tuple",
        "TypeVar",
        "_SCAN_WALK_CACHE",
        "_SCAN_WALK_CACHE_LOCK",
        "_SCAN_WALK_CACHE_TTL_SECONDS",
        "_STRFTIME_PLACEHOLDER_RE",
        "_drop_path_caches",
        "_drop_prefix_caches",
        "_extract_backlink_references",
        "_links_cache",
        "_scan_cache_get",
        "_scan_cache_invalidate",
        "_scan_cache_set",
        "_tag_cache",
        "apply_template_placeholders",
        "collect_folder_files",
        "create_folder",
        "create_note_metadata",
        "dataclass",
        "datetime",
        "delete_folder",
        "delete_note",
        "ensure_directories",
        "ensure_index_built",
        "extract_links_from_content",
        "get_all_tags",
        "get_attachment_dir",
        "get_backlinks",
        "get_media_type",
        "get_note_content",
        "get_notes_by_tag",
        "get_tags_and_links_cached",
        "get_template_content",
        "get_templates",
        "json",
        "logger",
        "logging",
        "move_folder",
        "move_note",
        "note_index",
        "os",
        "paginate",
        "parse_tags",
        "re",
        "rename_folder",
        "resolve_vault_folder",
        "sanitize_filename",
        "save_note",
        "save_uploaded_image",
        "scan_notes_fast_walk",
        "search_notes",
        "shutil",
        "threading",
        "time",
        "timezone",
        "traceback",
        "urllib",
        "validate_path_security",
    }
)

OWNER_MODULES = (
    "backend.pagination",
    "backend.vault_paths",
    "backend.vault_scan",
    "backend.vault_notes",
    "backend.vault_folders",
    "backend.note_templates",
)

# name -> owner module that must expose the identical object.
OWNERS: dict[str, str] = {}


def _register(module: str, names: str) -> None:
    for name in names.split():
        OWNERS[name] = module


_register("backend.pagination", "T PaginationResult paginate")
_register(
    "backend.vault_paths",
    "MEDIA_EXTENSIONS ALL_MEDIA_EXTENSIONS get_media_type validate_path_security "
    "resolve_vault_folder collect_folder_files ensure_directories sanitize_filename get_attachment_dir",
)
_register(
    "backend.vault_scan",
    "_tag_cache _links_cache _SCAN_WALK_CACHE _SCAN_WALK_CACHE_LOCK _SCAN_WALK_CACHE_TTL_SECONDS "
    "_scan_cache_get _scan_cache_set _scan_cache_invalidate _drop_path_caches _drop_prefix_caches "
    "get_tags_and_links_cached parse_tags get_all_tags get_notes_by_tag scan_notes_fast_walk ensure_index_built",
)
_register(
    "backend.vault_notes",
    "EMBEDDED_MARKER_RE get_note_content save_note delete_note move_note create_note_metadata "
    "search_notes get_backlinks _extract_backlink_references",
)
_register("backend.vault_folders", "create_folder move_folder rename_folder delete_folder")
_register(
    "backend.note_templates",
    "_STRFTIME_PLACEHOLDER_RE get_templates get_template_content apply_template_placeholders",
)


def _module_import_names(path: Path) -> set[str]:
    """Absolute dotted names this file imports (``.utils`` -> ``backend.utils``)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    parts = list(path.relative_to(REPO_ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    package = ".".join(parts)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")[: len(package.split(".")) - node.level + 1]
                if node.module:
                    base = base + node.module.split(".")
                dotted = ".".join(base)
            else:
                dotted = node.module or ""
            found.add(dotted)
            for alias in node.names:
                found.add(f"{dotted}.{alias.name}" if dotted else alias.name)
    return found


@pytest.mark.parametrize("module_name", OWNER_MODULES)
def test_owner_module_is_importable(module_name: str) -> None:
    module = importlib.import_module(module_name)
    expected = [name for name, owner in OWNERS.items() if owner == module_name]
    missing = sorted(name for name in expected if not hasattr(module, name))
    assert missing == [], f"{module_name} 缺少符号：{missing}"


def test_facade_still_exposes_every_pre_split_binding() -> None:
    facade = importlib.import_module("backend.utils")
    missing = sorted(name for name in FROZEN_SURFACE if not hasattr(facade, name))
    assert missing == [], f"backend.utils 丢了搬移前存在的名字：{missing}"


@pytest.mark.parametrize("name", sorted(OWNERS))
def test_facade_name_is_the_owner_object(name: str) -> None:
    facade = importlib.import_module("backend.utils")
    owner = importlib.import_module(OWNERS[name])
    assert getattr(facade, name) is getattr(owner, name), (
        f"backend.utils.{name} 必须是 {OWNERS[name]}.{name} 的同一个对象（不许包装或复制）"
    )


@pytest.mark.parametrize("module_name", OWNER_MODULES)
def test_owner_modules_do_not_import_the_facade_back(module_name: str) -> None:
    path = REPO_ROOT / (module_name.replace(".", "/") + ".py")
    assert path.exists(), f"{module_name} 还没有落地：{path}"
    imports = _module_import_names(path)
    offenders = sorted(
        imported for imported in imports
        if imported in {"backend.utils", "utils"} or imported.startswith("backend.utils.")
    )
    assert offenders == [], f"{module_name} 回指 facade，会复活环：{offenders}"


def test_note_index_reads_tags_from_the_scan_owner() -> None:
    source = (REPO_ROOT / "backend" / "note_index.py").read_text(encoding="utf-8")
    assert "from .utils import parse_tags" not in source, (
        "note_index 的 parse_tags 反向 lazy import 应改指 backend.vault_scan"
    )
    assert "from .vault_scan import parse_tags" in source
