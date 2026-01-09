
import logging
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QIcon
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QProgressBar, QListWidget, QListWidgetItem,
    QCheckBox, QScrollArea, QMessageBox, QDialog
)

from ..config import SYMBOLS_PATH
from ..library_ops import (
    parse_symbols_from_library, 
    remove_symbol_from_library, 
    delete_footprint_and_model
)
from .utils import ClickableLabel
from .dialogs import ConfirmRemoveDialog
from .workers import SearchWorker, AddWorker
from ..utils import extract_lcsc_number

class ApiumLibraryManager(QMainWindow):
    """Main GUI application for managing the Apium KiCad library."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Apium KiCad Library Manager")
        self.setFixedSize(600, 400)

        # Set application icon
        # Assuming assets folder is in scripts/assets
        icon_path = Path(__file__).parent.parent.parent / "assets" / "icon.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        # State variables
        self.current_lcsc: Optional[str] = None
        self.part_info: Optional[dict] = None
        self.active_field: Optional[str] = None
        self.worker: Optional[QThread] = None

        self._create_widgets()
        self._setup_connections()
        self._update_button_states()

    def _create_widgets(self):
        """Create all GUI widgets."""
        # Central widget with tabs
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        # --- Add Tab ---
        add_tab = QWidget()
        add_layout = QVBoxLayout(add_tab)
        add_layout.setContentsMargins(20, 20, 20, 20)
        add_layout.setSpacing(10)

        title_label = QLabel("Add a Component to the Apium KiCad Library")
        title_font = QFont("Century Gothic", 12)
        title_font.setBold(True)
        title_label.setFont(title_font)
        add_layout.addWidget(title_label)
        add_layout.addSpacing(10)

        # JLCPCB Part No.
        jlcpcb_layout = QHBoxLayout()
        jlcpcb_label = QLabel("JLCPCB Part No.:")
        jlcpcb_label.setFixedWidth(120)
        self.jlcpcb_entry = QLineEdit()
        self.jlcpcb_entry.setPlaceholderText("e.g. C137099")
        self.jlcpcb_clear_btn = QPushButton("✕")
        self.jlcpcb_clear_btn.setFixedWidth(30)
        jlcpcb_layout.addWidget(jlcpcb_label)
        jlcpcb_layout.addWidget(self.jlcpcb_entry)
        jlcpcb_layout.addWidget(self.jlcpcb_clear_btn)
        add_layout.addLayout(jlcpcb_layout)

        # Mfr. Part No.
        mfr_layout = QHBoxLayout()
        mfr_label = QLabel("Mfr. Part No.:")
        mfr_label.setFixedWidth(120)
        self.mfr_entry = QLineEdit()
        self.mfr_entry.setPlaceholderText("e.g. RC1210FR-07220RL")
        self.mfr_clear_btn = QPushButton("✕")
        self.mfr_clear_btn.setFixedWidth(30)
        mfr_layout.addWidget(mfr_label)
        mfr_layout.addWidget(self.mfr_entry)
        mfr_layout.addWidget(self.mfr_clear_btn)
        add_layout.addLayout(mfr_layout)

        # JLC Parts Link (clickable label)
        link_layout = QHBoxLayout()
        self.link_label = ClickableLabel("JLC Parts Link:", "https://jlcpcb.com/parts")
        self.link_label.setFixedWidth(120)
        self.link_entry = QLineEdit()
        self.link_entry.setPlaceholderText("e.g. https://jlcpcb.com/partdetail/...")
        self.link_clear_btn = QPushButton("✕")
        self.link_clear_btn.setFixedWidth(30)
        link_layout.addWidget(self.link_label)
        link_layout.addWidget(self.link_entry)
        link_layout.addWidget(self.link_clear_btn)
        add_layout.addLayout(link_layout)

        # Status area
        status_layout = QHBoxLayout()
        self.status_label = QLabel("")
        self.progress = QProgressBar()
        self.progress.setFixedWidth(150)
        self.progress.setRange(0, 0)  # Indeterminate
        self.progress.hide()
        status_layout.addWidget(self.status_label)
        status_layout.addWidget(self.progress)
        status_layout.addStretch()
        add_layout.addLayout(status_layout)

        # Info area container (Validation + Details)
        info_container = QWidget()
        info_layout = QVBoxLayout(info_container)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(2)  # Tight spacing between validation and details

        # Validation status label
        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        self.validation_label.setStyleSheet("QLabel { font-size: 10pt; }")
        info_layout.addWidget(self.validation_label)

        # Info area for part details
        self.add_info_label = QLabel("")
        self.add_info_label.setWordWrap(True)
        self.add_info_label.setStyleSheet("QLabel { font-size: 10pt; color: #333; }")
        
        # Wrap info label in a scroll area
        self.add_info_scroll = QScrollArea()
        self.add_info_scroll.setWidgetResizable(True)
        self.add_info_scroll.setWidget(self.add_info_label)
        self.add_info_scroll.setFrameShape(QScrollArea.NoFrame)
        
        info_layout.addWidget(self.add_info_scroll)
        add_layout.addWidget(info_container)

        # Buttons
        button_layout = QHBoxLayout()
        button_layout.addStretch()
        self.search_btn = QPushButton("Search")
        self.search_btn.setFixedWidth(100)
        self.search_btn.setEnabled(False)
        self.add_btn = QPushButton("Add")
        self.add_btn.setFixedWidth(100)
        self.add_btn.setEnabled(False)
        button_layout.addWidget(self.search_btn)
        button_layout.addWidget(self.add_btn)
        add_layout.addLayout(button_layout)

        self.entries = {
            "jlcpcb": (self.jlcpcb_entry, self.jlcpcb_clear_btn),
            "mfr": (self.mfr_entry, self.mfr_clear_btn),
            "link": (self.link_entry, self.link_clear_btn),
        }

        self.tabs.addTab(add_tab, "Add")

        # --- Remove Tab ---
        remove_tab = QWidget()
        remove_layout = QVBoxLayout(remove_tab)
        remove_layout.setContentsMargins(20, 20, 20, 20)
        remove_layout.setSpacing(10)

        remove_title = QLabel("Remove a Component from the Apium KiCad Library")
        remove_font = QFont("Century Gothic", 12)
        remove_font.setBold(True)
        remove_title.setFont(remove_font)
        remove_layout.addWidget(remove_title)
        remove_layout.addSpacing(10)

        # Remove search fields
        self.remove_search_field = QLineEdit()
        self.remove_search_field.setPlaceholderText(
            "JLCPCB Part No. (C12345) or Mfr. Part No."
        )
        self.remove_search_btn = QPushButton("Search")
        self.remove_search_btn.setEnabled(False)

        # Auto Search Checkbox (normal Checkbox, checked by default)
        self.auto_search_switch = QCheckBox("Auto Search")
        self.auto_search_switch.setChecked(True)

        remove_search_layout = QHBoxLayout()
        remove_search_layout.addWidget(self.remove_search_field)
        remove_search_layout.addWidget(self.remove_search_btn)
        remove_search_layout.addWidget(self.auto_search_switch)
        remove_layout.addLayout(remove_search_layout)

        # Remove status
        self.remove_status_label = QLabel("")
        remove_layout.addWidget(self.remove_status_label)

        # Result list
        self.remove_list = QListWidget()
        remove_layout.addWidget(self.remove_list, stretch=1)

        # Remove details and button
        # Properties details in Scrollbox
        self.remove_details = QLabel("")
        self.remove_details.setWordWrap(True)

        self.remove_details_scroll = QScrollArea()
        self.remove_details_scroll.setWidgetResizable(True)
        self.remove_details_scroll.setFixedHeight(120)
        self.remove_details_scroll.setWidget(self.remove_details)
        remove_layout.addWidget(self.remove_details_scroll)

        self.remove_btn = QPushButton("Remove Selected")
        self.remove_btn.setEnabled(False)
        remove_layout.addWidget(self.remove_btn)

        self.tabs.addTab(remove_tab, "Remove")

        # Show all components immediately when opening the Remove page
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _setup_connections(self):
        # Add tab
        self.jlcpcb_entry.textChanged.connect(lambda: self._on_input_change("jlcpcb"))
        self.mfr_entry.textChanged.connect(lambda: self._on_input_change("mfr"))
        self.link_entry.textChanged.connect(lambda: self._on_input_change("link"))
        self.jlcpcb_clear_btn.clicked.connect(lambda: self._clear_field("jlcpcb"))
        self.mfr_clear_btn.clicked.connect(lambda: self._clear_field("mfr"))
        self.link_clear_btn.clicked.connect(lambda: self._clear_field("link"))
        
        # Enter key triggers search
        self.jlcpcb_entry.returnPressed.connect(self._on_search)
        self.mfr_entry.returnPressed.connect(self._on_search)
        self.link_entry.returnPressed.connect(self._on_search)
        
        self.search_btn.clicked.connect(self._on_search)
        self.add_btn.clicked.connect(self._on_add)

        # Remove tab
        self._setup_remove_search_connections()
        self.auto_search_switch.stateChanged.connect(self._on_auto_search_toggle)
        self.remove_search_btn.clicked.connect(self._on_remove_search)
        self.remove_list.currentItemChanged.connect(self._on_remove_select)
        self.remove_btn.clicked.connect(self._on_remove_confirm)

    # --- Add Tab Logic ---

    def _on_input_change(self, field_name: str):
        entry, _ = self.entries[field_name]
        value = entry.text().strip()
        if value:
            self.active_field = field_name
            for other_name, (other_entry, _) in self.entries.items():
                if other_name != field_name:
                    other_entry.setEnabled(False)
        else:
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
        self.active_field = None
        for _, (other_entry, _) in self.entries.items():
            other_entry.setEnabled(True)
        self.current_lcsc = None
        self.part_info = None
        self._clear_status()
        self._update_button_states()

    def _clear_all_fields(self):
        for field_name in self.entries:
            entry, _ = self.entries[field_name]
            entry.clear()
            entry.setEnabled(True)
        self.active_field = None
        self.current_lcsc = None
        self.part_info = None
        if hasattr(self, "add_info_label"):
            self.add_info_label.setText("")

    def _update_button_states(self):
        has_input = any(entry.text().strip() for entry, _ in self.entries.values())
        self.search_btn.setEnabled(has_input and self.current_lcsc is None)
        self.add_btn.setEnabled(bool(self.current_lcsc and self.part_info))

    def _set_status(self, message: str, status_type: str = "info"):
        if status_type == "success":
            self.status_label.setStyleSheet("color: green;")
        elif status_type == "error":
            self.status_label.setStyleSheet("color: red;")
        else:
            self.status_label.setStyleSheet("")
        self.status_label.setText(message)

    def _clear_status(self):
        self.status_label.setText("")
        self.status_label.setStyleSheet("")

    def _show_progress(self, show: bool = True):
        if show:
            self.progress.show()
        else:
            self.progress.hide()

    def _set_controls_enabled(self, enabled: bool):
        for field_name, (entry, clear_btn) in self.entries.items():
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
        for entry, _ in self.entries.values():
            value = entry.text().strip()
            if value:
                return value
        return None

    def _extract_lcsc_from_input(self, input_str: str) -> Optional[str]:
        lcsc = extract_lcsc_number(input_str)
        if lcsc:
            return lcsc
        return None

    def _on_search(self):
        input_value = self._get_search_input()
        if not input_value:
            return
        lcsc = self._extract_lcsc_from_input(input_value)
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
        self._set_controls_enabled(True)

        # Helper to format validation message
        def _get_validation_html(val_res):
            if val_res and not val_res.get("valid", True):
                warning = val_res.get("warning", "Unknown footprint issue")
                return f"<span style='color:red;'>⚠️ {warning}<br>You may want to look for an alternative part.</span>"
            elif val_res and val_res.get("valid", True):
                return f"<span style='color:green;'>✓ Footprint Pads OK</span>"
            return ""

        # Show the most important info below the input fields
        def _format_info(info):
            mpn = info.get("mpn", "")
            manufacturer = info.get("manufacturer", "")
            lcsc_num = info.get("lcsc", "")
            price = info.get("price", "")
            stock = info.get("stock", "")
            desc = info.get("description", "")
            basic = info.get("basic", "Unknown")
            lines = []
            
            if mpn:
                lines.append(f"<b>Name/Value:</b> {mpn}")
            if manufacturer:
                lines.append(f"<b>Manufacturer:</b> {manufacturer}")
            if lcsc_num:
                lines.append(f"<b>JLCPCB/LCSC Number:</b> {lcsc_num}")
            
            # Display Type (Basic/Extended)
            if basic == "Basic":
                lines.append(f"<b>Type:</b> <span style='color:green; font-weight:bold;'>Basic</span>")
            elif basic == "Extended":
                lines.append(f"<b>Type:</b> <span style='color:orange; font-weight:bold;'>Extended</span>")
            else:
                lines.append(f"<b>Type:</b> {basic}")

            if price:
                lines.append(f"<b>Price:</b> {price}")
            else:
                lines.append(f"<b>Price:</b> -")
            if stock != "":
                lines.append(f"<b>Stock:</b> {stock}")
            if desc:
                lines.append(f"<b>Description:</b> {desc}")
            return "<br>".join(lines)

        # Update Validation Label
        self.validation_label.setText(_get_validation_html(validation_result))

        if part_info and part_info.get("mpn"):
            self.current_lcsc = lcsc
            self.part_info = part_info
            mpn = part_info.get("mpn", "")
            manufacturer = part_info.get("manufacturer", "")
            status_text = f"✓ Part found: {mpn}"
            if manufacturer:
                status_text += f" ({manufacturer})"
            self._set_status(status_text, "success")
            self.add_info_label.setText(_format_info(part_info))
        else:
            self.current_lcsc = lcsc
            self.part_info = part_info
            self._set_status(f"✓ Part found: {lcsc}", "success")
            self.add_info_label.setText(_format_info({}))
        self._update_button_states()

    def _on_search_error(self, error_msg: str):
        self._show_progress(False)
        self._set_controls_enabled(True)
        self._set_status(f"Search failed: {error_msg}", "error")
        self.add_info_label.setText("")

    def _on_add(self):
        if not self.current_lcsc:
            return
            
        # Check if part already exists
        symbols = parse_symbols_from_library(SYMBOLS_PATH)
        existing_lcsc = set()
        existing_mpn = set()
        
        for sym in symbols:
            if sym.get("lcsc"):
                existing_lcsc.add(sym["lcsc"])
            if sym.get("mpn"):
                existing_mpn.add(sym["mpn"])
                
        # Check LCSC
        if self.current_lcsc in existing_lcsc:
            QMessageBox.warning(
                self, 
                "Duplicate Component", 
                f"The component with LCSC number '{self.current_lcsc}' already exists in the library."
            )
            return

        # Check MPN (if available)
        if self.part_info and self.part_info.get("mpn"):
            mpn = self.part_info["mpn"]
            if mpn in existing_mpn:
                QMessageBox.warning(
                    self, 
                    "Duplicate Component", 
                    f"The component with MPN '{mpn}' already exists in the library."
                )
                return

        self._set_controls_enabled(False)
        self._set_status("Adding part to library...")
        self._show_progress(True)
        self.worker = AddWorker(self.current_lcsc)
        self.worker.finished.connect(self._on_add_complete)
        self.worker.error.connect(self._on_add_error)
        self.worker.start()

    def _on_add_complete(self, success: bool, lcsc: str):
        self._show_progress(False)
        if success:
            part_id = self.part_info.get("mpn", lcsc) if self.part_info else lcsc
            self._set_status(f"✓ Successfully added: {part_id}", "success")
            self._clear_all_fields()
        else:
            self._set_status(f"Failed to add part: {lcsc}", "error")
        self._set_controls_enabled(True)
        self._update_button_states()

    def _on_add_error(self, error_msg: str):
        self._show_progress(False)
        self._set_controls_enabled(True)
        self._set_status(f"Error: {error_msg}", "error")

    # --- Remove Tab Logic ---

    def _on_remove_search_input(self):
        text = self.remove_search_field.text().strip()
        self.remove_search_btn.setEnabled(bool(text))

    def _on_auto_search_toggle(self):
        self._setup_remove_search_connections()
        if (
            self.auto_search_switch.isChecked()
            and self.remove_search_field.text().strip()
        ):
            self._on_remove_search()

    def _setup_remove_search_connections(self):
        try:
            self.remove_search_field.textChanged.disconnect()
        except Exception:
            pass
        if self.auto_search_switch.isChecked():
            self.remove_search_field.textChanged.connect(self._on_remove_search)
            self.remove_search_btn.setEnabled(False)
        else:
            self.remove_search_field.textChanged.connect(self._on_remove_search_input)
            self.remove_search_btn.setEnabled(
                bool(self.remove_search_field.text().strip())
            )

    def _on_remove_search(self):
        query = self.remove_search_field.text().strip().lower()
        self.remove_list.clear()
        self.remove_details.setText("")
        self.remove_btn.setEnabled(False)
        self.remove_status_label.setText("")
        
        symbols = parse_symbols_from_library(SYMBOLS_PATH)
        # Only consider main symbols (without _0_1 suffix)
        main_symbols = [sym for sym in symbols if not sym["name"].endswith("_0_1")]
        
        # Avoid duplicates: Name as key
        unique = {}
        logging.debug("--- All main symbols for delete menu ---")
        for sym in main_symbols:
            logging.debug(f"Symbol-Dict: {sym}")
            
        if not query:
            for sym in main_symbols:
                unique[sym["name"]] = sym
        else:
            for sym in main_symbols:
                found = (
                    query in sym["name"].lower()
                    or query in sym.get("mpn", "").lower()
                    or query in sym.get("lcsc", "").lower()
                )
                if not found:
                    for propkey, propval in sym.get("properties", {}).items():
                        if query in str(propval).lower():
                            found = True
                            break
                if found:
                    unique[sym["name"]] = sym
                    
        results = list(unique.values())
        if not results:
            self.remove_status_label.setText("No matching components found.")
            return
            
        for sym in results:
            lcsc_disp = sym.get("lcsc", "")
            if not lcsc_disp:
                lcsc_disp = sym.get("properties", {}).get("LCSC", "")
            logging.debug(f"Display: {sym['name']} - [{lcsc_disp}]")
            item = QListWidgetItem(f"{sym['name']} - [{lcsc_disp}]")
            item.setData(Qt.UserRole, sym)
            self.remove_list.addItem(item)
            
        self.remove_status_label.setText(f"{len(results)} component(s) found.")

    def _on_tab_changed(self, idx):
        if self.tabs.tabText(idx) == "Remove":
            self._on_remove_search()

    def _on_remove_select(self, current, previous):
        self.remove_details.setText("")
        self.remove_btn.setEnabled(False)
        if not current:
            return
        sym = current.data(Qt.UserRole)
        details = f"<b>Name:</b> {sym['name']}<br><b>MPN:</b> {sym.get('mpn', '')}<br><b>LCSC:</b> {sym.get('lcsc', '')}<br>"
        details += "<b>Properties:</b><br>"
        for k, v in sym.get("properties", {}).items():
            details += f"{k}: {v}<br>"
        self.remove_details.setText(details)
        self.remove_btn.setEnabled(True)
        self.remove_details_scroll.verticalScrollBar().setValue(0)

    def _on_remove_confirm(self):
        item = self.remove_list.currentItem()
        if not item:
            return
        sym = item.data(Qt.UserRole)
        dlg = ConfirmRemoveDialog(sym, self)
        if dlg.exec_() == QDialog.Accepted:
            ok = remove_symbol_from_library(SYMBOLS_PATH, sym["name"])
            delete_footprint_and_model(sym)
            if ok:
                # Validation
                error_msg = None
                try:
                    content = SYMBOLS_PATH.read_text(encoding="utf-8")
                    if (
                        not content.strip().startswith("(kicad_symbol_lib")
                        or len(content.strip()) < 30
                    ):
                        error_msg = "Symbol library file is invalid or empty after remove! Backup was created."
                except Exception as e:
                    error_msg = f"Error reading symbol file after remove: {e}"
                    
                if error_msg:
                    self.remove_status_label.setText(error_msg)
                else:
                    self.remove_status_label.setText(
                        f"✓ Component '{sym['name']}' removed."
                    )
                
                # Fix selection bug
                self.remove_list.blockSignals(True)
                self.remove_list.takeItem(self.remove_list.currentRow())
                self.remove_list.clearSelection()
                if self.remove_list.count() > 0:
                    self.remove_list.setCurrentRow(0)
                else:
                    self.remove_list.setCurrentItem(None)
                self.remove_list.blockSignals(False)
                
                # Manually trigger update
                self._on_remove_select(self.remove_list.currentItem(), None)
            else:
                self.remove_status_label.setText(
                    "Error: Could not remove symbol from library."
                )
