from apium_lib.localization import tr

import math
from typing import Optional
from PyQt5.QtWidgets import QGraphicsRectItem, QGraphicsLineItem, QGraphicsView
from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QPen, QBrush, QColor, QPainter, QFont, QPainterPath

from ..footprint_parser import PadData
from ..symbol_parser import SymbolPin

class PadItem(QGraphicsRectItem):
    """Visual representation of a footprint pad."""
    def __init__(self, pad: PadData):
        super().__init__()
        self.pad = pad
        self.edit_number = None
        self.setAcceptedMouseButtons(Qt.LeftButton)
        w, h = pad.size
        # Center the rect
        self.setRect(-w/2, -h/2, w, h)
        self.setRotation(-pad.rotation) 
        self.setPos(*pad.center)
        
        # Styles
        self.base_color = QColor("#B22222")
        if "F.Cu" not in pad.layers: 
             self.base_color = QColor(218, 165, 32, 150)
             
        self.default_brush = QBrush(self.base_color)
        self.highlight_brush = QBrush(QColor(0, 255, 0, 180)) # Green highlight
        
        self.is_highlighted = False
        
    def mousePressEvent(self, event):
        if self.edit_number:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.edit_number:
            self.edit_number()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def set_highlight(self, active: bool):
        self.is_highlighted = active
        self.update()

    def paint(self, painter, option, widget):
        brush = self.highlight_brush if self.is_highlighted else self.default_brush
        painter.setBrush(brush)
        # Use NoPen to ensure highlight is exactly pad size (no border stroke width)
        painter.setPen(Qt.NoPen)
        
        if self.pad.shape in ["circle", "oval"]:
            painter.drawEllipse(self.rect())
        else:
            painter.drawRect(self.rect())
            
        # Draw text (unrotated)
        text = str(self.pad.number)
        rect = self.rect()
        
        target_h = min(rect.width(), rect.height()) * 0.6
        if target_h < 0.1: return
        
        painter.save()
        painter.rotate(self.pad.rotation)
        
        # Use QPainterPath for resolution-independent scaling
        path = QPainterPath()
        font = QFont("Arial")
        path.addText(0, 0, font, text)
        
        b_rect = path.boundingRect()
        if b_rect.height() > 0:
            scale = target_h / b_rect.height()
            
            # Center text at (0,0) (which is pad center)
            tx = -b_rect.center().x() * scale
            ty = -b_rect.center().y() * scale
            
            painter.translate(tx, ty)
            painter.scale(scale, scale)
            
            painter.setBrush(QBrush(Qt.white))
            painter.setPen(Qt.NoPen)
            painter.drawPath(path)
            
        painter.restore()

class SymbolPinItem(QGraphicsLineItem):
    """Visual representation of a symbol pin."""
    def __init__(self, pin: SymbolPin):
        super().__init__()
        self.pin = pin
        self.edit_number = None
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setToolTip(tr('Double-click to edit the pin number'))
        
        # Calculate line end based on rotation/length
        rad = math.radians(pin.rotation)
        dx = math.cos(rad) * pin.length
        dy = -math.sin(rad) * pin.length 
        
        self.setLine(pin.x, pin.y, pin.x + dx, pin.y + dy)
        
        self.default_pen = QPen(QColor("#8B0000"), 0.25) # Dark Red, thin
        self.highlight_pen = QPen(QColor("#00FF00"), 0.5)
        
        self.is_highlighted = False
        
    def mousePressEvent(self, event):
        if self.edit_number:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.edit_number:
            self.edit_number()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def set_highlight(self, active: bool):
        self.is_highlighted = active
        self.update()
        
    def paint(self, painter, option, widget):
        pen = self.highlight_pen if self.is_highlighted else self.default_pen
        painter.setPen(pen)
        painter.drawLine(self.line())
        
        # Draw Circle at connection point
        painter.setBrush(QBrush(QColor("#8B0000")))
        r = 0.25
        painter.drawEllipse(QPointF(self.pin.x, self.pin.y), r, r)

class ZoomableView(QGraphicsView):
    """
    Graphics View with Wheel Zoom and Pan.
    """
    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag) 
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff) 
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        
    def wheelEvent(self, event):
        zoom_factor = 1.15
        if event.angleDelta().y() > 0:
            self.scale(zoom_factor, zoom_factor)
        else:
            self.scale(1/zoom_factor, 1/zoom_factor)
