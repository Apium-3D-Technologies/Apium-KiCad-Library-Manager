"""Visual review of the exact snapshots attached to an external-change decision."""
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QBrush, QFont, QPainterPath, QPen, QTransform
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                            QPushButton, QSplitter, QGraphicsScene, QTableWidget,
                            QTableWidgetItem, QHeaderView, QAbstractItemView)

from ..change_review import analyze_document, child
from ..localization import tr
from ..symbol_parser import SymbolParser
from .conflict_dialog import ComparisonView
from .footprint_graphics import add_footprint_graphics
from .graphics_items import SymbolPinItem


def translated_label(value):
    # Translate known labels while keeping file names, numbers and KiCad data literal.
    return " · ".join(tr(part) if index == 0 else part
                      for index, part in enumerate(value.split(" · ", 1)))


def placeholder(scene, text):
    item = scene.addText(text)
    item.setDefaultTextColor(QColor("#eeeeee"))
    item.setScale(0.05)  # Match native millimetres rather than Qt font pixels.


def _pad(scene, node, color):
    at, size = child(node, "at"), child(node, "size")
    w, h = float(size.value()), float(size.value(2))
    shape = node.value(3)
    path = QPainterPath()
    if shape == "circle":
        path.addEllipse(-w / 2, -h / 2, w, h)
    elif shape in ("oval", "roundrect"):
        ratio = child(node, "roundrect_rratio")
        radius = min(w, h) * (float(ratio.value()) if ratio else 0.25) if shape == "roundrect" else min(w, h) / 2
        path.addRoundedRect(-w / 2, -h / 2, w, h, radius, radius)
    else:
        path.addRect(-w / 2, -h / 2, w, h)
    drill = child(node, "drill")
    if drill:
        hole = QPainterPath()
        oval = drill.value() == "oval"
        dx = float(drill.value(2) if oval else drill.value())
        dy = float(drill.value(3)) if oval else dx
        offset = child(drill, "offset")
        ox, oy = (float(offset.value()), float(offset.value(2))) if offset else (0, 0)
        hole.addRoundedRect(ox - dx / 2, oy - dy / 2, dx, dy, min(dx, dy) / 2, min(dx, dy) / 2)
        path.addPath(hole)
        path.setFillRule(Qt.OddEvenFill)
    pen = QPen(color, 0.08) if node.value(2) == "np_thru_hole" else QPen(Qt.NoPen)
    item = scene.addPath(path, pen, QBrush(color))
    item.setPos(float(at.value()), float(at.value(2)))
    rotation = float(at.value(3) or 0)
    item.setRotation(-rotation)
    item.setData(1, node.start)
    item.setAcceptedMouseButtons(Qt.NoButton)
    if node.value() and node.value(2) != "np_thru_hole":
        label = scene.addSimpleText(node.value(), QFont("Arial", 10))
        label.setBrush(QColor("white"))
        bounds = label.boundingRect()
        scale = min(w, h) * 0.55 / max(bounds.height(), 1)
        label.setScale(scale)
        label.setPos(item.pos().x() - bounds.center().x() * scale,
                     item.pos().y() - bounds.center().y() * scale)
        label.setZValue(2)
        label.setAcceptedMouseButtons(Qt.NoButton)
    return shape not in ("rect", "circle", "oval", "roundrect") or child(node, "chamfer") is not None


