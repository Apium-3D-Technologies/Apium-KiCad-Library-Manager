# PyInstaller configuration: a single native executable, with resources embedded.
from pathlib import Path
import platform
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, copy_metadata
root = Path(SPECPATH).parent
systems = {"Windows": "win", "Darwin": "mac", "Linux": "linux"}
architectures = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
name = "Apium_KiCad_Library_Manager_" + systems[platform.system()] + "_" + architectures[platform.machine().lower()]
a = Analysis(
    [str(root / "src" / "main.py")],
    pathex=[str(root / "build" / "package")],
    datas=[(str(root / "resource"), "resource")] +
          [item for package in ("keyring", "openai", "ezdxf", "numpy", "contourpy", "shapely", "Pillow")
           for item in copy_metadata(package)] + collect_data_files("ezdxf", includes=["fonts/**"]),
    hiddenimports=["PyQt5.QtSvg", "openai"] + collect_submodules("keyring.backends"),
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    name=name, console=False,
    icon=str(root / "resource" / "icons" / "icon.ico") if platform.system() == "Windows" else None,
)
