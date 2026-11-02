"""PCB logo import and immutable-family management with background conversion."""
from pathlib import Path

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QBrush, QPen, QPainterPath, QPixmap, QImage
from PyQt5.QtWidgets import (QDialog, QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                            QFormLayout, QGroupBox, QLabel, QLineEdit, QPushButton,
                            QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QListWidget, QListWidgetItem,
                            QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QSplitter,
                            QGraphicsScene, QFileDialog, QMessageBox, QDialogButtonBox)

from ..logo_geometry import (LogoRecipe, LogoError, LogoCancelled, convert_logo, load_geometry,
                             footprint_name, logo_name, DEFAULT_SIZES, SUPPORTED, size_text, checkpoint)
from ..logo_catalog import (families, family_state, search_families, load_presets, stored_geometry,
                            safe_asset, digest)
from ..logo_ops import create_family, add_variants, deletion_files, delete_variants, save_presets
from ..library_transactions import file_hash
from ..localization import tr
from .graphics_items import ZoomableView
from .git_dialogs import prepare_kicad_migrations


class LogoTask(QThread):
    completed = pyqtSignal(object, object)

    def __init__(self, function, parent):
        super().__init__(parent)
        self.function = function

    def run(self):
        try:
            value = self.function(self.isInterruptionRequested)
        except Exception as error:
            self.completed.emit(None, error)
        else:
            self.completed.emit(value, None)


class VariantSelector(QGroupBox):
    changed = pyqtSignal()
    save_defaults = pyqtSignal()

    def __init__(self, sizes=DEFAULT_SIZES):
        super().__init__(tr("Sizes and PCB layers"))
        layout = QVBoxLayout(self)
        explanation = QLabel(tr("Size = longest side in mm; proportions are preserved."))
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.sizes = QListWidget()
        self.sizes.setMaximumHeight(135)
        self.set_sizes(sizes)
        self.sizes.itemChanged.connect(lambda item: self.changed.emit())
        layout.addWidget(self.sizes)
        row = QHBoxLayout()
        self.custom_size = QDoubleSpinBox()
        self.custom_size.setRange(.001, 1000)
        self.custom_size.setDecimals(3)
        self.custom_size.setValue(10)
        self.custom_size.setSuffix(" mm")
        row.addWidget(self.custom_size)
        add = QPushButton(tr("Add size"))
        add.clicked.connect(lambda: self.add_size(self.custom_size.value()))
        row.addWidget(add)
        layout.addLayout(row)
        save = QPushButton(tr("Save as library default"))
        save.clicked.connect(self.save_defaults.emit)
        layout.addWidget(save)
        grid = QGridLayout()
        grid.addWidget(QLabel(tr("Front side")), 0, 1)
        grid.addWidget(QLabel(tr("Back side")), 0, 2)
        self.layers = {}
        modes = (("SilkS", tr("Silkscreen")), ("Cu", tr("Covered copper")),
                 ("CuMask", tr("Exposed copper + mask opening")), ("Mask", tr("Mask opening only")))
        for row_number, (mode, label) in enumerate(modes, 1):
            title = QLabel(label)
            title.setWordWrap(True)
            title.setMaximumWidth(140)
            grid.addWidget(title, row_number, 0)
            for column, side in enumerate(("F", "B"), 1):
                text = side + "." + mode if mode != "CuMask" else side + ".Cu + " + side + ".Mask"
                checkbox = QCheckBox(text)
                checkbox.setChecked(side == "F" and mode == "SilkS")
                checkbox.toggled.connect(self.changed.emit)
                grid.addWidget(checkbox, row_number, column)
                self.layers[(side, mode)] = checkbox
        layout.addLayout(grid)

    def set_sizes(self, sizes):
        self.sizes.blockSignals(True)
        self.sizes.clear()
        for value in sorted(set(sizes)):
            item = QListWidgetItem(size_text(value) + " mm")
            item.setData(Qt.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.sizes.addItem(item)
        self.sizes.blockSignals(False)

    def add_size(self, value):
        value = round(value, 3)
        values = [self.sizes.item(i).data(Qt.UserRole) for i in range(self.sizes.count())]
        if value in values:
            self.sizes.item(values.index(value)).setCheckState(Qt.Checked)
            return
        item = QListWidgetItem(size_text(value) + " mm")
        item.setData(Qt.UserRole, value)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked)
        self.sizes.addItem(item)
        self.changed.emit()

    def values(self):
        return [self.sizes.item(i).data(Qt.UserRole) for i in range(self.sizes.count())
                if self.sizes.item(i).checkState() == Qt.Checked]

    def selections(self):
        return [key for key, checkbox in self.layers.items() if checkbox.isChecked()]


