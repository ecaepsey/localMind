# PyInstaller build of LocalMind.exe (a folder, not a single self-extracting file: faster to
# start and less often flagged by antivirus). Build with packaging/windows/build.ps1.
# -*- mode: python -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 - provided by PyInstaller
BACKEND = ROOT / "backend" / "src"
STATIC = BACKEND / "localmind" / "static"
if not (STATIC / "index.html").is_file():
    raise SystemExit("Build the frontend first (npm run build in frontend/)")

datas = [(str(STATIC), "localmind/static")]
binaries = []
hiddenimports = collect_submodules("localmind") + collect_submodules("uvicorn")
# Native libraries loaded from their package folder: the sqlite-vec extension and PDFium.
for package in ("sqlite_vec", "pypdfium2", "pypdfium2_raw"):
    package_datas, package_binaries, package_imports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_imports

analysis = Analysis(  # noqa: F821
    [str(Path(SPECPATH) / "entry.py")],  # noqa: F821
    pathex=[str(BACKEND)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "mypy", "ruff"],
)
pyz = PYZ(analysis.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="LocalMind",
    console=False,  # no console window; logs go to %LOCALAPPDATA%\LocalMind\logs
    disable_windowed_traceback=False,
    upx=False,
)
COLLECT(  # noqa: F821
    exe,
    analysis.binaries,
    analysis.datas,
    name="LocalMind",
    upx=False,
)
