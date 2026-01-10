
import sys
import argparse
import logging
from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QFont

from apium_lib.gui.main_window import ApiumLibraryManager
from apium_lib.jlc_wrapper import configure_jlc_logging

def main():
    parser = argparse.ArgumentParser(description="Apium KiCad Library Manager")
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Enable verbose logging"
    )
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
    
    # Configure JLC logging
    configure_jlc_logging(args.verbose)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    font = QFont("Century Gothic", 10)
    app.setFont(font)
    
    window = ApiumLibraryManager()
    window.show()
    
    try:
        sys.exit(app.exec_())
    except KeyboardInterrupt:
        sys.exit(0)

if __name__ == "__main__":
    main()
