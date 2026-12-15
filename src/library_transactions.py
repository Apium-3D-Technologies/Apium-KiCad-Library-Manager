"""Recoverable multi-file changes prepared in an isolated library copy."""
from contextvars import ContextVar
from dataclasses import replace
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from . import config
from .sexpr import parse, symbol_records, ensure_part_ids
from .footprint_summary import footprint_summary

_transaction = ContextVar("library_transaction", default=None)


class LibraryError(RuntimeError):
    def __str__(self):
        from .localization import tr
        return tr(super().__str__())


class LibraryValidationError(ValueError):
    def __str__(self):
        from .localization import tr
        return tr(super().__str__())


def state_dir(library):
    base = Path(os.environ["APIUM_MANAGER_STATE_ROOT"]) if os.environ.get("APIUM_MANAGER_STATE_ROOT") else Path(os.environ.get("APPDATA", Path.home() / ".config")) / "ApiumLibraryManager" / "repositories"
    key = hashlib.sha256(os.path.normcase(str(library.root.resolve())).encode()).hexdigest()
    return base / key


def atomic_json(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


class RepositoryLock:
    def __init__(self, library):
        self.path = state_dir(library) / "operation.lock"

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise LibraryError("Library is busy or needs recovery")
        os.write(self.fd, str(os.getpid()).encode())
        return self

    def __exit__(self, *args):
        os.close(self.fd)
        self.path.unlink(missing_ok=True)


def release_stale_lock(library):
    """Explicit recovery only: never remove a lock owned by a live process."""
    path = state_dir(library) / "operation.lock"
    if not path.exists():
        return
    pid = int(path.read_text())
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if handle:
            code = ctypes.c_ulong()
            queried = kernel.GetExitCodeProcess(handle,ctypes.byref(code))
            kernel.CloseHandle(handle)
            if not queried or code.value == 259:
                raise LibraryError("Library operation is still running")
        elif ctypes.get_last_error() == 5:
            raise LibraryError("Unable to verify library lock ownership")
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise LibraryError("Library operation is still running")
    path.unlink()


def asset_paths(library, include_models=True, include_logo_sources=True):
    paths = [library.symbols]
    for name in (".gitattributes", ".gitignore"):
        if (library.root / name).is_file():
            paths.append(library.root / name)
    for directory in ((library.footprints, library.models) if include_models else (library.footprints,)):
        if directory.exists():
            paths.extend(p for p in directory.rglob("*") if p.is_file() and not p.name.endswith(".bak"))
    from .logo_catalog import logo_files
    paths.extend(logo_files(library, sources=include_logo_sources))
    result = {}
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(library.root.resolve()):
            raise LibraryValidationError("Library asset escapes its folder")
        if path.exists():
            result[path.relative_to(library.root).as_posix()] = path
    return result


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest() if hasattr(hashlib,"file_digest") else _stream_hash(stream)


def _stream_hash(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda:stream.read(1024*1024),b""):
        digest.update(chunk)
    return digest.hexdigest()


def asset_hashes(library, include_models=True, include_logo_sources=True):
    return {name:file_hash(path) for name,path in asset_paths(library,include_models,include_logo_sources).items()}


def fingerprint(library):
    digest = hashlib.sha256()
    for name, digest_text in sorted(asset_hashes(library).items()):
        digest.update(name.encode() + b"\0" + bytes.fromhex(digest_text))
    return digest.hexdigest()


def relocated(library, root):
    return replace(library, root=root, symbols=root / library.symbols.relative_to(library.root),
                   footprints=root / library.footprints.relative_to(library.root),
                   models=root / library.models.relative_to(library.root))


def validate_assets(library, baseline=None, model_root=None, logo_source_root=None, *, staged_models=()):
    library.validate()
    from .logo_catalog import validate_logos
    # Reuse a single read for logo ownership, pin checks and model checks.
    from functools import cache
    summary_for = cache(footprint_summary)
    validate_logos(library, baseline, logo_source_root, summary_for)
    text = library.symbols.read_text(encoding="utf-8")
    root = parse(text)
    if root.kind != "kicad_symbol_lib":
        raise LibraryValidationError("Invalid symbol library")
    records = symbol_records(text, root)
    symbols = {node.value(): node for node in root.children if node.kind == 'symbol'}
    names, ids = set(), set()
    for record in records:
        name, identifier = record["name"], record["properties"].get("ApiumPartId")
        if name in names or (identifier and identifier in ids):
            raise LibraryValidationError("Duplicate part identity")
        names.add(name)
        if identifier:
            uuid.UUID(identifier)
            ids.add(identifier)
        footprint = record["properties"].get("Footprint", "")
        if footprint.startswith(library.footprint_name + ":"):
            filename = footprint.split(":", 1)[1] + ".kicad_mod"
            path = library.footprints / filename
            if not path.resolve().is_relative_to(library.footprints.resolve()) or not path.is_file():
                raise LibraryValidationError("Referenced footprint is missing")
            def pin_numbers(node):
                result = set()
                if node.kind == "pin":
                    result.update(n.value() for n in node.children if n.kind == "number")
                for child in node.children:
                    result.update(pin_numbers(child))
                return result
            pins = pin_numbers(symbols[name])
            pads = summary_for(path).pads
            if pins and not pins.issubset(pads):
                raise LibraryValidationError("Symbol pins do not match the referenced footprint pads")
    for path in library.footprints.glob("*.kicad_mod"):
        summary = summary_for(path)
        if summary.kind not in ("footprint", "module"):
            raise LibraryValidationError("Invalid footprint")
        prefix = "${" + library.model_variable + "}/"
        for reference in summary.models:
            if not reference.startswith(prefix):
                continue
            relative = reference[len(prefix):]
            reference_root = library.root
            target = reference_root / relative
            if not target.exists() and model_root is not None and relative not in staged_models:
                reference_root = model_root
                target = reference_root / relative
            # A pre-existing unresolved link in an untouched footprint must not
            # block unrelated edits. A newly removed model still fails validation.
            if (baseline and not target.exists() and relative not in baseline
                    and baseline.get(path.relative_to(library.root).as_posix()) == summary.digest
                    and target.resolve().is_relative_to(reference_root.resolve())):
                continue
            if not target.resolve().is_relative_to(reference_root.resolve()) or not target.is_file():
                raise LibraryValidationError("Referenced 3D model is missing")
            with target.open("rb") as stream:
                if stream.read(100).startswith(b"version https://git-lfs.github.com/spec/"):
                    raise LibraryValidationError("3D model is an unresolved Git LFS pointer")


class LibraryTransaction:
    def __init__(self, library, message, expected=None, include_models=True, normalize_ids=True, lazy_models=False, logo_paths=()):
        self.library, self.message, self.expected = library, message, expected
        self.include_models = include_models
        self.normalize_ids = normalize_ids
        self.lazy_models = lazy_models and include_models
        self.materialized_models = set()
        self.logo_paths = set(logo_paths)
        for name in self.logo_paths:
            path = Path(name)
            if path.is_absolute() or ".." in path.parts or not path.as_posix().startswith("assets/logos/"):
                raise LibraryValidationError("Library asset escapes its folder")
        self.directory = state_dir(library)
        self.journal = self.directory / "transaction.json"
        self.operation_id = str(uuid.uuid4())

    def __enter__(self):
        self.lock = RepositoryLock(self.library)
        self.lock.__enter__()
        try:
            if self.journal.exists() or (self.directory / "sync.json").exists():
                raise LibraryError("Library has an unfinished operation; resolve or recover it first")
            if self.expected and fingerprint(self.library) != self.expected:
                raise LibraryError("Library changed since this form was opened; reload before saving")
            self.head = None
            if self.library.git.enabled:
                from .git_service import GitService
                self.service = GitService(self.library)
                self.service.preflight(allow_migration=True)
                self.head = self.service.backend.head(self.library.root)
            self.before = self.snapshot()
            self.before_symbol = self.library.symbols.read_bytes()
            self.temp = tempfile.TemporaryDirectory(prefix="apium_transaction_")
            self.staged = relocated(self.library, Path(self.temp.name))
            copied_paths = asset_paths(self.library,self.include_models and not self.lazy_models, False)
            for name in self.logo_paths:
                source = self.library.root / name
                if source.exists():
                    if source.is_symlink() or not source.resolve().is_relative_to(self.library.root.resolve()):
                        raise LibraryValidationError("Library asset escapes its folder")
                    copied_paths[name] = source
            for name, source in copied_paths.items():
                path = self.staged.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source,path)
            copied = {name: file_hash(self.staged.root / name) for name in copied_paths}
            expected = {name: self.before[name] for name in copied_paths}
            if copied != expected:
                raise LibraryError("Library was changed by another application")
            if self.snapshot() != self.before:
                raise LibraryError("Library was changed by another application")
            self.staged.footprints.mkdir(parents=True, exist_ok=True)
            self.token = _transaction.set(self)
            self.scope = config.library_scope(self.staged)
            self.scope.__enter__()
            return self
        except BaseException:
            try:
                if hasattr(self, "temp"):
                    self.temp.cleanup()
            finally:
                self.lock.__exit__()
            raise

    def snapshot(self):
        """Hash editable assets, but only stat unrelated immutable model files."""
        result = asset_hashes(self.library, self.include_models and not self.lazy_models, False)
        from .logo_catalog import logo_files
        for path in logo_files(self.library):
            name = path.relative_to(self.library.root).as_posix()
            if name in result:
                continue
            stat = path.stat()
            result[name] = (file_hash(path) if name in self.logo_paths else
                            f"stat:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_ino}")
        if self.lazy_models and self.library.models.exists():
            for path in self.library.models.rglob("*"):
                if not path.is_file() or path.name.endswith('.bak'):
                    continue
                if path.is_symlink() or not path.resolve().is_relative_to(self.library.root.resolve()):
                    raise LibraryValidationError("Library asset escapes its folder")
                name = path.relative_to(self.library.root).as_posix()
                stat = path.stat()
                result[name] = (file_hash(path) if name in self.materialized_models else
                                f"stat:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_ino}")
        return result

    def materialize_model(self, path):
        """Preserve an existing target model without copying the model collection."""
        if not self.lazy_models:
            return
        if not path.resolve().is_relative_to(self.staged.models.resolve()):
            raise LibraryValidationError("Library asset escapes its folder")
        name = path.relative_to(self.staged.root).as_posix()
        if name in self.materialized_models:
            return
        if self.snapshot() != self.before:
            raise LibraryError("Library was changed by another application")
        source = self.library.root / name
        if source.exists():
            digest = file_hash(source)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, path)
            if file_hash(path) != digest:
                raise LibraryError("Library was changed by another application")
            self.before[name] = digest
        self.materialized_models.add(name)

    def __exit__(self, error_type, error, traceback):
        self.scope.__exit__(error_type, error, traceback)
        _transaction.reset(self.token)
        try:
            if error_type is None:
                if self.message.startswith("feat:"):
                    from .sexpr import replace_spans
                    prefix = "${"+self.staged.model_variable+"}/"
                    for footprint in self.staged.footprints.glob("*.kicad_mod"):
                        name = footprint.relative_to(self.staged.root).as_posix()
                        if self.before.get(name) == file_hash(footprint):
                            continue
                        text = footprint.read_text(encoding="utf-8")
                        changes = []
                        for node in parse(text).children:
                            if node.kind == "model" and node.value().startswith(prefix):
                                target = self.staged.root/node.value()[len(prefix):]
                                original = self.library.root / target.relative_to(self.staged.root)
                                if target.resolve().is_relative_to(self.staged.models.resolve()) and not target.is_file() and not (self.lazy_models and original.is_file()):
                                    changes.append((node.start,node.end,""))
                        if changes:
                            footprint.write_text(replace_spans(text,changes),encoding="utf-8",newline="\n")
                if self.library.git.enabled and self.normalize_ids:
                    path = self.staged.symbols
                    from .sexpr import set_properties
                    text = path.read_text(encoding="utf-8")
                    previous = {p["name"]:p["properties"].get("ApiumPartId") for p in symbol_records(self.before_symbol.decode("utf-8"))}
                    for record in symbol_records(text):
                        if previous.get(record["name"]) and record["properties"].get("ApiumPartId") != previous[record["name"]]:
                            text = set_properties(text,record["name"],{"ApiumPartId":previous[record["name"]]})
                        elif record["name"] not in previous:
                            text = set_properties(text,record["name"],{"ApiumPartId":str(uuid.uuid4())})
                    path.write_text(ensure_part_ids(text, path.relative_to(self.staged.root).as_posix(), legacy=False), encoding="utf-8", newline="\n")
                after = asset_hashes(self.staged,self.include_models)
                # Logo bulk assets are immutable and copied only by logo operations.
                after = {**{name: value for name, value in self.before.items()
                            if str(value).startswith("stat:") and name.startswith("assets/logos/") and
                            name not in self.logo_paths}, **after}
                if self.lazy_models:
                    # Omitted models are unchanged, not deleted by the import.
                    after = {**{name: value for name, value in self.before.items()
                                if name not in self.materialized_models and
                                (self.library.root/name).is_relative_to(self.library.models)}, **after}
                self.commit(after)
        finally:
            try:
                self.temp.cleanup()
            finally:
                self.lock.__exit__()

    def commit(self, after, full_tree=False):
        changed = [name for name in sorted(self.before.keys() | after.keys()) if self.before.get(name) != after.get(name)]
        if not changed:
            return
        validate_assets(self.staged, self.before, self.library.root if self.lazy_models or not self.include_models else None,
                        logo_source_root=self.library.root, staged_models=self.materialized_models)
        if self.snapshot() != self.before:
            raise LibraryError("Library was changed by another application")
        if self.library.git.enabled:
            self.service.preflight()
            if self.service.backend.head(self.library.root) != self.head:
                raise LibraryError("Git HEAD changed during the operation")
        backup = self.directory / "backup"
        if backup.exists():
            shutil.rmtree(backup)
        backup.mkdir()
        for name in changed:
            if name in self.before:
                path = backup / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.library.root/name,path)
        payload = {"id": self.operation_id, "head": self.head, "paths": changed,
                   "existing": [p for p in changed if p in self.before],
                   "after_hashes": {p: after.get(p) for p in changed}}
        if self.library.git.enabled:
            index = self.service.backend.git_dir(self.library.root) / "index"
            if index.exists():
                (backup / ".apium-original-index").write_bytes(index.read_bytes())
        if self.snapshot() != self.before:
            raise LibraryError("Library was changed by another application")
        atomic_json(self.journal, payload)
        try:
            for name in changed:
                path = self.library.root / name
                if name in after:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = path.with_name(path.name + ".apium-tmp")
                    shutil.copyfile(self.staged.root/name,temporary)
                    with temporary.open("rb+") as stream:
                        os.fsync(stream.fileno())
                    os.replace(temporary, path)
                else:
                    path.unlink(missing_ok=True)
            if self.library.git.enabled:
                # New logo/image assets may introduce the first matching LFS path.
                self.service.check_lfs()
                payload["staged_blobs"] = {name:self.service.backend.run(self.library.root,"hash-object","--path",name,self.library.root/name).text if name in after else None for name in changed}
                atomic_json(self.journal,payload)
                before_parts = {p["name"]: p["properties"] for p in symbol_records(self.before_symbol.decode("utf-8"))}
                after_parts = {p["name"]: p["properties"] for p in symbol_records(self.staged.symbols.read_text(encoding="utf-8"))}
                details = []
                for name in sorted(before_parts.keys() | after_parts.keys()):
                    if name not in before_parts:
                        details.append("Add part " + name)
                    elif name not in after_parts:
                        details.append("Remove part " + name)
                    else:
                        for field in sorted(before_parts[name].keys() | after_parts[name].keys()):
                            if before_parts[name].get(field) != after_parts[name].get(field):
                                details.append(name + ": " + field + " = " + str(after_parts[name].get(field,"removed")))
                details.extend("Update " + p for p in changed if not p.endswith(".kicad_sym"))
                self.service.commit(changed, self.message, self.operation_id, details)
        except BaseException:
            recover(self.library, assume_owned_lock=True)
            raise
        self.journal.unlink()
        shutil.rmtree(backup)


