import webbrowser
from urllib.parse import quote

from PyQt5.QtCore import (QAbstractListModel, QEasingCurve, QItemSelectionModel, QModelIndex, QPoint,
                          QPropertyAnimation, QRect, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal)
from PyQt5.QtGui import QColor, QContextMenuEvent, QCursor, QKeySequence
from PyQt5.QtWidgets import (QApplication, QGraphicsOpacityEffect, QLabel, QListView, QMenu, QWidget, QHBoxLayout, QListWidget, QListWidgetItem,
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


class SearchResultWidget(QWidget):
    """
    Custom widget for search results to support clickable LCSC links.
    Format: ! MPN - [LCSC] - Open JLC Parts
    """
    def __init__(self, mpn: str, lcsc: str, item: QListWidgetItem, list_widget: QListWidget, is_duplicate: bool = False, jlc_status: str = "Unknown"):
        super().__init__()
        self.lcsc = lcsc
        self.item = item
        self.list_widget = list_widget
        
        # Make background transparent to fix "dark grey" issue
        self.setAttribute(Qt.WA_TranslucentBackground) 
        self.setStyleSheet("background-color: transparent;") 
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 2, 5, 2)
        layout.setSpacing(0)
        
        # 0. Duplicate Alert (!)
        if is_duplicate:
            self.lbl_alert = QLabel("! ")
            # Bold Orange, slightly larger font
            self.lbl_alert.setStyleSheet("color: #FFA500; font-weight: bold; font-size: 14pt; background-color: transparent;")
            self.lbl_alert.setTextInteractionFlags(Qt.NoTextInteraction)
            layout.addWidget(self.lbl_alert)

        # 0b. JLC Status Dot (●)
        # Colors: Basic=Green, Extended=Orange, Unknown=Gray
        dot_color = "#808080" # Gray default
        if jlc_status == "Basic":
            dot_color = "#00FF00" # Green
        elif jlc_status == "Extended":
            dot_color = "#FFA500" # Orange
            
        self.lbl_dot = QLabel("● ")
        self.lbl_dot.setStyleSheet(f"color: {dot_color}; font-size: 12pt; background-color: transparent;")
        self.lbl_dot.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self.lbl_dot)
        
        # 1. MPN + Opening Bracket
        self.lbl_pre = QLabel('{p0} - ['.format(p0=mpn))
        self.lbl_pre.setTextInteractionFlags(Qt.NoTextInteraction)
        self.lbl_pre.setStyleSheet("background-color: transparent;")
        layout.addWidget(self.lbl_pre)
        
        # 2. LCSC Number (Turquoise, Underlined)
        self.lbl_lcsc = QLabel(tr(lcsc) if lcsc == "No LCSC" else lcsc)
        self.lbl_lcsc.setStyleSheet("color: #40E0D0; text-decoration: underline; background-color: transparent;") # Turquoise
        self.lbl_lcsc.setCursor(QCursor(Qt.PointingHandCursor))
        self.lbl_lcsc.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self.lbl_lcsc)
        
        # 3. Closing Bracket + Dash
        self.lbl_mid = QLabel("] - ")
        self.lbl_mid.setTextInteractionFlags(Qt.NoTextInteraction)
        self.lbl_mid.setStyleSheet("background-color: transparent;")
        layout.addWidget(self.lbl_mid)
        
        # 4. JLC Link (Clickable)
        self.lbl_jlc = QLabel(tr('Open JLC Parts'))
        self.lbl_jlc.setStyleSheet("color: #1E90FF; text-decoration: underline; background-color: transparent;") # Blue, underlined
        self.lbl_jlc.setCursor(QCursor(Qt.PointingHandCursor)) # Hand cursor
        self.lbl_jlc.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self.lbl_jlc)
        
        layout.addStretch()
        
        # Setup signals
        self.lbl_lcsc.mousePressEvent = self._on_lcsc_click
        self.lbl_jlc.mousePressEvent = self._on_jlc_click 
        
        # Pass clicks on plain text to selection
        self.lbl_pre.mousePressEvent = self._on_row_click
        self.lbl_mid.mousePressEvent = self._on_row_click
        self.mousePressEvent = self._on_row_click


        
        if hasattr(self, 'lbl_alert'):
             self.lbl_alert.mousePressEvent = self._on_row_click

    def _on_lcsc_click(self, event):
        """Copy LCSC to clipboard."""
        if event.button() == Qt.LeftButton:
            clipboard = QApplication.clipboard()
            clipboard.setText(self.lcsc)
            
            # Show "Copied" tooltip
            self.tooltip = CopiedTooltip(QCursor.pos())
            
            # Also select the row
            self.list_widget.setCurrentItem(self.item)

    def _on_jlc_click(self, event):
        """Open JLC Parts search in browser."""
        if event.button() == Qt.LeftButton:
            import webbrowser
            url = f"https://jlcpcb.com/parts/componentSearch?searchTxt={self.lcsc}"
            webbrowser.open(url)
            self.list_widget.setCurrentItem(self.item)

    def _on_row_click(self, event):
        """Select the row when clicking anywhere else."""
        if event.button() == Qt.LeftButton:
            self.list_widget.setCurrentItem(self.item)
