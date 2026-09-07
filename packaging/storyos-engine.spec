# PyInstaller onedir specification.  The release job supplies the matching
# target Python runtime for each OS/architecture.
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.building.build_main import Analysis, PYZ, EXE, COLLECT

project_root = Path(SPECPATH).resolve().parent
hiddenimports = collect_submodules("storyos")

a = Analysis(
    [str(project_root / "packaging" / "engine_entry.py")],
    pathex=[str(project_root)],
    hiddenimports=hiddenimports,
    datas=[],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="storyos-engine",
    console=True,
)
coll = COLLECT(exe, a.binaries, a.datas, name="storyos-engine")
