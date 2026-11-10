"""Release binaries and uploads must match all four required native targets."""
import json
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from apium_lib import release_artifacts as release


def binary_header(target):
    data = bytearray(128)
    if target.startswith("win_"):
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 60, 64)
        data[64:70] = b"PE\0\0\x64\x86"
    elif target.startswith("linux_"):
        data[:6] = b"\x7fELF\x02\x01"
        struct.pack_into("<H", data, 18, 183 if target.endswith("arm64") else 62)
    else:
        data[:4] = b"\xcf\xfa\xed\xfe"
        struct.pack_into("<I", data, 4, 0x0100000C if target.endswith("arm64") else 0x01000007)
    return bytes(data)


class ReleaseArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "dist").mkdir()
        (self.root / "LICENSE").write_text("License text", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def package(self, target):
        name = release.PREFIX + target
        (self.root / "dist" / (name + (".exe" if target.startswith("win_") else ""))).write_bytes(binary_header(target))
        with patch.object(release, "binary_name", return_value=name), \
             patch.object(release.subprocess, "check_output", return_value="abc123\n"):
            return release.package(self.root, target, {"GITHUB_REF_NAME": "v1.2.3"}, smoke=False)

    def complete_release(self):
        for target in release.TARGETS:
            self.package(target)
        return self.root / "release"

    def test_release_targets_exclude_linux_arm(self):
        self.assertEqual(set(release.TARGETS), {
            "win_amd64", "mac_amd64", "mac_arm64", "linux_amd64",
        })
        with self.assertRaisesRegex(ValueError, "Unsupported release target"):
            release.archive_name("linux_arm64")

    def test_all_formats_preserve_binary_license_metadata_and_execute_mode(self):
        for target in release.TARGETS:
            path = self.package(target)
            self.assertEqual(release.executable_target(self.root / "dist" / (release.PREFIX + target + (".exe" if target.startswith("win_") else ""))), target)
            if path.suffix == ".zip":
                with zipfile.ZipFile(path) as archive:
                    self.assertIn("LICENSE", archive.namelist())
                    self.assertEqual(json.loads(archive.read("BUILD.json"))["target"], target)
                    self.assertEqual(archive.read(release.PREFIX + target + ".exe"), binary_header(target))
            else:
                with tarfile.open(path) as archive:
                    self.assertEqual(archive.getmember(release.PREFIX + target).mode, 0o755)
                    self.assertEqual(archive.extractfile(release.PREFIX + target).read(), binary_header(target))
                    self.assertEqual(json.load(archive.extractfile("BUILD.json"))["tag"], "v1.2.3")
            original = path.read_bytes()
            self.assertEqual(self.package(target).read_bytes(), original)

    def test_wrong_interpreter_architecture_or_binary_is_rejected(self):
        path = self.package("win_amd64")
        with patch.object(release, "binary_name", return_value=release.PREFIX + "mac_arm64"):
            with self.assertRaisesRegex(ValueError, "Interpreter"):
                release.package(self.root, "win_amd64", smoke=False)
        binary = self.root / "dist" / (release.PREFIX + "win_amd64.exe")
        binary.write_bytes(binary_header("linux_arm64"))
        with patch.object(release, "binary_name", return_value=release.PREFIX + "win_amd64"):
            with self.assertRaisesRegex(ValueError, "architecture"):
                release.package(self.root, "win_amd64", smoke=False)
        binary.write_bytes(b"\x7fELF\x02\x01")
        self.assertIsNone(release.executable_target(binary))

    def test_manifest_rejects_missing_extra_and_corrupted_archives(self):
        directory = self.complete_release()
        paths = release.manifest(directory)
        self.assertEqual(len(paths), 5)
        self.assertEqual(len(paths[-1].read_text().splitlines()), 4)
        archive = paths[0]
        original = archive.read_bytes()
        archive.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "checksum"):
            release.manifest(directory)
        archive.write_bytes(original)
        extra = directory / (release.PREFIX + "linux_arm64.tar.gz")
        extra.touch()
        with self.assertRaisesRegex(ValueError, "unexpected"):
            release.manifest(directory)
        extra.unlink()
        archive.unlink()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            release.manifest(directory)

    def test_release_is_draft_until_all_uploads_finish(self):
        directory = self.complete_release()
        environment = {"GITHUB_REF": "refs/tags/v1.2.3-rc.1", "GITHUB_REPOSITORY": "owner/repository"}
        calls = []
        def gh(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 1 if command[2] == "view" else 0, "", "")
        with patch.object(release.subprocess, "run", side_effect=gh):
            release.publish(directory, environment)
        self.assertEqual([c[2] for c in calls], ["view", "create", "upload", "edit"])
        self.assertIn("--draft", calls[1])
        self.assertIn("--verify-tag", calls[1])
        self.assertIn("--draft=false", calls[3])
        self.assertIn("--prerelease=true", calls[3])
        self.assertIn("--latest=false", calls[3])

    def test_failed_upload_never_publishes_and_branch_is_rejected(self):
        directory = self.complete_release()
        environment = {"GITHUB_REF": "refs/tags/v1.2.3", "GITHUB_REPOSITORY": "owner/repository"}
        calls = []
        def gh(command, **kwargs):
            calls.append(command)
            if command[2] == "upload":
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess(command, 0, '{"isDraft": true}', "")
        with patch.object(release.subprocess, "run", side_effect=gh):
            with self.assertRaises(subprocess.CalledProcessError):
                release.publish(directory, environment)
        self.assertNotIn("edit", [c[2] for c in calls])
        with self.assertRaisesRegex(ValueError, "tag"):
            release.publish(directory, {**environment, "GITHUB_REF": "refs/heads/main"})

    def test_published_release_is_not_overwritten(self):
        directory = self.complete_release()
        with patch.object(release.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"isDraft": false}', "")) as gh:
            release.publish(directory, {"GITHUB_REF": "refs/tags/v1.2.3", "GITHUB_REPOSITORY": "owner/repository"})
        self.assertEqual(gh.call_count, 1)


if __name__ == "__main__":
    unittest.main()
