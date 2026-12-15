"""Git controls, protected drafts, conflict cards and multilingual dialogs."""
from dataclasses import replace
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QFontDatabase
from PyQt5.QtWidgets import QApplication, QLabel, QGraphicsScene
from apium_lib import config
from apium_lib.localization import install_language,tr
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.gui.settings_dialog import SettingsDialog
from apium_lib.gui.git_dialogs import LibraryGitDialog,CloneDialog
from apium_lib.gui.conflict_dialog import ConflictDialog, draw_geometry
from apium_lib.semantic_merge import Conflict


class GitGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        if not QFontDatabase().families():
            font=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts/arial.ttf"
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
                cls.app.setFont(QFont("Arial",10))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{"APIUM_MANAGER_STATE_ROOT":str(self.root/"state"),
                                      "GIT_CONFIG_GLOBAL":os.devnull,"GIT_CONFIG_NOSYSTEM":"1"})
        self.env.start()
        library_root=self.root/"library"
        library_root.mkdir()
        (library_root/"Test.pretty").mkdir()
        (library_root/"Test.kicad_sym").write_text('(kicad_symbol_lib (symbol "R" (property "Value" "10k") (property "MPN" "ABC")))')
        self.library=config.LibraryPaths.discover(library_root)
        self.store=config.SettingsStore(self.root/"settings.json")
        self.store.save(config.AppSettings(libraries=[self.library]))
        self.old=config._selected
        self.window=ApiumLibraryManager(self.store)
        self.window.git_controller.timer.stop()

    def tearDown(self):
        self.window.edit_tab.list_widget.setCurrentItem(None)
        self.window.close()
        install_language(self.app,"English")
        config.set_active_library(self.old)
        self.env.stop()
        self.temp.cleanup()

    def test_git_controls_are_optional_and_in_top_bar(self):
        self.window.show()
        self.app.processEvents()
        self.assertFalse(self.window.pull_button.isHidden())
        self.assertFalse(self.window.pull_button.isEnabled())
        library=replace(self.library,git=config.GitSettings(enabled=True,author_name="Julian",author_email="j@example.com",sync_mode="manual"))
        self.window.settings.libraries=[library]
        self.window.git_controller.update_controls()
        self.app.processEvents()
        self.assertFalse(self.window.pull_button.isHidden())
        self.assertFalse(self.window.push_button.isHidden())
        self.assertEqual(self.window.pull_button.parent(),self.window.top_bar)

    def test_settings_roundtrip_preserves_git_settings(self):
        library=replace(self.library,git=config.GitSettings(enabled=True,branch="main",author_name="Julian",author_email="j@example.com",sync_mode="manual",paused=True))
        dialog=SettingsDialog(config.AppSettings(libraries=[library]))
        self.assertEqual(dialog.read_settings().libraries[0].git,library.git)
        dialog.close()

    def test_remote_interval_is_editable_and_persisted(self):
        library = replace(self.library, git=config.GitSettings(check_interval_minutes=17))
        dialog = LibraryGitDialog(library)
        self.assertEqual(dialog.check_interval.value(), 17)
        dialog.check_interval.setValue(23)
        configured = replace(library, git=dialog.settings())
        self.store.save(config.AppSettings(libraries=[configured]))
        self.assertEqual(self.store.load().libraries[0].git.check_interval_minutes, 23)
        dialog.close()

    def test_remote_checks_respect_interval_in_manual_mode(self):
        library = replace(self.library, git=config.GitSettings(enabled=True, sync_mode="manual", check_interval_minutes=7))
        self.window.settings.libraries = [library]
        controller = self.window.git_controller
        with patch("apium_lib.gui.git_controller.time.monotonic", return_value=100), \
             patch("apium_lib.gui.git_controller.GitTask") as task, \
             patch("apium_lib.gui.git_controller.GitService") as service:
            controller.probe_availability(library)
            task.call_args.args[0]()
            service.return_value.action_availability.assert_called_once_with(fetch_remote=True)
        controller.probe_task = None
        with patch("apium_lib.gui.git_controller.time.monotonic", return_value=111), \
             patch("apium_lib.gui.git_controller.GitTask") as task, \
             patch("apium_lib.gui.git_controller.GitService") as service:
            controller.probe_availability(library)
            task.call_args.args[0]()
            service.return_value.action_availability.assert_called_once_with(fetch_remote=False)
        controller.probe_task = None
        with patch("apium_lib.gui.git_controller.time.monotonic", return_value=521), \
             patch("apium_lib.gui.git_controller.GitTask") as task, \
             patch("apium_lib.gui.git_controller.GitService") as service:
            controller.probe_availability(library)
            task.call_args.args[0]()
            service.return_value.action_availability.assert_called_once_with(fetch_remote=True)
        controller.probe_task = None

    def test_push_click_upgrades_a_queued_pull(self):
        library = replace(self.library, git=config.GitSettings(enabled=True, sync_mode="manual"))
        controller = self.window.git_controller
        with patch.object(controller, "start_next"):
            controller.enqueue(library, False)
            controller.enqueue(library, True)
        self.assertEqual(len(controller.queue), 1)
        self.assertTrue(controller.queue[0][1])
        controller.queue.clear()

    def test_push_button_publishes_saved_commits_and_reports_success(self):
        from apium_lib.git_service import GitService
        from apium_lib.library_ops import save_part
        (self.library.footprints / "R.kicad_mod").write_text('(footprint "R")')
        library = GitService(replace(self.library, git=config.GitSettings(enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        backend = GitService(library).backend
        remote = self.root / "remote.git"
        backend.run(self.root, "init", "--bare", remote)
        backend.run(library.root, "remote", "add", "origin", remote)
        backend.run(library.root, "push", "origin", library.git.branch)
        previous = backend.head(library.root)
        with config.library_scope(library):
            self.assertTrue(save_part("R", {"Value": "22k"}))
        expected = backend.head(library.root)
        self.assertNotEqual(previous, expected)
        self.window.settings.libraries = [library]
        config.set_active_library(library)
        controller = self.window.git_controller
        controller.availability[str(library.root)] = GitService(library).action_availability()
        with patch.object(controller, "probe_availability"), \
             patch("apium_lib.gui.git_controller.QMessageBox.exec_", return_value=0):
            controller.update_controls()
            self.assertTrue(self.window.push_button.isEnabled())
            self.window.push_button.click()
            running = controller.task
            self.assertTrue(running.wait(60000))
            self.app.processEvents()
            self.assertIsNone(controller.task)
        actual = backend.run(self.root, "--git-dir", remote, "rev-parse", f"refs/heads/{library.git.branch}").text
        self.assertEqual(actual, expected, controller.status.get(str(library.root)))
        self.assertIn(tr("Push completed successfully."), self.window.statusBar().currentMessage())

    def test_failed_sync_with_pending_journal_does_not_restart_itself(self):
        from unittest.mock import Mock
        library = replace(self.library, git=config.GitSettings(enabled=True, sync_mode="manual"))
        self.window.settings.libraries = [library]
        controller = self.window.git_controller
        controller.task = Mock()
        controller.running_library = library
        controller.running_key = str(library.root)
        controller.manual = True
        with patch("apium_lib.gui.git_controller.SyncCoordinator") as sync, \
             patch("apium_lib.gui.git_controller.QMessageBox.exec_", return_value=0), \
             patch.object(controller, "resolve") as resolve, \
             patch.object(controller, "probe_availability"):
            sync.return_value.pending.return_value = {"phase": "preparing"}
            controller.completed(None, RuntimeError("Test synchronization failure"))
            controller.finished()
        resolve.assert_not_called()
        self.assertIsNone(controller.task)
        self.assertIn("Test synchronization failure", self.window.statusBar().currentMessage())

    def test_saving_preserves_existing_odoo_tag_without_adding_one(self):
        from apium_lib.sexpr import set_properties, symbol_records
        tab = self.window.edit_tab
        tab.list_widget.setCurrentRow(0)
        tab.edit_value.setText("15k")
        tab._save_changes()
        self.assertNotIn("Odoo-ID", symbol_records(self.library.symbols.read_text())[0]["properties"])
        self.library.symbols.write_text(set_properties(self.library.symbols.read_text(), "R", {"Odoo-ID": "1234"}))
        self.window._refresh_library()
        tab.list_widget.setCurrentRow(0)
        tab.edit_value.setText("22k")
        tab._save_changes()
        props = symbol_records(self.library.symbols.read_text())[0]["properties"]
        self.assertEqual(props["Odoo-ID"], "1234")
        self.assertEqual(props["Value"], "22k")
        self.assertEqual(tab.list_widget.currentItem().data(Qt.UserRole)["properties"]["Odoo-ID"], "1234")
        self.assertFalse(hasattr(tab, "edit_odoo"))
        self.assertFalse(hasattr(tab, "pin_mode_btn"))

    def test_push_is_disabled_without_unpublished_commits_and_during_work(self):
        library = replace(self.library,git=config.GitSettings(enabled=True,sync_mode="manual"))
        self.window.settings.libraries=[library]
        controller = self.window.git_controller
        key = str(library.root)
        with patch.object(controller,"probe_availability"):
            controller.availability[key]={"pull":True,"push":False,"reason":"No local commits to publish."}
            controller.update_controls()
            self.assertTrue(self.window.pull_button.isEnabled())
            self.assertFalse(self.window.push_button.isEnabled())
            controller.availability[key]["push"]=True
            controller.update_controls()
            self.assertTrue(self.window.push_button.isEnabled())
            self.assertIn("#39b86b", self.window.push_button.styleSheet())
            self.assertIn("#909090", self.window.pull_button.styleSheet())
            self.window.edit_tab._library_operation_active=True
            try:
                controller.update_controls()
                self.assertFalse(self.window.pull_button.isEnabled())
                self.assertFalse(self.window.push_button.isEnabled())
            finally:
                self.window.edit_tab._library_operation_active=False

    def test_unsaved_form_is_detected_without_blocking_a_clean_form(self):
        tab=self.window.edit_tab
        tab.list_widget.setCurrentRow(0)
        self.assertFalse(self.window.git_controller.form_open())
        tab.edit_value.setText("22k")
        self.assertTrue(self.window.git_controller.form_open())

    def test_selecting_a_part_does_not_read_models_or_unrelated_footprints(self):
        from apium_lib.library_transactions import file_hash
        self.library.models.mkdir()
        model = self.library.models/"large.step"
        model.write_bytes(b"model data"*10000)
        unrelated = self.library.footprints/"Other.kicad_mod"
        unrelated.write_text('(footprint "Other")')
        with patch("apium_lib.library_transactions.file_hash",wraps=file_hash) as hashes:
            self.window.edit_tab.list_widget.setCurrentRow(0)
            self.window.edit_tab.list_widget.setCurrentItem(None)
        self.assertEqual([call.args[0] for call in hashes.call_args_list],[self.library.symbols])

    def test_external_footprint_change_blocks_saving_a_stale_form(self):
        footprint = self.library.footprints/"R.kicad_mod"
        footprint.write_text('(footprint "R" (model "old.step"))')
        tab = self.window.edit_tab
        from apium_lib.sexpr import set_properties
        self.library.symbols.write_text(set_properties(self.library.symbols.read_text(), "R",
                                                       {"Footprint": "Test:R"}))
        self.window._refresh_library()
        tab.list_widget.setCurrentRow(0)
        footprint.write_text('(footprint "R" (model "new.step"))')
        with patch("apium_lib.gui.tabs.edit_tab.save_part") as save, patch("apium_lib.gui.tabs.edit_tab.QMessageBox.critical") as error:
            tab._save_changes()
        save.assert_not_called()
        error.assert_called_once()

    def test_save_runs_in_a_worker_and_keeps_processing_gui_events(self):
        import threading
        main_thread = threading.get_ident()
        event = threading.Event()
        observed = []
        self.window.edit_tab.list_widget.setCurrentRow(0)
        def save(*args):
            observed.append((threading.get_ident(),event.wait(5)))
            return True
        QTimer.singleShot(20,event.set)
        with patch("apium_lib.gui.tabs.edit_tab.save_part",side_effect=save):
            self.window.edit_tab._save_changes()
        self.assertEqual(len(observed),1)
        self.assertNotEqual(observed[0][0],main_thread)
        self.assertTrue(observed[0][1])

    def test_unchanged_part_can_be_saved_without_a_cancel_button(self):
        tab = self.window.edit_tab
        tab.list_widget.setCurrentRow(0)
        with patch('apium_lib.gui.tabs.edit_tab.QMessageBox.critical') as error:
            tab._save_changes()
        error.assert_not_called()
        self.assertEqual(tab.status_label.text(), tr('Saved successfully.'))

    def test_load_exact_part_does_not_duplicate_auto_search_results(self):
        tab = self.window.edit_tab
        tab.auto_search_switch.setChecked(True)
        self.assertTrue(tab.load_exact_part('R'))
        loop = __import__('PyQt5.QtCore', fromlist=['QEventLoop']).QEventLoop()
        QTimer.singleShot(200, loop.quit)
        loop.exec_()
        self.assertEqual(tab.list_widget.count(), 1)
        self.assertEqual(tab.list_widget.currentItem().data(Qt.UserRole)['name'], 'R')

    def test_git_interval_change_does_not_reconfigure_repository(self):
        library = replace(self.library, git=config.GitSettings(enabled=True, author_name='Test', author_email='test@example.com'))
        dialog = LibraryGitDialog(library)
        dialog.check_interval.setValue(23)
        with patch('apium_lib.gui.git_dialogs.verify_ssh_host') as verify, \
             patch('apium_lib.gui.git_dialogs.GitService.configure') as configure:
            dialog.accept()
        verify.assert_not_called()
        configure.assert_not_called()
        self.assertEqual(dialog.result_library.git.check_interval_minutes, 23)

    def test_removal_runs_outside_the_gui_thread(self):
        import threading
        tab = self.window.remove_tab
        tab.search_components()
        tab.list_widget.setCurrentRow(0)
        event = threading.Event()
        observed = []
        def remove(symbol):
            observed.append((threading.get_ident(), event.wait(5)))
            return True
        QTimer.singleShot(20, event.set)
        with patch('apium_lib.gui.tabs.remove_tab.ConfirmRemoveDialog.exec_', return_value=1), \
             patch('apium_lib.gui.tabs.remove_tab.remove_part', side_effect=remove):
            tab._on_remove_confirm()
        self.assertEqual(len(observed), 1)
        self.assertNotEqual(observed[0][0], threading.get_ident())
        self.assertTrue(observed[0][1])

    def test_slow_git_diagnostics_leave_gui_events_running(self):
        import threading
        dialog = LibraryGitDialog(self.library)
        main_thread = threading.get_ident()
        for method in ('check_tools', 'history'):
            event = threading.Event()
            observed = []
            def slow(*args, **kwargs):
                observed.append((threading.get_ident(), event.wait(5)))
                return {'git': 'git version test', 'lfs': 'test'} if method == 'check_tools' else 'test history'
            QTimer.singleShot(20, event.set)
            target = ('apium_lib.gui.git_dialogs.GitBackend.capabilities' if method == 'check_tools'
                      else 'apium_lib.gui.git_dialogs.GitService.history')
            # The history viewer and informational message are not part of the
            # background operation under test; close only those final viewers.
            original_exec = __import__('PyQt5.QtWidgets', fromlist=['QDialog']).QDialog.exec_
            from apium_lib.gui.git_dialogs import OperationDialog
            def execute(viewer):
                return original_exec(viewer) if isinstance(viewer, OperationDialog) else 0
            with patch(target, side_effect=slow), patch('apium_lib.gui.git_dialogs.QMessageBox.information'), \
                 patch('apium_lib.gui.git_dialogs.QDialog.exec_', execute):
                getattr(dialog, method)()
            self.assertEqual(len(observed), 1)
            self.assertNotEqual(observed[0][0], main_thread)
            self.assertTrue(observed[0][1], method)
        dialog.close()

    def test_header_places_git_between_tabs_and_right_aligned_library_controls(self):
        self.window.settings.libraries=[replace(self.library,git=config.GitSettings(enabled=True))]
        self.window.git_controller.update_controls()
        self.window.show()
        self.app.processEvents()
        self.assertEqual(self.window.tabs.cornerWidget(Qt.TopRightCorner),self.window.top_bar)
        self.assertLess(self.window.pull_button.x(),self.window.library_selector.x())
        self.assertLess(self.window.library_selector.x(),self.window.settings_button.x())

    def test_automatic_queue_includes_inactive_libraries_only_when_enabled(self):
        automatic=replace(self.library,git=config.GitSettings(enabled=True,author_name="J",author_email="j@example.com"))
        inactive=replace(automatic,name="Inactive",root=self.root/"inactive")
        paused=replace(automatic,name="Paused",root=self.root/"paused",git=replace(automatic.git,paused=True))
        manual=replace(automatic,name="Manual",root=self.root/"manual",git=replace(automatic.git,sync_mode="manual"))
        self.window.settings.libraries=[automatic,inactive,paused,manual]
        with patch.object(self.window.git_controller,"enqueue") as enqueue:
            self.window.git_controller.tick()
        self.assertEqual([call.args[0].name for call in enqueue.call_args_list],[automatic.name,"Inactive"])

    def test_conflict_authors_are_plain_text_and_choices_preserve_decisions(self):
        conflict=Conflict("id","Test.kicad_sym","R","Value","10k","22k","47k","Julian","John <Doe>")
        dialog=ConflictDialog({"conflicts":[conflict.to_dict()],"decisions":{}})
        labels=dialog.findChildren(QLabel)
        author_label=next(label for label in labels if "John <Doe>" in label.text())
        self.assertEqual(author_label.textFormat(),Qt.PlainText)
        dialog.choices[0][1].setCurrentIndex(1)
        dialog.reject()
        self.assertEqual(dialog.decisions,{"id":"local"})
        install_language(self.app,"German")
        runtime = ConflictDialog({"conflicts":[Conflict("runtime","Test.kicad_sym","R","Value","Automatic","Manual","Settings").to_dict()],"decisions":{}})
        values = [label.text() for label in runtime.findChildren(QLabel)]
        self.assertTrue(all(value in values for value in ("Automatic","Manual","Settings")))
        runtime.close()

    def test_preview_draws_footprint_outlines_and_three_point_arcs(self):
        scene = QGraphicsScene()
        text = '(footprint "R" (fp_line (start 0 0) (end 2 1)) (fp_rect (start -2 -2) (end 2 2)) (fp_circle (center 0 0) (end 1 0)) (fp_arc (start 1 0) (mid 0 1) (end -1 0)) (future_field "preserved"))'
        draw_geometry(scene,text)
        self.assertEqual(len(scene.items()),4)
        self.assertTrue(all(item.data(0) for item in scene.items()))
        self.assertGreaterEqual(scene.itemsBoundingRect().width(),4)

    def test_external_changes_review_can_cancel_commit_and_revert(self):
        from apium_lib.git_service import GitService
        from apium_lib.gui.git_dialogs import LibraryChangesDialog
        footprint = self.library.footprints / "R.kicad_mod"
        footprint.write_text('(footprint "R")', encoding="utf-8")
        library = GitService(replace(self.library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        service = GitService(library)
        head = service.backend.head(library.root)
        footprint.write_text('(footprint "R" (descr "manual edit"))', encoding="utf-8")
        changed = footprint.read_bytes()
        review = service.review_external_changes()
        cancelled = LibraryChangesDialog(library, review)
        cancelled.reject()
        self.assertEqual(footprint.read_bytes(), changed)
        self.assertEqual(service.backend.head(library.root), head)
        committed = LibraryChangesDialog(library, review)
        committed.adopt()
        self.assertEqual(committed.result(), committed.Accepted)
        service.backend.clean(library.root)
        footprint.write_text('(footprint "R" (descr "second edit"))', encoding="utf-8")
        reverted = LibraryChangesDialog(library, service.review_external_changes())
        reverted.revert()
        self.assertEqual(reverted.result(), reverted.Accepted)
        self.assertEqual(footprint.read_bytes(), changed)
        service.backend.clean(library.root)

    def test_review_button_appears_for_detected_external_changes(self):
        library = replace(self.library, git=config.GitSettings(enabled=True))
        self.window.settings.libraries = [library]
        controller = self.window.git_controller
        controller.availability[str(library.root)] = {"external_changes": True}
        with patch.object(controller, "probe_availability"):
            controller.update_controls()
        self.assertFalse(self.window.review_changes_button.isHidden())
        self.assertTrue(self.window.review_changes_button.isEnabled())

    def test_review_workflow_resumes_repository_checks_after_commit(self):
        from apium_lib.git_service import GitService
        from apium_lib.gui.git_dialogs import LibraryChangesDialog, prepare_kicad_migrations
        footprint = self.library.footprints / "R.kicad_mod"
        footprint.write_text('(footprint "R")', encoding="utf-8")
        library = GitService(replace(self.library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        footprint.write_text('(footprint "R" (descr "manual edit"))', encoding="utf-8")
        key = str(library.root)
        controller = self.window.git_controller
        controller.next_check[key] = float("inf")
        controller.availability[key] = {"external_changes": True}
        def commit(dialog):
            dialog.adopt()
            return dialog.result()
        with patch.object(LibraryChangesDialog, "exec_", commit):
            self.assertTrue(prepare_kicad_migrations(library, self.window))
        self.assertEqual(controller.next_check[key], 0)
        self.assertNotIn(key, controller.availability)
        GitService(library).backend.clean(library.root)

    def test_pin_mapping_save_displays_actual_error_and_changed_paths(self):
        from apium_lib.git_backend import GitError
        tab = self.window.edit_tab
        tab.list_widget.setCurrentRow(0)
        error = GitError("external_changes", "External changes detected; automatic writing is paused", " M Test.pretty/R.kicad_mod")
        observed = []
        with patch("apium_lib.gui.tabs.edit_tab.update_symbol_and_footprint_pins", side_effect=error), \
             patch("apium_lib.gui.tabs.edit_tab.QMessageBox.exec_", lambda box: observed.append((box.text(), box.detailedText()))):
            self.assertFalse(tab._save_pin_mapping())
        self.assertEqual(observed, [(str(error), error.details)])

    def test_dialog_labels_in_four_languages(self):
        for language in ("English","German","Spanish","Mandarin"):
            install_language(self.app,language)
            dialogs=[LibraryGitDialog(self.library),CloneDialog(),ConflictDialog({"conflicts":[],"decisions":{}})]
            self.assertEqual(dialogs[0].windowTitle(),tr("Library Git Settings"))
            self.assertEqual(dialogs[1].windowTitle(),tr("Download library via Git"))
            self.assertEqual(dialogs[2].windowTitle(),tr("Resolve library conflicts"))
            for dialog in dialogs:dialog.close()
