"""Regression tests for the pad/pin editor (run with unittest discovery)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


from PyQt5.QtCore import Qt, QPointF
from PyQt5.QtGui import QFontDatabase, QFont
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QCheckBox, QDialog, QInputDialog, QMessageBox

from apium_lib.gui.mapping_dialog import PadMappingDialog
from apium_lib.library_ops import update_symbol_and_footprint_pins
from apium_lib.symbol_parser import PIN_MODES, SymbolParser
from apium_lib.footprint_parser import FootprintParser

SYMBOL = '''(kicad_symbol_lib
  (symbol "Example"
    (symbol "Example_1_1"
      (rectangle (start -2 -2) (end 2 2))
      (pin input line (at -5 0 0) (length 3) (name "IN") (number "1"))
      (pin output line (at 5 0 180) (length 3) (name "OUT") (number "2")))))'''
FOOTPRINT = '''(footprint "Example"
  (pad "1" smd rect (at -2 0) (size 1 2) (layers "F.Cu"))
  (pad "2" smd rect (at 2 0) (size 1 2) (layers "F.Cu"))
  (pad "2" smd rect (at 2 3) (size 1 2) (layers "F.Cu")))'''


class PadPinEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # The Windows offscreen platform does not discover system fonts.
        if not QFontDatabase().families():
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
                cls.app.setFont(QFont("Arial", 10))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.symbol = Path(self.temp.name) / "Example.kicad_sym"
        self.footprint = Path(self.temp.name) / "Example.kicad_mod"
        self.symbol.write_text(SYMBOL, encoding="utf-8")
        self.footprint.write_text(FOOTPRINT, encoding="utf-8")
        self.dialog = PadMappingDialog(SYMBOL, str(self.footprint))

    def tearDown(self):
        self.dialog.close()
        self.temp.cleanup()

    def rename_pad(self, original, number):
        with patch.object(QInputDialog, "getText", return_value=(number, True)):
            self.dialog._edit_pad_number(original)

    def save(self):
        _, names, pins, pads, modes = self.dialog.get_mapping_results()
        return update_symbol_and_footprint_pins(
            self.symbol, "Example", self.footprint, pins, pads, names, modes
        )

    def test_columns_are_editable_and_modes_are_available(self):
        table = self.dialog.table
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(4)],
                         ["Pin Number", "Pin Name", "Pin Mode", "Mapped Pad"])
        self.assertTrue(table.verticalHeader().isHidden())
        self.assertEqual(self.dialog.findChildren(QCheckBox), [self.dialog.show_silkscreen])
        self.assertFalse(self.dialog.show_silkscreen.isChecked())
        for column in (0, 1, 3):
            self.assertTrue(table.item(0, column).flags() & Qt.ItemIsEditable)
        combo = table.cellWidget(0, 2)
        self.assertEqual(tuple(combo.itemText(i) for i in range(combo.count())), PIN_MODES)
        self.assertEqual(combo.currentText(), "input")
        self.assertEqual(self.dialog.get_mapping_results()[1:], ({}, {}, {}, {}))

    def test_auto_detect_stages_modes_and_cancel_preserves_files(self):
        from apium_lib.gui.pin_mode_dialog import PinModeMatchingDialog
        self.dialog.close()
        self.dialog = PadMappingDialog(SYMBOL.replace('(pin input', '(pin unspecified'), str(self.footprint))
        self.dialog.table.item(0, 1).setText("VCC")
        combo = self.dialog.table.cellWidget(0, 2)
        original_symbol = self.symbol.read_bytes()
        original_footprint = self.footprint.read_bytes()
        def apply(dialog):
            self.assertIsNone(dialog.library)
            self.assertEqual(dialog.snapshot.pins[0].name, "VCC")
            self.assertEqual(dialog.selected_modes[dialog.snapshot.pins[0].identity], "power_in")
            dialog.save()
            return QDialog.Accepted
        with patch.object(PinModeMatchingDialog, "exec_", apply), \
             patch("apium_lib.gui.pin_mode_dialog.update_symbol_pin_modes") as write:
            self.dialog._auto_detect_pin_modes()
        write.assert_not_called()
        self.assertEqual(combo.currentData(), "power_in")
        self.assertEqual(self.dialog.get_mapping_results()[-1], {"1": "power_in"})
        self.dialog.reject()
        self.assertEqual(self.symbol.read_bytes(), original_symbol)
        self.assertEqual(self.footprint.read_bytes(), original_footprint)

    def test_silkscreen_toggle_filters_layers_and_preserves_pad_edits(self):
        graphics = '''
          (fp_line (start -5 -3) (end 5 -3) (layer F.SilkS) (width 0.2))
          (fp_rect (start -5 -3) (end 5 3) (layer "B.SilkS") (stroke (width 0.12) (type solid)))
          (fp_circle (center 0 0) (end 2 0) (layer "F.Fab") (width 0.1))
          (fp_arc (start 1 0) (mid 0 1) (end -1 0) (layer "F.SilkS") (stroke (width 0.12)))
          (fp_text reference "REF**" (at 0 -4) (layer F.SilkS) (effects (font (size 1 1))))
          (property "Value" "hidden" (at 0 0) (layer "F.SilkS") (hide yes))
        '''
        self.footprint.write_text(FOOTPRINT[:-1] + graphics + ")", encoding="utf-8")
        original = self.footprint.read_bytes()
        self.dialog.close()
        self.dialog = PadMappingDialog(SYMBOL, str(self.footprint))
        items = self.dialog.silkscreen_items
        self.assertEqual(len(items), 4)
        self.assertTrue(all(not item.isVisible() for item in items))
        self.rename_pad("1", "A1")
        self.dialog.show_silkscreen.setChecked(True)
        self.assertTrue(all(item.isVisible() and item.acceptedMouseButtons() == Qt.NoButton
                            and item.zValue() < 0 for item in items))
        self.assertEqual(self.dialog.pad_items["1"][0].pad.number, "A1")
        self.dialog.show_silkscreen.setChecked(False)
        self.assertTrue(all(not item.isVisible() for item in items))
        self.dialog.reject()
        self.assertEqual(self.footprint.read_bytes(), original)

    def test_pin_renumber_is_independent_and_saves_without_mapping(self):
        self.dialog.table.item(0, 0).setText("A1")
        self.assertEqual(self.dialog.table.item(0, 3).text(), "")
        self.assertEqual(self.dialog.pin_labels["1"][0].text(), "A1")
        self.assertEqual(self.dialog.pad_items["1"][0].pad.number, "1")
        self.dialog.accept()
        self.assertEqual(self.dialog.result(), QDialog.Accepted)
        self.assertTrue(self.save())
        self.assertEqual(SymbolParser(self.symbol.read_text()).parse().pins[0].number, "A1")
        self.assertEqual(self.footprint.read_text(), FOOTPRINT)

    def test_mapping_swap_preserves_names_and_modes_and_saves(self):
        self.dialog.table.item(0, 3).setText("2")
        self.dialog.table.item(1, 3).setText("1")
        self.dialog.table.item(0, 1).setText("DATA")
        self.dialog.table.cellWidget(0, 2).setCurrentText("bidirectional")
        self.dialog.accept()
        self.assertEqual(self.dialog.result(), QDialog.Accepted)
        self.assertTrue(self.save())
        pins = SymbolParser(self.symbol.read_text()).parse().pins
        self.assertEqual([(p.number, p.name, p.type) for p in pins],
                         [("2", "DATA", "bidirectional"), ("1", "OUT", "output")])
        self.assertEqual(self.footprint.read_text(), FOOTPRINT)

    def test_pad_renumber_updates_all_duplicate_pads_and_linked_pin(self):
        self.rename_pad("2", "B2")
        self.assertEqual(self.dialog.table.item(1, 0).text(), "B2")
        self.assertEqual(self.dialog.table.item(1, 3).text(), "B2")
        self.assertTrue(all(item.pad.number == "B2" for item in self.dialog.pad_items["2"]))
        self.assertTrue(self.save())
        self.assertEqual([pad.number for pad in FootprintParser(self.footprint).get_pads()],
                         ["1", "B2", "B2"])

    def test_pad_number_swap_keeps_original_associations(self):
        self.rename_pad("1", "2")
        self.rename_pad("2", "1")
        self.dialog.accept()
        self.assertEqual(self.dialog.result(), QDialog.Accepted)
        self.assertEqual(self.dialog.table.item(0, 3).data(Qt.UserRole), "1")
        self.assertTrue(self.save())
        self.assertEqual([p.number for p in SymbolParser(self.symbol.read_text()).parse().pins], ["2", "1"])
        self.assertEqual([p.number for p in FootprintParser(self.footprint).get_pads()], ["2", "1", "1"])

    def test_every_mode_can_be_saved_without_changing_pin_shape(self):
        for mode in PIN_MODES:
            with self.subTest(mode=mode):
                self.dialog.table.cellWidget(0, 2).setCurrentText(mode)
                self.assertTrue(self.save())
                content = self.symbol.read_text()
                self.assertIn("(pin " + mode + " line", content)
                self.assertEqual(SymbolParser(content).parse().pins[0].type, mode)

    def test_validation_rejects_duplicate_and_missing_numbers(self):
        with patch.object(QMessageBox, "warning") as warning:
            self.dialog.table.item(0, 3).setText("2")
            self.dialog.accept()
            self.assertEqual(warning.call_args.args[1], "Duplicate Pin Number")
            self.dialog.table.item(0, 0).setText("1")
            self.dialog.table.item(0, 3).setText("missing")
            self.dialog.accept()
            self.assertEqual(warning.call_args.args[1], "Invalid Pad Mapping")
            self.dialog.table.item(0, 0).setText("")
            self.dialog.accept()
            self.assertEqual(warning.call_args.args[1], "Invalid Pin Number")
            self.dialog.table.item(0, 0).setText("1")
            self.rename_pad("1", "2")
            self.dialog.accept()
            self.assertEqual(warning.call_args.args[1], "Duplicate Pad Number")
        self.assertEqual(self.dialog.result(), QDialog.Rejected)
        self.assertEqual(self.symbol.read_text(), SYMBOL)
        self.assertEqual(self.footprint.read_text(), FOOTPRINT)

    def test_cancel_does_not_write_files(self):
        self.dialog.table.item(0, 1).setText("Changed")
        self.rename_pad("1", "A1")
        self.dialog.reject()
        self.assertEqual(self.symbol.read_text(), SYMBOL)
        self.assertEqual(self.footprint.read_text(), FOOTPRINT)

    def test_empty_pin_name_round_trips(self):
        self.dialog.table.item(0, 1).setText("")
        self.assertTrue(self.save())
        self.assertEqual(SymbolParser(self.symbol.read_text()).parse().pins[0].name, "")

    def test_invalid_mode_is_rejected_before_writing(self):
        self.assertFalse(update_symbol_and_footprint_pins(
            self.symbol, "Example", self.footprint, {}, {}, {}, {"1": "invalid"}
        ))
        self.assertEqual(self.symbol.read_text(), SYMBOL)
        self.assertEqual(self.footprint.read_text(), FOOTPRINT)

    def test_write_failure_restores_symbol_and_footprint(self):
        self.rename_pad("1", "A1")
        real_replace = os.replace

        def fail_footprint(source, destination):
            if destination == self.footprint:
                raise OSError("Simulated footprint write failure")
            real_replace(source, destination)

        with patch("apium_lib.library_ops.os.replace", side_effect=fail_footprint):
            with self.assertLogs(level="ERROR"):
                self.assertFalse(self.save())
        self.assertEqual(self.symbol.read_text(), SYMBOL)
        self.assertEqual(self.footprint.read_text(), FOOTPRINT)

    def test_preview_double_clicks_open_number_editor(self):
        self.dialog.show()
        self.app.processEvents()
        label = self.dialog.pin_labels["1"][0]
        position = self.dialog.sym_view.mapFromScene(label.sceneBoundingRect().center())
        with patch.object(QInputDialog, "getText", return_value=("A1", True)) as edit:
            QTest.mouseClick(self.dialog.sym_view.viewport(), Qt.LeftButton, pos=position)
            QTest.mouseDClick(self.dialog.sym_view.viewport(), Qt.LeftButton, pos=position)
            self.assertTrue(edit.called)
        self.assertEqual(self.dialog.table.item(0, 0).text(), "A1")
        pad = self.dialog.pad_items["1"][0]
        position = self.dialog.fp_view.mapFromScene(pad.mapToScene(QPointF(0, 0)))
        with patch.object(QInputDialog, "getText", return_value=("A1", True)) as edit:
            QTest.mouseClick(self.dialog.fp_view.viewport(), Qt.LeftButton, pos=position)
            QTest.mouseDClick(self.dialog.fp_view.viewport(), Qt.LeftButton, pos=position)
            self.assertTrue(edit.called)
        self.assertEqual(self.dialog.table.item(0, 3).text(), "A1")


if __name__ == "__main__":
    unittest.main()
