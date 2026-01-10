
import logging
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QProgressBar, QMessageBox, 
    QScrollArea, QFrame
)

from ...config import SYMBOLS_PATH
from ...library_ops import parse_symbols_from_library
from ..utils import ClickableLabel
from ..workers import SearchWorker, AddWorker
from ...utils import extract_lcsc_number

class AddTab(QWidget):
    """
    Tab for adding new components to the library from LCSC/JLCPCB.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        
        # State variables
        self.current_lcsc: Optional[str] = None
        self.part_info: Optional[dict] = None
        self.active_field: Optional[str] = None
        self.worker = None

        self._create_layout()
        self._setup_connections()
        self._update_button_states()

    def _create_layout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        
        title_font = QFont("Century Gothic", 12)
        title_font.setBold(True)
        title_label = QLabel("Add a Component")
        title_label.setFont(title_font)
        layout.addWidget(title_label)

        # JLCPCB Part No.
        jlcpcb_layout = QHBoxLayout()
        jlcpcb_label = QLabel("JLCPCB Part No.:")
        jlcpcb_label.setFixedWidth(120)
        self.jlcpcb_entry = QLineEdit()
        self.jlcpcb_entry.setPlaceholderText("e.g. C137099")
        self.jlcpcb_clear_btn = QPushButton("x")
        self.jlcpcb_clear_btn.setFixedWidth(30)
        jlcpcb_layout.addWidget(jlcpcb_label)
        jlcpcb_layout.addWidget(self.jlcpcb_entry)
        jlcpcb_layout.addWidget(self.jlcpcb_clear_btn)
        layout.addLayout(jlcpcb_layout)

        # Mfr. Part No.
        mfr_layout = QHBoxLayout()
        mfr_label = QLabel("Mfr. Part No.:")
        mfr_label.setFixedWidth(120)
        self.mfr_entry = QLineEdit()
        self.mfr_entry.setPlaceholderText("e.g. RC1210FR-07220RL")
        self.mfr_clear_btn = QPushButton("x")
        self.mfr_clear_btn.setFixedWidth(30)
        mfr_layout.addWidget(mfr_label)
        mfr_layout.addWidget(self.mfr_entry)
        mfr_layout.addWidget(self.mfr_clear_btn)
        layout.addLayout(mfr_layout)

        # JLC Parts Link
        link_layout = QHBoxLayout()
        self.link_label = ClickableLabel("JLC Parts Link:", "https://jlcpcb.com/parts")
        self.link_label.setFixedWidth(120)
        self.link_entry = QLineEdit()
        self.link_entry.setPlaceholderText("e.g. https://jlcpcb.com/partdetail/...")
        self.link_clear_btn = QPushButton("x")
        self.link_clear_btn.setFixedWidth(30)
        link_layout.addWidget(self.link_label)
        link_layout.addWidget(self.link_entry)
        link_layout.addWidget(self.link_clear_btn)
        layout.addLayout(link_layout)

        # Separator
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        layout.addWidget(line)

        # Value Field
        value_layout = QHBoxLayout()
        value_label = QLabel("Value:")
        value_label.setFixedWidth(120)
        self.value_entry = QLineEdit()
        self.value_entry.setPlaceholderText("Component Value (default: MPN)")
        self.value_entry.setEnabled(False)
        self.value_clear_btn = QPushButton("x")
        self.value_clear_btn.setFixedWidth(30)
        self.value_clear_btn.setEnabled(False)
        value_layout.addWidget(value_label)
        value_layout.addWidget(self.value_entry)
        value_layout.addWidget(self.value_clear_btn)
        layout.addLayout(value_layout)

        # Status & Progress
        status_layout = QHBoxLayout()
        self.status_label = QLabel("")
        self.progress = QProgressBar()
        self.progress.setFixedWidth(150)
        self.progress.setRange(0, 0) # Indeterminate
        self.progress.hide()
        status_layout.addWidget(self.status_label)
        status_layout.addWidget(self.progress)
        status_layout.addStretch()
        layout.addLayout(status_layout)

        # Info Display area
        info_container = QWidget()
        info_layout = QVBoxLayout(info_container)
        info_layout.setContentsMargins(0, 0, 0, 0)
        
        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        info_layout.addWidget(self.validation_label)

        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        self.info_scroll = QScrollArea()
        self.info_scroll.setWidgetResizable(True)
        self.info_scroll.setWidget(self.info_label)
        self.info_scroll.setFrameShape(QScrollArea.NoFrame)
        info_layout.addWidget(self.info_scroll)
        layout.addWidget(info_container)

        # Action Buttons
        button_layout = QHBoxLayout()
        button_layout.addStretch()
        self.search_btn = QPushButton("Search")
        self.search_btn.setEnabled(False)
        self.add_btn = QPushButton("Add")
        self.add_btn.setEnabled(False)
        button_layout.addWidget(self.search_btn)
        button_layout.addWidget(self.add_btn)
        layout.addLayout(button_layout)

        # Store entries mapping for easy access
        self.entries = {
            "jlcpcb": (self.jlcpcb_entry, self.jlcpcb_clear_btn),
            "mfr": (self.mfr_entry, self.mfr_clear_btn),
            "link": (self.link_entry, self.link_clear_btn),
            "value": (self.value_entry, self.value_clear_btn)
        }

    def _setup_connections(self):
        self.jlcpcb_entry.textChanged.connect(lambda: self._on_input_change("jlcpcb"))
        self.mfr_entry.textChanged.connect(lambda: self._on_input_change("mfr"))
        self.link_entry.textChanged.connect(lambda: self._on_input_change("link"))
        
        self.jlcpcb_clear_btn.clicked.connect(lambda: self._clear_field("jlcpcb"))
        self.mfr_clear_btn.clicked.connect(lambda: self._clear_field("mfr"))
        self.link_clear_btn.clicked.connect(lambda: self._clear_field("link"))
        self.value_clear_btn.clicked.connect(lambda: self._clear_field("value"))
        
        self.jlcpcb_entry.returnPressed.connect(self._on_search)
        self.mfr_entry.returnPressed.connect(self._on_search)
        self.link_entry.returnPressed.connect(self._on_search)
        self.search_btn.clicked.connect(self._on_search)
        self.add_btn.clicked.connect(self._on_add)

    def _on_input_change(self, field_name: str):
        entry, _ = self.entries[field_name]
        value = entry.text().strip()
        
        if value:
            self.active_field = field_name
            # Disable other main fields to avoid confusion
            for other_name, (other_entry, _) in self.entries.items():
                if other_name != field_name and other_name != "value": 
                    other_entry.setEnabled(False)
        else:
            # If current active field became empty, re-enable all
            if self.active_field == field_name:
                self.active_field = None
                for other_name, (other_entry, _) in self.entries.items():
                    other_entry.setEnabled(True)
                    
        self.current_lcsc = None
        self.part_info = None
        self._clear_status()
        self._update_button_states()

    def _clear_field(self, field_name: str):
        entry, _ = self.entries[field_name]
        entry.clear()
        
        if field_name != "value":
             self.active_field = None
             for _, (other_entry, _) in self.entries.items():
                 if other_entry != self.value_entry:
                    other_entry.setEnabled(True)
             
             # Reset Value field and disable it
             self.value_entry.setEnabled(False)
             self.value_clear_btn.setEnabled(False)
             self.value_entry.clear()

             self.current_lcsc = None
             self.part_info = None
             
        self._clear_status()
        self._update_button_states()

    def _clear_all_fields(self):
        for field_name in self.entries:
            entry, clear_btn = self.entries[field_name]
            entry.clear()
            if field_name == "value":
                entry.setEnabled(False)
                clear_btn.setEnabled(False)
            else:
                entry.setEnabled(True)
                clear_btn.setEnabled(True)
                
        self.active_field = None
        self.current_lcsc = None
        self.part_info = None
        self.info_label.setText("")
        self.validation_label.setText("")

    def _update_button_states(self):
        has_input = any(self.entries[k][0].text().strip() for k in ["jlcpcb", "mfr", "link"])
        # Enable search if we have input and haven't found a result yet
        self.search_btn.setEnabled(has_input and self.current_lcsc is None)
        # Enable Add if we have a resolved LCSC number
        self.add_btn.setEnabled(bool(self.current_lcsc))

    def _set_status(self, message: str, status_type: str = "info"):
        if status_type == "success":
            self.status_label.setStyleSheet("color: green;")
        elif status_type == "error":
            self.status_label.setStyleSheet("color: red;")
        else:
            self.status_label.setStyleSheet("")
        self.status_label.setText(message)

    def _clear_status(self):
        self.status_label.setStyleSheet("")
        self.status_label.setText("")

    def _show_progress(self, show: bool = True):
        return self.progress.show() if show else self.progress.hide()

    def _set_controls_enabled(self, enabled: bool):
        for field_name, (entry, clear_btn) in self.entries.items():
            if field_name == "value":
                # Value enabled only if we have a result and controls are globally enabled
                should_enable = enabled and bool(self.current_lcsc)
                entry.setEnabled(should_enable)
                clear_btn.setEnabled(should_enable)
                continue

            if enabled and self.active_field and field_name != self.active_field:
                entry.setEnabled(False)
            else:
                entry.setEnabled(enabled)
            clear_btn.setEnabled(enabled)
            
        if enabled:
            self._update_button_states()
        else:
            self.search_btn.setEnabled(False)
            self.add_btn.setEnabled(False)

    def _get_search_input(self) -> Optional[str]:
        for k in ["jlcpcb", "mfr", "link"]:
             entry = self.entries[k][0]
             value = entry.text().strip()
             if value:
                 return value
        return None

    def _on_search(self):
        input_value = self._get_search_input()
        if not input_value:
            return
            
        lcsc = extract_lcsc_number(input_value)
        if not lcsc:
            if self.active_field == "mfr":
                self._set_status("Please use JLCPCB Part No. or Link", "error")
                return
            self._set_status("Invalid input format", "error")
            return
            
        self._set_controls_enabled(False)
        self._set_status("Searching...")
        self._show_progress(True)
        
        self.worker = SearchWorker(lcsc)
        self.worker.finished.connect(self._on_search_complete)
        self.worker.error.connect(self._on_search_error)
        self.worker.start()

    def _on_search_complete(self, lcsc: str, part_info: dict, validation_result: dict):
        self._show_progress(False)
        self.current_lcsc = lcsc
        self._set_controls_enabled(True)

        # Validation Message
        if validation_result:
            if not validation_result.get("valid", True):
                warning = validation_result.get("warning", "Unknown footprint issue")
                self.validation_label.setText(f"<span style='color:red;'>? {warning}<br>You may want to look for an alternative part.</span>")
            else:
                self.validation_label.setText(f"<span style='color:green;'>? Footprint Pads OK</span>")
        else:
            self.validation_label.setText("")

        # Formatting Info
        self.part_info = part_info
        
        def _format_info(info):
            lines = []
            
            # Common fields
            mpn = info.get("mpn", "")
            mfr = info.get("manufacturer", "")
            lcsc_num = info.get("lcsc", "")
            package = info.get("package", "")
            datasheet = info.get("datasheet", "")
            desc = info.get("description", "")
            
            if mpn:
                lines.append(f"<b>MPN:</b> {mpn}")
            if mfr:
                 lines.append(f"<b>Manufacturer:</b> {mfr}")
            
            # Show Value prediction
            # Logic matches part_processor fallback: Value is MPN by default if no direct match logic
            value_preview = mpn if mpn else "Unknown"
            lines.append(f"<b>Value (Auto):</b> {value_preview}")

            if lcsc_num:
                lines.append(f"<b>LCSC:</b> {lcsc_num}")
            
            if package:
                lines.append(f"<b>Footprint/Package:</b> {package}")
            
            if datasheet:
                 lines.append(f"<b>Datasheet:</b> <a href='{datasheet}'>Open PDF</a>")

            if desc:
                lines.append(f"<b>Description:</b> {desc}")
                
            basic = info.get("basic", "Unknown")
            if basic == "Basic":
                lines.append(f"<b>Type:</b> <span style='color:green; font-weight:bold;'>Basic</span>")
            elif basic == "Extended":
                 lines.append(f"<b>Type:</b> <span style='color:orange; font-weight:bold;'>Extended</span>")
            else:
                 lines.append(f"<b>Type:</b> {basic}")

            lines.append(f"<b>Price:</b> {info.get('price', '-')}")
            if info.get("stock"):
                 lines.append(f"<b>Stock:</b> {info['stock']}")
                 
            return "<br>".join(lines)

        self.info_label.setText(_format_info(part_info))
        
        # Ensure links open
        self.info_label.setOpenExternalLinks(True)
        
        if part_info.get("mpn"):
             self.value_entry.setText(part_info["mpn"])
             mfr = part_info.get("manufacturer", "")
             status_text = f"? Part found: {part_info['mpn']}"
             if mfr: status_text += f" ({mfr})"
             self._set_status(status_text, "success")
        else:
             self.value_entry.setText(lcsc)
             self._set_status(f"? Part found: {lcsc}", "success")
             
        # Enable Value editing
        self.value_entry.setEnabled(True)
        self.value_clear_btn.setEnabled(True)
        self._update_button_states()

    def _on_search_error(self, error_msg: str):
        self._show_progress(False)
        self._set_controls_enabled(True)
        self._set_status(f"Search failed: {error_msg}", "error")
        self.info_label.setText("")

    def _on_add(self):
        if not self.current_lcsc:
            return
        
        # Check for duplicates
        symbols = parse_symbols_from_library(SYMBOLS_PATH)
        existing_lcsc = {s.get("lcsc") for s in symbols if s.get("lcsc")}
        existing_mpn = {s.get("mpn") for s in symbols if s.get("mpn")}
        
        if self.current_lcsc in existing_lcsc:
             if QMessageBox.question(self, "Duplicate", f"LCSC '{self.current_lcsc}' already exists. Add anyway?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.No:
                 return

        if self.part_info and self.part_info.get("mpn") in existing_mpn:
            if QMessageBox.question(self, "Duplicate", f"MPN '{self.part_info['mpn']}' already exists. Add anyway?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.No:
                 return

        self._set_controls_enabled(False)
        self._set_status("Adding part to library...")
        self._show_progress(True)
        
        user_value = self.value_entry.text().strip()
        self.worker = AddWorker(self.current_lcsc, value=user_value)
        self.worker.finished.connect(self._on_add_complete)
        self.worker.error.connect(self._on_add_error)
        self.worker.start()

    def _on_add_complete(self, success: bool, result_msg: str):
        self._show_progress(False)
        if success:
            self._set_status(f"? Successfully added: {result_msg}", "success")
            self._clear_all_fields()
        else:
            self._set_status(f"Failed to add part: {result_msg}", "error")
        self._set_controls_enabled(True)
        self._update_button_states()

    def _on_add_error(self, error_msg: str):
        self._show_progress(False)
        self._set_controls_enabled(True)
        self._set_status(f"Error: {error_msg}", "error")
