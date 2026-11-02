"""One GUI-owned queue for all libraries; workers never access GUI widgets."""
from collections import deque
import time
import weakref
from PyQt5.QtCore import QObject, QTimer, Qt, QEventLoop
from PyQt5.QtWidgets import QDialog, QMessageBox
from ..library_transactions import state_dir, atomic_json
from ..sync_service import SyncCoordinator
from ..git_service import GitService
from ..localization import tr
from .git_dialogs import GitTask, OperationDialog
from .conflict_dialog import ConflictDialog


class GitController(QObject):
    def __init__(self,window):
        super().__init__(window)
        self._window = weakref.ref(window)
        self.queue = deque()
        self.task = None
        self.stopping = False
        self.status = {}
        self.next_check = {}
        self.failures = {}
        self.availability = {}
        self.availability_due = {}
        self.remote_due = {}
        self.remote_errors = {}
        self.probe_task = None
        self.availability_epoch = 0
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    @property
    def window(self):
        return self._window()

    def active(self):
        return self.window.settings.active_library

    def tick(self):
        for library in self.window.settings.libraries:
            key = str(library.root)
            if library.git.enabled and library.git.sync_mode == "automatic" and not library.git.paused:
                if time.monotonic() >= self.next_check.get(key,0) and not SyncCoordinator(library).pending():
                    self.enqueue(library,True,False)
                    self.next_check[key] = time.monotonic()+library.git.check_interval_minutes*60
        self.start_next()
        for library in self.window.settings.libraries:
            key = str(library.root)
            if library.git.enabled and not library.git.paused and time.monotonic() >= self.remote_due.get(key,0) and not SyncCoordinator(library).pending():
                self.probe_availability(library)
        self.update_controls()

    def enqueue(self,library,publish,manual=True,decisions=None):
        if library is None:
            return
        key = str(library.root)
        if not library.git.enabled:
            return
        if self.task and self.running_key == key:
            return
        for index, item in enumerate(self.queue):
            if str(item[0].root) == key:
                # A clicked push must not disappear behind an already queued pull.
                self.queue[index] = (library, publish or item[1], manual or item[2], decisions or item[3])
                break
        else:
            self.queue.append((library,publish,manual,decisions))
        if manual:
            self.window.statusBar().showMessage(tr("Synchronization queued."))
        self.start_next()

    def start_next(self):
        if self.stopping:
            return
        if self.task or self.probe_task or not self.queue or self.window._busy():
            return
        # Research never holds the repository lock; defer only its library's sync.
        for _ in range(len(self.queue)):
            if not self._ai_pending(self.queue[0][0]):
                break
            self.queue.rotate(-1)
        else:
            return
        library,publish,manual,decisions = self.queue.popleft()
        # Frozen config may have changed while a task waited in the queue.
        library = next((item for item in self.window.settings.libraries if item.root == library.root),None)
        if library is None or not library.git.enabled or (not manual and library.git.paused):
            return
        self.running_key = str(library.root)
        self.running_library = library
        self.manual = manual
        self.running_publish = publish
        self.task_successful = False
        self.allow_install = not (self.active() and self.active().root == library.root and self.form_open())
        self.status[self.running_key] = tr("Synchronizing...")
        self.window.statusBar().showMessage(self.status[self.running_key])
        self.task = GitTask(lambda: SyncCoordinator(library).sync(publish,decisions,self.allow_install,interactive=manual),self)
        self.task.completed.connect(self.completed)
        self.task.finished.connect(self.finished)
        self.task.start()
        if self.active() and self.active().root == library.root:
            self.window.edit_tab.setEnabled(False)
            self.window.add_tab.setEnabled(False)
            self.window.remove_tab.remove_btn.setEnabled(False)
            self.window.extras_tab.setEnabled(False)
        self.update_controls()

    def form_open(self):
        # Conservative v1: a loaded editor is protected until cleared.
        tab = self.window.edit_tab
        return bool(tab.list_widget.currentItem() and getattr(tab,"_form_saved_values",None) != tab.form_values()) or self.window._busy()

    def completed(self,result,error):
        key,library = self.running_key,self.running_library
        self.task_successful = error is None
        if error:
            failures = self.failures.get(key,0)+1
            self.failures[key] = failures
            retryable = getattr(error,"kind","") in ("network","timeout","remote_advanced")
            self.next_check[key] = time.monotonic() + [60,300,900][min(failures-1,2)] if retryable else float("inf")
            self.status[key] = tr(str(error))
            if self.manual:
                box = QMessageBox(self.window)
                box.setWindowTitle(tr("Synchronization failed"))
                box.setText(tr(str(error)))
                box.setDetailedText(getattr(error,"details",""))
                box.exec_()
        else:
            self.failures.pop(key,None)
            self.next_check[key] = time.monotonic()+library.git.check_interval_minutes*60
            self.remote_due[key] = self.next_check[key]
            self.remote_errors.pop(key,None)
            self.status[key] = {"current":tr("Up to date"),"conflicts":tr("Decision needed"),"waiting":tr("Close the part editor to apply updates"),
                                "local":tr("Local changes not yet published")}.get(result["state"],result["state"])
            if self.active() and self.active().root == library.root and result["state"] not in ("conflicts","waiting") and self.allow_install and result.get('changed', True):
                self.window._refresh_library()
            if self.manual and result["state"] == "current" and self.running_publish:
                self.status[key] = tr("Push completed successfully.")
        self.window.statusBar().showMessage(library.name + " · " + self.status[key])
        self.update_controls()

    def finished(self):
        task = self.task
        self.task = None
        self.availability_epoch += 1
        self.availability.pop(self.running_key,None)
        self.availability_due.pop(self.running_key,None)
        task.deleteLater()
        if self.active() and self.active().root == self.running_library.root:
            self.window.edit_tab.setEnabled(True)
            self.window.add_tab.setEnabled(True)
            if not SyncCoordinator(self.running_library).pending():
                self.window.edit_tab.save_btn.setEnabled(self.window.edit_tab.list_widget.currentItem() is not None)
                self.window.remove_tab.remove_btn.setEnabled(self.window.remove_tab.list_widget.currentItem() is not None)
        if self.manual and self.task_successful and SyncCoordinator(self.running_library).pending():
            self.resolve()
        self.start_next()
        self.update_controls()

    def probe_availability(self,library):
        if self.stopping:
            return
        key = str(library.root)
        if self.probe_task or self.task or self.window._busy() or self._ai_pending(library) or time.monotonic() < self.availability_due.get(key,0):
            return
        self.availability_due[key] = time.monotonic()+10
        fetch_remote = not library.git.paused and time.monotonic() >= self.remote_due.get(key,0)
        if fetch_remote:
            self.remote_due[key] = time.monotonic()+library.git.check_interval_minutes*60
        self.probe_library = library
        self.probe_epoch = self.availability_epoch
        self.probe_task = GitTask(lambda: GitService(library).action_availability(fetch_remote=fetch_remote),self)
        self.probe_task.completed.connect(self.probe_completed)
        self.probe_task.finished.connect(self.probe_finished)
        self.probe_task.start()

    def probe_completed(self,result,error):
        library = self.probe_library
        current = next((item for item in self.window.settings.libraries if item.root == library.root),None)
        if current and current.git == library.git and self.probe_epoch == self.availability_epoch:
            if result and result.get("remote_error"):
                self.remote_errors[str(library.root)] = result["remote_error"]
            elif result and result.get("remote_checked"):
                self.remote_errors.pop(str(library.root),None)
            self.availability[str(library.root)] = result if error is None else {
                "pull":False,"push":False,"reason":str(error),
                "external_changes":getattr(error, "kind", "") in ("external_changes", "migration_review", "external_review")}
        else:
            self.availability_due.pop(str(library.root),None)

    def probe_finished(self):
        task,self.probe_task = self.probe_task,None
        task.deleteLater()
        self.start_next()
        self.update_controls()

    def resolve(self):
        library = self.active()
        if not library or not library.git.enabled or self.task:
            return
        coordinator = SyncCoordinator(library)
        pending = coordinator.pending()
        if not pending:
            return
        if pending["phase"] != "conflicts":
            if pending["phase"] in ("installing","installed","recovery"):
                OperationDialog(tr("Recover interrupted operation"),coordinator.recover,self.window).exec_()
            elif self.form_open():
                QMessageBox.information(self.window,tr("Git settings"),tr("Close the part editor to apply updates"))
            else:
                self.enqueue(library,pending["publish"],True,pending.get("decisions",{}))
            return
        dialog = ConflictDialog(pending,self.window)
        accepted = dialog.exec_() == QDialog.Accepted
        if dialog.abort_requested:
            OperationDialog(tr("Abort synchronization"),coordinator.abort,self.window).exec_()
            self.status[str(library.root)] = tr("Local changes not yet published")
            self.next_check[str(library.root)] = time.monotonic()+library.git.check_interval_minutes*60
        else:
            pending["decisions"] = dialog.decisions
            atomic_json(coordinator.journal,pending)
            if accepted:
                self.enqueue(library,pending["publish"],True,dialog.decisions)
        self.update_controls()

    def update_controls(self):
        library = self.active()
        for item in self.window.settings.libraries:
            index = self.window.library_selector.findData(str(item.root))
            if index < 0:
                continue
            pending_item = SyncCoordinator(item).pending() if item.git.enabled else None
            status = tr("Decision needed") if pending_item and pending_item["phase"] == "conflicts" else self.status.get(str(item.root),"")
            known = self.availability.get(str(item.root), {})
            if not item.git.enabled:
                status = tr("Git disabled")
            elif not pending_item and not (self.task and self.running_key == str(item.root)) and "ahead" in known and status in (
                    "", tr("Up to date"), tr("Local changes not yet published"), tr("Push completed successfully.")):
                status = tr("{ahead} local · {behind} remote", ahead=known["ahead"], behind=known["behind"])
            label = item.name + (" · " + status if status else "")
            self.window.library_selector.setItemText(index,label)
            self.window.library_selector.setItemData(index,status,Qt.ToolTipRole)
        enabled = bool(library and library.git.enabled)
        working = bool(self.task)
        pending = SyncCoordinator(library).pending() if enabled else None
        if enabled and not pending:
            self.probe_availability(library)
        available = self.availability.get(str(library.root),{}) if library else {}
        busy = working or self.window._busy() or (enabled and self._ai_pending(library))
        draft = self.form_open()
        self.window.review_changes_button.setVisible(bool(enabled and available.get("external_changes")))
        self.window.review_changes_button.setEnabled(not busy and not pending and not self.probe_task)
        for name in ("pull_button","push_button"):
            getattr(self.window,name).toolbar_action.setVisible(True)
            action = "pull" if name == "pull_button" else "push"
            getattr(self.window,name).setEnabled(enabled and not busy and not pending and available.get(action,False) and not (action == "push" and draft))
            button = getattr(self.window,name)
            button.set_status_color("#39b86b" if action == "push" and available.get("push") else "#909090")
            reason = available.get("reason",tr("Checking repository status..."))
            button.setToolTip((button.text() if available.get(action) else tr(reason)) if enabled else tr("Settings") + " → " + tr("Library Git Settings") + " → " + tr("Enable Git for this library"))
            if enabled and available.get(action):
                if action == "push" and "ahead" in available:
                    button.setToolTip(tr("{count} local commit(s) to publish.", count=available["ahead"]))
                elif action == "pull" and "behind" in available:
                    button.setToolTip(tr("{count} remote commit(s) available. Pull integrates these updates.", count=available["behind"]))
                if self.remote_errors.get(str(library.root)):
                    button.setToolTip(button.toolTip() + "\n" + tr("Remote check failed; showing the last known state.") + "\n" + self.remote_errors[str(library.root)])
            if enabled and action == "push" and draft:
                button.setToolTip(tr("Save or discard your part changes before continuing."))
        self.window.conflict_button.toolbar_action.setVisible(bool(pending and pending.get("phase") == "conflicts" and pending.get("conflicts")))
        self.window.conflict_button.setEnabled(not working)
        text = tr("Local library")
        if enabled:
            text = self.status.get(str(library.root),tr("Git enabled"))
            if pending:
                text = tr("Decision needed") if pending["phase"] == "conflicts" else tr("Update pending")
            elif library.git.paused:
                text = tr("Automatic synchronization paused")
        self.window.git_status.setText(text)
        # Keep reading enabled. Mutations fail closed while a task or journal exists.
        blocked = bool(pending) or bool(working and self.running_key == str(library.root) if library else False)
        if not blocked and getattr(self,"_was_blocked",False) and library:
            self.window.add_tab.setEnabled(True)
            self.window.edit_tab.save_btn.setEnabled(self.window.edit_tab.list_widget.currentItem() is not None)
            self.window.remove_tab.remove_btn.setEnabled(self.window.remove_tab.list_widget.currentItem() is not None)
        self._was_blocked = blocked
        self.window.extras_tab.setEnabled(bool(library) and self.window.tabs.isTabEnabled(
            self.window.tabs.indexOf(self.window.extras_tab)) and not blocked and not working)
        for tab,name in ((self.window.edit_tab,"save_btn"),(self.window.remove_tab,"remove_btn")):
            if blocked:
                getattr(tab,name).setEnabled(False)
        if pending:
            self.window.add_tab.setEnabled(False)

    def _ai_pending(self, library):
        coordinator = getattr(self.window, "ai_imports", None)
        return bool(coordinator and coordinator.pending(library))

    def local_changed(self, library=None):
        library = library or self.active()
        if library and library.git.enabled:
            self.availability_epoch += 1
            self.availability.pop(str(library.root),None)
            self.availability_due.pop(str(library.root),None)
            self.status[str(library.root)] = tr("Local changes not yet published")
            if library.git.sync_mode == "automatic" and not library.git.paused:
                self.enqueue(library,True,False)
            self.update_controls()

    def settings_changed(self):
        self.queue.clear()
        self.next_check.clear()
        self.failures.clear()
        self.availability.clear()
        self.availability_epoch += 1
        self.availability_due.clear()
        self.remote_due.clear()
        self.remote_errors.clear()
        self.update_controls()

    def stop(self):
        self.stopping = True
        self.timer.stop()
        self.queue.clear()
        for task in (self.task, self.probe_task):
            if task is not None and task.isRunning():
                task.requestInterruption()
                loop = QEventLoop()
                task.finished.connect(loop.quit)
                if task.isRunning():
                    loop.exec_()
