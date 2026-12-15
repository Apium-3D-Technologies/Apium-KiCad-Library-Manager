"""Two-client integration and injected failures for optional Git libraries."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

from apium_lib import config
from apium_lib.git_backend import GitBackend, GitError, redact
from apium_lib.git_service import GitService, validate_remote_url
from apium_lib.library_transactions import LibraryTransaction, state_dir, fingerprint, recover
from apium_lib.library_transactions import release_stale_lock
from apium_lib.library_ops import update_symbol_properties, save_part, remove_part, parse_symbols_from_library
from apium_lib.semantic_merge import merge_file
from apium_lib.sexpr import parse, set_properties, ensure_part_ids, symbol_records
from apium_lib.sync_service import SyncCoordinator
from apium_lib.pin_modes import symbol_snapshot
from apium_lib.library_ops import update_symbol_pin_modes
from apium_lib.commit_messages import FOOTER

SYMBOL = '(kicad_symbol_lib (version 20251024) (generator "test")\n (symbol "R" (property "Value" "10k") (property "MPN" "ABC") (property "Footprint" "Test:R") (future_field "preserved") (symbol "R_1_1" (pin passive line (at 0 0 0) (length 2.54) (name "A") (number "1")))))'
FOOTPRINT = '(footprint "R" (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))'


class GitIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.env = patch.dict(os.environ,{"APIUM_MANAGER_STATE_ROOT":str(self.base/"state"),"GIT_CONFIG_GLOBAL":os.devnull,"GIT_CONFIG_NOSYSTEM":"1"})
        self.env.start()
        self.old = config._selected
        self.backend = GitBackend()
        self.root = self.base/"first"
        (self.root/"symbols").mkdir(parents=True)
        (self.root/"footprints/Test.pretty").mkdir(parents=True)
        (self.root/"symbols/Test.kicad_sym").write_text(SYMBOL,encoding="utf-8")
        (self.root/"footprints/Test.pretty/R.kicad_mod").write_text(FOOTPRINT,encoding="utf-8")
        self.local = config.LibraryPaths.discover(self.root)
        config.set_active_library(self.local)

    def tearDown(self):
        config.set_active_library(self.old)
        self.env.stop()
        self.temp.cleanup()

    def configure(self,library=None,name="Julian"):
        library = library or self.local
        return GitService(replace(library,git=config.GitSettings(enabled=True,author_name=name,author_email=name.lower()+"@example.com",sync_mode="manual"))).configure()

    def clients(self):
        first = self.configure()
        remote = self.base/"remote.git"
        self.backend.run(self.base,"init","--bare",remote)
        self.backend.run(first.root,"remote","add","origin",remote)
        self.backend.run(first.root,"push","-u","origin",first.git.branch)
        second_root = self.base/"second"
        self.backend.run(self.base,"clone",remote,second_root)
        second = self.configure(config.LibraryPaths.discover(second_root),"John Doe")
        return first,second,remote

    def edit(self,library,values):
        with config.library_scope(library):
            self.assertTrue(update_symbol_properties(library.symbols,"R",values))

    def assert_manager_messages(self, library):
        messages = self.backend.run(library.root, "log", "--format=%B%x1e").text.split("\x1e")
        for message in filter(None, (part.strip() for part in messages)):
            self.assertTrue(message.startswith("aklm: "), message)
            self.assertEqual(message.splitlines()[-1], FOOTER)
            self.assertEqual(message.count(FOOTER), 1)

    def test_initialization_and_property_commits_use_manager_format(self):
        library = self.configure()
        self.assert_manager_messages(library)
        self.edit(library, {"Value": "22k"})
        self.assert_manager_messages(library)
        message = self.backend.run(library.root, "log", "-1", "--format=%B").text
        self.assertTrue(message.startswith("aklm: Update part properties\n"))
        self.assertIn("Apium-Operation: ", message)

    def test_pin_mode_commit_changes_only_type_atom(self):
        library = self.configure()
        original = library.symbols.read_bytes()
        snapshot = symbol_snapshot(original, "R")
        head = self.backend.head(library.root)
        with patch("apium_lib.library_transactions.ensure_part_ids", side_effect=AssertionError("unexpected ID normalization")):
            update_symbol_pin_modes(library, "R", {snapshot.pins[0].identity: "input"}, snapshot.file_hash)
        self.assertEqual(library.symbols.read_bytes(), original.replace(b"(pin passive line", b"(pin input line"))
        self.assertNotEqual(self.backend.head(library.root), head)
        self.assertFalse(self.backend.run(library.root, "status", "--porcelain").text)

    def test_legacy_settings_keep_git_disabled(self):
        data = self.local.to_dict()
        del data["git"]
        self.assertFalse(config.LibraryPaths.from_dict(data).git.enabled)
        store = config.SettingsStore(self.base/"settings.json")
        configured = self.configure()
        store.save(config.AppSettings(libraries=[configured]))
        self.assertEqual(store.load().libraries[0].git,configured.git)

    def test_action_availability_tracks_unpublished_commits(self):
        first,second,remote = self.clients()
        service = GitService(first)
        self.assertTrue(service.action_availability()["pull"])
        self.assertFalse(service.action_availability()["push"])
        self.edit(first,{"Value":"22k"})
        self.assertTrue(service.action_availability()["push"])
        SyncCoordinator(first).sync(True)
        self.assertFalse(service.action_availability()["push"])
        SyncCoordinator(second).sync(False)
        self.edit(second,{"Value":"47k"})
        SyncCoordinator(second).sync(True)
        self.backend.run(first.root,"fetch","origin")
        self.assertFalse(service.action_availability()["push"])
        self.assertTrue(service.action_availability()["pull"])
        foreign = first.root/"notes.txt"
        foreign.write_text("external change")
        with self.assertRaises(GitError):
            service.action_availability()

    def test_remote_check_detects_updates_without_installing_or_publishing(self):
        first, second, remote = self.clients()
        self.edit(second, {"Value": "47k"})
        SyncCoordinator(second).sync(True)
        self.edit(first, {"MPN": "LOCAL"})
        original_head = self.backend.head(first.root)
        original_files = first.symbols.read_bytes()
        available = GitService(first).action_availability(fetch_remote=True)
        self.assertTrue(available["remote_checked"])
        self.assertEqual((available["ahead"], available["behind"]), (1, 1))
        self.assertEqual(self.backend.head(first.root), original_head)
        self.assertEqual(first.symbols.read_bytes(), original_files)
        remote_head = self.backend.run(self.base, "--git-dir", remote, "rev-parse", "HEAD").text
        self.assertNotEqual(remote_head, original_head)

    def test_failed_remote_check_retains_unpublished_commit_count(self):
        first, second, remote = self.clients()
        self.edit(first, {"Value": "22k"})
        service = GitService(first)
        original_run = service.backend.run
        def run(root, *args, **kwargs):
            if args[0] == "fetch":
                raise GitError("network", "Remote unavailable; local changes are saved.")
            return original_run(root, *args, **kwargs)
        with patch.object(service.backend, "run", side_effect=run):
            available = service.action_availability(fetch_remote=True)
        self.assertTrue(available["push"])
        self.assertEqual(available["ahead"], 1)
        self.assertFalse(available["remote_checked"])
        self.assertTrue(available["remote_error"])

    def test_lossless_properties_with_empty_values_and_escaped_quotes(self):
        text = set_properties(SYMBOL,"R",{"Value":'"quoted" (Ω)',"MPN":""})
        record = symbol_records(text)[0]
        self.assertEqual(record["properties"]["Value"],'"quoted" (Ω)')
        self.assertEqual(record["properties"]["MPN"],"")
        self.assertIn('(future_field "preserved")',text)
        for invalid in ('(x', '(x "unterminated)', '(x))', '(x) garbage'):
            with self.assertRaises(ValueError): parse(invalid)

    def test_stable_migration_and_single_commit_per_edit(self):
        configured = self.configure()
        count = self.backend.run(configured.root,"rev-list","--count","HEAD").text
        self.assertEqual(count,"2")
        identifier = symbol_records(configured.symbols.read_text())[0]["properties"]["ApiumPartId"]
        self.edit(configured,{"Value":"22k"})
        self.assertEqual(self.backend.run(configured.root,"rev-list","--count","HEAD").text,"3")
        self.assertEqual(symbol_records(configured.symbols.read_text())[0]["properties"]["ApiumPartId"],identifier)
        self.edit(configured,{"Value":"22k"})
        self.assertEqual(self.backend.run(configured.root,"rev-list","--count","HEAD").text,"3")
        self.assertEqual(ensure_part_ids(SYMBOL,"symbols/Test.kicad_sym"),ensure_part_ids(SYMBOL,"symbols/Test.kicad_sym"))

    def test_staging_failure_keeps_original_files(self):
        before = fingerprint(self.local)
        with self.assertRaises(RuntimeError):
            with LibraryTransaction(self.local,"fix: Test rollback") as operation:
                operation.staged.symbols.write_text("invalid")
                raise RuntimeError("injected")
        self.assertEqual(fingerprint(self.local),before)

    def test_property_save_does_not_copy_or_hash_model_contents(self):
        self.local.models.mkdir()
        model = self.local.models/"large.step"
        model.write_bytes(b"model data"*10000)
        from apium_lib.library_transactions import file_hash
        original_copy = shutil.copy2
        with patch("apium_lib.library_transactions.file_hash",wraps=file_hash) as hashes, patch("apium_lib.library_transactions.shutil.copy2",wraps=original_copy) as copies:
            self.assertTrue(save_part("R",{"Value":"22k","Footprint":"Test:R"}))
        self.assertNotIn(model,[call.args[0] for call in hashes.call_args_list])
        self.assertNotIn(model,[call.args[0] for call in copies.call_args_list])
        self.assertEqual(model.read_bytes(),b"model data"*10000)

    def test_invalid_result_is_not_applied(self):
        before = self.local.symbols.read_bytes()
        with self.assertRaises(ValueError):
            with LibraryTransaction(self.local,"fix: Test validation") as operation:
                operation.staged.symbols.write_text("(invalid)")
        self.assertEqual(self.local.symbols.read_bytes(),before)

    def test_import_transaction_does_not_copy_or_hash_unrelated_models(self):
        self.local.models.mkdir()
        model = self.local.models / 'unrelated.step'
        model.write_bytes(b'large unchanged model')
        from apium_lib.library_transactions import file_hash
        original_copy = shutil.copy2
        with patch('apium_lib.library_transactions.file_hash', wraps=file_hash) as hashes, \
             patch('apium_lib.library_transactions.shutil.copy2', wraps=original_copy) as copies:
            with LibraryTransaction(self.local, 'feat: Import', lazy_models=True) as transaction:
                self.assertFalse(transaction.staged.models.exists())
                transaction.staged.models.mkdir()
                (transaction.staged.models / 'new.step').write_bytes(b'new model')
                transaction.staged.symbols.write_text(set_properties(transaction.staged.symbols.read_text(), 'R', {'Value': '22k'}))
        self.assertNotIn(model, [call.args[0] for call in hashes.call_args_list])
        self.assertNotIn(model, [call.args[0] for call in copies.call_args_list])
        self.assertEqual(model.read_bytes(), b'large unchanged model')
        self.assertEqual((self.local.models/'new.step').read_bytes(), b'new model')
        self.assertFalse((state_dir(self.local)/'backup').exists())

    def test_lazy_import_preserves_existing_model_on_name_collision(self):
        from apium_lib.library_ops import copy_3d_model
        self.local.models.mkdir()
        target = self.local.models / 'R.step'
        target.write_bytes(b'original')
        source = self.base / 'download'
        source.mkdir()
        (source/'R.step').write_bytes(b'replacement')
        with LibraryTransaction(self.local, 'feat: Import', lazy_models=True):
            self.assertTrue(copy_3d_model(source, config.get_library().models, 'R'))
        self.assertEqual(target.read_bytes(), b'original')

    def test_lazy_import_detects_external_model_edits(self):
        self.local.models.mkdir()
        target = self.local.models/'R.step'
        target.write_bytes(b'original')
        original = self.local.symbols.read_bytes()
        with self.assertRaises(RuntimeError):
            with LibraryTransaction(self.local, 'feat: Import', lazy_models=True) as operation:
                operation.staged.symbols.write_text(set_properties(operation.staged.symbols.read_text(), 'R', {'Value': '22k'}))
                target.write_bytes(b'external change')
        self.assertEqual(self.local.symbols.read_bytes(), original)
        self.assertEqual(target.read_bytes(), b'external change')

    def test_bulk_part_ids_parse_once_and_preserve_existing_ids(self):
        from apium_lib import sexpr
        text = SYMBOL[:-1] + '(symbol "Other" (property "ApiumPartId" "preserved")))'
        with patch('apium_lib.sexpr.parse', wraps=sexpr.parse) as parser:
            updated = ensure_part_ids(text, 'symbols/Test.kicad_sym')
        self.assertEqual(parser.call_count, 1)
        records = {item['name']: item for item in symbol_records(updated)}
        self.assertEqual(records['Other']['properties']['ApiumPartId'], 'preserved')
        self.assertEqual(ensure_part_ids(updated, 'symbols/Test.kicad_sym'), updated)
        self.assertEqual(ensure_part_ids(text, 'symbols/Test.kicad_sym'), updated)

    def test_commit_failure_restores_files_and_index(self):
        configured = self.configure()
        before = configured.symbols.read_bytes()
        with patch.object(GitService,"commit",side_effect=RuntimeError("injected commit failure")):
            with self.assertRaises(RuntimeError): self.edit(configured,{"Value":"22k"})
        self.assertEqual(configured.symbols.read_bytes(),before)
        self.backend.clean(configured.root,configured.git.branch)
        self.assertFalse((state_dir(configured)/"transaction.json").exists())

    def test_external_changes_and_branch_changes_block_commits(self):
        configured = self.configure()
        unrelated = configured.root/"unrelated.txt"
        unrelated.write_text("external")
        with self.assertRaises(GitError): self.edit(configured,{"Value":"22k"})
        self.assertNotIn("22k",configured.symbols.read_text())
        unrelated.unlink()
        self.backend.run(configured.root,"checkout","-b","external")
        with self.assertRaises(GitError): self.edit(configured,{"Value":"22k"})

    def test_missing_git_and_remote_validation(self):
        with self.assertRaises(GitError) as error: GitBackend("apium-nonexistent-git").capabilities(self.root)
        self.assertEqual(error.exception.kind,"missing_git")
        for url in ("https://example.com/team/library.git","ssh://git@example.com/team/library.git","git@example.com:team/library.git"):
            self.assertEqual(validate_remote_url(url),url)
        for url in ("file:///repo","https://secret:token@example.com/repo","--upload-pack=anything","http://example.com/repo"):
            with self.assertRaises(ValueError): validate_remote_url(url)
        self.assertNotIn("secret",redact("https://secret:token@example.com/repo"))

    def test_independent_properties_merge_and_keep_authors(self):
        first,second,_ = self.clients()
        self.edit(first,{"Value":"22k"})
        self.edit(second,{"MPN":"NewMPN"})
        SyncCoordinator(second).sync(publish=True)
        result = SyncCoordinator(first).sync(publish=True)
        self.assertEqual(result["state"],"current")
        props = symbol_records(first.symbols.read_text())[0]["properties"]
        self.assertEqual(props["Value"],"22k")
        self.assertEqual(props["MPN"],"NewMPN")
        authors = self.backend.run(first.root,"log","-2","--format=%an").text
        self.assertIn("John Doe",authors)
        self.assertIn("Julian",authors)
        self.assertFalse(self.backend.run(first.root,"rev-list","--merges","HEAD").text)
        self.assert_manager_messages(first)

    def test_sync_formats_legacy_messages_and_preserves_body_and_author(self):
        first, second, _ = self.clients()
        text = set_properties(first.symbols.read_text(encoding="utf-8"), "R", {"Value": "22k"})
        first.symbols.write_text(text, encoding="utf-8")
        self.backend.run(first.root, "add", "--", first.symbols.relative_to(first.root).as_posix())
        self.backend.run(first.root, "commit", "-m", "fix: Legacy property update", "-m",
                         "Keep this existing explanation.\n\nApium-Operation: legacy-identity")
        identity = self.backend.run(first.root, "show", "-s", "--format=%an <%ae>%n%aI", "HEAD").text
        self.edit(second, {"MPN": "Remote MPN"})
        SyncCoordinator(second).sync(publish=True)
        self.assertEqual(SyncCoordinator(first).sync(publish=True)["state"], "current")
        self.assert_manager_messages(first)
        message = self.backend.run(first.root, "log", "-1", "--format=%B").text
        self.assertTrue(message.startswith("aklm: Legacy property update\n"))
        self.assertIn("Keep this existing explanation.", message)
        self.assertIn("Apium-Operation: legacy-identity", message)
        self.assertEqual(self.backend.run(first.root, "show", "-s", "--format=%an <%ae>%n%aI", "HEAD").text, identity)

    def test_conflict_defer_resume_and_remote_choice(self):
        first,second,_ = self.clients()
        self.edit(first,{"Value":"22k"})
        self.edit(second,{"Value":"47k"})
        SyncCoordinator(second).sync(publish=True)
        coordinator = SyncCoordinator(first)
        before = first.symbols.read_bytes()
        result = coordinator.sync(publish=True)
        self.assertEqual(result["state"],"conflicts")
        self.assertEqual(first.symbols.read_bytes(),before)
        self.assertEqual(result["conflicts"][0]["remote_author"],"John Doe")
        with self.assertRaises(RuntimeError): self.edit(first,{"MPN":"Blocked"})
        decisions = {c["id"]:"remote" for c in result["conflicts"]}
        result = SyncCoordinator(first).sync(publish=True,decisions=decisions)
        self.assertEqual(result["state"],"current")
        self.assertEqual(symbol_records(first.symbols.read_text())[0]["properties"]["Value"],"47k")

    def test_abort_preserves_original_local_commits(self):
        first,second,_ = self.clients()
        self.edit(first,{"Value":"22k"})
        head = self.backend.head(first.root)
        self.edit(second,{"Value":"47k"})
        SyncCoordinator(second).sync(publish=True)
        coordinator = SyncCoordinator(first)
        coordinator.sync()
        coordinator.abort()
        self.assertEqual(self.backend.head(first.root),head)
        self.assertFalse(coordinator.pending())

    def test_pull_does_not_publish_and_push_keeps_commit_id(self):
        first,second,remote = self.clients()
        self.edit(first,{"Value":"22k"})
        head = self.backend.head(first.root)
        result = SyncCoordinator(first).sync()
        self.assertEqual(result["state"],"local")
        self.assertEqual(self.backend.head(first.root),head)
        self.assertNotEqual(self.backend.head(remote),head)
        SyncCoordinator(first).sync(publish=True)
        self.assertEqual(self.backend.head(remote),head)
        SyncCoordinator(second).sync()
        self.assertEqual(self.backend.head(second.root),head)

    def test_waiting_for_form_does_not_modify_active_library(self):
        first,second,_ = self.clients()
        self.edit(second,{"Value":"47k"})
        SyncCoordinator(second).sync(publish=True)
        before = first.symbols.read_bytes()
        self.assertEqual(SyncCoordinator(first).sync(allow_install=False)["state"],"waiting")
        self.assertEqual(first.symbols.read_bytes(),before)
        self.assertEqual(SyncCoordinator(first).sync()["state"],"current")

    def test_delete_keeps_shared_footprint(self):
        self.local.symbols.write_text(SYMBOL[:-1] + '(symbol "Other" (property "Footprint" "Test:R")))')
        self.assertTrue(remove_part(parse_symbols_from_library(self.local.symbols)[0]))
        self.assertTrue((self.local.footprints/"R.kicad_mod").exists())

    def test_delete_stages_only_the_removed_model(self):
        self.local.models.mkdir()
        target = self.local.models/'R.step'
        target.write_bytes(b'model')
        unrelated = self.local.models/'Other.step'
        unrelated.write_bytes(b'unrelated model' * 10000)
        footprint = self.local.footprints/'R.kicad_mod'
        footprint.write_text(FOOTPRINT[:-1] + '(model "${'+self.local.model_variable+'}/3dmodels/R.step"))')
        from apium_lib.library_transactions import file_hash
        with patch('apium_lib.library_transactions.file_hash', wraps=file_hash) as hashes, \
             patch('apium_lib.library_transactions.shutil.copy2', wraps=shutil.copy2) as copies:
            self.assertTrue(remove_part(parse_symbols_from_library(self.local.symbols)[0]))
        self.assertFalse(target.exists())
        self.assertTrue(unrelated.exists())
        self.assertNotIn(unrelated, [call.args[0] for call in hashes.call_args_list])
        self.assertNotIn(unrelated, [call.args[0] for call in copies.call_args_list])

    def test_reconfigure_existing_ids_does_not_stage_library(self):
        library = self.configure()
        with patch('apium_lib.git_service.LibraryTransaction') as transaction:
            GitService(library).configure()
        transaction.assert_not_called()

    def test_noop_sync_does_not_create_worktree_or_modify_files(self):
        first, _, _ = self.clients()
        coordinator = SyncCoordinator(first)
        with patch.object(coordinator.backend, 'run', wraps=coordinator.backend.run) as run:
            result = coordinator.sync()
        self.assertFalse(result['changed'])
        self.assertFalse(any(call.args[1:3] == ('worktree', 'add') for call in run.call_args_list))
        self.assertFalse(coordinator.journal.exists())

    def test_conflicting_models_require_whole_file_choice(self):
        _,conflicts = merge_file(b"base",b"local",b"remote","3dmodels/part.step",("Julian","John"))
        self.assertEqual(len(conflicts),1)
        data,conflicts = merge_file(b"base",b"local",b"remote","3dmodels/part.step",decisions={conflicts[0].id:"remote"})
        self.assertEqual(data,b"remote")
        self.assertFalse(conflicts)

    def test_new_properties_merge_without_geometry_conflict(self):
        base = ensure_part_ids(SYMBOL,"symbols/Test.kicad_sym")
        local = set_properties(base,"R",{"Manufacturer":"A"})
        remote = set_properties(base,"R",{"Odoo-ID":"B"})
        merged,conflicts = merge_file(base.encode(),local.encode(),remote.encode(),"symbols/Test.kicad_sym")
        self.assertFalse(conflicts)
        props = symbol_records(merged.decode())[0]["properties"]
        self.assertEqual(props["Manufacturer"],"A")
        self.assertEqual(props["Odoo-ID"],"B")

    def test_unknown_library_fields_are_retained_when_both_sides_edit(self):
        base=ensure_part_ids(SYMBOL,"symbols/Test.kicad_sym")
        local=set_properties(base,"R",{"Value":"22k"}).replace('(generator "test")','(generator "test") (future_header "retained")')
        remote=set_properties(base,"R",{"MPN":"Remote"})
        result,conflicts=merge_file(base.encode(),local.encode(),remote.encode(),"symbols/Test.kicad_sym")
        self.assertFalse(conflicts)
        self.assertIn(b'(future_header "retained")',result)

    def test_damaged_sync_journal_fails_closed(self):
        directory=state_dir(self.local)
        directory.mkdir(parents=True)
        (directory/"sync.json").write_text("{broken")
        self.assertTrue(SyncCoordinator(self.local).pending()["invalid"])
        with self.assertRaises(RuntimeError):self.edit(self.local,{"Value":"22k"})

    def test_coupled_pin_and_pad_changes_require_one_geometry_decision(self):
        first,second,_ = self.clients()
        with LibraryTransaction(first,"fix: Rename pin") as transaction:
            path = transaction.staged.symbols
            path.write_text(path.read_text().replace('(name "A")','(name "B")'))
        with LibraryTransaction(second,"fix: Move pad") as transaction:
            path = transaction.staged.footprints/"R.kicad_mod"
            path.write_text(path.read_text().replace('(at 0 0)','(at 2 0)'))
        SyncCoordinator(second).sync(publish=True)
        result = SyncCoordinator(first).sync()
        self.assertEqual(result["state"],"conflicts")
        self.assertTrue(any(c["field"] == "Pin, pad and model geometry" for c in result["conflicts"]))
        SyncCoordinator(first).sync(decisions={c["id"]:"remote" for c in result["conflicts"]})
        self.assertIn('(name "A")',first.symbols.read_text())
        self.assertIn('(at 2 0)',(first.footprints/"R.kicad_mod").read_text())

    def test_remote_rewrite_is_not_automatically_accepted(self):
        first,second,_ = self.clients()
        SyncCoordinator(first).sync()
        self.edit(second,{"Value":"47k"})
        SyncCoordinator(second).sync(publish=True)
        SyncCoordinator(first).sync()
        old = self.backend.run(second.root,"rev-parse","HEAD^").text
        self.backend.run(second.root,"push","--force","origin",old+":refs/heads/"+second.git.branch)
        with self.assertRaises(GitError): SyncCoordinator(first).sync()
        self.assertEqual(symbol_records(first.symbols.read_text())[0]["properties"]["Value"],"47k")

    def test_deleted_remote_branch_preserves_local_data(self):
        first,_,remote = self.clients()
        self.backend.run(remote,"update-ref","-d","refs/heads/"+first.git.branch)
        before = first.symbols.read_bytes()
        with self.assertRaises(GitError) as error: SyncCoordinator(first).sync()
        self.assertEqual(error.exception.kind,"branch")
        self.assertEqual(first.symbols.read_bytes(),before)

    def test_initial_setup_does_not_commit_an_existing_index(self):
        self.backend.run(self.root,"init")
        foreign = self.root/"notes.txt"
        foreign.write_text("external staging")
        self.backend.run(self.root,"add","--","notes.txt")
        library = replace(self.local,git=config.GitSettings(enabled=True,author_name="J",author_email="j@example.com"))
        with self.assertRaises(GitError) as caught:
            GitService(library).configure()
        self.assertEqual(caught.exception.kind,"external_changes")
        self.assertEqual(self.backend.run(self.root,"diff","--cached","--name-only").text,"notes.txt")
        self.assertNotEqual(self.backend.run(self.root,"rev-parse","--verify","HEAD",check=False).code,0)

    def test_targeted_commit_preserves_a_concurrently_staged_file(self):
        configured = self.configure()
        foreign = configured.root/"notes.txt"
        foreign.write_text("external staging")
        self.backend.run(configured.root,"add","--","notes.txt")
        configured.symbols.write_text(set_properties(configured.symbols.read_text(),"R",{"Value":"22k"}),encoding="utf-8")
        GitService(configured).commit([configured.symbols.relative_to(configured.root).as_posix()],"fix: Update part value","test-concurrent-staging")
        self.assertEqual(self.backend.run(configured.root,"diff","--cached","--name-only").text,"notes.txt")
        self.assertNotEqual(self.backend.run(configured.root,"cat-file","-e","HEAD:notes.txt",check=False).code,0)
        self.assertIn('"22k"',configured.symbols.read_text())

    def test_staged_foreign_file_is_never_committed(self):
        configured = self.configure()
        external = configured.root/"foreign.txt"
        external.write_text("Keep me")
        self.backend.run(configured.root,"add","--",external.name)
        before = self.backend.head(configured.root)
        with self.assertRaises(GitError): self.edit(configured,{"Value":"22k"})
        self.assertEqual(self.backend.head(configured.root),before)
        self.assertEqual(self.backend.run(configured.root,"show",":foreign.txt").text,"Keep me")

    def test_missing_lfs_is_reported_separately(self):
        configured = self.configure()
        service = GitService(configured)
        with patch.object(service,"lfs_needed",return_value=True),patch.object(service.backend,"capabilities",return_value={"git":"git","lfs":""}):
            with self.assertRaises(GitError) as error: service.check_lfs()
        self.assertEqual(error.exception.kind,"missing_lfs")

    def test_batch_reads_binary_and_missing_files_across_revisions(self):
        library = self.configure()
        before = self.backend.head(library.root)
        name = "binary file.dat"
        content = b"\x00\xff\nblob 42\n\x00"
        (library.root / name).write_bytes(content)
        self.backend.run(library.root, "add", "--", name)
        tree = self.backend.run(library.root, "write-tree").text
        with patch.object(self.backend, "run", wraps=self.backend.run) as calls:
            old, new, again = self.backend.read_trees(library.root, before, tree, tree)
        self.assertNotIn(name, old)
        self.assertEqual(new[name], content)
        self.assertEqual(new, {**old, name: content})
        self.assertIs(new[name], again[name])
        self.assertEqual(sum(call.args[1] == "cat-file" for call in calls.call_args_list), 1)

    def test_real_process_crash_before_and_after_commit(self):
        configured = self.configure()
        data = self.base/"library.json"
        data.write_text(json.dumps(configured.to_dict()))
        script = '''import json,os,sys
from pathlib import Path
from apium_lib import config
from apium_lib.library_transactions import LibraryTransaction
from apium_lib.git_service import GitService
from apium_lib.sexpr import set_properties
def report_error(kind, error, tb):
 sys.__excepthook__(kind, error, tb)
 print(getattr(error, "details", ""), file=sys.stderr)
sys.excepthook = report_error
library=config.LibraryPaths.from_dict(json.loads(Path(sys.argv[1]).read_text()))
if sys.argv[2]=="before":
 original=os.replace
 def crash(source,destination):
  original(source,destination)
  if Path(destination)==library.symbols:os._exit(23)
 os.replace=crash
else:
 original=GitService.commit
 def crash(self,*args,**kwargs):
  original(self,*args,**kwargs)
  os._exit(24)
 GitService.commit=crash
with LibraryTransaction(library,"fix: Exercise crash recovery") as operation:
 path=operation.staged.symbols
 path.write_text(set_properties(path.read_text(),"R",{"Value":"22k"}))
'''
        before = configured.symbols.read_bytes()
        # Windows can lose empty GIT_CONFIG_VALUE_* entries in the native
        # environment when patch.dict restores os.environ between tests.
        def simulate_crash(when):
            return subprocess.run([sys.executable, "-c", script, str(data), when],
                                  env=os.environ.copy(), capture_output=True, timeout=30)

        result = simulate_crash("before")
        self.assertEqual(result.returncode,23,result.stderr.decode())
        release_stale_lock(configured)
        self.assertTrue(recover(configured))
        self.assertEqual(configured.symbols.read_bytes(),before)
        result = simulate_crash("after")
        self.assertEqual(result.returncode,24,result.stderr.decode())
        release_stale_lock(configured)
        self.assertTrue(recover(configured))
        self.assertEqual(symbol_records(configured.symbols.read_text())[0]["properties"]["Value"],"22k")
        self.backend.clean(configured.root,configured.git.branch)

    def test_clone_registers_only_a_complete_library(self):
        first,_,remote = self.clients()
        target = self.base/"downloaded"
        original = GitBackend.run
        def local_transport(backend,root,*args,**kwargs):
            if args and args[0] == "clone":
                args = tuple(str(remote) if argument == "https://example.test/library.git" else argument for argument in args)
            return original(backend,root,*args,**kwargs)
        settings = replace(first.git,author_name="Clone User",author_email="clone@example.com")
        with patch.object(GitBackend,"run",local_transport):
            cloned = GitService.clone("https://example.test/library.git",target,settings)
        self.assertEqual(cloned.root,target)
        self.assertTrue(cloned.git.enabled)
        self.assertEqual(symbol_records(cloned.symbols.read_text())[0]["properties"]["Value"],"10k")
        with self.assertRaises(ValueError): GitService.clone("https://example.test/library.git",target,settings)

    def test_real_lfs_models_are_hydrated_in_a_second_checkout(self):
        if not self.backend.capabilities(self.root)["lfs"]:
            self.skipTest("Git LFS is not installed")
        (self.root/".gitattributes").write_text("*.step filter=lfs diff=lfs merge=lfs -text\n")
        self.local.models.mkdir()
        model=self.local.models/"R.step"
        model.write_text("ISO-10303-21;\nHEADER;ENDSEC;\nDATA;ENDSEC;\nEND-ISO-10303-21;\n")
        footprint=self.local.footprints/"R.kicad_mod"
        footprint.write_text(FOOTPRINT[:-1]+' (model "${TEST_LIB}/3dmodels/R.step"))')
        first=self.configure()
        remote=self.base/"lfs-remote.git"
        self.backend.run(self.base,"init","--bare",remote)
        self.backend.run(first.root,"remote","add","origin",remote)
        self.backend.run(first.root,"push","-u","origin",first.git.branch)
        pointer=self.backend.blob(first.root,"HEAD","3dmodels/R.step")
        self.assertTrue(pointer.startswith(b"version https://git-lfs.github.com/spec/"))
        second_root=self.base/"lfs-second"
        self.backend.run(self.base,"clone",remote,second_root,env={"GIT_LFS_SKIP_SMUDGE":"1"})
        second=replace(config.LibraryPaths.discover(second_root),git=first.git)
        service=GitService(second)
        self.assertTrue((second.models/"R.step").read_bytes().startswith(b"version https://git-lfs.github.com/spec/"))
        service.check_lfs(hydrate=True)
        self.assertEqual((second.models/"R.step").read_bytes(),model.read_bytes())
        with LibraryTransaction(first,"fix: Replace model") as transaction:
            (transaction.staged.models/"R.step").write_text(model.read_text()+"/* updated */\n")
        SyncCoordinator(first).sync(publish=True)
        SyncCoordinator(second).sync()
        self.assertEqual((second.models/"R.step").read_bytes(),model.read_bytes())
