
import sys
import argparse
import logging
import shutil
import tempfile
from pathlib import Path

from apium_lib import config
from apium_lib.utils import extract_lcsc_number
from apium_lib.part_processor import process_part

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
        help="Enable verbose logging from the native EasyEDA importer",
    )

    parser.add_argument("--library", help="Registered library name or library folder")
    args = parser.parse_args()
    settings = config.SettingsStore().load()
    library = settings.active_library
    if args.library:
        library = next((item for item in settings.libraries if item.name == args.library or str(item.root) == args.library), None)
        if library is None:
            try:
                library = config.LibraryPaths.discover(args.library)
            except ValueError as error:
                parser.error(str(error))
    if library is None: parser.error("Use --library FOLDER or register a library in GUI Settings.")
    try:
        library.validate()
    except (ValueError, OSError) as error:
        parser.error(str(error))
    config.set_active_library(library)

    # Set up logging
    log_level = logging.INFO if args.verbose else logging.WARNING
    logging.basicConfig(level=log_level, format="%(message)s")
    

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
    temp_dir = Path(tempfile.mkdtemp(prefix="apium_cli_"))

    # Process each part
    success_count = 0
    failed_parts = []

    for lcsc in lcsc_numbers:
        success, message = process_part(lcsc, temp_dir)
        if success:
            success_count += 1
        else:
            failed_parts.append(lcsc)
            logging.error("%s: %s", lcsc, message)

    # Cleanup temp directory
    if not args.keep_temp:
        logging.info(f"\nCleaning up temporary files...")
        try:
            shutil.rmtree(temp_dir)
            logging.info(f"  Removed: {temp_dir}")
        except Exception as e:
            logging.warning(f"  Warning: Could not remove temp directory: {e}")
    else:
        logging.info(f"\nTemporary files kept at: {temp_dir}")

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
