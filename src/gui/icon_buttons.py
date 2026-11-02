"""Shared neutral icons that reveal their original SVG colors on hover."""
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import QPushButton


class HighlightIconMixin:
    def set_source_icon(self, path):
        source = QIcon(str(path))
        self.original_icon = QIcon()
        self.neutral_icon = QIcon()
        for size in (16, 24, 32, 48, 64):
            original = source.pixmap(size, size)
            neutral = QPixmap(original)
            if not neutral.isNull():
                painter = QPainter(neutral)
                painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
                painter.fillRect(neutral.rect(), QColor("#909090"))
                painter.end()
            for mode in (QIcon.Normal, QIcon.Active, QIcon.Disabled):
                self.original_icon.addPixmap(original, mode)
                self.neutral_icon.addPixmap(neutral, mode)
        self.setIcon(self.neutral_icon)

    def enterEvent(self, event):
        if hasattr(self, "original_icon"):
            self.setIcon(self.original_icon)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if hasattr(self, "neutral_icon"):
            self.setIcon(self.neutral_icon)
        super().leaveEvent(event)


class HighlightPushButton(HighlightIconMixin, QPushButton):
    pass
