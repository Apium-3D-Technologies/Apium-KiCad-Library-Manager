from apium_lib.localization import display_name, display_property_value, tr

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QDialogButtonBox, QSpacerItem, QSizePolicy,
    QGroupBox, QGridLayout, QPushButton, QLineEdit, QProgressBar, QFileDialog, QFormLayout
)
from PyQt5.QtCore import pyqtSignal, Qt, QSize
from .workers import SearchWorker
from ..utils import extract_lcsc_number

class ConfirmRemoveDialog(QDialog):
    """Dialog to confirm removal of a component."""
    
    def __init__(self, symbol: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Confirm Remove'))
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        
        info = QLabel(
            tr('<b>Really delete?</b><br><br><b>Name:</b> {p0}<br><b>MPN:</b> {p1}<br><b>LCSC:</b> {p2}<br>', p0=symbol['name'], p1=symbol.get('mpn', ''), p2=symbol.get('lcsc', ''))
        )
        layout.addWidget(info)
        
        # Properties
        prop_label = QLabel(tr('<b>Properties:</b>'))
        layout.addWidget(prop_label)
        
        for k, v in symbol["properties"].items():
            if k in ("ApiumPartId", "Odoo-ID"):
                continue
            layout.addWidget(QLabel(f'{display_name(k)}: {display_property_value(k, v)}'))
            
        layout.addItem(QSpacerItem(20, 20, QSizePolicy.Minimum, QSizePolicy.Expanding))
        
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

class ReferenceSelectionDialog(QDialog):
    """Dialog to select specific reference parts for geometry sources."""
    
    def __init__(self, current_refs: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Select Geometry Sources'))
        self.setMinimumWidth(400)
        layout = QGridLayout(self)
        
        layout.addWidget(QLabel(tr('Specify LCSC numbers to use as geometry sources.')), 0, 0, 1, 2)
        layout.addWidget(QLabel(tr('Leave empty to use the Target component.')), 1, 0, 1, 2)

        # Common source for parts without their own EasyEDA geometry.
        layout.addWidget(QLabel(tr('Use for all geometry:')), 2, 0)
        common_refs = {
            ref for ref in current_refs.values() if ref
        }
        common_ref = common_refs.pop() if len(common_refs) == 1 else ""
        self.edit_all = QLineEdit(common_ref)
        self.edit_all.setPlaceholderText(tr('e.g. C12345'))
        self.edit_all.setToolTip(
            tr('Use this LCSC part for Symbol, Footprint, and 3D Model')
        )
        layout.addWidget(self.edit_all, 2, 1)
        
        # Symbol
        layout.addWidget(QLabel(tr('Symbol Source:')), 3, 0)
        self.edit_symbol = QLineEdit(current_refs.get("symbol") or "")
        self.edit_symbol.setPlaceholderText(tr('Default: Target'))
        layout.addWidget(self.edit_symbol, 3, 1)
        
        # Footprint
        layout.addWidget(QLabel(tr('Footprint Source:')), 4, 0)
        self.edit_footprint = QLineEdit(current_refs.get("footprint") or "")
        self.edit_footprint.setPlaceholderText(tr('Default: Target'))
        layout.addWidget(self.edit_footprint, 4, 1)
        
        # 3D Model
        layout.addWidget(QLabel(tr('3D Model Source:')), 5, 0)
        self.edit_model = QLineEdit(current_refs.get("model") or "")
        self.edit_model.setPlaceholderText(tr('Default: Target'))
        layout.addWidget(self.edit_model, 5, 1)
        
        # Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons, 6, 0, 1, 2)
        
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        
    def get_references(self) -> dict:
        common_source = self.edit_all.text().strip()
        if common_source:
            common_source = extract_lcsc_number(common_source) or common_source
            return {
                "symbol": common_source,
                "footprint": common_source,
                "model": common_source,
            }

        return {
            "symbol": self.edit_symbol.text().strip() or None,
            "footprint": self.edit_footprint.text().strip() or None,
            "model": self.edit_model.text().strip() or None
        }


class UnitKeypadDialog(QDialog):
    """
    A keypad dialog for selecting electrical units.
    Emits unit_selected signal with the chosen unit string.
    """
    unit_selected = pyqtSignal(str)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Select Unit'))
        self._create_layout()
        
    def _create_layout(self):
        layout = QVBoxLayout(self)
        
        # Helper to create a section
        def add_section(title, units):
            group = QGroupBox(title)
            # group.setStyleSheet("font-weight: bold;") 
            # (Stylesheet handled globally usually, but titles are implicit usually)
            
            box_layout = QGridLayout(group) 
            # Use Grid to layout nicely if needed, or HBox for single row
            
            col = 0
            for unit in units:
                btn = QPushButton(unit)
                btn.setMinimumWidth(50)
                btn.setMinimumHeight(40)
                # Connect using closure to capture unit
                btn.clicked.connect(lambda checked, u=unit: self._on_btn_clicked(u))
                box_layout.addWidget(btn, 0, col)
                col += 1
                
            layout.addWidget(group)

        # Resistance (Ascending)
        add_section(tr('Resistance'), ['mΩ', "Ω", 'kΩ', 'MΩ'])
        
        # Capacitance (Ascending)
        add_section(tr('Capacitance'), ['pF', 'nF', 'µF', 'mF', 'F'])
        
        # Inductance (Ascending)
        add_section(tr('Inductance'), ['nH', 'µH', 'mH', 'H'])
        
        # Close / Cancel
        cancel_btn = QPushButton(tr('Cancel'))
        cancel_btn.clicked.connect(self.reject)
        layout.addWidget(cancel_btn)
        
    def _on_btn_clicked(self, unit):
        self.unit_selected.emit(unit)
        self.accept()


class GeometryReferenceDialog(QDialog):
    """
    Dialog to search and select a reference part for geometry updates.
    Allows searching by LCSC, JLC Link, or MPN.
    """
    
    def __init__(self, update_type: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Select Reference for {p0}', p0=display_name(update_type)))
        self.resize(520, 500) # Give enough initial height to avoid geometry warnings
        self.setMinimumSize(520, 500)
        self.update_type = update_type # symbol, footprint, model
        self.resolved_lcsc = None
        self.local_file = None
        self.worker = None

        self._create_layout()
        
    def _create_layout(self):
        layout = QVBoxLayout(self)
        
        # Instructions
        layout.addWidget(QLabel(tr('Search for a part to use as the <b>{p0}</b> source.', p0=display_name(self.update_type))))
        
        # Search Inputs Group
        search_group = QGroupBox(tr('Search Reference Part'))
        grid = QGridLayout(search_group)
        
        # LCSC
        grid.addWidget(QLabel(tr('LCSC Number:')), 0, 0)
        self.edit_lcsc = QLineEdit()
        self.edit_lcsc.setPlaceholderText("Cxxxxx")
        grid.addWidget(self.edit_lcsc, 0, 1)
        
        # MPN
        grid.addWidget(QLabel(tr('MPN / Keyword:')), 1, 0)
        self.edit_mpn = QLineEdit()
        self.edit_mpn.setPlaceholderText(tr('e.g. TXS0104EDR'))
        grid.addWidget(self.edit_mpn, 1, 1)

        # Link
        grid.addWidget(QLabel(tr('JLC Parts Link:')), 2, 0)
        self.edit_link = QLineEdit()
        self.edit_link.setPlaceholderText("https://jlcpcb.com/partdetail/...")
        grid.addWidget(self.edit_link, 2, 1)
        
        # Search Button (Spans columns)
        self.btn_search = QPushButton(tr('Search'))
        self.btn_search.clicked.connect(self._on_search)
        grid.addWidget(self.btn_search, 3, 0, 1, 2)
        
        layout.addWidget(search_group)

        # Local source alternative
        local_group = QGroupBox(tr('Or Use a Local File'))
        local_layout = QHBoxLayout(local_group)
        self.edit_local_file = QLineEdit()
        self.edit_local_file.setReadOnly(True)
        self.edit_local_file.setPlaceholderText(self._local_file_placeholder())
        self.btn_browse_local = QPushButton(tr('Browse...'))
        self.btn_browse_local.clicked.connect(self._browse_local_file)
        local_layout.addWidget(self.edit_local_file)
        local_layout.addWidget(self.btn_browse_local)
        layout.addWidget(local_group)
        
        # Results / Info Area
        self.info_group = QGroupBox(tr('Found Part Details'))
        info_layout = QVBoxLayout(self.info_group)
        self.lbl_info = QLabel(tr('No part selected.'))
        self.lbl_info.setWordWrap(True)
        info_layout.addWidget(self.lbl_info)
        layout.addWidget(self.info_group)
        self.info_group.setEnabled(False) # distinct disabled state until found
        
        # Status / Progress
        self.progress = QProgressBar()
        self.progress.setRange(0, 0) # Indeterminate
        self.progress.hide()
        layout.addWidget(self.progress)
        
        self.lbl_status = QLabel("")
        layout.addWidget(self.lbl_status)
        
        # Standard Buttons
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False) # Disabled until valid selection
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        
        # Auto-clear others logic
        self.edit_lcsc.textEdited.connect(lambda: self._clear_others(self.edit_lcsc))
        self.edit_link.textEdited.connect(lambda: self._clear_others(self.edit_link))
        self.edit_mpn.textEdited.connect(lambda: self._clear_others(self.edit_mpn))
        
        # Return key triggers search
        self.edit_lcsc.returnPressed.connect(self._on_search)
        self.edit_link.returnPressed.connect(self._on_search)
        self.edit_mpn.returnPressed.connect(self._on_search)

    def _clear_others(self, changed_widget):
        """Clear other inputs when one is edited to avoid ambiguity."""
        inputs = [self.edit_lcsc, self.edit_link, self.edit_mpn]
        for inp in inputs:
            if inp is not changed_widget:
                inp.blockSignals(True)
                inp.clear()
                inp.blockSignals(False)

        self.local_file = None
        self.edit_local_file.clear()

    def _local_file_placeholder(self):
        placeholders = {
            "symbol": tr('Select a .kicad_sym file...'),
            "footprint": tr('Select a .kicad_mod file...'),
            "model": tr('Select a .step, .stp, or .wrl file...'),
        }
        return placeholders[self.update_type]

    def _local_file_filter(self):
        filters = {
            "symbol": tr('KiCad Symbol (*.kicad_sym)'),
            "footprint": tr('KiCad Footprint (*.kicad_mod)'),
            "model": tr('3D Model (*.step *.stp *.wrl *.STEP *.STP *.WRL)'),
        }
        return filters[self.update_type]

    def _browse_local_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr('Select {p0} Source', p0=display_name(self.update_type)),
            "",
            self._local_file_filter(),
        )
        if not file_path:
            return

        self.local_file = file_path
        self.resolved_lcsc = None
        self.edit_local_file.setText(file_path)
        self.lbl_info.setText(tr('<b>Local file:</b> {p0}', p0=file_path))
        self.lbl_info.setTextFormat(Qt.RichText)
        self.info_group.setEnabled(True)
        self.lbl_status.setText(
            tr("<span style='color:green'>Local source selected.</span>")
        )
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)
        self.buttons.button(QDialogButtonBox.Ok).setFocus()

    def _get_search_input(self):
        val = self.edit_lcsc.text().strip()
        if val: return val
        
        val = self.edit_link.text().strip()
        if val: return val
        
        val = self.edit_mpn.text().strip()
        if val: return val
        
        return None

    def _on_search(self):
        raw_input = self._get_search_input()
        if not raw_input:
            self.lbl_status.setText(tr("<span style='color:red'>Please enter a search term.</span>"))
            return
            
        # Determine LCSC for worker (if already C-number or URL)
        query = raw_input
        if "http" in raw_input or "jlcpcb.com" in raw_input:
             extracted = extract_lcsc_number(raw_input)
             if extracted: query = extracted
        
        self.lbl_status.setText(tr('Searching...'))
        self.local_file = None
        self.edit_local_file.clear()
        self.progress.show()
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.lbl_info.setText(tr('Searching...'))
        self.info_group.setEnabled(False)
        self.btn_search.setEnabled(False)
        
        self.worker = SearchWorker(query)
        self.worker.finished.connect(self._on_search_complete)
        self.worker.error.connect(self._on_search_error)
        self.worker.start()
        
    def _on_search_complete(self, lcsc, part_info, validation):
        self.progress.hide()
        self.btn_search.setEnabled(True)
        
        if not lcsc or not part_info or not part_info.get("mpn"):
             self.lbl_status.setText(tr("<span style='color:red'>Part not found.</span>"))
             self.lbl_info.setText(tr('No part found.'))
             return

        self.resolved_lcsc = lcsc
        self.local_file = None
        self.info_group.setEnabled(True)
        
        # Display Info
        info_text = (
            tr('<b>LCSC:</b> {p0}<br><b>MPN:</b> {p1}<br><b>Mfr:</b> {p2}<br><b>Desc:</b> {p3}<br>', p0=lcsc, p1=part_info.get('mpn'), p2=part_info.get('manufacturer'), p3=part_info.get('description'))
        )
        
        self.lbl_info.setText(info_text)
        self.lbl_info.setTextFormat(Qt.RichText)
        
        self.lbl_status.setText(tr("<span style='color:green'>Part found. Verify details above.</span>"))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)
        self.buttons.button(QDialogButtonBox.Ok).setFocus()

    def _on_search_error(self, err_msg):
        self.progress.hide()
        self.btn_search.setEnabled(True)
        self.lbl_status.setText(tr("<span style='color:red'>Error: {p0}</span>", p0=err_msg))
        self.lbl_info.setText(tr('Search failed.'))

    def get_lcsc(self):
        return self.resolved_lcsc

    def get_local_file(self):
        return self.local_file

