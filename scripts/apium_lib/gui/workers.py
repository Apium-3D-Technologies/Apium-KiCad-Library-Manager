
import logging
import shutil
import os
from pathlib import Path
from PyQt5.QtCore import QThread, pyqtSignal

from ..config import TEMP_DIR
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

class SearchWorker(QThread):
    """Worker thread for searching parts."""

    finished = pyqtSignal(str, dict, dict)
    error = pyqtSignal(str)

    def __init__(self, lcsc: str):
        super().__init__()
        self.lcsc = lcsc

    def run(self):
        try:
            logging.info(f"Searching for part: {self.lcsc}")
            part_info = fetch_part_info(self.lcsc)
            
            # Validate footprint
            validation_result = validate_footprint(self.lcsc)
            
            self.finished.emit(self.lcsc, part_info, validation_result)
        except Exception as e:
            logging.error(f"Search failed: {e}")
            self.error.emit(str(e))


class AddPartWorker(QThread):
    finished = pyqtSignal(bool, str)
    log_message = pyqtSignal(str)

    def __init__(self, lcsc_number, value_override=None, patch_confirmed=None, ref_symbol=None, ref_footprint=None, ref_model=None):
        super().__init__()
        self.lcsc_number = lcsc_number
        self.value_override = value_override
        self.patch_confirmed = patch_confirmed
        self.ref_symbol = ref_symbol
        self.ref_footprint = ref_footprint
        self.ref_model = ref_model
        # self.reference_lcsc = reference_lcsc # Removed single ref
        self.temp_dir = Path(os.getenv("TEMP")) / "apium_kicad_import"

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
                ref_symbol=self.ref_symbol,
                ref_footprint=self.ref_footprint,
                ref_model=self.ref_model
            )
            self.finished.emit(success, message)
        except Exception as e:
            self.finished.emit(False, str(e))
        finally:
            logging.getLogger().removeHandler(handler)
            # Cleanup temp directory
            try:
                if self.temp_dir.exists():
                    shutil.rmtree(self.temp_dir)
            except Exception as e:
                logging.warning(f"Failed to cleanup temp dir: {e}")
