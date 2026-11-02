"""Author-labelled decisions and synchronized read-only geometry previews."""
import tempfile
import math
from pathlib import Path
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPen, QColor, QPainterPath
from PyQt5.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGraphicsScene,
                            QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                            QVBoxLayout, QWidget, QSizePolicy)
from ..localization import tr, display_name
from ..sexpr import parse
from ..symbol_parser import SymbolParser
from ..footprint_parser import FootprintParser
from .graphics_items import ZoomableView, PadItem, SymbolPinItem


def draw_geometry(scene, text):
    """Draw native outlines while leaving unsupported structures untouched."""
    def walk(node):
        yield node
        for child in node.children:
            yield from walk(child)

    def point(node, kind):
        child = next(child for child in node.children if child.kind == kind)
        return float(child.value()), float(child.value(2))

    for node in walk(parse(text)):
        kind = node.kind.removeprefix("fp_")
        if kind not in ("line", "polyline", "poly", "rectangle", "rect", "circle", "arc"):
            continue
        pen = QPen(QColor("#888888"), 0.25)
        item = None
        try:
            if kind in ("rectangle", "rect", "line"):
                x,y = point(node,"start")
                ex,ey = point(node,"end")
                item = scene.addLine(x,y,ex,ey,pen) if kind == "line" else scene.addRect(min(x,ex),min(y,ey),abs(ex-x),abs(ey-y),pen)
            elif kind == "circle":
                x,y = point(node,"center")
                if node.kind.startswith("fp_"):
                    ex,ey = point(node,"end")
                    radius = math.hypot(ex-x,ey-y)
                else:
                    radius = float(next(child for child in node.children if child.kind == "radius").value())
                item = scene.addEllipse(x-radius,y-radius,2*radius,2*radius,pen)
            else:
                path = QPainterPath()
                if kind == "arc":
                    # KiCad's three points determine a circle and its sweep.
                    a,b,c = (point(node,key) for key in ("start","mid","end"))
                    ax,ay = a; bx,by = b; cx,cy = c
                    denominator = 2*(ax*(by-cy)+bx*(cy-ay)+cx*(ay-by))
                    if abs(denominator) < 1e-12:
                        points = [a,b,c]
                    else:
                        aa,bb,cc = ax*ax+ay*ay,bx*bx+by*by,cx*cx+cy*cy
                        ox = (aa*(by-cy)+bb*(cy-ay)+cc*(ay-by))/denominator
                        oy = (aa*(cx-bx)+bb*(ax-cx)+cc*(bx-ax))/denominator
                        start,middle,end = (math.atan2(y-oy,x-ox) for x,y in (a,b,c))
                        sweep = (end-start)%(2*math.pi)
                        if (middle-start)%(2*math.pi) > sweep:
                            sweep -= 2*math.pi
                        radius = math.hypot(ax-ox,ay-oy)
                        points = [(ox+radius*math.cos(start+sweep*i/64),oy+radius*math.sin(start+sweep*i/64)) for i in range(65)]
                else:
                    pts = next(child for child in node.children if child.kind == "pts")
                    points = [(float(child.value()),float(child.value(2))) for child in pts.children if child.kind == "xy"]
                if not points:
                    continue
                path.moveTo(*points[0])
                for xy in points[1:]:
                    path.lineTo(*xy)
                if kind == "poly":
                    path.closeSubpath()
                item = scene.addPath(path,pen)
            if item:
                item.setData(0,text[node.start:node.end])
        except (ValueError, StopIteration):
            continue


class ComparisonView(ZoomableView):
    peer = None

    def wheelEvent(self,event):
        super().wheelEvent(event)
        if self.peer:
            self.peer.setTransform(self.transform())
            self.peer.centerOn(self.mapToScene(self.viewport().rect().center()))

    def mouseMoveEvent(self,event):
        super().mouseMoveEvent(event)
        if self.peer and event.buttons():
            self.peer.centerOn(self.mapToScene(self.viewport().rect().center()))