class ManualImportDialog(QDialog):
    """
    Dialog for manual part import.
    Allows selection of .kicad_sym, .kicad_mod, and .step files.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Manual Part Import'))
        self.resize(500, 500)
        self.setMinimumSize(500, 500)
        self._create_layout()
        
    def _create_layout(self):
        layout = QVBoxLayout(self)
        
        # Files Group
        files_group = QGroupBox(tr('Files'))
        self.files_layout = QGridLayout(files_group)
        
        self.edit_sym = QLineEdit()
        self.edit_sym.setPlaceholderText(tr('Select .kicad_sym file...'))
        self.btn_sym = QPushButton(tr('browse'))
        self.btn_sym.clicked.connect(lambda: self._browse_file(self.edit_sym, tr('KiCad Symbol (*.kicad_sym)')))
        
        self.edit_fp = QLineEdit()
        self.edit_fp.setPlaceholderText(tr('Select .kicad_mod file...'))
        self.btn_fp = QPushButton(tr('browse'))
        self.btn_fp.clicked.connect(lambda: self._browse_file(self.edit_fp, tr('KiCad Footprint (*.kicad_mod)')))
        
        self.edit_model = QLineEdit()
        self.edit_model.setPlaceholderText(tr('Select .step file...'))
        self.btn_model = QPushButton(tr('browse'))
        self.btn_model.clicked.connect(lambda: self._browse_file(self.edit_model, tr('3D Model (*.step *.stp)')))
        
        self.files_layout.addWidget(QLabel(tr('Symbol:')), 0, 0)
        self.files_layout.addWidget(self.edit_sym, 0, 1)
        self.files_layout.addWidget(self.btn_sym, 0, 2)
        
        self.files_layout.addWidget(QLabel(tr('Footprint:')), 1, 0)
        self.files_layout.addWidget(self.edit_fp, 1, 1)
        self.files_layout.addWidget(self.btn_fp, 1, 2)
        
        self.files_layout.addWidget(QLabel(tr('3D Model:')), 2, 0)
        self.files_layout.addWidget(self.edit_model, 2, 1)
        self.files_layout.addWidget(self.btn_model, 2, 2)
        
        layout.addWidget(files_group)
        
        # Metadata Group
        meta_group = QGroupBox(tr('Part Metadata'))
        form_layout = QFormLayout(meta_group)
        
        self.edit_mpn = QLineEdit()
        self.edit_mfr = QLineEdit()
        self.edit_desc = QLineEdit()
        self.edit_ref = QLineEdit("U")
        
        form_layout.addRow(tr('MPN:'), self.edit_mpn)
        form_layout.addRow(tr('Manufacturer:'), self.edit_mfr)
        form_layout.addRow(tr('Description:'), self.edit_desc)
        form_layout.addRow(tr('Reference:'), self.edit_ref)
        
        layout.addWidget(meta_group)
        
        # Buttons
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        
        layout.addWidget(self.buttons)
        
        # Validation checks on change
        self.edit_sym.textChanged.connect(self._validate)
        self.edit_fp.textChanged.connect(self._validate)
        self.edit_mpn.textChanged.connect(self._validate)
        
    def _browse_file(self, line_edit, filter_str):
        path, _ = QFileDialog.getOpenFileName(self, tr('Select File'), "", filter_str)
        if path:
            line_edit.setText(path)
            
    def _validate(self):
        valid = (
            bool(self.edit_sym.text().strip()) and 
            bool(self.edit_fp.text().strip()) and 
            bool(self.edit_mpn.text().strip())
        )
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(valid)
        
    def get_data(self):
        return {
            "symbol": self.edit_sym.text().strip(),
            "footprint": self.edit_fp.text().strip(),
            "model": self.edit_model.text().strip(),
            "metadata": {
                "MPN": self.edit_mpn.text().strip(),
                "Manufacturer": self.edit_mfr.text().strip(),
                "Description": self.edit_desc.text().strip(),
                "Reference": self.edit_ref.text().strip()
            }
        }
