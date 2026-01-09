
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import QLabel

class ClickableLabel(QLabel):
    """A QLabel that acts as a clickable link."""

    def __init__(self, text: str, url: str, parent=None):
        super().__init__(text, parent)
        self.url = url
        self.setStyleSheet("color: blue; text-decoration: underline;")
        self.setCursor(QCursor(Qt.PointingHandCursor))

    def mousePressEvent(self, event):
        import webbrowser
        webbrowser.open(self.url)
