"""Bounded native Git calls; no shell and no credentials in application logs."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time

execution = threading.local()


class GitError(RuntimeError):
    def __init__(self, kind, message, details=""):
        super().__init__(message)
        self.kind = kind
        self.details = redact(details)

    def __str__(self):
        from .localization import tr
        messages = {
            "authentication": tr("Sign in to Git or load your SSH key, then retry."),
            "trust": tr("The Git server identity could not be verified. Check the SSH host key or TLS certificate."),
            "permission": tr("Publishing was rejected. Check write access, server rules and branch protection."),
            "network": tr("Remote unavailable; local changes are saved."),
            "branch": tr("The configured branch is missing or changed. Check the library Git settings."),
            "remote": tr("Repository unavailable. Check the remote URL and your access."),
            "signing": tr("Commit signing failed. Check your signing key; previous files are preserved."),
        }
        return messages.get(self.kind,tr(super().__str__()))


def redact(text):
    text = re.sub(r'(https?://)[^/\s@]+@', r'\1[redacted]@', str(text))
    return re.sub(r'(?i)(token|password|authorization)([=: ]+)\S+', r'\1\2[redacted]', text)


@dataclass
class GitResult:
    code: int
    stdout: bytes
    stderr: str

    @property
    def text(self):
        return self.stdout.decode("utf-8", errors="replace").strip()


class GitBackend:
    def __init__(self, executable="git"):
        self.executable = executable

    def run(self, root, *args, check=True, network=False, interactive=False, env=None, timeout=None, stdin=None):
        environment = os.environ.copy()
        environment.update({"GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "true", "GIT_SEQUENCE_EDITOR": "true"})
        if network:
            environment.setdefault("GIT_SSH_COMMAND","ssh -o BatchMode=yes -o StrictHostKeyChecking=yes")
        if network and not interactive:
            environment.update({"GCM_INTERACTIVE": "never", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes"})
        if env:
            environment.update(env)
        command = [self.executable, "-C", str(root), *map(str, args)]
        try:
            with subprocess.Popen(command,stdin=stdin,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=environment,
                                  start_new_session=os.name != "nt",
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) as process:
                deadline = time.monotonic() + (timeout or (120 if network else 30))
                while True:
                    cancelled = bool(network and getattr(execution,"cancel",lambda:False)())
                    if cancelled or time.monotonic() > deadline:
                        if os.name == "nt":
                            subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
                        else:
                            import signal
                            os.killpg(process.pid,signal.SIGKILL)
                        process.communicate()
                        raise GitError("cancelled" if cancelled else "timeout", "Git operation cancelled; inspect its state before retrying" if cancelled else "Git operation timed out; local changes are preserved")
                    try:
                        stdout,stderr = process.communicate(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        continue
        except FileNotFoundError as error:
            raise GitError("missing_git", "Git is not installed or its path is invalid") from error
        except subprocess.TimeoutExpired as error:
            raise GitError("timeout", "Git operation timed out; local changes are preserved") from error
        output = GitResult(process.returncode, stdout, redact(stderr.decode("utf-8", errors="replace")))
        if check and output.code:
            lower = output.stderr.lower()
            kind = "network" if network else "git"
            if any(term in lower for term in ("authentication failed", "permission denied", "could not read username", "terminal prompts disabled")):
                kind = "authentication"
            elif any(term in lower for term in ("host key verification", "certificate")):
                kind = "trust"
            elif "non-fast-forward" in lower or "fetch first" in lower:
                kind = "remote_rewrite" if args and args[0] == "fetch" else "remote_advanced"
            elif "index.lock" in lower or "cannot lock ref" in lower:
                kind = "locked"
            elif "couldn't find remote ref" in lower:
                kind = "branch"
            elif "repository not found" in lower or "does not appear to be a git repository" in lower:
                kind = "remote"
            elif "protected branch" in lower or "hook declined" in lower or "pre-receive hook" in lower:
                kind = "permission"
            elif "failed to sign" in lower:
                kind = "signing"
            raise GitError(kind, "Git operation failed; see details", output.stderr)
        return output

    def capabilities(self, root):
        version = self.run(root, "--version").text
        lfs = self.run(root, "lfs", "version", check=False)
        return {"git": version, "lfs": lfs.text if not lfs.code else ""}

    def git_dir(self, root):
        return Path(self.run(root, "rev-parse", "--absolute-git-dir").text)

    def head(self, root):
        return self.run(root, "rev-parse", "HEAD").text

    def clean(self, root, branch=""):
        gitdir = self.git_dir(root)
        if any((gitdir / name).exists() for name in ("index.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")):
            raise GitError("external_operation", "Another Git operation is in progress")
        actual = self.run(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).text
        if branch and actual != branch:
            raise GitError("branch", "The selected Git branch has changed")
        status = self.run(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
        if status:
            raise GitError("external_changes", "External changes detected; automatic writing is paused",
                           status.decode("utf-8", errors="replace").replace("\0", "\n"))

    def tracked(self, root, revision="HEAD"):
        return [p.decode("utf-8") for p in self.run(root, "ls-tree", "-r", "--name-only", "-z", revision).stdout.split(b"\0") if p]

    def blob(self, root, revision, path):
        result = self.run(root, "show", f"{revision}:{path}", check=False)
        return result.stdout if result.code == 0 else None

    def read_trees(self, root, *revisions):
        """Read each unique blob once, preserving binary data and missing paths."""
        trees, sizes = [], {}
        for revision in revisions:
            tree = {}
            listing = self.run(root, "ls-tree", "-rlz", revision).stdout
            for entry in listing.split(b"\0"):
                if not entry:
                    continue
                metadata, path = entry.split(b"\t", 1)
                _, kind, oid, size = metadata.split()
                if kind == b"blob":
                    tree[path.decode("utf-8")] = oid
                    sizes[oid] = int(size)
            trees.append(tree)

        # Keep the temporary output buffer bounded even for large model collections.
        blobs, batch, total = {}, [], 0
        for oid, size in sizes.items():
            if batch and total + size > 16 * 1024 * 1024:
                blobs.update(self._read_batch(root, batch))
                batch, total = [], 0
            batch.append((oid, size))
            total += size
        if batch:
            blobs.update(self._read_batch(root, batch))
        return [{name: blobs[oid] for name, oid in tree.items()} for tree in trees]

    def _read_batch(self, root, batch):
        # Only object IDs cross the line-oriented protocol. A file also avoids
        # blocking a Windows pipe writer while Git is filling the output pipe.
        with tempfile.TemporaryFile() as requests:
            requests.writelines(oid + b"\n" for oid, _ in batch)
            requests.seek(0)
            data = self.run(root, "cat-file", "--batch", stdin=requests).stdout
        pos = 0
        for oid, size in batch:
            header = oid + b" blob " + str(size).encode("ascii") + b"\n"
            start = pos + len(header)
            end = start + size
            if not data.startswith(header, pos) or data[end:end+1] != b"\n":
                raise GitError("git", "Git operation failed; see details", "Invalid Git object batch")
            yield oid, data[start:end]
            pos = end + 1
        if pos != len(data):
            raise GitError("git", "Git operation failed; see details", "Unexpected trailing Git object data")
