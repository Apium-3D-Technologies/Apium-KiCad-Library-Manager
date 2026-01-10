from PyQt5.QtWidgets import QWidget, QHBoxLayout, QLabel
from PyQt5.QtCore import Qt, QSize

class ClickableLabel(QLabel):
    def __init__(self, text, url=None, parent=None):
        super().__init__(text, parent)
        self.url = url
        if url:
             self.setCursor(Qt.PointingHandCursor)
        self.setOpenExternalLinks(True)

    def mousePressEvent(self, event):
        if self.url:
             # Let default handler open link
             super().mousePressEvent(event)
        else:
             # Propagate to parent (if needed)
             super().mousePressEvent(event)

class SearchResultWidget(QWidget):
    """
    Custom widget for list items to support clickable links.
    Format: Text [Link]
    """
    def __init__(self, display_text: str, lcsc: str, parent_item, list_widget):
        super().__init__()
        self.parent_item = parent_item
        self.list_widget = list_widget
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 0, 5, 0)
        layout.setSpacing(10)
        
        # Main text (MPN - [LCSC])
        self.text_label = QLabel(display_text)
        self.text_label.setStyleSheet("background: transparent;")
        
        # Link Label
        url = f"https://jlcpcb.com/partdetail/{lcsc}"
        self.link_label = QLabel(f"<a href='{url}' style='color: #4a90e2; font-weight: bold; text-decoration: underline;'>Open JLC Parts</a>")
        self.link_label.setOpenExternalLinks(True)
        self.link_label.setStyleSheet("background: transparent;")
        
        layout.addWidget(self.text_label)
        layout.addWidget(self.link_label)
        layout.addStretch()
        
        # To handle selection when clicking on the widget (but not the link)
        self.text_label.mousePressEvent = self._select_item

    def _select_item(self, event):
        self.list_widget.setCurrentItem(self.parent_item)
        
    def mousePressEvent(self, event):
        self.list_widget.setCurrentItem(self.parent_item)
        super().mousePressEvent(event)
