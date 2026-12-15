from apium_lib.localization import display_name, tr


from PyQt5.QtCore import QModelIndex, Qt, QTimer, QSignalBlocker
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton,
    QScrollArea, QMessageBox, QFormLayout, QGroupBox,
    QDoubleSpinBox, QTextEdit, QComboBox, QCheckBox, QSizePolicy,
    QDialog, QInputDialog, QGridLayout
)

from ... import config
from ...library_ops import (
    save_part, get_3d_model_transform, local_footprint_path,
    update_symbol_and_footprint_pins,
)
from ...lcsc_api import fetch_part_info, fetch_jlcpcb_status
from ..mapping_dialog import PadMappingDialog
from ..pin_mode_dialog import PinModeMatchingDialog
from ...pin_modes import symbol_snapshot
from ..dialogs import GeometryReferenceDialog
from ..workers import UpdateGeometryWorker
from ...search import library_index
from ..result_widget import ComponentView
from ..ai_tasks import BackgroundTask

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
        self.list_widget = ComponentView()
        self.list_widget.before_change = self._confirm_draft
        self.list_widget.has_draft = self.has_draft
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

    def has_draft(self):
        return (self.list_widget.currentItem() is not None
                and getattr(self, "_form_saved_values", None) is not None
                and self._form_saved_values != self.form_values())

    def _confirm_draft(self):
        return not self.has_draft() or self.window()._confirm_draft()

    def load_exact_part(self, symbol_name):
        """Use the symbol identity, never a fuzzy MPN match."""
        if not self._confirm_draft():
            return False
        self._search_timer.stop()
        with QSignalBlocker(self.search_field):
            self.search_field.setText(symbol_name)
        self.search_btn.setEnabled(True)
        try:
            snapshot = library_index(config.get_library().symbols)
        except (OSError, ValueError) as error:
            self.status_label.setText(str(error))
            return False
        self.list_widget.setCurrentItem(None)
        self.list_widget.model().replace(snapshot, symbol_name, symbol_name)
        if not self.list_widget.count():
            self.status_label.setText(tr('Imported symbol could not be found in its library.'))
            return False
        self.list_widget.setCurrentRow(0)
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
        self.edit_footprint.textChanged.connect(self._footprint_changed)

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
        
        name = item.data(Qt.UserRole)["name"]
        if not self._confirm_draft():
            return
        if not self.list_widget.currentItem() and not self.load_exact_part(name):
            return
        sym_data = self.list_widget.currentItem().data(Qt.UserRole)
        target_name = sym_data["name"]
        target_lcsc = sym_data["lcsc"]
        if update_type != "symbol" and not self._confirm_shared():
            return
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

        if self._form_base != self._editor_fingerprint():
            self.status_label.setText(tr("Library changed; reload the part before saving."))
            return
        self._search_timer.stop()
        self.list_widget.setEnabled(False)
        self.search_field.setEnabled(False)
        self.search_btn.setEnabled(False)
        self.search_clear_btn.setEnabled(False)
        self.search_unit_btn.setEnabled(False)
        self.auto_search_switch.setEnabled(False)
        source_label = local_file if local_file else ref_lcsc
        self.status_label.setText(tr('Updating {p0} from {p1}...', p0=display_name(update_type), p1=source_label))
        self.editor_container.setEnabled(False)
        
        self.worker = UpdateGeometryWorker(
            target_name,
            target_lcsc,
            ref_lcsc,
            update_type,
            sym_data["properties"],
            local_file, self._form_base,
        )
        self.worker.finished.connect(lambda s, m: self._on_geometry_update_finished(s, m, target_name))
        self.worker.start()

    def _on_geometry_update_finished(self, success, message, target_name):
        # Resolve callers passing the selected item before a dialog or refresh
        # can invalidate it. Workers already capture the name at launch.
        if isinstance(target_name, QModelIndex):
            target_name = target_name.data(Qt.UserRole)["name"]
        self.editor_container.setEnabled(True)
        for widget in (self.list_widget, self.search_field, self.search_clear_btn,
                       self.search_unit_btn, self.auto_search_switch):
            widget.setEnabled(True)
        self._on_input_change()
        if success:
            if hasattr(self.window(), "git_controller"):
                self.window().git_controller.local_changed()
            self.status_label.setText(tr('Success: {p0}', p0=message))
            QMessageBox.information(self, tr('Success'), message)
            
            self.load_exact_part(target_name)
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
        
        if not self._confirm_draft():
            with QSignalBlocker(self.search_field):
                self.search_field.setText(self.list_widget.model().query or "")
            self._on_input_change()
            return
        try:
            snapshot = library_index(config.get_library().symbols)
        except (OSError, ValueError) as error:
            self.status_label.setText(str(error))
            return
        self.list_widget.setCurrentItem(None)
        self.list_widget.model().replace(snapshot, query)
        self.show_result_count()

    def show_result_count(self):
        model = self.list_widget.model()
        count = len(model.rows)
        duplicates = sum(model.duplicates[row["name"]] for row in model.rows)
        if not count:
            self.status_label.setText(tr('No components found.'))
        elif duplicates:
            self.status_label.setText(tr('{p0} component(s) found - {p1} duplicate(s).', p0=count, p1=duplicates))
        else:
            self.status_label.setText(tr('{p0} component(s) found.', p0=count))

    def _clear_form(self):
        self._selection_version += 1
        self._form_saved_values = None
        self._form_footprint = ""
        self._model_available = False
        self._unit_origin = None
        self.fetch_jlc_btn.setEnabled(False)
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
        self.current_search_value = props.get("Search")
        try:
            self._form_base = self._editor_fingerprint()
            snapshot = self.list_widget.model().snapshot
            if (snapshot.path != config.get_library().symbols.resolve()
                    or self._form_base[1] != snapshot.digest):
                self._form_base = None
                self.search_btn.setEnabled(True)
                self.status_label.setText(tr("Library changed; reload the part before saving."))
                return
        except (ValueError, OSError) as error:
            self.status_label.setText(str(error))
            return
        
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
        self.edit_desc.setPlainText(props.get("Description", ""))
        self.edit_mfr.setText(props.get("Manufacturer", ""))

        # Load FT Rotation Offset
        ft_rot = props.get("FT Rotation Offset", "0")
        try:
            self._jlc_rotation_value = float(ft_rot)
        except (ValueError, TypeError):
            self._jlc_rotation_value = 0
        self.btn_jlc_rot.setEnabled(True)

        self._set_unit_mode("mm", convert_values=False)
        try:
            transform = get_3d_model_transform(self._form_footprint)
        except (OSError, ValueError, StopIteration) as error:
            self.status_label.setText(str(error))
            return
        self._model_available = transform["available"]
        for spin, axis in zip(self.off_spins + self.rot_spins, ("x", "y", "z", "rot_x", "rot_y", "rot_z")):
            spin.setValue(transform[axis])
        self._unit_origin = None
        self._original_transform = self._transform()
        self._footprint_changed()

        self.save_btn.setEnabled(True)
        self.add_unit_btn.setEnabled(True)
        self.fetch_mfr_btn.setEnabled(True)
        self.fetch_jlc_btn.setEnabled(True)
        self.fetch_mpn_btn.setEnabled(True)
        self.fetch_pkg_btn.setEnabled(True)
        self.fetch_ds_btn.setEnabled(True)
        self.remap_btn.setEnabled(True)
        self.edit_jlc.setEnabled(True)
        self.btn_ref_sym.setEnabled(True)
        self.btn_ref_fp.setEnabled(True)
        self.btn_ref_3d.setEnabled(True)
        self._form_saved_values = self.form_values()
        self._original_properties = self._property_values()

    def _footprint_changed(self):
        enabled = self._model_available and self.edit_footprint.text().strip() == self._form_footprint
        for spin in self.off_spins + self.rot_spins:
            spin.setEnabled(enabled)
        self.btn_use_mm.setEnabled(enabled and self.unit_mode == "inch")
        self.btn_use_inch.setEnabled(enabled and self.unit_mode == "mm")

    def _confirm_shared(self):
        model = self.list_widget.model()
        users = [r["name"] for r in model.snapshot.rows
                 if r["properties"].get("Footprint") == self._form_footprint]
        return len(users) < 2 or QMessageBox.question(
            self, tr("Footprint"), tr("This footprint is shared by {parts}. Change it for all of them?",
                                      parts=", ".join(users)), QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No) == QMessageBox.Yes

    def _transform(self):
        scale = 25.4 if self.unit_mode == "inch" else 1.0
        values = {}
        for i, key in enumerate(("x", "y", "z")):
            value = self.off_spins[i].value()
            if self._unit_origin and value == self._unit_origin[key][0]:
                values[key] = self._unit_origin[key][1]
            else:
                values[key] = value * scale
        for key, spin in zip(("rot_x", "rot_y", "rot_z"), self.rot_spins):
            values[key] = spin.value()
        return values

    def _editor_fingerprint(self, library=None, footprint_name=None):
        """Guard editor inputs without reading unrelated assets or models."""
        from ...library_transactions import file_hash
        library = library or config.get_library()
        name = self._form_footprint if footprint_name is None else footprint_name
        path = local_footprint_path(library, name)
        return (str(library.root), file_hash(library.symbols), str(path) if path else None,
                file_hash(path) if path and path.is_file() else None)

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

    def _set_unit_mode(self, mode, convert_values=True):
        if mode == self.unit_mode and convert_values:
            return
        # A display-only unit change must not round or dirty the saved offsets.
        original = self._transform() if convert_values else None
        self.unit_mode = mode
        self._unit_origin = {}
        for axis, spin in zip(("x", "y", "z"), self.off_spins):
            with QSignalBlocker(spin):
                if original:
                    spin.setValue(original[axis] / (25.4 if mode == "inch" else 1))
                    self._unit_origin[axis] = (spin.value(), original[axis])
                spin.setSuffix(" in" if mode == "inch" else " mm")
        self._footprint_changed()

    def form_values(self):
        from PyQt5.QtWidgets import QLineEdit, QComboBox
        names = ("edit_mpn", "edit_jlc", "edit_ref", "edit_value", "edit_footprint",
                 "edit_package", "edit_datasheet", "edit_mfr", "edit_desc")
        values = []
        for name in names:
            widget = getattr(self, name)
            values.append(widget.text() if isinstance(widget, QLineEdit) else
                          widget.currentData() if isinstance(widget, QComboBox) else widget.toPlainText())
        values.extend(self._transform().values())
        values.extend((self.current_search_value, self._jlc_rotation_value))
        return tuple(values)

    def _property_values(self):
        return {
            "MPN": self.edit_mpn.text().strip(),
            "JLC-Avbl": self.edit_jlc.currentData(),
            "Reference": self.edit_ref.text().strip(),
            "Value": self.edit_value.text().strip(),
            "Footprint": self.edit_footprint.text().strip(),
            "Package": self.edit_package.text().strip(),
            "Datasheet": self.edit_datasheet.text().strip(),
            "Manufacturer": self.edit_mfr.text().strip(),
            "Description": self.edit_desc.toPlainText().strip(),
            "FT Rotation Offset": f"{self._jlc_rotation_value:g}",
        }

    def _save_changes(self):
        item = self.list_widget.currentItem()
        if not item or not self._form_base or self._form_saved_values is None:
            return

        sym_data = item.data(Qt.UserRole)
        sym_name = sym_data["name"]
        # Never write fallback display values or silently normalize unrelated properties.
        fields = self._property_values()
        new_props = {k: v for k, v in fields.items() if v != self._original_properties[k]}
        if "MPN" in new_props:
            new_props["Part-Nr."] = new_props["MPN"]
        if self.current_search_value != sym_data["properties"].get("Search"):
            new_props["Search"] = self.current_search_value or ""

        transform = None
        if self._model_available and self._form_footprint == fields["Footprint"]:
            transform = {key: value for key, value in self._transform().items()
                         if value != self._original_transform[key]} or None
            if transform:
                if not self._confirm_shared():
                    return
                new_props["Footprint"] = self._form_footprint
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
                    if not save_part(sym_name, new_props, transform, baseline):
                        raise RuntimeError(tr("Failed to save part; previous files were preserved."))
                    return library_index(library.symbols)
            self._library_operation_active = True
            try:
                dialog = OperationDialog(tr("Save Changes"),operation,self)
                dialog.exec_()
                if not dialog.successful:
                    return
            finally:
                self._library_operation_active = False
            self._reload_selected(sym_name, dialog.result_value)
            self.status_label.setText(tr('Saved successfully.'))
        except Exception as error:
            QMessageBox.critical(self, tr('Error'), tr(str(error)))
            return
        if hasattr(self.window(), "git_controller"):
            self.window().git_controller.local_changed()

    def _reload_selected(self, name, snapshot=None, keep_form=False):
        snapshot = snapshot or library_index(config.get_library().symbols)
        model = self.list_widget.model()
        with QSignalBlocker(self.list_widget.selectionModel()):
            model.replace(snapshot, model.query or "", model.exact)
            index = self.list_widget.find_name(name)
            if not index.isValid():
                model.replace(snapshot, name, name)
                with QSignalBlocker(self.search_field):
                    self.search_field.setText(name)
                index = self.list_widget.find_name(name)
            self.list_widget.setCurrentIndex(index)
        if keep_form and index.isValid():
            self._form_base = self._editor_fingerprint()
        else:
            self._on_select_component(index if index.isValid() else None, None)

    def _show_search_editor(self):
        """Open dialog to edit Search terms manually."""
        item = self.list_widget.currentItem()
        if not item: return

        # Get current value (either from loaded prop or fallback generation)
        if self.current_search_value is not None:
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
                self._reload_selected(snapshot.name, keep_form=True)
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
        
        if footprint_name != self._form_footprint:
            self.status_label.setText(tr("Save or discard your part changes before continuing."))
            return
        fp_path = local_footprint_path(config.get_library(), footprint_name)
        if not fp_path or not fp_path.is_file():
            QMessageBox.warning(self, tr('Error'), tr('Footprint file not found:\n{p0}', p0=footprint_name))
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
                if pad_number_changes and not self._confirm_shared():
                    return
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

                    self._reload_selected(sym_data["name"], keep_form=True)
            else:
                 self.status_label.setText(tr('No changes made.'))

    def _save_pin_mapping(self, *args):
        try:
            if self._form_base != self._editor_fingerprint():
                raise RuntimeError(tr("Library changed; reload the part before saving."))
            from ..git_dialogs import OperationDialog
            library = config.get_library()
            baseline = self._form_base

            def operation():
                try:
                    with config.library_scope(library):
                        success = update_symbol_and_footprint_pins(*args, expected_editor=baseline)
                        if success:
                            library_index(library.symbols)
                        return success
                except Exception as error:
                    return error

            self._library_operation_active = True
            try:
                dialog = OperationDialog(tr("Save Changes"), operation, self)
                dialog.exec_()
                success = dialog.result_value
                if isinstance(success, Exception):
                    raise success
            finally:
                self._library_operation_active = False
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
