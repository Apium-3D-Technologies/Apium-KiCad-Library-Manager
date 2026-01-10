
import logging
import shutil
from PyQt5.QtCore import QThread, pyqtSignal

from ..config import TEMP_DIR
from ..lcsc_api import fetch_part_info
from ..footprint_validator import validate_footprint
from ..part_processor import process_part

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


class AddWorker(QThread):
    """Worker thread for adding parts to library."""

    finished = pyqtSignal(bool, str)
    error = pyqtSignal(str)

    def __init__(self, lcsc: str, value: str = None):
        super().__init__()
        self.lcsc = lcsc
        self.value = value

    def run(self):
        try:
            logging.info(f"Adding part: {self.lcsc}")
            # Create temp directory
            TEMP_DIR.mkdir(parents=True, exist_ok=True)

            success, message = process_part(self.lcsc, TEMP_DIR, value_override=self.value)

            # Cleanup temp directory
            try:
                shutil.rmtree(TEMP_DIR)
            except Exception as e:
                logging.warning(f"Failed to cleanup temp dir: {e}")

            self.finished.emit(success, message)
        except Exception as e:
            logging.error(f"Add failed: {e}")
            self.error.emit(str(e))
