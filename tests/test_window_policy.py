"""Window sizing checks using custom dialogs; no native message-box display."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from PyQt5.QtCore import QEvent, QSize, Qt
from PyQt5.QtGui import QFont, QFontDatabase
from PyQt5.QtWidgets import QApplication, QInputDialog, QMessageBox

from apium_lib.gui.dialogs import (
    ConfirmRemoveDialog, ReferenceSelectionDialog, UnitKeypadDialog,
    GeometryReferenceDialog, ManualImportDialog,
)
from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.gui.mapping_dialog import PadMappingDialog
from apium_lib.gui.window_policy import install_dialog_window_policy


class WindowSizingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if not QFontDatabase().families():
            font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf"
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
                cls.app.setFont(QFont("Arial", 10))
        install_dialog_window_policy()

    def check_resizing(self, window, expected_minimum=None):
        window.show()
        self.app.processEvents()
        initial = window.size()
        if expected_minimum is not None:
            self.assertEqual(window.minimumSize(), expected_minimum)
        else:
            self.assertEqual(window.minimumSize(), initial)
        self.assertTrue(window.windowFlags() & Qt.WindowMaximizeButtonHint)
        self.assertFalse(window.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
        self.assertGreater(window.maximumWidth(), initial.width())
        self.assertGreater(window.maximumHeight(), initial.height())
        enlarged = initial + QSize(200, 150)
        window.resize(enlarged)
        self.app.processEvents()
        self.assertEqual(window.size(), enlarged)
        window.resize(1, 1)
        self.assertEqual(window.size(), window.minimumSize())
        baseline = window.minimumSize()
        window.showMaximized()
        self.app.processEvents()
        self.assertTrue(window.isMaximized())
        window.showNormal()
        self.app.processEvents()
        window.hide()
        window.resize(enlarged)
        window.show()
        self.app.processEvents()
        self.assertEqual(window.minimumSize(), baseline)
        window.close()

    def test_all_custom_dialogs(self):
        windows = [
            (ConfirmRemoveDialog({"name": "Example", "properties": {"Value": "Test"}}), None),
            (ReferenceSelectionDialog({}), None),
            (UnitKeypadDialog(), None),
            (GeometryReferenceDialog("symbol"), QSize(520, 500)),
            (GeometryReferenceDialog("footprint"), QSize(520, 500)),
            (GeometryReferenceDialog("model"), QSize(520, 500)),
            (ManualImportDialog(), QSize(500, 500)),
        ]
        for window, minimum in windows:
            with self.subTest(window=window.windowTitle()):
                self.check_resizing(window, minimum)

    def test_pad_pin_dialog(self):
        with tempfile.TemporaryDirectory() as directory:
            footprint = Path(directory) / "Example.kicad_mod"
            footprint.write_text('(footprint "Example")', encoding="utf-8")
            window = PadMappingDialog('(symbol "Example")', str(footprint))
            self.check_resizing(window, QSize(1400, 700))

    def test_main_window_and_tab_content_expand(self):
        window = ApiumLibraryManager()
        try:
            window.show()
            self.app.processEvents()
            initial_tabs = window.tabs.size()
            self.check_resizing(window, QSize(1050, 800))
            self.assertGreater(window.tabs.width(), initial_tabs.width())
        finally:
            window.close()
            self.app.setStyleSheet("")

    def test_standard_dialog_policy_without_showing_native_message_boxes(self):
        # Exercise the filter directly: the Windows offscreen Qt backend crashes
        # when displaying QMessageBox, independently of the window policy.
        policy = self.app._apium_dialog_window_policy
        for window in (QMessageBox(), QInputDialog()):
            with self.subTest(window=type(window).__name__):
                window.ensurePolished()
                window.setFixedSize(320, 180)
                policy.eventFilter(window, QEvent(QEvent.Show))
                self.assertEqual(window.minimumSize(), QSize(320, 180))
                self.assertTrue(window.windowFlags() & Qt.WindowMaximizeButtonHint)
                self.assertFalse(window.windowFlags() & Qt.MSWindowsFixedSizeDialogHint)
                window.resize(500, 300)
                self.assertEqual(window.size(), QSize(500, 300))
                # Simulate the fixed-size reset in a standard dialog showEvent.
                window.setFixedSize(320, 180)
                self.app.processEvents()
                window.resize(500, 300)
                self.assertEqual(window.size(), QSize(500, 300))
                window.close()


if __name__ == "__main__":
    unittest.main()
