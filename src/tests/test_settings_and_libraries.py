"""Settings persistence, library isolation and GUI selection regression checks."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontDatabase, QFont
from PyQt5.QtTest import QTest
from apium_lib import config
from apium_lib.library_ops import copy_manual_footprint, update_symbol_properties, import_manual_part
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.gui.settings_dialog import SettingsDialog
from apium_lib.gui.workers import AddPartWorker
from apium_lib.cli import main as cli


def make_library(base, name):
    root=Path(base)/name
    symbols=root/"symbols"/(name+".kicad_sym")
    footprints=root/"footprints"/(name+".pretty")
    symbols.parent.mkdir(parents=True)
    footprints.mkdir(parents=True)
    symbols.write_text(f'(kicad_symbol_lib (version 20211014) (generator test)\n (symbol "{name}Part" (property "Value" "{name}") (symbol "{name}Part_1_1" (pin input line (at 0 0 0) (length 2.54) (name "IN") (number "1")))))',encoding="utf-8")
    return config.LibraryPaths.discover(root)


class SettingsLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        if not QFontDatabase().families():
            path=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts/arial.ttf"
            if path.exists():
                QFontDatabase.addApplicationFont(str(path))
                cls.app.setFont(QFont("Arial",10))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        state = patch.dict(os.environ, {"APIUM_MANAGER_STATE_ROOT": str(Path(self.temp.name)/"state")})
        state.start()
        self.addCleanup(state.stop)
        self.a=make_library(self.temp.name,"Alpha")
        self.b=make_library(self.temp.name,"Beta")
        self.old=config._selected
        config.set_active_library(self.a)
        self.store=config.SettingsStore(Path(self.temp.name)/"settings.json")
        self.settings=config.AppSettings("English",False,[self.a,self.b],str(self.a.root))

    def tearDown(self):
        config.set_active_library(self.old)
        self.app.setStyleSheet("")
        self.temp.cleanup()

    def test_settings_round_trip_and_invalid_save_is_atomic(self):
        self.store.save(self.settings)
        restored=self.store.load()
        self.assertEqual(restored,self.settings)
        before=self.store.path.read_bytes()
        self.settings.libraries.append(self.a)
        with self.assertRaises(ValueError):self.store.save(self.settings)
        self.assertEqual(self.store.path.read_bytes(),before)

    def test_discovery_and_model_paths_follow_library(self):
        self.assertEqual(self.a.model_reference("Part.step"),"${ALPHA_LIB}/3dmodels/Part.step")
        extra=self.a.symbols.parent/"Extra.kicad_sym"
        extra.write_text("(kicad_symbol_lib)")
        with self.assertRaises(ValueError):config.LibraryPaths.discover(self.a.root)
        outside=config.LibraryPaths(self.a.name,self.a.root,self.b.symbols,self.a.footprints,self.a.models,self.a.model_variable)
        with self.assertRaises(ValueError):outside.validate()

    def test_edits_and_manual_import_only_touch_selected_library(self):
        original=self.a.symbols.read_bytes()
        config.set_active_library(self.b)
        self.assertTrue(update_symbol_properties(config.get_library().symbols,"BetaPart",{"Value":"Changed"}))
        source=Path(self.temp.name)/"source.kicad_mod"
        source.write_text('(footprint "source" (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))')
        self.assertEqual(copy_manual_footprint(source,config.get_library().footprints.parent,"Test"),"Beta:Test")
        self.assertIn("${BETA_LIB}/3dmodels/Test.step",(self.b.footprints/"Test.kicad_mod").read_text())
        model=Path(self.temp.name)/"source.step"
        model.write_text("ISO-10303-21;END-ISO-10303-21;")
        self.assertTrue(import_manual_part(self.a.symbols,source,model,"Imported",{"MPN":"Imported"}))
        self.assertTrue((self.b.models/"Imported.step").is_file())
        self.assertEqual(self.a.symbols.read_bytes(),original)
        self.assertFalse((self.a.footprints/"Test.kicad_mod").exists())
        self.assertFalse(self.a.models.exists())

    def test_worker_keeps_library_selected_at_creation(self):
        worker=AddPartWorker("C1234")
        config.set_active_library(self.b)
        observed=[]
        def process(*args,**kwargs):
            observed.append(config.get_library())
            return True,"Part"
        with patch("apium_lib.gui.workers.process_part",side_effect=process):worker.run()
        self.assertEqual(observed,[self.a])
        self.assertEqual(config.get_library(),self.b)

    def test_cli_failure_returns_nonzero_and_selects_requested_library(self):
        with patch.object(config.SettingsStore, "load", return_value=self.settings), \
             patch.object(sys, "argv", ["apium-add-part", "--library", "Beta", "C1234"]), \
             patch.object(cli, "process_part", return_value=(False, "Missing geometry")) as process, \
             self.assertRaises(SystemExit) as exit_result:
            cli.main()
        self.assertEqual(exit_result.exception.code, 1)
        self.assertEqual(config.get_library(), self.b)
        self.assertFalse(process.call_args.args[1].exists())

    def test_cli_success_returns_zero(self):
        with patch.object(config.SettingsStore, "load", return_value=self.settings), \
             patch.object(sys, "argv", ["apium-add-part", "C1234"]), \
             patch.object(cli, "process_part", return_value=(True, "Imported")), \
             self.assertRaises(SystemExit) as exit_result:
            cli.main()
        self.assertEqual(exit_result.exception.code, 0)

    def test_selector_refreshes_lists_and_blocks_switch_while_busy(self):
        self.store.save(self.settings)
        window=ApiumLibraryManager(self.store)
        try:
            self.assertFalse(window.settings_button.icon().isNull())
            window.library_selector.setCurrentIndex(1)
            self.assertEqual(config.get_library(),self.b)
            self.assertEqual(window.edit_tab.list_widget.item(0).data(256)["name"],"BetaPart")
            self.assertEqual(window.remove_tab.list_widget.item(0).data(256)["name"],"BetaPart")
            self.assertEqual(self.store.load().active_library,self.b)
            with patch.object(window,"_busy",return_value=True):window.library_selector.setCurrentIndex(0)
            self.assertEqual(config.get_library(),self.b)
            self.assertEqual(window.library_selector.currentIndex(),1)
        finally:window.close()

    def test_settings_dialog_theme_and_language(self):
        dialog=SettingsDialog(self.settings)
        self.assertEqual(dialog.language.count(),4)
        self.assertEqual(dialog.language.currentText(),"English")
        dialog.theme_switch.setChecked(True)
        result=dialog.read_settings()
        self.assertTrue(result.dark_mode)
        self.assertEqual(result.libraries,[self.a,self.b])
        dialog.reject()
        self.assertFalse(self.settings.dark_mode)

    def test_empty_settings_keeps_settings_accessible(self):
        self.store.save(config.AppSettings())
        window=ApiumLibraryManager(self.store)
        try:
            self.assertEqual(window.library_selector.count(),0)
            self.assertTrue(window.settings_button.isEnabled())
            self.assertFalse(window.add_tab.isEnabled())
            self.assert_tab_navigation(window)
        finally:window.close()

    def assert_tab_navigation(self, window):
        window.show()
        self.app.processEvents()
        self.assertIs(window.tabs.currentWidget(), window.add_tab)
        bar = window.tabs.tabBar()
        for tab in (window.remove_tab, window.edit_tab, window.extras_tab, window.add_tab):
            index = window.tabs.indexOf(tab)
            self.assertTrue(window.tabs.isTabEnabled(index))
            QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(index).center())
            self.assertIs(window.tabs.currentWidget(), tab)

    def test_startup_selects_add_and_all_tabs_are_clickable(self):
        self.store.save(self.settings)
        window = ApiumLibraryManager(self.store)
        try:
            self.assert_tab_navigation(window)
        finally:
            window.close()

    def test_missing_library_keeps_add_selected_and_navigation_available(self):
        self.store.save(self.settings)
        symbols = self.a.symbols.read_bytes()
        self.a.symbols.unlink()
        window = ApiumLibraryManager(self.store)
        try:
            self.assertIn("missing paths", window.statusBar().currentMessage())
            with patch.object(window.edit_tab, "search_components") as edit_search, \
                 patch.object(window.remove_tab, "search_components") as remove_search:
                self.assert_tab_navigation(window)
            edit_search.assert_not_called()
            remove_search.assert_not_called()
            for index in range(window.tabs.count()):
                self.assertFalse(window.tabs.widget(index).isEnabled())
            self.assertTrue(window.settings_button.isEnabled())
            window.tabs.setCurrentWidget(window.extras_tab)
            self.a.symbols.write_bytes(symbols)
            window._refresh_library()
            window.git_controller.update_controls()
            self.assertIs(window.tabs.currentWidget(), window.extras_tab)
            for index in range(window.tabs.count()):
                self.assertTrue(window.tabs.widget(index).isEnabled())
            self.assertEqual(window.edit_tab.list_widget.item(0).data(256)["name"], "AlphaPart")
        finally:
            window.close()

if __name__=="__main__":unittest.main()
