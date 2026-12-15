"""Delayed API fakes exercise UI responsiveness, import routing and safe review."""
import asyncio
from dataclasses import replace
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QElapsedTimer, QTimer, Qt, QEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox

from apium_lib import config
from apium_lib.ai_pin_matching import parse_response, failed
from apium_lib.gui.ai_tasks import live_tasks, cancel_task, part_key, part_pending
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.gui.pin_mode_dialog import PinModeMatchingDialog
from apium_lib.gui.settings_dialog import SettingsDialog
from apium_lib.gui.workers import ManualImportWorker
from apium_lib.pin_modes import symbol_snapshot, apply_mode_changes
from apium_lib.tests.test_ai_pin_matching import SYMBOL, answer, envelope


class AIGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"APIUM_MANAGER_STATE_ROOT": str(self.root / "state")})
        self.env.start()
        self.path = self.root / "Parts.kicad_sym"
        self.path.write_bytes(SYMBOL)
        (self.root / "Parts.pretty").mkdir()
        (self.root / "3dmodels").mkdir()
        (self.root / "3dmodels" / "untouched.step").write_bytes(b"model unchanged")
        self.library = config.LibraryPaths.discover(self.root)
        self.old = config._selected
        self.store = config.SettingsStore(self.root / "settings.json")
        self.settings = config.AppSettings(libraries=[self.library], active_root=str(self.library.root),
                                           ai=config.AISettings(auto_match_pin_modes=True))
        self.store.save(self.settings)
        self.window = ApiumLibraryManager(self.store)
        self.window.git_controller.timer.stop()
        self.window.add_tab.completed_add_library = self.library
        self.dialogs = []

    def pump_until(self, predicate, timeout=5000):
        timer = QElapsedTimer()
        timer.start()
        while not predicate() and timer.elapsed() < timeout:
            self.window.ai_imports.advance()
            QTest.qWait(10)
        self.assertTrue(predicate(), "Background task did not finish")

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.reject()
        self.window.ai_imports.stop()
        for task in live_tasks():
            cancel_task(task)
        self.pump_until(lambda: not live_tasks())
        self.window.edit_tab._clear_form()
        with patch.object(self.window, "_confirm_draft", return_value=True):
            self.window.close()
        for dialog in self.dialogs:
            dialog.deleteLater()
        self.window.deleteLater()
        # Destroy native widgets on the GUI thread, before Python finalization.
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        config.set_active_library(self.old)
        self.env.stop()
        self.temp.cleanup()

    def test_auto_accept_runs_off_gui_and_preserves_geometry_and_models(self):
        snapshot = symbol_snapshot(SYMBOL, "Example")
        ticks = []
        timer = QTimer()
        timer.setInterval(5)
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start()
        async def match(service, requested, settings, *args):
            await asyncio.sleep(0.12)
            return parse_response(requested, envelope(answer(requested)))
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
             patch.object(PinModeMatchingDialog, "exec_") as review:
            self.window._handle_component_added("Example", False)
            self.assertFalse(self.window._busy())
            self.window._handle_component_added("Example", False)
            self.assertEqual(len(self.window.ai_imports.jobs), 1)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
            review.assert_not_called()
        timer.stop()
        self.assertGreater(len(ticks), 5)
        self.assertEqual(self.path.read_bytes(), apply_mode_changes(SYMBOL, "Example",
                         {p.identity: "passive" for p in snapshot.pins}, snapshot.file_hash))
        self.assertEqual((self.root / "3dmodels" / "untouched.step").read_bytes(), b"model unchanged")
        self.assertFalse(list(self.library.footprints.iterdir()))

    def test_add_and_edit_loads_exact_part_after_auto_accept(self):
        async def match(service, requested, settings, *args):
            return parse_response(requested, envelope(answer(requested)))
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match):
            self.window._handle_component_added("Example", True)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
        self.assertIs(self.window.tabs.currentWidget(), self.window.edit_tab)
        self.assertEqual(self.window.edit_tab.list_widget.currentItem().data(Qt.UserRole)["name"], "Example")

    def test_low_confidence_fallback_prefills_valid_ai_and_local_missing_pins(self):
        async def match(service, requested, settings, *args):
            data = answer(requested, 95)
            data["pins"].pop(0)
            return parse_response(requested, envelope(data))
        reviews = []
        def review(dialog):
            reviews.append(dialog)
            self.assertIn("95%", dialog.ai_info.toPlainText())
            self.assertIn("missing", dialog.ai_info.toPlainText())
            self.assertEqual(dialog.selected_modes[dialog.snapshot.pins[0].identity], "power_in")
            self.assertEqual(dialog.selected_modes[dialog.snapshot.pins[1].identity], "passive")
            self.assertIn("https://manufacturer.example", dialog.ai_sources.toHtml())
            return QDialog.Rejected
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
             patch.object(PinModeMatchingDialog, "exec_", review):
            self.window._handle_component_added("Example", False)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
        self.assertEqual(len(reviews), 1)
        self.assertEqual(self.path.read_bytes(), SYMBOL)

    def test_stale_library_results_are_discarded_before_review(self):
        changed = SYMBOL + b"\n"
        async def match(service, requested, settings, *args):
            self.path.write_bytes(changed)
            return parse_response(requested, envelope(answer(requested)))
        reviews = []
        def review(dialog):
            reviews.append(dialog)
            self.assertIn("discarded", dialog.ai_info.toPlainText())
            self.assertFalse(dialog.ai_result.suggestions)
            self.assertEqual(dialog.snapshot.file_hash, symbol_snapshot(changed, "Example").file_hash)
            return QDialog.Rejected
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
             patch.object(PinModeMatchingDialog, "exec_", review):
            self.window._handle_component_added("Example", False)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
        self.assertEqual(len(reviews), 1)
        self.assertEqual(self.path.read_bytes(), changed)

    def test_unsaved_form_defers_matching_without_discarding_user_work(self):
        self.window.edit_tab.load_exact_part("Example")
        self.window.edit_tab.edit_desc.setText("Keep this unsaved edit")
        async def match(service, requested, settings, *args):
            return failed("network", "Could not connect to OpenAI.")
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
             patch.object(PinModeMatchingDialog, "exec_", return_value=QDialog.Rejected) as review:
            self.window._handle_component_added("Example", False)
            self.pump_until(lambda: not live_tasks())
            self.window.ai_imports.advance()
            review.assert_not_called()
            self.assertEqual(self.path.read_bytes(), SYMBOL)
            self.window.edit_tab._clear_form()
            self.window.edit_tab.list_widget.setCurrentItem(None)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
            review.assert_called_once()

    def test_manual_button_prefills_protects_edits_and_does_not_save(self):
        snapshot = symbol_snapshot(SYMBOL, "Example")
        dialog = PinModeMatchingDialog(snapshot, self.library, self.window)
        self.dialogs.append(dialog)
        async def match(service, requested, settings, *args):
            await asyncio.sleep(0.1)
            return parse_response(requested, envelope(answer(requested)))
        with patch("apium_lib.gui.pin_mode_dialog.AIPinMatchingService.match", match):
            dialog.ask_chatgpt()
            dialog.ask_chatgpt()
            self.assertTrue(part_pending(part_key(self.library, "Example")))
            dialog._choose(snapshot.pins[0].identity, "no_connect")
            self.pump_until(lambda: dialog._ai_task is None)
        self.assertEqual(dialog.selected_modes[snapshot.pins[0].identity], "no_connect")
        self.assertEqual(dialog.selected_modes[snapshot.pins[1].identity], "passive")
        self.assertFalse(dialog.saved)
        self.assertEqual(self.path.read_bytes(), SYMBOL)
        self.assertEqual(dialog.ai_button.text(), "Ask ChatGPT")

    def test_staging_dialog_never_writes_and_close_cancels_delayed_request(self):
        snapshot = symbol_snapshot(SYMBOL, "Example")
        dialog = PinModeMatchingDialog(snapshot, None, self.window)
        self.dialogs.append(dialog)
        result = parse_response(snapshot, envelope(answer(snapshot)))
        dialog.apply_ai_result(result)
        dialog.save()
        self.assertTrue(dialog.saved)
        self.assertEqual(self.path.read_bytes(), SYMBOL)
        dialog = PinModeMatchingDialog(snapshot, None, self.window)
        self.dialogs.append(dialog)
        async def match(*args):
            await asyncio.sleep(10)
        with patch("apium_lib.gui.pin_mode_dialog.AIPinMatchingService.match", match):
            dialog.ask_chatgpt()
            QTest.qWait(30)
            dialog.reject()
            self.pump_until(lambda: not live_tasks(), timeout=1000)
        self.assertFalse(dialog.saved)

    def test_key_password_confirmation_auto_hide_and_no_network_on_save(self):
        dialog = SettingsDialog(self.window.settings, self.window)
        self.dialogs.append(dialog)
        group = dialog.ai_group
        group.api_key.setText("test-secret")
        self.assertEqual(group.api_key.echoMode(), QLineEdit.Password)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as question:
            group._reveal()
            self.assertEqual(question.call_args.args[-1], QMessageBox.No)
            self.assertEqual(group.api_key.echoMode(), QLineEdit.Password)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            group._reveal()
            self.assertEqual(group.api_key.echoMode(), QLineEdit.Normal)
            group.hide_timer.timeout.emit()
            self.assertEqual(group.api_key.echoMode(), QLineEdit.Password)
        group._key_edited()
        stored = []
        with patch.object(group.credentials, "set", side_effect=lambda key: stored.append(key)), \
             patch("apium_lib.ai_pin_matching.AIPinMatchingService._request") as request:
            dialog.accept()
            self.pump_until(lambda: dialog.result() == QDialog.Accepted and not live_tasks())
            request.assert_not_called()
        self.assertEqual(stored, ["test-secret"])
        self.assertEqual(group.api_key.text(), "")

    def test_unavailable_keychain_does_not_accept_or_delete_stored_key(self):
        from apium_lib.ai_credentials import CredentialError
        dialog = SettingsDialog(self.window.settings, self.window)
        self.dialogs.append(dialog)
        group = dialog.ai_group
        group.api_key.setText("new-key")
        group._key_edited()
        with patch.object(group.credentials, "set", side_effect=CredentialError("No secure keychain")), \
             patch.object(QMessageBox, "warning") as warning:
            dialog.accept()
            self.pump_until(lambda: not group.busy and not live_tasks())
            warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.Accepted)

    def test_manual_import_worker_retains_captured_library_and_uses_completion_pipeline(self):
        config.set_active_library(self.library)
        worker = ManualImportWorker({"symbol": str(self.path), "footprint": "unused.kicad_mod", "model": "",
                                     "metadata": {"MPN": "HC-MX3.0-2*1A"}})
        config.set_active_library(None)
        observed = []
        completed = []
        worker.finished.connect(lambda ok, name: completed.append((ok, name)))
        with patch("apium_lib.library_ops.import_manual_part", side_effect=lambda *args: observed.append(config.get_library()) or True):
            worker.run()
        self.assertEqual(observed, [self.library])
        self.assertEqual(completed, [(True, "HC-MX3_0-2_1A")])
        self.window.add_tab.worker = worker
        self.window.add_tab._edit_requested = False
        with patch.object(self.window.ai_imports, "start") as start:
            self.window.add_tab._on_add_complete(True, "Example")
            start.assert_called_once_with(self.library, "Example", False)

    def test_library_switch_keeps_auto_write_in_origin_library(self):
        other_root = self.root / "Other"
        other_root.mkdir()
        (other_root / "Other.pretty").mkdir()
        (other_root / "Other.kicad_sym").write_bytes(SYMBOL)
        other = config.LibraryPaths.discover(other_root)
        self.window.settings.libraries.append(other)
        self.window._populate_libraries()
        async def match(service, snapshot, settings, *args):
            await asyncio.sleep(0.1)
            return parse_response(snapshot, envelope(answer(snapshot)))
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match):
            self.window._handle_component_added("Example", True)
            self.window.library_selector.setCurrentIndex(1)
            self.assertEqual(config.get_library().root, other.root)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
        self.assertTrue(all(pin.mode == "passive" for pin in symbol_snapshot(self.path.read_bytes(), "Example").pins))
        self.assertEqual(other.symbols.read_bytes(), SYMBOL)
        self.assertEqual(self.window.settings.active_library.root, other.root)

    def test_fallback_waits_until_origin_library_selected(self):
        other_root = self.root / "Other"
        other_root.mkdir()
        (other_root / "Other.pretty").mkdir()
        (other_root / "Other.kicad_sym").write_bytes(SYMBOL)
        other = config.LibraryPaths.discover(other_root)
        self.window.settings.libraries.append(other)
        self.window._populate_libraries()
        async def match(service, snapshot, settings, *args):
            await asyncio.sleep(0.1)
            return failed("network", "Could not connect to OpenAI.")
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
             patch.object(PinModeMatchingDialog, "exec_", return_value=QDialog.Rejected) as review:
            self.window._handle_component_added("Example", False)
            self.window.library_selector.setCurrentIndex(1)
            self.pump_until(lambda: not live_tasks())
            self.window.ai_imports.advance()
            review.assert_not_called()
            self.window.library_selector.setCurrentIndex(0)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
            review.assert_called_once()

    def test_git_sync_defers_origin_but_starts_another_library(self):
        from apium_lib.gui.ai_imports import ImportJob
        git = config.GitSettings(enabled=True, author_name="Test", author_email="test@example.com")
        library = replace(self.library, git=git)
        other_root = self.root / "Other"
        other_root.mkdir()
        (other_root / "Other.pretty").mkdir()
        (other_root / "Other.kicad_sym").write_bytes(SYMBOL)
        other = replace(config.LibraryPaths.discover(other_root), git=git)
        self.window.settings.libraries = [library, other]
        job = ImportJob(library, "Example", False, self.settings.ai)
        key = part_key(library, "Example")
        self.window.ai_imports.jobs[key] = job
        controller = self.window.git_controller
        with patch.object(controller, "start_next"):
            controller.enqueue(library, True, False)
            controller.enqueue(other, True, False)
        with patch("apium_lib.gui.git_controller.GitTask"), patch.object(controller, "update_controls"):
            controller.start_next()
        self.assertEqual(controller.running_library, other)
        self.assertEqual(controller.queue[0][0], library)
        controller.task = None
        controller.queue.clear()
        self.window.ai_imports.jobs.clear()

    def test_automatic_pin_save_creates_a_separate_local_git_commit(self):
        from apium_lib.git_service import GitService
        os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        # This fixture keeps app settings/state in its root; these are not library assets.
        (self.root / ".gitignore").write_text("/settings.json\n/state/\n", encoding="utf-8")
        git = config.GitSettings(enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual")
        library = GitService(replace(self.library, git=git)).configure()
        backend = GitService(library).backend
        before = backend.head(library.root)
        self.window.settings.libraries = [library]
        self.window.add_tab.completed_add_library = library
        config.set_active_library(library)
        async def match(service, snapshot, settings, *args):
            return parse_response(snapshot, envelope(answer(snapshot)))
        with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
             patch.object(self.window.git_controller, "probe_availability"):
            self.window._handle_component_added("Example", False)
            self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
        after = backend.head(library.root)
        self.assertNotEqual(before, after)
        self.assertEqual(backend.run(library.root, "rev-list", "--count", before + ".." + after).text, "1")
        self.assertEqual(backend.run(library.root, "status", "--porcelain").text, "")

    def test_settings_changes_during_research_require_current_threshold_and_auto_enabled(self):
        for updated in (config.AISettings(True, minimum_confidence=99), config.AISettings(False)):
            with self.subTest(updated=updated):
                self.window.settings.ai = config.AISettings(True)
                async def match(service, snapshot, settings, *args):
                    self.window.settings.ai = updated
                    return parse_response(snapshot, envelope(answer(snapshot, 96)))
                with patch("apium_lib.gui.ai_imports.AIPinMatchingService.match", match), \
                     patch.object(PinModeMatchingDialog, "exec_", return_value=QDialog.Rejected) as review:
                    self.window._handle_component_added("Example", False)
                    self.pump_until(lambda: not self.window.ai_imports.jobs and not live_tasks())
                    review.assert_called_once()
                self.assertEqual(self.path.read_bytes(), SYMBOL)


if __name__ == "__main__":
    unittest.main()
