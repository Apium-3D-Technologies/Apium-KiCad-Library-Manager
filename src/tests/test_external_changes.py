"""Real Git regressions for KiCad upgrades and reviewed footprint edits."""
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apium_lib import config
from apium_lib.external_changes import ExternalChangesReviewRequired
from apium_lib.git_backend import GitError
from apium_lib.git_service import GitService
from apium_lib.library_ops import update_symbol_and_footprint_pins
from apium_lib.library_transactions import state_dir
from apium_lib.kicad_migrations import structure
from apium_lib.sexpr import parse
from apium_lib.commit_messages import FOOTER


OLD = '''(module "Part" (layer F.Cu) (tedit 1234)
  (fp_text reference REF** (at 0 -3) (layer F.SilkS) (effects (font (size 1 1))))
  (fp_line (start -2 -2) (end 2 -2) (layer F.SilkS) (width 0.2))
  (pad 1 thru_hole rect (at 0 0) (size 1 1) (drill 0.5) (layers *.Cu *.Mask))
  (pad "2" np_thru_hole circle (at 2 0) (size 1 1) (drill 1) (layers *.Cu *.Mask)))'''
NEW = '''(footprint "Part" (version 20260206) (generator "pcbnew") (generator_version "10.0")
  (layer "F.Cu") (embedded_fonts no) (duplicate_pad_numbers_are_jumpers no)
  (property "Reference" "REF**" (at 0 -3 0) (layer "F.SilkS") (uuid "ref") (effects (font (size 1 1))))
  (fp_line (start -2.0 -2.0) (end 2.0 -2.0) (stroke (width 0.2) (type solid)) (layer "F.SilkS") (uuid "line"))
  (pad "1" thru_hole rect (at 0 0) (size 1 1) (drill 0.5) (layers "*.Cu" "*.Mask") (remove_unused_layers no) (uuid "pad"))
  (pad "" np_thru_hole circle (at 2 0) (size 1 1) (drill 1) (layers "*.Cu" "*.Mask") (uuid "hole")))'''
SYMBOL = '''(kicad_symbol_lib (version 20211014) (generator test)
  (symbol "Part" (property "Footprint" "Test:Part")
    (symbol "Part_1_1" (pin passive line (at 0 0 0) (length 2.54) (name "A") (number "1")))))'''


class ExternalChangesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"APIUM_MANAGER_STATE_ROOT": str(self.base / "state"),
                                          "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        self.env.start()
        self.root = self.base / "library"
        (self.root / "Test.pretty").mkdir(parents=True)
        (self.root / "Test.kicad_sym").write_text(SYMBOL, encoding="utf-8")
        self.fp = self.root / "Test.pretty/Part.kicad_mod"
        self.fp.write_text(OLD, encoding="utf-8")
        library = config.LibraryPaths.discover(self.root)
        self.library = GitService(replace(library, git=config.GitSettings(
            enabled=True, author_name="Test", author_email="test@example.com", sync_mode="manual"))).configure()
        self.service = GitService(self.library)
        self.backend = self.service.backend
        self.head = self.backend.head(self.root)

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def assert_clean(self):
        self.backend.clean(self.root, self.library.git.branch)
        self.assertFalse((state_dir(self.library) / "transaction.json").exists())
        message = self.backend.run(self.root, "log", "-1", "--format=%B").text
        self.assertTrue(message.startswith("aklm: "))
        self.assertEqual(message.splitlines()[-1], FOOTER)
        self.assertEqual(message.count(FOOTER), 1)

    def test_pure_upgrade_is_automatic_and_remapping_is_separate(self):
        self.assertEqual(structure(parse(OLD)), structure(parse(NEW)))
        self.fp.write_text(NEW, encoding="utf-8")
        with config.library_scope(self.library):
            self.assertTrue(update_symbol_and_footprint_pins(
                self.library.symbols, "Part", self.fp, {"1": "A1"}, {"1": "A1"}))
        subjects = self.backend.run(self.root, "log", "-2", "--format=%s").text.splitlines()
        self.assertEqual(subjects, ["aklm: Update pin and pad mapping", "aklm: Adopt KiCad format migration"])
        self.assertIn('(pad "A1"', self.fp.read_text())
        self.assert_clean()

    def test_modern_symbol_format_upgrade_preserves_file_bytes(self):
        text = self.library.symbols.read_text().replace("20211014", "20250114").replace("(generator test)", '(generator "kicad_symbol_editor")')
        self.library.symbols.write_text(text, encoding="utf-8")
        expected = self.library.symbols.read_bytes()
        self.assertEqual(self.service.migrate_kicad_changes(), ["Test.kicad_sym"])
        self.assertEqual(self.library.symbols.read_bytes(), expected)
        self.assert_clean()

    def test_upgrade_with_content_changes_requires_review(self):
        self.fp.write_text(NEW.replace("(end 2.0 -2.0)", "(end 3.0 -2.0)"), encoding="utf-8")
        with self.assertRaises(ExternalChangesReviewRequired) as caught:
            self.service.migrate_kicad_changes()
        error = caught.exception
        self.assertTrue(error.migration)
        self.assertIn("3.0", error.details)
        self.assertEqual(self.backend.head(self.root), self.head)
        self.service.apply_external_changes(error.approval, migration=True)
        self.assert_clean()

    def test_unknown_fields_are_not_silently_normalized(self):
        self.fp.write_text(NEW[:-1] + ' (future_field "changed"))', encoding="utf-8")
        with self.assertRaises(ExternalChangesReviewRequired):
            self.service.migrate_kicad_changes()

    def test_generator_upgrade_with_same_schema_is_automatic(self):
        self.fp.write_text(NEW, encoding="utf-8")
        self.service.migrate_kicad_changes()
        self.fp.write_text(NEW.replace('"10.0"', '"11.0"'), encoding="utf-8")
        self.assertEqual(self.service.migrate_kicad_changes(), ["Test.pretty/Part.kicad_mod"])
        self.assert_clean()

    def test_unknown_ordered_data_is_preserved_by_comparison(self):
        first = parse('(footprint "Part" (future (entry "A") (entry "B")))')
        second = parse('(footprint "Part" (future (entry "B") (entry "A")))')
        self.assertNotEqual(structure(first), structure(second))

    def test_downgrade_and_invalid_format_are_not_automatically_committed(self):
        self.fp.write_text(NEW, encoding="utf-8")
        self.service.migrate_kicad_changes()
        head = self.backend.head(self.root)
        for text in (NEW.replace("20260206", "20250101"), '(footprint "Part" (pad'):
            self.fp.write_text(text, encoding="utf-8")
            self.assertEqual(self.service.migrate_kicad_changes(), [])
            self.assertEqual(self.backend.head(self.root), head)

    def test_manual_edit_can_be_committed_without_rewriting(self):
        self.fp.write_text(OLD.replace("(end 2 -2)", "(end 3 -2)"), encoding="utf-8")
        expected = self.fp.read_bytes()
        self.assertEqual(self.service.migrate_kicad_changes(), [])
        review = self.service.review_external_changes()
        self.assertFalse(review.migration)
        self.service.apply_external_changes(review.approval)
        self.assertEqual(self.fp.read_bytes(), expected)
        self.assertIn("external library", self.backend.run(self.root, "log", "-1", "--format=%s").text)
        self.assert_clean()

    def test_revert_restores_exact_head_and_removes_new_footprints(self):
        expected = self.fp.read_bytes()
        self.fp.write_text(OLD.replace("(end 2 -2)", "(end 3 -2)"), encoding="utf-8")
        added = self.library.footprints / "New.kicad_mod"
        added.write_text('(footprint "New")', encoding="utf-8")
        review = self.service.review_external_changes()
        self.service.apply_external_changes(review.approval, revert=True)
        self.assertEqual(self.fp.read_bytes(), expected)
        self.assertFalse(added.exists())
        self.assertEqual(self.backend.head(self.root), self.head)
        self.assert_clean()

    def test_revert_restores_deleted_footprint(self):
        expected = self.fp.read_bytes()
        self.fp.unlink()
        review = self.service.review_external_changes()
        self.service.apply_external_changes(review.approval, revert=True)
        self.assertEqual(self.fp.read_bytes(), expected)
        self.assert_clean()

    def test_committing_deleted_referenced_footprint_is_rejected(self):
        self.fp.unlink()
        review = self.service.review_external_changes()
        with self.assertRaises(ValueError):
            self.service.apply_external_changes(review.approval)
        self.assertFalse(self.fp.exists())
        self.assertEqual(self.backend.head(self.root), self.head)

    def test_stale_review_cannot_commit_or_revert_new_edits(self):
        self.fp.write_text(NEW, encoding="utf-8")
        review = self.service.review_external_changes()
        self.assertEqual(review.documents[0].before, self.backend.blob(self.root, self.head, "Test.pretty/Part.kicad_mod").decode("utf-8"))
        snapshot = self.fp.read_bytes().decode("utf-8")
        self.assertEqual(review.documents[0].after, snapshot)
        self.fp.write_text(NEW.replace("(end 2.0 -2.0)", "(end 9.0 -2.0)"), encoding="utf-8")
        expected = self.fp.read_bytes()
        self.assertEqual(review.documents[0].after, snapshot)
        for revert in (False, True):
            with self.assertRaises(GitError):
                self.service.apply_external_changes(review.approval, revert=revert)
            self.assertEqual(self.fp.read_bytes(), expected)
        self.assertEqual(self.backend.head(self.root), self.head)

    def test_commit_failure_restores_index_and_preserves_external_edits(self):
        self.fp.write_text(NEW, encoding="utf-8")
        review = self.service.review_external_changes()
        expected = self.fp.read_bytes()
        def fail(paths, *args):
            self.backend.run(self.root, "add", "--", *paths)
            raise RuntimeError("Simulated commit failure")
        with patch.object(self.service, "commit", side_effect=fail):
            with self.assertRaises(RuntimeError):
                self.service.apply_external_changes(review.approval)
        self.assertEqual(self.fp.read_bytes(), expected)
        self.assertEqual(self.backend.head(self.root), self.head)
        self.assertFalse(self.backend.run(self.root, "diff", "--cached", "--name-only").text)
        self.assertFalse((state_dir(self.library) / "transaction.json").exists())

    def test_unrelated_or_staged_changes_are_preserved(self):
        self.fp.write_text(NEW, encoding="utf-8")
        other = self.root / "notes.txt"
        other.write_text("manual work")
        self.assertEqual(self.service.migrate_kicad_changes(), [])
        with self.assertRaises(GitError):
            self.service.review_external_changes()
        other.unlink()
        self.backend.run(self.root, "add", "--", self.fp)
        with self.assertRaises(GitError):
            self.service.review_external_changes()
        self.assertTrue(self.backend.run(self.root, "diff", "--cached", "--name-only").text)
        self.assertEqual(self.backend.head(self.root), self.head)
