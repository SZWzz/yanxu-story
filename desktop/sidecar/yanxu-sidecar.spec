# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build for the Electron sidecar.

Directory distribution, not a single file: the sidecar must expose its read-only
resources (`frontend/dist`, themes, locales, skills) as ordinary files under
`_internal`, which is also what `STORYIDE_RESOURCE_ROOT` points at.

`YANXU_REPO_ROOT` is set by `desktop/scripts/build-sidecar.py`; the spec refuses
to run without a built `frontend/dist` so a package can never ship an empty UI.
"""

import importlib.util
import os
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

REPO_ROOT = Path(os.environ["YANXU_REPO_ROOT"]).resolve()
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

if not (FRONTEND_DIST / "index.html").is_file():
    raise SystemExit(
        "frontend/dist/index.html is missing; run `npm --prefix frontend run build` first"
    )

# Only read-only application resources. A vault, provider credentials, model
# weights, developer state, tests, and host-installed plugins never belong here.
_SKIP_CACHE_DIRS = frozenset({"__pycache__"})
_SKIP_NOISE_NAMES = frozenset({".DS_Store", "Thumbs.db"})
_SKIP_NOISE_SUFFIXES = (".pyc", ".pyo", ".pyd")


def _collect_tree(
    source_root: Path,
    dest_root: str,
    *,
    skip_dirs: frozenset[str] = frozenset(),
    skip_names: frozenset[str] = frozenset(),
    skip_suffixes: tuple[str, ...] = (),
) -> list[tuple[str, str]]:
    """Collect files from `source_root` into `dest_root` while filtering noise."""
    excluded_dirs = _SKIP_CACHE_DIRS | skip_dirs
    excluded_names = _SKIP_NOISE_NAMES | skip_names
    excluded_suffixes = _SKIP_NOISE_SUFFIXES + skip_suffixes
    entries: list[tuple[str, str]] = []
    for root, dirs, files in os.walk(source_root):
        dirs[:] = sorted(d for d in dirs if d not in excluded_dirs)
        rel_dir = Path(root).relative_to(source_root)
        target_dir = dest_root if rel_dir == Path(".") else f"{dest_root}/{rel_dir.as_posix()}"
        for filename in sorted(files):
            if filename in excluded_names or filename.endswith(excluded_suffixes):
                continue
            entries.append((str(Path(root) / filename), target_dir))
    return entries


def _collect_top_level_licenses(source_root: Path, dest_root: str) -> list[tuple[str, str]]:
    """Ship only top-level notice files, matching `/api/licenses` and README.md."""
    excluded = frozenset({"README.md"}) | _SKIP_NOISE_NAMES
    return [
        (str(path), dest_root)
        for path in sorted(source_root.iterdir(), key=lambda item: item.name)
        if path.is_file() and not path.name.startswith(".") and path.name not in excluded
    ]


def _clean_metadata(dist_name: str) -> list[tuple[str, str]]:
    """Keep distribution metadata for version checks while dropping build-machine paths."""
    return [
        (src, dest)
        for src, dest in copy_metadata(dist_name)
        if Path(src).name != "direct_url.json"
    ]


datas = [
    *_collect_tree(
        FRONTEND_DIST,
        "frontend/dist",
        skip_names=frozenset({".src-digest.json"}),
    ),
    (str(REPO_ROOT / "themes"), "themes"),
    (str(REPO_ROOT / "locales"), "locales"),
    *_collect_tree(
        REPO_ROOT / "skills",
        "skills",
        skip_dirs=frozenset({"tests"}),
        skip_names=frozenset({"historical-signin-report.json"}),
    ),
    (str(REPO_ROOT / "config.yaml"), "."),
    (str(REPO_ROOT / "VERSION"), "."),
    # 项目许可与第三方组件许可全文必须随安装包分发；`/api/licenses` 从
    # `resource_root()/docs/licenses` 读，冻结包里就是 `_internal/docs/licenses`。
    # 只收顶层 notices，排除维护者索引 README.md 与 historical/ 历史条目。
    (str(REPO_ROOT / "LICENSE"), "."),
    *_collect_top_level_licenses(REPO_ROOT / "docs" / "licenses", "docs/licenses"),
]
datas += collect_data_files("yanxu_harness")
# HUP-17：宿主启动时用 importlib.metadata 核对已验收的 harness 版本。冻结包默认不带
# dist-info，冻结后每次 CoreHarness 构造都会报“没有安装”；把元数据一起打进去，版本门在
# 打包产物里仍然有效（不是把门关掉），但剔除含构建机绝对路径的 direct_url.json。
datas += _clean_metadata("yanxu-harness")

# 可选原生向量加速（sqlite-vec）：backend/story_rag_native.py 通过 importlib 懒加载，
# PyInstaller 静态分析扫不到它；打包解释器已安装时显式收集动态库、元数据与隐藏模块，
# 让桌面发行版默认开箱启用 sqlite-vec，同时不破坏未装 extra 的本地轻量构建。
binaries = []
_native_rag_hiddenimports = []
if importlib.util.find_spec("sqlite_vec") is not None:
    binaries += collect_dynamic_libs("sqlite_vec")
    datas += _clean_metadata("sqlite-vec")
    _native_rag_hiddenimports.append("sqlite_vec")

hiddenimports = (
    collect_submodules("backend")
    + collect_submodules("yanxu_harness")
    + collect_submodules("uvicorn")
    + _native_rag_hiddenimports
    + [
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
    ]
)

a = Analysis(
    [str(REPO_ROOT / "desktop" / "sidecar" / "main.py")],
    pathex=[str(REPO_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "mcp_server", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="yanxu-sidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="sidecar",
)
