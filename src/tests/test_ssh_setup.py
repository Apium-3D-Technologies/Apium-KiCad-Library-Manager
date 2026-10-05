"""Host trust must be explicit and existing host keys must be preserved."""
import base64
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from apium_lib.ssh_setup import inspect_host,trust_host
from apium_lib.git_backend import GitError


class SshSetupTests(unittest.TestCase):
    def test_https_does_not_probe_ssh(self):
        with patch("apium_lib.ssh_setup.subprocess.run") as run:
            self.assertIsNone(inspect_host("https://example.test/repo.git"))
        run.assert_not_called()

    def test_unknown_host_is_not_trusted_until_explicit_action(self):
        with tempfile.TemporaryDirectory() as folder:
            key="example.test ssh-ed25519 "+base64.b64encode(b"test-key").decode()
            result=subprocess.CompletedProcess([],0,(key+"\n").encode(),b"")
            with patch("apium_lib.ssh_setup.Path.home",return_value=Path(folder)),patch("apium_lib.ssh_setup.shutil.which",side_effect=lambda name:name),patch("apium_lib.ssh_setup.subprocess.run",return_value=result):
                details=inspect_host("git@example.test:repo.git")
                known=Path(details["known_hosts"])
                self.assertFalse(known.exists())
                self.assertIn("SHA256:",details["fingerprints"][0])
                trust_host(details)
                self.assertIn(key,known.read_text())

    def test_changed_host_key_is_rejected_without_overwriting_known_hosts(self):
        with tempfile.TemporaryDirectory() as folder:
            known=Path(folder)/".ssh/known_hosts"
            known.parent.mkdir()
            previous="example.test ssh-ed25519 "+base64.b64encode(b"old-key").decode()+"\n"
            known.write_text(previous)
            changed="example.test ssh-ed25519 "+base64.b64encode(b"new-key").decode()+"\n"
            def run(args,**kwargs):
                text=previous if args[0]=="ssh-keygen" else changed
                return subprocess.CompletedProcess(args,0,text.encode(),b"")
            with patch("apium_lib.ssh_setup.Path.home",return_value=Path(folder)),patch("apium_lib.ssh_setup.shutil.which",side_effect=lambda name:name),patch("apium_lib.ssh_setup.subprocess.run",side_effect=run):
                with self.assertRaises(GitError) as error:inspect_host("ssh://git@example.test/repo.git")
            self.assertEqual(error.exception.kind,"trust")
            self.assertEqual(known.read_text(),previous)
