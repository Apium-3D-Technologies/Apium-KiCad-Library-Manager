from apium_lib.localization import display_name, display_property_value, tr


from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton,
    QCheckBox, QScrollArea, QDialog, QSizePolicy
)

from ... import config
from ...library_ops import remove_part
from ...search import library_index
from ..result_widget import ComponentView
from ..dialogs import ConfirmRemoveDialog

class RemoveTab(QWidget):
    """
    Tab for searching and removing components from the library.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self._create_layout()
        self._setup_connections()

    def _create_layout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        

        # Search Controls
        self.search_field = QLineEdit()
        self.search_field.setPlaceholderText(tr('Search...'))
        self.search_btn = QPushButton(tr('Search'))
        self.search_btn.setEnabled(False)
        self.search_clear_btn = QPushButton("x")
        self.search_clear_btn.setFixedWidth(30)

        self.search_unit_btn = QPushButton(tr('Add Unit'))
        self.search_unit_btn.setToolTip(tr('Open helper keypad to add search terms'))
        self.search_unit_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.search_unit_btn.setMinimumWidth(85) # Increased from 70 for better visibility

        self.auto_search_switch = QCheckBox(tr('Auto Search'))
        self.auto_search_switch.setChecked(True)

        search_layout = QHBoxLayout()
        search_layout.addWidget(self.search_field)
        search_layout.addWidget(self.search_unit_btn)
        search_layout.addWidget(self.search_clear_btn)
        search_layout.addWidget(self.search_btn)
        search_layout.addWidget(self.auto_search_switch)
        layout.addLayout(search_layout)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

        # Results List
        self.list_widget = ComponentView(show_name=True)
        layout.addWidget(self.list_widget, stretch=1)

        # Details Display
        self.details_label = QLabel("")
        self.details_label.setWordWrap(True)
        self.details_scroll = QScrollArea()
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFixedHeight(120)
        self.details_scroll.setWidget(self.details_label)
        layout.addWidget(self.details_scroll)

        # Remove Button
        self.remove_btn = QPushButton(tr('Remove Selected'))
        self.remove_btn.setEnabled(False)
        layout.addWidget(self.remove_btn)

    def _setup_connections(self):
        self._setup_search_connections()
        self.auto_search_switch.stateChanged.connect(self._on_auto_search_toggle)
        self.search_btn.clicked.connect(self.search_components)
        self.search_clear_btn.clicked.connect(self.search_field.clear)
        self.search_unit_btn.clicked.connect(self._show_search_unit_dialog)
        self.list_widget.currentItemChanged.connect(self._on_select_component)
        self.remove_btn.clicked.connect(self._on_remove_confirm)

    def _setup_search_connections(self):
        if not hasattr(self, '_search_timer'):
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.setInterval(150)
            self._search_timer.timeout.connect(self.search_components)
        self._search_timer.stop()
        try:
            self.search_field.textChanged.disconnect()
        except Exception:
            pass
            
        if self.auto_search_switch.isChecked():
            self.search_field.textChanged.connect(self._schedule_search)
            # Enable button to allow manual refresh
            self.search_btn.setEnabled(bool(self.search_field.text().strip()))
        else:
            self.search_field.textChanged.connect(self._on_input_change)
            self.search_btn.setEnabled(bool(self.search_field.text().strip()))

    def _schedule_search(self):
        self._on_input_change()
        self._search_timer.start()

    def _on_input_change(self):
        text = self.search_field.text().strip()
        self.search_btn.setEnabled(bool(text))

    def _on_auto_search_toggle(self):
        self._setup_search_connections()
        if self.auto_search_switch.isChecked() and self.search_field.text().strip():
            self.search_components()

    def _show_search_unit_dialog(self):
        from ..dialogs import UnitKeypadDialog
        dlg = UnitKeypadDialog(self)
        dlg.unit_selected.connect(self._on_search_unit_selected)
        dlg.exec_()
        
    def _on_search_unit_selected(self, unit):
        current = self.search_field.text()
        self.search_field.setText(current + unit)

    def search_components(self):
        """Perform search based on input."""
        self._search_timer.stop()
        query = self.search_field.text().strip()
        # Ensure button stays enabled if text exists
        self.search_btn.setEnabled(bool(query))
        
        self.list_widget.setCurrentItem(None)
        self.details_label.setText("")
        self.remove_btn.setEnabled(False)
        self.status_label.setText("")
        
        try:
            snapshot = library_index(config.get_library().symbols)
        except (OSError, ValueError) as error:
            self.status_label.setText(str(error))
            return
        self.list_widget.model().replace(snapshot, query)
        self.show_result_count()

    def show_result_count(self):
        count = self.list_widget.count()
        self.status_label.setText(tr('{p0} component(s) found.', p0=count) if count
                                  else tr('No matching components found.'))

    def _on_select_component(self, current, previous):
        self.details_label.setText("")
        self.remove_btn.setEnabled(False)
        if not current:
            return
        sym = current.data(Qt.UserRole)
        # Styled details using HTML equivalent to Add Tab for consistency (simplified)
        details = tr("<span style='font-weight:bold;'>Name:</span> {p0}<br>", p0=sym['name'])
        details += tr("<span style='font-weight:bold;'>MPN:</span> {p0}<br>", p0=sym.get('mpn', ''))
        details += tr("<span style='font-weight:bold;'>LCSC:</span> {p0}<br>", p0=sym.get('lcsc', ''))
        details += tr("<br><span style='font-weight:bold;'>Properties:</span><br>")
        for k, v in sym.get("properties", {}).items():
            if k in ("ApiumPartId", "Odoo-ID"):
                continue
            details += "<span style='font-weight:bold;'>{p0}:</span> {p1}<br>".format(p0=display_name(k), p1=display_property_value(k, v))
        self.details_label.setText(details)
        self.remove_btn.setEnabled(True)
        self.details_scroll.verticalScrollBar().setValue(0)

    def _on_remove_confirm(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        sym = item.data(Qt.UserRole)
        
        # We need the parent window for the dialog, relying on self as parent
        dlg = ConfirmRemoveDialog(sym, self)
        if dlg.exec_() == QDialog.Accepted:
            library = config.get_library()
            def operation():
                with config.library_scope(library):
                    removed = remove_part(sym)
                    if removed:
                        library_index(library.symbols)
                    return removed
            from ..git_dialogs import OperationDialog
            self._library_operation_active = True
            try:
                operation_dialog = OperationDialog(tr('Remove'), operation, self)
                operation_dialog.exec_()
                if not operation_dialog.successful:
                    return
                ok = operation_dialog.result_value
            except Exception as error:
                self.status_label.setText(tr(str(error)))
                return
            finally:
                self._library_operation_active = False
            
            if ok:
                if hasattr(self.window(), "git_controller"):
                    self.window().git_controller.local_changed()
                self.search_components()
                self.status_label.setText(tr("✓ Component '{p0}' removed.", p0=sym['name']))
            else:
                self.status_label.setText(tr('Error: Could not remove symbol.'))
