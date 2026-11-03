"""Check native binaries, package downloads, and publish a complete tag release."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import zipfile

if __package__:
    from .build import binary_name
else:
    from build import binary_name

TARGETS = ("win_amd64", "mac_amd64", "mac_arm64", "linux_amd64", "linux_arm64")
PREFIX = "Apium_KiCad_Library_Manager_"
ROOT = Path(__file__).resolve().parents[1]


def archive_name(target):
    if target not in TARGETS:
        raise ValueError(f"Unsupported release target: {target}")
    return PREFIX + target + (".zip" if target.startswith("win_") else ".tar.gz")


def sha256(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(data)
    return result.hexdigest()


def executable_target(path):
    """Inspect PE, ELF or thin Mach-O headers instead of trusting a filename."""
    with path.open("rb") as stream:
        head = stream.read(64)
        if head[:2] == b"MZ" and len(head) == 64:
            stream.seek(struct.unpack_from("<I", head, 60)[0])
            pe = stream.read(6)
            if pe[:4] == b"PE\0\0" and pe[4:] == b"\x64\x86":
                return "win_amd64"
        if len(head) >= 20 and head[:6] == b"\x7fELF\x02\x01":
            return {62: "linux_amd64", 183: "linux_arm64"}.get(struct.unpack_from("<H", head, 18)[0])
        if len(head) >= 8 and head[:4] == b"\xcf\xfa\xed\xfe":
            return {0x01000007: "mac_amd64", 0x0100000C: "mac_arm64"}.get(struct.unpack_from("<I", head, 4)[0])
    return None


def package(root, target, environment=None, smoke=True):
    environment = dict(os.environ if environment is None else environment)
    if binary_name() != PREFIX + target:
        raise ValueError(f"Interpreter is not native to requested target {target}")
    archive_name(target)
    binary = root / "dist" / (PREFIX + target + (".exe" if target.startswith("win_") else ""))
    if executable_target(binary) != target:
        raise ValueError(f"Executable architecture does not match {target}")
    if smoke:
        environment["QT_QPA_PLATFORM"] = "offscreen"
        with tempfile.TemporaryDirectory(prefix="apium_release_smoke_") as folder:
            settings = Path(folder) / "settings.json"
            settings.write_text('{"libraries": []}', encoding="utf-8")
            environment["APIUM_MANAGER_CONFIG"] = str(settings)
            environment["APIUM_MANAGER_STATE_ROOT"] = str(Path(folder) / "state")
            subprocess.run([str(binary.resolve()), "--smoke-test"], env=environment, timeout=90, check=True)
    metadata = json.dumps({"target": target, "tag": environment.get("GITHUB_REF_NAME", "local"),
                           "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
                           "python": platform.python_version()}, sort_keys=True, indent=2).encode() + b"\n"
    members = [(binary.name, binary.read_bytes(), 0o755), ("LICENSE", (root / "LICENSE").read_bytes(), 0o644),
               ("BUILD.json", metadata, 0o644)]
    directory = root / "release"
    directory.mkdir(exist_ok=True)
    destination = directory / archive_name(target)
    if target.startswith("win_"):
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data, mode in members:
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = (0o100000 | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
    else:
        with destination.open("wb") as stream, gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for name, data, mode in members:
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(data), mode
                    archive.addfile(info, io.BytesIO(data))
    destination.with_name(destination.name + ".sha256").write_text(
        f"{sha256(destination)}  {destination.name}\n", encoding="ascii")
    return destination


def manifest(directory):
    names = sorted(archive_name(target) for target in TARGETS)
    expected = set(names) | {name + ".sha256" for name in names}
    actual = {path.name for path in directory.iterdir()}
    if actual - {"SHA256SUMS"} != expected:
        raise ValueError(f"Incomplete or unexpected release assets: {actual ^ expected}")
    lines = []
    for name in names:
        path = directory / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Invalid release archive: {name}")
        line = f"{sha256(path)}  {name}\n"
        if path.with_name(name + ".sha256").read_text(encoding="ascii") != line:
            raise ValueError(f"Release archive checksum mismatch: {name}")
        lines.append(line)
    checksum = directory / "SHA256SUMS"
    checksum.write_text("".join(lines), encoding="ascii", newline="\n")
    return [directory / name for name in names] + [checksum]


def publish(directory, environment=None):
    environment = dict(os.environ if environment is None else environment)
    ref = environment.get("GITHUB_REF", "")
    if not ref.startswith("refs/tags/"):
        raise ValueError("Releases can only be published from a tag")
    tag, repository = ref[len("refs/tags/"):], environment["GITHUB_REPOSITORY"]
    files = manifest(directory)
    def gh(*arguments, check=True):
        try:
            return subprocess.run(["gh", "release", *arguments, "--repo", repository], env=environment,
                                  capture_output=True, text=True, check=check, timeout=120)
        except subprocess.CalledProcessError as error:
            print(error.stderr or error.stdout or str(error), file=sys.stderr)
            raise
    existing = gh("view", tag, "--json", "isDraft", check=False)
    if existing.returncode == 0:
        if not json.loads(existing.stdout)["isDraft"]:
            print(f"Release {tag} is already published; keep its assets unchanged.")
            return
    else:
        gh("create", tag, "--verify-tag", "--draft", "--generate-notes", "--title", tag)
    # Upload into the draft first. Any interrupted upload leaves it unpublished.
    gh("upload", tag, *(str(path.resolve()) for path in files), "--clobber")
    prerelease = bool(re.match(r"^v?\d+\.\d+\.\d+-", tag))
    options = ["--draft=false", f"--prerelease={str(prerelease).lower()}"]
    if prerelease:
        options.append("--latest=false")
    gh("edit", tag, *options)
    print(f"Published {tag} with {len(files)} verified release assets.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    pack = commands.add_parser("package")
    pack.add_argument("--target", choices=TARGETS, required=True)
    commands.add_parser("manifest")
    commands.add_parser("publish")
    args = parser.parse_args()
    if args.command == "package":
        print(package(ROOT, args.target))
    elif args.command == "manifest":
        manifest(ROOT / "release")
    else:
        publish(ROOT / "release")


if __name__ == "__main__":
    main()
