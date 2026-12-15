"""Localization coverage, persistence and unchanged electrical identities."""
import ast
import json
import os
import re
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from string import Formatter
import tempfile
import sys
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QCoreApplication, QEvent, Qt
from PyQt5.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel
from apium_lib import config
from apium_lib.localization import LANGUAGES, catalog, install_language, tr
from apium_lib import localization
from apium_lib.footprint_validator import validate_footprint
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.gui.settings_dialog import SettingsDialog
from apium_lib.gui.dialogs import ManualImportDialog, GeometryReferenceDialog, ReferenceSelectionDialog, UnitKeypadDialog
from apium_lib.gui.mapping_dialog import PadMappingDialog
from apium_lib.symbol_parser import PIN_MODES


class LocalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        # Flush windows and the replaced translation-specific tab trees while
        # QApplication is still alive and before resetting its stylesheet.
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        install_language(self.app, "English")
        config.set_active_library(None)
        self.app.setStyleSheet("")

    def test_catalogs_cover_source_templates_and_preserve_placeholders(self):
        english = catalog("English")
        def fields(text):
            return sorted(field for _, field, _, _ in Formatter().parse(text) if field)
        for language in LANGUAGES:
            translated = catalog(language)
            self.assertEqual(set(english), set(translated))
            for source, target in translated.items():
                with self.subTest(language=language, source=source):
                    self.assertTrue(target.strip())
                    self.assertEqual(fields(source), fields(target))
                    self.assertEqual(re.findall(r"<[^>]+>", source), re.findall(r"<[^>]+>", target))
                    self.assertEqual(re.findall(r"%\d+", source), re.findall(r"%\d+", target))
        source_root = Path(config.__file__).parent
        for path in source_root.rglob("*.py"):
            if "tests" in path.parts: continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args and isinstance(node.args[0], ast.Constant):
                    self.assertIn(node.args[0].value, english, str(path))

    def test_language_preferences_round_trip_and_unknown_language_falls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            store = config.SettingsStore(Path(directory) / "settings.json")
            for language in LANGUAGES:
                store.save(config.AppSettings(language=language))
                self.assertEqual(store.load().language, language)
            store.path.write_text(json.dumps({"language": "unsupported"}), encoding="utf-8")
            self.assertEqual(store.load().language, "English")
            with self.assertRaises(ValueError):
                config.AppSettings(language="unsupported").validate()

    def test_tabs_dialogs_and_qt_buttons_in_all_languages(self):
        for language in LANGUAGES:
            with self.subTest(language=language):
                install_language(self.app, language)
                self.assertFalse(self.app.testAttribute(Qt.AA_DontUseNativeDialogs))
                store = config.SettingsStore()
                with patch.object(store, "load", return_value=config.AppSettings(language=language)):
                    window = ApiumLibraryManager(store)
                self.assertEqual(window.tabs.tabText(0), tr("Add"))
                self.assertEqual(window.edit_tab.save_btn.text(), tr("Save Changes"))
                self.assertEqual(window.remove_tab.remove_btn.text(), tr("Remove Selected"))
                self.assertEqual(window.settings_button.toolTip(), tr("Settings"))
                settings = SettingsDialog(window.settings)
                self.assertEqual(settings.language.currentData(), language)
                self.assertEqual(settings.read_settings().language, language)
                for index, column in enumerate(SettingsDialog.COLUMNS):
                    self.assertIn(column, catalog(language))
                    self.assertEqual(settings.table.horizontalHeaderItem(index).text(), tr(column))
                for dialog in [settings, ManualImportDialog(), GeometryReferenceDialog("symbol"), ReferenceSelectionDialog({}), UnitKeypadDialog()]:
                    self.assertTrue(dialog.windowTitle())
                    dialog.close()
                    dialog.deleteLater()
                self.assertEqual(QCoreApplication.translate("QPlatformTheme", "Cancel"), tr("Cancel"))
                buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
                self.assertEqual(buttons.button(QDialogButtonBox.Save).text().replace("&", ""), tr("Save"))
                window.close()
                window.deleteLater()

    def test_language_change_from_settings_refreshes_main_window(self):
        with tempfile.TemporaryDirectory() as directory:
            store = config.SettingsStore(Path(directory) / "settings.json")
            store.save(config.AppSettings())
            window = ApiumLibraryManager(store)
            try:
                for language in ("German", "Mandarin", "Spanish", "English"):
                    def accept(dialog):
                        dialog.language.setCurrentIndex(dialog.language.findData(language))
                        dialog.accept()
                        return QDialog.Accepted
                    with patch.object(SettingsDialog, "exec_", accept):
                        window._open_settings()
                    self.assertEqual(store.load().language, language)
                    self.assertEqual(window.tabs.tabText(2), tr("Edit"))
                    self.assertEqual(window.windowTitle(), tr("Apium KiCad Library Manager"))
                    self.assertEqual(window.statusBar().currentMessage(), tr("Open Settings to add a library folder."))
            finally:
                window.close()
                window.deleteLater()

    def test_translated_combos_preserve_kicad_values(self):
        with tempfile.TemporaryDirectory() as directory:
            footprint = Path(directory) / "part.kicad_mod"
            footprint.write_text('(footprint "part" (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")))', encoding="utf-8")
            body = '(symbol "Part" (symbol "Part_1_1" (pin input line (at 0 0 0) (length 2.54) (name "IN") (number "1"))))'
            for language in LANGUAGES:
                install_language(self.app, language)
                store = config.SettingsStore()
                with patch.object(store, "load", return_value=config.AppSettings(language=language)):
                    window = ApiumLibraryManager(store)
                for status in ("Unknown", "Basic", "Extended"):
                    combo = window.edit_tab.edit_jlc
                    combo.setCurrentIndex(combo.findData(status))
                    self.assertEqual(combo.currentData(), status)
                    self.assertEqual(combo.currentText(), tr(status))
                dialog = PadMappingDialog(body, str(footprint))
                combo = dialog.table.cellWidget(0, 2)
                for mode in PIN_MODES:
                    combo.setCurrentIndex(combo.findData(mode))
                    self.assertEqual(dialog.mode_mapping.get("1", dialog.original_modes["1"]), mode)
                    self.assertEqual(combo.currentText(), tr(mode))
                dialog.close()
                dialog.deleteLater()
                window.close()
                window.deleteLater()

    def test_runtime_values_are_not_translated_or_reformatted(self):
        install_language(self.app, "Mandarin")
        value = "Part {braces} Ω / C1234"
        self.assertEqual(tr("Part found: {p0}", p0=value), "已找到元件：" + value)
        self.assertEqual(tr("An unknown message"), "An unknown message")

    def test_resource_lookup_for_frozen_and_installed_applications(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frozen = root / "bundle" / "resource" / "localization"
            installed = root / "prefix" / "share" / "apium_library_manager" / "localization"
            frozen.mkdir(parents=True)
            installed.mkdir(parents=True)
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", str(root / "bundle"), create=True):
                self.assertEqual(localization.catalog_directory(), frozen)
            with patch.object(sys, "frozen", False, create=True), patch.object(localization, "__file__", str(root / "site-packages" / "apium_lib" / "localization.py")), patch.object(sys, "prefix", str(root / "prefix")):
                self.assertEqual(localization.catalog_directory(), installed)

    def test_validation_errors_follow_gui_language_without_network_access(self):
        for language in LANGUAGES:
            install_language(self.app, language)
            with patch("apium_lib.footprint_validator.EasyEDAClient") as client:
                result = validate_footprint("invalid")
                client.assert_not_called()
            self.assertFalse(result["valid"])
            self.assertEqual(result["warning"], tr("Invalid LCSC number"))
