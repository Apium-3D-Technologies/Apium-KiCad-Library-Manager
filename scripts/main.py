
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
    log_level = logging.DEBUG if args.verbose else logging.CRITICAL
    logging.basicConfig(
        level=log_level, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    
    # Configure JLC logging
    configure_jlc_logging(args.verbose)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    font = QFont("Century Gothic", 10)
    app.setFont(font)
    
    window = ApiumLibraryManager()
    window.show()
    
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()