def recover(library, assume_owned_lock=False):
    directory = state_dir(library)
    journal = directory / "transaction.json"
    if not journal.exists():
        return False
    payload = json.loads(journal.read_text(encoding="utf-8"))
    git_operation = bool(payload.get("head"))
    if git_operation:
        from .git_service import GitService
        service = GitService(library)
        current = service.backend.head(library.root)
        if current != payload["head"]:
            message = service.backend.run(library.root, "log", "-1", "--format=%B").text
            if "Apium-Operation: " + payload["id"] not in message:
                raise LibraryError("Recovery stopped: Git HEAD was changed externally")
            # A committed operation is complete only if the working files match.
            for name, expected in payload["after_hashes"].items():
                path = library.root / name
                actual = file_hash(path) if path.exists() else None
                if actual != expected:
                    raise LibraryError("Recovery stopped: committed files changed externally")
            journal.unlink()
            shutil.rmtree(directory / "backup", ignore_errors=True)
            return True
    if git_operation:
        staged = service.backend.run(library.root,"diff","--cached","--name-only","-z").stdout
        if any(p.decode("utf-8") not in payload["paths"] for p in staged.split(b"\0") if p):
            raise LibraryError("Recovery stopped: index contains external changes")
        for entry in staged.split(b"\0"):
            if not entry:
                continue
            name = entry.decode("utf-8")
            blob = service.backend.run(library.root,"rev-parse","--verify",":"+name,check=False)
            actual = blob.text if not blob.code else None
            if "staged_blobs" not in payload or actual != payload["staged_blobs"].get(name):
                raise LibraryError("Recovery stopped: index contains external changes")
    for name in payload["paths"]:
        path = library.root / name
        if not path.resolve().is_relative_to(library.root.resolve()):
            raise LibraryError("Invalid recovery path")
        old = directory / "backup" / name
        actual = file_hash(path) if path.exists() else None
        previous = file_hash(old) if old.exists() else None
        if actual not in (previous, payload["after_hashes"][name]):
            raise LibraryError("Recovery stopped: files changed externally")
    for name in payload["paths"]:
        path = library.root / name
        if name in payload["existing"]:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name+".apium-restore")
            shutil.copyfile(directory / "backup" / name,temporary)
            with temporary.open("rb+") as stream:
                os.fsync(stream.fileno())
            os.replace(temporary,path)
        else:
            path.unlink(missing_ok=True)
        path.with_name(path.name + ".apium-tmp").unlink(missing_ok=True)
    if git_operation:
        index = service.backend.git_dir(library.root) / "index"
        original_index = directory / "backup" / ".apium-original-index"
        if original_index.exists():
            temporary_index = index.with_name("index.apium-recovery")
            temporary_index.write_bytes(original_index.read_bytes())
            os.replace(temporary_index,index)
    journal.unlink()
    shutil.rmtree(directory / "backup", ignore_errors=True)
    return True


