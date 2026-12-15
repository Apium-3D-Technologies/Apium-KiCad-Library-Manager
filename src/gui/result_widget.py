import webbrowser
from urllib.parse import quote

from PyQt5.QtCore import (QAbstractListModel, QEasingCurve, QItemSelectionModel, QModelIndex, QPoint,
                          QPropertyAnimation, QRect, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal)
from PyQt5.QtGui import QColor, QContextMenuEvent, QCursor, QKeySequence
from PyQt5.QtWidgets import (QApplication, QGraphicsOpacityEffect, QLabel, QListView, QMenu,
                             QStyle, QStyledItemDelegate, QStyleOptionViewItem)

from ..localization import tr


class CopiedTooltip(QLabel):
    """ ephemeral 'Copied!' tooltip that fades out. """
    def __init__(self, position: QPoint):
        super().__init__(tr("Copied!"))
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        
        self.setStyleSheet("""
            background-color: #333333;
            color: white;
            padding: 5px 10px;
            border-radius: 4px;
            font-weight: bold;
            font-size: 12px;
        """)
        
        self.move(position + QPoint(10, -20)) # Slightly offset from cursor
        self.adjustSize()
        
        # Fade out animation
        self.eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.eff)
        
        self.anim = QPropertyAnimation(self.eff, b"opacity")
        self.anim.setDuration(1000) # 1 second total
        self.anim.setStartValue(1.0)
        self.anim.setEndValue(0.0)
        self.anim.setEasingCurve(QEasingCurve.InQuad)
        self.anim.finished.connect(self.close)
        
        QTimer.singleShot(500, self.anim.start) # Wait 500ms then fade
        self.show()


class ComponentModel(QAbstractListModel):
    """A filtered view onto one immutable, versioned library index."""

    def __init__(self, parent, show_name):
        super().__init__(parent)
        self.show_name = show_name
        self.snapshot = None
        self.rows = ()
        self.duplicates = {}
        self.query = None
        self.exact = None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def labels(self, row):
        part = self.rows[row]
        name = part["name"] if self.show_name else part["mpn"] or part["name"]
        return name, part["lcsc"], part["properties"].get("JLC-Avbl", "Unknown")

    def data(self, index, role):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row = index.row()
        part = self.rows[row]
        if role == Qt.UserRole:
            return {**part, "properties": dict(part["properties"])}
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole, Qt.ToolTipRole):
            name, code, status = self.labels(row)
            return f"{name}  [{code}]  {tr(status)}"
        return None

    def replace(self, snapshot, query="", exact=None):
        self.beginResetModel()
        self.snapshot, self.query, self.exact = snapshot, query, exact
        if snapshot is None:
            self.rows, self.duplicates = (), {}
        else:
            self.duplicates = snapshot.duplicates
            if exact is None:
                self.rows = snapshot.search(query)
            else:
                self.rows = tuple(row for row in snapshot.rows if row["name"] == exact)
        self.endResetModel()


class ComponentDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(100, max(28, option.fontMetrics.height() + 8))

    @staticmethod
    def layout(index, rect, metrics):
        model = index.model()
        row = index.row()
        name, code, status = model.labels(row)
        duplicate = model.duplicates[model.rows[row]["name"]]
        dot = {"Basic": "#36b84b", "Extended": "#ff9900"}.get(status, "#888888")
        copy = code or tr("No LCSC")
        link = tr("Open JLC Parts") if code else ""
        left = ("! " if duplicate else "") + "● "
        fixed = metrics.horizontalAdvance(left + " - [" + copy + "]   " + link) + 18
        name = metrics.elidedText(name, Qt.ElideRight, max(35, rect.width() - fixed))
        x = rect.x() + 5
        for label, color, action in (
            ("! " if duplicate else "", "#ffa500", None), ("● ", dot, None),
            (name + " - [", None, None), (copy, "#139eaa", "copy" if code else None),
            ("]   ", None, None), (link, "#1e90ff", "open"),
        ):
            width = metrics.horizontalAdvance(label)
            yield QRect(x, rect.y(), width, rect.height()), label, color, action
            x += width

    def paint(self, painter, option, index):
        painter.save()
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.widget.style().drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        painter.setClipRect(opt.rect)
        selected = bool(opt.state & QStyle.State_Selected)
        text = opt.palette.highlightedText() if selected else opt.palette.text()
        for rect, label, color, action in self.layout(index, opt.rect, opt.fontMetrics):
            font = opt.font
            font.setUnderline(bool(action))
            painter.setFont(font)
            painter.setPen(QColor(color) if color and (not selected or not action) else text.color())
            painter.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft, label)
        painter.restore()


