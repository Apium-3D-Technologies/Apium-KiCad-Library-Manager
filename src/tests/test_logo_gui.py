"""Logo tool workflow and background work without live library mutations."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import time
import unittest
from unittest.mock import patch
from PyQt5.QtTest import QTest
from PyQt5.QtCore import QCoreApplication, QEvent
from PyQt5.QtWidgets import QApplication

from apium_lib import config
from apium_lib.gui.logo_dialog import LogoDialog, AddLogoVariantsDialog
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.logo_catalog import families, load_presets
import test_logos as logo_fixture


class LogoGuiTests(unittest.TestCase):
    setUpClass = classmethod(logo_fixture.LogoTests.setUpClass.__func__)
    setUp = logo_fixture.LogoTests.setUp

    def tearDown(self):
        # Dispose the standalone test windows while QApplication is still alive;
        # the real Extras launcher also deletes its dialog after exec_ returns.
        for window in self.app.topLevelWidgets():
            if isinstance(window, (LogoDialog, AddLogoVariantsDialog, ApiumLibraryManager)):
                window.close()
                window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        logo_fixture.LogoTests.tearDown(self)

    def settle(self, dialog):
        deadline = time.monotonic() + 20
        while dialog.worker is not None or dialog.debounce.isActive() or dialog.pending_conversion or dialog.pending_family:
            if time.monotonic() > deadline:
                self.fail("Logo worker did not finish: " + dialog.status.text())
            self.app.processEvents()
            QTest.qWait(10)
        self.app.processEvents()

    def test_extras_tab_is_right_of_edit(self):
        store = config.SettingsStore(self.base / "settings.json")
        store.save(config.AppSettings(libraries=[self.library]))
        previous = config._selected
        window = ApiumLibraryManager(store)
        window.git_controller.timer.stop()
        try:
            self.assertEqual(window.tabs.indexOf(window.extras_tab), window.tabs.indexOf(window.edit_tab) + 1)
            self.assertTrue(window.extras_tab.logo_button.isEnabled())
        finally:
            window.close()
            config.set_active_library(previous)

    def test_import_preview_then_create_and_manage_family(self):
        dialog = LogoDialog(self.library)
        dialog.show()
        self.settle(dialog)
        self.assertEqual(dialog.selector.values(), [3, 5, 7.5, 10, 15, 20, 25, 30])
        self.assertEqual(dialog.selector.selections(), [("F", "SilkS")])
        dialog.name.setText("My Brand")
        dialog.quality.setCurrentIndex(0)
        dialog.set_source(self.source)
        self.settle(dialog)
        self.assertIsNotNone(dialog.converted, dialog.status.text())
        self.assertTrue(dialog.create_button.isEnabled())
        self.assertEqual(dialog.plan_list.count(), 8)
        self.assertFalse(self.library.logo_assets.exists())
        dialog.create()
        self.settle(dialog)
        self.assertEqual(len(families(self.library)[0].variants), 8)
        self.assertEqual(dialog.variants.rowCount(), 8)
        self.assertTrue(dialog.add_variants_button.isEnabled())
        dialog.search.setText("brand 10 SilkS")
        self.assertEqual(dialog.family_list.count(), 1)
        dialog.close()

    def test_cancel_conversion_does_not_write_files(self):
        dialog = LogoDialog(self.library)
        self.settle(dialog)
        dialog.set_source(self.source)
        dialog.debounce.stop()
        dialog.convert()
        dialog.reject()
        self.settle(dialog)
        self.assertFalse(self.library.logo_assets.exists())
        self.assertFalse(list(self.library.footprints.glob("*.kicad_mod")))

    def test_library_presets_save_without_creating_family(self):
        dialog = LogoDialog(self.library)
        self.settle(dialog)
        dialog.selector.set_sizes([4, 8, 12])
        dialog.save_defaults(dialog.selector)
        self.settle(dialog)
        self.assertEqual(load_presets(self.library), [4, 8, 12])
        self.assertEqual(families(self.library), [])
        dialog.close()

    def test_window_drop_imports_supported_single_file_from_library_tab(self):
        from PyQt5.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
        from PyQt5.QtGui import QDragEnterEvent, QDropEvent
        dialog = LogoDialog(self.library)
        self.settle(dialog)
        dialog.tabs.setCurrentIndex(1)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.source))])
        enter = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        dialog.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        dialog.dropEvent(drop)
        self.settle(dialog)
        self.assertTrue(drop.isAccepted())
        self.assertEqual(dialog.tabs.currentIndex(), 0)
        self.assertIsNotNone(dialog.converted)
        self.assertEqual(dialog.source_label.text(), self.source.name)
        self.assertFalse(dialog.name.acceptDrops())
        self.assertFalse(dialog.original_preview.viewport().acceptDrops())
        self.assertFalse(dialog.variants.viewport().acceptDrops())
        for urls in ([QUrl.fromLocalFile(str(self.source)), QUrl.fromLocalFile(str(self.source))],
                     [QUrl.fromLocalFile(str(self.library.symbols))], [QUrl("https://example.com/logo.svg")]):
            mime.setUrls(urls)
            enter = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            dialog.dragEnterEvent(enter)
            self.assertFalse(enter.isAccepted())
        dialog.close()

    def test_variant_dialog_rejects_unrepresentably_small_dimensions(self):
        from apium_lib.logo_geometry import json_bytes
        from types import SimpleNamespace
        geometry = json_bytes({"version": 1, "width": 1, "height": .01,
                               "polygons": [{"outer": [[-.5, -.005], [.5, -.005], [.5, .005], [-.5, .005]], "holes": []}]})
        family = SimpleNamespace(name="Thin", variants=())
        dialog = AddLogoVariantsDialog([.001], family, geometry, None)
        self.assertFalse(dialog.ok_button.isEnabled())
        self.assertIn("larger size", dialog.count.text())
        dialog.selector.set_sizes([10])
        dialog.update_count()
        self.assertTrue(dialog.ok_button.isEnabled())
        dialog.close()