def transactional(message, include_models=True, lazy_models=False):
    """Wrap legacy operations; nested calls reuse the same staged library."""
    def decorate(function):
        @wraps(function)
        def run(*args, **kwargs):
            if _transaction.get() is not None:
                return function(*args, **kwargs)
            try:
                library = config.get_library()
            except ValueError:
                # Standalone file helpers retain their existing atomic behavior.
                return function(*args, **kwargs)
            try:
                with LibraryTransaction(library, message, include_models=include_models, lazy_models=lazy_models):
                    # Remap explicit target paths, leaving import sources untouched.
                    import inspect
                    bound = inspect.signature(function).bind(*args,**kwargs)
                    targets = {"lib_path"}
                    if function.__name__ == "update_symbol_and_footprint_pins":
                        targets.add("footprint_path")
                    for name,value in list(bound.arguments.items()):
                        if name not in targets:
                            continue
                        path = Path(value).resolve()
                        if not path.is_relative_to(library.root):
                            raise LibraryValidationError("Target file is outside the active library")
                        bound.arguments[name] = config.get_library().root/path.relative_to(library.root)
                    result = function(*bound.args,**bound.kwargs)
                    if result is False or (isinstance(result, tuple) and result and result[0] is False):
                        raise _Rejected(result)
                    return result
            except _Rejected as rejected:
                return rejected.result
        return run
    return decorate


def stage_model(path):
    transaction = _transaction.get()
    if transaction is not None:
        transaction.materialize_model(path)


class _Rejected(Exception):
    def __init__(self, result):
        self.result = result
