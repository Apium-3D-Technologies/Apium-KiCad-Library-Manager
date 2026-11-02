"""Consistent resize controls for manager dialogs, including Qt standard dialogs."""

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QTimer, Qt
from PyQt5.QtWidgets import QApplication, QDialog, QFileDialog, QLayout


class DialogWindowPolicy(QObject):
    """Keep each dialog's first normal size as its minimum, with no size ceiling."""

    def eventFilter(self, widget, event):
        # Native file dialogs manage their own window and size. Altering their
        # flags during polish/show can interfere with the platform dialog.
        if isinstance(widget, QFileDialog):
            return False
        if not isinstance(widget, QDialog) or not widget.isWindow():
            return False

        if event.type() == QEvent.Polish:
            if widget.property("apiumWindowControls"):
                return False
            widget.setProperty("apiumWindowControls", True)
            # Apply decorations before creating/showing the native window.
            flags = widget.windowFlags()
            flags &= ~Qt.MSWindowsFixedSizeDialogHint
            flags &= ~Qt.WindowContextHelpButtonHint
            flags |= Qt.WindowMinMaxButtonsHint
            widget.setWindowFlags(flags)
            widget.setSizeGripEnabled(True)

        elif event.type() == QEvent.Show and widget.property("apiumMinimumSize") is None:
            # Qt has now calculated the original content-dependent dialog size.
            # QMessageBox/QInputDialog can impose a fixed size during setup.
            minimum = widget.size().expandedTo(widget.minimumSize())
            widget.setProperty("apiumMinimumSize", minimum)
            self._apply_minimum_size(widget)
            # Standard dialogs may set a fixed size in their own showEvent,
            # which runs after this event filter. Restore resizing afterwards.
            QTimer.singleShot(0, lambda: self._apply_minimum_size(widget))

        elif event.type() == QEvent.LayoutRequest and widget.property("apiumMinimumSize") is not None:
            QTimer.singleShot(0, lambda: self._apply_minimum_size(widget))

        return False

    def _apply_minimum_size(self, widget):
        if sip.isdeleted(widget):
            return
        layout = widget.layout()
        if layout is not None and layout.sizeConstraint() != QLayout.SetDefaultConstraint:
            layout.setSizeConstraint(QLayout.SetDefaultConstraint)
        widget.setMaximumSize(16777215, 16777215)  # QWIDGETSIZE_MAX
        minimum = widget.property("apiumMinimumSize").expandedTo(widget.minimumSizeHint())
        widget.setMinimumSize(minimum)


def install_dialog_window_policy():
    """Install once per application; retain the filter for the application's lifetime."""
    app = QApplication.instance()
    if app is not None and not hasattr(app, "_apium_dialog_window_policy"):
        policy = DialogWindowPolicy(app)
        app.installEventFilter(policy)
        app._apium_dialog_window_policy = policy
