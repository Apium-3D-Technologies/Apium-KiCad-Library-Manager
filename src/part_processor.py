from apium_lib.localization import tr

import logging
import re
import shutil
import traceback
from pathlib import Path

from . import config
from .lcsc_api import fetch_part_info
from .easyeda_importer import import_component, extract_value_from_symbol
from .library_ops import (
    generate_part_id, 
    copy_footprint, 
    copy_manual_footprint,
    merge_symbol_into_library, 
    copy_3d_model,
    check_footprint_pads,
    update_symbol_properties, import_collision,
)

from typing import Tuple, Optional

from .library_transactions import transactional


@transactional("feat: Add library part", lazy_models=True)
def process_part(
    lcsc_number: str,
    temp_base: Path, 
    value_override: str = None, 
    patch_confirmed: Optional[bool] = None,
    ref_symbol: str = None,
    ref_footprint: str = None,
    ref_model: str = None,
    reference: str = None,
    jlc_status: str = None,
    part_info: dict = None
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
        part_info = dict(part_info) if part_info is not None else fetch_part_info(lcsc_number)
        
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

        # Step 2: Download component files with the native EasyEDA importer
        logging.info(f"  Downloading component files...")
        
        # Determine all unique parts we need to download
        # Default source is lcsc_number (Target)
        # If specific refs are provided, we need those too.
        
        parts_to_download = {
            ref_symbol or lcsc_number,
            ref_footprint or lcsc_number,
            ref_model or ref_footprint or lcsc_number,
        }
        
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
            
            # Optimization: Check if already downloaded? the native EasyEDA importer handles some, but let's be safe.
            if not import_component(part, part_dir):
                if part == lcsc_number and not (ref_symbol and ref_footprint and ref_model):
                     # Only fatal if we NEED this part (i.e. it's the target and we aren't overriding everything)
                     # Actually we always need target for metadata, but the native EasyEDA importer fail implies specific geometry fail usually.
                     # If we use references for everything, we might survive target geometry fail?
                     logging.warning(f"Failed to download {part}. Hopefully we don't need its geometry.")
                elif part != lcsc_number:
                     return False, tr('Failed to download reference part {p0}', p0=part)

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
        if import_collision(part_id):
            return False, tr("Part or footprint already exists: {name}", name=part_id)
        logging.info(f"  Part ID: {part_id}")

        # Extract component value from generated symbol
        # Use sym_source_dir for symbol extraction
        symbol_file = sym_source_dir / "symbol" / "temp_symbol.kicad_sym"
        if not symbol_file.exists():
            symbol_file = sym_source_dir / "temp_symbol.kicad_sym"
        
        if not symbol_file.exists():
             return False, tr('Symbol file not found in {p0}', p0=sym_source_dir)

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
            
        footprint_ref = copy_footprint(footprint_source, config.get_library().footprints.parent, part_id, patch_pads=do_patch)
        if footprint_ref:
            logging.info(f"    -> {footprint_ref}")
        else:
            logging.info(f"    -> No footprint found")

        # Step 4: Merge symbol into library
        logging.info(f"  Merging symbol...")
        target_symbol_lib = config.get_library().symbols.parent / f"{config.get_library().symbol_name}.kicad_sym"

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
            reference=reference,
            lcsc=lcsc_number,
            jlc_status=jlc_status
        ):
            symbol_ref = f"{config.get_library().symbol_name}:{part_id}"
            logging.info(f"    -> {symbol_ref}")
        else:
            logging.info(f"    → Failed")
            return False, tr('Failed to merge symbol into library')

        # Step 5: Copy 3D model
        logging.info(f"  Copying 3D model...")
        model_source = model_source_dir / "temp_footprint" / "packages3d"
        if not model_source.exists():
            model_source = model_source_dir / "temp_footprint.pretty" / "packages3d"
        if not model_source.exists():
            model_source = model_source_dir / "temp_footprint.pretty" / "3dmodels"
        if copy_3d_model(model_source, config.get_library().models, part_id):
            logging.info(f"    -> {part_id}.step")

        logging.info(f"\n  [OK] Successfully added: {part_id}")
        return True, part_id

    except Exception as e:
        logging.error(f"  ✗ Error processing {lcsc_number}: {e}")
        # Log traceback as debug info
        logging.debug(traceback.format_exc())
        return False, str(e)


