from apium_lib.localization import tr
from typing import Dict, List
from dataclasses import replace
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
    QTableWidget, QTableWidgetItem, QHeaderView,
    QGraphicsScene,
    QPushButton, QSplitter, QFrame, QMessageBox, QComboBox, QAbstractItemView,
    QInputDialog, QLineEdit, QGraphicsSimpleTextItem, QCheckBox
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPen, QBrush, QColor, QPainterPath

from ..footprint_parser import FootprintParser
from ..symbol_parser import PIN_MODES, SymbolParser, SymbolPin, SymbolData
from .graphics_items import PadItem, SymbolPinItem, ZoomableView
from .footprint_graphics import add_silkscreen
from .pin_mode_dialog import PinModeMatchingDialog
from ..pin_modes import symbol_snapshot
from ..pin_mode_matching import CATEGORIES, component_kind
from ..sexpr import parse

class EditablePinNumberItem(QGraphicsSimpleTextItem):
    """A pin number label that opens its editor on double click."""
    def __init__(self, number, edit_callback):
        super().__init__(number)
        self.edit_callback = edit_callback
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setCursor(Qt.IBeamCursor)
        self.setToolTip(tr('Double-click to edit the pin number'))

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.edit_callback()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        event.accept()


class PadMappingDialog(QDialog):
    """Edit symbol pins and footprint pads with live previews and KiCad matching."""
    def __init__(self, symbol_body: str, footprint_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Edit Pads/Pins'))
        self.resize(1050, 800)
        self.setMinimumSize(1050, 800)
        
        self.symbol_body = symbol_body
        self.footprint_path = footprint_path
        
        self.mapping = {} # {Pin Number: Pad Number}
        self.name_mapping = {} # {Pin Number: New Name} (Only if changed)
        self.pin_number_mapping = {} # {Original Pin Number: New Pin Number}
        self.pad_number_mapping = {} # {Original Pad Number: New Pad Number}
        self.mode_mapping = {}
        self.pin_labels = {}
        self.original_names = {}
        self.original_modes = {}
        
        self.pin_items: Dict[str, List[SymbolPinItem]] = {}
        self.pad_items: Dict[str, List[PadItem]] = {}
        self.symbol_pins_list: List[SymbolPin] = []
        
        self._init_ui()
        self._load_data()
        
    def _init_ui(self):
        layout = QHBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)
        
        # --- 1. Symbol View (Left) ---
        self.sym_scene = QGraphicsScene()
        self.sym_scene.setBackgroundBrush(QColor("#F5F5DC"))
        self.sym_view = ZoomableView(self.sym_scene)
        
        sym_container = QFrame()
        sym_layout = QVBoxLayout(sym_container)
        
        sym_header = QHBoxLayout()
        sym_header.addWidget(QLabel(tr('<b>Symbol Preview</b>')))
        sym_reset = QPushButton(tr('Reset View'))
        sym_reset.setMinimumWidth(120)
        sym_reset.clicked.connect(self._reset_sym_view)
        sym_header.addWidget(sym_reset)
        sym_header.addStretch()
        
        sym_layout.addLayout(sym_header)
        sym_layout.addWidget(self.sym_view)
        splitter.addWidget(sym_container)
        
        # --- 2. Mapping Table (Center) ---
        table_container = QFrame()
        table_layout = QVBoxLayout(table_container)
        
        table_layout.addWidget(QLabel(tr('<b>Edit Pads/Pins</b>')))
        hint = QLabel(
            tr('Double-click numbers in either preview to edit them.\nMapping a pad sets the symbol pin number to its pad number (KiCad).')
        )
        hint.setWordWrap(True)
        table_layout.addWidget(hint)

        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels([tr('Pin Number'), tr('Pin Name'), tr('Pin Mode'), tr('Mapped Pad')])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.AnyKeyPressed
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.table.cellChanged.connect(self._on_cell_changed)
        
        table_layout.addWidget(self.table)
        self.auto_detect_btn = QPushButton(tr('Auto Detect Pin Modes'))
        self.auto_detect_btn.setMinimumHeight(34)
        self.auto_detect_btn.clicked.connect(self._auto_detect_pin_modes)
        table_layout.addWidget(self.auto_detect_btn)
        
        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.btn_ok = QPushButton(tr('OK'))
        self.btn_ok.setMinimumWidth(120)
        self.btn_ok.clicked.connect(self.accept)
        
        self.btn_cancel = QPushButton(tr('Cancel'))
        self.btn_cancel.setMinimumWidth(120)
        self.btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addSpacing(20)
        btn_layout.addWidget(self.btn_cancel)
        btn_layout.addStretch()
        
        table_layout.addLayout(btn_layout)
        splitter.addWidget(table_container)
        
        # --- 3. Footprint View (Right) ---
        self.fp_scene = QGraphicsScene()
        self.fp_scene.setBackgroundBrush(QColor("#2b2b2b"))
        self.fp_view = ZoomableView(self.fp_scene)
        
        fp_container = QFrame()
        fp_layout = QVBoxLayout(fp_container)
        
        fp_header = QHBoxLayout()
        fp_header.addWidget(QLabel(tr('<b>Footprint Preview</b>')))
        fp_reset = QPushButton(tr('Reset View'))
        fp_reset.setMinimumWidth(120)
        fp_reset.clicked.connect(self._reset_fp_view)
        fp_header.addWidget(fp_reset)
        fp_header.addStretch()
        
        fp_layout.addLayout(fp_header)
        self.show_silkscreen = QCheckBox(tr('Show silkscreen (F.SilkS / B.SilkS)'))
        self.show_silkscreen.toggled.connect(self._toggle_silkscreen)
        fp_layout.addWidget(self.show_silkscreen)
        fp_layout.addWidget(self.fp_view)
        splitter.addWidget(fp_container)
        
        # Panel Ratios
        splitter.setSizes([400, 600, 400])
        layout.addWidget(splitter)

    def _reset_sym_view(self):
        self.sym_view.fitInView(self.sym_scene.itemsBoundingRect(), Qt.KeepAspectRatio)
        self.sym_view.scale(0.9, 0.9)

    def _auto_detect_pin_modes(self):
        """Review recommendations in memory; write only when the pad editor is saved."""
        root = parse(self.symbol_body)
        symbol = next(n for n in root.children if n.kind == 'symbol') if root.kind == 'kicad_symbol_lib' else root
        snapshot = symbol_snapshot(self.symbol_body, symbol.value())
        original_numbers = {pin.identity: pin.number for pin in snapshot.pins}
        pins = []
        for pin in snapshot.pins:
            rows = self._rows_for_pin(pin.number)
            if rows:
                row = rows[0]
                pin = replace(pin, number=self.table.item(row, 0).text(),
                              name=self.table.item(row, 1).text(),
                              mode=self.table.cellWidget(row, 2).currentData())
            pins.append(pin)
        snapshot = replace(snapshot, pins=tuple(pins))
        dialog = PinModeMatchingDialog(snapshot, None, self)
        dialog.manual.update(pin.identity for pin in snapshot.pins
                             if original_numbers[pin.identity] in self.mode_mapping)
        dialog.setWindowTitle(tr('Auto Detect Pin Modes'))
        dialog.save_button.setText(tr('Apply'))
        category = component_kind(snapshot.metadata, snapshot.pins)
        dialog.auto_match(category if category in CATEGORIES else 'IC')
        if dialog.exec_() != QDialog.Accepted or not dialog.saved:
            return
        grouped = {}
        for pin in snapshot.pins:
            grouped.setdefault(original_numbers[pin.identity], set()).add(dialog.selected_modes[pin.identity])
        for number, modes in grouped.items():
            if len(modes) == 1 and self._rows_for_pin(number):
                self._on_mode_changed(self._rows_for_pin(number)[0], modes.pop())

    def _reset_fp_view(self):
        from PyQt5.QtCore import QRectF
        bounds = QRectF()
        for item in self.fp_scene.items():
            if item.isVisible():
                bounds = bounds.united(item.sceneBoundingRect())
        self.fp_view.fitInView(bounds, Qt.KeepAspectRatio)
        self.fp_view.scale(0.9, 0.9)

    def _toggle_silkscreen(self, visible):
        for item in self.silkscreen_items:
            item.setVisible(visible)
        self._reset_fp_view()

    def _load_data(self):
        """Parse symbol and footprint, populate scenes and table."""
        # 1. Symbol
        s_parser = SymbolParser(self.symbol_body)
        sym_data = s_parser.parse().for_scene()
        self.symbol_pins_list = sym_data.pins
        self._populate_symbol_scene(sym_data)
        
        # 2. Footprint
        f_parser = FootprintParser(self.footprint_path)
        pads = f_parser.get_pads()
        self._populate_footprint_scene(pads)
        self.silkscreen_items = add_silkscreen(self.fp_scene, f_parser.content) if f_parser.content else []
        for item in self.silkscreen_items:
            item.hide()
            
        # 3. Table
        self._populate_table()

        # 4. Expand Scene Rects (Infinite Pan)
        self.sym_scene.setSceneRect(self.sym_scene.itemsBoundingRect().adjusted(-2000, -2000, 2000, 2000))
        self.fp_scene.setSceneRect(self.fp_scene.itemsBoundingRect().adjusted(-2000, -2000, 2000, 2000))

    def _populate_symbol_scene(self, sym_data: SymbolData):
        pen = QPen(QColor("#8B0000"), 0.25)
        
        # Rectangles
        for rect in sym_data.rectangles:
            w = rect.end[0] - rect.start[0]
            h = rect.end[1] - rect.start[1]
            x = min(rect.start[0], rect.end[0])
            y = min(rect.start[1], rect.end[1])
            self.sym_scene.addRect(x, y, abs(w), abs(h), pen)
            
        # Lines (Polylines)
        for line in sym_data.lines:
            path = QPainterPath()
            if line.points:
                path.moveTo(*line.points[0])
                for pt in line.points[1:]:
                    path.lineTo(*pt)
            self.sym_scene.addPath(path, pen)

        # Circles
        for circle in sym_data.circles:
            cx, cy = circle.center
            r = circle.radius
            self.sym_scene.addEllipse(cx-r, cy-r, 2*r, 2*r, pen)
            
        # Stable original-number keys also cover stacked/multi-unit pins.
        for pin in sym_data.pins:
            number = pin.number
            p_item = SymbolPinItem(pin)
            p_item.edit_number = lambda number=number: self._edit_pin_number(number)
            self.sym_scene.addItem(p_item)
            self.pin_items.setdefault(number, []).append(p_item)

            label = EditablePinNumberItem(
                number, lambda number=number: self._edit_pin_number(number)
            )
            self.sym_scene.addItem(label)
            label.setBrush(QBrush(QColor("black")))
            label.setScale(0.05)
            label.setPos(pin.x, pin.y - 2.0)
            self.pin_labels.setdefault(number, []).append(label)

    def _populate_footprint_scene(self, pads):
        for pad in pads:
            number = pad.number
            p_item = PadItem(pad)
            if number:  # Unnumbered mechanical pads have no electrical identity.
                p_item.edit_number = lambda number=number: self._edit_pad_number(number)
                p_item.setToolTip(tr('Double-click to edit the pad number'))
            self.fp_scene.addItem(p_item)
            self.pad_items.setdefault(number, []).append(p_item)

    def _populate_table(self):
        self.symbol_pins_list.sort(
            key=lambda p: (0, int(p.number)) if p.number.isdigit() else (1, p.number)
        )
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self.symbol_pins_list))
            for row, pin in enumerate(self.symbol_pins_list):
                number = QTableWidgetItem(pin.number)
                number.setData(Qt.UserRole, pin.number)
                self.table.setItem(row, 0, number)
                self.table.setItem(row, 1, QTableWidgetItem(pin.name))
                self.original_names[pin.number] = pin.name
                self.original_modes[pin.number] = pin.type
                mode = QComboBox()
                for pin_mode in PIN_MODES:
                    mode.addItem(tr(pin_mode), pin_mode)
                mode.setCurrentIndex(mode.findData(pin.type))
                mode.currentIndexChanged.connect(
                    lambda index, row=row, mode=mode: self._on_mode_changed(row, mode.itemData(index))
                )
                self.table.setCellWidget(row, 2, mode)
                default_pad = pin.number if pin.number in self.pad_items else ""
                self.mapping[pin.number] = default_pad
                pad = QTableWidgetItem(default_pad)
                pad.setData(Qt.UserRole, default_pad or None)
                pad.setToolTip(tr('Choose a pad number; this becomes the symbol pin number in KiCad'))
                self.table.setItem(row, 3, pad)
        finally:
            self.table.blockSignals(False)

    def showEvent(self, event):
        super().showEvent(event)
        self._reset_sym_view()
        self._reset_fp_view()

    def _rows_for_pin(self, original):
        return [row for row in range(self.table.rowCount())
                if self.table.item(row, 0).data(Qt.UserRole) == original]

    def _current_pad_number(self, original):
        return self.pad_number_mapping.get(original, original)

    def _find_pad(self, number):
        return next((original for original in self.pad_items
                     if original and self._current_pad_number(original) == number), None)

    def _set_pin_number(self, original, number):
        self.pin_number_mapping[original] = number
        for row in self._rows_for_pin(original):
            self.table.item(row, 0).setText(number)
        for item in self.pin_items[original]:
            item.pin.number = number
            item.update()
        for label in self.pin_labels[original]:
            label.setText(number)

    def _set_pin_mapping(self, original, pad_number, pad_identity):
        self.mapping[original] = pad_number
        for row in self._rows_for_pin(original):
            item = self.table.item(row, 3)
            item.setText(pad_number)
            item.setData(Qt.UserRole, pad_identity)

    def _edit_pin_number(self, original):
        row = self._rows_for_pin(original)[0]
        self.table.selectRow(row)
        number, ok = QInputDialog.getText(
            self, tr('Edit Pin Number'), tr('Pin Number:'), QLineEdit.Normal,
            self.table.item(row, 0).text(),
        )
        if ok:
            self.table.item(row, 0).setText(number)

    def _edit_pad_number(self, original):
        number, ok = QInputDialog.getText(
            self, tr('Edit Pad Number'), tr('Pad Number:'), QLineEdit.Normal,
            self._current_pad_number(original),
        )
        if not ok:
            return
        number = number.strip()
        if not self._valid_number(number):
            QMessageBox.warning(self, tr('Invalid Pad Number'), tr('Enter a nonempty pad number without quotes or parentheses.'))
            return
        self.pad_number_mapping[original] = number
        for item in self.pad_items[original]:
            item.pad.number = number
            item.update()
        self.table.blockSignals(True)
        try:
            for pin in self.pin_items:
                row = self._rows_for_pin(pin)[0]
                pad_item = self.table.item(row, 3)
                if pad_item.data(Qt.UserRole) == original:
                    self._set_pin_mapping(pin, number, original)
                    self._set_pin_number(pin, number)
                elif not pad_item.text() and self.table.item(row, 0).text() == number:
                    self._set_pin_mapping(pin, number, original)
        finally:
            self.table.blockSignals(False)
        self._on_row_selected()

    def _on_mode_changed(self, row, value):
        original = self.table.item(row, 0).data(Qt.UserRole)
        self.mode_mapping[original] = value
        for other_row in self._rows_for_pin(original):
            combo = self.table.cellWidget(other_row, 2)
            combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(value))
            combo.blockSignals(False)
        for item in self.pin_items[original]:
            item.pin.type = value

    def _on_row_selected(self):
        rows = self.table.selectionModel().selectedRows()
        row = rows[0].row() if rows else None
        original_pin = self.table.item(row, 0).data(Qt.UserRole) if row is not None else None
        original_pad = self.table.item(row, 3).data(Qt.UserRole) if row is not None else None
        for original, items in self.pin_items.items():
            for item in items:
                item.set_highlight(original == original_pin)
        for original, items in self.pad_items.items():
            for item in items:
                item.set_highlight(original == original_pad)

    def _on_cell_changed(self, row, col):
        original = self.table.item(row, 0).data(Qt.UserRole)
        value = self.table.item(row, col).text().strip()
        self.table.blockSignals(True)
        try:
            if col == 0:
                self._set_pin_number(original, value)
                # Pin renumbering is independent of footprint renumbering.
                # Re-match by number or leave the pin explicitly unmapped.
                identity = self._find_pad(value)
                self._set_pin_mapping(original, value if identity is not None else "", identity)
            elif col == 1:
                self.name_mapping[original] = value
                for other_row in self._rows_for_pin(original):
                    self.table.item(other_row, 1).setText(value)
                for item in self.pin_items[original]:
                    item.pin.name = value
            elif col == 3:
                identity = self._find_pad(value)
                self._set_pin_mapping(original, value, identity)
                if identity is not None:
                    self._set_pin_number(original, value)
        finally:
            self.table.blockSignals(False)
        self._on_row_selected()

    @staticmethod
    def _valid_number(number):
        return bool(number) and not any(char.isspace() or char in '\\\"()' for char in number)

    def accept(self):
        """Validate final identities, allowing number swaps and existing stacked pins/pads."""
        final_pads = [self._current_pad_number(number) for number in self.pad_items if number]
        if len(final_pads) != len(set(final_pads)):
            QMessageBox.warning(self, tr('Duplicate Pad Number'), tr('Different pads cannot end with the same number.'))
            return
        final_pins = {}
        for row in range(self.table.rowCount()):
            original = self.table.item(row, 0).data(Qt.UserRole)
            number = self.table.item(row, 0).text().strip()
            if not self._valid_number(number):
                QMessageBox.warning(self, tr('Invalid Pin Number'), tr('Enter a nonempty pin number without spaces, quotes or parentheses.'))
                return
            if number in final_pins and final_pins[number] != original:
                QMessageBox.warning(self, tr('Duplicate Pin Number'), tr('Different pins cannot end with the same number.'))
                return
            final_pins[number] = original
            mapped = self.table.item(row, 3).text().strip()
            if mapped and (mapped not in final_pads or mapped != number):
                QMessageBox.warning(self, tr('Invalid Pad Mapping'), tr('Pin {p0}: choose an existing pad number or clear Mapped Pad.', p0=number))
                return
        super().accept()

    def get_mapping_results(self):
        """Return only changed values, keyed by their original pin/pad identity."""
        return (
            self.mapping,
            {old: new for old, new in self.name_mapping.items() if new != self.original_names[old]},
            {old: new for old, new in self.pin_number_mapping.items() if old != new},
            {old: new for old, new in self.pad_number_mapping.items() if old != new},
            {old: new for old, new in self.mode_mapping.items() if new != self.original_modes[old]},
        )
