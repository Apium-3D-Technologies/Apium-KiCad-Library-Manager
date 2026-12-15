"""Regressions for version checks, editor state, geometry and import isolation."""
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QEvent, QTimer, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox
from apium_lib import config, library_ops as ops, part_processor as pp
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.gui.ai_tasks import live_tasks
from apium_lib.sexpr import symbol_records


class EditorIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        env = patch.dict(os.environ, {"APIUM_MANAGER_STATE_ROOT": str(root/"state")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(config.set_active_library, config._selected)
        self.symbols = root/"Parts.kicad_sym"
        self.write_parts()
        (root/"Parts.pretty").mkdir()
        self.lib = config.LibraryPaths.discover(root)
        config.set_active_library(self.lib)
        self.a = self.footprint("A", 2)
        self.b = self.footprint("B", 9)
        self.store = config.SettingsStore(root/"settings.json")
        self.store.save(config.AppSettings(libraries=[self.lib], active_root=str(root)))
        self.source = root/"source.kicad_sym"
        self.source.write_text('(kicad_symbol_lib (symbol "Source" (property "Value" "new") '
                               '(symbol "Source_1_1" (rectangle (start 0 0) (end 1 1)))))')
        self.new_fp = root/"source.kicad_mod"
        self.new_fp.write_text('(footprint "source" (layer "B.Cu"))')
        for action in ("critical", "warning", "information", "question"):
            dialog = patch.object(QMessageBox, action, return_value=QMessageBox.Cancel)
            dialog.start()
            self.addCleanup(dialog.stop)
        self.timer = QTimer()
        self.timer.timeout.connect(self.close_failed_operations)
        self.timer.start(25)
        self.addCleanup(self.timer.stop)

    def close_failed_operations(self):
        for d in self.app.topLevelWidgets():
            if d.isVisible() and getattr(d, "error", None) and hasattr(d, "task") and not d.task.isRunning():
                d.reject()

    def write_parts(self):
        self.symbols.write_text(
            '(kicad_symbol_lib (version 20211014) (generator test)\n'
            '(symbol "A" (property "MPN" "A") (property "Value" "old") '
            '(property "Footprint" "Parts:A") (property "Odoo-ID" "42") '
            '(property "Search" "custom_tag") (property "FT Rotation Offset" "90"))\n'
            '(symbol "B" (property "MPN" "B") (property "Value" "B") (property "Footprint" "Parts:B")))'
        )

    def props(self):
        return symbol_records(self.symbols.read_text())[0]["properties"]

    def footprint(self, name, offset=None):
        target = self.lib.footprints/(name+".kicad_mod")
        block = "" if offset is None else f'(model "external.step" (offset (xyz {offset} 0 0)) (rotate (xyz 0 0 0)))'
        target.write_text(f'(footprint "{name}" {block})')
        return target

    def editor(self):
        self.w = ApiumLibraryManager(self.store)
        self.addCleanup(self.close_window)
        self.w.git_controller.timer.stop()
        self.w.tabs.setCurrentWidget(self.w.edit_tab)
        return self.w.edit_tab

    def close_window(self):
        with patch.object(self.w, "_confirm_draft", return_value=True):
            self.w.close()
        self.w.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_edit_without_model(self):
        self.footprint("A")
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e.edit_value.setText("new")
        e._save_changes()
        self.assertEqual(self.props()["Value"], "new")

    def test_reassign_footprint_leaves_target_untouched(self):
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e.edit_footprint.setText("Parts:B")
        before = self.b.read_bytes()
        e._save_changes()
        self.assertEqual(self.props()["Footprint"], "Parts:B")
        self.assertEqual(self.b.read_bytes(), before)

    def test_reassign_never_applies_the_original_transform(self):
        before = self.b.read_bytes()
        self.assertTrue(ops.save_part("A", {"Footprint": "Parts:B"}, {"x": 2}))
        self.assertEqual(self.b.read_bytes(), before)
        self.assertFalse(ops.save_part("missing", {}))

    def test_unassigned_symbol_cannot_replace_unrelated_footprint(self):
        self.symbols.write_text(self.symbols.read_text().replace('"Parts:A"', '""'))
        before = self.a.read_bytes()
        with self.assertRaises(ValueError):
            pp.update_part_geometry_from_file("A", "", self.new_fp, "footprint", {"Footprint": "Parts:A"})
        self.assertEqual(self.a.read_bytes(), before)

    def test_staged_deletion_does_not_fall_back_to_original_model(self):
        from apium_lib.library_transactions import LibraryTransaction, LibraryValidationError
        self.lib.models.mkdir()
        target = self.lib.models / "A.step"
        target.write_bytes(b"test")
        self.a.write_text('(footprint "A" (model "' + self.lib.model_reference("A.step") + '"))')
        with self.assertRaises(LibraryValidationError):
            with LibraryTransaction(self.lib, "fix: Check removal", lazy_models=True) as transaction:
                staged = transaction.staged.models / target.name
                transaction.materialize_model(staged)
                staged.unlink()
        self.assertEqual(target.read_bytes(), b"test")

    def test_draft_survives_selection_cancel(self):
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e.edit_value.setText("draft")
        self.assertTrue(self.w.git_controller.form_open())
        e.list_widget.setCurrentRow(1)
        e.list_widget.setCurrentRow(0)
        self.assertEqual(e.edit_value.text(), "draft")

    def test_cancel_click_and_search_preserves_draft_and_highlight(self):
        e = self.editor()
        self.w.show()
        self.app.processEvents()
        view = e.list_widget
        view.setCurrentRow(0)
        e.edit_value.setText("draft")
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualRect(view.item(1)).center())
        self.assertEqual([i.row() for i in view.selectedIndexes()], [0])
        self.assertEqual(view.currentItem().row(), 0)
        e.search_field.setText("B")
        e.search_components()
        self.assertEqual(e.search_field.text(), "")
        self.assertEqual(e.edit_value.text(), "draft")
        self.assertEqual(view.count(), 2)

    def test_save_while_changing_selection_updates_only_old_part(self):
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e.edit_value.setText("draft")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Save):
            e.list_widget.setCurrentRow(1)
        self.assertEqual(e.edit_value.text(), "B")
        self.assertEqual(self.props()["Value"], "draft")

    def test_multiline_edit_preserves_other_axes_and_second_model(self):
        original = ('(footprint "A" (model "first.step" (offset\n (xyz 1.23456789 2 3)\n ))'
                    ' (model "second.step" (offset (xyz 4 5 6))))')
        self.a.write_bytes(original.encode())
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e._set_unit_mode("inch")
        e._set_unit_mode("mm")
        self.assertFalse(e.has_draft())
        e.off_spins[1].setValue(8)
        e._save_changes()
        self.assertEqual(self.a.read_bytes(), original.replace(" 2 3", " 8.0 3").encode())

    def test_external_library_name_never_resolves_to_local_file(self):
        self.assertIsNone(ops.get_footprint_filename("Other:A"))
        self.assertIsNone(ops.get_footprint_filename("Parts:../A"))

    def test_shared_footprint_change_requires_confirmation(self):
        self.symbols.write_text(self.symbols.read_text().replace("Parts:B", "Parts:A"))
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        before = self.a.read_bytes()
        e.off_spins[0].setValue(7)
        e._save_changes()
        self.assertEqual(self.a.read_bytes(), before)
        self.assertTrue(e.has_draft())

    def test_external_change_between_search_and_selection(self):
        e = self.editor()
        self.symbols.write_text(self.symbols.read_text().replace('"old"', '"external"'))
        e.list_widget.setCurrentRow(0)
        e.edit_desc.setPlainText("a change")
        e._save_changes()
        self.assertEqual(self.props()["Value"], "external")
        e.search_btn.click()
        e.list_widget.setCurrentRow(0)
        self.assertEqual(e.edit_value.text(), "external")

    def test_search_terms_survive_description_change(self):
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e.edit_desc.setPlainText("a change")
        e._save_changes()
        self.assertEqual(self.props()["Description"], "a change")
        self.assertIn("custom_tag", self.props()["Search"])

    def test_fractional_rotation_survives_save(self):
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        with patch("apium_lib.gui.tabs.edit_tab.QInputDialog.getDouble", return_value=(22.5, True)):
            e._on_set_jlc_rotation()
        e._save_changes()
        self.assertEqual(float(self.props()["FT Rotation Offset"]), 22.5)

    def test_geometry_refresh_selects_the_updated_part(self):
        e = self.editor()
        e.list_widget.setCurrentRow(1)
        e._on_geometry_update_finished(True, "updated", "B")
        self.assertEqual(e.edit_mpn.text(), "B")

    def test_online_geometry_success_replaces_footprint(self):
        def fake(lcsc, ref_dir):
            folder = ref_dir/"temp_footprint.pretty"
            folder.mkdir()
            (folder/"incoming.kicad_mod").write_bytes(self.new_fp.read_bytes())
            return True

        with patch.object(pp, "import_component", side_effect=fake):
            success, message = pp.update_part_geometry("A", "C2345", "C1234", "footprint", self.root/"dl")
        self.assertTrue(success, message)
        self.assertIn("B.Cu", self.a.read_text())

    def test_manual_duplicate_preserves_original_files(self):
        before = self.a.read_bytes()
        ops.import_manual_part(self.source, self.new_fp, None, "A", {"MPN": "A"})
        self.assertEqual(self.a.read_bytes(), before)

    def test_symbol_geometry_preserves_custom_fields(self):
        before = self.props()
        ok, message = pp.update_part_geometry_from_file(
            "A", "", self.source, "symbol", {"MPN": "A", "Value": "old", "Footprint": "Parts:A"})
        self.assertTrue(ok, message)
        self.assertIn('(symbol "A_1_1" (rectangle', self.symbols.read_text())
        after = self.props()
        keys = ("Odoo-ID", "FT Rotation Offset", "Search")
        self.assertEqual([after.get(k) for k in keys], [before[k] for k in keys])

    def test_broken_symbols_keep_settings_available(self):
        self.symbols.write_text('(kicad_symbol_lib (symbol "unfinished"')
        self.w = ApiumLibraryManager(self.store)
        self.addCleanup(self.close_window)
        self.assertTrue(self.w.settings_button.isEnabled())
        self.assertFalse(self.w.edit_tab.isEnabled())

    def test_switch_away_from_missing_library(self):
        second = self.root / "other"
        second.mkdir()
        (second / "Other.pretty").mkdir()
        (second / "Other.kicad_sym").write_text('(kicad_symbol_lib (symbol "X"))')
        other = config.LibraryPaths.discover(second)
        self.store.save(config.AppSettings(libraries=[self.lib, other], active_root=str(self.lib.root)))
        self.symbols.unlink()
        self.w = ApiumLibraryManager(self.store)
        self.addCleanup(self.close_window)
        self.w.library_selector.setCurrentIndex(1)
        self.assertEqual(self.w.settings.active_library, other)
        self.assertTrue(self.w.edit_tab.isEnabled())

    def test_metadata_save_preserves_multiline_model(self):
        self.a.write_text('(footprint "A" (model "external.step"\n (offset\n  (xyz 2 0 0)\n )\n '
                          '(rotate\n  (xyz 0 0 10)\n )\n))')
        before = self.a.read_bytes()
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        e.edit_desc.setPlainText("a change")
        e._save_changes()
        self.assertEqual(self.props()["Description"], "a change")
        self.assertEqual(self.a.read_bytes(), before)

    def test_delete_stale_selection_keeps_replacement(self):
        old = "3af9d33c-1d3f-4efb-9ffb-f12f22fa57dd"
        new = "3af9d33c-1d3f-4efb-9ffb-f12f22fa57de"
        self.symbols.write_text(f'(kicad_symbol_lib (symbol "A" (property "ApiumPartId" "{old}")))')
        selected = ops.parse_symbols_from_library(self.symbols)[0]
        self.symbols.write_text(self.symbols.read_text().replace(old, new))
        before = self.symbols.read_bytes()
        try:
            ops.remove_part(selected)
        except (ValueError, RuntimeError):
            pass
        self.assertEqual(self.symbols.read_bytes(), before)

    def test_fetch_does_not_block_or_write_to_a_new_selection(self):
        self.symbols.write_text(self.symbols.read_text().replace('(symbol "A"',
                                '(symbol "A" (property "LCSC" "C123")'))
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        ready = threading.Event()
        observed = []

        def fetch(*args, **kwargs):
            observed.append((threading.get_ident(), ready.wait(2)))
            return {"mpn": "late"}

        with patch("apium_lib.gui.tabs.edit_tab.fetch_part_info", side_effect=fetch):
            e.fetch_mpn_btn.click()
            e.list_widget.setCurrentRow(1)
            ready.set()
            for _ in range(300):
                if not live_tasks():
                    break
                QTest.qWait(10)
        self.assertFalse(live_tasks())
        self.assertTrue(observed[0][1])
        self.assertNotEqual(observed[0][0], threading.get_ident())
        self.assertEqual(e.edit_mpn.text(), "B")

    def test_pin_mapping_runs_outside_gui_thread(self):
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        ready = threading.Event()
        observed = []

        def update(*args, **kwargs):
            observed.append((threading.get_ident(), ready.wait(2)))
            return True

        QTimer.singleShot(20, ready.set)
        with patch("apium_lib.gui.tabs.edit_tab.update_symbol_and_footprint_pins", side_effect=update):
            self.assertTrue(e._save_pin_mapping())
        self.assertTrue(observed[0][1])
        self.assertNotEqual(observed[0][0], threading.get_ident())

    def test_index_shared_across_tabs_and_item_copies_are_isolated(self):
        e = self.editor()
        model = e.list_widget.model()
        self.assertIs(model.snapshot, self.w.remove_tab.list_widget.model().snapshot)
        e.list_widget.item(0).data(Qt.UserRole)["properties"]["Value"] = "modified"
        self.assertEqual(model.snapshot.rows[0]["properties"]["Value"], "old")
        with patch.object(model, "replace") as reset:
            self.w.tabs.setCurrentWidget(self.w.remove_tab)
            self.w.tabs.setCurrentWidget(e)
            reset.assert_not_called()

    def test_result_links_and_copy_work_without_row_widgets(self):
        from PyQt5.QtGui import QContextMenuEvent
        from PyQt5.QtWidgets import QMenu
        self.symbols.write_text(self.symbols.read_text().replace('(symbol "A"',
                                '(symbol "A" (property "LCSC" "C123")'))
        view = self.editor().list_widget
        self.w.show()
        self.app.processEvents()
        view.setCurrentRow(0)
        index = view.currentIndex()
        actions = {action: rect.center() for rect, _, _, action in view.itemDelegate().layout(
            index, view.visualRect(index), view.fontMetrics()) if action}
        with patch("apium_lib.gui.result_widget.webbrowser.open") as opened:
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=actions["open"])
            QTest.keyClick(view, Qt.Key_Return)
            self.assertEqual(opened.call_count, 2)
            self.assertTrue(opened.call_args.args[0].endswith("=C123"))
        with patch.object(QApplication, "clipboard") as clipboard, patch("apium_lib.gui.result_widget.CopiedTooltip"):
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=actions["copy"])
            QTest.keyClick(view, Qt.Key_C, Qt.ControlModifier)
            with patch.object(QMenu, "exec_", lambda menu, pos: menu.actions()[0]):
                view.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, actions["copy"]))
            self.assertEqual(clipboard.return_value.setText.call_count, 3)
            clipboard.return_value.setText.assert_called_with("C123")

    def test_metadata_fetches_share_one_response_and_keep_manual_edits(self):
        self.symbols.write_text(self.symbols.read_text().replace('(symbol "A"',
                                '(symbol "A" (property "LCSC" "C123")'))
        e = self.editor()
        e.list_widget.setCurrentRow(0)
        data = {"manufacturer": "Test", "mpn": "X", "package": "0603"}
        with patch("apium_lib.gui.tabs.edit_tab.fetch_part_info", return_value=data) as fetch:
            e.fetch_mfr_btn.click()
            e.fetch_mpn_btn.click()
            e.edit_package.setText("manual")
            for _ in range(300):
                if not live_tasks():
                    break
                QTest.qWait(10)
        fetch.assert_called_once_with("C123", include_status=False)
        self.assertEqual(e.edit_mfr.text(), "Test")
        self.assertEqual(e.edit_mpn.text(), "X")
        self.assertEqual(e.edit_package.text(), "manual")

    def test_background_index_no_row_widgets_and_duplicate_flags_survive_filter(self):
        from PyQt5.QtWidgets import QWidget
        from apium_lib.search import library_index
        parts = "".join(f'(symbol "P{i}" (property "MPN" "Shared") '
                        f'(property "LCSC" "C{i}"))' for i in range(1000))
        self.symbols.write_text("(kicad_symbol_lib " + parts + ")")
        observed = []

        def load(path):
            observed.append(threading.get_ident())
            return library_index(path)

        with patch("apium_lib.gui.main_window.library_index", side_effect=load):
            e = self.editor()
            for _ in range(500):
                if not live_tasks():
                    break
                QTest.qWait(10)
        self.assertNotEqual(observed[0], threading.get_ident())
        self.assertEqual(e.list_widget.count(), 1000)
        self.assertLess(len(e.list_widget.findChildren(QWidget)), 20)
        e.search_field.setText("C999")
        e.search_components()
        self.assertEqual(e.list_widget.count(), 1)
        self.assertTrue(e.list_widget.model().duplicates["P999"])

    def test_cache_reuses_content_and_rechecks_modified_geometry(self):
        from apium_lib import footprint_summary as cache
        from apium_lib.library_transactions import validate_assets, LibraryValidationError
        from apium_lib.sexpr import parse
        self.a.write_text('(footprint "CacheTest" (pad "1" smd rect))')
        with patch.object(cache, "parse", wraps=parse) as parser:
            validate_assets(self.lib)
            first = parser.call_count
            validate_assets(self.lib)
            self.assertEqual(parser.call_count, first)
            self.a.write_text('(footprint "CacheTest" (pad "2" smd rect))')
            validate_assets(self.lib)
            self.assertEqual(parser.call_count, first + 1)
        self.a.write_text('(footprint "A" (model "' + self.lib.model_reference("A.step") + '"))')
        self.lib.models.mkdir()
        target = self.lib.models / "A.step"
        target.write_bytes(b"test")
        validate_assets(self.lib)
        target.unlink()
        with self.assertRaises(LibraryValidationError):
            validate_assets(self.lib)

    def test_logo_summary_skips_only_complete_generated_triangles(self):
        from apium_lib.footprint_summary import footprint_summary
        triangle = ('  (fp_poly (pts (xy 0 0) (xy -0.5 0) (xy 1 1)) (stroke (width 0) (type solid)) '
                    '(fill solid) (layer "F.SilkS") (uuid "3af9d33c-1d3f-4efb-9ffb-f12f22fa57dd"))')
        text = '(footprint "Logo" (tags "apium-logo-family:test")\n' + triangle + '\n (pad "1" smd rect))'
        self.a.write_text(text)
        summary = footprint_summary(self.a)
        self.assertEqual(summary.pads, {"1"})
        self.assertEqual(summary.tags, "apium-logo-family:test")
        self.a.write_text(text.replace(triangle, triangle[:-1]))
        with self.assertRaises(ValueError):
            footprint_summary(self.a)

    def test_add_disables_parallel_imports(self):
        self.editor()
        tab = self.w.add_tab
        tab._on_search_complete("C1234", {"mpn": "X"}, {})
        with patch("apium_lib.gui.tabs.add_tab.AddPartWorker") as worker:
            tab.add_btn.click()
            tab.add_edit_btn.click()
            self.assertEqual(worker.call_count, 1)
            self.assertFalse(tab.manual_import_btn.isEnabled())


if __name__ == "__main__":
    unittest.main(verbosity=2)