def _replace_local_model_reference(target_id: str, model_extension: str) -> None:
    """Point the target footprint at its locally copied 3D model, if present."""
    footprint_file = config.get_library().footprints.parent / f"{config.get_library().footprint_name}.pretty" / f"{target_id}.kicad_mod"
    if not footprint_file.exists():
        return

    model_path = f"{config.get_library().model_reference(target_id + model_extension)}"
    content = footprint_file.read_text(encoding="utf-8")
    model_pattern = r'(\(model\s+)(?:"[^"]*"|[^\s()]+)'
    if re.search(model_pattern, content):
        content = re.sub(
            model_pattern,
            rf'\g<1>"{model_path}"',
            content,
            count=1,
        )
    else:
        model_block = (
            f'  (model "{model_path}"\n'
            '    (offset (xyz 0 0 0))\n'
            '    (scale (xyz 1 1 1))\n'
            '    (rotate (xyz 0 0 0))\n'
            '  )\n'
        )
        last_paren = content.rfind(")")
        if last_paren == -1:
            logging.warning("Could not add the 3D model reference to %s", footprint_file)
            return
        content = content[:last_paren] + model_block + content[last_paren:]

    footprint_file.write_text(content, encoding="utf-8")


@transactional("fix: Replace part geometry")
def update_part_geometry_from_file(
    target_id: str,
    target_lcsc: str,
    source_file: Path,
    update_type: str,
    current_properties: dict = None,
) -> Tuple[bool, str]:
    """Replace one target geometry from a local file."""
    source_file = Path(source_file)
    if not source_file.is_file():
        return False, tr('Local source file not found: {p0}', p0=source_file)

    props = current_properties or {}
    try:
        if update_type == "symbol":
            if source_file.suffix.lower() != ".kicad_sym":
                return False, tr('Select a .kicad_sym file for a symbol update.')

            target_symbol_lib = config.get_library().symbols.parent / f"{config.get_library().symbol_name}.kicad_sym"
            from .library_ops import remove_symbol_from_library
            remove_symbol_from_library(target_symbol_lib, target_id)

            if not merge_symbol_into_library(
                symbol_file=source_file,
                target_lib=target_symbol_lib,
                new_name=target_id,
                footprint_ref=props.get("Footprint"),
                value_override=props.get("Value", target_id),
                manufacturer=props.get("Manufacturer", ""),
                mpn=props.get("MPN", ""),
                description=props.get("Description", ""),
                package=props.get("Package", ""),
                part_nr=props.get("MPN", ""),
                reference=props.get("Reference", "U"),
                lcsc=target_lcsc,
                jlc_status=props.get("JLC-Avbl", ""),
            ):
                return False, tr('Failed to merge local symbol into the library')

            if props and not update_symbol_properties(target_symbol_lib, target_id, props):
                return False, tr('Symbol copied, but failed to restore its properties')
            return True, tr('Symbol updated from local file {p0}', p0=source_file.name)

        if update_type == "footprint":
            if source_file.suffix.lower() != ".kicad_mod":
                return False, tr('Select a .kicad_mod file for a footprint update.')

            if not copy_manual_footprint(source_file, config.get_library().footprints.parent, target_id):
                return False, tr('Failed to copy local footprint into the library')
            return True, tr('Footprint updated from local file {p0}', p0=source_file.name)

        if update_type == "model":
            if source_file.suffix.lower() not in {".step", ".stp", ".wrl"}:
                return False, tr('Select a .step, .stp, or .wrl file for a 3D model update.')

            # STEP and STP are equivalent formats; use .step so the standard
            # footprint model reference remains predictable.
            model_extension = ".step" if source_file.suffix.lower() in {".step", ".stp"} else ".wrl"
            config.get_library().models.mkdir(parents=True, exist_ok=True)
            target_model = config.get_library().models / f"{target_id}{model_extension}"
            shutil.copy2(source_file, target_model)

            for extension in {".step", ".stp", ".wrl", ".STEP", ".STP", ".WRL"}:
                old_model = config.get_library().models / f"{target_id}{extension}"
                if old_model.exists() and not old_model.samefile(target_model):
                    old_model.unlink()

            _replace_local_model_reference(target_id, model_extension)
            return True, tr('3D Model updated from local file {p0}', p0=source_file.name)

        return False, tr('Unknown update type')
    except OSError as error:
        logging.error("Could not copy local %s: %s", update_type, error)
        return False, str(error)


