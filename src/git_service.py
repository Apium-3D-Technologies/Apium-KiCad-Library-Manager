"""Identity, clone, targeted commits, and repository diagnostics."""
from dataclasses import replace
import os
from pathlib import Path
import re
import shutil
import tempfile

from .git_backend import GitBackend, GitError
from .library_transactions import LibraryTransaction, state_dir, validate_assets
from .sexpr import ensure_part_ids


def validate_remote_url(url):
    if url.startswith("https://"):
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Use an HTTPS repository URL without embedded credentials")
    elif url.startswith("ssh://"):
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Invalid SSH repository URL")
    elif not re.fullmatch(r"[^\s@/:]+@[^\s/:]+:[^\s]+", url):
        raise ValueError("Use an HTTPS or SSH repository URL")
    if any(c.isspace() for c in url) or url.startswith("-"):
        raise ValueError("Invalid repository URL")
    host = urlsplit(url).hostname if "://" in url else url.split("@",1)[1].split(":",1)[0]
    if not host or host.startswith("-"):
        raise ValueError("Invalid repository URL")
    return url


class GitService:
    def __init__(self, library):
        self.library = library
        self.backend = GitBackend(library.git.executable)
        self._lfs_available = False

    def lfs_needed(self):
        result = self.backend.run(self.library.root, "ls-files", "-z")
        paths = [p.decode() for p in result.stdout.split(b"\0") if p]
        paths += [p.relative_to(self.library.root).as_posix() for directory in (self.library.footprints,self.library.models,self.library.logo_assets) if directory.exists() for p in directory.rglob("*") if p.is_file()]
        paths = list(dict.fromkeys(paths))
        if not paths:
            return False
        for offset in range(0, len(paths), 100):
            attrs = self.backend.run(self.library.root, "check-attr", "-z", "filter", "--", *paths[offset:offset+100]).stdout.split(b"\0")
            if b"lfs" in attrs[2::3]:
                return True
        return False

    def check_lfs(self, hydrate=False, interactive=False):
        if self.lfs_needed():
            if not self._lfs_available:
                self._lfs_available = bool(self.backend.capabilities(self.library.root)["lfs"])
            if not self._lfs_available:
                raise GitError("missing_lfs", "Git LFS is required for this library")
            if hydrate:
                self.backend.run(self.library.root, "lfs", "install", "--local")
                self.backend.run(self.library.root, "lfs", "pull", self.library.git.remote, network=True, interactive=interactive)
                self.backend.run(self.library.root, "lfs", "checkout")
            for path in self.backend.tracked(self.library.root):
                target = self.library.root / path
                if target.is_file():
                    with target.open("rb") as stream:
                        if stream.read(100).startswith(b"version https://git-lfs.github.com/spec/"):
                            raise GitError("lfs_objects", "Git LFS files are missing; download them before continuing")

    def preflight(self, allow_migration=False):
        self.library.git.validate()
        if allow_migration:
            # This path is used only while the caller holds RepositoryLock.
            from .kicad_migrations import adopt_migrations
            adopt_migrations(self)
        self.backend.clean(self.library.root, self.library.git.branch)
        index = self.backend.run(self.library.root,"ls-files","--stage","-z").stdout
        if any(item.startswith((b"160000 ",b"120000 ")) for item in index.split(b"\0")):
            raise GitError("layout","Submodules and symbolic links are not supported in managed libraries")
        self.check_lfs()

    def migrate_kicad_changes(self):
        from .library_transactions import RepositoryLock
        from .kicad_migrations import adopt_migrations
        self.library.git.validate()
        if not self.library.git.enabled:
            return []
        try:
            self.backend.clean(self.library.root, self.library.git.branch)
            return []
        except GitError as error:
            if error.kind != "external_changes":
                raise
        with RepositoryLock(self.library):
            return adopt_migrations(self)

    def review_external_changes(self):
        from .library_transactions import RepositoryLock
        from .external_changes import inspect_changes
        with RepositoryLock(self.library):
            return inspect_changes(self)

    def apply_external_changes(self, approval, revert=False, migration=False):
        from .library_transactions import RepositoryLock
        from .external_changes import apply_changes
        self.library.git.validate()
        if not self.library.git.enabled:
            raise ValueError("Git is disabled")
        with RepositoryLock(self.library):
            apply_changes(self, approval, revert, migration)

    def commit(self, paths, message, operation_id, details=None):
        root = self.library.root
        self.backend.run(root, "add", "--", *paths)
        if not self.backend.run(root, "diff", "--cached", "--quiet", check=False).code:
            return
        if not re.match(r"^[a-z]+: ", message):
            raise ValueError("Invalid commit message")
        import textwrap
        from .git_backend import redact
        body = "\n".join(textwrap.fill(redact(line).replace("\n"," "),width=72) for line in (details or []))
        body += "\n\nApium-Operation: " + operation_id
        self.backend.run(root, "commit", "--only", "-m", message, "-m", body.strip(), "--", *paths)

    def history(self, limit=100):
        return self.backend.run(self.library.root, "log", f"-{limit}", "--format=%h  %an  %ad  %s", "--date=short").text

    def action_availability(self, fetch_remote=False):
        """Adopt pure KiCad upgrades and inspect counts without authentication UI."""
        root,settings = self.library.root,self.library.git
        self.migrate_kicad_changes()
        self.backend.clean(root,settings.branch)
        remote = self.backend.run(root,"remote","get-url",settings.remote,check=False)
        if remote.code or not remote.text:
            return {"pull":False,"push":False,"reason":"Repository unavailable. Check the remote URL and your access."}
        reference = f"refs/remotes/{settings.remote}/{settings.branch}"
        remote_error = ""
        if fetch_remote:
            try:
                self.backend.run(root, "fetch", "--no-tags", settings.remote,
                                 f"refs/heads/{settings.branch}:{reference}", network=True, interactive=False)
            except GitError as error:
                remote_error = str(error)
        if self.backend.run(root,"rev-parse","--verify",reference,check=False).code:
            return {"pull":True,"push":False,"reason":"Fetch remote updates before publishing.",
                    "remote_error":remote_error, "remote_checked":False}
        ahead = int(self.backend.run(root,"rev-list","--count",f"{reference}..HEAD").text)
        behind = int(self.backend.run(root,"rev-list","--count",f"HEAD..{reference}").text)
        return {"pull":True,"push":ahead > 0,"ahead":ahead,"behind":behind,
                "reason":"" if ahead else "No local commits to publish.",
                "remote_error":remote_error, "remote_checked":fetch_remote and not remote_error}

    def configure(self):
        library = self.library
        root, settings = library.root, library.git
        settings.validate()
        exists = self.backend.run(root, "rev-parse", "--show-toplevel", check=False)
        if exists.code:
            self.backend.run(root, "init")
        elif Path(exists.text).resolve() != root.resolve():
            raise GitError("layout", "The library must be the repository root")
        self.backend.run(root, "config", "--local", "user.name", settings.author_name)
        self.backend.run(root, "config", "--local", "user.email", settings.author_email)
        branch = self.backend.run(root, "symbolic-ref", "--short", "HEAD").text
        if settings.branch and branch != settings.branch:
            raise GitError("branch", "Switch to the configured branch before enabling Git")
        settings = replace(settings, branch=branch)
        library = replace(library, git=settings)
        self.library = library
        if self.backend.run(root, "rev-parse", "--verify", "HEAD", check=False).code:
            if self.backend.run(root,"diff","--cached","--name-only").text:
                raise GitError("external_changes","External changes detected; automatic writing is paused")
            paths = [library.symbols.relative_to(root).as_posix()]
            paths += [p.relative_to(root).as_posix() for directory in (library.footprints, library.models, library.logo_assets) if directory.exists() for p in directory.rglob("*") if p.is_file() and not p.name.endswith(".bak")]
            paths += [name for name in (".gitattributes", ".gitignore") if (root / name).exists()]
            if self.lfs_needed():
                if not self.backend.capabilities(root)["lfs"]:
                    raise GitError("missing_lfs", "Git LFS is required for this library")
                self.backend.run(root, "lfs", "install", "--local")
            validate_assets(library)
            self.backend.run(root, "add", "--", *paths)
            self.backend.run(root, "commit", "-m", "feat: Track library assets")
        self.preflight()
        if self.lfs_needed():
            self.backend.run(root, "lfs", "install", "--local")
        text = library.symbols.read_text(encoding='utf-8')
        updated = ensure_part_ids(text, library.symbols.relative_to(root).as_posix())
        if updated == text:
            return library
        with LibraryTransaction(library, "chore: Add stable part identities", include_models=False) as transaction:
            path = transaction.staged.symbols
            # Re-read inside the lock so concurrent changes are not overwritten.
            path.write_text(ensure_part_ids(path.read_text(encoding="utf-8"), path.relative_to(transaction.staged.root).as_posix()), encoding="utf-8", newline="\n")
        return library

    @classmethod
    def clone(cls, url, target, settings, name=None):
        from .config import LibraryPaths
        validate_remote_url(url)
        target = Path(target).expanduser().resolve()
        if target.exists():
            raise ValueError("The destination folder already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".apium-clone-", dir=target.parent))
        backend = GitBackend(settings.executable)
        try:
            backend.run(target.parent, "clone", "--no-checkout", "--origin", settings.remote, "--", url, temporary, network=True, interactive=True)
            branch = settings.branch or backend.run(temporary, "symbolic-ref", "--short", "HEAD").text
            backend.run(temporary, "checkout", branch, env={"GIT_LFS_SKIP_SMUDGE": "1"})
            # Discover before hydration, but don't register this folder yet.
            library = replace(LibraryPaths.discover(temporary, name=name), git=replace(settings, branch=branch))
            service = cls(library)
            if service.lfs_needed():
                if not backend.capabilities(temporary)["lfs"]:
                    raise GitError("missing_lfs", "Git LFS is required for this library")
                backend.run(temporary, "lfs", "install", "--local")
                service.check_lfs(hydrate=True, interactive=True)
            validate_assets(library)
            os.replace(temporary, target)
            from .library_transactions import relocated
            return cls(relocated(library, target)).configure()
        finally:
            if temporary.exists():
                shutil.rmtree(temporary, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
