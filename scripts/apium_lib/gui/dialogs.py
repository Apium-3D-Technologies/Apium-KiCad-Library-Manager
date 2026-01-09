
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QDialogButtonBox, QSpacerItem, QSizePolicy
)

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
