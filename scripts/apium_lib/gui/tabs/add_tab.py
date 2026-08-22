

from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QProgressBar, QMessageBox, 
    QScrollArea, QFrame, QGroupBox, QGridLayout
)

from ...config import SYMBOLS_PATH
from ...library_ops import parse_symbols_from_library
from ..utils import ClickableLabel
from ..dialogs import ReferenceSelectionDialog, UnitKeypadDialog
from ..workers import SearchWorker, AddPartWorker
from ...utils import extract_lcsc_number
from PyQt5.QtCore import pyqtSignal

class AddTab(QWidget):
    """
    Tab for adding new components to the library from LCSC/JLCPCB.
    """
    # Signal emitted when a component is added: (part_id, edit_requested)
    component_added = pyqtSignal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        
        # State variables
        self.current_lcsc: Optional[str] = None
        self.part_info: Optional[dict] = None
        self.active_field: Optional[str] = None
        self.worker = None
        self._edit_requested = False
        
        # Reference sources state
        self._ref_sources = {
            "symbol": None,
            "footprint": None,
            "model": None
        }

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

        # JLC No. / LCSC
        jlcpcb_layout = QHBoxLayout()
        jlcpcb_label = QLabel("JLC No. / LCSC:")
        jlcpcb_label.setStyleSheet("font-weight: bold;")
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
        mfr_label = QLabel("MPN / Part-Nr:")
        mfr_label.setStyleSheet("font-weight: bold;")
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
        self.link_label.setStyleSheet("font-weight: bold; color: #4a90e2;") # Link color also bold
        self.link_label.setFixedWidth(120)
        self.link_entry = QLineEdit()
        self.link_entry.setPlaceholderText("e.g. https://jlcpcb.com/partdetail/...")
        self.link_clear_btn = QPushButton("x")
        self.link_clear_btn.setFixedWidth(30)
        link_layout.addWidget(self.link_label)
        link_layout.addWidget(self.link_entry)
        link_layout.addWidget(self.link_clear_btn)
        layout.addLayout(link_layout)

        # Separator (Styled for visibility in Dark Mode)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        line.setStyleSheet("background-color: #808080;") # Ensure visibility
        layout.addWidget(line)

        # Value Row (Reference + Value)
        value_layout = QHBoxLayout()
        
        # Reference Field
        ref_label = QLabel("Reference:")
        ref_label.setStyleSheet("font-weight: bold;")
        ref_label.setFixedWidth(80)
        self.ref_entry = QLineEdit()
        self.ref_entry.setPlaceholderText("U")
        self.ref_entry.setEnabled(False) # Enabled after search
        
        value_layout.addWidget(ref_label)
        value_layout.addWidget(self.ref_entry, stretch=1)
        value_layout.addSpacing(20)

        # Value Field
        value_label = QLabel("Value:")
        value_label.setStyleSheet("font-weight: bold;")
        value_label.setFixedWidth(60) # Smaller fixed width
        self.value_entry = QLineEdit()
        self.value_entry.setPlaceholderText("Component Value")
        self.value_entry.setEnabled(False)
        
        # Add Unit Button
        self.add_unit_btn = QPushButton("Add Unit")
        self.add_unit_btn.setFixedWidth(80)
        self.add_unit_btn.setEnabled(False)
        self.add_unit_btn.clicked.connect(self._show_unit_dialog)
        
        self.value_clear_btn = QPushButton("x")
        self.value_clear_btn.setFixedWidth(30)
        self.value_clear_btn.setEnabled(False)
        
        value_layout.addWidget(value_label)
        value_layout.addWidget(self.value_entry, stretch=1)
        value_layout.addWidget(self.add_unit_btn)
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

        # Validation Message (Moved outside box)
        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)

        # Info Display area (Boxed)
        self.info_group = QGroupBox("Part Details")
        info_layout = QVBoxLayout(self.info_group)
        info_layout.setContentsMargins(10, 15, 10, 10) # Add padding inside box
        
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        self.info_scroll = QScrollArea()
        self.info_scroll.setWidgetResizable(True)
        self.info_scroll.setWidget(self.info_label)
        self.info_scroll.setFrameShape(QScrollArea.NoFrame)
        info_layout.addWidget(self.info_scroll)
        
        # Reference Part Section (Advanced)
        self.ref_group = QGroupBox("Advanced: Use Geometry from Reference Parts")
        self.ref_group.setCheckable(True)
        self.ref_group.setChecked(False)
        ref_layout = QVBoxLayout(self.ref_group)
        
        self.btn_select_refs = QPushButton("Select Geometries")
        self.btn_select_refs.clicked.connect(self._show_ref_dialog)
        ref_layout.addWidget(self.btn_select_refs)
        
        self.lbl_ref_status = QLabel("Using Target (Default)")
        self.lbl_ref_status.setStyleSheet("color: #808080; font-style: italic;")
        ref_layout.addWidget(self.lbl_ref_status)
        
        layout.addWidget(self.ref_group)
        
        layout.addWidget(self.info_group)

        # Action Buttons
        button_layout = QHBoxLayout()
        button_layout.addStretch()
        self.search_btn = QPushButton("Search")
        self.search_btn.setEnabled(False)
        self.add_btn = QPushButton("Add")
        self.add_btn.setEnabled(False)
        self.add_edit_btn = QPushButton("Add && Edit")
        self.add_edit_btn.setEnabled(False)
        
        button_layout.addWidget(self.search_btn)
        button_layout.addWidget(self.add_btn)
        button_layout.addWidget(self.add_edit_btn)
        
        # Manual Import Button
        self.manual_import_btn = QPushButton("Import Manually...")
        self.manual_import_btn.clicked.connect(self._show_manual_import_dialog)
        button_layout.addWidget(self.manual_import_btn)
        
        layout.addLayout(button_layout)

        # Store entries mapping for easy access
        self.entries = {
            "jlcpcb": (self.jlcpcb_entry, self.jlcpcb_clear_btn),
            "mfr": (self.mfr_entry, self.mfr_clear_btn),
            "link": (self.link_entry, self.link_clear_btn),
            "value": (self.value_entry, self.value_clear_btn)
        }

    # ... (skipping to _on_search_complete for icon fix)

    def _on_search_complete(self, lcsc: str, part_info: dict, validation_result: dict):
        self._show_progress(False)
        self.current_lcsc = lcsc
        self._set_controls_enabled(True)

        # Validation Message
        if validation_result:
            if not validation_result.get("valid", True):
                warning = validation_result.get("warning", "Unknown footprint issue")
                self.validation_label.setText(f"<span style='color:red;'>⚠ {warning}<br>You may want to look for an alternative part.</span>")
            else:
                self.validation_label.setText(f"<span style='color:green;'>✓ Footprint Pads OK</span>")
        else:
            self.validation_label.setText("")

        # Formatting Info (unchanged logic, just context)
        # ...

        # Ensure links open
        self.info_label.setOpenExternalLinks(True)
        
        if part_info.get("mpn"):
             self.value_entry.setText(part_info["mpn"])
             mfr = part_info.get("manufacturer", "")
             status_text = f"✓ Part found: {part_info['mpn']}"
             if mfr: status_text += f" ({mfr})"
             self._set_status(status_text, "success")
        else:
             self.value_entry.setText(lcsc)
             self._set_status(f"✓ Part found: {lcsc}", "success")
             
        # Enable Value editing
        self.value_entry.setEnabled(True)
        self.value_clear_btn.setEnabled(True)
        self._update_button_states()

    # ... (skipping to _on_add_complete)

    def _on_add_complete(self, success: bool, result_msg: str):
        self._show_progress(False)
        
        if not success and result_msg == "CONFIRM_PATCH":
            self._handle_patch_confirmation()
            return
            
        if success:
            self._set_status(f"Successfully added: {result_msg}", "success")
            self._clear_all_fields()
        else:
            self._set_status(f"Failed to add part: {result_msg}", "error")
        self._set_controls_enabled(True)
        self._update_button_states()

        if enabled:
            self._update_button_states()
        else:
            self.search_btn.setEnabled(False)
            self.add_btn.setEnabled(False)
            self.add_edit_btn.setEnabled(False)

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
        self.add_btn.clicked.connect(lambda: self._on_add(edit=False))
        self.add_edit_btn.clicked.connect(lambda: self._on_add(edit=True))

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
        
        # Reset Advanced Settings
        self.ref_group.setChecked(False)
        self._ref_sources = {"symbol": None, "footprint": None, "model": None}
        self._update_ref_status()
        
        self.info_label.setText("")
        self.validation_label.setText("")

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
            self.add_edit_btn.setEnabled(False)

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
        
        # Check for duplicates before fetching
        try:
            symbols = parse_symbols_from_library(SYMBOLS_PATH)
            existing_lcsc = {s.get("lcsc") for s in symbols if s.get("lcsc")}
            existing_mpn = {s.get("mpn") for s in symbols if s.get("mpn")}
            
            duplicate_found = False
            match_msg = ""
            
            if lcsc and lcsc in existing_lcsc:
                duplicate_found = True
                match_msg = f"LCSC '{lcsc}'"
            elif input_value in existing_mpn: # Assuming input_value is MPN if not LCSC
                duplicate_found = True
                match_msg = f"MPN '{input_value}'"
                
            if duplicate_found:
                reply = QMessageBox.question(
                    self, 
                    "Duplicate Component", 
                    f"Component matching {match_msg} already exists in the library.\n\nDo you want to fetch it anyway?",
                    QMessageBox.Yes | QMessageBox.No, 
                    QMessageBox.No
                )
                if reply == QMessageBox.No:
                    return
        except Exception as e:
            # Don't block search if library check fails, just log/print
            import logging
            logging.warning(f"Failed to check for duplicates: {e}")

        if not lcsc:
             # Assume it's a keyword/MPN search if it's not a direct LCSC or URL
             lcsc = input_value.strip()
            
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
                if not validation_result.get("geometry_available", True):
                    self.ref_group.setChecked(True)
                    self.ref_group.setEnabled(True)
                    self.btn_select_refs.setEnabled(True)
                    self.validation_label.setText(
                        f"<span style='color:red;'>{warning}<br>"
                        "Select Geometries is now enabled. Enter an LCSC part "
                        "number to use its Symbol, Footprint, and 3D Model.</span>"
                    )
                else:
                    self.validation_label.setText(
                        f"<span style='color:red;'>{warning}<br>"
                        "You may want to look for an alternative part.</span>"
                    )
            else:
                self.validation_label.setText(f"<span style='color:green;'>Footprint Pads OK</span>")
        else:
            self.validation_label.setText("")

        # Formatting Info
        self.part_info = part_info
        
        # ... (rest of search/update logic)
        self._update_part_info()

    def _update_part_info(self):
        """Update UI with fetched part information."""
        if self.part_info is None or not isinstance(self.part_info, dict):
            # logging.warning("part_info is None or valid dict, skipping update.")
            return

        # 1. Populate basic fields
        mpn_text = self.part_info.get("mpn", "")
        
        # Block signals to prevent _on_input_change from clearing self.part_info
        self.mfr_entry.blockSignals(True)
        self.mfr_entry.setText(mpn_text)
        self.mfr_entry.blockSignals(False)
        
        # 2. Populate Value (Default to MPN if Value not set)
        mpn = self.part_info.get("mpn", "")
        
        self.value_entry.blockSignals(True)
        self.value_entry.setText(mpn)
        self.value_entry.blockSignals(False)
        
        # 3. Formatted Info Display (HTML Table)
        def _format_info(info):
            html = """
            <style>
                table { border-collapse: collapse; width: 100%; font-family: 'Century Gothic', sans-serif; }
                td.label { font-weight: bold; color: #a0a0a0; padding: 4px 8px 4px 0; vertical-align: top; width: 120px; }
                td.value { padding: 4px 0; vertical-align: top; } 
                a { color: #4a90e2; text-decoration: none; font-weight: bold; }
            </style>
            <table>
            """
            
            # Helper for Type color
            basic_info = info.get("basic", "Unknown")
            if basic_info == "Basic":
                type_html = "<span style='color:#4caf50; font-weight:bold;'>Basic</span>"
            elif basic_info == "Extended":
                type_html = "<span style='color:#ff9800; font-weight:bold;'>Extended</span>"
            else:
                type_html = basic_info

            # Add rows
            fields = {
                "Manufacturer": info.get("manufacturer"),
                "MPN": info.get("mpn"),
                "LCSC": info.get("lcsc"), # Added LCSC
                "Type": type_html,        # Added Type
                "Description": info.get("description"),
                "Package": info.get("package"),
                "Stock": info.get("stock"),
                "Price": info.get("price"),
                "Category": info.get("category"),
                "Datasheet": f"<a href='{info.get('datasheet')}'>Link</a>" if info.get("datasheet") else ""
            }
            
            for label, val in fields.items():
                if val:
                    html += f"<tr><td class='label'>{label}:</td><td class='value'>{val}</td></tr>"
            
            html += "</table>"
            return html

        self.info_label.setText(_format_info(self.part_info))
        self.info_label.setOpenExternalLinks(True)
        
        # 3. Update Description/Intro for guessing
        desc = self.part_info.get("description", "")
        intro = self.part_info.get("intro", "") or desc
        
        # 4. Auto-guess Reference
        category = self.part_info.get("category", "")
        ref_designator = self._guess_reference(intro, mpn, category)
        self.ref_entry.setText(ref_designator)
        
        # Enable extended controls
        self.value_entry.setEnabled(True)
        self.add_unit_btn.setEnabled(True)
        self.value_clear_btn.setEnabled(True)
        self.ref_entry.setEnabled(True)
        
        # Check source availability
        sources = self.part_info.get("sources", {})
        self._ref_sources["symbol"] = sources.get("symbol")
        self._ref_sources["footprint"] = sources.get("footprint") 
        self._ref_sources["model"] = sources.get("model")
        
        self._update_button_states()
        self._set_status(f"Part found: {mpn}", "success")

    def _guess_reference(self, description: str, mpn: str, category: str = "") -> str:
        """Guess KiCad reference designator from category/description/MPN."""
        desc = description.lower()
        mpn = mpn.lower()
        cat = category.lower()
        
        # Priority 1: Category (Most reliable)
        if "resistor" in cat: return "R"
        if "capacitor" in cat: return "C"
        if "inductor" in cat or "choke" in cat: return "L"
        if "diode" in cat or "rectifier" in cat: return "D"
        if "transistor" in cat or "fet" in cat or "mosfet" in cat or "igbt" in cat: return "Q"
        if "switch" in cat or "button" in cat: return "SW"
        if "fuse" in cat: return "F"
        if "connector" in cat or "header" in cat or "terminal" in cat: return "J"
        if "crystal" in cat or "oscillator" in cat or "resonator" in cat: return "Y"
        if "relay" in cat: return "K"
        if "transformer" in cat: return "T"
        
        # Priority 2: Description (Fallback)
        if "resistor" in desc or "res " in desc: return "R"
        if "capacitor" in desc or "cap " in desc: return "C"
        if "inductor" in desc or "choke" in desc: return "L"
        if "diode" in desc:
            if "zener" in desc: return "D"
            if "led" in desc: return "D"
            return "D"
        if "transistor" in desc or "fet" in desc or "mosfet" in desc: return "Q"
        if "switch" in desc or "button" in desc: return "SW"
        if "fuse" in desc: return "F"
        if "connector" in desc or "header" in desc: return "J"
        if "crystal" in desc or "oscillator" in desc: return "Y"
        if "ferrite" in desc or "bead" in desc: return "FB"
            
        return "U" # Default to IC



    def _on_search_error(self, error_msg: str):
        self._show_progress(False)
        self._set_controls_enabled(True)
        self._set_status(f"Search failed: {error_msg}", "error")
        self.info_label.setText("")

    def _update_button_states(self):
        has_input = any(self.entries[k][0].text().strip() for k in ["jlcpcb", "mfr", "link"])
        # Enable search if we have input and haven't found a result yet
        self.search_btn.setEnabled(has_input and self.current_lcsc is None)
        # Enable Add if we have a resolved LCSC number
        can_add = bool(self.current_lcsc)
        self.add_btn.setEnabled(can_add)
        self.add_edit_btn.setEnabled(can_add)

    # ... (other methods unchanged)

    def _on_add(self, edit: bool = False):
        if not self.current_lcsc:
            return
            
        self._edit_requested = edit
        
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

        user_value = self.value_entry.text().strip()
        self._run_add_worker(user_value)

    def _run_add_worker(self, user_value: str, patch_confirmed: Optional[bool] = None):
        self._set_controls_enabled(False)
        self._set_status("Adding component...", "info")
        self._show_progress(True)
        ref_srcs = self._get_reference_sources()
        user_ref = self.ref_entry.text().strip() or "U"
        
        self.worker = AddPartWorker(
            lcsc_number=self.current_lcsc,
            value_override=user_value,
            patch_confirmed=patch_confirmed,
            ref_sources=ref_srcs,
            reference=user_ref,
            jlc_status=self.part_info.get("basic") if self.part_info else None
        )
        self.worker.finished.connect(self._on_add_complete)
        self.worker.start()

    # ...

    def _on_add_complete(self, success: bool, result_msg: str):
        self._show_progress(False)
        
        if not success and result_msg == "CONFIRM_PATCH":
            self._handle_patch_confirmation()
            return
            
        if success:
            self._set_status(f"Successfully added: {result_msg}", "success")
            
            # Emit signal for Main Window to handle
            self.component_added.emit(result_msg, self._edit_requested)
            
            self._clear_all_fields()
        else:
            self._set_status(f"Failed to add part: {result_msg}", "error")
        self._set_controls_enabled(True)
        self._update_button_states()

    def _handle_patch_confirmation(self):
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("Footprint Patching Required")
        msg_box.setText("The downloaded footprint has unnumbered pads (empty pad numbers).")
        msg_box.setInformativeText(
            "<b>Auto-Match</b>: Automatically numbers pads spatially (left-to-right, top-to-bottom). Recommended for 2-pin parts.<br>"
            "<b>Add As-Is</b>: Keeps pads unnumbered. Ratsnest lines might not show in PCB Editor.<br>"
            "<b>Cancel</b>: Abort adding this part."
        )
        msg_box.setIcon(QMessageBox.Warning)
        
        btn_auto = msg_box.addButton("Auto-Match", QMessageBox.YesRole)
        btn_asis = msg_box.addButton("Add As-Is", QMessageBox.NoRole)
        btn_cancel = msg_box.addButton("Cancel", QMessageBox.RejectRole)
        
        msg_box.exec_()
        
        clicked_button = msg_box.clickedButton()
        user_value = self.value_entry.text().strip()
        
        if clicked_button == btn_auto:
            self._run_add_worker(user_value, patch_confirmed=True)
        elif clicked_button == btn_asis:
            self._run_add_worker(user_value, patch_confirmed=False)
        else:
            self._set_status("Add cancelled by user.", "info")
            self._set_controls_enabled(True)
            self._update_button_states()

    def _show_ref_dialog(self):
        dialog = ReferenceSelectionDialog(self._ref_sources, self)
        if dialog.exec_():
            self._ref_sources = dialog.get_references()
            self._update_ref_status()

    def _update_ref_status(self):
        active = []
        
        # Helper for link formatting
        def _fmt_link(p):
            # style='color: white' to override default blue link color
            # standard <a> tag is usually underlined, but we enforce it if needed.
            return f"<a href='https://jlcpcb.com/partdetail/{p}' style='color: white;'>{p}</a>"

        if self._ref_sources["symbol"]: 
            part = self._ref_sources["symbol"]
            active.append(f"Symbol [{_fmt_link(part)}]")
        if self._ref_sources["footprint"]: 
            part = self._ref_sources["footprint"]
            active.append(f"Footprint [{_fmt_link(part)}]")
        if self._ref_sources["model"]: 
            part = self._ref_sources["model"]
            active.append(f"3D Model [{_fmt_link(part)}]")
        
        if active:
            # "Active References:" in Red, Rest in White
            content = ", ".join(active)
            html = f"<span style='color: #d9534f; font-weight: bold;'>Active References:</span> <span style='color: white;'>{content}</span>"
            
            self.lbl_ref_status.setText(html)
            self.lbl_ref_status.setTextFormat(Qt.RichText)
            self.lbl_ref_status.setOpenExternalLinks(True)
            # Clear previous stylesheet to let HTML styling take precedence without inheritance issues
            self.lbl_ref_status.setStyleSheet("") 
        else:
            self.lbl_ref_status.setText("Using Target (Default)")
            self.lbl_ref_status.setStyleSheet("color: #808080; font-style: italic;")

    def _get_reference_sources(self) -> dict:
        if self.ref_group.isChecked():
            return self._ref_sources
        return {"symbol": None, "footprint": None, "model": None}

    def _show_unit_dialog(self):
        """Show dialog to append unit to value."""
        dialog = UnitKeypadDialog(self)
        dialog.unit_selected.connect(lambda unit: self.value_entry.setText(self.value_entry.text() + unit))
        dialog.exec_()

    def _update_button_states(self):
        """Enable/disable buttons based on input state."""
        has_lcsc = bool(self.current_lcsc)
        self.add_btn.setEnabled(has_lcsc)
        self.add_edit_btn.setEnabled(has_lcsc)
        
    def _set_controls_enabled(self, enabled: bool):
        self.jlcpcb_entry.setEnabled(enabled)
        self.jlcpcb_clear_btn.setEnabled(enabled)
        self.search_btn.setEnabled(enabled)
        
        if not enabled:
            self.value_entry.setEnabled(False)
            self.value_clear_btn.setEnabled(False)
            self.add_unit_btn.setEnabled(False)
            self.mfr_entry.setEnabled(False)
            self.mfr_clear_btn.setEnabled(False)
            self.link_entry.setEnabled(False)
            self.ref_group.setEnabled(False)
        else:
            # If done, enabling depends on if we have a part
            has_part = bool(self.current_lcsc)
            self.value_entry.setEnabled(has_part)
            self.value_clear_btn.setEnabled(has_part)
            self.add_unit_btn.setEnabled(has_part)
            self.mfr_entry.setEnabled(has_part)
            self.mfr_clear_btn.setEnabled(has_part)
            self.link_entry.setEnabled(has_part)
            self.ref_group.setEnabled(has_part)


    def _show_manual_import_dialog(self):
        from ..dialogs import ManualImportDialog
        from ...library_ops import import_manual_part
        from pathlib import Path
        
        dlg = ManualImportDialog(self)
        if dlg.exec_():
            data = dlg.get_data()
            
            # Show progress
            self._set_controls_enabled(False)
            self._set_status("Importing manual part...", "info")
            self._show_progress(True)
            self.progress.setRange(0, 0) # Indeterminate
            
            # Run in main thread for simplicity (or can use worker if needed)
            # Since copy ops are fast, main thread is likely OK for now.
            # But let's process events to show UI update
            from PyQt5.QtWidgets import QApplication
            QApplication.processEvents()
            
            try:
                sym_path = Path(data["symbol"])
                fp_path = Path(data["footprint"])
                model_path = Path(data["model"]) if data["model"] else None
                
                # Generate ID (MPN safe)
                part_id = data["metadata"]["MPN"]
                # Sanitize ID
                import re
                part_id = re.sub(r"[^\w\-]", "_", part_id)
                
                success = import_manual_part(
                    sym_path, fp_path, model_path, part_id, data["metadata"]
                )
                
                if success:
                    self._set_status(f"Successfully manually imported: {part_id}", "success")
                    self.component_added.emit(part_id, False)
                else:
                    self._set_status(f"Failed to import {part_id}", "error")
                    
            except Exception as e:
                self._set_status(f"Error during import: {e}", "error")
                
            self._show_progress(False)
            self._set_controls_enabled(True)

    def _show_manual_import_dialog(self):
        from ..dialogs import ManualImportDialog
        from ...library_ops import import_manual_part
        from pathlib import Path
        
        dlg = ManualImportDialog(self)
        if dlg.exec_():
            data = dlg.get_data()
            
            # Show progress
            self._set_controls_enabled(False)
            self._set_status("Importing manual part...", "info")
            self._show_progress(True)
            self.progress.setRange(0, 0) # Indeterminate
            
            # Run in main thread for simplicity (or can use worker if needed)
            # Since copy ops are fast, main thread is likely OK for now.
            # But let's process events to show UI update
            from PyQt5.QtWidgets import QApplication
            QApplication.processEvents()
            
            try:
                sym_path = Path(data["symbol"])
                fp_path = Path(data["footprint"])
                model_path = Path(data["model"]) if data["model"] else None
                
                # Generate ID (MPN safe)
                part_id = data["metadata"]["MPN"]
                # Sanitize ID
                import re
                part_id = re.sub(r"[^\w\-]", "_", part_id)
                
                success = import_manual_part(
                    sym_path, fp_path, model_path, part_id, data["metadata"]
                )
                
                if success:
                    self._set_status(f"Successfully manually imported: {part_id}", "success")
                    self.component_added.emit(part_id, False)
                else:
                    self._set_status(f"Failed to import {part_id}", "error")
                    
            except Exception as e:
                self._set_status(f"Error during import: {e}", "error")
                
            self._show_progress(False)
            self._set_controls_enabled(True)
