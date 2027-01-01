"""Prepare offline dependencies away from the live package and the author's data."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
import shutil
import tempfile
import uuid

from .path_safety import has_link_below
from .plugin_environment import ensure_plugin_environment
from .plugin_packages import VerifiedPackage, extract_verified
from .plugin_tool_errors import PluginToolError


def _check_paths(root: Path, plugin_id: str) -> None:
    package = root / "packages" / plugin_id
    data = root / "data" / plugin_id
    for path in (package, data, data / "venv", data / "site-packages"):
        if has_link_below(root, path) or (path.exists() and not path.is_dir()):
            raise PluginToolError("invalid_install", "插件目录包含链接或无效路径，无法安装。")


@contextmanager
def prepare_install(root: Path, verified: VerifiedPackage):
    """Never start pip from an older version's environment, even on retries."""
    _check_paths(root, verified.manifest.id)
    with tempfile.TemporaryDirectory(prefix=".install-", dir=root / "packages") as tmp:
        stage = Path(tmp)
        extract_verified(verified, stage / "package")
        if not verified.manifest.is_declarative:
            ensure_plugin_environment(stage / "package", stage / "dependencies")
        yield stage


@contextmanager
def _swap(new: Path, current: Path):
    # Keep backups outside the temporary tree until the old version is either
    # restored or no longer needed. A failed rollback must never delete them.
    backup = None
    if current.exists():
        backup = current.with_name(f".{current.name}.previous-{uuid.uuid4().hex}")
        current.replace(backup)
    moved = False
    try:
        if new.exists():
            current.parent.mkdir(parents=True, exist_ok=True)
            new.replace(current)
            moved = True
        yield
    except BaseException:
        if moved:
            current.replace(new)
        if backup is not None:
            backup.replace(current)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


@contextmanager
def switch_install(root: Path, plugin_id: str, stage: Path):
    """Commit the package and either form of dependency tree as one upgrade."""
    _check_paths(root, plugin_id)
    with ExitStack() as stack:
        stack.enter_context(_swap(stage / "package", root / "packages" / plugin_id))
        for name in ("venv", "site-packages"):
            stack.enter_context(_swap(stage / "dependencies" / name, root / "data" / plugin_id / name))
        yield