@transactional("fix: Update part geometry")
def update_part_geometry(
    target_id: str,
    target_lcsc: str,
    ref_lcsc: str,
    update_type: str,
    temp_dir: Path,
    current_properties: dict = None
) -> Tuple[bool, str]:
    """
    Update a specific geometry (Symbol, Footprint, or Model) from a reference part.
    Preserves the target's LCSC number and other properties.
    """
    logging.info(f"\n{'=' * 60}")
    logging.info(f"Updating Geometry for {target_id}")
    logging.info(f"Source: {ref_lcsc} -> Target: {target_lcsc}")
    logging.info(f"Type: {update_type}")
    logging.info(f"{'=' * 60}")
    
    # temp_dir is passed ready to be used
    temp_dir.mkdir(parents=True, exist_ok=True)
    
    try:
        # 1. Download Reference Part
        logging.info(f"  Downloading reference part {ref_lcsc}...")
        ref_dir = temp_dir / ref_lcsc
        ref_dir.mkdir(parents=True, exist_ok=True)
        
        if not import_component(ref_lcsc, ref_dir):
            return False, tr('Failed to download reference part {p0}', p0=ref_lcsc)
            
        # 2. Perform Update based on type
        if update_type == "symbol":
            logging.info("  Updating Symbol...")
            # Source symbol
            symbol_file = ref_dir / "symbol" / "temp_symbol.kicad_sym"
            if not symbol_file.exists():
                symbol_file = ref_dir / "temp_symbol.kicad_sym"
            
            if not symbol_file.exists():
                 return False, tr('Reference symbol file not found')
            
            target_symbol_lib = config.get_library().symbols.parent / f"{config.get_library().symbol_name}.kicad_sym"
            
            # Remove old symbol first (clean replacement) - optional but safer to ensure clean slate?
            # Actually merge_symbol_into_library appends, it doesn't replace in-place well if it exists?
            # library_ops.py: "Warning: Symbol ... already exists ... skipping"
            # SO we MUST remove it first!
            from .library_ops import remove_symbol_from_library
            remove_symbol_from_library(target_symbol_lib, target_id)
            
            # Prepare properties
            props = current_properties or {}
            val = props.get("Value", target_id)
            mpn = props.get("MPN", "")
            mfr = props.get("Manufacturer", "")
            desc = props.get("Description", "")
            pkg = props.get("Package", "")
            ref = props.get("Reference", "U") # Default U
            
            if merge_symbol_into_library(
                symbol_file=symbol_file,
                target_lib=target_symbol_lib,
                new_name=target_id,         # Keep same ID
                footprint_ref=props.get("Footprint"), # Keep same footprint ref if not changing FP
                value_override=val,
                manufacturer=mfr,
                mpn=mpn,
                description=desc,
                package=pkg,
                part_nr=mpn,
                reference=ref,
                lcsc=target_lcsc # CRITICAL: Ensure we write the TARGET LCSC
            ):
                 return True, tr('Symbol updated from {p0}', p0=ref_lcsc)
            else:
                 return False, tr('Failed to merge symbol')

        elif update_type == "footprint":
            logging.info("  Updating Footprint...")
            # Source footprint
            fp_source = ref_dir / "temp_footprint"
            if not fp_source.exists(): fp_source = ref_dir / "temp_footprint.pretty"
            
            if not fp_source.exists():
                return False, tr('Reference footprint source not found')
            
            fp_ref = copy_footprint(fp_source, config.get_library().footprints.parent, target_id, patch_pads=True)
            
            if fp_ref:
                return True, tr('Footprint updated from {p0}', p0=ref_lcsc)
            else:
                return False, tr('Failed to copy footprint')

        elif update_type == "model":
            logging.info("  Updating 3D Model...")
            # Source model
            model_source = ref_dir / "temp_footprint" / "packages3d"
            if not model_source.exists(): model_source = ref_dir / "temp_footprint.pretty" / "packages3d"
            if not model_source.exists(): model_source = ref_dir / "temp_footprint.pretty" / "3dmodels"
            
            # Remove old model first? copy_3d_model skips if exists.
            # We need to force overwrite or delete old.
            # copy_3d_model implementation: "if target_model.exists(): skipping"
            # So we MUST delete old models for this ID.
            
            # Naive delete of potential model files
            for ext in [".step", ".stp", ".wrl", ".STEP", ".STP", ".WRL"]:
                old_f = config.get_library().models / f"{target_id}{ext}"
                if old_f.exists():
                    old_f.unlink()
            
            if copy_3d_model(model_source, config.get_library().models, target_id):
                 return True, tr('3D Model updated from {p0}', p0=ref_lcsc)
            else:
                 return False, tr('Failed to copy 3D model')
        
        return False, tr('Unknown update type')

    except Exception as e:
        logging.error(f"  ✗ Update failed: {e}")
        logging.debug(traceback.format_exc())
        return False, str(e)
