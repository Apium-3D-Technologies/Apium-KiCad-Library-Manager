from apium_lib.localization import install_language, tr

import logging
from pathlib import Path
import sys

from PyQt5.QtGui import QIcon, QPixmap, QPainter
from PyQt5.QtCore import Qt, QSize, QThread, QTimer
from PyQt5.QtWidgets import QMainWindow, QTabWidget, QApplication, QComboBox, QToolButton, QWidget, QHBoxLayout, QDialog, QLabel, QMessageBox

from .tabs.add_tab import AddTab
from .tabs.remove_tab import RemoveTab
from .tabs.edit_tab import EditTab
from .tabs.extras_tab import ExtrasTab
from .window_policy import install_dialog_window_policy
from .icon_buttons import HighlightIconMixin
from .settings_dialog import SettingsDialog
from .pin_mode_dialog import PinModeMatchingDialog
from ..pin_modes import symbol_snapshot
from .. import config
from ..search import library_index, library_stamp
from .ai_tasks import BackgroundTask, cancel_task

class GitToolButton(HighlightIconMixin, QToolButton):
    """Use neutral icons at rest and the SVG's original colors on hover."""
    def set_status_color(self, color):
        if getattr(self, '_status_color', None) == color:
            return
        self._status_color = color
        self.setStyleSheet("QToolButton { color: " + color + "; padding: 6px 8px; }"
                          "QToolButton:disabled { color: " + color + "; }")

class HeaderControls(QWidget):
    """Fill the space beside the native tabs and keep library controls right."""
    def __init__(self, tabs):
        super().__init__(tabs)
        self.tabs = tabs

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(max(hint.width(),self.tabs.width()-self.tabs.tabBar().sizeHint().width()-8),hint.height())

