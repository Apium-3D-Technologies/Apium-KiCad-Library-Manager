
import sys
import argparse
import logging
from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QFont
from PyQt5.QtCore import QTimer

from apium_lib.gui.main_window import ApiumLibraryManager

def main():
    parser = argparse.ArgumentParser(description="Apium KiCad Library Manager")
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Enable verbose logging"
    )
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    # Configure logging
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO) # Always allow INFO for GUI signals
    
    # Remove existing handlers
    for h in root_logger.handlers[:]:
        root_logger.removeHandler(h)

    # Console Handler
    console_level = logging.DEBUG if args.verbose else logging.WARNING
    console_handler = logging.StreamHandler()
    console_handler.setLevel(console_level)
    console_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    root_logger.addHandler(console_handler)
    

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    font = QFont("Century Gothic", 10)
    app.setFont(font)
    
    window = ApiumLibraryManager()
    window.show()
    if args.smoke_test:
        QTimer.singleShot(250, app.quit)
    
    try:
        result = app.exec_()
        if args.smoke_test:
            from PyQt5 import sip
            window.close()
            sip.delete(window)
        sys.exit(result)
    except KeyboardInterrupt:
        sys.exit(0)

if __name__ == "__main__":
    main()
