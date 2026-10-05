
import logging
from pathlib import Path
import sys

from PyQt5.QtGui import QIcon
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QMainWindow, QTabWidget, QCheckBox, QApplication

from .tabs.add_tab import AddTab
from .tabs.remove_tab import RemoveTab
from .tabs.edit_tab import EditTab
from .window_policy import install_dialog_window_policy

class ApiumLibraryManager(QMainWindow):
    """
    Main GUI application for managing the Apium KiCad library.
    Acts as a container for functional tabs: Add, Remove, and Edit.
    """

    def __init__(self):
        super().__init__()
        install_dialog_window_policy()
        self.setWindowTitle("Apium KiCad Library Manager")
        self.resize(1050, 800)
        self.setMinimumSize(1050, 800)

        # Set application icon
        icon_path = Path(__file__).parent.parent.parent / "assets" / "icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._create_widgets()
        
        # Default Dark Mode
        self.dark_mode_switch.setChecked(True)
        self._apply_theme()

    def _create_widgets(self):
        """Initialize the tabbed interface."""
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        
        # Dark Mode Switch
        self.dark_mode_switch = QCheckBox("Dark Mode")
        self.dark_mode_switch.setChecked(True)
        self.dark_mode_switch.stateChanged.connect(self._toggle_theme)
        
        # Add switch to the top-right corner of the tab bar
        self.tabs.setCornerWidget(self.dark_mode_switch, Qt.TopRightCorner)
        
        # Instantiate Tabs
        self.add_tab = AddTab()
        self.remove_tab = RemoveTab()
        self.edit_tab = EditTab()
        
        # Add to TabWidget
        self.tabs.addTab(self.add_tab, "Add")
        self.tabs.addTab(self.remove_tab, "Remove")
        self.tabs.addTab(self.edit_tab, "Edit")
        
        self.tabs.currentChanged.connect(self._on_tab_changed)
        
        # Connect Signals
        self.add_tab.component_added.connect(self._handle_component_added)

    def _handle_component_added(self, part_id: str, edit_requested: bool):
        """Handle component added event from Add Tab."""
        if edit_requested:
             # Switch to Edit Tab (Index 2)
             self.tabs.setCurrentWidget(self.edit_tab)
             # Auto-load the new part
             self.edit_tab.auto_load_part(part_id)

    def _toggle_theme(self):
        self._apply_theme()

    def _apply_theme(self):
        is_dark = self.dark_mode_switch.isChecked()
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
            QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget {
                background-color: #3a3a3a;
                color: #ffffff;
                border: 1px solid #555555;
                border-radius: 4px;
                padding: 4px;
            }
            QLineEdit:focus, QTextEdit:focus, QListWidget:focus {
                border: 1px solid #777777;
            }
            QListWidget::item:selected {
                background-color: #555555; /* Light Grey Highlight */
                color: #ffffff;
                border: none;
            }
            QListWidget::item:hover {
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
            style = style.replace("FONT_FAMILY_PLACEHOLDER", font_family)
            app.setStyleSheet(style)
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
            QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget {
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
            style = style.replace("FONT_FAMILY_PLACEHOLDER", font_family)
            app.setStyleSheet(style)

    def _on_tab_changed(self, idx):
        """Handle tab switching events."""
        current_widget = self.tabs.widget(idx)
        
        # Auto-refresh lists when switching to Remove or Edit tabs
        if isinstance(current_widget, RemoveTab):
            current_widget.search_components()
        elif isinstance(current_widget, EditTab):
            current_widget.search_components()
