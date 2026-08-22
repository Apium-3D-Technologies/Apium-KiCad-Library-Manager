

from pathlib import Path
from typing import Optional
# from collections import Counter # Now handled in helpers

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QScrollArea, QMessageBox, QFormLayout, QGroupBox,
    QDoubleSpinBox, QTextEdit, QComboBox, QCheckBox, QSizePolicy,
    QDialog, QInputDialog
)

from ...config import SYMBOLS_PATH
from ...library_ops import (
    parse_symbols_from_library, 
    update_symbol_properties,
    get_3d_model_transform,
    update_3d_model_transform,
    update_symbol_and_footprint_pins,
)
from ...lcsc_api import fetch_part_info, fetch_jlcpcb_status
from ..mapping_dialog import PadMappingDialog
from ..dialogs import GeometryReferenceDialog
from ..workers import UpdateGeometryWorker
from ...utils import extract_lcsc_number

class ClickableLabel(QLabel):
    from PyQt5.QtCore import pyqtSignal
    clicked = pyqtSignal()
    
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        
    def mousePressEvent(self, event):
        self.clicked.emit()



class EditTab(QWidget):
    """
    Tab for editing existing component properties and 3D model transforms.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._create_layout()
        self._setup_connections()
        self.unit_mode = "mm" # "mm" or "inch"
        self._clear_form()

    def _create_layout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        
        title_font = QFont("Century Gothic", 12)
        title_font.setBold(True)
        title_label = QLabel("Edit Component Properties")
        title_label.setFont(title_font)
        layout.addWidget(title_label)

        # Search Area
        self.search_field = QLineEdit()
        self.search_field.setPlaceholderText("Search component to edit...")
        self.search_btn = QPushButton("Search")
        self.search_btn.setEnabled(False)
        self.auto_search_switch = QCheckBox("Auto Search")
        self.auto_search_switch.setChecked(True)
        
        self.search_clear_btn = QPushButton("x")
        self.search_clear_btn.setFixedWidth(30)
        
        self.search_unit_btn = QPushButton("Add Unit")
        self.search_unit_btn.setToolTip("Open helper keypad to add search terms")
        self.search_unit_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.search_unit_btn.setFixedWidth(85) # Increased from 70 for better visibility

        search_layout = QHBoxLayout()
        search_layout.addWidget(self.search_field)
        search_layout.addWidget(self.search_unit_btn)
        search_layout.addWidget(self.search_clear_btn) # Add clear button
        search_layout.addWidget(self.search_btn)
        search_layout.addWidget(self.auto_search_switch)
        layout.addLayout(search_layout)

        # Content Area (List + Form)
        content_layout = QHBoxLayout()
        
        # Component List
        self.list_widget = QListWidget()
        content_layout.addWidget(self.list_widget, stretch=2)
        
        # Editor Form
        self.editor_container = QWidget()
        self.form_layout = QFormLayout(self.editor_container)
        self.form_layout.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        
        # Helper to create row widget
        def create_row_widget(edit_widget, btn_widget):
            container = QWidget()
            layout = QHBoxLayout(container)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(5)
            layout.addWidget(edit_widget)
            layout.addWidget(btn_widget)
            return container

        # Basic Fields - MPN
        self.edit_mpn = QLineEdit()
        self.edit_mpn.setToolTip("Manufacturer Part Number")
        
        self.fetch_mpn_btn = QPushButton("Fetch")
        self.fetch_mpn_btn.setToolTip("Fetch MPN from LCSC API")
        self.fetch_mpn_btn.setFixedWidth(120)
        self.fetch_mpn_btn.setEnabled(False)
        
        mpn_widget = create_row_widget(self.edit_mpn, self.fetch_mpn_btn)
        
        # Value Field
        self.edit_value = QLineEdit()
        self.edit_value.setToolTip("Electrical value (e.g. 10k, 100nF) or component name")

        self.add_unit_btn = QPushButton("Add Unit")
        self.add_unit_btn.setToolTip("Open helper keypad to append standard units/prefixes")
        self.add_unit_btn.setFixedWidth(120)
        self.add_unit_btn.setEnabled(False)
        
        value_widget = create_row_widget(self.edit_value, self.add_unit_btn)
        
        self.edit_footprint = QLineEdit()
        self.edit_footprint.setToolTip("Link to the PCB footprint file. Format: 'Library:FootprintName'")
        
        self.remap_btn = QPushButton("Remap Pads")
        self.remap_btn.setToolTip("Visually map Symbol Pins to Footprint Pads")
        self.remap_btn.setFixedWidth(120)
        self.remap_btn.setEnabled(False)
        
        fp_widget = create_row_widget(self.edit_footprint, self.remap_btn)

        self.edit_package = QLineEdit()
        self.edit_package.setToolTip("Physical package case code (e.g. 0603, SOIC-8)")
        
        self.fetch_pkg_btn = QPushButton("Fetch")
        self.fetch_pkg_btn.setToolTip("Fetch Package from LCSC API")
        self.fetch_pkg_btn.setFixedWidth(120)
        self.fetch_pkg_btn.setEnabled(False)
        
        pkg_widget = create_row_widget(self.edit_package, self.fetch_pkg_btn)

        self.edit_datasheet = QLineEdit()
        self.edit_datasheet.setToolTip("URL or file path to the manufacturer datasheet")
        
        self.fetch_ds_btn = QPushButton("Fetch")
        self.fetch_ds_btn.setToolTip("Fetch Datasheet URL from LCSC API")
        self.fetch_ds_btn.setFixedWidth(120)
        self.fetch_ds_btn.setEnabled(False)

        ds_widget = create_row_widget(self.edit_datasheet, self.fetch_ds_btn)

        self.edit_odoo = QLineEdit()
        self.edit_odoo.setPlaceholderText("")
        self.edit_odoo.setToolTip("Internal identifier for Odoo ERP integration (optional)")
        
        # Manufacturer + Fetch
        self.edit_mfr = QLineEdit()
        self.edit_mfr.setToolTip("Name of the component manufacturer")

        self.fetch_mfr_btn = QPushButton("Fetch")
        self.fetch_mfr_btn.setToolTip("Fetch Manufacturer, Description & Package from LCSC API")
        self.fetch_mfr_btn.setFixedWidth(120)
        self.fetch_mfr_btn.setEnabled(False)
        
        mfr_widget = create_row_widget(self.edit_mfr, self.fetch_mfr_btn)
        
        self.edit_ref = QLineEdit()
        self.edit_ref.setToolTip("KiCad Reference Designator prefix (e.g. R, C, U)")
        
        # JLC Availability
        self.edit_jlc = QComboBox()
        self.edit_jlc.addItems(["Unknown", "Basic", "Extended"])
        self.edit_jlc.setToolTip("JLCPCB Part Library Status")
        self.edit_jlc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed) # Make it expand
        
        self.fetch_jlc_btn = QPushButton("Fetch")
        self.fetch_jlc_btn.setToolTip("Fetch Availability Status from JLCPCB")
        self.fetch_jlc_btn.setFixedWidth(120)
        self.fetch_jlc_btn.setEnabled(False)
        
        jlc_widget = create_row_widget(self.edit_jlc, self.fetch_jlc_btn)

        # Layout Order
        self.form_layout.addRow("MPN / Part-Nr:", mpn_widget)
        self.form_layout.addRow("JLC-Avbl.:", jlc_widget)
        self.form_layout.addRow("Reference:", self.edit_ref)
        
        # Clickable Value Label
        self.lbl_value = ClickableLabel("Value:")
        self.lbl_value.setStyleSheet("font-weight: bold; color: blue; text-decoration: underline;")
        self.lbl_value.setToolTip("Click to edit generated Search terms")
        self.lbl_value.clicked.connect(self._show_search_editor)
        self.form_layout.addRow(self.lbl_value, value_widget) 
        
        self.form_layout.addRow("Footprint:", fp_widget)
        self.form_layout.addRow("Package:", pkg_widget)
        self.form_layout.addRow("Datasheet:", ds_widget)
        self.form_layout.addRow("Odoo ID:", self.edit_odoo)
        self.form_layout.addRow("Manufacturer:", mfr_widget)
        

        
        # Geometry Reference Row
        geo_layout = QHBoxLayout()
        self.btn_ref_sym = QPushButton("Change Symbol")
        self.btn_ref_fp = QPushButton("Change Footprint")
        self.btn_ref_3d = QPushButton("Change 3D Model")
        
        self.btn_ref_sym.setToolTip("Update Symbol geometry from another LCSC part")
        self.btn_ref_fp.setToolTip("Update Footprint geometry from another LCSC part")
        self.btn_ref_3d.setToolTip("Update 3D Model geometry from another LCSC part")
        
        # Make buttons equal size and fill row
        self.btn_jlc_rot = QPushButton("JLC Rotation")
        self.btn_jlc_rot.setToolTip("Set FT Rotation Offset for JLCPCB export (Fabrication Toolkit)")
        self.btn_jlc_rot.setEnabled(False)
        
        for btn in [self.btn_ref_sym, self.btn_ref_fp, self.btn_ref_3d, self.btn_jlc_rot]:
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        
        self.btn_ref_sym.setEnabled(False)
        self.btn_ref_fp.setEnabled(False)
        self.btn_ref_3d.setEnabled(False)
        
        geo_layout.addWidget(self.btn_ref_sym)
        geo_layout.addWidget(self.btn_ref_fp)
        geo_layout.addWidget(self.btn_ref_3d)
        geo_layout.addWidget(self.btn_jlc_rot)
        
        self._jlc_rotation_value = 0
        
        self.form_layout.addRow("Geometry Ref:", geo_layout)
        
        # Make all Form Labels BOLD
        for i in range(self.form_layout.rowCount()):
             item = self.form_layout.itemAt(i, QFormLayout.LabelRole)
             if item and item.widget():
                 item.widget().setStyleSheet("font-weight: bold;")

        # Description (Moved here per request)
        self.edit_desc = QTextEdit()
        self.edit_desc.setPlaceholderText("")
        self.edit_desc.setFixedHeight(80) 
        self.edit_desc.setToolTip("Functional description of the component")
        desc_label = QLabel("Description:")
        desc_label.setStyleSheet("font-weight: bold;")
        self.form_layout.addRow(desc_label, self.edit_desc)

        # 3D Transform Group
        self.transform_group = QGroupBox("3D Model Transform")
        t_layout = QFormLayout(self.transform_group)
        
        # Unit Conversion Tools (Moved to top per request)
        conv_layout = QHBoxLayout()
        self.btn_use_mm = QPushButton("Use mm")
        self.btn_use_inch = QPushButton("Use Inch")
        self.btn_use_mm.setToolTip("Switch display and editing to Millimeters")
        self.btn_use_inch.setToolTip("Switch display and editing to Inches")
        self.btn_use_mm.setEnabled(False) # Default active
        self.btn_use_inch.setEnabled(True)
        conv_layout.addWidget(self.btn_use_mm)
        conv_layout.addWidget(self.btn_use_inch)
        tools_label = QLabel("Unit Mode:")
        tools_label.setStyleSheet("font-weight: bold;")
        t_layout.addRow(tools_label, conv_layout)

        def make_xyz_spins(suffix=""):
            spins = []
            container_layout = QHBoxLayout()
            container_layout.setContentsMargins(0, 0, 0, 0)
            
            for i, label in enumerate(["X", "Y", "Z"]):
                # Group for Label + Spin
                group_layout = QHBoxLayout()
                group_layout.setSpacing(5) # Small gap between X and Input
                group_layout.setContentsMargins(0, 0, 0, 0)
                
                l = QLabel(label)
                l.setStyleSheet("font-weight: bold;")
                # Fix layout: minimal width for label
                l.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
                
                s = QDoubleSpinBox()
                s.setRange(-1000.0, 1000.0)
                s.setSingleStep(0.1)
                s.setDecimals(4)
                s.setSuffix(suffix)
                
                group_layout.addWidget(l)
                group_layout.addWidget(s)
                
                container_layout.addLayout(group_layout)
                spins.append(s)
                
                if i < 2: # Add flexible spacer between groups
                   # container_layout.addSpacing(20) 
                   pass
                   
            return container_layout, spins
            
        off_layout, self.off_spins = make_xyz_spins(" mm")
        rot_layout, self.rot_spins = make_xyz_spins(" °")
        
        l_off = QLabel("Offset (mm):")
        l_off.setStyleSheet("font-weight: bold;")
        l_rot = QLabel("Rotation (deg):")
        l_rot.setStyleSheet("font-weight: bold;")
        
        t_layout.addRow(l_off, off_layout)
        t_layout.addRow(l_rot, rot_layout)
        
        self.form_layout.addRow(self.transform_group)
        
        editor_scroll = QScrollArea()
        editor_scroll.setWidgetResizable(True)
        editor_scroll.setWidget(self.editor_container)
        content_layout.addWidget(editor_scroll, stretch=3)
        layout.addLayout(content_layout)
        
        # Status & Action Buttons
        self.status_label = QLabel("")
        layout.addWidget(self.status_label)
        self.save_btn = QPushButton("Save Changes")
        self.save_btn.setEnabled(False)
        layout.addWidget(self.save_btn)

    def auto_load_part(self, query: str):
        """Automatically search for and select a part."""
        self.search_field.setText(query)
        self.search_components()
        
        # Try to find exact match
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            sym = item.data(Qt.UserRole)
            if sym.get("mpn") == query or sym.get("lcsc") == query or sym.get("name") == query:
                self.list_widget.setCurrentItem(item)
                return
        
        # If no exact match, select first if exists
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _setup_connections(self):
        self._setup_search_connections()
        self.search_btn.clicked.connect(self.search_components)
        self.auto_search_switch.toggled.connect(self._on_auto_search_toggle)
        self.list_widget.currentItemChanged.connect(self._on_select_component)
        self.fetch_mfr_btn.clicked.connect(lambda: self._fetch_part_data("manufacturer"))
        self.fetch_jlc_btn.clicked.connect(self._fetch_jlc_status)
        self.fetch_mpn_btn.clicked.connect(lambda: self._fetch_part_data("mpn"))
        self.fetch_pkg_btn.clicked.connect(lambda: self._fetch_part_data("package"))
        self.fetch_ds_btn.clicked.connect(lambda: self._fetch_part_data("datasheet"))
        self.save_btn.clicked.connect(self._save_changes)
        
        self.btn_use_mm.clicked.connect(lambda: self._set_unit_mode("mm"))
        self.btn_use_inch.clicked.connect(lambda: self._set_unit_mode("inch"))

        self.add_unit_btn.clicked.connect(self._show_unit_dialog)
        self.remap_btn.clicked.connect(self._show_remapping_dialog)
        self.search_clear_btn.clicked.connect(self.search_field.clear)
        self.search_unit_btn.clicked.connect(self._show_search_unit_dialog)
        
        self.btn_ref_sym.clicked.connect(lambda: self._on_update_geometry("symbol"))
        self.btn_ref_fp.clicked.connect(lambda: self._on_update_geometry("footprint"))
        self.btn_ref_3d.clicked.connect(lambda: self._on_update_geometry("model"))
        self.btn_jlc_rot.clicked.connect(self._on_set_jlc_rotation)

    def _on_set_jlc_rotation(self):
        """Open dialog to set FT Rotation Offset value."""
        val, ok = QInputDialog.getDouble(
            self, "JLC Rotation",
            "FT Rotation Offset (degrees):",
            self._jlc_rotation_value,
            -360.0, 360.0, 1
        )
        if ok:
            self._jlc_rotation_value = val

    def _on_update_geometry(self, update_type: str):
        item = self.list_widget.currentItem()
        if not item: return
        
        sym_data = item.data(Qt.UserRole)
        target_name = sym_data["name"]
        
        # Determine target LCSC
        target_lcsc = sym_data.get("lcsc", "")
        if not target_lcsc:
            target_lcsc = sym_data.get("properties", {}).get("LCSC", "")
            
        # Select either a remote reference part or a local geometry file.
        dialog = GeometryReferenceDialog(update_type, self)
        if dialog.exec_() != QDialog.Accepted:
            return

        local_file = dialog.get_local_file()
        ref_lcsc = dialog.get_lcsc()
        if not local_file and not ref_lcsc:
            return
        if not local_file and not target_lcsc:
            QMessageBox.warning(self, "Error", "Target part has no LCSC number defined.")
            return

        # Prepare properties to preserve
        props = sym_data.get("properties", {})
        
        # Pull from form to be most accurate
        current_props = {
            "LCSC": target_lcsc, # Enforce target LCSC
            "MPN": self.edit_mpn.text().strip(),
            "JLC-Avbl": self.edit_jlc.currentText(),
            "Reference": self.edit_ref.text().strip(),
            "Value": self.edit_value.text().strip(),
            "Footprint": self.edit_footprint.text().strip(),
            "Package": self.edit_package.text().strip(),
            "Datasheet": self.edit_datasheet.text().strip(),
            "Description": self.edit_desc.toPlainText().strip(),
            "Odoo-ID": self.edit_odoo.text().strip(),
            "Manufacturer": self.edit_mfr.text().strip()
        }

        source_label = local_file if local_file else ref_lcsc
        self.status_label.setText(f"Updating {update_type} from {source_label}...")
        self.editor_container.setEnabled(False)
        
        self.worker = UpdateGeometryWorker(
            target_name,
            target_lcsc,
            ref_lcsc,
            update_type,
            current_props,
            local_file,
        )
        self.worker.finished.connect(lambda s, m: self._on_geometry_update_finished(s, m, item))
        self.worker.start()

    def _on_geometry_update_finished(self, success, message, item):
        self.editor_container.setEnabled(True)
        if success:
            self.status_label.setText(f"Success: {message}")
            QMessageBox.information(self, "Success", message)
            
            # Refresh item
            # We need to re-parse or minimally re-select
            # Re-selecting might trigger reload from stale list data?
            # It's better to reload the list or at least this item.
            # search_components() is heavy but safe.
            self.search_components() # Refresh to reload symbol from disk
            
            # Try to re-select 
            # (search_components clears list, so item ref might be invalid or row changed)
            self.auto_load_part(self.edit_mpn.text().strip()) # Try to find by MPN
            
        else:
            self.status_label.setText(f"Error: {message}")
            QMessageBox.critical(self, "Update Failed", message)

    def _setup_search_connections(self):
        try:
            self.search_field.textChanged.disconnect()
        except Exception:
            pass
            
        if self.auto_search_switch.isChecked():
            self.search_field.textChanged.connect(self.search_components)
            # Enable search button anyway to allow manual refresh
            self.search_btn.setEnabled(bool(self.search_field.text().strip()))
        else:
            self.search_field.textChanged.connect(self._on_input_change)
            self.search_btn.setEnabled(bool(self.search_field.text().strip()))

    def _on_input_change(self):
        text = self.search_field.text().strip()
        self.search_btn.setEnabled(bool(text))

    def _on_auto_search_toggle(self):
        self._setup_search_connections()
        if self.auto_search_switch.isChecked() and self.search_field.text().strip():
             self.search_components()
        
    def _show_unit_dialog(self):
        from ..dialogs import UnitKeypadDialog
        dlg = UnitKeypadDialog(self)
        dlg.unit_selected.connect(self._on_unit_selected)
        dlg.exec_()

    def _on_unit_selected(self, unit):
        current_text = self.edit_value.text().strip()
        self.edit_value.setText(current_text + unit)

    def _show_search_unit_dialog(self):
        from ..dialogs import UnitKeypadDialog
        dlg = UnitKeypadDialog(self)
        dlg.unit_selected.connect(self._on_search_unit_selected)
        dlg.exec_()
        
    def _on_search_unit_selected(self, unit):
        current = self.search_field.text()
        self.search_field.setText(current + unit)

    def search_components(self):
        """Execute search for components to edit."""
        query = self.search_field.text().strip().lower()
        # Enable button if there is text
        self.search_btn.setEnabled(bool(query))
        
        self.list_widget.clear()
        self._clear_form()
        self.save_btn.setEnabled(False)
        self.status_label.setText("")

        symbols = parse_symbols_from_library(SYMBOLS_PATH)
        # Filter out derived symbols (like _0_1)
        main_symbols = [sym for sym in symbols if not sym["name"].endswith("_0_1")]
        
        from ..result_widget import SearchResultWidget
        from ..search_helpers import filter_symbols, get_duplicate_status

        # 1. Filter Symbols
        results = filter_symbols(main_symbols, query)

        if not results:
            self.status_label.setText("No components found.")
            return
        
        # 2. Calculate Duplicates
        dup_map = get_duplicate_status(results)
        
        # 3. Calculate total duplicates for status
        total_dups = sum(1 for is_dup in dup_map.values() if is_dup)

        for sym in results:
            mpn = sym.get("mpn") or sym.get("name")
            lcsc = sym.get("lcsc", "")
            if not lcsc:
                 lcsc = sym.get("properties", {}).get("LCSC", "?")
            
            is_duplicate = dup_map.get(sym["name"], False)
            jlc_status = sym.get("properties", {}).get("JLC-Avbl", "Unknown")
            
            # format: ! [Status] MPN - [LCSC] - Open JLC Parts
            item = QListWidgetItem()
            widget = SearchResultWidget(mpn, lcsc, item, self.list_widget, is_duplicate=is_duplicate, jlc_status=jlc_status)
            item.setSizeHint(widget.sizeHint())
            
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, widget)
            item.setData(Qt.UserRole, sym)
            
        if total_dups > 0:
            self.status_label.setText(f"{len(results)} component(s) found - {total_dups} duplicate(s).")
        else:
            self.status_label.setText(f"{len(results)} component(s) found.")

    def _clear_form(self):
        self.edit_mpn.clear()
        self.edit_ref.clear() # Clear Reference
        self.edit_value.clear()
        self.edit_footprint.clear()
        self.edit_package.clear()
        self.edit_datasheet.clear()
        self.edit_desc.clear()
        self.edit_odoo.clear()
        self.edit_mfr.clear()
        self._jlc_rotation_value = 0
        self.btn_jlc_rot.setEnabled(False)
        
        if hasattr(self, "current_search_value"):
            self.current_search_value = None
        
        self.add_unit_btn.setEnabled(False)
        self.fetch_mfr_btn.setEnabled(False)
        self.remap_btn.setEnabled(False)
        self.btn_use_mm.setEnabled(False)
        self.btn_use_inch.setEnabled(False)
        
        self.btn_ref_sym.setEnabled(False)
        self.btn_ref_fp.setEnabled(False)
        self.btn_ref_3d.setEnabled(False)
        
        self.edit_jlc.setEnabled(False) # Disable JLC Dropdown
        self.fetch_mpn_btn.setEnabled(False)
        self.fetch_pkg_btn.setEnabled(False)
        self.fetch_ds_btn.setEnabled(False)
        
        for s in self.off_spins:
            s.setValue(0)
            s.setEnabled(False)
        for s in self.rot_spins:
            s.setValue(0)
            s.setEnabled(False)

    def _on_select_component(self, current, previous):
        self._clear_form()
        self.save_btn.setEnabled(False)
        if not current:
            return
        sym = current.data(Qt.UserRole)
        props = sym.get("properties", {})
        
        self.edit_mpn.setText(sym.get("mpn", "")) 
        
        # Load JLC Status
        jlc_status = props.get("JLC-Avbl", "Unknown")
        idx = self.edit_jlc.findText(jlc_status, Qt.MatchFixedString)
        if idx >= 0:
            self.edit_jlc.setCurrentIndex(idx)
        else:
             self.edit_jlc.setCurrentIndex(0) # Unknown
             
        self.edit_ref.setText(props.get("Reference", "")) # Load Reference
        self.edit_value.setText(props.get("Value", ""))
        self.edit_footprint.setText(props.get("Footprint", ""))
        self.edit_package.setText(props.get("Package", ""))
        self.edit_datasheet.setText(props.get("Datasheet", ""))
        self.edit_desc.setText(props.get("Description", ""))
        self.edit_odoo.setText(props.get("Odoo-ID", ""))
        self.edit_mfr.setText(props.get("Manufacturer", ""))

        # Load FT Rotation Offset
        ft_rot = props.get("FT Rotation Offset", "0")
        try:
            self._jlc_rotation_value = float(ft_rot)
        except (ValueError, TypeError):
            self._jlc_rotation_value = 0
        self.btn_jlc_rot.setEnabled(True)

        footprint = props.get("Footprint", "")
        if footprint:
            transform = get_3d_model_transform(footprint)
            
            # Detect Native Unit and Set Mode
            native_unit = transform.get("native_unit", "mm")
            # Set mode WITHOUT converting initial values (we load them RAW from transform which defaults to MM unless we change it)
            # Actually get_3d_model_transform returns MM always now.
            # So if native is inch, we should SET mode to inch, which will CONVERT MM -> INCH for display.
            # BUT we must set the MM values into spins FIRST, then call set_mode to convert?
            # OR we set mode first (which updates labels), then set values (and convert ourselves if needed)?
            # Best way: Set values in MM (since transform returns MM), then use set_units("inch") to convert them if file is native inch.
            # But set_units("inch") converts CURRENT spin values. So:
            
            # 1. Ensure we are in MM mode so setValue handles them as MM? No, spinboxes are dumb.
            #    We should set mode to "mm" (reset state), convert, populate, then switch if needed.
            
            self._set_unit_mode("mm", convert_values=False) # Reset to known state (MM suffixes)
            
            self.off_spins[0].setValue(transform.get("x", 0))
            self.off_spins[1].setValue(transform.get("y", 0))
            self.off_spins[2].setValue(transform.get("z", 0))
        
            self.rot_spins[0].setValue(transform.get("rot_x", 0))
            
            self.rot_spins[0].setValue(transform.get("rot_x", 0))
            self.rot_spins[1].setValue(transform.get("rot_y", 0))
            self.rot_spins[2].setValue(transform.get("rot_z", 0))
            
            self.rot_spins[0].setValue(transform.get("rot_x", 0))
            self.rot_spins[1].setValue(transform.get("rot_y", 0))
            self.rot_spins[2].setValue(transform.get("rot_z", 0))
            
        self.save_btn.setEnabled(True)
        self.add_unit_btn.setEnabled(True)
        self.fetch_mfr_btn.setEnabled(True)
        self.fetch_jlc_btn.setEnabled(True)
        self.fetch_mpn_btn.setEnabled(True)
        self.fetch_pkg_btn.setEnabled(True)
        self.fetch_ds_btn.setEnabled(True)
        self.remap_btn.setEnabled(True)
        self.btn_use_mm.setEnabled(self.unit_mode == "inch")
        self.btn_use_inch.setEnabled(self.unit_mode == "mm")
        
        self.edit_jlc.setEnabled(True) # Enable JLC
        for s in self.off_spins: s.setEnabled(True)
        for s in self.rot_spins: s.setEnabled(True)
        
        self.btn_ref_sym.setEnabled(True)
        self.btn_ref_fp.setEnabled(True)
        self.btn_ref_3d.setEnabled(True)

    def _fetch_part_data(self, target_field: str):
        """Generic method to fetch specific part data from LCSC API."""
        item = self.list_widget.currentItem()
        if not item: return
        sym = item.data(Qt.UserRole)
        lcsc = sym.get("lcsc", "") or sym.get("properties", {}).get("LCSC", "")
            
        if not lcsc:
            self.status_label.setText("No LCSC Number found.")
            return

        self.status_label.setText("Fetching details...")
        from PyQt5.QtWidgets import QApplication
        QApplication.processEvents()
        
        try:
             info = fetch_part_info(lcsc)
             val = info.get(target_field, "")
             
             if not val and target_field == "datasheet":
                 # Try PDF URL fallback
                 val = info.get("pdfUrl", "")

             if target_field == "manufacturer":
                 # Mfr fetch is slightly special as it updates multiple if possible (legacy behavior)
                 mfr = info.get("manufacturer", "")
                 desc = info.get("description", "") or info.get("productIntroEn", "")
                 pkg = info.get("package", "")
                 
                 updated = []
                 if mfr: 
                     self.edit_mfr.setText(mfr)
                     updated.append("Manufacturer")
                 if desc: 
                     self.edit_desc.setText(desc)
                     updated.append("Description")
                 if pkg: 
                     self.edit_package.setText(pkg)
                     updated.append("Package")
                 
                 self.status_label.setText(f"Fetched: {', '.join(updated)}")
                 return

             # Generic single field update
             if val:
                 if target_field == "mpn": self.edit_mpn.setText(val)
                 elif target_field == "package": self.edit_package.setText(val)
                 elif target_field == "datasheet": self.edit_datasheet.setText(val)
                 
                 self.status_label.setText(f"Fetched {target_field}: {val}")
             else:
                 self.status_label.setText(f"No {target_field} found in API.")
                 
        except Exception as e:
              self.status_label.setText(f"Error fetching: {e}")

    def _fetch_jlc_status(self):
        item = self.list_widget.currentItem()
        if not item: return
        sym = item.data(Qt.UserRole)
        
        lcsc = sym.get("lcsc", "")
        if not lcsc:
             lcsc = sym.get("properties", {}).get("LCSC", "")
             
        if not lcsc:
             self.status_label.setText("No LCSC Number found.")
             return
             
        self.status_label.setText(f"Fetching status for {lcsc}...")
        from PyQt5.QtWidgets import QApplication
        QApplication.processEvents()
        
        try:
             status = fetch_jlcpcb_status(lcsc)
             idx = self.edit_jlc.findText(status, Qt.MatchFixedString)
             if idx >= 0:
                 self.edit_jlc.setCurrentIndex(idx)
                 self.status_label.setText(f"Status: {status}")
             else:
                 self.status_label.setText(f"Unknown status returned: {status}")
        except Exception as e:
             self.status_label.setText(f"Error: {e}")

    def _convert_units(self, factor: float):
        """Convert offset values by a given factor."""
        for spin in self.off_spins:
            old_val = spin.value()
            new_val = old_val * factor
            spin.setValue(new_val)
            
    def _set_unit_mode(self, mode, convert_values=True):
        if mode == self.unit_mode and convert_values:
            return
            
        self.unit_mode = mode
        
        # Update Buttons
        self.btn_use_mm.setEnabled(mode == "inch")
        self.btn_use_inch.setEnabled(mode == "mm")
        
        # Update Suffixes and Convert Values
        suffix = " mm" if mode == "mm" else " in"
        factor = 1/25.4 if mode == "inch" else 25.4 # Conversion Factor
        
        for s in self.off_spins:
            s.blockSignals(True) # Prevent triggering change events during internal update
            if convert_values:
                # If going to Inch: MM * (1/25.4). If going to MM: Inch * 25.4
                new_val = s.value() * factor
                s.setValue(new_val)
            s.setSuffix(suffix)
            s.blockSignals(False)

    def _save_changes(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        
        sym_data = item.data(Qt.UserRole)
        sym_name = sym_data["name"]
        
        new_props = {
            "LCSC": sym_data.get("lcsc", "") or sym_data.get("properties", {}).get("LCSC", ""),
            "MPN": self.edit_mpn.text().strip(),
            "Part-Nr.": self.edit_mpn.text().strip(), # Mirrored from MPN
            "JLC-Avbl": self.edit_jlc.currentText(), # New Property
            "Reference": self.edit_ref.text().strip(), # Save Reference
            "Value": self.edit_value.text().strip(),
            "Footprint": self.edit_footprint.text().strip(),
            "Package": self.edit_package.text().strip(), # NEW
            "Datasheet": self.edit_datasheet.text().strip(),
            "Manufacturer": self.edit_mfr.text().strip(),
            "Description": self.edit_desc.toPlainText().strip(), # Changed to toPlainText
            "Odoo-ID": self.edit_odoo.text().strip(),
            "FT Rotation Offset": str(int(self._jlc_rotation_value))
        }
        
        # Include Search Property
        if hasattr(self, "current_search_value") and self.current_search_value:
             new_props["Search"] = self.current_search_value
        
        # 1. Update Symbol
        ok = update_symbol_properties(SYMBOLS_PATH, sym_name, new_props)
        if not ok:
            QMessageBox.critical(self, "Error", "Failed to update symbol properties.")
            return

        # 2. Update 3D Transform
        footprint = new_props["Footprint"]
        if footprint:
            # Ensure we send MM to backend.
            # If in Inch mode, convert inputs back to MM.
            scale = 25.4 if self.unit_mode == "inch" else 1.0
            
            transform = {
                "x": self.off_spins[0].value() * scale,
                "y": self.off_spins[1].value() * scale,
                "z": self.off_spins[2].value() * scale,
                "rot_x": self.rot_spins[0].value(),
                "rot_y": self.rot_spins[1].value(),
                "rot_z": self.rot_spins[2].value(),
            }
            ok_fp = update_3d_model_transform(footprint, transform)
            if not ok_fp:
                self.status_label.setText("Symbol updated, but failed to update 3D transform (footprint not found?)")
            else:
                self.status_label.setText("Saved successfully.")
        else:
             self.status_label.setText("Saved symbol properties.")
             
        # Update List Item Data to reflect changes immediately
        # Update UserRole data so subsequent saves/edits are correct without reload
        sym_data.update({"properties": new_props})
        sym_data["mpn"] = new_props["MPN"]
        sym_data["lcsc"] = new_props["LCSC"] # Update LCSC if changed
        item.setData(Qt.UserRole, sym_data)
        
        # Re-create widget to reflect changes (Status Dot, MPN, etc)
        mpn = new_props["MPN"]
        lcsc = new_props["LCSC"]
        jlc_status = new_props["JLC-Avbl"]
        
        # Note: We preserve the existing duplicate status as we don't do a full re-scan here.
        # This is a safe assumption for property edits.
        # We need to fetch is_duplicate from previous widget or recalculate?
        # Recalculating requires scanning all list items. 
        # Shortcut: assume duplicate status didn't change unless we renamed it to something existing.
        # Let's peek at the current widget
        current_widget = self.list_widget.itemWidget(item)
        is_duplicate = False
        if current_widget and hasattr(current_widget, "is_duplicate"):
             is_duplicate = current_widget.is_duplicate

        from ..result_widget import SearchResultWidget
        new_widget = SearchResultWidget(mpn, lcsc, item, self.list_widget, is_duplicate=is_duplicate, jlc_status=jlc_status)
        self.list_widget.setItemWidget(item, new_widget)
        item.setSizeHint(new_widget.sizeHint())
        self.list_widget.setItemWidget(item, new_widget)

    def _show_search_editor(self):
        """Open dialog to edit Search terms manually."""
        item = self.list_widget.currentItem()
        if not item: return

        # Get current value (either from loaded prop or fallback generation)
        if hasattr(self, "current_search_value") and self.current_search_value:
             initial = self.current_search_value
        else:
             # Fallback: Generate from current Value field in form
             from ...library_ops import generate_search_value
             initial = generate_search_value(self.edit_value.text())

        text, ok = QInputDialog.getText(
            self, 
            "Edit Search Terms", 
            "Search Keywords (space separated):", 
            QLineEdit.Normal, 
            initial
        )
        
        if ok:
            self.current_search_value = text
            self.save_btn.setEnabled(True)
            self.status_label.setText("Search terms updated (Click Save to commit).")

    def _show_remapping_dialog(self):
        item = self.list_widget.currentItem()
        if not item:
            return
            
        sym_data = item.data(Qt.UserRole)
        footprint_name = self.edit_footprint.text().strip()
        
        # Resolve footprint path
        # Assuming footprint_name is like "Library:Footprint" or just "Footprint"
        # Since we use a single lib "Apium-Library", we check there.
        # But config defines FOOTPRINTS_PATH.
        
        if ":" in footprint_name:
            footprint_name = footprint_name.split(":")[1]
            
        # We need the full path to .kicad_mod
        from ...config import FOOTPRINTS_PATH
        fp_path = FOOTPRINTS_PATH / f"{footprint_name}.kicad_mod"
        
        if not fp_path.exists():
            QMessageBox.warning(self, "Error", f"Footprint file not found:\n{fp_path}")
            return
            
        # Pass symbol body directly to dialog, which now has its own parser
        body = sym_data["body"]
        dlg = PadMappingDialog(body, str(fp_path), self)
        
        if dlg.exec_():
            pin_map, name_map, pin_number_map, pad_number_map = dlg.get_mapping_results()
            
            # 1. Pin Map Changes (Pad updates)
            # mapping is {pin_num: new_pad_num}
            pad_changes = {p: m for p, m in pin_map.items() if m and m != p}
            pin_number_changes = {
                old: new for old, new in pin_number_map.items() if new and new != old
            }
            pad_number_changes = {
                old: new for old, new in pad_number_map.items() if new and new != old
            }
            remap_changes = {
                old: new
                for old, new in pad_changes.items()
                if pin_number_changes.get(old) != new
            }
            
            # 2. Name Map Changes
            # name_map is {pin_num: new_name}
            # We only have entries that were ostensibly edited, but check against original?
            # The dialog puts them in name_map only if edited.
            # But let's verify actually changed from default if possible?
            # Dialog logic: _on_cell_changed adds to name_mapping.
            # So name_map contains all touched name cells.
            
            name_changes = name_map # Trust the dialog
            
            if pad_changes or name_changes or pad_number_changes:
                if update_symbol_and_footprint_pins(
                    SYMBOLS_PATH,
                    sym_data["name"],
                    fp_path,
                    pad_changes,
                    pad_number_changes,
                    name_changes,
                ):
                    msg = []
                    if remap_changes: msg.append(f"{len(remap_changes)} pin(s) remapped")
                    if name_changes: msg.append(f"{len(name_changes)} pin(s) renamed")
                    if pin_number_changes:
                        msg.append(f"{len(pin_number_changes)} pin/pad number(s) updated")
                    
                    self.status_label.setText(" & ".join(msg) + ".")
                    
                    # Refresh
                    self.list_widget.setCurrentItem(item) 
                    self.search_components()
                else:
                    QMessageBox.critical(self, "Error", "Failed to update symbol pins and footprint pads.")
            else:
                 self.status_label.setText("No changes made.")
