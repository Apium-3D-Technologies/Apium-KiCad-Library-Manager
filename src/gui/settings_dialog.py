"""Application preferences and registered library folders."""
from apium_lib.localization import LANGUAGES, tr
from pathlib import Path
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import (
    QAbstractButton, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from .. import config
from .ai_settings import AISettingsGroup


class ThemeSwitch(QAbstractButton):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setAccessibleName(tr('Dark mode'))
        self.setToolTip(tr('Switch between dark mode and light mode'))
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
        self.git_settings = {str(library.root): library.git for library in settings.libraries}
        self.setWindowTitle(tr('Settings'))
        self.resize(1050, 800)
        self.setMinimumSize(1050, 800)
        layout = QVBoxLayout(self)
        preferences = QGroupBox(tr('Preferences'))
        form = QFormLayout(preferences)
        self.language = QComboBox()
        for language, (_, label) in LANGUAGES.items():
            self.language.addItem(label, language)
        self.language.setCurrentIndex(self.language.findData(settings.language))
        form.addRow(tr('Language:'), self.language)
        theme_row = QHBoxLayout()
        self.theme_switch = ThemeSwitch(settings.dark_mode)
        theme_row.addWidget(self.theme_switch)
        self.theme_label = QLabel()
        theme_row.addWidget(self.theme_label)
        theme_row.addStretch()
        self.theme_switch.toggled.connect(self._update_theme_label)
        self._update_theme_label(settings.dark_mode)
        form.addRow(tr('Theme:'), theme_row)
        layout.addWidget(preferences)
        self.ai_group = AISettingsGroup(settings.ai, self)
        layout.addWidget(self.ai_group)
        label = QLabel(tr('Register library folders here, then select the active library in the main window.\nConfigure the KiCad path variable in KiCad to point to the library folder.'))
        label.setWordWrap(True)
        layout.addWidget(label)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(column) for column in self.COLUMNS])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        for library in settings.libraries:
            self.add_library(library)
        actions = QHBoxLayout()
        add = QPushButton(tr('Add Library Folder...'))
        add.clicked.connect(self.browse_library)
        remove = QPushButton(tr('Remove Selected'))
        remove.clicked.connect(self.remove_selected)
        actions.addWidget(add)
        actions.addWidget(remove)
        git_settings = QPushButton(tr('Library Git Settings'))
        git_settings.clicked.connect(self.edit_git_settings)
        actions.addWidget(git_settings)
        clone = QPushButton(tr('Download library via Git'))
        clone.clicked.connect(self.clone_library)
        actions.addWidget(clone)
        actions.addStretch()
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_theme_label(self, checked):
        self.theme_label.setText(tr('Dark mode') if checked else tr('Light mode'))

    def add_library(self, library):
        self.git_settings[str(library.root)] = library.git
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = (library.name, library.root, library.symbols, library.footprints, library.models, library.model_variable)
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            self.table.setItem(row, column, item)

    def browse_library(self):
        folder = QFileDialog.getExistingDirectory(self, tr('Select Library Folder'))
        if folder:
            try:
                self.add_library(config.LibraryPaths.discover(folder))
            except ValueError as error:
                QMessageBox.warning(self, tr('Invalid Library Folder'), str(error))

    def remove_selected(self):
        for row in sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def edit_git_settings(self):
        from .git_dialogs import LibraryGitDialog
        row = self.table.currentRow()
        if row < 0:
            return
        try:
            library = self.read_settings().libraries[row]
            dialog = LibraryGitDialog(library, self)
            if dialog.exec_() == QDialog.Accepted:
                self.git_settings[str(dialog.result_library.root)] = dialog.result_library.git
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, tr('Invalid Settings'), str(error))

    def clone_library(self):
        from .git_dialogs import CloneDialog
        dialog = CloneDialog(self)
        if dialog.exec_() == QDialog.Accepted:
            self.add_library(dialog.result_library)

    def read_settings(self):
        libraries = []
        for row in range(self.table.rowCount()):
            values = [self.table.item(row, col).text().strip() for col in range(self.table.columnCount())]
            root = str(Path(values[1]).expanduser().resolve())
            libraries.append(config.LibraryPaths(values[0], *(Path(value).expanduser().resolve() for value in values[1:5]), values[5], self.git_settings.get(root, config.GitSettings())))
        settings = config.AppSettings(self.language.currentData(), self.theme_switch.isChecked(), libraries,
                                      self.settings.active_root, self.ai_group.read_settings())
        settings.validate()
        return settings

    def accept(self):
        if self.ai_group.busy:
            return
        try:
            self.result_settings = self.read_settings()
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, tr('Invalid Settings'), str(error))
            return
        self.ai_group.save_key(self._key_saved)

    def _key_saved(self, error):
        if error:
            QMessageBox.warning(self, tr('Invalid Settings'), tr(str(error)))
            return
        self.ai_group.stop()
        super().accept()

    def reject(self):
        if self.ai_group.saving_key:
            return
        self.ai_group.stop()
        super().reject()
