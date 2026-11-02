"""Review and recoverable commit/revert of externally edited library files."""
import difflib
import hashlib
import os
import shutil
import uuid

from .git_backend import GitError
from .change_review import ReviewDocument
from .library_transactions import (asset_hashes, atomic_json, file_hash, recover,
                                   state_dir, validate_assets)


class ExternalChangesReviewRequired(GitError):
    def __init__(self, approval, details, migration=False, documents=()):
        message = ("KiCad format upgrade detected. Review the content changes before adopting the migration."
                   if migration else "External footprint changes detected. Review and commit or revert them before continuing.")
        super().__init__("migration_review" if migration else "external_review", message, details)
        self.approval = approval
        self.migration = migration
        self.documents = tuple(documents)


def inspect_changes(service, migration=False):
    """Capture exactly the unstaged library changes the user is asked to review."""
    library, backend = service.library, service.backend
    root = library.root
    directory = state_dir(library)
    if any((directory / name).exists() for name in ("transaction.json", "sync.json")):
        raise GitError("recovery", "Library has an unfinished operation; resolve or recover it first")
    try:
        backend.clean(root, library.git.branch)
        return None
    except GitError as error:
        if error.kind != "external_changes":
            raise
        original_error = error
    status = backend.run(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    entries = [entry for entry in status.split(b"\0") if entry]
    if any(entry[:3] not in (b" M ", b" D ", b"?? ") for entry in entries):
        raise original_error  # Preserve pre-existing index edits and renames.
    head = backend.head(root)
    hashes, diffs, documents = {}, [], []
    for entry in entries:
        name = entry[3:].decode("utf-8")
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise original_error
        if not ((path.parent == library.footprints and path.suffix == ".kicad_mod") or path == library.symbols):
            raise original_error
        before = backend.blob(root, head, name)
        after = path.read_bytes() if path.exists() else None
        hashes[name] = hashlib.sha256(after).hexdigest() if after is not None else None
        try:
            old_text = before.decode("utf-8") if before is not None else ""
            new_text = after.decode("utf-8") if after is not None else ""
            if path == library.symbols:
                # Permit a symbol-format upgrade alongside manual footprint
                # edits, but leave arbitrary external symbol edits untouched.
                from .kicad_migrations import is_upgrade
                from .sexpr import parse
                if not is_upgrade(parse(old_text), parse(new_text), path.suffix):
                    raise original_error
        except (UnicodeError, ValueError):
            raise original_error
        documents.append(ReviewDocument(name, old_text if before is not None else None,
                                         new_text if after is not None else None))
        diffs.extend(line + "\n" for line in difflib.unified_diff(old_text.splitlines(), new_text.splitlines(),
                     fromfile=name + " (HEAD)", tofile=name + " (working copy)", lineterm=""))
    index = backend.git_dir(root) / "index"
    approval = {"head": head, "hashes": hashes, "status": status.hex(),
                "index": file_hash(index) if index.exists() else None}
    return ExternalChangesReviewRequired(approval, "".join(diffs), migration, documents)


def apply_changes(service, approval, revert=False, migration=False):
    """Caller holds RepositoryLock; a stale review never authorizes new bytes."""
    review = inspect_changes(service, migration)
    if review is None or review.approval != approval:
        raise GitError("external_changes", "Library changed since this form was opened; reload before saving")
    if not revert:
        baseline = asset_hashes(service.library, include_models=False)
        validate_assets(service.library)
        service.check_lfs()
        if asset_hashes(service.library, include_models=False) != baseline:
            raise GitError("external_changes", "Library was changed by another application")
    # Validation can take time; capture again before any mutation.
    fresh = inspect_changes(service, migration)
    if fresh is None or fresh.approval != approval:
        raise GitError("external_changes", "Library was changed by another application")
    finish_changes(service, approval["head"], approval["hashes"], revert, migration)


def finish_changes(service, head, hashes, revert=False, migration=False):
    """Journal the current external bytes, preserving them on commit failure."""
    library, backend = service.library, service.backend
    root, directory = library.root, state_dir(library)
    paths = sorted(hashes)
    backup = directory / "backup"
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir()
    for name in paths:
        if hashes[name] is not None:
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, target)
    index = backend.git_dir(root) / "index"
    if index.exists():
        shutil.copy2(index, backup / ".apium-original-index")
    if (backend.head(root) != head or any(
            (file_hash(root / name) if (root / name).exists() else None) != digest
            for name, digest in hashes.items()) or any(
            file_hash(backup / name) != digest for name, digest in hashes.items() if digest is not None)):
        raise GitError("external_changes", "Library was changed by another application")
    operation_id = str(uuid.uuid4())
    targets = {name: backend.blob(root, head, name) for name in paths} if revert else {}
    after = ({name: hashlib.sha256(data).hexdigest() if data is not None else None
              for name, data in targets.items()} if revert else hashes)
    payload = {"id": operation_id, "head": head, "paths": paths,
               "existing": [name for name in paths if hashes[name] is not None],
               "after_hashes": after,
               "staged_blobs": {name: backend.run(root, "hash-object", "--path", name, root / name).text
                                if hashes[name] is not None else None for name in paths}}
    journal = directory / "transaction.json"
    atomic_json(journal, payload)
    try:
        if revert:
            for name, data in targets.items():
                path = root / name
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    temporary = path.with_name(path.name + ".apium-tmp")
                    with temporary.open("wb") as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temporary, path)
        else:
            message = "chore: Adopt KiCad format migration" if migration else "fix: Adopt external library changes"
            service.commit(paths, message, operation_id, ["Update " + name for name in paths])
    except BaseException:
        recover(library, assume_owned_lock=True)
        raise
    journal.unlink()
    shutil.rmtree(backup)
