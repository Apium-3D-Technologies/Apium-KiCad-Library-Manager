import logging
import math
from typing import Dict, List, Optional
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
    QTableWidget, QTableWidgetItem, QHeaderView,
    QGraphicsView, QGraphicsScene, 
    QPushButton, QDialogButtonBox, QSplitter, QFrame, QMessageBox, QCheckBox, QAbstractItemView
)
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QPen, QBrush, QColor, QPainterPath

from ..footprint_parser import FootprintParser
from ..symbol_parser import SymbolParser, SymbolPin, SymbolData
from .graphics_items import PadItem, SymbolPinItem, ZoomableView

class PadMappingDialog(QDialog):
    """
    Dialog allows user to visually map symbol pins to footprint pads.
    Features:
    - 3-Pane Layout: Symbol Preview, Mapping Table, Footprint Preview
    - Interactive Highlighting
    - Zoom/Pan support
    - Pin Renaming
    """
    def __init__(self, symbol_body: str, footprint_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pad Mapping Visualizer")
        self.resize(1400, 700)
        
        self.symbol_body = symbol_body
        self.footprint_path = footprint_path
        
        self.mapping = {} # {Pin Number: Pad Number}
        self.name_mapping = {} # {Pin Number: New Name} (Only if changed)
        self.pin_number_mapping = {} # {Original Pin Number: New Pin Number}
        self.pad_number_mapping = {} # {Original Pad Number: New Pad Number}
        
        self.pin_items: Dict[str, SymbolPinItem] = {}
        self.pad_items: Dict[str, PadItem] = {}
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
        sym_header.addWidget(QLabel("<b>Symbol Preview</b>"))
        sym_reset = QPushButton("Reset View")
        sym_reset.setFixedWidth(120)
        sym_reset.clicked.connect(self._reset_sym_view)
        sym_header.addWidget(sym_reset)
        sym_header.addStretch()
        
        sym_layout.addLayout(sym_header)
        sym_layout.addWidget(self.sym_view)
        splitter.addWidget(sym_container)
        
        # --- 2. Mapping Table (Center) ---
        table_container = QFrame()
        table_layout = QVBoxLayout(table_container)
        
        # Header with edit-mode checkboxes
        center_header = QHBoxLayout()
        center_header.addWidget(QLabel("<b>Pin Mapping</b>"))
        center_header.addStretch()
        self.chk_edit_numbers = QCheckBox("Edit Pin Numbers")
        self.chk_edit_numbers.setToolTip(
            "Rename the selected pin and its mapped footprint pad together"
        )
        self.chk_edit_numbers.stateChanged.connect(self._on_edit_numbers_toggled)
        center_header.addWidget(self.chk_edit_numbers)
        self.chk_edit_names = QCheckBox("Edit Pin Names")
        self.chk_edit_names.stateChanged.connect(self._on_edit_names_toggled)
        center_header.addWidget(self.chk_edit_names)
        table_layout.addLayout(center_header)
        
        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Pin Num", "Pin Name", "Mapped Pad"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        self.table.cellChanged.connect(self._on_cell_changed)
        
        table_layout.addWidget(self.table)
        
        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        self.btn_ok = QPushButton("OK")
        self.btn_ok.setFixedWidth(120)
        self.btn_ok.clicked.connect(self.accept)
        
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setFixedWidth(120)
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
        fp_header.addWidget(QLabel("<b>Footprint Preview</b>"))
        fp_reset = QPushButton("Reset View")
        fp_reset.setFixedWidth(120)
        fp_reset.clicked.connect(self._reset_fp_view)
        fp_header.addWidget(fp_reset)
        fp_header.addStretch()
        
        fp_layout.addLayout(fp_header)
        fp_layout.addWidget(self.fp_view)
        splitter.addWidget(fp_container)
        
        # Panel Ratios
        splitter.setSizes([400, 400, 600]) 
        layout.addWidget(splitter)

    def _reset_sym_view(self):
        self.sym_view.fitInView(self.sym_scene.itemsBoundingRect(), Qt.KeepAspectRatio)
        self.sym_view.scale(0.9, 0.9)

    def _reset_fp_view(self):
        self.fp_view.fitInView(self.fp_scene.itemsBoundingRect(), Qt.KeepAspectRatio)
        self.fp_view.scale(0.9, 0.9)

    def _load_data(self):
        """Parse symbol and footprint, populate scenes and table."""
        # 1. Symbol
        s_parser = SymbolParser(self.symbol_body)
        sym_data = s_parser.parse()
        self.symbol_pins_list = sym_data.pins
        self._populate_symbol_scene(sym_data)
        
        # 2. Footprint
        f_parser = FootprintParser(self.footprint_path)
        pads = f_parser.get_pads()
        self._populate_footprint_scene(pads)
            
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
            
        # Pins
        for pin in sym_data.pins:
            p_item = SymbolPinItem(pin)
            self.sym_scene.addItem(p_item)
            self.pin_items[pin.number] = p_item
            
            # Text Limit (Number only, placed near pin)
            t_num = self.sym_scene.addSimpleText(pin.number)
            t_num.setBrush(QBrush(QColor("black")))
            t_num.setScale(0.05) 
            t_num.setPos(pin.x, pin.y - 2.0)

    def _populate_footprint_scene(self, pads):
        for pad in pads:
            p_item = PadItem(pad)
            self.fp_scene.addItem(p_item)
            self.pad_items[pad.number] = p_item

    def _populate_table(self):
        # Sort pins by number naturally
        self.symbol_pins_list.sort(key=lambda p: (0, int(p.number)) if p.number.isdigit() else (1, p.number))

        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self.symbol_pins_list))
            for r, pin in enumerate(self.symbol_pins_list):
                # Pin Num (Initially ReadOnly, togglable)
                item_num = QTableWidgetItem(pin.number)
                item_num.setFlags(item_num.flags() ^ Qt.ItemIsEditable)
                item_num.setData(Qt.UserRole, pin.number)
                self.table.setItem(r, 0, item_num)

                # Pin Name (Initially ReadOnly, togglable)
                item_name = QTableWidgetItem(pin.name)
                item_name.setFlags(item_name.flags() ^ Qt.ItemIsEditable)
                self.table.setItem(r, 1, item_name)

                # Mapped Pad (Editable)
                default_map = pin.number if pin.number in self.pad_items else ""
                self.mapping[pin.number] = default_map
                item_pad = QTableWidgetItem(default_map)
                item_pad.setData(Qt.UserRole, default_map)
                self.table.setItem(r, 2, item_pad)
        finally:
            self.table.blockSignals(False)

    def showEvent(self, event):
        super().showEvent(event)
        self._reset_sym_view()
        self._reset_fp_view()

    def _on_edit_names_toggled(self, state):
        editable = (state == Qt.Checked)
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            flags = item.flags()
            if editable:
                flags |= Qt.ItemIsEditable
            else:
                flags &= ~Qt.ItemIsEditable
            item.setFlags(flags)

    def _on_edit_numbers_toggled(self, state):
        editable = (state == Qt.Checked)
        for r in range(self.table.rowCount()):
            pin_item = self.table.item(r, 0)
            flags = pin_item.flags()
            if editable:
                flags |= Qt.ItemIsEditable
            else:
                flags &= ~Qt.ItemIsEditable
            pin_item.setFlags(flags)

            # Mapping and renumbering represent different operations.  Lock the
            # mapped pad while renumbering so the selected pad is unambiguous.
            pad_item = self.table.item(r, 2)
            flags = pad_item.flags()
            if editable:
                flags &= ~Qt.ItemIsEditable
            else:
                flags |= Qt.ItemIsEditable
            pad_item.setFlags(flags)

    def _on_row_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows: return
        
        row = rows[0].row()
        pin_num = self.table.item(row, 0).text()
        mapped_pad = self.table.item(row, 2).text()
        
        # Highlight Pin
        for item in self.pin_items.values(): item.set_highlight(False)
        if pin_num in self.pin_items:
            self.pin_items[pin_num].set_highlight(True)
            
        # Highlight Pad
        for item in self.pad_items.values(): item.set_highlight(False)
        if mapped_pad in self.pad_items:
            self.pad_items[mapped_pad].set_highlight(True)
            
    def _on_cell_changed(self, row, col):
        pin_item = self.table.item(row, 0)
        original_pin_num = pin_item.data(Qt.UserRole)
        
        if col == 1: # Name
            new_name = self.table.item(row, 1).text().strip()
            self.name_mapping[original_pin_num] = new_name

        elif col == 0: # Pin Number
            new_number = pin_item.text().strip()
            mapped_pad_item = self.table.item(row, 2)
            if mapped_pad_item is None:
                return
            original_pad_num = mapped_pad_item.data(Qt.UserRole)

            self.pin_number_mapping[original_pin_num] = new_number
            if original_pad_num:
                self.pad_number_mapping[original_pad_num] = new_number

                # The table represents the resulting mapping, so keep it in sync
                # with the pad number that will be written to the footprint.
                self.table.blockSignals(True)
                mapped_pad_item.setText(new_number)
                self.table.blockSignals(False)
                self.mapping[original_pin_num] = new_number
            
        elif col == 2: # Mapped Pad
            mapped_pad_item = self.table.item(row, 2)
            new_pad = mapped_pad_item.text().strip()
            self.mapping[original_pin_num] = new_pad
            self.table.blockSignals(True)
            mapped_pad_item.setData(Qt.UserRole, new_pad)
            self.table.blockSignals(False)
            
            # Update highlights if selected
            current_rows = self.table.selectionModel().selectedRows()
            if current_rows and current_rows[0].row() == row:
                self._on_row_selected()

    def accept(self):
        """Reject incomplete pin/pad renames before any files are changed."""
        pad_renames = {}
        for r in range(self.table.rowCount()):
            pin_item = self.table.item(r, 0)
            original_pin_num = pin_item.data(Qt.UserRole)
            new_pin_num = pin_item.text().strip()
            if new_pin_num == original_pin_num:
                continue

            if not new_pin_num:
                QMessageBox.warning(self, "Invalid Pin Number", "Pin numbers cannot be empty.")
                return

            original_pad_num = self.table.item(r, 2).data(Qt.UserRole)
            if not original_pad_num:
                QMessageBox.warning(
                    self,
                    "Pad Not Found",
                    f"Pin {original_pin_num} has no mapped footprint pad to rename.",
                )
                return

            previous_number = pad_renames.get(original_pad_num)
            if previous_number and previous_number != new_pin_num:
                QMessageBox.warning(
                    self,
                    "Conflicting Pad Numbers",
                    f"Footprint pad {original_pad_num} cannot be renamed twice.",
                )
                return
            pad_renames[original_pad_num] = new_pin_num

        final_pad_numbers = [
            pad_renames.get(number, number) for number in self.pad_items
        ]
        if len(final_pad_numbers) != len(set(final_pad_numbers)):
            QMessageBox.warning(
                self,
                "Duplicate Pad Number",
                "The new pad number is already used by another footprint pad.",
            )
            return

        super().accept()

    def get_mapping_results(self):
        """Return mappings for existing remaps and paired pin/pad renames."""
        return (
            self.mapping,
            self.name_mapping,
            self.pin_number_mapping,
            self.pad_number_mapping,
        )
