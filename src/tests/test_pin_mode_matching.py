"""Real component regressions, conservative recommendations, GUI and atomic saves."""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontDatabase, QFont
from PyQt5.QtWidgets import QApplication, QDialog, QPushButton

from apium_lib import config
from apium_lib.localization import LANGUAGES, install_language, tr
from apium_lib.pin_modes import apply_mode_changes, build_research_prompt, symbol_snapshot
from apium_lib.pin_mode_matching import CATEGORIES, match_pins, match_name, nc_family
from apium_lib.pin_mode_profiles import find_profile
from apium_lib.pin_mode_profiles import PROFILES
from apium_lib.pin_mode_audit import audit_library, render_report
from apium_lib.library_ops import update_symbol_pin_modes
from apium_lib.library_transactions import LibraryValidationError
from apium_lib.gui.pin_mode_dialog import PinModeMatchingDialog, PinModeHelpDialog
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.symbol_parser import PIN_MODES
from apium_lib.sexpr import symbol_records

FIXTURES = Path(__file__).parent / "fixtures" / "pin_mode_examples.kicad_sym"


def simple_symbol(names, modes=None, metadata=None):
    modes = modes or ["unspecified"] * len(names)
    props = " ".join(f'(property {json.dumps(k)} {json.dumps(v)})' for k, v in (metadata or {}).items())
    pins = " ".join(f'(pin {mode} line (at {i * 5} 0 0) (length 2.54) '
                    f'(name {json.dumps(name)}) (number "{i+1}"))' for i, (name, mode) in enumerate(zip(names, modes)))
    return f'(kicad_symbol_lib (symbol "Example" {props} (symbol "Example_1_1" {pins})))'.encode()


