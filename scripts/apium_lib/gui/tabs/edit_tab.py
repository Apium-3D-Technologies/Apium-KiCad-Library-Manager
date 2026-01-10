
import logging
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QScrollArea, QMessageBox, QFormLayout, QGroupBox,
    QDoubleSpinBox, QTextEdit, QComboBox
)

from ...config import SYMBOLS_PATH
from ...library_ops import (
    parse_symbols_from_library, 
    update_symbol_properties,
    get_3d_model_transform,
    update_3d_model_transform
)
from ...lcsc_api import fetch_part_info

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
        
        search_layout = QHBoxLayout()
        search_layout.addWidget(self.search_field)
        search_layout.addWidget(self.search_btn)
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
        self.edit_value = QLineEdit()
        self.unit_combo = QComboBox()
        self.unit_combo.setFixedWidth(80)
        self.unit_combo.addItems([
            "Unit...", 
            # Resistance
            "Ω", "kΩ", "MΩ", "mΩ", 
            # Capacitance
            "pF", "nF", "µF", "uF", "mF",
            # Inductance
            "nH", "µH", "mH", "H"
        ])
        
        value_layout = QHBoxLayout()
        value_layout.addWidget(self.edit_value)
        value_layout.addWidget(self.unit_combo)
        
        self.edit_footprint = QLineEdit()
        self.edit_package = QLineEdit()  # NEW: Package field
        self.edit_datasheet = QLineEdit()
        self.edit_odoo = QLineEdit()
        self.edit_odoo.setPlaceholderText("(Optional)")
        
        # Manufacturer + Fetch
        self.edit_mfr = QLineEdit()
        self.fetch_mfr_btn = QPushButton("Fetch")
        self.fetch_mfr_btn.setFixedWidth(50)
        self.fetch_mfr_btn.setToolTip("Fetch Manufacturer, Description & Package from LCSC API")
        
        mfr_layout = QHBoxLayout()
        mfr_layout.addWidget(self.edit_mfr)
        mfr_layout.addWidget(self.fetch_mfr_btn)
        
        # Layout Order
        self.form_layout.addRow("MPN:", self.edit_mpn)
        self.form_layout.addRow("Value:", value_layout) # Updated row
        self.form_layout.addRow("Footprint:", self.edit_footprint)
        self.form_layout.addRow("Package:", self.edit_package) # NEW
        self.form_layout.addRow("Datasheet:", self.edit_datasheet)
        self.form_layout.addRow("Manufacturer:", mfr_layout)
        self.form_layout.addRow("Odoo-ID:", self.edit_odoo)
        
        # Description (Moved here per request)
        self.edit_desc = QTextEdit()
        self.edit_desc.setPlaceholderText("Component Description...")
        self.edit_desc.setFixedHeight(80) 
        self.form_layout.addRow("Description:", self.edit_desc)

        # 3D Transform Group
        self.transform_group = QGroupBox("3D Model Transform")
        t_layout = QFormLayout(self.transform_group)
        
        # Unit Conversion Tools (Moved to top per request)
        conv_layout = QHBoxLayout()
        self.btn_to_mm = QPushButton("Convert Inch -> mm")
        self.btn_to_inch = QPushButton("Convert mm -> Inch")
        self.btn_to_mm.setToolTip("Multiply current Offset values by 25.4")
        self.btn_to_inch.setToolTip("Divide current Offset values by 25.4")
        conv_layout.addWidget(self.btn_to_mm)
        conv_layout.addWidget(self.btn_to_inch)
        t_layout.addRow("Tools:", conv_layout)

        def make_xyz_spins():
            spins = []
            h_layout = QHBoxLayout()
            for label in ["X", "Y", "Z"]:
                l = QLabel(label)
                s = QDoubleSpinBox()
                s.setRange(-1000.0, 1000.0)
                s.setSingleStep(0.1)
                s.setDecimals(4)
                h_layout.addWidget(l)
                h_layout.addWidget(s)
                spins.append(s)
            return h_layout, spins
            
        off_layout, self.off_spins = make_xyz_spins()
        rot_layout, self.rot_spins = make_xyz_spins()
        t_layout.addRow("Offset (mm):", off_layout)
        t_layout.addRow("Rotation (deg):", rot_layout)
        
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

    def _setup_connections(self):
        # Live search on text change
        self.search_field.textChanged.connect(self.search_components)
        self.search_btn.clicked.connect(self.search_components)
        self.list_widget.currentItemChanged.connect(self._on_select_component)
        self.fetch_mfr_btn.clicked.connect(self._fetch_manufacturer_info)
        self.save_btn.clicked.connect(self._save_changes)
        
        self.btn_to_mm.clicked.connect(lambda: self._convert_units(25.4))
        self.btn_to_inch.clicked.connect(lambda: self._convert_units(1/25.4))
        
        self.unit_combo.activated[str].connect(self._on_unit_selected)

    def _on_unit_selected(self, unit):
        if unit == "Unit...":
            return
        current_text = self.edit_value.text().strip()
        self.edit_value.setText(current_text + unit)
        self.unit_combo.setCurrentIndex(0) # Reset combo

    def search_components(self):
        """Execute search for components to edit."""
        query = self.search_field.text().strip().lower()
        # Enable button if there is text (visual only, since search is live)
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

        for sym in results:
            mpn = sym.get("mpn") or sym.get("name")
            lcsc = sym.get("lcsc", "")
            if not lcsc:
                 lcsc = sym.get("properties", {}).get("LCSC", "?")
            
            # Format: MPN - [LCSC]
            display_text = f"{mpn} - [{lcsc}]"
            item = QListWidgetItem(display_text)
            item.setData(Qt.UserRole, sym)
            self.list_widget.addItem(item)
            
        self.status_label.setText(f"{len(results)} component(s) found.")

    def _clear_form(self):
        self.edit_mpn.clear()
        self.edit_value.clear()
        self.edit_footprint.clear()
        self.edit_package.clear() # NEW
        self.edit_datasheet.clear()
        self.edit_desc.clear()
        self.edit_odoo.clear()
        self.edit_mfr.clear()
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
        self.edit_value.setText(props.get("Value", ""))
        self.edit_footprint.setText(props.get("Footprint", ""))
        self.edit_package.setText(props.get("Package", "")) # NEW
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
            
        self.save_btn.setEnabled(True)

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
