"""Per-library Git settings and bounded operations outside the GUI thread."""
from dataclasses import replace
from pathlib import Path
from PyQt5.QtCore import QThread, pyqtSignal, QUrl, Qt
from PyQt5.QtGui import QDesktopServices, QFontDatabase
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                            QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                            QTextEdit, QVBoxLayout, QProgressBar, QSpinBox, QTabWidget)
from .. import config
from ..git_backend import GitBackend, GitError
from ..git_service import GitService
from ..localization import tr


class GitTask(QThread):
    completed = pyqtSignal(object, object)

    def __init__(self, function, parent=None):
        super().__init__(parent)
        self.function = function

    def run(self):
        from ..git_backend import execution
        execution.cancel = self.isInterruptionRequested
        try:
            result = self.function()
        except Exception as error:
            self.completed.emit(None, error)
        else:
            self.completed.emit(result, None)


class OperationDialog(QDialog):
    def __init__(self, title, function, parent=None, accepted_errors=()):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.resize(520, 230)
        self.result_value = None
        self.error = None
        self.successful = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        heading = QLabel(title)
        heading.setTextFormat(Qt.PlainText)
        heading.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(heading)
        self.message = QLabel(tr("Working; please wait..."))
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(12)
        self.progress.setStyleSheet("QProgressBar { border: none; border-radius: 6px; background: rgba(128, 128, 128, 45); }"
                                   "QProgressBar::chunk { background: #c63d3d; border-radius: 6px; }")
        layout.addWidget(self.progress)
        self.details = QTextEdit()
        self.details.setReadOnly(True)
        self.details.hide()
        layout.addWidget(self.details)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.buttons.rejected.connect(self.reject)
        self.buttons.setEnabled(False)
        layout.addWidget(self.buttons)
        self.task = GitTask(function, self)
        self.task.completed.connect(self.done_task)
        self.task.finished.connect(lambda: self.buttons.setEnabled(True))
        self.task.finished.connect(lambda: self.accept() if self.successful or
                                   getattr(self.error, "kind", "") in accepted_errors else None)
        self.task.start()

    def done_task(self, value, error):
        self.error = error
        self.result_value = value
        self.successful = error is None
        self.progress.setRange(0, 100)
        self.progress.setValue(0 if error else 100)
        if error:
            self.message.setText(tr(str(error)))
            self.details.setPlainText(getattr(error, "details", ""))
            self.details.setVisible(bool(self.details.toPlainText()))
        else:
            self.message.setText(tr("Completed successfully."))

    def reject(self):
        if not self.task.isRunning():
            super().reject()


