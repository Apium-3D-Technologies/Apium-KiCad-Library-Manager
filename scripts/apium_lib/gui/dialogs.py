
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QDialogButtonBox, QSpacerItem, QSizePolicy,
    QGroupBox, QGridLayout, QPushButton, QLineEdit
)
from PyQt5.QtCore import pyqtSignal

class ConfirmRemoveDialog(QDialog):
    """Dialog to confirm removal of a component."""
    
    def __init__(self, symbol: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Confirm Remove")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        
        info = QLabel(
            f"<b>Really delete?</b><br><br>"
            f"<b>Name:</b> {symbol['name']}<br>"
            f"<b>MPN:</b> {symbol.get('mpn', '')}<br>"
            f"<b>LCSC:</b> {symbol.get('lcsc', '')}<br>"
        )
        layout.addWidget(info)
        
        # Properties
        prop_label = QLabel("<b>Properties:</b>")
        layout.addWidget(prop_label)
        
        for k, v in symbol["properties"].items():
            layout.addWidget(QLabel(f"{k}: {v}"))
            
        layout.addItem(QSpacerItem(20, 20, QSizePolicy.Minimum, QSizePolicy.Expanding))
        
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

class ReferenceSelectionDialog(QDialog):
    """Dialog to select specific reference parts for geometry sources."""
    
    def __init__(self, current_refs: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select Geometry Sources")
        self.setMinimumWidth(400)
        layout = QGridLayout(self)
        
        layout.addWidget(QLabel("Specify LCSC numbers to use as geometry sources."), 0, 0, 1, 2)
        layout.addWidget(QLabel("Leave empty to use the Target component."), 1, 0, 1, 2)
        
        # Symbol
        layout.addWidget(QLabel("Symbol Source:"), 2, 0)
        self.edit_symbol = QLineEdit(current_refs.get("symbol") or "")
        self.edit_symbol.setPlaceholderText("Default: Target")
        layout.addWidget(self.edit_symbol, 2, 1)
        
        # Footprint
        layout.addWidget(QLabel("Footprint Source:"), 3, 0)
        self.edit_footprint = QLineEdit(current_refs.get("footprint") or "")
        self.edit_footprint.setPlaceholderText("Default: Target")
        layout.addWidget(self.edit_footprint, 3, 1)
        
        # 3D Model
        layout.addWidget(QLabel("3D Model Source:"), 4, 0)
        self.edit_model = QLineEdit(current_refs.get("model") or "")
        self.edit_model.setPlaceholderText("Default: Target")
        layout.addWidget(self.edit_model, 4, 1)
        
        # Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons, 5, 0, 1, 2)
        
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        
    def get_references(self) -> dict:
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
        self.setWindowTitle("Select Unit")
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
        add_section("Resistance", ["mΩ", "Ω", "kΩ", "MΩ"])
        
        # Capacitance (Ascending)
        add_section("Capacitance", ["pF", "nF", "µF", "uF", "mF"])
        
        # Inductance (Ascending)
        add_section("Inductance", ["nH", "µH", "mH", "H"])
        
        # Close / Cancel
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        layout.addWidget(cancel_btn)
        
    def _on_btn_clicked(self, unit):
        self.unit_selected.emit(unit)
        self.accept()
