
import sys
import argparse
import logging
import shutil
from pathlib import Path

from apium_lib.config import TEMP_DIR
from apium_lib.utils import extract_lcsc_number
from apium_lib.part_processor import process_part
from apium_lib.jlc_wrapper import configure_jlc_logging

def main():
    parser = argparse.ArgumentParser(
        description="Add JLCPCB/LCSC components to the Apium KiCad library",
        epilog="""
Examples:
    python add_part_cli.py C25804
    python add_part_cli.py C25804 C12345 C67890
    python add_part_cli.py https://jlcpcb.com/partdetail/C25804
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "parts", nargs="+", help="LCSC part numbers (e.g., C25804) or JLCPCB URLs"
    )

    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Keep temporary files after processing (for debugging)",
    )

    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging from JLC2KiCad",
    )

    args = parser.parse_args()

    # Set up logging
    log_level = logging.INFO if args.verbose else logging.CRITICAL
    logging.basicConfig(level=log_level, format="%(message)s")
    
    # Configure JLC logging
    configure_jlc_logging(args.verbose)

    # Extract LCSC numbers from input
    lcsc_numbers = []
    for part_input in args.parts:
        lcsc = extract_lcsc_number(part_input)
        if lcsc:
            lcsc_numbers.append(lcsc)
        else:
            logging.warning(
                f"Warning: Could not extract LCSC number from '{part_input}', skipping"
            )

    if not lcsc_numbers:
        logging.error("Error: No valid LCSC part numbers provided")
        sys.exit(1)

    logging.info(f"\nWill process {len(lcsc_numbers)} part(s): {', '.join(lcsc_numbers)}")

    # Create temp directory
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    # Process each part
    success_count = 0
    failed_parts = []

    for lcsc in lcsc_numbers:
        if process_part(lcsc, TEMP_DIR):
            success_count += 1
        else:
            failed_parts.append(lcsc)

    # Cleanup temp directory
    if not args.keep_temp:
        logging.info(f"\nCleaning up temporary files...")
        try:
            shutil.rmtree(TEMP_DIR)
            logging.info(f"  Removed: {TEMP_DIR}")
        except Exception as e:
            logging.warning(f"  Warning: Could not remove temp directory: {e}")
    else:
        logging.info(f"\nTemporary files kept at: {TEMP_DIR}")

    # Summary
    logging.info(f"\n{'=' * 60}")
    logging.info("SUMMARY")
    logging.info(f"{'=' * 60}")
    logging.info(f"  Successfully added: {success_count}/{len(lcsc_numbers)}")

    if failed_parts:
        logging.info(f"  Failed: {', '.join(failed_parts)}")

    if success_count > 0:
        logging.info(f"\nNext steps:")
        logging.info(f"  1. Review the changes in symbols/, footprints/, and 3dmodels/")
        logging.info(f"  2. Commit and push the changes")
        logging.info(f"  3. Restart KiCad to see new parts")

    sys.exit(0 if success_count == len(lcsc_numbers) else 1)

if __name__ == "__main__":
    main()
