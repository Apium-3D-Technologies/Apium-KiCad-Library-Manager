
import logging
import re
import shutil
from pathlib import Path
from typing import List, Dict, Optional

from .config import FOOTPRINT_LIB_NAME, FOOTPRINTS_PATH, MODELS_PATH

def parse_symbols_from_library(lib_path: Path) -> List[Dict]:
    """
    Parse all symbols from the .kicad_sym library and return as list of dicts.
    
    Args:
        lib_path: Path to the .kicad_sym file.
        
    Returns:
        List of dictionaries representing symbols.
    """
    if not lib_path.exists():
        logging.warning(f"Library path does not exist: {lib_path}")
        return []
    content = lib_path.read_text(encoding="utf-8")

    symbols = []
    idx = 0
    while True:
        start = content.find('(symbol "', idx)
        if start == -1:
            break
        # Find symbol name
        name_start = start + len('(symbol "')
        name_end = content.find('"', name_start)
        name = content[name_start:name_end]
        # Parenthesis counting to find block end
        parens = 1
        i = name_end + 1
        while i < len(content) and parens > 0:
            if content[i] == "(":
                parens += 1
            elif content[i] == ")":
                parens -= 1
            i += 1
        block = content[start:i]
        idx = i

        # Extract properties
        props = {}
        for prop_match in re.finditer(r'\(property\s+"([^"]+)"\s+"([^"]+)"', block):
            props[prop_match.group(1)] = prop_match.group(2)
            
        # Try to get LCSC and MPN
        lcsc = ""
        if "LCSC" in props and props["LCSC"]:
            lcsc = props["LCSC"]
        elif "ki_keywords" in props and props["ki_keywords"]:
            match = re.search(r"\bC\d{4,}\b", props["ki_keywords"])
            if match:
                lcsc = match.group(0)
            else:
                lcsc = props["ki_keywords"]
        mpn = props.get("Value") or name
        symbols.append(
            {
                "name": name,
                "mpn": mpn,
                "lcsc": lcsc,
                "properties": props,
                "body": block,
            }
        )
    return symbols

def remove_symbol_from_library(lib_path: Path, symbol_name: str) -> bool:
    """
    Remove a symbol by name from the .kicad_sym library.
    
    Args:
        lib_path: Path to the .kicad_sym file.
        symbol_name: Name of the symbol to remove.
        
    Returns:
        True if removed, False otherwise.
    """
    if not lib_path.exists():
        logging.error(f"Library file not found: {lib_path}")
        return False
    content = lib_path.read_text(encoding="utf-8")

    logging.debug(f"Removing symbol '{symbol_name}' from {lib_path}")
    
    # Check if file is valid
    if not content.strip().startswith("(kicad_symbol_lib"):
        logging.error("Invalid library file format")
        return False

    removed = False
    new_content = ""
    
    # Find the start of the first symbol to preserve header
    first_symbol_start = content.find('(symbol "')
    if first_symbol_start == -1:
        logging.info("No symbols found in library")
        return False
        
    current_pos = 0
    while True:
        start = content.find('(symbol "', current_pos)
        if start == -1:
            # Append the rest of the file
            new_content += content[current_pos:]
            break
            
        # Capture content between previous position and this symbol
        pre_symbol_chunk = content[current_pos:start]
        
        name_start = start + len('(symbol "')
        name_end = content.find('"', name_start)
        name = content[name_start:name_end]
        
        # Parenthesis counting to find block end
        parens = 1
        i = name_end + 1
        while i < len(content) and parens > 0:
            if content[i] == "(":
                parens += 1
            elif content[i] == ")":
                parens -= 1
            i += 1
            
        if name == symbol_name:
            logging.debug(f"Removing block for symbol '{symbol_name}'")
            removed = True
            # When removing, strip trailing whitespace from the pre-chunk
            # This prevents accumulation of indentation/newlines
            new_content += pre_symbol_chunk.rstrip()
            # Skip this block
            current_pos = i
        else:
            # Keep this block
            new_content += pre_symbol_chunk
            new_content += content[start:i]
            current_pos = i

    logging.debug(f"Removed: {removed}")

    # Write only if new_content is not empty and starts with (kicad_symbol_lib
    if removed and new_content.strip().startswith("(kicad_symbol_lib"):
        # Create backup
        backup_path = str(lib_path) + ".bak"
        try:
            shutil.copy(str(lib_path), backup_path)
            logging.info(f"Backup created at {backup_path}")
        except Exception as e:
            logging.error(f"Backup error: {e}")

        lib_path.write_text(new_content, encoding="utf-8")
        logging.info(f"Successfully removed symbol '{symbol_name}'")
    elif removed:
        logging.error("Resulting file would be invalid or empty. Aborting write.")
        return False
        
    return removed

