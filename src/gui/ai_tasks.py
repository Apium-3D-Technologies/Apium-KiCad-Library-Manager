"""Application-owned tasks: dialogs can close without destroying a running thread."""
import asyncio
import inspect
import os
import weakref

from PyQt5 import sip
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import QApplication

_tasks = set()
_parts = set()


def part_key(library, name):
    return (os.path.normcase(str(library.root.resolve())), name)


def part_pending(key):
    return key in _parts


def live_tasks():
    return tuple(_tasks)


def cancel_task(task):
    if task is not None and not sip.isdeleted(task):
        task.requestInterruption()


def task_running(task):
    return task is not None and not sip.isdeleted(task) and task.isRunning()


def settings_for(widget):
    from ..config import AppSettings, AISettings
    while widget is not None:
        settings = getattr(widget, "settings", None)
        if isinstance(settings, AppSettings):
            return settings.ai
        widget = widget.parentWidget()
    return AISettings()


class BackgroundTask(QThread):
    completed = pyqtSignal(object, object)

    def __init__(self, function, owner, callback, *, key=None):
        super().__init__(QApplication.instance())
        self.function = function
        self.owner_ref = weakref.ref(owner)
        self.callback = weakref.WeakMethod(callback) if inspect.ismethod(callback) else lambda: callback
        self.key = key
        if key is not None:
            if key in _parts:
                raise ValueError("AI matching is already running for this part.")
            _parts.add(key)
        _tasks.add(self)
        self.completed.connect(self._deliver)
        self.finished.connect(self._cleanup)

    async def _await_result(self, awaitable):
        task = asyncio.ensure_future(awaitable)
        while not task.done():
            if self.isInterruptionRequested():
                task.cancel()
            await asyncio.wait((task,), timeout=0.05)
        return await task

    def run(self):
        try:
            if self.isInterruptionRequested():
                return
            result = self.function()
            if inspect.isawaitable(result):
                result = asyncio.run(self._await_result(result))
        except asyncio.CancelledError:
            pass
        except Exception as error:
            self.completed.emit(None, error)
        else:
            if not self.isInterruptionRequested():
                self.completed.emit(result, None)
        finally:
            self.function = None

    def _deliver(self, value, error):
        owner = self.owner_ref()
        callback = self.callback()
        if owner is not None and not sip.isdeleted(owner) and callback is not None and not self.isInterruptionRequested():
            callback(value, error)

    def _cleanup(self):
        if self.key is not None:
            _parts.discard(self.key)
        _tasks.discard(self)
        self.callback = lambda: None
        self.deleteLater()
