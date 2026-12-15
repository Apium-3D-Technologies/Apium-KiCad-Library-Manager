from apium_lib.localization import tr

import logging
import shutil
import tempfile
import os
from pathlib import Path
from PyQt5.QtCore import QThread, pyqtSignal

from .. import config
from ..search import library_index
from ..lcsc_api import fetch_part_info
from ..footprint_validator import validate_footprint
from ..part_processor import process_part

class SignalLogHandler(logging.Handler):
    """Log handler that emits a signal for each log record."""
    def __init__(self, signal):
        super().__init__()
        self.signal = signal

    def emit(self, record):
        msg = self.format(record)
        self.signal.emit(msg)

class LibraryWorker(QThread):
    """Retain the worker until Qt finishes, even if a result starts a new job."""
    _running = set()

    def start(self):
        self._running.add(self)
        # Subclasses expose a result signal called finished with arguments.
        QThread.finished.__get__(self).connect(self._release)
        super().start()

    def _release(self):
        self._running.discard(self)

    def warm_index(self):
        try:
            library_index(self.library.symbols)
        except (OSError, ValueError):
            logging.warning("Could not preload the updated symbol library", exc_info=True)


class SearchWorker(LibraryWorker):
    """Worker thread for searching parts."""

    finished = pyqtSignal(str, dict, dict)
    error = pyqtSignal(str)

    def __init__(self, lcsc: str):
        super().__init__()
        self.lcsc = lcsc

    def run(self):
        try:
            logging.info('Searching for part: {p0}'.format(p0=self.lcsc))
            
            target_lcsc = self.lcsc
            
            # Check if it looks like an LCSC number (Cxxxxx)
            # If not, try to search by keyword first
            if not (self.lcsc.upper().startswith("C") and self.lcsc[1:].isdigit()):
                from ..lcsc_api import search_lcsc_by_keyword
                found_lcsc = search_lcsc_by_keyword(self.lcsc)
                if found_lcsc:
                    logging.info("  Resolved keyword '{p0}' to LCSC: {p1}".format(p0=self.lcsc, p1=found_lcsc))
                    target_lcsc = found_lcsc
                else:
                    raise Exception(tr("Could not find any part matching '{p0}'", p0=self.lcsc))

            part_info = fetch_part_info(target_lcsc)
            
            # Validate footprint
            validation_result = validate_footprint(target_lcsc)
            
            self.finished.emit(target_lcsc, part_info, validation_result)
        except Exception as e:
            logging.error(tr('Search failed: {p0}', p0=e))
            self.error.emit(str(e))


class AddPartWorker(LibraryWorker):
    finished = pyqtSignal(bool, str)
    log_message = pyqtSignal(str)

    def __init__(self, lcsc_number, value_override=None, patch_confirmed=None, ref_sources=None, reference=None, jlc_status=None, part_info=None):
        super().__init__()
        self.library = config.get_library()
        self.lcsc_number = lcsc_number
        self.value_override = value_override
        self.patch_confirmed = patch_confirmed
        self.ref_sources = ref_sources or {}
        self.reference = reference
        self.jlc_status = jlc_status
        self.part_info = dict(part_info) if part_info is not None else None
        self.temp_dir = Path(tempfile.mkdtemp(prefix="apium_import_"))

    @config.library_worker
    def run(self):
        # Configure logging to emit signals
        handler = SignalLogHandler(self.log_message)
        logging.getLogger().addHandler(handler)

        try:
            success, message = process_part(
                self.lcsc_number, 
                self.temp_dir, 
                value_override=self.value_override,
                patch_confirmed=self.patch_confirmed,
                ref_symbol=self.ref_sources.get('symbol'),
                ref_footprint=self.ref_sources.get('footprint'),
                ref_model=self.ref_sources.get('model'),
                reference=self.reference,
                jlc_status=self.jlc_status,
                part_info=self.part_info
            )
        except Exception as e:
            success, message = False, str(e)
        finally:
            logging.getLogger().removeHandler(handler)
            # Cleanup temp directory
            try:
                if self.temp_dir.exists():
                    shutil.rmtree(self.temp_dir)
            except Exception as e:
                logging.warning('Failed to cleanup temp dir: {p0}'.format(p0=e))
        if success:
            self.warm_index()
        self.finished.emit(success, message)

