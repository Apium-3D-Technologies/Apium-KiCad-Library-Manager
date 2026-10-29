"""Review recommendations while retaining exactly one selected mode per occurrence."""
from html import escape

from PyQt5.QtCore import Qt, QTimer, QEvent
from PyQt5.QtGui import QColor, QBrush, QPen, QPainterPath, QPalette
from PyQt5.QtWidgets import (QApplication, QAbstractItemView, QComboBox, QDialog,
                            QDialogButtonBox, QFrame, QGraphicsScene, QHeaderView,
                            QHBoxLayout, QLabel, QMessageBox, QPushButton, QSplitter,
                            QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout,
                            QWidget, QGridLayout, QGraphicsItem)

from ..localization import tr
from ..library_ops import update_symbol_pin_modes
from ..pin_mode_matching import CATEGORIES, match_pins
from ..pin_modes import build_research_prompt
from ..sexpr import parse
from ..symbol_parser import PIN_MODES, SymbolParser, SymbolPin
from .graphics_items import SymbolPinItem, ZoomableView
from ..ai_pin_matching import AIPinMatchingService, api_error
from ..pin_mode_matching import component_kind
from .ai_tasks import BackgroundTask, cancel_task, part_key, part_pending, settings_for


HELP_TEXT = {
    "input": "Signal input, for example an enable or ADC input.",
    "output": "Actively driven signal output, for example a logic gate output.",
    "bidirectional": "Can receive and drive signals, for example GPIO or SDA.",
    "tri_state": "Output with high, low and high-impedance states, for example a bus buffer.",
    "passive": "Passive terminal, for example a resistor, capacitor or connector contact.",
    "free": "Electrically inactive package lead, verified to have no internal connection.",
    "unspecified": "Electrical function has not yet been reliably determined.",
    "power_in": "Active device supply or ground input, for example VCC or VSS.",
    "power_out": "Provides power to other devices, for example an LDO output.",
    "open_collector": "Open-collector or open-drain signal output, for example power-good; normally needs a pull-up.",
    "open_emitter": "Open-emitter or open-source signal output; normally needs a pull-down.",
    "no_connect": "Must remain unconnected, for example an internal test pin.",
}


def link_color(widget):
    return "#66B5FF" if widget.palette().color(QPalette.Window).lightness() < 128 else "#005BBB"


class PinModeHelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Pin Mode Help"))
        self.resize(780, 590)
        layout = QVBoxLayout(self)
        text = QTextBrowser()
        text.setOpenExternalLinks(True)
        text.document().setDefaultStyleSheet("a { color: " + link_color(self) + "; }")
        rows = "".join("<tr><td><b>" + escape(tr(mode)) + "</b> (" + mode +
                       ")</td><td>" + escape(tr(HELP_TEXT[mode])) + "</td></tr>" for mode in PIN_MODES)
        note = tr("NC is not always no_connect: check whether the datasheet permits connections or forbids them. A schematic no-connect flag only marks a pin as unused in that circuit.")
        text.setHtml("<table cellspacing='12'>" + rows + "</table><p>" + escape(note) +
                     "</p><p><a href='https://docs.kicad.org/10.0/en/eeschema/eeschema.html#pin-electrical-types'>" +
                     escape(tr("KiCad documentation")) + "</a></p>")
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class PinModeMatchingDialog(QDialog):
    def __init__(self, snapshot, library, parent=None):
        super().__init__(parent)
        self.snapshot, self.library = snapshot, library
        self.selected_modes = {p.identity: p.mode for p in snapshot.pins}
        self.manual = set()
        self.matches = {}
        self.pin_items = {}
        self.combos = {}
        self._updating = False
        self.saved = False
        self._ai_task = None
        self.ai_result = None
        self.setWindowTitle(tr("Pin Mode Matching"))
        self.resize(1100, 850)
        self.setMinimumSize(800, 600)
        self._init_ui()
        self._update_count()
        self._render_preview()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        props = self.snapshot.metadata
        header = QHBoxLayout()
        info = QLabel(tr("{part} · {manufacturer} · {package} · {lcsc}",
                         part=props.get("MPN") or self.snapshot.name,
                         manufacturer=props.get("Manufacturer", ""), package=props.get("Package", ""),
                         lcsc=props.get("LCSC", "")))
        info.setTextFormat(Qt.PlainText)
        info.setWordWrap(True)
        header.addWidget(info, 1)
        self.help_button = QPushButton(tr("Help"))
        self.help_button.clicked.connect(self._show_help)
        header.addWidget(self.help_button)
        layout.addLayout(header)
        self.count_label = QLabel()
        self.count_label.setWordWrap(True)
        layout.addWidget(self.count_label)
        if self.snapshot.inherited:
            inherited = QLabel(tr("Inherited pins cannot be edited here. Only locally defined pins are listed; the base symbol is not modified."))
            inherited.setWordWrap(True)
            layout.addWidget(inherited)

        splitter = QSplitter(Qt.Vertical)
        preview = QFrame()
        preview_layout = QVBoxLayout(preview)
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel(tr("Symbol Preview")))
        self.unit_combo = QComboBox()
        units = sorted({p.unit for p in self.snapshot.pins if p.unit}) or [1]
        styles = sorted({p.body_style for p in self.snapshot.pins if p.body_style}) or [1]
        for unit in units:
            for style in styles:
                self.unit_combo.addItem(tr("Unit {unit} · Body {body}", unit=unit, body=style), (unit, style))
        self.unit_combo.currentIndexChanged.connect(self._render_preview)
        toolbar.addWidget(self.unit_combo)
        toolbar.addStretch()
        fit = QPushButton(tr("Fit"))
        fit.clicked.connect(self._fit)
        toolbar.addWidget(fit)
        preview_layout.addLayout(toolbar)
        self.scene = QGraphicsScene(self)
        self.scene.selectionChanged.connect(self._select_preview_pin)
        self.scene.setBackgroundBrush(QColor("#F5F5DC"))
        self.view = ZoomableView(self.scene)
        self.view.setMinimumHeight(140)
        preview_layout.addWidget(self.view)
        splitter.addWidget(preview)

        self.table = QTableWidget(len(self.snapshot.pins), 4)
        self.table.setHorizontalHeaderLabels([tr("Pin Number"), tr("Pin Name"),
                                              tr("Selected Pin Mode"), tr("Recommendations / Reason")])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        for column in (0, 1, 2):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.viewport().installEventFilter(self)
        self.table.horizontalHeader().sectionResized.connect(lambda *_: self._resize_recommendations())
        for row, pin in enumerate(self.snapshot.pins):
            for column, value in enumerate((pin.number, pin.name)):
                item = QTableWidgetItem(value)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                item.setToolTip(tr("Unit {unit} · Body {body}", unit=pin.unit, body=pin.body_style))
                self.table.setItem(row, column, item)
            combo = QComboBox()
            for mode in PIN_MODES:
                combo.addItem(tr(mode), mode)
            combo.setCurrentIndex(combo.findData(pin.mode))
            combo.currentIndexChanged.connect(lambda index, pin=pin, combo=combo: self._choose(pin.identity, combo.itemData(index)))
            # Selecting the same value is still an explicit manual decision.
            combo.activated.connect(lambda index, pin=pin, combo=combo: self._choose(pin.identity, combo.itemData(index)))
            self.combos[pin.identity] = combo
            self.table.setCellWidget(row, 2, combo)
            self.table.setItem(row, 3, QTableWidgetItem(tr("Select a component category to see recommendations.")))
            self.table.setRowHeight(row, 45)
        self.table.itemSelectionChanged.connect(self._select_row)
        splitter.addWidget(self.table)
        splitter.setSizes([240, 400])
        layout.addWidget(splitter, 1)

        layout.addWidget(QLabel(tr("Auto Match")))
        hint = QLabel(tr("Automatic matching preserves existing and manually selected modes. Click a recommendation to select it; only one selected mode is saved per pin."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        categories = QGridLayout()
        self.category_buttons = {}
        for index, category in enumerate(CATEGORIES):
            button = QPushButton(tr(category))
            if category == "MC":
                button.setToolTip(tr("Microcontroller"))
            button.clicked.connect(lambda checked=False, category=category: self.auto_match(category))
            button.setEnabled(bool(self.snapshot.pins))
            categories.addWidget(button, index // 5, index % 5)
            self.category_buttons[category] = button
        layout.addLayout(categories)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status_label)
        self.ai_info = QTextBrowser()
        self.ai_info.setMaximumHeight(140)
        self.ai_info.hide()
        layout.addWidget(self.ai_info)
        self.ai_sources = QTextBrowser()
        self.ai_sources.setMaximumHeight(70)
        self.ai_sources.setOpenExternalLinks(True)
        self.ai_sources.document().setDefaultStyleSheet("a { color: " + link_color(self) + "; }")
        self.ai_sources.hide()
        layout.addWidget(self.ai_sources)
        actions = QHBoxLayout()
        self.copy_button = QPushButton(tr("Copy LLM Prompt"))
        self.copy_button.clicked.connect(self.copy_prompt)
        self.reset_button = QPushButton(tr("Reset"))
        self.reset_button.clicked.connect(self.reset)
        self.save_button = QPushButton(tr("Save"))
        self.save_button.clicked.connect(self.save)
        self.save_button.setEnabled(bool(self.snapshot.pins))
        self.save_button.setDefault(False)
        actions.addWidget(self.copy_button)
        self.ai_button = QPushButton(tr("Ask ChatGPT"))
        self.ai_button.setEnabled(bool(self.snapshot.pins))
        self.ai_button.clicked.connect(self.ask_chatgpt)
        actions.addWidget(self.ai_button)
        actions.addStretch()
        actions.addWidget(self.reset_button)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)

    def _show_help(self):
        PinModeHelpDialog(self).exec_()

    def _choose(self, identity, mode):
        if self._updating:
            return
        self.manual.add(identity)
        self._set_mode(identity, mode)
        if identity in self.matches:
            row = next(i for i, pin in enumerate(self.snapshot.pins) if pin.identity == identity)
            self._recommendations(row, self.snapshot.pins[row], self.matches[identity])
        self._update_count()

    def _set_mode(self, identity, mode):
        self.selected_modes[identity] = mode
        self._updating = True
        try:
            combo = self.combos[identity]
            combo.setCurrentIndex(combo.findData(mode))
        finally:
            self._updating = False

    def _update_count(self):
        count = sum(mode == "unspecified" for mode in self.selected_modes.values())
        self.count_label.setText(tr("{count} pin(s) have an unspecified electrical type. Saving with unresolved pins is allowed.", count=count)
                                 if count else tr("All locally defined pins have a selected electrical type."))

    def auto_match(self, category):
        self.matches = match_pins(self.snapshot, category)
        for row, pin in enumerate(self.snapshot.pins):
            match = self.matches[pin.identity]
            if pin.mode == "unspecified" and pin.identity not in self.manual:
                self._set_mode(pin.identity, match.automatic_mode or "unspecified")
            self._recommendations(row, pin, match)
        self._update_count()

    def _recommendations(self, row, pin, match):
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(5, 3, 5, 3)
        box.setSpacing(3)
        for candidate in match.recommendations:
            line = QHBoxLayout()
            button = QPushButton(tr(candidate.mode))
            button.setToolTip(candidate.mode)
            button.setMaximumWidth(155)
            button.clicked.connect(lambda checked=False, identity=pin.identity, mode=candidate.mode: self._choose(identity, mode))
            line.addWidget(button)
            label = QLabel(tr("{origin}: {reason}", origin=tr(candidate.origin), reason=tr(candidate.reason)))
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            label.setToolTip(label.text())
            line.addWidget(label, 1)
            box.addLayout(line)
        notes = []
        if pin.identity in self.manual:
            notes.append(tr("Manual selection retained."))
        elif pin.mode != "unspecified":
            notes.append(tr("Existing mode retained."))
            if match.automatic_mode and match.automatic_mode != pin.mode:
                notes.append(tr("Existing mode differs from the recommendation."))
        if match.warning:
            notes.append(tr(match.warning))
        if not match.recommendations and not match.warning:
            notes.append(tr("Special pin: verify its electrical function before selecting a mode."))
        source = match.source or next((c.source for c in match.recommendations if c.source), "")
        if notes:
            note = QLabel(" ".join(notes))
            note.setTextFormat(Qt.PlainText)
            note.setWordWrap(True)
            box.addWidget(note)
        if source:
            link = QLabel("<a style='color:" + link_color(self) + "' href='" + escape(source, quote=True) + "'>" + escape(tr("Source")) + "</a>")
            link.setOpenExternalLinks(True)
            box.addWidget(link)
        self.table.item(row, 3).setText("")
        self.table.setCellWidget(row, 3, widget)
        self._resize_recommendations(row)

    def _resize_recommendations(self, row=None):
        width = max(150, self.table.columnWidth(3) - 2)
        rows = range(self.table.rowCount()) if row is None else (row,)
        for index in rows:
            widget = self.table.cellWidget(index, 3)
            if widget:
                self.table.setRowHeight(index, max(65, widget.layout().heightForWidth(width) + 8))

    def eventFilter(self, watched, event):
        if hasattr(self, "table") and watched is self.table.viewport() and event.type() == QEvent.Resize:
            QTimer.singleShot(0, self._resize_recommendations)
        return super().eventFilter(watched, event)

    def reset(self):
        self.manual.clear()
        self.matches.clear()
        for row, pin in enumerate(self.snapshot.pins):
            self._set_mode(pin.identity, pin.mode)
            self.table.removeCellWidget(row, 3)
            self.table.item(row, 3).setText(tr("Select a component category to see recommendations."))
            self.table.setRowHeight(row, 45)
        self.status_label.clear()
        self.ai_info.clear()
        self.ai_info.hide()
        self.ai_sources.clear()
        self.ai_sources.hide()
        self.ai_result = None
        self._update_count()

    def copy_prompt(self):
        QApplication.clipboard().setText(build_research_prompt(self.snapshot, self.selected_modes))
        self.status_label.setText(tr("English research prompt copied to the clipboard."))

    def ask_chatgpt(self):
        if self._ai_task is not None:
            return
        key = part_key(self.library, self.snapshot.name) if self.library is not None else ("staging", id(self))
        if part_pending(key):
            self.ai_info.setPlainText(tr("AI matching is already running for this part."))
            self.ai_info.show()
            return
        settings = settings_for(self)
        modes = dict(self.selected_modes)
        service = AIPinMatchingService()
        self.ai_info.setPlainText(tr("Researching pin functions with OpenAI..."))
        self.ai_info.show()
        self.ai_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.reset_button.setEnabled(False)
        self._ai_task = BackgroundTask(lambda: service.match(self.snapshot, settings, modes),
                                       self, self._ai_completed, key=key)
        self._ai_task.finished.connect(self._ai_finished)
        self._ai_task.start()

    def _ai_completed(self, result, error):
        self.apply_ai_result(api_error(error) if error else result)

    def _ai_finished(self):
        self._ai_task = None
        self.ai_button.setEnabled(bool(self.snapshot.pins))
        self.save_button.setEnabled(bool(self.snapshot.pins))
        self.reset_button.setEnabled(True)

    def apply_ai_result(self, result, threshold=None):
        """Prefill only; neither accept the dialog nor write the library."""
        self.ai_result = result
        category = component_kind(self.snapshot.metadata, self.snapshot.pins)
        self.auto_match(category if category in CATEGORIES else "IC")
        for row, pin in enumerate(self.snapshot.pins):
            suggestion = result.suggestions.get(pin.identity)
            if suggestion is None:
                continue
            if pin.identity not in self.manual:
                self._set_mode(pin.identity, suggestion.mode)
            widget = self.table.cellWidget(row, 3)
            if widget is not None:
                widget.hide()
            self.table.removeCellWidget(row, 3)
            self.table.item(row, 3).setText(suggestion.reason +
                (" " + tr("Manual selection retained.") if pin.identity in self.manual else ""))
            self.table.item(row, 3).setToolTip(suggestion.reason)
            self.table.setRowHeight(row, 65)
        threshold = settings_for(self).minimum_confidence if threshold is None else threshold
        lines = []
        if result.confidence is not None:
            lines.append(tr("AI confidence (model estimate): {value}%", value=result.confidence))
        if result.confidence_reason:
            lines.append(result.confidence_reason)
        reasons = result.review_reasons(threshold, translate=True)
        if reasons:
            lines.append(tr("Automatic matching requires review:") + "\n" + "\n".join(tr(r) for r in reasons))
        else:
            lines.append(tr("Review the suggestions, then Save / Apply to accept them."))
        self.ai_info.setPlainText("\n".join(lines))
        self.ai_info.show()
        self.ai_sources.setHtml(" · ".join("<a href='" + escape(source["url"], quote=True) + "'>" +
                                            escape(source["title"]) + "</a>" for source in result.sources))
        self.ai_sources.setVisible(bool(result.sources))
        self._update_count()

    def save(self):
        changes = {p.identity: self.selected_modes[p.identity] for p in self.snapshot.pins
                   if self.selected_modes[p.identity] != p.mode}
        try:
            if self.library is not None and changes:
                from .git_dialogs import OperationDialog
                def write_modes():
                    try:
                        update_symbol_pin_modes(self.library, self.snapshot.name, changes, self.snapshot.file_hash)
                    except Exception as error:
                        return error
                operation = OperationDialog(tr("Saving pin modes..."),
                    write_modes, self)
                operation.exec_()
                if not operation.successful:
                    return
                if isinstance(operation.result_value, Exception):
                    raise operation.result_value
        except Exception as error:
            self.status_label.setText(tr(str(error)))
            QMessageBox.warning(self, tr("Could not save pin modes"), tr(str(error)))
            return
        self.saved = True
        self.accept()

    def done(self, result):
        cancel_task(self._ai_task)
        super().done(result)

    def _render_preview(self, *_):
        if not hasattr(self, "scene"):
            return
        unit, style = self.unit_combo.currentData() or (0, 0)
        root = parse(self.snapshot.body)
        fragments = []
        for node in root.children:
            if node.kind != "symbol":
                fragments.append(self.snapshot.body[node.start:node.end])
                continue
            import re
            match = re.search(r"_(\d+)_(\d+)$", node.value())
            if match and int(match[1]) in (0, unit) and int(match[2]) in (0, style):
                fragments.append(self.snapshot.body[node.start:node.end])
        data = SymbolParser('(symbol "preview" ' + " ".join(fragments) + ')').parse().for_scene()
        self.scene.clear()
        self.pin_items.clear()
        pen = QPen(QColor("#8B0000"), 0.25)
        for rect in data.rectangles:
            self.scene.addRect(min(rect.start[0], rect.end[0]), min(rect.start[1], rect.end[1]),
                               abs(rect.end[0]-rect.start[0]), abs(rect.end[1]-rect.start[1]), pen)
        for line in data.lines:
            path = QPainterPath()
            if line.points:
                path.moveTo(*line.points[0])
                for point in line.points[1:]:
                    path.lineTo(*point)
            self.scene.addPath(path, pen)
        for circle in data.circles:
            cx, cy = circle.center
            self.scene.addEllipse(cx-circle.radius, cy-circle.radius, 2*circle.radius, 2*circle.radius, pen)
        for pin in self.snapshot.pins:
            if pin.unit not in (0, unit) or pin.body_style not in (0, style):
                continue
            item = SymbolPinItem(SymbolPin(pin.number, pin.name, pin.x, -pin.y, pin.rotation, pin.length, "", pin.mode))
            item.setFlag(QGraphicsItem.ItemIsSelectable, True)
            item.setToolTip(pin.number + ": " + pin.name)
            self.scene.addItem(item)
            self.pin_items[pin.identity] = item
            label = self.scene.addSimpleText(pin.number + " · " + pin.name)
            label.setBrush(QBrush(QColor("black")))
            label.setScale(0.055)
            label.setPos(pin.x, -pin.y - 1.5)
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-2000, -2000, 2000, 2000))
        self._highlight()
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        rect = self.scene.itemsBoundingRect()
        if not rect.isEmpty():
            self.view.fitInView(rect, Qt.KeepAspectRatio)
            self.view.scale(0.9, 0.9)

    def _select_row(self):
        row = self.table.currentRow()
        if row < 0:
            return
        pin = self.snapshot.pins[row]
        unit, style = self.unit_combo.currentData() or (0, 0)
        if (pin.unit and pin.unit != unit) or (pin.body_style and pin.body_style != style):
            for i in range(self.unit_combo.count()):
                u, b = self.unit_combo.itemData(i)
                if (not pin.unit or pin.unit == u) and (not pin.body_style or pin.body_style == b):
                    self.unit_combo.setCurrentIndex(i)
                    break
        self._highlight()

    def _highlight(self):
        row = self.table.currentRow()
        identity = self.snapshot.pins[row].identity if row >= 0 else None
        for key, item in self.pin_items.items():
            item.set_highlight(key == identity)

    def _select_preview_pin(self):
        selected = self.scene.selectedItems()
        for row, pin in enumerate(self.snapshot.pins):
            if self.pin_items.get(pin.identity) in selected:
                self.table.selectRow(row)
                break

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._fit)
