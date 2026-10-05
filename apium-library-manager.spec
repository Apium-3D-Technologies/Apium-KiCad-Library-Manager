# PyInstaller bundle; library data and user settings are intentionally external.
from pathlib import Path
root = Path(SPECPATH)
a = Analysis(
    [str(root / "scripts" / "main.py")],
    pathex=[str(root / "scripts")],
    datas=[(str(root / "resource"), "resource")],
    hiddenimports=["PyQt5.QtSvg"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="ApiumLibraryManager", console=False,
    icon=str(root / "resource" / "icons" / "icon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="ApiumLibraryManager")
