# PyInstaller onedir specification.  The release job supplies the matching
# target Python runtime for each OS/architecture.
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.building.build_main import Analysis, PYZ, EXE, COLLECT

hiddenimports = collect_submodules("storyos_v1")

a = Analysis(
    ["packaging/engine_entry.py"],
    pathex=["."],
    hiddenimports=hiddenimports,
    datas=[],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name="storyos-engine", console=True)
coll = COLLECT(exe, a.binaries, a.datas, name="storyos-engine")