class MatcherTests(unittest.TestCase):
    def fixture(self, name, category="IC"):
        snapshot = symbol_snapshot(FIXTURES.read_bytes(), name)
        return snapshot, {p.number: m for p, m in zip(snapshot.pins, match_pins(snapshot, category).values())}

    def test_supply_voltage_aliases_and_negative_cases(self):
        for name in ("VCC", "vss", "GND", "VDD1", "VDD_2", "GND2", "VDDA", "VSSA", "AVDD",
                     "DVDD", "VCCA", "VCCB", "VDD_IO", "VBAT", "3.3V", "+3.3V", "3.3", "3,3V", "3V3", "3_3V", "3V", "5V", "1V8", "−5V"):
            for category in ("IC", "MC"):
                with self.subTest(name=name, category=category):
                    self.assertEqual(match_name(name, category).automatic_mode, "power_in")
        for name in ("3", "5", "VIA", "VP", "VDD_OUT", "VREF+", "VCAP1", "VREG", "BST", "BOOT", "EP"):
            self.assertFalse(match_name(name, "IC").automatic_mode, name)
        self.assertEqual(match_name("VBUS", "IC", "Connector").automatic_mode, "passive")
        self.assertEqual(match_name("GND", "MC", "Connector").automatic_mode, "passive")
        self.assertFalse(match_name("3.3V", "Voltage Regulator").automatic_mode)
        self.assertEqual(match_name("-VOUT", "Voltage Regulator").automatic_mode, "power_out")

    def test_nc_names_are_recognized_without_unverified_assignment(self):
        for name in ("NC", "N.C", "N.C.", "N/C", "N_C", "NC1", "NC_2", "N.C.3"):
            self.assertEqual(nc_family(name), "NC")
            match = match_name(name, "IC")
            self.assertFalse(match.automatic_mode)
            self.assertEqual([c.mode for c in match.recommendations], ["free", "no_connect"])
            self.assertTrue(all(not c.certain for c in match.recommendations))
        for name in ("DU", "DNU", "RESERVED", "RSVD1"):
            self.assertEqual(nc_family(name), "RESERVED")
            self.assertFalse(match_name(name, "IC").automatic_mode)
        for name in ("DNC", "DO_NOT_CONNECT"):
            self.assertEqual(match_name(name, "IC").automatic_mode, "no_connect")
        self.assertEqual(self.fixture("TLV75533PDBVR")[1]["4"].automatic_mode, "free")
        self.assertEqual(self.fixture("MAX31865ATP_T")[1]["17"].automatic_mode, "no_connect")
        du = self.fixture("M24M01-RMN6TP")[1]["1"]
        self.assertFalse(du.automatic_mode)
        self.assertIn("VSS", du.recommendations[0].reason)

    def test_exact_profiles_and_contextual_signal_names(self):
        _, m = self.fixture("ADUM1411ARWZ-RL")
        self.assertEqual(m["3"].automatic_mode, "input")
        self.assertEqual(m["6"].automatic_mode, "output")
        _, m = self.fixture("M95640-DRDW8TP_K")
        self.assertEqual(m["2"].automatic_mode, "tri_state")
        self.assertEqual(m["5"].automatic_mode, "input")
        _, m = self.fixture("SN65HVD230DR")
        self.assertEqual(m["4"].automatic_mode, "output")
        self.assertEqual(m["5"].automatic_mode, "output")
        self.assertEqual(m["6"].automatic_mode, "bidirectional")
        _, m = self.fixture("SN74HCT125DR")
        self.assertEqual(m["1"].automatic_mode, "input")
        self.assertEqual(m["3"].automatic_mode, "tri_state")
        _, m = self.fixture("TXS0104EDR")
        self.assertEqual(m["2"].automatic_mode, "bidirectional")
        self.assertEqual(m["6"].automatic_mode, "free")
        _, m = self.fixture("LM73100RPWR")
        self.assertEqual(m["3"].automatic_mode, "open_collector")
        self.assertEqual(m["7"].automatic_mode, "output")
        self.assertEqual(m["10"].automatic_mode, "no_connect")

    def test_mcu_combined_names_and_multiple_recommendations(self):
        _, m = self.fixture("STM32G431RBT6", "MC")
        for pin in ("3", "4", "5", "6", "7", "61"):
            self.assertEqual(m[pin].automatic_mode, "bidirectional")
        self.assertEqual(m["15"].automatic_mode, "power_in")
        self.assertFalse(m["28"].automatic_mode)
        self.assertEqual([c.mode for c in m["28"].recommendations], ["input", "output"])

    def test_profile_guard_rejects_clone_package_and_pinout_mismatches(self):
        snapshot, _ = self.fixture("TLV75533PDBVR")
        for content in (FIXTURES.read_bytes().replace(b'(property "Manufacturer" "TI"', b'(property "Manufacturer" "CLONE"'),
                        FIXTURES.read_bytes().replace(b'"SOT-23-5"', b'"SOT-23-50"'),
                        FIXTURES.read_bytes().replace(b'(name "NC") (number "4")', b'(name "FB") (number "4")')):
            changed = symbol_snapshot(content, snapshot.name)
            profile, warning = find_profile(changed.metadata, changed.pins)
            self.assertIsNone(profile)
            self.assertTrue(warning)
        snapshot, m = self.fixture("AP2112K-3_3TRG1", "LDO")
        self.assertIsNone(find_profile(snapshot.metadata, snapshot.pins)[0])
        self.assertFalse(m["4"].automatic_mode)

    def test_common_outputs_and_special_analog_pins(self):
        _, m = self.fixture("BTS5030-1EJA")
        self.assertEqual([m[n].automatic_mode for n in ("6", "7", "8")], ["power_out", "passive", "passive"])
        self.assertIn("VS, not VSS", m["9"].recommendations[0].reason)
        _, m = self.fixture("SPX5205M5-L-5-0_TR")
        self.assertEqual(m["4"].automatic_mode, "output")
        self.assertIn("fixed 5 V", m["4"].recommendations[0].reason)
        for part, number, hint in (("AP63205WU-7", "6", "bootstrap"), ("HLW8112", "7", "reference"), ("SY6280AAAC", "3", "current limit")):
            match = self.fixture(part)[1][number]
            self.assertFalse(match.automatic_mode)
            self.assertIn(hint, match.warning)
            self.assertTrue(match.source)

    def test_context_guard_and_transistor_categories(self):
        self.assertFalse(match_name("VIN", "Resistor", "IC").automatic_mode)
        self.assertFalse(match_name("G", "Transistor", "SCR").automatic_mode)
        for name, mode in (("G", "input"), ("GATE", "input"), ("D2", "passive"), ("SOURCE", "passive")):
            self.assertEqual(match_name(name, "MOSFET", "MOSFET").automatic_mode, mode)
        for name in ("TXD", "RXD", "SCLK", "IRQ", "FAULT", "PG", "SDO/TX"):
            self.assertFalse(match_name(name, "IC").automatic_mode)
        for name in ("#CS", "CS#", "~{CS}", "1OE#", "EN", "RESET"):
            match = match_name(name, "IC")
            self.assertFalse(match.automatic_mode)
            self.assertEqual([c.mode for c in match.recommendations], ["input", "output", "tri_state"])
        self.assertEqual([c.mode for c in match_name("FAULT", "IC").recommendations], ["output", "open_collector", "input"])

    def test_stack_and_hidden_power_semantics(self):
        content = simple_symbol(["VCC", "VCC"]).replace(b'(at 5 0 0)', b'(at 0 0 0)').replace(b'(pin unspecified line (at 0 0 0)', b'(pin unspecified line hide (at 0 0 0)', 1)
        s = symbol_snapshot(content, "Example")
        m = match_pins(s, "IC")
        self.assertEqual(m[s.pins[0].identity].automatic_mode, "passive")
        self.assertEqual(m[s.pins[1].identity].automatic_mode, "power_in")
        hidden = symbol_snapshot(simple_symbol(["VCC"]).replace(b'line (at', b'line hide (at'), "Example")
        self.assertFalse(match_pins(hidden, "IC")[hidden.pins[0].identity].automatic_mode)

    def test_lossless_occurrences_and_research_prompt(self):
        content = b'(kicad_symbol_lib\r\n (symbol "Example" (symbol "Example_1_1" (pin unspecified line (name "A\\\"B") (number "01")))\r\n (symbol "Example_2_1" (pin unspecified line (name "GND") (number "01")))))'
        s = symbol_snapshot(content, "Example")
        self.assertEqual(len({p.identity for p in s.pins}), 2)
        self.assertEqual([p.unit for p in s.pins], [1, 2])
        updated = apply_mode_changes(content, "Example", {s.pins[1].identity: "power_in"}, s.file_hash)
        self.assertEqual(updated, content.replace(b'pin unspecified line (name "GND")', b'pin power_in line (name "GND")'))
        prompt = build_research_prompt(s)
        self.assertIn('"pin number": "01"', prompt)
        self.assertIn('"unit": 2', prompt)
        self.assertIn("Missing or invalid", prompt)
        self.assertNotIn("/C01.html", prompt)
        with self.assertRaises(ValueError):
            symbol_snapshot(content, "missing")
        with self.assertRaises(ValueError):
            apply_mode_changes(content, "Example", {s.pins[0].identity: "input,output"}, s.file_hash)
        with self.assertRaises(ValueError):
            apply_mode_changes(content, "Example", {(99,): "input"}, s.file_hash)

    def test_dynamic_reasons_are_in_all_language_catalogs(self):
        reasons = {r.reason for profile in PROFILES for r in profile.pins.values()}
        content = FIXTURES.read_bytes()
        snapshots = [symbol_snapshot(content, r["name"]) for r in symbol_records(content.decode())]
        snapshots += [symbol_snapshot(simple_symbol(["VCC", "NC", "DU", "FAULT", "3V3", "CS#", "SDA"]), "Example")]
        for snapshot in snapshots:
            for category in CATEGORIES:
                for match in match_pins(snapshot, category).values():
                    reasons.update(c.reason for c in match.recommendations)
                    if match.warning:
                        reasons.add(match.warning)
        for code in ("en", "de", "es", "zh_CN"):
            catalog = json.loads((Path(__file__).parents[2] / "resource/localization" / (code + ".json")).read_text(encoding="utf-8"))
            self.assertFalse(reasons - catalog.keys(), (code, reasons - catalog.keys()))

    def test_audit_counts_originally_undefined_and_existing_differences_separately(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "test.kicad_sym"
            original = simple_symbol(["VCC", "NC", "GND"], ["unspecified", "unspecified", "input"])
            path.write_bytes(original)
            data = audit_library(path)
            self.assertEqual((data[0]["automatic"], data[0]["remaining"], data[0]["mismatches"]), (1, 1, 1))
            self.assertEqual(path.read_bytes(), original)
            self.assertIn("Existing mode differences", render_report(path, data))


class PinModeDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if not QFontDatabase().families():
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
                cls.app.setFont(QFont("Arial", 10))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {"APIUM_MANAGER_STATE_ROOT": str(root / "state")})
        self.environment.start()
        self.path = root / "symbols.kicad_sym"
        (root / "parts.pretty").mkdir()
        self.library = config.LibraryPaths("Test", root, self.path, root / "parts.pretty", root / "3dmodels", "TEST_LIB")
        self.path.write_bytes(simple_symbol(["1", "VCC", "NC"], ["input", "unspecified", "unspecified"]))
        self.dialog = PinModeMatchingDialog(symbol_snapshot(self.path.read_bytes(), "Example"), self.library)

    def tearDown(self):
        self.dialog.close()
        self.environment.stop()
        self.temp.cleanup()
        install_language(self.app, "English")
        config.set_active_library(None)

    def test_readonly_identity_all_modes_multiple_candidates_and_reset(self):
        pins = self.dialog.snapshot.pins
        self.assertFalse(self.dialog.table.item(0, 0).flags() & Qt.ItemIsEditable)
        self.assertEqual(tuple(self.dialog.combos[pins[0].identity].itemData(i) for i in range(12)), PIN_MODES)
        self.dialog.auto_match("IC")
        self.assertEqual(self.dialog.selected_modes[pins[0].identity], "input")
        self.assertEqual(self.dialog.selected_modes[pins[1].identity], "power_in")
        self.assertEqual(self.dialog.selected_modes[pins[2].identity], "unspecified")
        buttons = self.dialog.table.cellWidget(2, 3).findChildren(QPushButton)
        self.assertEqual(len(buttons), 2)
        buttons[0].click()
        self.assertEqual(self.dialog.selected_modes[pins[2].identity], "free")
        self.dialog.auto_match("Resistor")
        self.assertEqual(self.dialog.selected_modes[pins[2].identity], "free")
        self.dialog.reset()
        self.assertEqual(list(self.dialog.selected_modes.values()), [p.mode for p in pins])
        self.assertFalse(self.dialog.manual)

    def test_explicit_unspecified_selection_is_protected_and_cancel_does_not_write(self):
        pin = self.dialog.snapshot.pins[1]
        self.dialog.combos[pin.identity].activated.emit(6)
        self.dialog.auto_match("IC")
        self.assertEqual(self.dialog.selected_modes[pin.identity], "unspecified")
        before = self.path.read_bytes()
        self.dialog.reject()
        self.assertEqual(self.path.read_bytes(), before)

    def test_save_single_types_with_unresolved_pin_without_footprint(self):
        self.dialog.auto_match("IC")
        self.dialog.save()
        self.assertEqual(self.dialog.result(), QDialog.Accepted)
        self.assertTrue(self.dialog.saved)
        self.assertEqual([p.mode for p in symbol_snapshot(self.path.read_bytes(), "Example").pins], ["input", "power_in", "unspecified"])
        self.assertEqual(list(self.library.footprints.iterdir()), [])

    def test_conflict_keeps_dialog_and_selections(self):
        self.dialog.auto_match("IC")
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        before = self.path.read_bytes()
        with patch("apium_lib.gui.pin_mode_dialog.QMessageBox.warning") as warning:
            self.dialog.save()
        warning.assert_called_once()
        self.assertFalse(self.dialog.saved)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("reload", self.dialog.status_label.text())
        self.assertIn("power_in", self.dialog.selected_modes.values())

    def test_failed_transaction_does_not_modify_library(self):
        before = self.path.read_bytes()
        s = self.dialog.snapshot
        with patch("apium_lib.library_transactions.validate_assets", side_effect=LibraryValidationError("invalid")):
            with self.assertRaises(LibraryValidationError):
                update_symbol_pin_modes(self.library, s.name, {s.pins[1].identity: "power_in"}, s.file_hash)
        self.assertEqual(self.path.read_bytes(), before)

    def test_prompt_help_and_localized_mode_values(self):
        for language in LANGUAGES:
            install_language(self.app, language)
            dialog = PinModeMatchingDialog(self.dialog.snapshot, self.library)
            dialog.copy_prompt()
            self.assertTrue(self.app.clipboard().text().startswith("Determine the correct KiCad"))
            self.assertIn('"pin name": "NC"', self.app.clipboard().text())
            self.assertEqual(dialog.windowTitle(), tr("Pin Mode Matching"))
            combo = next(iter(dialog.combos.values()))
            self.assertEqual(tuple(combo.itemData(i) for i in range(combo.count())), PIN_MODES)
            help_dialog = PinModeHelpDialog(dialog)
            self.assertEqual(help_dialog.windowTitle(), tr("Pin Mode Help"))
            help_dialog.close()
            dialog.close()

    def test_units_preview_selection_and_inherited_pins(self):
        content = b'(kicad_symbol_lib (symbol "Multi" (symbol "Multi_1_1" (pin unspecified line (name "IN") (number "1"))) (symbol "Multi_2_2" (pin unspecified line (name "OUT") (number "1")))))'
        d = PinModeMatchingDialog(symbol_snapshot(content, "Multi"), self.library)
        d.table.selectRow(1)
        self.assertEqual(d.unit_combo.currentData(), (2, 2))
        self.assertIn(d.snapshot.pins[1].identity, d.pin_items)
        self.assertNotIn(d.snapshot.pins[0].identity, d.pin_items)
        d.unit_combo.setCurrentIndex(0)
        d.pin_items[d.snapshot.pins[0].identity].setSelected(True)
        self.assertEqual(d.table.currentRow(), 0)
        d.close()
        inherited = symbol_snapshot(b'(kicad_symbol_lib (symbol "Child" (extends "Base")))', "Child")
        d = PinModeMatchingDialog(inherited, self.library)
        self.assertFalse(d.save_button.isEnabled())
        d.close()

    def window(self):
        settings = config.AppSettings(libraries=[self.library], active_root=str(self.library.root))
        store = config.SettingsStore()
        with patch.object(store, "load", return_value=settings):
            return ApiumLibraryManager(store)

    def test_add_and_edit_trigger_and_exact_part_loading(self):
        window = self.window()
        try:
            window.add_tab.completed_add_library = self.library
            def review(*_):
                self.assertTrue(window._busy())
                return QDialog.Rejected
            with patch("apium_lib.gui.main_window.PinModeMatchingDialog.exec_", side_effect=review, autospec=True) as execute:
                window._handle_component_added("Example", False)
                execute.assert_not_called()
                window._handle_component_added("Example", True)
                execute.assert_called_once()
            self.assertFalse(window._busy())
            self.assertEqual(window.edit_tab.list_widget.currentItem().data(Qt.UserRole)["name"], "Example")
            self.path.write_bytes(simple_symbol(["1"], ["passive"]))
            with patch("apium_lib.gui.main_window.PinModeMatchingDialog.exec_") as execute:
                window._handle_component_added("Example", True)
                execute.assert_not_called()
            self.assertFalse(window.edit_tab.load_exact_part("missing"))
            self.assertIsNone(window.edit_tab.list_widget.currentItem())
        finally:
            with patch.object(window, "_confirm_draft", return_value=True):
                window.close()

    def test_manual_save_keeps_unsaved_metadata_and_updates_fingerprint(self):
        window = self.window()
        try:
            tab = window.edit_tab
            tab.load_exact_part("Example")
            tab.edit_desc.setText("Unsaved description")
            def save(dialog):
                dialog.auto_match("IC")
                dialog.save()
                return QDialog.Accepted
            with patch.object(PinModeMatchingDialog, "exec_", save):
                tab._show_pin_mode_dialog()
            self.assertEqual(tab.edit_desc.toPlainText() if hasattr(tab.edit_desc, "toPlainText") else tab.edit_desc.text(), "Unsaved description")
            self.assertEqual(tab._form_base, tab._editor_fingerprint())
            self.assertIn("power_in", tab.list_widget.currentItem().data(Qt.UserRole)["body"])
        finally:
            with patch.object(window, "_confirm_draft", return_value=True):
                window.close()


if __name__ == "__main__":
    unittest.main()