def draw_footprint(scene, text, root, changed, tint):
    if root is None:
        return False
    graphics = add_footprint_graphics(scene, text)
    rendered = {item.data(1) for item in graphics}
    unsupported = False
    for item in scene.items():
        if item.data(1) in changed:
            if hasattr(item, "pen"):
                pen = item.pen()
                pen.setColor(tint)
                item.setPen(pen)
            if hasattr(item, "brush") and item.brush().style() != Qt.NoBrush:
                item.setBrush(QBrush(tint))
    for node in root.children:
        if node.kind in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve") and node.start not in rendered:
            unsupported = True
        if node.kind == "pad":
            try:
                layers = child(node, "layers")
                base = QColor("#B55346" if layers and "F.Cu" in [a[0] for a in layers.atoms] else "#b99736")
                if node.value(2) == "np_thru_hole":
                    base = QColor("#aaaaaa")
                unsupported |= _pad(scene, node, tint if node.start in changed else base)
            except (ValueError, AttributeError, ZeroDivisionError):
                unsupported = True
        elif node.kind.startswith("fp_") and node.kind not in (
                "fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve", "fp_text"):
            unsupported = True
        elif node.kind == "model":
            unsupported = True
    return unsupported


def draw_symbol(scene, text, other, tint):
    data = SymbolParser(text).parse().for_scene()
    peer = SymbolParser(other or "").parse().for_scene()
    for pin in data.pins:
        item = SymbolPinItem(pin)
        if pin not in peer.pins:
            item.default_pen = QPen(tint, 0.3)
        scene.addItem(item)
        label = scene.addSimpleText(pin.number)
        label.setBrush(tint if pin not in peer.pins else QColor("#eeeeee"))
        label.setScale(0.05)
        label.setPos(pin.x, pin.y - 1)
    for rect in data.rectangles:
        x, y = rect.start; ex, ey = rect.end
        scene.addRect(min(x, ex), min(y, ey), abs(ex - x), abs(ey - y),
                      QPen(tint if rect not in peer.rectangles else QColor("#aaaaaa"), 0.2))
    for circle in data.circles:
        x, y = circle.center; r = circle.radius
        scene.addEllipse(x - r, y - r, 2 * r, 2 * r,
                         QPen(tint if circle not in peer.circles else QColor("#aaaaaa"), 0.2))
    for line in data.lines:
        path = QPainterPath()
        if line.points:
            path.moveTo(*line.points[0])
            for point in line.points[1:]:
                path.lineTo(*point)
        scene.addPath(path, QPen(tint if line not in peer.lines else QColor("#aaaaaa"), 0.2))