class ManualImportWorker(LibraryWorker):
    finished = pyqtSignal(bool, str)

    def __init__(self, data):
        super().__init__()
        self.library = config.get_library()
        self.data = {**data, "metadata": dict(data["metadata"])}

    @config.library_worker
    def run(self):
        import re
        from ..library_ops import import_manual_part
        try:
            data = self.data
            part_id = re.sub(r"[^\w\-]", "_", data["metadata"]["MPN"])
            success = import_manual_part(Path(data["symbol"]), Path(data["footprint"]),
                Path(data["model"]) if data["model"] else None, part_id, data["metadata"])
            if success:
                self.warm_index()
            self.finished.emit(bool(success), part_id if success else tr("Check the source files and choose an unused part ID."))
        except Exception as error:
            self.finished.emit(False, str(error))


class UpdateGeometryWorker(LibraryWorker):
    finished = pyqtSignal(bool, str)
    log_message = pyqtSignal(str)

    def __init__(self, target_id: str, target_lcsc: str, ref_lcsc: str, update_type: str, current_properties: dict = None, local_file: str = None, expected_editor=None):
        """
        update_type: 'symbol', 'footprint', or 'model'
        """
        super().__init__()
        self.library = config.get_library()
        self.target_id = target_id
        self.target_lcsc = target_lcsc
        self.ref_lcsc = ref_lcsc
        self.update_type = update_type
        self.current_properties = current_properties
        self.expected_editor = expected_editor
        self.local_file = Path(local_file) if local_file else None
        self.temp_dir = Path(tempfile.mkdtemp(prefix="apium_update_"))

    @config.library_worker
    def run(self):
        handler = SignalLogHandler(self.log_message)
        logging.getLogger().addHandler(handler)

        try:
            # Import here to avoid circular dependencies if any
            if self.local_file:
                from ..part_processor import update_part_geometry_from_file

                success, message = update_part_geometry_from_file(
                    target_id=self.target_id,
                    target_lcsc=self.target_lcsc,
                    source_file=self.local_file,
                    update_type=self.update_type,
                    current_properties=self.current_properties,
                    expected_editor=self.expected_editor,
                )
            else:
                # Resolve a remote reference LCSC if it was entered as a keyword.
                real_ref_lcsc = self.ref_lcsc
                if not (real_ref_lcsc.upper().startswith("C") and real_ref_lcsc[1:].isdigit()):
                    from ..lcsc_api import search_lcsc_by_keyword
                    found = search_lcsc_by_keyword(real_ref_lcsc)
                    if found:
                        self.log_message.emit(tr("Resolved '{p0}' to {p1}", p0=self.ref_lcsc, p1=found))
                        real_ref_lcsc = found
                    else:
                        raise Exception(tr("Could not find reference part for '{p0}'", p0=self.ref_lcsc))

                from ..part_processor import update_part_geometry

                success, message = update_part_geometry(
                    target_id=self.target_id,
                    target_lcsc=self.target_lcsc,
                    ref_lcsc=real_ref_lcsc,
                    update_type=self.update_type,
                    temp_dir=self.temp_dir,
                    current_properties=self.current_properties,
                    expected_editor=self.expected_editor,
                )
        except Exception as e:
            success, message = False, str(e)
        finally:
            logging.getLogger().removeHandler(handler)
            try:
                if self.temp_dir.exists():
                    shutil.rmtree(self.temp_dir)
            except Exception as e:
                logging.warning('Failed to cleanup temp dir: {p0}'.format(p0=e))
        if success:
            self.warm_index()
        self.finished.emit(success, message)

