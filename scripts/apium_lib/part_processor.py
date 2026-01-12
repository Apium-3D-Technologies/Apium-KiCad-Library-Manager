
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
    patch_confirmed: Optional[bool] = None,
    ref_symbol: str = None,
    ref_footprint: str = None,
    ref_model: str = None,
    reference: str = None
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
        
        # Determine all unique parts we need to download
        # Default source is lcsc_number (Target)
        # If specific refs are provided, we need those too.
        
        parts_to_download = {lcsc_number}
        if ref_symbol: parts_to_download.add(ref_symbol)
        if ref_footprint: parts_to_download.add(ref_footprint)
        if ref_model: parts_to_download.add(ref_model)
        
        # Download each required part into its own subfolder to avoid collisions
        for part in parts_to_download:
            logging.info(f"    Fetching data for {part}...")
            # We use temp_base (which is 'temp') and append part number -> 'temp/C1234'
            # Wait, the 'temp_dir' passed in is already 'temp/C1234'. we should use temp_base as parent?
            # Actually process_part receives 'temp_base' which IS 'temp/C1234' in the current logic?
            # Let's check the caller: AddPartWorker sets temp_dir = Path(os.getenv("TEMP")) / "apium_kicad_import"
            
            # The previous logic was: temp_dir = temp_base / lcsc_number.
            # So temp_base passed to process_part is actually the ROOT temp dir?
            # Let's check line 43: temp_dir = temp_base / lcsc_number
            # Yes. So we can create sibling folders for references.
            
            part_dir = temp_base / part
            part_dir.mkdir(parents=True, exist_ok=True)
            
            # Optimization: Check if already downloaded? JLC2KiCad handles some, but let's be safe.
            if not run_jlc2kicad(part, part_dir):
                if part == lcsc_number and not (ref_symbol and ref_footprint and ref_model):
                     # Only fatal if we NEED this part (i.e. it's the target and we aren't overriding everything)
                     # Actually we always need target for metadata, but JLC2KiCad fail implies specific geometry fail usually.
                     # If we use references for everything, we might survive target geometry fail?
                     logging.warning(f"Failed to download {part}. Hopefully we don't need its geometry.")
                elif part != lcsc_number:
                     return False, f"Failed to download reference part {part}"

        # Define source directories based on inputs
        # If ref is None, we use the target (lcsc_number)
        sym_source_dir = temp_base / (ref_symbol if ref_symbol else lcsc_number)
        fp_source_dir = temp_base / (ref_footprint if ref_footprint else lcsc_number)
        model_source_dir = temp_base / (ref_model if ref_model else (ref_footprint if ref_footprint else lcsc_number))
        
        # We need a primary 'working' directory for the logic below that expects 'temp_dir'.
        # We'll stick to 'temp_dir' (Target) as the main context, but pull extracting files from source dirs.
        temp_dir = temp_base / lcsc_number

        # Step 2.5: Check for footprint issues (empty pads)
        footprint_source = fp_source_dir / "temp_footprint"
        if not footprint_source.exists():
             footprint_source = fp_source_dir / "temp_footprint.pretty"
        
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
        # Use sym_source_dir for symbol extraction
        symbol_file = sym_source_dir / "symbol" / "temp_symbol.kicad_sym"
        if not symbol_file.exists():
            symbol_file = sym_source_dir / "temp_symbol.kicad_sym"
        
        if not symbol_file.exists():
             return False, f"Symbol file not found in {sym_source_dir}"

        if value_override:
             component_value = value_override
             logging.info(f"  Value: {component_value} (User Override)")
        elif ref_symbol and ref_symbol != lcsc_number:
             # If using a reference symbol, ignore its value
             component_value = mpn
             logging.info(f"  Value: {component_value} (from MPN, ignoring Reference Symbol)")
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
            package=package,
            part_nr=mpn, # Part-Nr. mirrors MPN
            reference=reference
        ):
            symbol_ref = f"{SYMBOL_LIB_NAME}:{part_id}"
            logging.info(f"    -> {symbol_ref}")
        else:
            logging.info(f"    → Failed")
            return False, "Failed to merge symbol into library"

        # Step 5: Copy 3D model
        logging.info(f"  Copying 3D model...")
        model_source = model_source_dir / "temp_footprint" / "packages3d"
        if not model_source.exists():
            model_source = model_source_dir / "temp_footprint.pretty" / "packages3d"
        if not model_source.exists():
            model_source = model_source_dir / "temp_footprint.pretty" / "3dmodels"
        if copy_3d_model(model_source, MODELS_DIR, part_id):
            logging.info(f"    -> {part_id}.step")

        logging.info(f"\n  [OK] Successfully added: {part_id}")
        return True, part_id

    except Exception as e:
        logging.error(f"  ✗ Error processing {lcsc_number}: {e}")
        # Log traceback as debug info
        logging.debug(traceback.format_exc())
        return False, str(e)
