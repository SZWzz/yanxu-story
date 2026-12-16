# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir build for the Electron sidecar.

Directory distribution, not a single file: the sidecar must expose its read-only
resources (`frontend/dist`, themes, locales, skills) as ordinary files under
`_internal`, which is also what `STORYIDE_RESOURCE_ROOT` points at.

`YANXU_REPO_ROOT` is set by `desktop/scripts/build-sidecar.py`; the spec refuses
to run without a built `frontend/dist` so a package can never ship an empty UI.
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

REPO_ROOT = Path(os.environ["YANXU_REPO_ROOT"]).resolve()
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"

if not (FRONTEND_DIST / "index.html").is_file():
    raise SystemExit(
        "frontend/dist/index.html is missing; run `npm --prefix frontend run build` first"
    )

# Only read-only application resources. A vault, provider credentials, model
# weights and the developer's config never belong here.
datas = [
    (str(FRONTEND_DIST), "frontend/dist"),
    (str(REPO_ROOT / "themes"), "themes"),
    (str(REPO_ROOT / "locales"), "locales"),
    (str(REPO_ROOT / "plugins"), "plugins"),
    (str(REPO_ROOT / "skills"), "skills"),
    (str(REPO_ROOT / "config.yaml"), "."),
    (str(REPO_ROOT / "VERSION"), "."),
    # 项目许可与第三方组件许可全文必须随安装包分发；`/api/licenses` 从
    # `resource_root()/docs/licenses` 读，冻结包里就是 `_internal/docs/licenses`。
    (str(REPO_ROOT / "LICENSE"), "."),
    (str(REPO_ROOT / "docs" / "licenses"), "docs/licenses"),
]
datas += collect_data_files("yanxu_harness")
# HUP-17：宿主启动时用 importlib.metadata 核对已验收的 harness 版本。冻结包默认不带
# dist-info，冻结后每次 CoreHarness 构造都会报“没有安装”；把元数据一起打进去，版本门在
# 打包产物里仍然有效（不是把门关掉）。
datas += copy_metadata("yanxu-harness")

hiddenimports = (
    collect_submodules("backend")
    + collect_submodules("yanxu_harness")
    + collect_submodules("uvicorn")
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
    binaries=[],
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
