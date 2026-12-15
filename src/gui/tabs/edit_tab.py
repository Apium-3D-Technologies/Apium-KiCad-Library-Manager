from apium_lib.localization import display_name, tr


from pathlib import Path
from typing import Optional
# from collections import Counter # Now handled in helpers

from PyQt5.QtCore import Qt, QTimer, QSignalBlocker
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QScrollArea, QMessageBox, QFormLayout, QGroupBox,
    QDoubleSpinBox, QTextEdit, QComboBox, QCheckBox, QSizePolicy,
    QDialog, QInputDialog, QGridLayout
)

from ... import config
from ...library_ops import (
    parse_symbols_from_library, 
    update_symbol_properties, save_part,
    get_3d_model_transform,
    update_3d_model_transform,
    update_symbol_and_footprint_pins,
)
from ...lcsc_api import fetch_part_info, fetch_jlcpcb_status
from ..mapping_dialog import PadMappingDialog
from ..pin_mode_dialog import PinModeMatchingDialog
from ...pin_modes import symbol_snapshot
from ..dialogs import GeometryReferenceDialog
from ..workers import UpdateGeometryWorker
from ..ai_tasks import BackgroundTask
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
        

        # Search Area
        self.search_field = QLineEdit()
        self.search_field.setPlaceholderText(tr('Search component to edit...'))
        self.search_btn = QPushButton(tr('Search'))
        self.search_btn.setEnabled(False)
        self.auto_search_switch = QCheckBox(tr('Auto Search'))
        self.auto_search_switch.setChecked(True)
        
        self.search_clear_btn = QPushButton("x")
        self.search_clear_btn.setFixedWidth(30)
        
        self.search_unit_btn = QPushButton(tr('Add Unit'))
        self.search_unit_btn.setToolTip(tr('Open helper keypad to add search terms'))
        self.search_unit_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.search_unit_btn.setMinimumWidth(85) # Increased from 70 for better visibility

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
        self._fetch_jobs = {}
        self._selection_version = 0
        self._metadata_cache = None
        content_layout.addWidget(self.list_widget, stretch=2)
        
        # Editor Form
        self.editor_container = QWidget()
        self.editor_container.setStyleSheet("QPushButton { min-height: 20px; padding: 6px 10px; }"
                                           "QLineEdit, QComboBox, QDoubleSpinBox { min-height: 20px; padding: 5px 4px; }")
        editor_layout = QVBoxLayout(self.editor_container)
        editor_layout.setContentsMargins(8, 4, 8, 8)
        editor_layout.setSpacing(12)
        details_group = QGroupBox(tr('Component details'))
        self.form_layout = QFormLayout(details_group)
        self.form_layout.setVerticalSpacing(8)
        self.form_layout.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.form_layout.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.form_layout.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        editor_layout.addWidget(details_group)
        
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
        self.edit_mpn.setToolTip(tr('Manufacturer Part Number'))
        
        self.fetch_mpn_btn = QPushButton(tr('Fetch'))
        self.fetch_mpn_btn.setToolTip(tr('Fetch MPN from LCSC API'))
        self.fetch_mpn_btn.setMinimumWidth(120)
        self.fetch_mpn_btn.setEnabled(False)
        
        mpn_widget = create_row_widget(self.edit_mpn, self.fetch_mpn_btn)
        
        # Value Field
        self.edit_value = QLineEdit()
        self.edit_value.setToolTip(tr('Electrical value (e.g. 10k, 100nF) or component name'))

        self.add_unit_btn = QPushButton(tr('Add Unit'))
        self.add_unit_btn.setToolTip(tr('Open helper keypad to append standard units/prefixes'))
        self.add_unit_btn.setMinimumWidth(120)
        self.add_unit_btn.setEnabled(False)
        
        value_widget = create_row_widget(self.edit_value, self.add_unit_btn)
        
        self.edit_footprint = QLineEdit()
        self.edit_footprint.setToolTip(tr("Link to the PCB footprint file. Format: 'Library:FootprintName'"))
        
        self.remap_btn = QPushButton(tr('Edit Pads/Pins'))
        self.remap_btn.setToolTip(tr('Edit pin numbers, names and modes, rename pads and match pins to pads'))
        self.remap_btn.setMinimumWidth(120)
        self.remap_btn.setEnabled(False)
        
        fp_widget = create_row_widget(self.edit_footprint, self.remap_btn)

        self.edit_package = QLineEdit()
        self.edit_package.setToolTip(tr('Physical package case code (e.g. 0603, SOIC-8)'))
        
        self.fetch_pkg_btn = QPushButton(tr('Fetch'))
        self.fetch_pkg_btn.setToolTip(tr('Fetch Package from LCSC API'))
        self.fetch_pkg_btn.setMinimumWidth(120)
        self.fetch_pkg_btn.setEnabled(False)
        
        pkg_widget = create_row_widget(self.edit_package, self.fetch_pkg_btn)

        self.edit_datasheet = QLineEdit()
        self.edit_datasheet.setToolTip(tr('URL or file path to the manufacturer datasheet'))
        
        self.fetch_ds_btn = QPushButton(tr('Fetch'))
        self.fetch_ds_btn.setToolTip(tr('Fetch Datasheet URL from LCSC API'))
        self.fetch_ds_btn.setMinimumWidth(120)
        self.fetch_ds_btn.setEnabled(False)

        ds_widget = create_row_widget(self.edit_datasheet, self.fetch_ds_btn)

        # Manufacturer + Fetch
        self.edit_mfr = QLineEdit()
        self.edit_mfr.setToolTip(tr('Name of the component manufacturer'))

        self.fetch_mfr_btn = QPushButton(tr('Fetch'))
        self.fetch_mfr_btn.setToolTip(tr('Fetch Manufacturer, Description & Package from LCSC API'))
        self.fetch_mfr_btn.setMinimumWidth(120)
        self.fetch_mfr_btn.setEnabled(False)
        
        mfr_widget = create_row_widget(self.edit_mfr, self.fetch_mfr_btn)
        
        self.edit_ref = QLineEdit()
        self.edit_ref.setToolTip(tr('KiCad Reference Designator prefix (e.g. R, C, U)'))
        
        # JLC Availability
        self.edit_jlc = QComboBox()
        for status in ("Unknown", "Basic", "Extended"):
            self.edit_jlc.addItem(tr(status), status)
        self.edit_jlc.setToolTip(tr('JLCPCB Part Library Status'))
        self.edit_jlc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed) # Make it expand
        
        self.fetch_jlc_btn = QPushButton(tr('Fetch'))
        self.fetch_jlc_btn.setToolTip(tr('Fetch Availability Status from JLCPCB'))
        self.fetch_jlc_btn.setMinimumWidth(120)
        self.fetch_jlc_btn.setEnabled(False)
        
        jlc_widget = create_row_widget(self.edit_jlc, self.fetch_jlc_btn)

        # Layout Order
        self.form_layout.addRow(tr('MPN / Part-Nr:'), mpn_widget)
        self.form_layout.addRow(tr('Reference:'), self.edit_ref)
        
        # Clickable Value Label
        self.lbl_value = ClickableLabel(tr('Value:'))
        self.lbl_value.setStyleSheet("font-weight: bold; color: blue; text-decoration: underline;")
        self.lbl_value.setToolTip(tr('Click to edit generated Search terms'))
        self.lbl_value.clicked.connect(self._show_search_editor)
        self.form_layout.addRow(self.lbl_value, value_widget) 
        
        self.form_layout.addRow(tr('Manufacturer:'), mfr_widget)
        self.form_layout.addRow(tr('Package:'), pkg_widget)
        self.edit_desc = QTextEdit()
        self.edit_desc.setFixedHeight(64)
        self.edit_desc.setToolTip(tr('Functional description of the component'))
        self.form_layout.addRow(tr('Description:'), self.edit_desc)

        sourcing_group = QGroupBox(tr('Sourcing'))
        sourcing_form = QFormLayout(sourcing_group)
        sourcing_form.setVerticalSpacing(8)
        sourcing_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        sourcing_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        sourcing_form.addRow(tr('JLC-Avbl.:'), jlc_widget)
        sourcing_form.addRow(tr('Datasheet:'), ds_widget)
        editor_layout.addWidget(sourcing_group)

        geometry_group = QGroupBox(tr('Geometry'))
        geometry_form = QFormLayout(geometry_group)
        geometry_form.setVerticalSpacing(8)
        geometry_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        geometry_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        geometry_form.addRow(tr('Footprint:'), fp_widget)
        editor_layout.addWidget(geometry_group)
        # Geometry Reference Row
        geo_layout = QGridLayout()
        self.btn_ref_sym = QPushButton(tr('Symbol'))
        self.btn_ref_fp = QPushButton(tr('Footprint'))
        self.btn_ref_3d = QPushButton(tr('3D Model'))
        
        self.btn_ref_sym.setToolTip(tr('Update Symbol geometry from another LCSC part'))
        self.btn_ref_fp.setToolTip(tr('Update Footprint geometry from another LCSC part'))
        self.btn_ref_3d.setToolTip(tr('Update 3D Model geometry from another LCSC part'))
        
        # Make buttons equal size and fill row
        self.btn_jlc_rot = QPushButton(tr('JLC Rotation'))
        self.btn_jlc_rot.setToolTip(tr('Set FT Rotation Offset for JLCPCB export (Fabrication Toolkit)'))
        self.btn_jlc_rot.setEnabled(False)
        
        for btn in [self.btn_ref_sym, self.btn_ref_fp, self.btn_ref_3d, self.btn_jlc_rot]:
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            btn.setMinimumHeight(34)
        geo_layout.setHorizontalSpacing(4)
        
        self.btn_ref_sym.setEnabled(False)
        self.btn_ref_fp.setEnabled(False)
        self.btn_ref_3d.setEnabled(False)
        
        geo_layout.addWidget(self.btn_ref_sym, 0, 0)
        geo_layout.addWidget(self.btn_ref_fp, 0, 1)
        geo_layout.addWidget(self.btn_ref_3d, 0, 2)
        geo_layout.addWidget(self.btn_jlc_rot, 0, 3)
        
        self._jlc_rotation_value = 0
        
        geometry_form.addRow(geo_layout)
        
        # Make all Form Labels BOLD
        for form in (self.form_layout, sourcing_form, geometry_form):
            for i in range(form.rowCount()):
                item = form.itemAt(i, QFormLayout.LabelRole)
                if item and item.widget() and item.widget() is not self.lbl_value:
                    item.widget().setStyleSheet("font-weight: 600;")
        labels = [form.itemAt(i, QFormLayout.LabelRole).widget()
                  for form in (self.form_layout, sourcing_form, geometry_form)
                  for i in range(form.rowCount())
                  if form.itemAt(i, QFormLayout.LabelRole) and form.itemAt(i, QFormLayout.LabelRole).widget()]
        label_width = max(label.sizeHint().width() for label in labels)
        for label in labels:
            label.setMinimumWidth(label_width)
        row_buttons = (self.fetch_mpn_btn, self.add_unit_btn, self.fetch_mfr_btn,
                       self.fetch_pkg_btn, self.fetch_ds_btn, self.fetch_jlc_btn, self.remap_btn)
        button_width = max(button.sizeHint().width() for button in row_buttons)
        for button in row_buttons:
            button.setFixedWidth(max(120, button_width))

        # 3D Transform Group
        self.transform_group = QGroupBox(tr('3D Model Transform'))
        t_layout = QFormLayout(self.transform_group)
        t_layout.setVerticalSpacing(8)
        t_layout.setRowWrapPolicy(QFormLayout.WrapLongRows)
        
        # Unit Conversion Tools (Moved to top per request)
        conv_layout = QHBoxLayout()
        self.btn_use_mm = QPushButton(tr('Use mm'))
        self.btn_use_inch = QPushButton(tr('Use Inch'))
        self.btn_use_mm.setToolTip(tr('Switch display and editing to Millimeters'))
        self.btn_use_inch.setToolTip(tr('Switch display and editing to Inches'))
        self.btn_use_mm.setEnabled(False) # Default active
        self.btn_use_inch.setEnabled(True)
        conv_layout.addWidget(self.btn_use_mm)
        conv_layout.addWidget(self.btn_use_inch)
        tools_label = QLabel(tr('Unit Mode:'))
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
        
        l_off = QLabel(tr('Offset (mm):'))
        l_off.setStyleSheet("font-weight: bold;")
        l_rot = QLabel(tr('Rotation (deg):'))
        l_rot.setStyleSheet("font-weight: bold;")
        
        t_layout.addRow(l_off, off_layout)
        t_layout.addRow(l_rot, rot_layout)
        
        editor_layout.addWidget(self.transform_group)
        editor_layout.addStretch(1)
        for button in self.findChildren(QPushButton):
            button.setMinimumHeight(34)
        
        editor_scroll = QScrollArea()
        editor_scroll.setWidgetResizable(True)
        editor_scroll.setWidget(self.editor_container)
        content_layout.addWidget(editor_scroll, stretch=3)
        layout.addLayout(content_layout)
        
        # Status & Action Buttons
        self.status_label = QLabel("")
        layout.addWidget(self.status_label)
        self.save_btn = QPushButton(tr('Save Changes'))
        self.save_btn.setMinimumHeight(38)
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

    def load_exact_part(self, symbol_name):
        """Load the imported symbol by identity without a fuzzy first-result fallback."""
        from ..result_widget import SearchResultWidget
        records = parse_symbols_from_library(config.get_library().symbols)
        symbol = next((r for r in records if r['name'] == symbol_name), None)
        self.list_widget.clear()
        self._clear_form()
        if hasattr(self, '_search_timer'):
            self._search_timer.stop()
        blocker = QSignalBlocker(self.search_field)
        self.search_field.setText(symbol_name)
        del blocker
        if symbol is None:
            self.status_label.setText(tr('Imported symbol could not be found in its library.'))
            return False
        item = QListWidgetItem()
        widget = SearchResultWidget(symbol.get('mpn') or symbol_name, symbol.get('lcsc', ''), item, self.list_widget,
                                    jlc_status=symbol['properties'].get('JLC-Avbl', 'Unknown'))
        item.setSizeHint(widget.sizeHint())
        item.setData(Qt.UserRole, symbol)
        self.list_widget.addItem(item)
        self.list_widget.setItemWidget(item, widget)
        self.list_widget.setCurrentItem(item)
        return True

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
            self, tr('JLC Rotation'),
            tr('FT Rotation Offset (degrees):'),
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
            QMessageBox.warning(self, tr('Error'), tr('Target part has no LCSC number defined.'))
            return

        # Prepare properties to preserve
        props = sym_data.get("properties", {})
        
        # Pull from form to be most accurate
        current_props = {
            "LCSC": target_lcsc, # Enforce target LCSC
            "MPN": self.edit_mpn.text().strip(),
            "JLC-Avbl": self.edit_jlc.currentData(),
            "Reference": self.edit_ref.text().strip(),
            "Value": self.edit_value.text().strip(),
            "Footprint": self.edit_footprint.text().strip(),
            "Package": self.edit_package.text().strip(),
            "Datasheet": self.edit_datasheet.text().strip(),
            "Description": self.edit_desc.toPlainText().strip(),
            "Manufacturer": self.edit_mfr.text().strip()
        }

        source_label = local_file if local_file else ref_lcsc
        self.status_label.setText(tr('Updating {p0} from {p1}...', p0=display_name(update_type), p1=source_label))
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
            if hasattr(self.window(), "git_controller"):
                self.window().git_controller.local_changed()
            self.status_label.setText(tr('Success: {p0}', p0=message))
            QMessageBox.information(self, tr('Success'), message)
            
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
            self.status_label.setText(tr('Error: {p0}', p0=message))
            QMessageBox.critical(self, tr('Update Failed'), message)

    def _setup_search_connections(self):
        if not hasattr(self, '_search_timer'):
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.setInterval(150)
            self._search_timer.timeout.connect(self.search_components)
        self._search_timer.stop()
        try:
            self.search_field.textChanged.disconnect()
        except Exception:
            pass
            
        if self.auto_search_switch.isChecked():
            self.search_field.textChanged.connect(self._schedule_search)
            # Enable search button anyway to allow manual refresh
            self.search_btn.setEnabled(bool(self.search_field.text().strip()))
        else:
            self.search_field.textChanged.connect(self._on_input_change)
            self.search_btn.setEnabled(bool(self.search_field.text().strip()))

    def _schedule_search(self):
        self._on_input_change()
        self._search_timer.start()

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
        self._search_timer.stop()
        query = self.search_field.text().strip()
        # Enable button if there is text
        self.search_btn.setEnabled(bool(query))
        
        self.list_widget.clear()
        self._clear_form()
        self.save_btn.setEnabled(False)
        self.status_label.setText("")

        symbols = parse_symbols_from_library(config.get_library().symbols)
        # Filter out derived symbols (like _0_1)
        main_symbols = [sym for sym in symbols if not sym["name"].endswith("_0_1")]
        
        from ..result_widget import SearchResultWidget
        from ..search_helpers import filter_symbols, get_duplicate_status

        # 1. Filter Symbols
        results = filter_symbols(main_symbols, query)

        if not results:
            self.status_label.setText(tr('No components found.'))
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
            self.status_label.setText(tr('{p0} component(s) found - {p1} duplicate(s).', p0=len(results), p1=total_dups))
        else:
            self.status_label.setText(tr('{p0} component(s) found.', p0=len(results)))

    def _clear_form(self):
        self._selection_version += 1
        self.edit_mpn.clear()
        self.edit_ref.clear() # Clear Reference
        self.edit_value.clear()
        self.edit_footprint.clear()
        self.edit_package.clear()
        self.edit_datasheet.clear()
        self.edit_desc.clear()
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
        self._form_base = None
        self.save_btn.setEnabled(False)
        if not current:
            return
        sym = current.data(Qt.UserRole)
        props = sym.get("properties", {})
        self._form_footprint = props.get("Footprint", "")
        try:
            self._form_base = self._editor_fingerprint()
        except (ValueError, OSError):
            pass
        
        self.edit_mpn.setText(sym.get("mpn", "")) 
        
        # Load JLC Status
        jlc_status = props.get("JLC-Avbl", "Unknown")
        idx = self.edit_jlc.findData(jlc_status)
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
        self._form_saved_values = self.form_values()

    def _editor_fingerprint(self, library=None, footprint_name=None):
        """Guard editor inputs without reading unrelated assets or models."""
        from ...library_transactions import file_hash
        library = library or config.get_library()
        name = self._form_footprint if footprint_name is None else footprint_name
        path = library.footprints/(name.split(":",1)[-1]+".kicad_mod") if name else None
        footprint = path if path and path.is_file() else None
        return (str(library.root), file_hash(library.symbols),
                str(footprint) if footprint else None,
                file_hash(footprint) if footprint else None)

    def _fetch_part_data(self, target_field):
        item = self.list_widget.currentItem()
        if not item:
            return
        lcsc = item.data(Qt.UserRole)["lcsc"]
        if not lcsc:
            self.status_label.setText(tr('No LCSC Number found.'))
            return
        buttons = {"mpn": self.fetch_mpn_btn, "package": self.fetch_pkg_btn,
                   "manufacturer": self.fetch_mfr_btn, "datasheet": self.fetch_ds_btn,
                   "basic": self.fetch_jlc_btn}
        fields = {"mpn": self.edit_mpn, "package": self.edit_package,
                  "manufacturer": self.edit_mfr, "datasheet": self.edit_datasheet,
                  "description": self.edit_desc, "basic": self.edit_jlc}
        selected = self._selection_version
        key = (selected, target_field == "basic")

        def value(widget):
            if isinstance(widget, QComboBox):
                return widget.currentData()
            return widget.text() if isinstance(widget, QLineEdit) else widget.toPlainText()

        original = {name: value(widget) for name, widget in fields.items()}
        requested = ("manufacturer", "description", "package") if target_field == "manufacturer" else (target_field,)
        buttons[target_field].setEnabled(False)
        self.status_label.setText(tr('Fetching details...'))

        def fetch():
            if target_field == "basic":
                return {"basic": fetch_jlcpcb_status(lcsc)}
            return fetch_part_info(lcsc, include_status=False)

        def apply_fields(info, error):
            if selected != self._selection_version:
                return
            buttons[target_field].setEnabled(True)
            if error:
                self.status_label.setText(tr('Error fetching: {p0}', p0=error))
                return
            updated = []
            for name in requested:
                widget = fields[name]
                result = info.get(name)
                if not result or value(widget) != original[name]:
                    continue
                if name == "basic":
                    index = widget.findData(result)
                    if index < 0:
                        continue
                    widget.setCurrentIndex(index)
                elif isinstance(widget, QTextEdit):
                    widget.setPlainText(result)
                else:
                    widget.setText(result)
                updated.append(display_name(name))
            self.status_label.setText(tr('Fetched: {p0}', p0=', '.join(updated)) if updated else
                                      tr('No {p0} found in API.', p0=display_name(target_field)))

        # Package, manufacturer, MPN and datasheet share the same response.
        # Keep at most one successful response per selection, for one minute.
        from time import monotonic
        if key in self._fetch_jobs:
            self._fetch_jobs[key].append(apply_fields)
            return
        if not key[1] and self._metadata_cache:
            version, until, info = self._metadata_cache
            if version == selected and monotonic() < until:
                apply_fields(info, None)
                return

        def completed(info, error):
            callbacks = self._fetch_jobs.pop(key)
            if (selected == self._selection_version and not key[1] and not error
                    and info and info.get("mpn")):
                self._metadata_cache = (selected, monotonic() + 60, info)
            for callback in callbacks:
                callback(info, error)

        self._fetch_jobs[key] = [apply_fields]
        BackgroundTask(fetch, self, completed).start()

    def _fetch_jlc_status(self):
        self._fetch_part_data("basic")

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

    def form_values(self):
        from PyQt5.QtWidgets import QLineEdit, QComboBox
        names = ("edit_mpn", "edit_jlc", "edit_ref", "edit_value", "edit_footprint",
                 "edit_package", "edit_datasheet", "edit_mfr", "edit_desc")
        values = []
        for name in names:
            widget = getattr(self, name)
            values.append(widget.text() if isinstance(widget, QLineEdit) else
                          widget.currentData() if isinstance(widget, QComboBox) else widget.toPlainText())
        values.extend(spin.value() for spin in (*self.off_spins, *self.rot_spins))
        values.extend((self.unit_mode, getattr(self, "current_search_value", ""), self._jlc_rotation_value))
        return tuple(values)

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
            "JLC-Avbl": self.edit_jlc.currentData(), # New Property
            "Reference": self.edit_ref.text().strip(), # Save Reference
            "Value": self.edit_value.text().strip(),
            "Footprint": self.edit_footprint.text().strip(),
            "Package": self.edit_package.text().strip(), # NEW
            "Datasheet": self.edit_datasheet.text().strip(),
            "Manufacturer": self.edit_mfr.text().strip(),
            "Description": self.edit_desc.toPlainText().strip(), # Changed to toPlainText
            "FT Rotation Offset": str(int(self._jlc_rotation_value))
        }
        
        # Include Search Property
        if hasattr(self, "current_search_value") and self.current_search_value:
             new_props["Search"] = self.current_search_value
        
        scale = 25.4 if self.unit_mode == "inch" else 1.0
        transform = {"x": self.off_spins[0].value() * scale,
                     "y": self.off_spins[1].value() * scale,
                     "z": self.off_spins[2].value() * scale,
                     "rot_x": self.rot_spins[0].value(),
                     "rot_y": self.rot_spins[1].value(),
                     "rot_z": self.rot_spins[2].value()}
        try:
            if getattr(self, "_form_base", None) != self._editor_fingerprint():
                raise RuntimeError(tr("Library changed; reload the part before saving."))
            from ..git_dialogs import OperationDialog
            library = config.get_library()
            baseline, old_footprint = self._form_base, self._form_footprint
            def operation():
                with config.library_scope(library):
                    if baseline != self._editor_fingerprint(library,old_footprint):
                        raise RuntimeError(tr("Library changed; reload the part before saving."))
                    if not save_part(sym_name, new_props, transform):
                        raise RuntimeError(tr("Failed to save part; previous files were preserved."))
                    return True
            self._library_operation_active = True
            try:
                dialog = OperationDialog(tr("Save Changes"),operation,self)
                dialog.exec_()
                if not dialog.successful:
                    return
            finally:
                self._library_operation_active = False
            self._form_footprint = new_props["Footprint"]
            self._form_base = self._editor_fingerprint()
            self.status_label.setText(tr('Saved successfully.'))
        except Exception as error:
            QMessageBox.critical(self, tr('Error'), tr(str(error)))
            return

        # Update List Item Data to reflect changes immediately
        # Update UserRole data so subsequent saves/edits are correct without reload
        sym_data["properties"] = {**sym_data.get("properties", {}), **new_props}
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
        self._form_saved_values = self.form_values()
        if hasattr(self.window(), "git_controller"):
            self.window().git_controller.local_changed()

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
            tr('Edit Search Terms'),
            tr('Search Keywords (space separated):'),
            QLineEdit.Normal, 
            initial
        )
        
        if ok:
            self.current_search_value = text
            self.save_btn.setEnabled(True)
            self.status_label.setText(tr('Search terms updated (Click Save to commit).'))

    def _show_pin_mode_dialog(self):
        item = self.list_widget.currentItem()
        if item is None:
            return
        library = config.get_library()
        try:
            if self._form_base != self._editor_fingerprint(library):
                raise ValueError(tr('Library changed; reload the part before saving.'))
            snapshot = symbol_snapshot(library.symbols.read_bytes(), item.data(Qt.UserRole)['name'])
            dialog = PinModeMatchingDialog(snapshot, library, self)
            self._library_operation_active = True
            try:
                dialog.exec_()
            finally:
                self._library_operation_active = False
            if dialog.saved:
                updated = next(r for r in parse_symbols_from_library(library.symbols) if r['name'] == snapshot.name)
                item.setData(Qt.UserRole, updated)
                self._form_base = self._editor_fingerprint(library)
                self.status_label.setText(tr('Pin modes saved.'))
                if hasattr(self.window(), 'git_controller'):
                    self.window().git_controller.local_changed()
        except Exception as error:
            QMessageBox.warning(self, tr('Could not save pin modes'), tr(str(error)))

    def _show_remapping_dialog(self):
        item = self.list_widget.currentItem()
        if not item:
            return
            
        sym_data = item.data(Qt.UserRole)
        footprint_name = self.edit_footprint.text().strip()
        
        # Resolve footprint path
        # Assuming footprint_name is like "Library:Footprint" or just "Footprint"
        # Since we use a single lib "Apium-Library", we check there.
        # But config defines config.get_library().footprints.
        
        if ":" in footprint_name:
            footprint_name = footprint_name.split(":")[1]
            
        # We need the full path to .kicad_mod
        from ... import config
        fp_path = config.get_library().footprints / f"{footprint_name}.kicad_mod"
        
        if not fp_path.exists():
            QMessageBox.warning(self, tr('Error'), tr('Footprint file not found:\n{p0}', p0=fp_path))
            return
            
        # Pass symbol body directly to dialog, which now has its own parser
        library = config.get_library()
        if self._form_base != self._editor_fingerprint(library):
            self.status_label.setText(tr('Library changed; reload the part before saving.'))
            return
        from ..git_dialogs import prepare_kicad_migrations
        self._library_operation_active = True
        try:
            if not prepare_kicad_migrations(library, self):
                return
        finally:
            self._library_operation_active = False
        if self._form_base != self._editor_fingerprint(library):
            self.status_label.setText(tr('Library changed; reload the part before saving.'))
            return
        body = symbol_snapshot(library.symbols.read_bytes(), sym_data['name']).body
        dlg = PadMappingDialog(body, str(fp_path), self)
        self._library_operation_active = True
        try:
            accepted = dlg.exec_()
        finally:
            self._library_operation_active = False
        if accepted:
            _, name_changes, pin_number_changes, pad_number_changes, mode_changes = dlg.get_mapping_results()

            if pin_number_changes or name_changes or pad_number_changes or mode_changes:
                if self._save_pin_mapping(
                    config.get_library().symbols,
                    sym_data["name"],
                    fp_path,
                    pin_number_changes,
                    pad_number_changes,
                    name_changes,
                    mode_changes,
                ):
                    msg = []
                    if pin_number_changes: msg.append(tr('{p0} pin number(s) updated', p0=len(pin_number_changes)))
                    if pad_number_changes: msg.append(tr('{p0} pad number(s) updated', p0=len(pad_number_changes)))
                    if name_changes: msg.append(tr('{p0} pin name(s) updated', p0=len(name_changes)))
                    if mode_changes: msg.append(tr('{p0} pin mode(s) updated', p0=len(mode_changes)))
                    self.status_label.setText(" & ".join(msg) + ".")

                    # Refresh
                    self.list_widget.setCurrentItem(item) 
                    self.search_components()
            else:
                 self.status_label.setText(tr('No changes made.'))

    def _save_pin_mapping(self, *args):
        try:
            if self._form_base != self._editor_fingerprint():
                raise RuntimeError(tr("Library changed; reload the part before saving."))
            success = update_symbol_and_footprint_pins(*args)
            if success:
                self._form_base = self._editor_fingerprint()
                if hasattr(self.window(), "git_controller"):
                    self.window().git_controller.local_changed()
            else:
                self._pin_mapping_error(tr('Failed to update symbol pins and footprint pads.'))
            return success
        except Exception as error:
            self._pin_mapping_error(tr(str(error)), getattr(error, "details", ""))
            return False

    def _pin_mapping_error(self, message, details=""):
        self.status_label.setText(message)
        box = QMessageBox(QMessageBox.Critical, tr('Error'), message, parent=self)
        box.setTextFormat(Qt.PlainText)
        if details:
            box.setDetailedText(details)
        box.exec_()
