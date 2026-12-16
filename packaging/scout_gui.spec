# PyInstaller spec for Facebook Community Scout desktop app.
# Build from repo root: pyinstaller packaging/scout_gui.spec

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).resolve().parent

datas = collect_data_files("nicegui", include_py_files=True)
datas.append((str(root / "config"), "config"))

hiddenimports = collect_submodules("nicegui") + [
    "community_scout",
    "community_scout.interfaces.gui",
    "httpx",
    "pydantic",
    "yaml",
]

a = Analysis(
    [str(root / "packaging" / "scout_gui_entry.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="scout-gui",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=sys.platform.startswith("linux"),
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)