class LibraryChangesDialog(QDialog):
    def __init__(self, library, error, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Review library changes"))
        self.resize(1200, 850)
        self.library, self.approval = library, error.approval
        self.migration = error.migration
        layout = QVBoxLayout(self)
        notice = QLabel(tr("Review the external changes below. Commit keeps them in a separate local commit. Revert restores the last committed version. Decide later preserves the files and pauses writing."))
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.tabs = QTabWidget()
        documents = getattr(error, "documents", ())
        if documents:
            from .change_review_widget import VisualChangeReview
            self.visual_review = VisualChangeReview(documents)
            self.tabs.addTab(self.visual_review, tr("Visual review"))
        diff = QTextEdit()
        diff.setReadOnly(True)
        diff.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        diff.setLineWrapMode(QTextEdit.NoWrap)
        diff.setPlainText(error.details)
        self.tabs.addTab(diff, tr("Full diff"))
        layout.addWidget(self.tabs)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr("Commit changes"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Decide later"))
        revert = buttons.addButton(tr("Revert changes"), QDialogButtonBox.DestructiveRole)
        revert.clicked.connect(self.revert)
        buttons.accepted.connect(self.adopt)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def adopt(self):
        self.apply_changes(False)

    def revert(self):
        self.apply_changes(True)

    def apply_changes(self, revert):
        operation = OperationDialog(tr("Revert changes") if revert else tr("Commit changes"),
                                    lambda: GitService(self.library).apply_external_changes(
                                        self.approval, revert, self.migration), self)
        operation.exec_()
        if operation.successful:
            self.accept()


def prepare_kicad_migrations(library, parent=None):
    """Adopt pure upgrades automatically; review semantic changes explicitly."""
    if not library.git.enabled:
        return True
    def changed():
        owner = parent
        while owner is not None:
            controller = getattr(owner, "git_controller", None)
            if controller is not None:
                key = str(library.root)
                controller.availability_epoch += 1
                controller.availability.pop(key, None)
                controller.availability_due.pop(key, None)
                controller.next_check[key] = 0
                controller.status[key] = tr("Local changes not yet published")
                break
            owner = owner.parentWidget()
    def prepare():
        service = GitService(library)
        try:
            migrated = service.migrate_kicad_changes()
            service.preflight()
            return migrated
        except Exception as error:
            if getattr(error, "kind", "") == "external_changes":
                review = service.review_external_changes()
                if review is not None:
                    raise review
            raise
    operation = OperationDialog(tr("Checking repository status..."), prepare, parent,
                                accepted_errors=("migration_review", "external_review"))
    operation.exec_()
    if operation.successful:
        if operation.result_value:
            changed()
        return True
    if getattr(operation.error, "kind", "") in ("migration_review", "external_review"):
        accepted = LibraryChangesDialog(library, operation.error, parent).exec_() == QDialog.Accepted
        if accepted:
            changed()
        return accepted
    return False


class LibraryGitDialog(QDialog):
    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.library = library
        self.result_library = None
        self.setWindowTitle(tr("Library Git Settings"))
        self.resize(650, 600)
        layout = QVBoxLayout(self)
        intro = QLabel(tr("Git is optional. Successful edits create local commits even in manual mode. Name and email identify your changes; authentication uses your Git credentials or SSH keys."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.enabled = QCheckBox(tr("Enable Git for this library"))
        self.enabled.setChecked(library.git.enabled)
        form.addRow(self.enabled)
        self.remote = QLineEdit(library.git.remote)
        self.branch = QLineEdit(library.git.branch)
        self.name = QLineEdit(library.git.author_name)
        self.email = QLineEdit(library.git.author_email)
        self.executable = QLineEdit(library.git.executable)
        self.url = QLineEdit()
        def defaults():
            backend = GitBackend(library.git.executable)
            return {key: backend.run(library.root,*args,check=False).text for key,args in (
                ('name',('config','user.name')), ('email',('config','user.email')),
                ('branch',('symbolic-ref','--short','HEAD')),
                ('url',('remote','get-url',library.git.remote)))}
        if not all(widget.text() for widget in (self.name,self.email,self.branch,self.url)):
            probe = OperationDialog(tr('Checking repository status...'), defaults, self)
            probe.exec_()
            values = probe.result_value or {}
            for key, widget in (('name',self.name),('email',self.email),('branch',self.branch),('url',self.url)):
                if not widget.text():
                    widget.setText(values.get(key,''))
        self._original_url = self.url.text().strip()
        form.addRow(tr("Remote name:"),self.remote)
        form.addRow(tr("Remote URL:"),self.url)
        form.addRow(tr("Working branch:"),self.branch)
        form.addRow(tr("Author name:"),self.name)
        form.addRow(tr("Author email:"),self.email)
        form.addRow(tr("Git executable:"),self.executable)
        self.mode = QComboBox()
        self.mode.addItem(tr("Automatic"),"automatic")
        self.mode.addItem(tr("Manual"),"manual")
        self.mode.setCurrentIndex(self.mode.findData(library.git.sync_mode))
        form.addRow(tr("Synchronization:"),self.mode)
        self.check_interval = QSpinBox()
        self.check_interval.setRange(1, 1440)
        self.check_interval.setValue(library.git.check_interval_minutes)
        self.check_interval.setSuffix(tr(" min"))
        self.check_interval.setToolTip(tr("Check remote updates without changing library files. In automatic mode, this is also the synchronization interval."))
        form.addRow(tr("Remote check interval:"), self.check_interval)
        self.paused = QCheckBox(tr("Pause automatic synchronization"))
        self.paused.setChecked(library.git.paused)
        form.addRow(self.paused)
        layout.addLayout(form)
        check = QPushButton(tr("Check Git and Git LFS"))
        check.clicked.connect(self.check_tools)
        layout.addWidget(check)
        for label, url in (("Install Git", "https://git-scm.com/downloads"), ("Install Git LFS", "https://git-lfs.com/")):
            button = QPushButton(tr(label))
            button.clicked.connect(lambda checked=False, url=url: QDesktopServices.openUrl(QUrl(url)))
            layout.addWidget(button)
        history = QPushButton(tr("Change history"))
        history.clicked.connect(self.history)
        layout.addWidget(history)
        migration = QPushButton(tr("Review library changes"))
        migration.clicked.connect(lambda: prepare_kicad_migrations(self.library, self))
        layout.addWidget(migration)
        recovery = QPushButton(tr("Recover interrupted operation"))
        recovery.clicked.connect(self.recover)
        layout.addWidget(recovery)
        abort = QPushButton(tr("Abort synchronization"))
        abort.clicked.connect(self.abort_sync)
        layout.addWidget(abort)
        notice = QLabel(tr("Enabling Git adds hidden stable part IDs in a separate commit. Existing history is preserved."))
        notice.setWordWrap(True)
        layout.addWidget(notice)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def settings(self):
        settings = config.GitSettings(self.enabled.isChecked(), self.remote.text().strip(),self.branch.text().strip(),
                                      self.name.text().strip(),self.email.text().strip(),self.mode.currentData(),
                                      self.paused.isChecked(),self.executable.text().strip() or "git",
                                      self.check_interval.value())
        settings.validate()
        return settings

    def check_tools(self):
        try:
            executable = self.executable.text()
            operation = OperationDialog(tr('Git tools'), lambda: GitBackend(executable).capabilities(self.library.root), self)
            operation.exec_()
            if not operation.successful:
                return
            result = operation.result_value
            QMessageBox.information(self,tr("Git tools"), result["git"] + "\n" + (result["lfs"] or tr("Git LFS is not installed.")))
        except Exception as error:
            QMessageBox.warning(self,tr("Git tools"),tr(str(error)))

    def history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Change history"))
        dialog.resize(850,600)
        layout = QVBoxLayout(dialog)
        text = QTextEdit()
        text.setReadOnly(True)
        operation = OperationDialog(tr('Change history'), lambda: GitService(self.library).history(), self)
        operation.exec_()
        if not operation.successful:
            return
        text.setPlainText(operation.result_value)
        layout.addWidget(text)
        dialog.exec_()

    def recover(self):
        from ..library_transactions import recover, release_stale_lock
        from ..sync_service import SyncCoordinator
        def operation():
            release_stale_lock(self.library)
            recover(self.library)
            if self.library.git.enabled:
                SyncCoordinator(self.library).recover()
            return True
        OperationDialog(tr("Recover interrupted operation"),operation,self).exec_()

    def abort_sync(self):
        from ..sync_service import SyncCoordinator
        OperationDialog(tr("Abort synchronization"),SyncCoordinator(self.library).abort,self).exec_()

    def accept(self):
        try:
            settings = self.settings()
            library = replace(self.library,git=settings)
            from ..sync_service import SyncCoordinator
            from ..library_transactions import state_dir
            if not settings.enabled and (SyncCoordinator(self.library).pending() or (state_dir(self.library)/"transaction.json").exists()):
                raise ValueError(tr("Resolve or abort the pending synchronization before disabling Git."))
            previous = self.library.git
            repository_settings = replace(settings, sync_mode=previous.sync_mode,
                                          paused=previous.paused,
                                          check_interval_minutes=previous.check_interval_minutes)
            if previous.enabled and repository_settings == previous and self.url.text().strip() == self._original_url:
                self.result_library = library
                super().accept()
                return
            if settings.enabled:
                url = self.url.text().strip()
                from ..git_service import validate_remote_url
                if url:
                    validate_remote_url(url)
                    if not verify_ssh_host(url,settings.executable,self):
                        return
                def operation():
                    backend = GitBackend(settings.executable)
                    if url:
                        repository = backend.run(library.root,"rev-parse","--show-toplevel",check=False)
                        if repository.code:
                            backend.run(library.root,"init")
                        elif Path(repository.text).resolve() != library.root.resolve():
                            raise GitError("layout","The library must be the repository root")
                        existing = backend.run(library.root,"remote","get-url",settings.remote,check=False)
                        backend.run(library.root,"remote","set-url" if existing.code == 0 else "add",settings.remote,url)
                    return GitService(library).configure()
                dialog = OperationDialog(tr("Configure Git"),operation,self)
                dialog.exec_()
                if dialog.result_value is None:
                    return
                library = dialog.result_value
            self.result_library = library
            super().accept()
        except Exception as error:
            QMessageBox.warning(self,tr("Git settings"),tr(str(error)))


class CloneDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.result_library = None
        self.setWindowTitle(tr("Download library via Git"))
        self.resize(600,400)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.url = QLineEdit()
        self.folder = QLineEdit()
        self.name = QLineEdit()
        self.email = QLineEdit()
        self.branch = QLineEdit()
        self.executable = QLineEdit("git")
        for label,widget in (("Remote URL:",self.url),("Destination folder:",self.folder),("Author name:",self.name),
                             ("Author email:",self.email),("Working branch:",self.branch),("Git executable:",self.executable)):
            form.addRow(tr(label),widget)
        layout.addLayout(form)
        choose = QPushButton(tr("Select destination parent folder"))
        choose.clicked.connect(self.browse)
        layout.addWidget(choose)
        hint = QLabel(tr("Leave the branch empty to use the remote default. The destination must not already exist."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self,tr("Select destination parent folder"))
        if folder:
            name = self.url.text().rstrip("/").rsplit("/",1)[-1].rsplit(":",1)[-1].removesuffix(".git") or "library"
            self.folder.setText(str(Path(folder)/name))

    def accept(self):
        try:
            if not self.folder.text().strip():
                raise ValueError(tr("Select a destination folder."))
            settings = config.GitSettings(enabled=True,branch=self.branch.text().strip(),author_name=self.name.text().strip(),
                                          author_email=self.email.text().strip(),executable=self.executable.text().strip() or "git")
            settings.validate()
            from ..git_service import validate_remote_url
            validate_remote_url(self.url.text().strip())
            url,folder = self.url.text().strip(),self.folder.text().strip()
            if not verify_ssh_host(url,settings.executable,self):
                return
            dialog = OperationDialog(tr("Download library via Git"),lambda: GitService.clone(url,folder,settings),self)
            dialog.exec_()
            if dialog.result_value is not None:
                self.result_library = dialog.result_value
                super().accept()
        except Exception as error:
            QMessageBox.warning(self,tr("Git settings"),tr(str(error)))


def verify_ssh_host(url,executable,parent):
    if url.startswith("https://") or not url:
        return True
    from ..ssh_setup import inspect_host,trust_host
    probe = OperationDialog(tr("Verify SSH host"),lambda: {"host":inspect_host(url,executable)},parent)
    probe.exec_()
    if probe.result_value is None:
        return False
    host = probe.result_value["host"]
    if host:
        prompt = tr("Verify these SSH fingerprints with your administrator before trusting this host.") + "\n\n" + host["host"] + "\n" + "\n".join(host["fingerprints"])
        if QMessageBox.question(parent,tr("Trust SSH host?"),prompt,QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
            return False
        trust_host(host)
    return True
