"""Coordinate researched imports, short writes and deferred manual reviews."""
from dataclasses import dataclass, replace
import weakref

from PyQt5.QtCore import QObject, QTimer, Qt
from PyQt5.QtWidgets import QApplication

from ..ai_pin_matching import AIPinMatchingService, AIIssue, api_error
from ..pin_modes import symbol_snapshot
from ..library_ops import update_symbol_pin_modes
from ..localization import tr
from .ai_tasks import BackgroundTask, cancel_task, part_key, part_pending


@dataclass
class ImportJob:
    library: object
    name: str
    edit_requested: bool
    settings: object
    phase: str = "research"
    snapshot: object = None
    result: object = None
    task: object = None


class AIImportCoordinator(QObject):
    def __init__(self, window):
        super().__init__(window)
        self._window = weakref.ref(window)
        self.jobs = {}
        self.stopping = False
        self.reviewing = False
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.advance)

    @property
    def window(self):
        return self._window()

    def pending(self, library):
        return any(job.library.root == library.root for job in self.jobs.values())

    @property
    def writing(self):
        return any(job.phase == "saving" for job in self.jobs.values())

    def start(self, library, name, edit_requested):
        key = part_key(library, name)
        if key in self.jobs or part_pending(key) or self.stopping:
            return
        job = ImportJob(library, name, edit_requested, self.window.settings.ai)
        self.jobs[key] = job
        service = AIPinMatchingService()

        async def research():
            snapshot = symbol_snapshot(library.symbols.read_bytes(), name)
            result = await service.match(snapshot, job.settings)
            return snapshot, result

        def researched(value, error):
            if self.stopping:
                return
            if error:
                job.result = api_error(error)
                job.phase = "reload"
            else:
                job.snapshot, job.result = value
                job.phase = "ready"

        job.task = BackgroundTask(research, self, researched, key=key)
        job.task.start()
        self.timer.start()
        self.window.statusBar().showMessage(tr("Researching pin functions with OpenAI...") + " " + name)

    def _current_library(self, job):
        return next((library for library in self.window.settings.libraries
                     if library.root == job.library.root and library.symbols == job.library.symbols), None)

    def advance(self):
        if self.stopping or self.reviewing:
            return
        from PyQt5 import sip
        for key, job in tuple(self.jobs.items()):
            if job.task is not None and not sip.isdeleted(job.task) and job.task.isRunning():
                continue
            # finished is queued to the GUI thread; its registry cleanup must
            # complete before another request/write can reserve the same part.
            if part_pending(key):
                continue
            library = self._current_library(job)
            if library is None:
                self._finish(key, job, navigate=False)
                continue
            job.library = library
            if job.phase == "research" or job.phase == "saving" or job.phase == "loading":
                continue
            if self.window._busy() or QApplication.activeModalWidget() is not None:
                continue
            if job.phase == "reload":
                self._reload(key, job)
                continue
            if job.phase == "saved":
                self._finish(key, job)
                continue
            if job.phase == "ready":
                current_ai = self.window.settings.ai
                job.settings = replace(job.settings, minimum_confidence=current_ai.minimum_confidence)
                if not current_ai.auto_match_pin_modes and not any(i.code == "auto_disabled" for i in job.result.issues):
                    job.result = replace(job.result, issues=job.result.issues +
                        (AIIssue("auto_disabled", "Automatic AI matching was disabled while the request was running."),))
                # A pending draft must never be invalidated by an automatic write.
                if job.result.can_apply(job.settings.minimum_confidence):
                    if self.window.git_controller.form_open():
                        continue
                    self._save(key, job)
                    continue
            if job.phase in ("ready", "review"):
                active = self.window.settings.active_library
                if active is None or active.root != job.library.root or self.window.git_controller.form_open():
                    self.window.statusBar().showMessage(tr("AI pin matching needs review:") + " " + job.library.name + " / " + job.name)
                    continue
                self._review(key, job)
        if not self.jobs:
            self.timer.stop()

    def _save(self, key, job):
        changes = {identity: suggestion.mode for identity, suggestion in job.result.suggestions.items()}
        job.phase = "saving"

        def saved(value, error):
            if self.stopping:
                return
            if error:
                job.result = replace(job.result, suggestions={}, issues=job.result.issues +
                    (AIIssue("stale_or_save_failed", "The library changed or could not be saved; the AI result was discarded. Review the current pins."),))
                job.phase = "reload"
            else:
                job.phase = "saved"

        job.task = BackgroundTask(lambda: update_symbol_pin_modes(job.library, job.name, changes, job.snapshot.file_hash),
                                  self, saved, key=key)
        job.task.start()

    def _reload(self, key, job):
        job.phase = "loading"

        def loaded(snapshot, error):
            if self.stopping:
                return
            if error:
                self.window.statusBar().showMessage(tr("AI matching discarded: the part is missing or cannot be loaded.") + " " + job.name)
                self._finish(key, job, navigate=False)
            else:
                job.snapshot = snapshot
                job.phase = "review"

        job.task = BackgroundTask(lambda: symbol_snapshot(job.library.symbols.read_bytes(), job.name), self, loaded)
        job.task.start()

    def _review(self, key, job):
        # Refresh and verify off the GUI thread before opening a review of a stale result.
        if job.phase == "ready":
            job.phase = "checking"

            def checked(snapshot, error):
                if self.stopping:
                    return
                if error:
                    job.phase = "reload"
                else:
                    if snapshot.file_hash != job.snapshot.file_hash:
                        job.result = replace(job.result, suggestions={}, issues=job.result.issues +
                            (AIIssue("stale", "The library changed during research; the AI assignments were discarded."),))
                    job.snapshot = snapshot
                    job.phase = "review"

            job.task = BackgroundTask(lambda: symbol_snapshot(job.library.symbols.read_bytes(), job.name), self, checked)
            job.task.start()
            return
        from .pin_mode_dialog import PinModeMatchingDialog
        self.reviewing = True
        self.window.add_tab._library_operation_active = True
        try:
            dialog = PinModeMatchingDialog(job.snapshot, job.library, self.window)
            dialog.apply_ai_result(job.result, self.window.settings.ai.minimum_confidence)
            dialog.exec_()
        finally:
            self.window.add_tab._library_operation_active = False
            self.reviewing = False
        self._finish(key, job)

    def _finish(self, key, job, navigate=True):
        self.jobs.pop(key, None)
        if self.stopping:
            return
        window = self.window
        active = window.settings.active_library
        if navigate and active is not None and active.root == job.library.root and not window.git_controller.form_open():
            item = window.edit_tab.list_widget.currentItem()
            current_name = item.data(Qt.UserRole)["name"] if item is not None else None
            if job.edit_requested:
                window.tabs.setCurrentWidget(window.edit_tab)
                window.edit_tab.load_exact_part(job.name)
            elif current_name:
                window.edit_tab.load_exact_part(current_name)
            else:
                window.edit_tab.search_components()
            window.remove_tab.search_components()
        window.git_controller.local_changed(job.library)
        if navigate:
            window.statusBar().showMessage(tr("Pin matching completed:") + " " + job.name)

    def stop(self):
        self.stopping = True
        self.timer.stop()
        for job in self.jobs.values():
            # Short transactions finish normally. Network requests are cancellable.
            if job.phase != "saving":
                cancel_task(job.task)
