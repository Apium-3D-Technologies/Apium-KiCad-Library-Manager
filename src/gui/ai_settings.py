"""Non-blocking AI preferences and protected API-key display."""
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
                            QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox)

from ..ai_credentials import CredentialStore
from ..ai_pin_matching import AIPinMatchingService
from .. import config
from ..localization import tr
from .ai_tasks import BackgroundTask, cancel_task


class AISettingsGroup(QGroupBox):
    def __init__(self, settings, parent=None):
        super().__init__(tr("OpenAI Pin Matching"), parent)
        self.credentials = CredentialStore()
        self._key_dirty = False
        self._busy = False
        self._saving_key = False
        self.key_task = None
        self.test_task = None
        form = QFormLayout(self)
        self.auto_match = QCheckBox(tr("AI auto match pin modes for new parts"))
        self.auto_match.setChecked(settings.auto_match_pin_modes)
        form.addRow(self.auto_match)
        row = QHBoxLayout()
        self.model = QComboBox()
        self.model.addItems(config.AI_MODELS)
        self.model.setCurrentText(settings.model)
        row.addWidget(self.model)
        row.addWidget(QLabel(tr("Reasoning:")))
        self.reasoning = QComboBox()
        self.reasoning.addItems(config.AI_REASONING)
        self.reasoning.setCurrentText(settings.reasoning_effort)
        row.addWidget(self.reasoning)
        row.addWidget(QLabel(tr("Minimum confidence:")))
        self.confidence = QSpinBox()
        self.confidence.setRange(0, 100)
        self.confidence.setSuffix(" %")
        self.confidence.setValue(settings.minimum_confidence)
        self.confidence.setToolTip(tr("Automatic acceptance requires confidence strictly above this value. At 100%, manual review is always required."))
        row.addWidget(self.confidence)
        form.addRow(tr("Model:"), row)
        row = QHBoxLayout()
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText(tr("Loading from system keychain..."))
        self.api_key.setEnabled(False)
        self.api_key.textEdited.connect(self._key_edited)
        row.addWidget(self.api_key, 1)
        self.show_key = QPushButton(tr("Show"))
        self.show_key.clicked.connect(self._reveal)
        self.show_key.setEnabled(False)
        row.addWidget(self.show_key)
        self.test_button = QPushButton(tr("Test connection"))
        self.test_button.clicked.connect(self._test)
        self.test_button.setEnabled(False)
        row.addWidget(self.test_button)
        form.addRow(tr("API key:"), row)
        self.status = QLabel(tr("The API key is stored in your system keychain. Web research sends component and pin data to OpenAI. Confidence is a model estimate."))
        self.status.setWordWrap(True)
        form.addRow(self.status)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide_key)
        # Delay construction-time I/O until the event loop is available.
        QTimer.singleShot(0, self._load_key)

    @property
    def busy(self):
        return self._busy

    @property
    def saving_key(self):
        return self._saving_key

    def read_settings(self):
        result = config.AISettings(self.auto_match.isChecked(), self.model.currentText(),
                                   self.reasoning.currentText(), self.confidence.value())
        result.validate()
        return result

    def _load_key(self):
        if not self.isVisible():
            return
        self.key_task = BackgroundTask(self.credentials.get, self, self._loaded)
        self.key_task.start()

    def _loaded(self, value, error):
        if error:
            self.status.setText(tr(str(error)))
            self.api_key.setPlaceholderText(tr("System keychain unavailable"))
        else:
            self.api_key.setText(value)
            self.api_key.setPlaceholderText(tr("Enter OpenAI API key"))
        self.api_key.setEnabled(True)
        self.show_key.setEnabled(True)
        self.test_button.setEnabled(True)

    def _key_edited(self):
        self._key_dirty = True

    def _reveal(self):
        if self.api_key.echoMode() == QLineEdit.Normal:
            self.hide_key()
            return
        if QMessageBox.question(self, tr("Show API key"), tr("Display the OpenAI API key on screen for 30 seconds?"),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.api_key.setEchoMode(QLineEdit.Normal)
            self.show_key.setText(tr("Hide"))
            self.hide_timer.start(30000)

    def hide_key(self):
        self.hide_timer.stop()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.show_key.setText(tr("Show"))

    def save_key(self, callback):
        """Save only deliberate edits; never delete a key when loading failed."""
        self.hide_key()
        if not self._key_dirty:
            callback(None)
            return
        if self._busy:
            return
        self._busy = True
        self._saving_key = True
        self.api_key.setEnabled(False)
        self.test_button.setEnabled(False)
        self._save_callback = callback
        key = self.api_key.text().strip()
        self.key_task = BackgroundTask(lambda: self.credentials.set(key), self, self._saved)
        self.key_task.start()

    def _saved(self, value, error):
        self._busy = False
        self._saving_key = False
        self.api_key.setEnabled(True)
        self.test_button.setEnabled(True)
        if error is None:
            self._key_dirty = False
        self._save_callback(error)
        self._save_callback = None

    def _test(self):
        if self._busy:
            return
        settings = self.read_settings()
        key = self.api_key.text().strip()
        self._busy = True
        self.test_button.setEnabled(False)
        self.status.setText(tr("Testing OpenAI model configuration..."))
        service = AIPinMatchingService()
        self.test_task = BackgroundTask(lambda: service.test_connection(settings, key), self, self._tested)
        self.test_task.start()

    def _tested(self, result, error):
        self._busy = False
        self.test_button.setEnabled(True)
        self.status.setText(tr("OpenAI model configuration verified.") if not error and not result.issues
                            else tr("OpenAI connection test failed.") if error else "\n".join(i.translated() for i in result.issues))

    def stop(self):
        self.hide_key()
        self.api_key.clear()
        for task in (self.key_task, self.test_task):
            if task is not None:
                # Credential writes are completed before the parent accepts/closes.
                cancel_task(task)
