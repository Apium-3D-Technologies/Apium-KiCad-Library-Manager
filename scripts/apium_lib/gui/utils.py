
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QCursor, QAbstractTextDocumentLayout, QTextDocument, QPalette
from PyQt5.QtWidgets import QLabel, QStyledItemDelegate, QStyle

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

class RichTextDelegate(QStyledItemDelegate):
    """
    Delegate to render HTML rich text in QListWidget items.
    """
    def paint(self, painter, option, index):
        options = QStyle.OptionViewItem(option)
        self.initStyleOption(options, index)

        style = options.widget.style() if options.widget else  QApplication.style()
        doc = QTextDocument()
        doc.setHtml(options.text)

        options.text = "" # Clear text so standard paint doesn't draw it
        style.drawControl(QStyle.CE_ItemViewItem, options, painter)

        ctx = QAbstractTextDocumentLayout.PaintContext()

        # Handle highlighting
        if options.state & QStyle.State_Selected:
            ctx.palette.setColor(QPalette.Text, options.palette.color(QPalette.HighlightedText))
        
        textRect = style.subElementRect(QStyle.SE_ItemViewItemText, options)
        painter.save()
        painter.translate(textRect.topLeft())
        painter.setClipRect(textRect.translated(-textRect.topLeft()))
        doc.documentLayout().draw(painter, ctx)
        painter.restore()

    def sizeHint(self, option, index):
        options = QStyle.OptionViewItem(option)
        self.initStyleOption(options, index)
        
        doc = QTextDocument()
        doc.setHtml(options.text)
        doc.setTextWidth(options.rect.width())
        return QSize(doc.idealWidth(), doc.size().height())
