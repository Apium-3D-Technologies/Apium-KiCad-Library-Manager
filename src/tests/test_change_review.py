"""Semantic summaries and snapshot-backed visual external-change review."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QFont, QFontDatabase
from PyQt5.QtWidgets import QApplication

from apium_lib.change_review import ReviewDocument, analyze_document
from apium_lib.external_changes import ExternalChangesReviewRequired
from apium_lib.gui.change_review_widget import VisualChangeReview
from apium_lib.gui.git_dialogs import LibraryChangesDialog
from apium_lib.gui.graphics_items import SymbolPinItem
from apium_lib.localization import set_language
from test_external_changes import OLD, NEW


class ChangeSummaryTests(unittest.TestCase):
    def changes(self, old, new):
        return analyze_document(ReviewDocument("Test.pretty/Part.kicad_mod", old, new))

    def test_format_upgrade_does_not_fill_summary_with_serialization_noise(self):
        changes = self.changes(OLD, NEW)
        self.assertFalse(changes.invalid)
        self.assertEqual(changes.rows, [])
        self.assertEqual(changes.before_changed, set())

    def test_only_modified_property_is_listed(self):
        old = '(footprint "P" (descr "old") (tags "unchanged") (layer "F.Cu"))'
        changes = self.changes(old, old.replace('"old"', '"new"'))
        self.assertEqual([(r.field, r.before, r.after) for r in changes.rows], [("Description", "old", "new")])

    def test_changed_pad_lists_only_size_and_position(self):
        changes = self.changes(NEW, NEW.replace("(at 0 0)", "(at 3 0)").replace("(size 1 1) (drill 0.5)", "(size 2 1) (drill 0.5)"))
        self.assertEqual({r.field for r in changes.rows}, {"Size", "Position and rotation"})
        self.assertEqual(len(changes.before_changed), 1)
        self.assertEqual(len(changes.after_changed), 1)
        self.assertTrue(all(r.element == "Pad · 1" for r in changes.rows))

    def test_removed_line_is_not_confused_with_an_unchanged_line(self):
        first = '(fp_line (start 0 0) (end 1 0) (layer F.SilkS) (width 0.2))'
        second = '(fp_line (start 0 2) (end 1 2) (layer F.SilkS) (width 0.2))'
        changes = self.changes('(footprint "P" ' + first + second + ')', '(footprint "P" ' + second + ')')
        self.assertEqual(len(changes.before_changed), 1)
        self.assertEqual(changes.after_changed, set())
        self.assertTrue(all(row.after == "—" for row in changes.rows))

    def test_uuid_pairs_renumbered_pads(self):
        changes = self.changes(NEW, NEW.replace('(pad "1"', '(pad "A1"'))
        self.assertEqual([(r.field, r.before, r.after) for r in changes.rows], [("Pad number", "1", "A1")])

    def test_unknown_ordered_fields_are_retained(self):
        old = '(footprint "P" (future (entry A) (entry B)))'
        changes = self.changes(old, old.replace('(entry A) (entry B)', '(entry B) (entry A)'))
        self.assertEqual(len(changes.rows), 2)
        self.assertEqual({r.before for r in changes.rows}, {"A", "B"})

    def test_graphic_type_changes_and_property_renames_are_not_hidden(self):
        old = '(footprint "P" (fp_rect (start 0 0) (end 1 1) (layer F.SilkS) (uuid "same")))'
        changes = self.changes(old, old.replace("fp_rect", "fp_line"))
        self.assertIn("Element type", [r.field for r in changes.rows])
        old = '(footprint "P" (property "Old" "same value" (uuid "same")))'
        changes = self.changes(old, old.replace('"Old"', '"New"'))
        self.assertEqual([(r.field, r.before, r.after) for r in changes.rows], [("Name", "Old", "New")])

    def test_numeric_formatting_is_ignored_but_text_values_are_literal(self):
        changes = self.changes(NEW, NEW.replace("(drill 0.5)", "(drill 0.5000)"))
        self.assertEqual(changes.rows, [])
        old = '(footprint "P" (property "Value" "1.0"))'
        changes = self.changes(old, old.replace('"1.0"', '"1"'))
        self.assertEqual([(r.before, r.after) for r in changes.rows], [("1.0", "1")])

    def test_added_removed_and_malformed_files(self):
        self.assertEqual(self.changes(None, '(footprint "P")').rows[0].after, "P")
        self.assertEqual(self.changes('(footprint "P")', None).rows[0].before, "P")
        self.assertTrue(self.changes(OLD, '(footprint "P"').invalid)


class VisualReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if not QFontDatabase().families():
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
                cls.app.setFont(QFont("Arial", 10))

    def setUp(self):
        set_language("English")

    def test_dialog_shows_snapshots_and_keeps_full_diff_as_secondary_tab(self):
        changed = NEW.replace("(size 1 1) (drill 0.5)", "(size 2 1) (drill 0.5)")
        document = ReviewDocument("Test.pretty/Part.kicad_mod", NEW, changed)
        error = ExternalChangesReviewRequired({}, "full raw diff", documents=(document,))
        with patch("apium_lib.git_backend.GitBackend.run", side_effect=AssertionError("Unexpected live read")):
            dialog = LibraryChangesDialog(None, error)
            dialog.show()
            self.app.processEvents()
        widget = dialog.visual_review
        self.assertEqual(dialog.tabs.currentIndex(), 0)
        self.assertEqual(widget.table.rowCount(), 1)
        self.assertEqual(widget.table.item(0, 1).text(), "Size")
        self.assertEqual(dialog.tabs.widget(1).toPlainText(), "full raw diff")
        self.assertTrue(all(view.scene().items() for view in widget.views))
        self.assertEqual(widget.views[0].transform(), widget.views[1].transform())
        colors = [{item.brush().color().name() for item in view.scene().items() if hasattr(item, "brush")}
                  for view in widget.views]
        self.assertIn("#ff796b", colors[0])
        self.assertIn("#63dfac", colors[1])
        dialog.close()

    def test_file_selection_handles_added_and_removed_files(self):
        widget = VisualChangeReview((ReviewDocument("added.kicad_mod", None, NEW),
                                    ReviewDocument("removed.kicad_mod", OLD, None)))
        self.assertIn("Added file", widget.summary.text())
        widget.files.setCurrentIndex(1)
        self.assertIn("Removed file", widget.summary.text())
        self.assertTrue(widget.views[0].scene().items())
        widget.close()

    def test_through_hole_preview_leaves_drill_open(self):
        widget = VisualChangeReview((ReviewDocument("Part.kicad_mod", NEW, NEW),))
        root = widget.analysis.before_root
        starts = {node.start for node in root.children if node.kind == "pad"}
        pads = [item for item in widget.views[0].scene().items() if item.data(1) in starts]
        self.assertEqual(len(pads), 2)
        for pad in pads:
            self.assertFalse(pad.path().contains(QPointF(0, 0)))
            node = next(n for n in root.children if n.start == pad.data(1))
            if node.value(2) == "np_thru_hole":
                self.assertNotEqual(pad.pen().style(), Qt.NoPen)
            else:
                self.assertTrue(pad.path().contains(QPointF(0.45, 0)))
        widget.close()

    def test_symbol_library_preview_selects_one_symbol(self):
        pin = '(symbol "{name}" (symbol "{name}_1_1" (pin input line (at 0 0 0) (length 2) (name "IN") (number "1"))))'
        body = '(kicad_symbol_lib ' + pin.format(name="A") + pin.format(name="B") + ')'
        widget = VisualChangeReview((ReviewDocument("Test.kicad_sym", body, body),))
        self.assertEqual(widget.symbols.count(), 2)
        for view in widget.views:
            self.assertEqual(sum(isinstance(item, SymbolPinItem) for item in view.scene().items()), 1)
        widget.symbols.setCurrentIndex(1)
        widget.close()

    def test_malformed_preview_falls_back_without_losing_diff_or_decision(self):
        error = ExternalChangesReviewRequired({}, "invalid raw file", documents=(ReviewDocument("bad.kicad_mod", OLD, "("),))
        dialog = LibraryChangesDialog(None, error)
        self.assertIn("could not be fully analyzed", dialog.visual_review.summary.text())
        self.assertEqual(dialog.tabs.widget(1).toPlainText(), "invalid raw file")
        dialog.close()
