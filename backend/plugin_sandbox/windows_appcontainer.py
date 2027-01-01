"""Disposable Windows worker files. Never grant a plugin access to the host's
interpreter, installed app directory, package source, or original manuscript tree.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from functools import lru_cache
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import uuid
import zipfile

from ..path_safety import is_link_or_junction
from ..vault_paths import collect_folder_files
from . import windows_native as native

# The worker can serve FastAPI routes. Do not expose unrelated site-packages,
# .pth startup files, personal Python paths or application configuration.
_ROUTE_MODULES = (
    "fastapi", "starlette", "anyio", "idna", "sniffio", "pydantic", "pydantic_core",
    "typing_extensions", "annotated_types", "typing_inspection", "annotated_doc",
    "multipart", "python_multipart", "opentelemetry",
)


def _workspace(stack: ExitStack, storage: Path | None = None):
    if storage is None:
        profile = stack.enter_context(native.profile())
    else:
        key = hashlib.sha256(os.path.normcase(str(storage.resolve())).encode("utf-8")).hexdigest()[:40]
        profile = stack.enter_context(native.profile(key))
        if not storage.exists():
            native.make_directory(storage, profile, writable=True)
    nonce = profile.key if storage is None else uuid.uuid4().hex
    root = Path(tempfile.gettempdir()).resolve() / ("yx-plugin-" + nonce)
    native.make_directory(root, profile)
    stack.callback(shutil.rmtree, root)
    lease = stack.enter_context((root / ".lease").open("x+b"))
    native.lock_lease(lease)
    lease.write(profile.key.encode("ascii"))
    lease.flush()
    native.make_directory(root / "private", profile, writable=True)
    return profile, root


def _reclaim_interrupted_workers():
    """A killed host drops the exclusive file lock, even if it never ran finally."""
    temp = Path(tempfile.gettempdir()).resolve()
    for root in temp.glob("yx-plugin-*"):
        match = re.fullmatch("yx-plugin-([a-f0-9]{32})", root.name)
        if not match:
            continue
        try:
            marker = root / ".lease"
            if (is_link_or_junction(root) or root.resolve() != root or is_link_or_junction(marker)
                    or not marker.is_file() or marker.stat().st_nlink != 1):
                continue
            with marker.open("r+b") as lease:
                native.lock_lease(lease)
                raw = lease.read(41)
                if not re.fullmatch(rb"[a-f0-9]{32}(?:[a-f0-9]{8})?", raw):
                    continue
                key = raw.decode("ascii")
                if len(key) == 32 and key != match[1]:
                    continue
                if not native.workspace_matches(root, key):
                    continue
            shutil.rmtree(root)
            native.remove_disposable_profile(key)
        except OSError:
            # Active in another instance or still being released by Windows.
            continue


def probe():
    _reclaim_interrupted_workers()
    with ExitStack() as stack:
        _workspace(stack)


def _copy_tree(source: Path, dest: Path, *, modules: bool = False, package: bool = False) -> None:
    if is_link_or_junction(source):
        raise PermissionError("不允许使用链接作为插件目录")
    dest.mkdir()
    for path in source.iterdir():
        # Older signed packages include bytecode. Verify every signed byte first,
        # then discard caches from the disposable worker copy before execution.
        if not package and (path.name in {"__pycache__", "pip"} or path.suffix in {".pth", ".pyc"}):
            continue
        if is_link_or_junction(path):
            raise PermissionError("插件目录中不允许链接")
        if path.is_dir():
            _copy_tree(path, dest / path.name, modules=modules, package=package)
        elif not modules or path.suffix in {".py", ".pyd", ".dll"}:
            if not path.is_file() or path.stat().st_nlink > 1:
                raise PermissionError("插件文件必须是独立的普通文件")
            shutil.copyfile(path, dest / path.name)


@lru_cache(maxsize=1)
def _stdlib(base: Path) -> bytes:
    """One read-only in-memory copy of Python's sources, not a copy of the venv."""
    buf = io.BytesIO()
    lib = base / "Lib"
    with zipfile.ZipFile(buf, "w") as archive:
        for path in lib.iterdir():
            if path.name in {"site-packages", "test", "idlelib", "ensurepip", "__pycache__"}:
                continue
            if is_link_or_junction(path):
                continue
            if path.is_file() and path.stem in sys.stdlib_module_names and path.suffix == ".py":
                archive.write(path, path.name)
            elif path.is_dir() and path.name in sys.stdlib_module_names:
                for file in path.rglob("*.py"):
                    if not is_link_or_junction(file):
                        archive.write(file, file.relative_to(lib).as_posix())
    return buf.getvalue()