def merge_symbol_into_library(
    symbol_file: Path,
    target_lib: Path,
    new_name: str,
    footprint_ref: str = None,
    value_override: str = None,
) -> bool:
    """
    Merge a symbol from a downloaded file into the main library.
    """
    if not symbol_file.exists():
        logging.warning(f"  Warning: Symbol file not found: {symbol_file}")
        return False

    source_content = symbol_file.read_text(encoding="utf-8")

    # Extract the symbol content
    symbol_match = re.search(
        r'(\(symbol\s+)"([^"]+)"(.*?\n\s*\)\s*)\n\s*\)\s*$', source_content, re.DOTALL
    )

    if not symbol_match:
        logging.warning(f"  Warning: Could not parse symbol content from {symbol_file}")
        return False

    # Build the renamed symbol
    symbol_content = f'{symbol_match.group(1)}"{new_name}"{symbol_match.group(3)}'

    # Replace internal references to the old name with the new name
    old_name = symbol_match.group(2)
    symbol_content = symbol_content.replace(f'"{old_name}_', f'"{new_name}_')

    # Update footprint reference if provided
    if footprint_ref:
        symbol_content = re.sub(
            r'\(property\s+"Footprint"\s+"[^"]*"',
            f'(property "Footprint" "{footprint_ref}"',
            symbol_content,
        )

    # Update Value property if provided
    if value_override:
        symbol_content = re.sub(
            r'\(property\s+"Value"\s+"[^"]*"',
            f'(property "Value" "{value_override}"',
            symbol_content,
        )

    # Ensure target library exists
    if not target_lib.exists():
        initial_content = """(kicad_symbol_lib
  (version 20231120)
  (generator "apium_add_part")
  (generator_version "1.0")
)
"""
        target_lib.parent.mkdir(parents=True, exist_ok=True)
        target_lib.write_text(initial_content, encoding="utf-8")

    # Read target library
    target_content = target_lib.read_text(encoding="utf-8")

    # Check if symbol already exists
    if f'(symbol "{new_name}"' in target_content:
        logging.warning(f"  Warning: Symbol '{new_name}' already exists in library, skipping")
        return True

    # Insert the new symbol before the final closing parenthesis
    last_paren = target_content.rfind(")")
    if last_paren == -1:
        logging.error(f"  Error: Invalid library file format")
        return False

    new_content = (
        target_content[:last_paren].rstrip() + "\n  " + symbol_content.strip() + "\n)\n"
    )

    target_lib.write_text(new_content, encoding="utf-8")
    return True