class ComponentView(QListView):
    currentItemChanged = pyqtSignal(object, object)

    def __init__(self, show_name=False):
        super().__init__()
        self.setModel(ComponentModel(self, show_name))
        self.setUniformItemSizes(True)
        self.setItemDelegate(ComponentDelegate(self))
        self.setMouseTracking(True)
        self.selectionModel().currentChanged.connect(self._selection)
        self.before_change = None
        self.has_draft = None

    def _selection(self, current, previous):
        if previous.isValid() and self.has_draft and self.has_draft():
            # Prompt against the old selection. Save may refresh the entire model.
            target = current.data(Qt.UserRole)["name"] if current.isValid() else None
            with QSignalBlocker(self.selectionModel()):
                self.setCurrentIndex(previous)
            if not self.before_change():
                return
            current = self.find_name(target)
            with QSignalBlocker(self.selectionModel()):
                self.setCurrentIndex(current)
        self.currentItemChanged.emit(current if current.isValid() else None, previous)

    def find_name(self, name):
        return next((self.model().index(i) for i, part in enumerate(self.model().rows)
                     if part["name"] == name), QModelIndex())

    def item(self, row):
        index = self.model().index(row)
        return index if index.isValid() else None

    def count(self):
        return self.model().rowCount()

    def currentItem(self):
        index = self.currentIndex()
        return index if index.isValid() else None

    def setCurrentItem(self, item):
        if item is None:
            with QSignalBlocker(self.selectionModel()):
                self.setCurrentIndex(QModelIndex())
            self.currentItemChanged.emit(None, None)
        else:
            self.setCurrentIndex(item)

    def setCurrentRow(self, row):
        self.setCurrentIndex(self.model().index(row))

    def _action_at(self, point):
        index = self.indexAt(point)
        if index.isValid():
            for rect, _, _, action in self.itemDelegate().layout(index, self.visualRect(index), self.fontMetrics()):
                if rect.contains(point):
                    return action

    def mouseMoveEvent(self, event):
        self.viewport().setCursor(Qt.PointingHandCursor if self._action_at(event.pos()) else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        index = self.indexAt(event.pos())
        action = self._action_at(event.pos())
        super().mousePressEvent(event)
        # Qt can still select the clicked row after currentChanged was cancelled.
        if index.isValid() and index != self.currentIndex():
            self.selectionModel().select(self.currentIndex(), QItemSelectionModel.ClearAndSelect)
            return
        if event.button() == Qt.LeftButton and action and index == self.currentIndex():
            self._activate(action)

    def contextMenuEvent(self, event):
        index = self.currentIndex()
        if not index.isValid():
            return
        if event.reason() == QContextMenuEvent.Mouse and self.indexAt(event.pos()) != index:
            return
        code = index.data(Qt.UserRole)["lcsc"]
        if not code:
            return
        menu = QMenu(self)
        copy = menu.addAction(f"{tr('Copy')} {code}")
        menu.addAction(tr("Open JLC Parts"))
        selected = menu.exec_(event.globalPos())
        menu.deleteLater()
        if selected and index == self.currentIndex() and index.data(Qt.UserRole):
            if index.data(Qt.UserRole)["lcsc"] == code:
                self._activate("copy" if selected == copy else "open")

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            self._activate("copy")
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._activate("open")
        else:
            super().keyPressEvent(event)

    def _activate(self, action):
        item = self.currentItem()
        code = item.data(Qt.UserRole)["lcsc"] if item else None
        if not code:
            return
        if action == "copy":
            QApplication.clipboard().setText(code)
            self.tooltip = CopiedTooltip(QCursor.pos())
        elif action == "open":
            webbrowser.open("https://jlcpcb.com/parts/componentSearch?searchTxt=" + quote(code))