class ConflictDialog(QDialog):
    def __init__(self, pending, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Resolve library conflicts"))
        self.resize(1050,800)
        self.decisions = dict(pending.get("decisions",{}))
        self.abort_requested = False
        self.choices = []
        self.previews = []
        layout = QVBoxLayout(self)
        hint = QLabel(tr("Choose the intended result. Independent changes are kept automatically. Deciding later pauses editing of this library."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        cards = QVBoxLayout(content)
        for conflict in pending["conflicts"]:
            card = QWidget()
            card.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum)
            box = QVBoxLayout(card)
            title = QLabel(conflict["part"] + " · " + display_name(conflict["field"]))
            title.setTextFormat(Qt.PlainText)
            box.addWidget(title)
            row = QHBoxLayout()
            for label, field in ((tr("Before"),"base"), (tr("Your change · {p0}",p0=conflict["local_author"]),"local"),
                                 (tr("Remote change · {p0}",p0=conflict["remote_author"]),"remote")):
                column = QVBoxLayout()
                heading = QLabel(label)
                heading.setTextFormat(Qt.PlainText)
                heading.setWordWrap(True)
                column.addWidget(heading)
                value = conflict[field]
                model = conflict["path"].lower().endswith((".step",".stp",".wrl",".fcstd"))
                if conflict["kind"] == "property" or conflict["field"] == "Logo family changes":
                    label_value = value if value else '""'
                else:
                    label_value = tr("Removed") if not value else tr("3D model changed") if model else tr("Geometry changed")
                description = QLabel(label_value)
                description.setTextFormat(Qt.PlainText)
                description.setWordWrap(True)
                column.addWidget(description)
                row.addLayout(column)
            box.addLayout(row)
            if conflict["kind"] == "geometry":
                previews = QHBoxLayout()
                for side in ("local","remote"):
                    view = self.preview(conflict[side],conflict["path"])
                    previews.addWidget(view)
                left,right = self.previews[-2:]
                left.peer,right.peer = right,left
                for current,other in ((left,right),(right,left)):
                    signatures = {repr(getattr(item,"pin",getattr(item,"pad",None))) for item in other.scene().items() if isinstance(item,(PadItem,SymbolPinItem))}
                    for item in current.scene().items():
                        if isinstance(item,(PadItem,SymbolPinItem)):
                            item.set_highlight(repr(getattr(item,"pin",getattr(item,"pad",None))) not in signatures)
                    outlines = {item.data(0) for item in other.scene().items() if item.data(0)}
                    for item in current.scene().items():
                        if item.data(0) and item.data(0) not in outlines:
                            item.setPen(QPen(QColor("#00cc66"),0.35))
                box.addWidget(QLabel(tr("Highlighted pins and pads differ between these versions.")))
                box.addLayout(previews)
            choice = QComboBox()
            choice.addItem(tr("Choose a version..."),None)
            choice.addItem(tr("Keep your change"),"local")
            choice.addItem(tr("Keep remote change"),"remote")
            if conflict["id"] in self.decisions:
                choice.setCurrentIndex(choice.findData(self.decisions[conflict["id"]]))
            box.addWidget(choice)
            self.choices.append((conflict["id"],choice))
            cards.addWidget(card)
        cards.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self.accept)
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Decide later"))
        buttons.rejected.connect(self.reject)
        abort = QPushButton(tr("Abort synchronization"))
        abort.clicked.connect(self.abort)
        buttons.addButton(abort,QDialogButtonBox.DestructiveRole)
        layout.addWidget(buttons)

    def preview(self, text, path):
        scene = QGraphicsScene(self)
        view = ComparisonView(scene)
        view.setMinimumHeight(240)
        try:
            if path.endswith(".kicad_mod"):
                with tempfile.TemporaryDirectory() as folder:
                    filename = Path(folder)/"preview.kicad_mod"
                    filename.write_text(text,encoding="utf-8")
                    for pad in FootprintParser(str(filename)).get_pads():
                        scene.addItem(PadItem(pad))
            else:
                data = SymbolParser(text).parse()
                for pin in data.pins:
                    scene.addItem(SymbolPinItem(pin))
            draw_geometry(scene,text)
            view.setSceneRect(scene.itemsBoundingRect().adjusted(-2,-2,2,2))
        except Exception:
            scene.addText(tr("Preview unavailable; choose the complete version."))
        self.previews.append(view)
        return view

    def showEvent(self,event):
        super().showEvent(event)
        for i in range(0,len(self.previews),2):
            pair = self.previews[i:i+2]
            if len(pair) == 2:
                bounds = pair[0].sceneRect().united(pair[1].sceneRect())
                for view in pair:
                    view.fitInView(bounds,Qt.KeepAspectRatio)
                # Compare at the same scale even when the widgets differ in size.
                pair[1].setTransform(pair[0].transform())

    def accept(self):
        if any(choice.currentData() is None for _,choice in self.choices):
            QMessageBox.information(self,tr("Resolve library conflicts"),tr("Choose a version for every conflict."))
            return
        self.decisions.update({key:choice.currentData() for key,choice in self.choices})
        super().accept()

    def reject(self):
        self.decisions.update({key:choice.currentData() for key,choice in self.choices if choice.currentData()})
        super().reject()

    def abort(self):
        self.abort_requested = True
        super().reject()