def copy_footprint(source_dir: Path, target_dir: Path, new_name: str) -> Optional[str]:
    """Copy footprint file to target directory and rename if needed."""
    
    # Find the footprint file
    footprint_files = list(source_dir.glob("*.kicad_mod"))
    if not footprint_files:
        footprint_files = list(source_dir.glob("**/*.kicad_mod"))

    if not footprint_files:
        logging.warning(f"  Warning: No footprint files found in {source_dir}")
        return None

    source_fp = footprint_files[0]

    # Ensure target .pretty directory exists
    target_pretty = target_dir / f"{FOOTPRINT_LIB_NAME}.pretty"
    target_pretty.mkdir(parents=True, exist_ok=True)

    # Read and modify footprint content
    fp_content = source_fp.read_text(encoding="utf-8")

    # Update the footprint name
    fp_content = re.sub(
        r'\(footprint\s+"[^"]*"', f'(footprint "{new_name}"', fp_content, count=1
    )
    fp_content = re.sub(
        r'\(module\s+"[^"]*"', f'(module "{new_name}"', fp_content, count=1
    )

    # PATCH: Fix empty pad names if present
    # Find all pads with empty names: (pad "" ... (at X Y) ...)
    # We will assign numbers 1, 2, 3... based on position (Sort by X, then Y)
    
    # Regex to find pads and their coordinates
    # Group 1: Full match start to (at
    # Group 2: X
    # Group 3: Y
    # Group 4: Rest of the line/block
    # Note: This is a bit complex to do with simple regex replacement because we need to sort.
    # So we will find all matches, parse coordinates, determine mapping, and then replace.
    
    pad_matches = []
    # Match (pad "" ... (at x y ...
    pattern = re.compile(r'\(pad\s+""\s+.*?\s+\(at\s+([-\d\.]+)\s+([-\d\.]+)')
    
    for i, match in enumerate(pattern.finditer(fp_content)):
        try:
            x = float(match.group(1))
            y = float(match.group(2))
            pad_matches.append({
                "index": i,
                "x": x,
                "y": y,
                "start": match.start(),
                "end": match.end()
            })
        except ValueError:
            pass
            
    if pad_matches:
        logging.info(f"    Patching {len(pad_matches)} empty pads...")
        # Sort by X then Y. 
        # Usually Pin 1 is Top-Left or Left.
        # For 2-pin: Left is 1.
        # For Quad: Counter-clockwise starting from Top-Left?
        # This is a heuristic.
        pad_matches.sort(key=lambda p: (p["x"], p["y"]))
        
        # Create a mapping from original index to new number
        # We need to be careful not to mess up the file by replacing one by one if offsets change.
        # But since we are replacing 'pad ""' with 'pad "N"', the length changes by len(str(N)) - 2.
        # Actually 'pad ""' is length 6. 'pad "1"' is length 7.
        
        # We will reconstruct the file or use a placeholder strategy.
        # Easiest is to split the string and rebuild.
        
        # Map start_pos -> new_number
        pos_to_num = {p["start"]: str(i + 1) for i, p in enumerate(pad_matches)}
        
        new_fp_content = ""
        last_pos = 0
        for match in pattern.finditer(fp_content):
            if match.start() in pos_to_num:
                new_num = pos_to_num[match.start()]
                # Append content before this match
                new_fp_content += fp_content[last_pos:match.start()]
                # Append patched pad start
                # The match was (pad "" ... (at ...
                # We want (pad "N" ... (at ...
                original_text = match.group(0)
                patched_text = original_text.replace('(pad ""', f'(pad "{new_num}"', 1)
                new_fp_content += patched_text
                last_pos = match.end()
            else:
                # Should not happen if we iterate same pattern
                pass
                
        new_fp_content += fp_content[last_pos:]
        fp_content = new_fp_content

    # Update 3D model path
    fp_content = re.sub(
        r'\(model\s+"[^"]*"',
        f'(model "${{APIUM_LIB}}/3dmodels/{new_name}.step"',
        fp_content,
    )
    fp_content = re.sub(
        r'\(model\s+([^\s"()][^\s()]*)\s*$',
        f'(model "${{APIUM_LIB}}/3dmodels/{new_name}.step"',
        fp_content,
        flags=re.MULTILINE,
    )

    target_fp = target_pretty / f"{new_name}.kicad_mod"

    if target_fp.exists():
        logging.warning(f"  Warning: Footprint '{new_name}' already exists, skipping")
        return f"{FOOTPRINT_LIB_NAME}:{new_name}"

    target_fp.write_text(fp_content, encoding="utf-8")
    return f"{FOOTPRINT_LIB_NAME}:{new_name}"

def copy_3d_model(source_dir: Path, target_dir: Path, new_name: str) -> bool:
    """Copy 3D model to target directory."""
    
    model_files = list(source_dir.glob("**/*.step")) + list(
        source_dir.glob("**/*.STEP")
    )
    model_files += list(source_dir.glob("**/*.stp")) + list(source_dir.glob("**/*.STP"))
    model_files += list(source_dir.glob("**/*.wrl")) + list(source_dir.glob("**/*.WRL"))

    if not model_files:
        logging.info(f"  Note: No 3D model found")
        return False

    target_dir.mkdir(parents=True, exist_ok=True)

    for model in model_files:
        ext = model.suffix.lower()
        target_model = target_dir / f"{new_name}{ext}"

        if target_model.exists():
            logging.info(f"  Note: 3D model already exists, skipping")
            continue

        shutil.copy2(model, target_model)

    return True

def delete_footprint_and_model(symbol: dict):
    """Delete footprint and 3D model for a given symbol dict."""
    fp_name = symbol["name"]
    
    # Footprint
    fp_file = FOOTPRINTS_PATH / f"{fp_name}.kicad_mod"
    if fp_file.exists():
        logging.info(f"Deleting footprint: {fp_file}")
        fp_file.unlink()
        
    # 3D Models
    for ext in [".step", ".stp", ".wrl"]:
        model_file = MODELS_PATH / f"{fp_name}{ext}"
        if model_file.exists():
            logging.info(f"Deleting 3D model: {model_file}")
            model_file.unlink()

def generate_part_id(part_info: dict) -> str:
    """Generate a unique part ID based on the component."""
    mpn = part_info.get("mpn", "").strip()
    lcsc = part_info.get("lcsc", "").strip()

    if mpn:
        clean_mpn = re.sub(r"[^\w\-]", "_", mpn)
        return clean_mpn

    return lcsc
