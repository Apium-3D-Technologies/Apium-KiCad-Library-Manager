from apium_lib.localization import display_name, display_property_value, tr


from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
    QCheckBox, QScrollArea, QDialog, QSizePolicy
)

from ... import config
from ...library_ops import (
    parse_symbols_from_library, 
    remove_symbol_from_library, 
    delete_footprint_and_model, remove_part
)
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
        self.list_widget = QListWidget()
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
        
        self.list_widget.clear()
        self.details_label.setText("")
        self.remove_btn.setEnabled(False)
        self.status_label.setText("")
        
        symbols = parse_symbols_from_library(config.get_library().symbols)
        # Filter derived symbols
        main_symbols = [sym for sym in symbols if not sym["name"].endswith("_0_1")]
        
        from ..search_helpers import filter_symbols, get_duplicate_status
        from ..result_widget import SearchResultWidget

        # 1. Filter
        results = filter_symbols(main_symbols, query)
        
        # 2. Calculate Duplicates
        dup_map = get_duplicate_status(results)

        if not results:
            self.status_label.setText(tr('No matching components found.'))
            return

        for sym in results:
            lcsc_disp = sym.get("lcsc", "")
            if not lcsc_disp:
                lcsc_disp = sym.get("properties", {}).get("LCSC", "No LCSC")
            
            # Use name as MPN equivalent here
            mpn = sym['name']
            
            is_duplicate = dup_map.get(sym["name"], False)
            jlc_status = sym.get("properties", {}).get("JLC-Avbl", "Unknown")
            
            item = QListWidgetItem()
            widget = SearchResultWidget(mpn, lcsc_disp, item, self.list_widget, is_duplicate=is_duplicate, jlc_status=jlc_status)
            item.setSizeHint(widget.sizeHint())
            
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, widget)
            item.setData(Qt.UserRole, sym)
            
        self.status_label.setText(tr('{p0} component(s) found.', p0=len(results)))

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
                    return remove_part(sym)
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
                error_msg = None
                try:
                    content = config.get_library().symbols.read_text(encoding="utf-8")
                    if not content.strip().startswith("(kicad_symbol_lib") or len(content.strip()) < 30:
                        error_msg = tr('Symbol library file is invalid!')
                except Exception as e:
                    error_msg = tr('Error reading symbol file: {p0}', p0=e)
                    
                if error_msg:
                    self.status_label.setText(error_msg)
                else:
                    self.status_label.setText(tr("✓ Component '{p0}' removed.", p0=sym['name']))
                
                # Update List
                self.list_widget.takeItem(self.list_widget.currentRow())
                self.list_widget.clearSelection()
                if self.list_widget.count() > 0:
                    self.list_widget.setCurrentRow(0)
                else:
                    self.list_widget.setCurrentItem(None)
            else:
                self.status_label.setText(tr('Error: Could not remove symbol.'))
