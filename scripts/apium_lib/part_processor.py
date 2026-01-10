
import logging
import traceback
from pathlib import Path

from .config import SYMBOLS_DIR, FOOTPRINTS_DIR, MODELS_DIR, SYMBOL_LIB_NAME
from .lcsc_api import fetch_part_info
from .jlc_wrapper import run_jlc2kicad, extract_value_from_symbol
from .library_ops import (
    generate_part_id, 
    copy_footprint, 
    merge_symbol_into_library, 
    copy_3d_model,
    check_footprint_pads
)

from typing import Tuple, Optional

def process_part(
    lcsc_number: str, 
    temp_base: Path, 
    value_override: str = None, 
    patch_confirmed: Optional[bool] = None
) -> Tuple[bool, str]:
    """
    Process a single LCSC part number: download, extract, and merge into library.
    
    Args:
        lcsc_number: The LCSC part number.
        temp_base: Directory for temporary files.
        value_override: User-specified value for the component.
        patch_confirmed: True/False if user confirmed patching, None if not yet checked.
        
    Returns:
        Tuple (success, message). Message is "PartID" on success, or Error Info on failure.
        Special return: (False, "CONFIRM_PATCH") if user confirmation is needed.
    """
    logging.info(f"\n{'=' * 60}")
    logging.info(f"Processing: {lcsc_number}")
    logging.info(f"{'=' * 60}")

    # Create temp directory for this part
    temp_dir = temp_base / lcsc_number
    temp_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Step 1: Fetch part info from API
        logging.info(f"  Fetching part information...")
        part_info = fetch_part_info(lcsc_number)
        
        # Manufacturer info
        manufacturer = part_info.get("manufacturer", "")
        # MPN info
        mpn = part_info.get("mpn", "") or lcsc_number
        # Description info
        description = part_info.get("description", "")
        # Package info
        package = part_info.get("package", "")

        if part_info.get("mpn"):
            logging.info(
                f"  Found: {part_info['mpn']} ({manufacturer or 'Unknown'})"
            )
        else:
            logging.warning(f"  Warning: Could not fetch part details, using LCSC number")

        # Step 2: Download component files with JLC2KiCad
        logging.info(f"  Downloading component files...")
        # Only download if not already downloaded (or if resuming?)
        # For simplicity, JLC2KiCad handles skipping if exists if configured, 
        # but here we might want to ensure we have fresh files if not confirming
        if not run_jlc2kicad(lcsc_number, temp_dir):
            return False, "Download/Conversion failed"

        # Step 2.5: Check for footprint issues (empty pads)
        footprint_source = temp_dir / "temp_footprint"
        if not footprint_source.exists():
            footprint_source = temp_dir / "temp_footprint.pretty"
            
        if footprint_source.exists():
            needs_patch = check_footprint_pads(footprint_source)
            if needs_patch:
                if patch_confirmed is None:
                    logging.info("  ! Footprint has unnumbered pads. Requesting user confirmation.")
                    return False, "CONFIRM_PATCH"
                elif patch_confirmed is False:
                    logging.info("  User declined patching. Will copy footprint As-Is.")
                else:
                    logging.info("  User confirmed patching. Will apply auto-numbering.")
        
        # Generate the part name/ID
        part_id = generate_part_id(part_info)
        logging.info(f"  Part ID: {part_id}")

        # Extract component value from generated symbol
        symbol_file = temp_dir / "symbol" / "temp_symbol.kicad_sym"
        if not symbol_file.exists():
            symbol_file = temp_dir / "temp_symbol.kicad_sym"
        
        if not symbol_file.exists():
             return False, "Symbol file not found after download"

        if value_override:
             component_value = value_override
             logging.info(f"  Value: {component_value} (User Override)")
        else:
             # Fallback logic if no override provided
             extracted_val = extract_value_from_symbol(symbol_file)
             if extracted_val:
                 component_value = extracted_val
                 logging.info(f"  Value: {component_value}")
             else:
                 component_value = mpn
                 logging.info(f"  Value: {component_value} (from MPN)")

        # Step 3: Copy footprint (before symbol so we can set correct reference)
        logging.info(f"  Copying footprint...")
        
        # Determine patch flag: default True unless explicitly declined
        do_patch = True
        if patch_confirmed is False:
            do_patch = False
            
        footprint_ref = copy_footprint(footprint_source, FOOTPRINTS_DIR, part_id, patch_pads=do_patch)
        if footprint_ref:
            logging.info(f"    -> {footprint_ref}")
        else:
            logging.info(f"    -> No footprint found")

        # Step 4: Merge symbol into library
        logging.info(f"  Merging symbol...")
        target_symbol_lib = SYMBOLS_DIR / f"{SYMBOL_LIB_NAME}.kicad_sym"

        if merge_symbol_into_library(
            symbol_file, 
            target_symbol_lib, 
            part_id, 
            footprint_ref, 
            component_value,
            manufacturer=manufacturer,
            mpn=mpn,
            description=description,
            package=package
        ):
            symbol_ref = f"{SYMBOL_LIB_NAME}:{part_id}"
            logging.info(f"    -> {symbol_ref}")
        else:
            logging.info(f"    → Failed")
            return False, "Failed to merge symbol into library"

        # Step 5: Copy 3D model
        logging.info(f"  Copying 3D model...")
        model_source = temp_dir / "temp_footprint" / "packages3d"
        if not model_source.exists():
            model_source = temp_dir / "temp_footprint.pretty" / "packages3d"
        if not model_source.exists():
            model_source = temp_dir / "temp_footprint.pretty" / "3dmodels"
        if copy_3d_model(model_source, MODELS_DIR, part_id):
            logging.info(f"    -> {part_id}.step")

        logging.info(f"\n  [OK] Successfully added: {part_id}")
        return True, part_id

    except Exception as e:
        logging.error(f"  ✗ Error processing {lcsc_number}: {e}")
        # Log traceback as debug info
        logging.debug(traceback.format_exc())
        return False, str(e)
