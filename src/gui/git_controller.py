"""One GUI-owned queue for all libraries; workers never access GUI widgets."""
from collections import deque
import time
import weakref
from PyQt5.QtCore import QObject, QTimer, Qt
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
        self.status = {}
        self.next_check = {}
        self.failures = {}
        self.availability = {}
        self.availability_due = {}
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
                    self.next_check[key] = time.monotonic()+300
        self.start_next()
        self.update_controls()

    def enqueue(self,library,publish,manual=True,decisions=None):
        if library is None:
            return
        key = str(library.root)
        if not library.git.enabled:
            return
        if self.task and self.running_key == key:
            return
        if not any(str(item[0].root) == key for item in self.queue):
            self.queue.append((library,publish,manual,decisions))
        self.start_next()

    def start_next(self):
        if self.task or not self.queue or self.window._busy():
            return
        library,publish,manual,decisions = self.queue.popleft()
        # Frozen config may have changed while a task waited in the queue.
        library = next((item for item in self.window.settings.libraries if item.root == library.root),None)
        if library is None or not library.git.enabled or (not manual and library.git.paused):
            return
        self.running_key = str(library.root)
        self.running_library = library
        self.manual = manual
        self.allow_install = not (self.active() and self.active().root == library.root and self.form_open())
        self.status[self.running_key] = tr("Synchronizing...")
        self.task = GitTask(lambda: SyncCoordinator(library).sync(publish,decisions,self.allow_install,interactive=manual),self)
        self.task.completed.connect(self.completed)
        self.task.finished.connect(self.finished)
        self.task.start()
        if self.active() and self.active().root == library.root:
            self.window.edit_tab.setEnabled(False)
            self.window.add_tab.setEnabled(False)
            self.window.remove_tab.remove_btn.setEnabled(False)
        self.update_controls()

    def form_open(self):
        # Conservative v1: a loaded editor is protected until cleared.
        tab = self.window.edit_tab
        return bool(tab.list_widget.currentItem() and getattr(tab,"_form_saved_values",None) != tab.form_values()) or self.window._busy()

    def completed(self,result,error):
        key,library = self.running_key,self.running_library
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
            self.next_check[key] = time.monotonic()+300
            self.status[key] = {"current":tr("Up to date"),"conflicts":tr("Decision needed"),"waiting":tr("Close the part editor to apply updates"),
                                "local":tr("Local changes not yet published")}.get(result["state"],result["state"])
            if self.active() and self.active().root == library.root and result["state"] not in ("conflicts","waiting") and self.allow_install:
                self.window._refresh_library()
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
        if self.manual and SyncCoordinator(self.running_library).pending():
            self.resolve()
        self.start_next()
        self.update_controls()

    def probe_availability(self,library):
        key = str(library.root)
        if self.probe_task or self.task or self.window._busy() or time.monotonic() < self.availability_due.get(key,0):
            return
        self.availability_due[key] = time.monotonic()+10
        self.probe_library = library
        self.probe_epoch = self.availability_epoch
        self.probe_task = GitTask(lambda: GitService(library).action_availability(),self)
        self.probe_task.completed.connect(self.probe_completed)
        self.probe_task.finished.connect(self.probe_finished)
        self.probe_task.start()

    def probe_completed(self,result,error):
        library = self.probe_library
        current = next((item for item in self.window.settings.libraries if item.root == library.root),None)
        if current and current.git == library.git and self.probe_epoch == self.availability_epoch:
            self.availability[str(library.root)] = result if error is None else {"pull":False,"push":False,"reason":str(error)}
        else:
            self.availability_due.pop(str(library.root),None)

    def probe_finished(self):
        task,self.probe_task = self.probe_task,None
        task.deleteLater()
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
            self.next_check[str(library.root)] = time.monotonic()+300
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
            label = item.name + (" · " + status if status else "")
            self.window.library_selector.setItemText(index,label)
            self.window.library_selector.setItemData(index,status,Qt.ToolTipRole)
        enabled = bool(library and library.git.enabled)
        working = bool(self.task)
        pending = SyncCoordinator(library).pending() if enabled else None
        if enabled and not pending:
            self.probe_availability(library)
        available = self.availability.get(str(library.root),{}) if library else {}
        busy = working or self.window._busy()
        draft = self.form_open()
        self.window.cancel_git_button.toolbar_action.setVisible(working)
        for name in ("pull_button","push_button"):
            getattr(self.window,name).toolbar_action.setVisible(True)
            action = "pull" if name == "pull_button" else "push"
            getattr(self.window,name).setEnabled(enabled and not busy and not pending and available.get(action,False) and not (action == "push" and draft))
            button = getattr(self.window,name)
            reason = available.get("reason",tr("Checking repository status..."))
            button.setToolTip((button.text() if available.get(action) else tr(reason)) if enabled else tr("Settings") + " → " + tr("Library Git Settings") + " → " + tr("Enable Git for this library"))
            if enabled and action == "push" and draft:
                button.setToolTip(tr("Save or discard your part changes before continuing."))
        self.window.conflict_button.toolbar_action.setVisible(bool(pending))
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
        for tab,name in ((self.window.edit_tab,"save_btn"),(self.window.remove_tab,"remove_btn")):
            if blocked:
                getattr(tab,name).setEnabled(False)
        if pending:
            self.window.add_tab.setEnabled(False)

    def local_changed(self):
        library = self.active()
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
        self.update_controls()

    def stop(self):
        self.timer.stop()
        self.queue.clear()
        if self.task:
            self.task.wait()
        if self.probe_task:
            self.probe_task.wait()