class VisualChangeReview(QWidget):
    def __init__(self, documents, parent=None):
        super().__init__(parent)
        self.documents = tuple(documents)
        self.cache = {}
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.files = QComboBox()
        self.files.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.files.setMinimumContentsLength(25)
        for document in self.documents:
            self.files.addItem(document.path)
        controls.addWidget(self.files, 1)
        self.symbols = QComboBox()
        self.symbols.hide()
        controls.addWidget(self.symbols)
        reset = QPushButton(tr("Reset View"))
        reset.clicked.connect(self.fit_views)
        controls.addWidget(reset)
        layout.addLayout(controls)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        splitter = QSplitter(Qt.Vertical)
        previews = QWidget()
        pair = QHBoxLayout(previews)
        pair.setContentsMargins(0, 0, 0, 0)
        self.views = []
        for title in (tr("Before (last commit)"), tr("After (working copy)")):
            column = QVBoxLayout()
            heading = QLabel(title)
            column.addWidget(heading)
            scene = QGraphicsScene(self)
            scene.setBackgroundBrush(QColor("#282c32"))
            view = ComparisonView(scene)
            view.setMinimumHeight(180)
            column.addWidget(view)
            self.views.append(view)
            pair.addLayout(column)
        self.views[0].peer, self.views[1].peer = self.views[1], self.views[0]
        splitter.addWidget(previews)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("Element"), tr("Changed property"),
                                             tr("Before (last commit)"), tr("After (working copy)")])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setWordWrap(True)
        splitter.addWidget(self.table)
        splitter.setSizes([380, 220])
        layout.addWidget(splitter, 1)
        self.note = QLabel(tr("Changed geometry: red before, green after. Zoom and pan are synchronized."))
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.unsupported = QLabel(tr("Some geometry or 3D models are not shown in the 2D preview. Review their changed values and the full diff."))
        self.unsupported.setWordWrap(True)
        layout.addWidget(self.unsupported)
        self.files.currentIndexChanged.connect(self.select_document)
        self.symbols.currentIndexChanged.connect(self.draw_previews)
        if self.documents:
            self.select_document(0)

    def select_document(self, index):
        if index < 0:
            return
        document = self.documents[index]
        if index not in self.cache:
            self.cache[index] = analyze_document(document)
        self.analysis = self.cache[index]
        changes = self.analysis
        self.summary.setText(tr("{count} changed value(s)", count=len(changes.rows)) if changes.rows else
                             tr("No content changes; only formatting or generated metadata differs."))
        if changes.invalid:
            self.summary.setText(tr("This file could not be fully analyzed. Review the full diff."))
        if document.before is None:
            self.summary.setText(tr("Added file") + " · " + self.summary.text())
        elif document.after is None:
            self.summary.setText(tr("Removed file") + " · " + self.summary.text())
        self.table.setRowCount(len(changes.rows))
        for row, value in enumerate(changes.rows):
            for col, text in enumerate((translated_label(value.element),
                                        "/".join(translated_label(p) for p in value.field.split("/")),
                                        translated_label(value.before) if value.field == "Element type" else value.before,
                                        translated_label(value.after) if value.field == "Element type" else value.after)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(row, col, item)
        self.table.resizeRowsToContents()
        self.symbols.blockSignals(True)
        self.symbols.clear()
        for root in (changes.before_root, changes.after_root):
            if root and root.kind == "kicad_symbol_lib":
                for node in root.children:
                    if node.kind == "symbol" and self.symbols.findText(node.value()) < 0:
                        self.symbols.addItem(node.value())
        self.symbols.setVisible(self.symbols.count() > 0)
        self.symbols.blockSignals(False)
        self.draw_previews()

    def draw_previews(self):
        index = self.files.currentIndex()
        if index < 0:
            return
        document, changes = self.documents[index], self.analysis
        texts = [document.before, document.after]
        roots = [changes.before_root, changes.after_root]
        is_symbol = self.symbols.count() > 0
        if is_symbol:
            texts = [next((text[n.start:n.end] for n in root.children
                           if n.kind == "symbol" and n.value() == self.symbols.currentText()), None)
                     if text and root else None for text, root in zip(texts, roots)]
        unsupported = changes.invalid
        for side, view in enumerate(self.views):
            scene = view.scene()
            scene.clear()
            text, root = texts[side], roots[side]
            tint = QColor("#ff796b" if side == 0 else "#63dfac")
            try:
                if text is None:
                    placeholder(scene, tr("File not present"))
                elif is_symbol:
                    draw_symbol(scene, text, texts[1 - side], tint)
                elif root and root.kind in ("footprint", "module"):
                    unsupported |= draw_footprint(scene, text, root,
                                                  changes.before_changed if side == 0 else changes.after_changed, tint)
                else:
                    placeholder(scene, tr("Preview unavailable; review the changed values and full diff."))
            except (ValueError, AttributeError, IndexError, ArithmeticError):
                unsupported = True
                scene.clear()
                placeholder(scene, tr("Preview unavailable; review the changed values and full diff."))
        self.unsupported.setVisible(unsupported)
        QTimer.singleShot(0, self.fit_views)

    def fit_views(self):
        bounds = self.views[0].scene().itemsBoundingRect().united(self.views[1].scene().itemsBoundingRect())
        if bounds.isEmpty():
            return
        bounds = bounds.adjusted(-1, -1, 1, 1)
        scale = min(min(view.viewport().width() / bounds.width(), view.viewport().height() / bounds.height())
                    for view in self.views) * 0.9
        for view in self.views:
            view.setSceneRect(bounds.adjusted(-bounds.width() * 5, -bounds.height() * 5,
                                              bounds.width() * 5, bounds.height() * 5))
            view.setTransform(QTransform().scale(scale, scale))
            view.centerOn(bounds.center())

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.fit_views)
