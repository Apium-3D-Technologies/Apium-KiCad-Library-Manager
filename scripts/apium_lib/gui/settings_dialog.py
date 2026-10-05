"""Application preferences and registered library folders."""
from pathlib import Path
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import (
    QAbstractButton, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from .. import config


class ThemeSwitch(QAbstractButton):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setAccessibleName("Dark mode")
        self.setToolTip("Switch between dark mode and light mode")
        self.setFixedSize(48, 26)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(48, 26)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#8b0000" if self.isChecked() else "#777777"))
        painter.drawRoundedRect(0, 0, 48, 26, 13, 13)
        painter.setBrush(QColor("white"))
        painter.drawEllipse(25 if self.isChecked() else 3, 3, 20, 20)
        if self.hasFocus():
            painter.setPen(QColor("#4a90e2"))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(1, 1, 46, 24, 12, 12)


class SettingsDialog(QDialog):
    COLUMNS = ["Name", "Library Folder", "Symbol File", "Footprint Folder", "3D Model Folder", "KiCad Path Variable"]

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.result_settings = None
        self.setWindowTitle("Settings")
        self.resize(1100, 500)
        self.setMinimumSize(1100, 500)
        layout = QVBoxLayout(self)
        preferences = QGroupBox("Preferences")
        form = QFormLayout(preferences)
        self.language = QComboBox()
        self.language.addItem("English")
        form.addRow("Language:", self.language)
        theme_row = QHBoxLayout()
        self.theme_switch = ThemeSwitch(settings.dark_mode)
        theme_row.addWidget(self.theme_switch)
        self.theme_label = QLabel()
        theme_row.addWidget(self.theme_label)
        theme_row.addStretch()
        self.theme_switch.toggled.connect(self._update_theme_label)
        self._update_theme_label(settings.dark_mode)
        form.addRow("Theme:", theme_row)
        layout.addWidget(preferences)
        label = QLabel("Register library folders here, then select the active library in the main window.\nConfigure the KiCad path variable in KiCad to point to the library folder.")
        label.setWordWrap(True)
        layout.addWidget(label)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        for library in settings.libraries:
            self.add_library(library)
        actions = QHBoxLayout()
        add = QPushButton("Add Library Folder...")
        add.clicked.connect(self.browse_library)
        remove = QPushButton("Remove Selected")
        remove.clicked.connect(self.remove_selected)
        actions.addWidget(add)
        actions.addWidget(remove)
        actions.addStretch()
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_theme_label(self, checked):
        self.theme_label.setText("Dark mode" if checked else "Light mode")

    def add_library(self, library):
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = (library.name, library.root, library.symbols, library.footprints, library.models, library.model_variable)
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            self.table.setItem(row, column, item)

    def browse_library(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Library Folder")
        if folder:
            try:
                self.add_library(config.LibraryPaths.discover(folder))
            except ValueError as error:
                QMessageBox.warning(self, "Invalid Library Folder", str(error))

    def remove_selected(self):
        for row in sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def read_settings(self):
        libraries = []
        for row in range(self.table.rowCount()):
            values = [self.table.item(row, col).text().strip() for col in range(self.table.columnCount())]
            libraries.append(config.LibraryPaths(values[0], *(Path(value).expanduser().resolve() for value in values[1:5]), values[5]))
        settings = config.AppSettings(self.language.currentText(), self.theme_switch.isChecked(), libraries, self.settings.active_root)
        settings.validate()
        return settings

    def accept(self):
        try:
            self.result_settings = self.read_settings()
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Invalid Settings", str(error))
            return
        super().accept()
