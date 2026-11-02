"""Small tool launcher registry; every tool owns its own dialog."""
from dataclasses import dataclass
from PyQt5.QtCore import QSize, pyqtSignal
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QGridLayout, QLabel, QGroupBox

from ... import config
from ...localization import tr
from ..logo_dialog import LogoDialog
from ..icon_buttons import HighlightPushButton


@dataclass(frozen=True)
class ExtraTool:
    title: str
    description: str
    icon: str
    dialog: object


class ExtrasTab(QWidget):
    library_changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._library_operation_active = False
        self.dialog = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        heading = QLabel(tr("Library tools"))
        heading.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(heading)
        grid = QGridLayout()
        tools = [ExtraTool(tr("Add PCB Logo"), tr("Import artwork, create PCB logo sizes and layers, and manage saved logo families."), "add_logo.svg", LogoDialog)]
        for index, tool in enumerate(tools):
            tile = QGroupBox()
            content = QVBoxLayout(tile)
            button = HighlightPushButton(tool.title)
            button.set_source_icon(config.RESOURCE_DIR / "icons" / tool.icon)
            button.setIconSize(QSize(40, 40))
            button.setMinimumHeight(65)
            button.clicked.connect(lambda checked=False, tool=tool: self.launch(tool))
            content.addWidget(button)
            description = QLabel(tool.description)
            description.setWordWrap(True)
            content.addWidget(description)
            grid.addWidget(tile, index // 2, index % 2)
            if index == 0:
                self.logo_button = button
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addStretch()

    def launch(self, tool):
        if self._library_operation_active:
            return
        library = config.get_library()
        self._library_operation_active = True
        try:
            self.dialog = tool.dialog(library, self)
            self.dialog.saved.connect(self.library_changed.emit)
            self.dialog.exec_()
        finally:
            if self.dialog is not None:
                self.dialog.deleteLater()
            self.dialog = None
            self._library_operation_active = False
