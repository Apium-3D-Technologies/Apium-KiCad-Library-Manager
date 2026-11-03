"""Serialized, resumable integration in a detached worktree."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
import time

from .git_backend import GitError
from .git_service import GitService
from .library_transactions import RepositoryLock, state_dir, atomic_json, relocated, validate_assets
from .semantic_merge import merge_file, coupled_geometry_conflicts, apply_geometry_overrides, coupled_logo_conflicts
from .sexpr import parse
from .commit_messages import format_commit_message


class SyncCoordinator:
    def __init__(self, library):
        self.library = library
        self.service = GitService(library)
        self.backend = self.service.backend
        self.directory = state_dir(library)
        self.journal = self.directory / "sync.json"

    def pending(self):
        if not self.journal.exists():
            return None
        try:
            payload = json.loads(self.journal.read_text(encoding="utf-8"))
            if Path(payload["candidate"]).resolve() != (self.directory/"candidate").resolve():
                raise ValueError("Invalid integration checkout")
            if payload["phase"] not in ("preparing","conflicts","ready","installing","installed"):
                raise ValueError("Invalid integration phase")
            return payload
        except (ValueError,KeyError,TypeError,OSError):
            return {"phase":"recovery","invalid":True,"conflicts":[],"publish":False}

    def _ancestor(self, a, b):
        return self.backend.run(self.library.root, "merge-base", "--is-ancestor", a, b, check=False).code == 0

    def sync(self, publish=False, decisions=None, allow_install=True, interactive=False):
        self.interactive = interactive
        with RepositoryLock(self.library):
            self.service.preflight(allow_migration=True)
            pending = self.pending()
            if pending and pending.get("invalid"):
                raise GitError("recovery","The recovery journal is damaged; inspect it before continuing")
            if pending and pending.get("phase") == "installing":
                raise GitError("recovery", "An interrupted update needs recovery")
            return self._sync(publish, decisions or {}, allow_install)

    def _sync(self, publish, decisions, allow_install):
        root, settings = self.library.root, self.library.git
        pending = self.pending()
        start = self.backend.head(root)
        for attempt in range(3):
            remote_ref = f"refs/remotes/{settings.remote}/{settings.branch}"
            self.backend.run(root, "fetch", "--no-tags", settings.remote,
                             f"refs/heads/{settings.branch}:{remote_ref}", network=True,interactive=self.interactive)
            remote = self.backend.run(root, "rev-parse", remote_ref).text
            observed = self.directory / "remote.json"
            last = json.loads(observed.read_text()).get("head") if observed.exists() else None
            if last and not self._ancestor(last, remote):
                raise GitError("remote_rewrite", "Remote history changed; automatic synchronization is paused")
            atomic_json(observed, {"head": remote})
            if not allow_install and pending is None:
                # An unsaved GUI draft is not a Git conflict. Do not create a
                # journal which would prevent that draft from being saved.
                return {"state":"waiting", "conflicts":[]}
            if pending and pending["start"] != start:
                raise GitError("external_changes", "Local history changed while conflict resolution was pending")
            if pending and pending["remote"] != remote:
                decisions = {}
            base_result = self.backend.run(root, "merge-base", start, remote, check=False)
            if base_result.code:
                raise GitError("history", "Local and remote histories have no common base")
            base = base_result.text
            if self.backend.run(root, "rev-list", "--merges", f"{base}..{start}").text:
                raise GitError("history", "Local merge commits require manual synchronization")
            if pending is None and base == remote:
                # Local history already includes the remote. No checkout, model
                # hydration or library installation is needed for a push/no-op.
                self.service.preflight()
                if self.backend.head(root) != start:
                    raise GitError('external_changes', 'Local history changed during synchronization')
                if publish and start != remote:
                    try:
                        self.backend.run(root, 'push', settings.remote, f'HEAD:refs/heads/{settings.branch}', network=True, interactive=self.interactive)
                    except GitError as error:
                        if error.kind == 'remote_advanced' and attempt < 2:
                            continue
                        raise
                ahead = 0 if publish else int(self.backend.run(root, 'rev-list', '--count', f'{remote}..HEAD').text)
                return {'state': 'local' if ahead else 'current', 'ahead': ahead, 'conflicts': [], 'changed': False}
            candidate = self.directory / "candidate"
            self._remove_candidate(candidate)
            candidate_base = start if base == remote else remote
            self.backend.run(root, "worktree", "add", "--detach", candidate, candidate_base, env={"GIT_LFS_SKIP_SMUDGE": "1"})
            candidate_library = relocated(self.library, candidate)
            payload = {"phase": "preparing", "start": start, "remote": remote,
                       "publish": publish or bool(pending and pending.get("publish")), "decisions": decisions,
                       "candidate": str(candidate), "conflicts": []}
            atomic_json(self.journal, payload)
            local_commits = [] if base == remote else self.backend.run(root, "rev-list", "--reverse", f"{base}..{start}").text.splitlines()
            for commit in local_commits:
                parent = self.backend.run(root, "rev-parse", commit + "^").text
                target = self.backend.head(candidate)
                files = sorted(set(self.backend.tracked(root,parent)) | set(self.backend.tracked(root,commit)) | set(self.backend.tracked(root,target)))
                local_author = self.backend.run(root, "show", "-s", "--format=%an", commit).text
                conflicts, updates = [], {}
                trees = [{name:data for name in files if (data := self.backend.blob(root,revision,name)) is not None} for revision in (parent,commit,target)]
                symbol_path = self.library.symbols.relative_to(root).as_posix()
                authors = (local_author,self._authors(base,remote,symbol_path))
                forced,geometry,group_conflicts = coupled_geometry_conflicts(trees,symbol_path,authors,decisions)
                logo_forced, logo_blocked, logo_conflicts = coupled_logo_conflicts(trees, authors, decisions)
                forced.update(logo_forced)
                conflicts.extend(c.to_dict() for c in logo_conflicts)
                grouped_names = {c.part for c in group_conflicts} | {parse(value[0]).value() for value in geometry.values()}
                for conflict in group_conflicts:
                    conflict.remote_author = self._authors(base,remote,None)
                conflicts.extend(c.to_dict() for c in group_conflicts)
                for name in files:
                    before,ours,theirs = (tree.get(name) for tree in trees)
                    if name in forced:
                        updates[name] = forced[name]
                        continue
                    if name in logo_blocked:
                        continue
                    if before == ours:
                        continue
                    authors = (local_author, self._authors(base, remote, name))
                    result, found = merge_file(before,ours,theirs,name,authors,decisions)
                    found = [c for c in found if not (c.part in grouped_names and (c.kind == "geometry" or c.field == "Footprint"))]
                    for conflict in found:
                        if conflict.kind == "property":
                            conflict.remote_author = self._field_authors(base,remote,name,conflict.part,conflict.field)
                    if name == symbol_path and geometry and result is not None:
                        result = apply_geometry_overrides(result.decode("utf-8"),geometry).encode("utf-8")
                    conflicts.extend(c.to_dict() for c in found)
                    updates[name] = result
                if conflicts:
                    payload.update(phase="conflicts", conflicts=conflicts)
                    atomic_json(self.journal,payload)
                    return {"state":"conflicts", "conflicts":conflicts}
                for name, data in updates.items():
                    path = candidate / name
                    if not path.resolve().is_relative_to(candidate.resolve()) or path.is_symlink():
                        raise GitError("layout", "Unsafe repository path")
                    if data is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.parent.mkdir(parents=True,exist_ok=True)
                        path.write_bytes(data)
                if updates:
                    self.backend.run(candidate,"add","--",*updates)
                if self.backend.run(candidate,"diff","--cached","--quiet",check=False).code:
                    author = self.backend.run(root,"show","-s","--format=%an <%ae>",commit).text
                    date = self.backend.run(root,"show","-s","--format=%aI",commit).text
                    message = self.backend.run(root,"show","-s","--format=%B",commit).text
                    self.backend.run(candidate,"commit","--author",author,"-m",format_commit_message(message),env={"GIT_AUTHOR_DATE":date})
                self._hydrate(candidate_library)
                validate_assets(candidate_library)
            self._hydrate(candidate_library)
            validate_assets(candidate_library)
            if not allow_install:
                payload.update(phase="ready", target=self.backend.head(candidate))
                atomic_json(self.journal,payload)
                return {"state":"waiting", "conflicts":[]}
            self.service.preflight()
            if self.backend.head(root) != start:
                raise GitError("external_changes","Local history changed during synchronization")
            target = self.backend.head(candidate)
            payload.update(phase="installing",target=target)
            atomic_json(self.journal,payload)
            # --keep refuses changes which would overwrite local work.
            if target != start:
                self.backend.run(root,"reset","--keep",target,env={"GIT_LFS_SKIP_SMUDGE":"1"})
                if self.service.lfs_needed():
                    self.backend.run(root,"lfs","checkout")
                validate_assets(self.library)
            payload.update(phase="installed")
            atomic_json(self.journal,payload)
            publish = payload["publish"]
            if publish:
                try:
                    self.backend.run(root,"push",settings.remote,f"HEAD:refs/heads/{settings.branch}",network=True,interactive=self.interactive)
                except GitError as error:
                    if error.kind == "remote_advanced" and attempt < 2:
                        self.journal.unlink()
                        pending = None
                        start = self.backend.head(root)
                        continue
                    # Installed commits are safe locally; this isn't a pending merge.
                    self.journal.unlink()
                    self._remove_candidate(candidate)
                    raise
            self.journal.unlink()
            self._remove_candidate(candidate)
            ahead = "0" if publish else self.backend.run(root,"rev-list","--count",f"{remote}..HEAD").text
            return {"state":"current" if publish or ahead == "0" else "local", "ahead":int(ahead), "conflicts":[], "changed":target != start}
        raise GitError("remote_advanced","Remote kept changing; try synchronization again later")

    def _authors(self, base, remote, path):
        args = ["log",f"{base}..{remote}","--format=%an"]
        if path:
            args.extend(("--",path))
        names = self.backend.run(self.library.root,*args).text.splitlines()
        return ", ".join(dict.fromkeys(names)) or "Unknown author"

    def _field_authors(self,base,remote,path,part,field):
        from .sexpr import symbol_records
        commits = self.backend.run(self.library.root,"rev-list",f"{base}..{remote}","--",path).text.splitlines()
        authors = []
        for commit in commits:
            versions = []
            for revision in (commit+"^",commit):
                data = self.backend.blob(self.library.root,revision,path)
                if data is None:
                    versions.append(None)
                else:
                    records = symbol_records(data.decode("utf-8"))
                    record = next((p for p in records if p["name"] == part),None)
                    versions.append(record["properties"].get(field) if record else None)
            if versions[0] != versions[1]:
                authors.append(self.backend.run(self.library.root,"show","-s","--format=%an",commit).text)
        return ", ".join(dict.fromkeys(authors)) or "Unknown author"

    def _hydrate(self, library):
        service = GitService(library)
        if service.lfs_needed():
            service.check_lfs(hydrate=True,interactive=getattr(self,"interactive",False))

    def _remove_candidate(self, candidate):
        if candidate.resolve() != (self.directory/"candidate").resolve():
            raise GitError("recovery","Unsafe repository path")
        if candidate.exists():
            result = self.backend.run(self.library.root,"worktree","remove","--force",candidate,check=False)
            if result.code:
                raise GitError("cleanup","Temporary integration checkout could not be removed",result.stderr)

    def abort(self):
        with RepositoryLock(self.library):
            pending = self.pending()
            if not pending:
                return
            if pending.get("invalid"):
                raise GitError("recovery","The recovery journal is damaged; inspect it before continuing")
            if pending["phase"] in ("installing", "installed"):
                raise GitError("recovery","The update was applied or interrupted; recover it first")
            if self.backend.head(self.library.root) != pending["start"]:
                raise GitError("external_changes","Local history changed; inspect the operation before aborting")
            self._remove_candidate(Path(pending["candidate"]))
            self.journal.unlink()

    def recover(self):
        with RepositoryLock(self.library):
            pending = self.pending()
            if not pending:
                return
            if pending.get("invalid"):
                raise GitError("recovery","The recovery journal is damaged; inspect it before continuing")
            current = self.backend.head(self.library.root)
            if pending["phase"] == "installed" or (pending["phase"] == "installing" and current == pending.get("target")):
                self.service.check_lfs(hydrate=True)
                validate_assets(self.library)
                self.service.preflight()
                self._remove_candidate(Path(pending["candidate"]))
                self.journal.unlink()
            elif pending["phase"] == "installing" and current == pending["start"]:
                self.backend.clean(self.library.root,self.library.git.branch)
                self._remove_candidate(Path(pending["candidate"]))
                self.journal.unlink()
            else:
                raise GitError("recovery","Resume or abort the pending conflict resolution")