class LogoPreview(ZoomableView):
    def __init__(self, parent=None):
        super().__init__(QGraphicsScene(parent), parent)
        self.scene().setBackgroundBrush(QColor("#202020"))
        self.setMinimumHeight(140)

    def fit(self):
        bounds = self.scene().itemsBoundingRect()
        if not bounds.isEmpty():
            self.fitInView(bounds.adjusted(-bounds.width() * .12, -bounds.height() * .12,
                                           bounds.width() * .12, bounds.height() * .12), Qt.KeepAspectRatio)

    def image(self, image):
        self.scene().clear()
        self.scene().addPixmap(QPixmap.fromImage(image))
        QTimer.singleShot(0, self.fit)

    def motif(self, geometry, size=10, side="F", mode="SilkS"):
        self.scene().clear()
        shape, info = load_geometry(geometry)
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        for polygon in shape.geoms:
            for ring in [polygon.exterior, *polygon.interiors]:
                points = list(ring.coords)
                path.moveTo(points[0][0] * size * (-1 if side == "B" else 1), points[0][1] * size)
                for x, y in points[1:]:
                    path.lineTo(x * size * (-1 if side == "B" else 1), y * size)
                path.closeSubpath()
        color = {"SilkS": "#f3f1e6", "Cu": "#8d996b", "CuMask": "#ddbc62", "Mask": "#65a9bd"}[mode]
        self.scene().addPath(path, QPen(Qt.NoPen), QBrush(QColor(color)))
        self.scene().addRect(-info["width"] * size / 2, -info["height"] * size / 2,
                             info["width"] * size, info["height"] * size, QPen(Qt.NoPen), QBrush(Qt.NoBrush))
        QTimer.singleShot(0, self.fit)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class AddLogoVariantsDialog(QDialog):
    def __init__(self, sizes, family, geometry, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Add logo sizes / layers"))
        self.resize(800, 650)
        layout = QVBoxLayout(self)
        name = QLabel(family.name)
        name.setTextFormat(Qt.PlainText)
        layout.addWidget(name)
        self.selector = VariantSelector(sizes)
        layout.addWidget(self.selector)
        self.count = QLabel()
        self.count.setWordWrap(True)
        layout.addWidget(self.count)
        self.family, self.geometry = family, geometry
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.selector.changed.connect(self.update_count)
        self.update_count()

    def update_count(self):
        existing = {(round(v.size, 3), v.side, v.mode) for v in self.family.variants}
        plans = [(size, side, mode) for size in self.selector.values() for side, mode in self.selector.selections()]
        new = [plan for plan in plans if plan not in existing]
        try:
            names = [footprint_name(self.family.name, self.geometry, *plan) for plan in new]
        except LogoError as error:
            self.count.setText(str(error))
            self.ok_button.setEnabled(False)
            return
        self.ok_button.setEnabled(bool(plans))
        self.count.setText(tr("{count} new footprint(s); existing variants are skipped.", count=len(new)) + "\n" +
                           "\n".join(names[:5]) + ("\n…" if len(names) > 5 else ""))

    def accept(self):
        if not self.ok_button.isEnabled():
            return
        super().accept()


class LogoDialog(QDialog):
    saved = pyqtSignal()

    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle(tr("Add PCB Logo"))
        self.resize(1250, 900)
        self.setMinimumSize(1050, 760)
        self.worker = None
        self.task_kind = ""
        self.pending_conversion = False
        self.pending_family = False
        self.closing = False
        self.converted = None
        self.catalog = []
        self.selected_family = None
        self.family_geometry = None
        self.family_expected = None
        self.variant_plans = []
        self.presets = list(DEFAULT_SIZES)
        self.presets_expected = None
        self.source_path = ""
        self._create_ui()
        self.setAcceptDrops(True)
        # File drops anywhere in this window belong to the logo importer,
        # including over text fields, graphics views and the library table.
        for widget in self.findChildren(QWidget):
            widget.setAcceptDrops(False)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(350)
        self.debounce.timeout.connect(self.convert)
        for widget in (self.threshold, self.conversion_mode, self.quality, self.invert, self.crop):
            signal = (widget.valueChanged if isinstance(widget, QSpinBox) else widget.currentIndexChanged
                      if isinstance(widget, QComboBox) else widget.toggled)
            signal.connect(self.queue_conversion)
        self.reload_catalog()

    def _create_ui(self):
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        tab_font = self.tabs.tabBar().font()
        tab_font.setBold(True)
        self.tabs.tabBar().setFont(tab_font)
        self.tabs.addTab(self._import_ui(), tr("New logo"))
        self.tabs.addTab(self._catalog_ui(), tr("Logo library"))
        layout.addWidget(self.tabs)
        self.status = QLabel(tr("Choose one SVG, PNG, JPG, DXF or BMP image."))
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)

    def _import_ui(self):
        page = QWidget()
        row = QHBoxLayout(page)
        controls = QWidget()
        controls.setMinimumWidth(480)
        controls.setMaximumWidth(500)
        form = QVBoxLayout(controls)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        browse = QPushButton(tr("Choose image…"))
        browse.clicked.connect(self.browse)
        form.addWidget(browse)
        self.source_label = QLabel()
        self.source_label.setTextFormat(Qt.PlainText)
        self.source_label.setWordWrap(True)
        self.source_label.hide()
        form.addWidget(self.source_label)
        inputs = QFormLayout()
        inputs.setVerticalSpacing(6)
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("Your logo name"))
        self.description = QLineEdit()
        self.keywords = QLineEdit()
        inputs.addRow(tr("Logo name:"), self.name)
        inputs.addRow(tr("Description:"), self.description)
        inputs.addRow(tr("Search terms:"), self.keywords)
        self.conversion_mode = QComboBox()
        for title, value in ((tr("Automatic"), "auto"), (tr("Brightness"), "brightness"), (tr("Alpha / transparency"), "alpha")):
            self.conversion_mode.addItem(title, value)
        inputs.addRow(tr("Foreground:"), self.conversion_mode)
        self.threshold = QSpinBox()
        self.threshold.setRange(1, 254)
        self.threshold.setValue(128)
        inputs.addRow(tr("Threshold:"), self.threshold)
        self.quality = QComboBox()
        for title, value in ((tr("Draft (1024 px)"), "draft"), (tr("Normal (2048 px)"), "normal"), (tr("Fine (4096 px)"), "fine")):
            self.quality.addItem(title, value)
        self.quality.setCurrentIndex(1)
        inputs.addRow(tr("Quality:"), self.quality)
        form.addLayout(inputs)
        self.invert = QCheckBox(tr("Invert"))
        self.crop = QCheckBox(tr("Crop Image"))
        self.crop.setChecked(True)
        options = QHBoxLayout()
        options.addWidget(self.invert)
        options.addWidget(self.crop)
        options.addStretch()
        form.addLayout(options)
        self.selector = VariantSelector()
        self.selector.changed.connect(self.update_plans)
        self.selector.save_defaults.connect(lambda: self.save_defaults(self.selector))
        form.addWidget(self.selector)
        self.create_button = QPushButton(tr("Create logo family"))
        self.create_button.clicked.connect(self.create)
        self.create_button.setEnabled(False)
        form.addStretch()
        form.addWidget(self.create_button)
        row.addWidget(controls)
        right = QVBoxLayout()
        images = QHBoxLayout()
        self.original_preview, self.mask_preview = LogoPreview(self), LogoPreview(self)
        for title, view in ((tr("Original image"), self.original_preview), (tr("Converted motif"), self.mask_preview)):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            column.addWidget(view)
            images.addLayout(column)
        right.addLayout(images, 1)
        self.dimensions = QLabel(tr("PCB preview"))
        self.dimensions.setTextFormat(Qt.PlainText)
        right.addWidget(self.dimensions)
        self.pcb_preview = LogoPreview(self)
        right.addWidget(self.pcb_preview, 2)
        self.plan_list = QComboBox()
        self.plan_list.currentIndexChanged.connect(self.update_pcb_preview)
        right.addWidget(self.plan_list)
        self.plan_count = QLabel()
        right.addWidget(self.plan_count)
        note = QLabel(tr("Mask shapes are openings. Copper artwork has no electrical net. Back artwork is mirrored in the board-front preview."))
        note.setWordWrap(True)
        right.addWidget(note)
        row.addLayout(right, 1)
        self.name.textChanged.connect(self.update_plans)
        return page

    def _catalog_ui(self):
        page = QWidget()
        row = QHBoxLayout(page)
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search logos, sizes and layers"))
        self.search.textChanged.connect(self.filter_catalog)
        left.addWidget(self.search)
        self.family_list = QListWidget()
        self.family_list.setMaximumWidth(300)
        self.family_list.currentItemChanged.connect(self.select_family)
        left.addWidget(self.family_list)
        refresh = QPushButton(tr("Reload logos"))
        refresh.clicked.connect(self.reload_catalog)
        left.addWidget(refresh)
        row.addLayout(left)
        right = QVBoxLayout()
        self.family_title = QLabel(tr("Select a logo family."))
        self.family_title.setTextFormat(Qt.PlainText)
        right.addWidget(self.family_title)
        self.library_preview = LogoPreview(self)
        right.addWidget(self.library_preview, 1)
        self.variants = QTableWidget(0, 5)
        self.variants.setHorizontalHeaderLabels([tr("Select"), tr("Footprint"), tr("Size"), tr("Layer"), tr("Status")])
        self.variants.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.variants.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.variants.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.variants.verticalHeader().hide()
        self.variants.itemSelectionChanged.connect(self.preview_existing)
        right.addWidget(self.variants, 1)
        actions = QHBoxLayout()
        self.add_variants_button = QPushButton(tr("Add sizes / layers"))
        self.add_variants_button.clicked.connect(self.add_existing)
        self.delete_variants_button = QPushButton(tr("Delete selected variants"))
        self.delete_variants_button.clicked.connect(lambda: self.remove_existing(False))
        self.delete_family_button = QPushButton(tr("Delete family and sources"))
        self.delete_family_button.clicked.connect(lambda: self.remove_existing(True))
        for button in (self.add_variants_button, self.delete_variants_button, self.delete_family_button):
            button.setEnabled(False)
            actions.addWidget(button)
        right.addLayout(actions)
        notice = QLabel(tr("A family is immutable. Only sizes and layer variants can be added or removed. To change the logo, delete the family and import a new one."))
        notice.setWordWrap(True)
        right.addWidget(notice)
        row.addLayout(right, 1)
        return page

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose logo image"), "", "Images (*.svg *.png *.jpg *.jpeg *.dxf *.bmp)")
        if path:
            self.set_source(path)

    def set_source(self, path):
        self.source_path = str(path)
        self.source_label.setText(Path(path).name)
        self.source_label.setToolTip(str(path))
        self.source_label.show()
        if not self.name.text().strip():
            self.name.setText(Path(path).stem)
        self.tabs.setCurrentIndex(0)
        self.queue_conversion()

    def _dropped_file(self, event):
        if self.closing or (self.worker is not None and self.task_kind == "write"):
            return None
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = Path(urls[0].toLocalFile())
            if path.suffix.lower() in SUPPORTED and path.is_file():
                return path
        return None

    def dragEnterEvent(self, event):
        if self._dropped_file(event) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        path = self._dropped_file(event)
        if path is not None:
            self.set_source(path)
            event.acceptProposedAction()
        else:
            event.ignore()

    def queue_conversion(self, *args):
        self.converted = None
        self.create_button.setEnabled(False)
        self.debounce.start()

    def recipe(self):
        return LogoRecipe(self.conversion_mode.currentData(), self.threshold.value(), self.invert.isChecked(),
                          self.crop.isChecked(), self.quality.currentData())

    def convert(self):
        if self.worker is not None:
            self.pending_conversion = True
            if self.task_kind == "convert":
                self.worker.requestInterruption()
            return
        path = self.source_path
        if not path:
            return
        recipe = self.recipe()
        self._start("convert", lambda cancel: convert_logo(path, recipe, cancel), self.converted_ready)

    def converted_ready(self, value):
        # An input change invalidates the worker even before its debounce fires.
        if self.pending_conversion or self.debounce.isActive():
            return
        self.converted = value
        self.original_preview.image(value.original)
        self.mask_preview.image(QImage.fromData(value.preview, "PNG"))
        self.status.setText(tr("Converted at {width} × {height} px. Verify the motif before saving.",
                               width=value.resolution[0], height=value.resolution[1]) +
                            ("\n" + "\n".join(tr(w) for w in value.warnings) if value.warnings else ""))
        self.update_plans()

    def update_plans(self):
        if not hasattr(self, "plan_list"):
            return
        self.plan_list.blockSignals(True)
        self.plan_list.clear()
        self.variant_plans = []
        try:
            if self.converted and self.name.text().strip():
                for size in self.selector.values():
                    for side, mode in self.selector.selections():
                        name = footprint_name(self.name.text(), self.converted.geometry, size, side, mode)
                        self.plan_list.addItem(name, (size, side, mode))
                        self.variant_plans.append((size, side, mode))
        except (LogoError, ValueError):
            self.plan_list.clear()
        self.plan_list.blockSignals(False)
        self.plan_count.setText(tr("{count} footprint(s) will be created.", count=self.plan_list.count()))
        if self.plan_list.count() and logo_name(self.name.text()) != self.name.text().strip():
            self.plan_count.setText(self.plan_count.text() + "\n" + tr("Filename name part: {name}", name=logo_name(self.name.text())))
        self.create_button.setEnabled(self.worker is None and self.plan_list.count() > 0)
        self.update_pcb_preview()

    def update_pcb_preview(self, *args):
        plan = self.plan_list.currentData()
        if plan and self.converted:
            size, side, mode = plan
            self.pcb_preview.motif(self.converted.geometry, size, side, mode)
            _, info = load_geometry(self.converted.geometry)
            self.dimensions.setText(tr("PCB preview: {width} × {height} mm · {side} / {mode}",
                                       width=size_text(info["width"] * size), height=size_text(info["height"] * size), side=side, mode=mode) +
                                    "\n" + tr("Source detail grid: approximately {step} mm at this size.", step=f"{size / max(info['resolution']):.4f}"))

    def _start(self, kind, function, callback):
        if self.worker is not None:
            return False
        self.task_kind = kind
        self.status.setText(tr("Working; please wait..."))
        self.create_button.setEnabled(False)
        self.worker = LogoTask(function, self)
        self._result = (None, None)
        self._callback = callback
        self.worker.completed.connect(lambda value, error: setattr(self, "_result", (value, error)))
        self.worker.finished.connect(self._finished)
        if kind == "write":
            self.tabs.setEnabled(False)
        self.worker.start()
        return True

    def _finished(self):
        worker = self.worker
        self.worker = None
        self.tabs.setEnabled(True)
        worker.deleteLater()
        value, error = self._result
        if self.closing:
            super().reject()
            return
        if error is not None and not isinstance(error, LogoCancelled):
            self.status.setText(tr(str(error)))
            if self.task_kind != "convert":
                QMessageBox.warning(self, tr("PCB Logo"), tr(str(error)))
        elif error is None:
            self._callback(value)
        if self.pending_conversion:
            self.pending_conversion = False
            QTimer.singleShot(0, self.convert)
        elif self.pending_family and self.worker is None:
            self.pending_family = False
            QTimer.singleShot(0, lambda: self.select_family(self.family_list.currentItem()))
        else:
            self.create_button.setEnabled(self.converted is not None and self.plan_list.count() > 0)
        if self.worker is None and self.status.text() == tr("Working; please wait..."):
            self.status.setText(tr("Choose one SVG, PNG, JPG, DXF or BMP image.") if self.tabs.currentIndex() == 0
                                else tr("Select a logo family."))

    def _write(self, function, callback):
        if self.worker is not None:
            return
        if not prepare_kicad_migrations(self.library, self):
            return
        self._start("write", function, callback)

    def create(self):
        if not self.converted or not self.variant_plans or self.worker is not None:
            return
        converted, name = self.converted, self.name.text().strip()
        sizes, selections = self.selector.values(), self.selector.selections()
        description, keywords = self.description.text(), self.keywords.text()
        if converted.warnings and QMessageBox.question(self, tr("Verify logo preview"),
                "\n".join(tr(w) for w in converted.warnings) + "\n\n" + tr("Does the preview match the intended logo?"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self._write(lambda cancel: create_family(self.library, converted, name, sizes, selections, description, keywords, cancel),
                    self.created)

    def created(self, result):
        self.saved.emit()
        self.status.setText(tr("Created {count} logo footprint(s).", count=result[1]))
        self.tabs.setCurrentIndex(1)
        self.reload_catalog(result[0])

    def reload_catalog(self, selected_id=None):
        if self.worker is not None:
            return
        if not isinstance(selected_id, str):
            selected_id = self.selected_family.id if self.selected_family else None
        def load(cancel):
            checkpoint(cancel)
            path = self.library.logo_assets / "presets.json"
            return families(self.library, False), load_presets(self.library), file_hash(path) if path.exists() else None
        def loaded(value):
            self.catalog, self.presets, self.presets_expected = value
            self.selector.set_sizes(self.presets)
            self.filter_catalog()
            for index in range(self.family_list.count()):
                if self.family_list.item(index).data(Qt.UserRole).id == selected_id:
                    self.family_list.setCurrentRow(index)
                    break
            self.update_plans()
        self._start("catalog", load, loaded)

    def filter_catalog(self, *args):
        self.family_list.clear()
        for family in search_families(self.catalog, self.search.text()):
            item = QListWidgetItem(family.name + f" ({len(family.variants)})")
            item.setData(Qt.UserRole, family)
            self.family_list.addItem(item)

    def select_family(self, item, previous=None):
        self.selected_family = item.data(Qt.UserRole) if item else None
        self.family_geometry, self.family_expected = None, None
        self.variants.setRowCount(0)
        for button in (self.add_variants_button, self.delete_variants_button, self.delete_family_button):
            button.setEnabled(False)
        if not self.selected_family:
            return
        family = self.selected_family
        self.family_title.setText(family.name + "\n" + family.description)
        def load(cancel):
            checkpoint(cancel)
            return (stored_geometry(self.library, family), family_state(self.library, family.id),
                    {v.id: (self.library.footprints / v.filename).read_text(encoding="utf-8")
                     for v in family.variants if (self.library.footprints / v.filename).exists()})
        def loaded(result):
            if not self.selected_family or self.selected_family.id != family.id:
                return
            self.family_geometry, self.family_expected, self.family_texts = result
            self.variants.setRowCount(len(family.variants))
            for row, variant in enumerate(family.variants):
                select = QTableWidgetItem()
                select.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                select.setCheckState(Qt.Unchecked)
                select.setData(Qt.UserRole, variant.id)
                self.variants.setItem(row, 0, select)
                path = (self.library.footprints / variant.filename).relative_to(self.library.root).as_posix()
                status = tr("Generated") if result[1].get(path) == variant.generated_hash else tr("Manually modified or missing")
                for col, text in enumerate((variant.filename, size_text(variant.size) + " mm", variant.side + " / " + variant.mode, status), 1):
                    entry = QTableWidgetItem(text)
                    entry.setToolTip(text)
                    self.variants.setItem(row, col, entry)
            for button in (self.add_variants_button, self.delete_variants_button, self.delete_family_button):
                button.setEnabled(True)
            if family.variants:
                self.variants.selectRow(0)
            else:
                self.library_preview.motif(self.family_geometry)
        if self.worker is not None:
            self.pending_family = True
        else:
            self._start("family", load, loaded)

    def preview_existing(self):
        row = self.variants.currentRow()
        if self.selected_family and self.family_geometry and 0 <= row < len(self.selected_family.variants):
            variant = self.selected_family.variants[row]
            self.family_title.setText(self.selected_family.name + "\n" + self.selected_family.description + "\n" +
                                      tr("Board-front preview · {side} / {mode}", side=variant.side, mode=variant.mode))
            from ..sexpr import parse
            from .footprint_graphics import add_footprint_graphics
            text = self.family_texts.get(variant.id)
            self.library_preview.scene().clear()
            if text:
                try:
                    items = add_footprint_graphics(self.library_preview.scene(), text)
                    color = {"SilkS": "#f3f1e6", "Cu": "#8d996b", "CuMask": "#ddbc62", "Mask": "#65a9bd"}[variant.mode]
                    # Union only the preview fills to avoid antialiasing seams;
                    # keep the exact stored geometry and any manual decorations.
                    from shapely import Polygon, union_all
                    from ..change_review import child
                    groups, starts = {}, set()
                    for node in parse(text).children:
                        fill = child(node, "fill")
                        if node.kind != "fp_poly" or not fill or fill.value() not in ("solid", "yes"):
                            continue
                        points = child(node, "pts")
                        polygon = Polygon([(float(p.value()), float(p.value(2))) for p in points.children])
                        if not polygon.is_valid:
                            continue
                        layer = child(node, "layer").value()
                        groups.setdefault(layer, []).append(polygon)
                        starts.add(node.start)
                    for item in items:
                        if item.data(1) in starts:
                            self.library_preview.scene().removeItem(item)
                            continue
                        if hasattr(item, "brush") and item.brush().style() != Qt.NoBrush:
                            item.setBrush(QBrush(QColor(color)))
                    for polygons in groups.values():
                        shape = union_all(polygons)
                        parts = list(shape.geoms) if shape.geom_type == "MultiPolygon" else [shape]
                        path = QPainterPath()
                        path.setFillRule(Qt.OddEvenFill)
                        for polygon in parts:
                            for ring in [polygon.exterior, *polygon.interiors]:
                                points = list(ring.coords)
                                path.moveTo(*points[0])
                                for point in points[1:]:
                                    path.lineTo(*point)
                                path.closeSubpath()
                        self.library_preview.scene().addPath(path, QPen(Qt.NoPen), QBrush(QColor(color)))
                    _, info = load_geometry(self.family_geometry)
                    size = variant.size
                    self.library_preview.scene().addRect(-info["width"] * size / 2, -info["height"] * size / 2,
                        info["width"] * size, info["height"] * size, QPen(Qt.NoPen), QBrush(Qt.NoBrush))
                    QTimer.singleShot(0, self.library_preview.fit)
                except (ValueError, ArithmeticError):
                    self.status.setText(tr("Preview unavailable; review the changed values and full diff."))

    def add_existing(self):
        family = self.selected_family
        if not family or self.family_geometry is None or self.worker is not None:
            return
        dialog = AddLogoVariantsDialog(self.presets, family, self.family_geometry, self)
        dialog.selector.save_defaults.connect(lambda: self.save_defaults(dialog.selector))
        if dialog.exec_() != QDialog.Accepted:
            return
        sizes, selections, expected = dialog.selector.values(), dialog.selector.selections(), self.family_expected
        self._write(lambda cancel: add_variants(self.library, family.id, sizes, selections, expected, cancel),
                    lambda value: self.variants_added(family.id, value))

    def variants_added(self, identifier, value):
        self.saved.emit()
        self.status.setText(tr("Added {count} variant(s); skipped {skipped} existing variant(s).", count=value[0], skipped=value[1]))
        self.reload_catalog(identifier)

    def remove_existing(self, whole):
        family = self.selected_family
        if not family or self.family_expected is None or self.worker is not None:
            return
        selected = [self.variants.item(row, 0).data(Qt.UserRole) for row in range(self.variants.rowCount())
                    if self.variants.item(row, 0).checkState() == Qt.Checked]
        try:
            paths = deletion_files(self.library, family.id, selected, whole)
        except LogoError as error:
            self.status.setText(str(error))
            return
        box = QMessageBox(QMessageBox.Warning, tr("Delete logo files"),
                          tr("Delete the listed {count} file(s)?", count=len(paths)), QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No)
        box.setDetailedText("\n".join(paths))
        if box.exec_() != QMessageBox.Yes:
            return
        expected = self.family_expected
        self._write(lambda cancel: delete_variants(self.library, family.id, expected, selected, whole),
                    lambda value: self.removed())

    def removed(self):
        self.saved.emit()
        self.reload_catalog()

    def save_defaults(self, selector):
        sizes, expected = selector.values(), self.presets_expected
        self._write(lambda cancel: save_presets(self.library, sizes, expected), lambda value: self.defaults_saved(sizes))

    def defaults_saved(self, sizes):
        self.presets = sizes
        self.presets_expected = file_hash(self.library.logo_assets / "presets.json")
        self.saved.emit()
        self.status.setText(tr("Library logo size presets saved."))

    def reject(self):
        self.debounce.stop()
        if self.worker is not None:
            self.closing = True
            self.worker.requestInterruption()
            self.status.setText(tr("Finishing logo operation before closing..."))
            return
        super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            self.reject()
            event.ignore()
        else:
            self.debounce.stop()
            super().closeEvent(event)
