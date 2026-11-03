"""Build one native desktop executable and retain intermediates in build/."""
import argparse
import platform
from pathlib import Path
import shutil
import subprocess
import sys


def binary_name(system=None, machine=None):
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    systems = {"Windows": "win", "Darwin": "mac", "Linux": "linux"}
    architectures = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
    if system not in systems or machine not in architectures:
        raise ValueError(f"Unsupported build platform: {system}/{machine}")
    return f"Apium_KiCad_Library_Manager_{systems[system]}_{architectures[machine]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name-only", action="store_true", help="Print this host's binary name")
    args = parser.parse_args()
    name = binary_name()
    if args.name_only:
        print(name)
        return
    root = Path(__file__).resolve().parents[1]
    # The source directory maps to the public apium_lib package in setuptools.
    # Stage that package name for PyInstaller without modifying the checkout.
    package = root / "build" / "package" / "apium_lib"
    if package.exists():
        assert root / "build" in package.resolve().parents
        shutil.rmtree(package)
    shutil.copytree(root / "src", package, ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", "tests", "build.py", "build_backend.py", "build.spec"))
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
        "--workpath", str(root / "build" / "pyinstaller"),
        "--distpath", str(root / "dist"), str(root / "src" / "build.spec"),
    ], cwd=root, check=True)


if __name__ == "__main__":
    main()