class ApiumLibraryManager(QMainWindow):
    """
    Main GUI application for managing the Apium KiCad library.
    Acts as a container for functional tabs: Add, Remove, and Edit.
    """

    def __init__(self, settings_store=None):
        super().__init__()
        install_dialog_window_policy()
        self.settings_store = settings_store or config.SettingsStore()
        try:
            self.settings = self.settings_store.load()
        except (OSError, ValueError, KeyError, TypeError) as error:
            logging.error("Could not load settings: %s", error)
            self.settings = config.AppSettings()
        install_language(QApplication.instance(), self.settings.language)
        config.set_active_library(self.settings.active_library)
        self.setWindowTitle(tr('Apium KiCad Library Manager'))
        self.resize(1250, 800)
        self.setMinimumSize(1050, 800)
        self._library_usable = False

        # Set application icon
        icon_path = config.RESOURCE_DIR / "icons" / "icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._create_widgets()
        
        self._populate_libraries()
        self._apply_theme()
        self._refresh_library()
        from .git_controller import GitController
        self.git_controller = GitController(self)
        from .ai_imports import AIImportCoordinator
        self.ai_imports = AIImportCoordinator(self)
        self.git_controller.update_controls()

    def _create_widgets(self):
        """Initialize the tabbed interface."""
        self.tabs = QTabWidget()
        # Selected tabs are bold in the theme; reserve that width for all labels.
        tab_font = self.tabs.tabBar().font()
        tab_font.setBold(True)
        self.tabs.tabBar().setFont(tab_font)
        self.setCentralWidget(self.tabs)
        
        corner = HeaderControls(self.tabs)
        controls = QHBoxLayout(corner)
        controls.setContentsMargins(0, 0, 6, 0)
        self.library_selector = QComboBox()
        self.library_selector.setMinimumWidth(180)
        self.library_selector.setToolTip(tr('Active library for all operations'))
        self.library_selector.currentIndexChanged.connect(self._on_library_changed)
        self.settings_button = QToolButton()
        self.settings_button.setAccessibleName(tr('Settings'))
        self.settings_button.setToolTip(tr('Settings'))
        self.settings_button.setIconSize(QSize(24, 24))
        self.settings_button.clicked.connect(self._open_settings)
        self.top_bar = corner
        self.git_status = QLabel()
        self.git_status.setWordWrap(True)
        self.git_status.hide()
        controls.addStretch(1)
        for name, label, icon, action in (
            ("review_changes_button", "Review library changes", "conflict.svg", self._review_library_changes),
            ("conflict_button", "Resolve pending update", "conflict.svg", self._resolve_git),
            ("pull_button", "Pull updates", "pull_changes.svg", self._pull_git),
            ("push_button", "Push changes", "push_changes.svg", self._push_git),
        ):
            button = GitToolButton()
            button.setText(tr(label))
            button.setAccessibleName(tr(label))
            button.setToolTip(tr(label))
            icon_path = config.RESOURCE_DIR / "icons" / icon
            if icon_path.is_file():
                button.set_source_icon(icon_path)
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            button.clicked.connect(action)
            controls.addWidget(button)
            # Controller uses a visibility handle for toolbar and header buttons.
            button.toolbar_action = button
            setattr(self, name, button)
        controls.addWidget(self.library_selector)
        controls.addWidget(self.settings_button)
        self.tabs.setCornerWidget(corner,Qt.TopRightCorner)

        # Instantiate Tabs
        self.add_tab = AddTab()
        self.remove_tab = RemoveTab()
        self.edit_tab = EditTab()
        self.extras_tab = ExtrasTab()
        
        # Add to TabWidget
        self.tabs.addTab(self.add_tab, tr('Add'))
        self.tabs.addTab(self.remove_tab, tr('Remove'))
        self.tabs.addTab(self.edit_tab, tr('Edit'))
        self.tabs.addTab(self.extras_tab, tr('Extras'))
        self.tabs.setCurrentWidget(self.add_tab)
        self.extras_tab.library_changed.connect(lambda: self.git_controller.local_changed() if hasattr(self, "git_controller") else None)
        
        self.tabs.currentChanged.connect(self._on_tab_changed)
        
        # Connect Signals
        self.add_tab.component_added.connect(self._handle_component_added)

    def _pull_git(self):
        self.git_controller.enqueue(self.settings.active_library, False)

    def _review_library_changes(self):
        from .git_dialogs import prepare_kicad_migrations
        library = self.settings.active_library
        if not library or self._busy():
            return
        draft = self.git_controller.form_open()
        self.edit_tab._library_operation_active = True
        try:
            completed = prepare_kicad_migrations(library, self)
        finally:
            self.edit_tab._library_operation_active = False
        if completed:
            if not draft:
                self._refresh_library()
            self.git_controller.local_changed(library)
            self.git_controller.next_check[str(library.root)] = 0

    def _push_git(self):
        self.git_controller.enqueue(self.settings.active_library, True)

    def _resolve_git(self):
        self.git_controller.resolve()

    def _handle_component_added(self, part_id: str, edit_requested: bool):
        """Handle component added event from Add Tab."""
        library = getattr(self.add_tab, 'completed_add_library', None) or self.settings.active_library
        if library is not None and self.settings.ai.auto_match_pin_modes:
            self.ai_imports.start(library, part_id, edit_requested)
            return
        if not edit_requested:
            if hasattr(self, 'git_controller'):
                self.git_controller.local_changed()
            return
        library = getattr(self.add_tab, 'completed_add_library', None) or self.settings.active_library
        if library is None:
            return
        # Protect the modal review from periodic Git synchronization as well as UI switches.
        if not self._confirm_draft():
            self.git_controller.local_changed(library)
            return
        self.add_tab._library_operation_active = True
        try:
            try:
                snapshot = symbol_snapshot(library.symbols.read_bytes(), part_id)
                if snapshot.inherited or any(p.mode == 'unspecified' for p in snapshot.pins):
                    dialog = PinModeMatchingDialog(snapshot, library, self)
                    dialog.exec_()
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, tr('Pin Mode Matching'), tr(str(error)))
            self.tabs.setCurrentWidget(self.edit_tab)
            if config.get_library().root == library.root:
                self.edit_tab.load_exact_part(part_id)
        finally:
            self.add_tab._library_operation_active = False
        if hasattr(self, 'git_controller'):
            self.git_controller.local_changed()

    def _apply_theme(self):
        self._set_settings_icon()
        is_dark = self.settings.dark_mode
        self.edit_tab.lbl_value.setStyleSheet("font-weight: 600; text-decoration: underline; color: " +
                                              ("#66b5ff" if is_dark else "#005bbb") + ";")
        app = QApplication.instance()
        if not app:
            return

        if is_dark:
            # Dark Grey Background Theme
            # Colors: Bg=#2b2b2b, Fg=#ffffff, InputBg=#3a3a3a, Accent=#4a90e2 (optional, keeping it simple)
            # Determine font based on platform
            font_family = '.AppleSystemUIFont' if sys.platform == 'darwin' else '"Segoe UI", "Century Gothic", sans-serif'
            
            style = """
            QWidget {
                background-color: #2b2b2b;
                color: #e0e0e0;
                font-family: FONT_FAMILY_PLACEHOLDER;
            }
            QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListView {
                background-color: #3a3a3a;
                color: #ffffff;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 4px;
            }
            QLineEdit:focus, QTextEdit:focus, QListView:focus {
                border: 1px solid #777777;
            }
            QListView::item:selected {
                background-color: #555555; /* Light Grey Highlight */
                color: #ffffff;
                border: none;
            }
            QListView::item:hover {
                background-color: #444444; /* Slightly lighter than bg */
            }
            QGroupBox {
                border: 1px solid #555555;
                font-weight: bold;
                border-radius: 4px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 3px;
            }
            QPushButton {
                background-color: #8B0000; /* Dark Red Default */
                color: #ffffff;
                border: 1px solid #ff4444; /* Red border to match theme */
                border-radius: 4px;
                padding: 6px 12px;
            }
            QPushButton:hover {
                background-color: #a00000; /* Brighter Red on Hover */
                border: 1px solid #ff6666;
            }
            QPushButton:pressed {
                background-color: #500000;
            }
            QPushButton:disabled {
                background-color: #333333; /* Keep Grey for Disabled */
                color: #666666;
                border: 1px solid #404040;
            }
            QTabWidget::pane {
                border: 1px solid #444444;
                background-color: #2b2b2b;
            }
            QTabBar::tab {
                background: #333333;
                color: #b0b0b0;
                padding: 8px 16px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background: #8B0000; /* Dark Red Highlight */
                color: #ffffff;
                border-bottom: 2px solid #ff4444;
                font-weight: bold;
            }
            QTabBar::tab:hover {
                background: #500000; /* Darker Red on hover */
                color: #ffffff;
            }
            QHeaderView::section {
                background-color: #333333;
                color: #ffffff;
                padding: 4px;
                border: 1px solid #444444;
            }
            QScrollBar:vertical {
                border: none;
                background: #2b2b2b;
                width: 10px;
                margin: 0px 0px 0px 0px;
            }
            QScrollBar::handle:vertical {
                background: #555555;
                min-height: 20px;
                border-radius: 5px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            """
        else:
            # Light Mode (Modern Reset)
            # Determine font based on platform
            font_family = '.AppleSystemUIFont' if sys.platform == 'darwin' else '"Segoe UI", "Century Gothic", sans-serif'

            style = """
            QWidget {
                background-color: #f0f0f0;
                color: #000000;
                font-family: FONT_FAMILY_PLACEHOLDER;
            }
            QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListView {
                background-color: #ffffff;
                color: #000000;
                border: 1px solid #cccccc;
                border-radius: 4px;
                padding: 4px;
            }
            QPushButton {
                background-color: #8B0000; /* Dark Red Default */
                color: #ffffff;
                border: 1px solid #ff4444; /* Red border */
                border-radius: 4px;
                padding: 6px 12px;
            }
            QPushButton:hover {
                background-color: #a00000; /* Brighter Red on Hover */
                border: 1px solid #ff6666;
            }
            QPushButton:pressed {
                background-color: #500000;
            }
            QPushButton:disabled {
                background-color: #e0e0e0; /* Keep Light Grey for Disabled */
                color: #a0a0a0;
                border: 1px solid #cccccc;
            }
            QTabWidget::pane {
                border: 1px solid #cccccc;
                background-color: #f0f0f0;
            }
            QTabBar::tab {
                background: #e0e0e0;
                color: #000000;
                padding: 8px 16px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                margin-right: 2px;
            }
            QTabBar::tab:selected {
                background: #8B0000; /* Dark Red Highlight */
                color: #ffffff;
                font-weight: bold;
            }
            QTabBar::tab:hover {
                background: #a00000; /* Brighter Red on hover */
                color: #ffffff;
            }
            QGroupBox {
                border: 1px solid #cccccc;
                font-weight: bold;
                border-radius: 4px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 3px;
                color: #333333;
            }
            """
        # Setting the same global stylesheet repolishes every Qt widget,
        # including hidden dialogs awaiting deferred destruction.
        style = style.replace("FONT_FAMILY_PLACEHOLDER", font_family)
        if app.styleSheet() != style:
            app.setStyleSheet(style)

    def _set_settings_icon(self):
        from PyQt5.QtSvg import QSvgRenderer
        source = config.RESOURCE_DIR / "icons" / "settings.svg"
        # SVG currentColor is replaced for reliable contrast in both themes.
        if source.exists():
            color = "#e0e0e0" if self.settings.dark_mode else "#222222"
            svg = source.read_bytes().replace(b"currentColor", color.encode())
            pixmap = QPixmap(32, 32)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            QSvgRenderer(svg).render(painter)
            painter.end()
            self.settings_button.setIcon(QIcon(pixmap))

    def _populate_libraries(self):
        self.library_selector.blockSignals(True)
        self.library_selector.clear()
        for library in self.settings.libraries:
            self.library_selector.addItem(library.name, str(library.root))
        active = self.settings.active_library
        index = self.library_selector.findData(str(active.root)) if active else -1
        self.library_selector.setCurrentIndex(index)
        self.library_selector.blockSignals(False)

    def _busy(self):
        if hasattr(self, "ai_imports") and self.ai_imports.writing:
            return True
        if hasattr(self, "git_controller") and self.git_controller.task:
            return True
        for tab in (self.add_tab, self.edit_tab, self.remove_tab, self.extras_tab):
            if getattr(tab, "_library_operation_active", False): return True
            if any(isinstance(value, QThread) and value.isRunning() for value in vars(tab).values()):
                return True
        return False

    def _on_library_changed(self, index):
        if index < 0: return
        if self._busy():
            self._populate_libraries()
            self.statusBar().showMessage(tr('Wait for the current operation before switching libraries.'))
            return
        if not self._confirm_draft():
            self._populate_libraries()
            return
        previous = self.settings.active_root
        self.settings.active_root = self.library_selector.itemData(index)
        try:
            self.settings_store.save(self.settings, selection_only=True)
        except (OSError, ValueError) as error:
            self.settings.active_root = previous
            self._populate_libraries()
            self.statusBar().showMessage(str(error))
            return
        config.set_active_library(self.settings.active_library)
        self._refresh_library()

        if hasattr(self,"git_controller"):
            self.git_controller.update_controls()

    def _open_settings(self):
        if self._busy():
            self.statusBar().showMessage(tr('Wait for the current operation before changing settings.'))
            return
        if not self._confirm_draft():
            return
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec_() == QDialog.Accepted:
            try:
                self.settings_store.save(dialog.result_settings)
            except (OSError, ValueError) as error:
                self.statusBar().showMessage(tr('Could not save settings: ') + str(error))
                return
            language_changed = self.settings.language != dialog.result_settings.language
            self.settings = dialog.result_settings
            if language_changed:
                self._change_language()
            config.set_active_library(self.settings.active_library)
            self._populate_libraries()
            self._apply_theme()
            self._refresh_library()
            self.git_controller.settings_changed()

    def _change_language(self):
        """Rebuild idle tabs so every static label uses the selected language."""
        index = self.tabs.currentIndex()
        previous = self.takeCentralWidget()
        install_language(QApplication.instance(), self.settings.language)
        self._create_widgets()
        self.setWindowTitle(tr('Apium KiCad Library Manager'))
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)
        previous.deleteLater()

    def _set_library_usable(self, usable):
        self._library_usable = usable
        # Keep tab navigation available while library operations are disabled.
        for index in range(self.tabs.count()):
            self.tabs.widget(index).setEnabled(usable)

    def _refresh_library(self):
        cancel_task(getattr(self, "_index_task", None))
        self._index_task = None
        self._set_library_usable(False)
        for tab in (self.edit_tab, self.remove_tab):
            tab._search_timer.stop()
            tab.list_widget.setCurrentItem(None)
            tab.list_widget.model().replace(None)
        library = self.settings.active_library
        if not library:
            self.statusBar().showMessage(tr('Open Settings to add a library folder.'))
            return
        self.add_tab._clear_all_fields()

        def read_index():
            library.validate()
            return library_index(library.symbols)

        def loaded(snapshot, error):
            self._index_task = None
            if library != self.settings.active_library:
                return
            if error:
                self.statusBar().showMessage(str(error))
                return
            self._set_library_usable(True)
            for tab in (self.edit_tab, self.remove_tab):
                tab.list_widget.model().replace(snapshot, tab.search_field.text().strip())
            self._on_tab_changed(self.tabs.currentIndex())
            self.statusBar().showMessage(tr('Active library: ') + str(library.root))
            if hasattr(self, "git_controller"):
                self.git_controller.update_controls()

        try:
            # Small libraries parse in a few milliseconds. Never hold up the first
            # paint of a large library to parse the full KiCad document.
            if library.symbols.is_file() and library.symbols.stat().st_size > 32768:
                self.statusBar().showMessage(tr("Loading library…"))
                self._index_task = BackgroundTask(read_index, self, loaded)
                self._index_task.start()
            else:
                loaded(read_index(), None)
        except (OSError, ValueError) as error:
            loaded(None, error)

    def _on_tab_changed(self, idx):
        if not self._library_usable:
            return
        tab = self.tabs.widget(idx)
        if not isinstance(tab, (RemoveTab, EditTab)):
            return
        if tab is self.edit_tab and tab.has_draft():
            return
        model = tab.list_widget.model()
        try:
            if (model.snapshot is not None and
                    model.snapshot.stamp == library_stamp(self.settings.active_library.symbols)):
                tab.show_result_count()
                return
        except OSError as error:
            self.statusBar().showMessage(str(error))
            return
        tab.search_components()

    def _confirm_draft(self):
        if not self.edit_tab.has_draft():
            return True
        result = QMessageBox.question(self,tr('Unsaved changes'),tr('Save or discard your part changes before continuing.'),QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,QMessageBox.Cancel)
        if result == QMessageBox.Cancel:
            return False
        if result == QMessageBox.Save:
            self.edit_tab._save_changes()
            return not self.edit_tab.has_draft()
        self.edit_tab.list_widget.setCurrentItem(None)
        return True

    def closeEvent(self, event):
        if self._busy():
            self.statusBar().showMessage(tr('Wait for the current operation before closing.'))
            event.ignore()
            return
        if not self._confirm_draft():
            event.ignore()
            return
        from .ai_tasks import live_tasks, cancel_task
        if live_tasks():
            self.ai_imports.stop()
            for task in live_tasks():
                cancel_task(task)
            self.statusBar().showMessage(tr('Finishing background tasks before closing...'))
            event.ignore()
            QTimer.singleShot(100, self.close)
            return
        if hasattr(self, "git_controller"):
            self.git_controller.stop()
        self.ai_imports.stop()
        super().closeEvent(event)
