
import logging
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QScrollArea, QMessageBox, QFormLayout, QGroupBox,
    QDoubleSpinBox, QTextEdit, QComboBox, QCheckBox, QSizePolicy
)

from ...config import SYMBOLS_PATH
from ...library_ops import (
    parse_symbols_from_library, 
    update_symbol_properties,
    get_3d_model_transform,
    update_3d_model_transform,
    update_symbol_pins
)
from ...lcsc_api import fetch_part_info
from ..mapping_dialog import PadMappingDialog

class EditTab(QWidget):
    """
    Tab for editing existing component properties and 3D model transforms.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._create_layout()
        self._setup_connections()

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
        
        search_layout = QHBoxLayout()
        search_layout.addWidget(self.search_field)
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
        
        # Basic Fields
        self.edit_mpn = QLineEdit()
        
        # Value Field with Unit Helper
        # Value Field with Unit Helper
        self.edit_value = QLineEdit()
        self.add_unit_btn = QPushButton("Add Unit")
        self.add_unit_btn.setToolTip("Open Unit Keypad")
        self.add_unit_btn.setFixedWidth(120)
        self.add_unit_btn.setEnabled(False)
        
        value_layout = QHBoxLayout()
        value_layout.addWidget(self.edit_value) # Takes remaining space
        value_layout.addWidget(self.add_unit_btn)
        
        self.edit_footprint = QLineEdit()
        self.edit_package = QLineEdit()
        self.edit_datasheet = QLineEdit()
        self.edit_odoo = QLineEdit()
        self.edit_odoo.setPlaceholderText("")
        
        # Manufacturer + Fetch
        self.edit_mfr = QLineEdit()
        self.fetch_mfr_btn = QPushButton("Fetch")
        self.fetch_mfr_btn.setToolTip("Fetch Manufacturer, Description & Package from LCSC API")
        self.fetch_mfr_btn.setFixedWidth(120)
        self.fetch_mfr_btn.setEnabled(False)
        
        mfr_layout = QHBoxLayout()
        mfr_layout.addWidget(self.edit_mfr)
        mfr_layout.addWidget(self.fetch_mfr_btn)
        
        self.edit_ref = QLineEdit()
        
        # Layout Order
        self.form_layout.addRow("MPN / Part-Nr:", self.edit_mpn)
        self.form_layout.addRow("Reference:", self.edit_ref)
        self.form_layout.addRow("Value:", value_layout) # Updated row
        
        # Footprint Row with Remap
        fp_layout = QHBoxLayout()
        fp_layout.addWidget(self.edit_footprint)
        self.remap_btn = QPushButton("Remap Pads")
        self.remap_btn.setToolTip("Visually map Symbol Pins to Footprint Pads")
        self.remap_btn.setFixedWidth(120)
        self.remap_btn.setEnabled(False)
        fp_layout.addWidget(self.remap_btn)
        self.form_layout.addRow("Footprint:", fp_layout)
        
        self.form_layout.addRow("Package:", self.edit_package)
        self.form_layout.addRow("Datasheet:", self.edit_datasheet)
        self.form_layout.addRow("Manufacturer:", mfr_layout)
        self.form_layout.addRow("Odoo-ID:", self.edit_odoo)
        
        # Make all Form Labels BOLD
        for i in range(self.form_layout.rowCount()):
             item = self.form_layout.itemAt(i, QFormLayout.LabelRole)
             if item and item.widget():
                 item.widget().setStyleSheet("font-weight: bold;")

        # Description (Moved here per request)
        self.edit_desc = QTextEdit()
        self.edit_desc.setPlaceholderText("")
        self.edit_desc.setFixedHeight(80) 
        desc_label = QLabel("Description:")
        desc_label.setStyleSheet("font-weight: bold;")
        self.form_layout.addRow(desc_label, self.edit_desc)

        # 3D Transform Group
        self.transform_group = QGroupBox("3D Model Transform")
        t_layout = QFormLayout(self.transform_group)
        
        # Unit Conversion Tools (Moved to top per request)
        conv_layout = QHBoxLayout()
        self.btn_to_mm = QPushButton("Convert Inch -> mm")
        self.btn_to_inch = QPushButton("Convert mm -> Inch")
        self.btn_to_mm.setToolTip("Multiply current Offset values by 25.4")
        self.btn_to_inch.setToolTip("Divide current Offset values by 25.4")
        self.btn_to_mm.setEnabled(False)
        self.btn_to_inch.setEnabled(False)
        conv_layout.addWidget(self.btn_to_mm)
        conv_layout.addWidget(self.btn_to_inch)
        tools_label = QLabel("Tools:")
        tools_label.setStyleSheet("font-weight: bold;")
        t_layout.addRow(tools_label, conv_layout)

        def make_xyz_spins():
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
                
                group_layout.addWidget(l)
                group_layout.addWidget(s)
                
                container_layout.addLayout(group_layout)
                spins.append(s)
                
                if i < 2: # Add flexible spacer between groups
                   # container_layout.addSpacing(20) 
                   pass
                   
            return container_layout, spins
            
        off_layout, self.off_spins = make_xyz_spins()
        rot_layout, self.rot_spins = make_xyz_spins()
        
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
        self.fetch_mfr_btn.clicked.connect(self._fetch_manufacturer_info)
        self.save_btn.clicked.connect(self._save_changes)
        
        self.btn_to_mm.clicked.connect(lambda: self._convert_units(25.4))
        self.btn_to_inch.clicked.connect(lambda: self._convert_units(1/25.4))

        self.add_unit_btn.clicked.connect(self._show_unit_dialog)
        self.remap_btn.clicked.connect(self._show_remapping_dialog)
        self.search_clear_btn.clicked.connect(self.search_field.clear)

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
        
        unique = {}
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
            self.status_label.setText("No components found.")
            return

        from ..result_widget import SearchResultWidget

        for sym in results:
            mpn = sym.get("mpn") or sym.get("name")
            lcsc = sym.get("lcsc", "")
            if not lcsc:
                 lcsc = sym.get("properties", {}).get("LCSC", "?")
            
            # format: MPN - [LCSC] - Open JLC Parts
            # Created via custom widget
            item = QListWidgetItem()
            widget = SearchResultWidget(mpn, lcsc, item, self.list_widget)
            item.setSizeHint(widget.sizeHint())
            
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, widget)
            item.setData(Qt.UserRole, sym)
            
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
        
        self.add_unit_btn.setEnabled(False)
        self.fetch_mfr_btn.setEnabled(False)
        self.remap_btn.setEnabled(False)
        self.btn_to_mm.setEnabled(False)
        self.btn_to_inch.setEnabled(False)
        
        for s in self.off_spins:
            s.setValue(0)
        for s in self.rot_spins:
            s.setValue(0)

    def _on_select_component(self, current, previous):
        self._clear_form()
        self.save_btn.setEnabled(False)
        if not current:
            return
        sym = current.data(Qt.UserRole)
        props = sym.get("properties", {})
        
        self.edit_mpn.setText(sym.get("mpn", "")) 
        self.edit_ref.setText(props.get("Reference", "")) # Load Reference
        self.edit_value.setText(props.get("Value", ""))
        self.edit_footprint.setText(props.get("Footprint", ""))
        self.edit_package.setText(props.get("Package", ""))
        self.edit_datasheet.setText(props.get("Datasheet", ""))
        self.edit_desc.setText(props.get("Description", ""))
        self.edit_odoo.setText(props.get("Odoo-ID", ""))
        self.edit_mfr.setText(props.get("Manufacturer", ""))

        footprint = props.get("Footprint", "")
        if footprint:
            transform = get_3d_model_transform(footprint)
            self.off_spins[0].setValue(transform.get("x", 0))
            self.off_spins[1].setValue(transform.get("y", 0))
            self.off_spins[2].setValue(transform.get("z", 0))
            
            self.rot_spins[0].setValue(transform.get("rot_x", 0))
            self.rot_spins[1].setValue(transform.get("rot_y", 0))
            self.rot_spins[2].setValue(transform.get("rot_z", 0))
            
            self.rot_spins[0].setValue(transform.get("rot_x", 0))
            self.rot_spins[1].setValue(transform.get("rot_y", 0))
            self.rot_spins[2].setValue(transform.get("rot_z", 0))
            
        self.save_btn.setEnabled(True)
        self.add_unit_btn.setEnabled(True)
        self.fetch_mfr_btn.setEnabled(True)
        self.remap_btn.setEnabled(True)
        self.btn_to_mm.setEnabled(True)
        self.btn_to_inch.setEnabled(True)

    def _fetch_manufacturer_info(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        sym = item.data(Qt.UserRole)
        lcsc = sym.get("lcsc", "")
        if not lcsc:
            lcsc = sym.get("properties", {}).get("LCSC", "")
            
        if not lcsc:
            QMessageBox.warning(self, "No LCSC Number", "Could not find LCSC number.")
            return

        self.status_label.setText("Fetching details...")
        from PyQt5.QtWidgets import QApplication
        QApplication.processEvents()
        
        try:
             info = fetch_part_info(lcsc)
             mfr = info.get("manufacturer", "")
             # Use the same logic as part_processor: preferred intro, then desc
             desc = info.get("description", "") or info.get("productIntroEn", "") or info.get("productDescEn", "")
             package = info.get("package", "")
             
             updated = []
             if mfr:
                 self.edit_mfr.setText(mfr)
                 updated.append("Manufacturer")
             if desc:
                 self.edit_desc.setText(desc)
                 updated.append("Description")
             if package:
                 self.edit_package.setText(package)
                 updated.append("Package")
                 
             if updated:
                 self.status_label.setText(f"Fetched: {', '.join(updated)}")
             else:
                 self.status_label.setText("No details found in API.")
        except Exception as e:
             self.status_label.setText(f"Error fetching: {e}")

    def _convert_units(self, factor: float):
        """Convert offset values by a given factor."""
        for spin in self.off_spins:
            old_val = spin.value()
            new_val = old_val * factor
            spin.setValue(new_val)
        self.status_label.setText(f"Converted offsets by factor {factor:.4f}")

    def _save_changes(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        
        syma_data = item.data(Qt.UserRole)
        sym_name = syma_data["name"]
        
        new_props = {
            "MPN": self.edit_mpn.text().strip(),
            "Part-Nr.": self.edit_mpn.text().strip(), # Mirrored from MPN
            "Reference": self.edit_ref.text().strip(), # Save Reference
            "Value": self.edit_value.text().strip(),
            "Footprint": self.edit_footprint.text().strip(),
            "Package": self.edit_package.text().strip(), # NEW
            "Datasheet": self.edit_datasheet.text().strip(),
            "Manufacturer": self.edit_mfr.text().strip(),
            "Description": self.edit_desc.toPlainText().strip(), # Changed to toPlainText
            "Odoo-ID": self.edit_odoo.text().strip()
        }
        
        # 1. Update Symbol
        ok = update_symbol_properties(SYMBOLS_PATH, sym_name, new_props)
        if not ok:
            QMessageBox.critical(self, "Error", "Failed to update symbol properties.")
            return

        # 2. Update 3D Transform
        footprint = new_props["Footprint"]
        if footprint:
            transform = {
                "x": self.off_spins[0].value(),
                "y": self.off_spins[1].value(),
                "z": self.off_spins[2].value(),
                "rot_x": self.rot_spins[0].value(),
                "rot_y": self.rot_spins[1].value(),
                "rot_z": self.rot_spins[2].value(),
            }
            ok_fp = update_3d_model_transform(footprint, transform)
            if not ok_fp:
                self.status_label.setText("Symbol updated, but failed to update 3D transform (footprint not found?)")
            else:
                 self.status_label.setText(f"Successfully saved changes for {sym_name}")
        else:
             self.status_label.setText(f"Successfully saved changes for {sym_name} (no footprint)")
             
        # Refresh item data (basic refresh)
        syma_data.setdefault("properties", {}).update(new_props)
        item.setData(Qt.UserRole, syma_data)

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
            pin_map, name_map = dlg.get_mapping_results()
            
            # 1. Pin Map Changes (Pad updates)
            # mapping is {pin_num: new_pad_num}
            pad_changes = {p: m for p, m in pin_map.items() if m and m != p}
            
            # 2. Name Map Changes
            # name_map is {pin_num: new_name}
            # We only have entries that were ostensibly edited, but check against original?
            # The dialog puts them in name_map only if edited.
            # But let's verify actually changed from default if possible?
            # Dialog logic: _on_cell_changed adds to name_mapping.
            # So name_map contains all touched name cells.
            
            name_changes = name_map # Trust the dialog
            
            if pad_changes or name_changes:
                if update_symbol_pins(SYMBOLS_PATH, sym_data["name"], pad_changes, name_changes):
                    msg = []
                    if pad_changes: msg.append(f"{len(pad_changes)} pin(s) remapped")
                    if name_changes: msg.append(f"{len(name_changes)} pin(s) renamed")
                    
                    self.status_label.setText(" & ".join(msg) + ".")
                    
                    # Refresh
                    self.list_widget.setCurrentItem(item) 
                    self.search_components()
                else:
                    QMessageBox.critical(self, "Error", "Failed to update symbol pins.")
            else:
                 self.status_label.setText("No changes made.")