def _interpreter(root: Path, worker: Path) -> list[str]:
    base = Path(sys.base_prefix).resolve()
    python = root / "python.exe"
    shutil.copyfile(base / "python.exe", python)
    for pattern in ("python*.dll", "vcruntime*.dll"):
        for file in base.glob(pattern):
            shutil.copyfile(file, root / file.name)
    _copy_tree(base / "DLLs", root / "DLLs", modules=True)
    (root / "stdlib.zip").write_bytes(_stdlib(base))
    site = root / "lib"
    site.mkdir()
    for name in _ROUTE_MODULES:
        spec = importlib.util.find_spec(name)
        if spec and not spec.origin and spec.submodule_search_locations:
            _copy_tree(Path(next(iter(spec.submodule_search_locations))), site / name, modules=True)
        elif spec and spec.origin:
            file = Path(spec.origin)
            if file.name == "__init__.py":
                _copy_tree(file.parent, site / name, modules=True)
            else:
                shutil.copyfile(file, site / file.name)
    (root / "python._pth").write_text("stdlib.zip\nDLLs\nlib\n", encoding="utf-8")
    shutil.copyfile(worker, root / "worker.py")
    return [str(python), "-I", "-B", "-X", "utf8", "-u", str(root / "worker.py")]


def _sidecar(root: Path) -> list[str]:
    # PyInstaller onedir embeds its Python modules in the sidecar itself.
    source = Path(sys.executable)
    exe = root / source.name
    shutil.copyfile(source, exe)
    internal = Path(sys._MEIPASS)
    dest = root / "_internal"
    dest.mkdir()
    for file in internal.rglob("*"):
        if file.name == "base_library.zip" or file.suffix.lower() in {".dll", ".pyd"}:
            target = dest / file.relative_to(internal)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
    return [str(exe), "--plugin-worker"]


class NotesSnapshot:
    """A host-owned read-only view. Only current project Markdown is copied."""

    def __init__(self, source: Path, target: Path, plugins_root: Path | None):
        self.source = source
        self.plugins_root = plugins_root
        self.target = target
        self.files: dict[str, tuple[int, int, int]] = {}
        target.mkdir()
        self.refresh()

    def refresh(self):
        if is_link_or_junction(self.source):
            raise PermissionError("不能将链接目录作为插件的作品目录")
        paths, _ = collect_folder_files(str(self.source), self.source)
        current = {}
        changed = []
        for file, name in paths:
            if self.plugins_root and file.is_relative_to(self.plugins_root):
                continue
            if file.suffix.lower() != ".md":
                continue
            stat = file.stat()
            if stat.st_nlink != 1:
                continue
            stamp = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            current[name] = stamp
            if self.files.get(name) != stamp:
                changed.append((file, name))

        # On Windows, copying DRAFT.md before removing Draft.md would remove
        # the new file as well. Retire obsolete paths first, including empty
        # folders whose name changed case or now belongs to a document.
        folders = set()
        for name in self.files.keys() - current.keys():
            old = self.target / name
            old.unlink(missing_ok=True)
            for folder in old.parents:
                if folder == self.target:
                    break
                folders.add(folder)
        for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
        for file, name in changed:
            target = self.target / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        self.files = current


def start(
    stack: ExitStack, *, frozen: bool, worker_path: Path, package_dir: Path,
    permissions: tuple[str, ...], site_packages: tuple[Path, ...], notes_read_dir: Path | None,
    storage_dir: Path, project_id: str | None, publisher: str, plugins_root: Path | None,
    verify_worker_copy: Callable[[Path], None] | None,
):
    persistent = None
    if "storage" in permissions:
        scope = hashlib.sha256(f"{project_id or 'default'}\0{publisher}".encode("utf-8")).hexdigest()[:32]
        persistent = storage_dir / scope
        if any(is_link_or_junction(path) for path in (storage_dir.parent, storage_dir, persistent)):
            raise PermissionError("插件存储目录不允许链接")
        storage_dir.mkdir(parents=True, exist_ok=True)
    container, root = _workspace(stack, persistent)
    package = root / "package"
    home = persistent or root / "private"
    temp = root / "private" / "tmp"
    temp.mkdir()
    _copy_tree(package_dir, package, package=True)
    if verify_worker_copy:
        verify_worker_copy(package)
    for bytecode in package.rglob("*.pyc"):
        bytecode.unlink()
    argv = _sidecar(root) if frozen else _interpreter(root, worker_path)
    argv += ["--package", str(package), "--storage", str(home)]
    for index, source in enumerate(site_packages):
        target = root / f"site{index}"
        _copy_tree(source, target)
        argv += ["--site", str(target)]
    system = os.environ["SystemRoot"]
    env = {
        "SystemRoot": system, "WINDIR": system, "PATH": str(Path(system) / "System32"),
        "HOME": str(home), "APPDATA": str(home), "LOCALAPPDATA": str(home), "USERPROFILE": str(home),
        "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp), "PYTHONIOENCODING": "utf-8",
    }
    snapshot = None
    if notes_read_dir is not None and "notes:read" in permissions:
        snapshot = NotesSnapshot(notes_read_dir, root / "notes", plugins_root)
    process = native.spawn(stack, container, argv, env, network="network" in permissions)
    return process, package, home, snapshot
