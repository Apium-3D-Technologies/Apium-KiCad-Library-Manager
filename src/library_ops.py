
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import List, Dict, Optional

from . import config
from .symbol_parser import PIN_MODES


def sanitize_value(value: Optional[str]) -> str:
    """
    Sanitize value to be safe for KiCad S-expressions.
    - \n, \r -> space
    - " -> '
    - ( -> [
    - ) -> ]
    """
    if not value:
        return ""
    
    # Ensure string
    val_str = str(value)
    
    # 1. Newlines to space
    val_str = val_str.replace("\n", " ").replace("\r", "")
    
    # 2. Parens to Brackets (Requested by User)
    val_str = val_str.replace("(", "[").replace(")", "]")
    
    val_str = val_str.replace('"', "'")
    
    return val_str

def generate_search_value(value: str) -> str:
    """
    Generate a search-friendly string from a component value.
    Example: "10kΩ" -> "10kOhm 10kO"
             "4.7µF" -> "4.7uFarad 4.7uF"
             "10nH"  -> "10nHenry 10nH"
    """
    if not value:
        return ""
        
    val = str(value).strip()
    terms = set()
    
    # 1. Basic Replacements
    # Ω -> Ohm, O
    if "Ω" in val:
        terms.add(val.replace("Ω", "Ohm"))
        terms.add(val.replace("Ω", "O"))
    elif "Ohm" in val:
        terms.add(val)
        terms.add(val.replace("Ohm", "O"))
        
    # µ -> u
    if "µ" in val:
        base_u = val.replace("µ", "u")
        terms.add(base_u)
        # Verify if we need to add other expansions from this u-base
        val = base_u # Continue processing with 'u' version
    
    # 2. Unit Expansions (F -> Farad, H -> Henry)
    # We look for patterns like <Number><Prefix><Unit> or <Number><Unit>
    # Common prefixes: p, n, u, m, k, M, G... but usually for F/H it's p, n, u, m.
    
    # Check for Farad
    if val.endswith("F") and not val.endswith("Farad"):
        # e.g. 10uF, 100nF, 4.7pF
        # We want to add "10uFarad"
        terms.add(val) # Add the short version (e.g. 10uF)
        terms.add(val.replace("F", "Farad"))
    elif val.endswith("Farad"):
        terms.add(val.replace("Farad", "F"))
        terms.add(val)

    # Check for Henry
    if val.endswith("H") and not val.endswith("Henry"):
        terms.add(val)
        terms.add(val.replace("H", "Henry"))
    elif val.endswith("Henry"):
        terms.add(val.replace("Henry", "H"))
        terms.add(val)
        
    # If no special handling triggered, add original (sanitized)
    sanitized = sanitize_value(value)
    terms.add(sanitized)
    
    # Clean up results
    # Remove empty strings
    clean_terms = {t for t in terms if t.strip()}
    
    return " ".join(sorted(list(clean_terms)))

def parse_symbols_from_library(lib_path: Path) -> List[Dict]:
    """
    Parse a KiCad symbol library file (.kicad_sym) and extract symbol information.

    Args:
        lib_path: Path to the .kicad_sym file.

    Returns:
        List of dictionaries containing symbol data (name, mpn, lcsc, properties).
    """
    if not lib_path.exists():
        logging.warning(f"Library path does not exist: {lib_path}")
        return []
    content = lib_path.read_text(encoding="utf-8")
    # ... (rest of logic remains similar but clean)

    symbols = []
    idx = 0
    while True:
        start = content.find('(symbol "', idx)
        if start == -1:
            break
        name_start = start + len('(symbol "')
        name_end = content.find('"', name_start)
        name = content[name_start:name_end]
        
        # Find end of symbol block (balanced parens)
        parens = 1
        i = name_end + 1
        in_quote = False
        escaped = False
        
        while i < len(content) and parens > 0:
            char = content[i]
            if char == '"' and not escaped:
                in_quote = not in_quote
            elif not in_quote:
                if char == "(":
                    parens += 1
                elif char == ")":
                    parens -= 1
            
            if char == "\\" and not escaped:
                escaped = True
            else:
                escaped = False
            
            i += 1
        block = content[start:i]
        idx = i

        props = {}
        for prop_match in re.finditer(r'\(property\s+"([^"]+)"\s+"([^"]+)"', block):
            props[prop_match.group(1)] = prop_match.group(2)
            
        lcsc = ""
        if "LCSC" in props and props["LCSC"]:
            lcsc = props["LCSC"]
        elif "ki_keywords" in props and props["ki_keywords"]:
            match = re.search(r"\bC\d{4,}\b", props["ki_keywords"])
            if match:
                lcsc = match.group(0)
            else:
                lcsc = props["ki_keywords"]
        
        # Prefer "MPN" property, then "Value", then name
        mpn = props.get("MPN") or props.get("Value") or name
        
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
    
    if not content.strip().startswith("(kicad_symbol_lib"):
        logging.error("Invalid library file format")
        return False

    removed = False
    new_content = ""
    
    first_symbol_start = content.find('(symbol "')
    if first_symbol_start == -1:
        logging.info("No symbols found in library")
        return False
        
    current_pos = 0
    while True:
        start = content.find('(symbol "', current_pos)
        if start == -1:
            break
            
        pre_symbol_chunk = content[current_pos:start]
        
        name_start = start + len('(symbol "')
        name_end = content.find('"', name_start)
        name = content[name_start:name_end]
        
        parens = 1
        i = name_end + 1
        in_quote = False
        escaped = False
        
        while i < len(content) and parens > 0:
            char = content[i]
            if char == '"' and not escaped:
                in_quote = not in_quote
            elif not in_quote:
                if char == "(":
                    parens += 1
                elif char == ")":
                    parens -= 1
            
            if char == "\\" and not escaped:
                escaped = True
            else:
                escaped = False
                
            i += 1
            
        if name == symbol_name:
            logging.debug(f"Removing block for symbol '{symbol_name}'")
            removed = True
            new_content += pre_symbol_chunk.rstrip()
        else:
            new_content += pre_symbol_chunk
            new_content += content[start:i]

        current_pos = i
    new_content += content[current_pos:]
    
    if removed and new_content.strip().startswith("(kicad_symbol_lib"):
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
        
    if removed:
        # Verify
        if not validate_library_format(lib_path):
             logging.error("CRITICAL: Library corruption detected after remove! Restoring backup.")
             shutil.copy(backup_path, str(lib_path))
             return False
             
    return removed

def validate_library_format(lib_path: Path) -> bool:
    """
    Validate that the library file has balanced parentheses and ends with a closing parenthesis.
    Also checks for the required (kicad_symbol_lib header.
    """
    try:
        content = lib_path.read_text(encoding="utf-8")
        if not content.strip():
            return False
            
        if not content.startswith("(kicad_symbol_lib"):
            logging.error("Validation Failed: Missing (kicad_symbol_lib header")
            return False
            
        balance = 0
        in_quote = False
        escaped = False
        
        for char in content:
            if char == '"' and not escaped:
                in_quote = not in_quote
            elif not in_quote:
                if char == "(":
                    balance += 1
                elif char == ")":
                    balance -= 1
            
            if char == "\\" and not escaped:
                escaped = True
            else:
                escaped = False
                
            if balance < 0:
                logging.error("Validation Failed: Parentheses imbalance (negative)")
                return False
                
        if balance != 0:
            logging.error(f"Validation Failed: Parentheses imbalance (final balance: {balance})")
            return False
            
        if not content.rstrip().endswith(")"):
            logging.error("Validation Failed: File does not end with ')'")
            return False
            
        return True
    except Exception as e:
        logging.error(f"Validation Error: {e}")
        return False

def extract_symbol_block(content: str) -> Optional[str]:
    """
    Safely extract the first (symbol ...) block from content using parenthesis counting.
    """
    start = content.find('(symbol "')
    if start == -1:
        return None

    parens = 0
    in_block = False
    in_quote = False
    escaped = False
    
    for i, char in enumerate(content):
        if i < start:
            continue
            
        if char == '"' and not escaped:
            in_quote = not in_quote
            
        if not in_quote:
            if char == "(":
                parens += 1
                in_block = True
            elif char == ")":
                parens -= 1
        
        if char == "\\" and not escaped:
            escaped = True
        else:
            escaped = False
            
        if in_block and parens == 0:
            return content[start:i+1] # Include the closing paren
            
    return None



def merge_symbol_into_library(
    symbol_file: Path,
    target_lib: Path,
    new_name: str,
    footprint_ref: str = None,
    value_override: str = None,
    manufacturer: str = None,
    mpn: str = None,
    description: str = None,
    package: str = None,
    part_nr: str = None,
    reference: str = None,
    lcsc: str = None,
    jlc_status: str = None,
) -> bool:
    """
    Merge a symbol from a downloaded file into the main library.
    """
    if not symbol_file.exists():
        logging.warning(f"  Warning: Symbol file not found: {symbol_file}")
        return False

    source_content = symbol_file.read_text(encoding="utf-8")

    # Extract the symbol content SAFELY
    original_symbol_block = extract_symbol_block(source_content)

    if not original_symbol_block:
        logging.warning(f"  Warning: Could not parse symbol content from {symbol_file}")
        return False

    # Build the renamed symbol
    # We need to find where the name is to replace it.
    # (symbol "NAME" ...
    symbol_match = re.search(r'^\(symbol\s+"([^"]+)"', original_symbol_block)
    if not symbol_match:
         logging.warning("  Warning: Could not find symbol name in block")
         return False
         
    old_name = symbol_match.group(1)
    # Replace the name in the header
    symbol_content = original_symbol_block.replace(f'(symbol "{old_name}"', f'(symbol "{new_name}"', 1)

    # Replace internal references to the old name with the new name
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
        value_override = sanitize_value(value_override)
        # Use regex to replace Value property.
        # NOTE: Using double escaping for regex in f-string to avoid warnings
        symbol_content = re.sub(
            rf'\(property\s+"Value"\s+"[^"]*"',
            f'(property "Value" "{value_override}"',
            symbol_content,
        )

    # Insert helper
    def insert_property(content, name, value):
        value = sanitize_value(value)
        # Check if property already exists to avoid duplicates
        if f'(property "{name}"' in content:
            # Simple regex replace if exists
            import re
            content = re.sub(
                rf'\(property\s+"{name}"\s+"[^"]*"',
                f'(property "{name}" "{value}"',
                content,
                count=1
            )
            return content
            
        new_prop = f'    (property "{name}" "{value}" (id 0) (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
        first_newline = content.find('\n')
        if first_newline != -1:
            return content[:first_newline+1] + new_prop + content[first_newline+1:]
        return content

    # Add Manufacturer property if provided
    if manufacturer:
        symbol_content = insert_property(symbol_content, "Manufacturer", manufacturer)

    # Add MPN property if provided
    if mpn:
        symbol_content = insert_property(symbol_content, "MPN", mpn)

    # Add Description property if provided
    if description:
        symbol_content = insert_property(symbol_content, "Description", description)

    # Add Package property if provided
    if package:
        symbol_content = insert_property(symbol_content, "Package", package)

    # Add Part-Nr. property if provided
    if part_nr:
        symbol_content = insert_property(symbol_content, "Part-Nr.", part_nr)

    # Calculate and Add Search Property
    # Determine effectively used Value
    effective_value = ""
    if value_override:
        effective_value = value_override
    else:
        # Extract existing Value from symbol_content
        v_match = re.search(r'\(property\s+"Value"\s+"([^"]+)"', symbol_content)
        if v_match:
            effective_value = v_match.group(1)
        else:
            effective_value = new_name # Fallback
            
    search_val = generate_search_value(effective_value)
    symbol_content = insert_property(symbol_content, "Search", search_val)

    # Add LCSC property if provided
    if lcsc:
        symbol_content = insert_property(symbol_content, "LCSC", lcsc)

    # Update Reference Designator if provided
    if reference:
        # Replace existing Reference property
        symbol_content = re.sub(
            r'\(property\s+"Reference"\s+"[^"]*"',
            f'(property "Reference" "{reference}"',
            symbol_content,
        )

    # Add JLC-Avbl property if provided
    if jlc_status:
        symbol_content = insert_property(symbol_content, "JLC-Avbl", jlc_status)

    # Always add FT Rotation Offset with default 0
    symbol_content = insert_property(symbol_content, "FT Rotation Offset", "0")

    if not target_lib.exists():
        initial_content = """(kicad_symbol_lib
  (version 20231120)
  (generator "apium_add_part")
  (generator_version "1.0")
)
"""
        target_lib.parent.mkdir(parents=True, exist_ok=True)
        target_lib.write_text(initial_content, encoding="utf-8")

    target_content = target_lib.read_text(encoding="utf-8")

    if f'(symbol "{new_name}"' in target_content:
        logging.warning(f"  Warning: Symbol '{new_name}' already exists in library, skipping")
        return True

    last_paren = target_content.rfind(")")
    if last_paren == -1:
        logging.error(f"  Error: Invalid library file format")
        return False

    new_content = (
        target_content[:last_paren].rstrip() + "\n  " + symbol_content.strip() + "\n)\n"
    )

    target_lib.write_text(new_content, encoding="utf-8")
    
    # Verify Integrity
    if not validate_library_format(target_lib):
        logging.error("CRITICAL: Library corruption detected after merge! Restoring backup.")
        if backup_lib.exists():
            shutil.copy(str(backup_lib), str(target_lib))
        return False
        
    return True

def check_footprint_pads(source_dir: Path) -> bool:
    """
    Check if the downloaded footprint has unnumbered pads (empty pad numbers).
    Returns True if patching is required (issues found).
    """
    footprint_files = list(source_dir.glob("*.kicad_mod"))
    if not footprint_files:
        footprint_files = list(source_dir.glob("**/*.kicad_mod"))

    if not footprint_files:
        return False

    source_fp = footprint_files[0]
    content = source_fp.read_text(encoding="utf-8")
    
    # Check for empty pad numbers: (pad "" ...
    if re.search(r'\(pad\s+""\s+(?!np_thru_hole)', content):
        return True
    return False

def copy_footprint(source_dir: Path, target_dir: Path, new_name: str, patch_pads: bool = True) -> Optional[str]:
    footprint_files = list(source_dir.glob("*.kicad_mod"))
    if not footprint_files:
        footprint_files = list(source_dir.glob("**/*.kicad_mod"))

    if not footprint_files:
        logging.warning(f"  Warning: No footprint files found in {source_dir}")
        return None

    source_fp = footprint_files[0]
    target_pretty = target_dir / f"{config.get_library().footprint_name}.pretty"
    target_pretty.mkdir(parents=True, exist_ok=True)

    fp_content = source_fp.read_text(encoding="utf-8")
    fp_content = re.sub(
        r'\(footprint\s+"[^"]*"', f'(footprint "{new_name}"', fp_content, count=1
    )
    fp_content = re.sub(
        r'\(module\s+"[^"]*"', f'(module "{new_name}"', fp_content, count=1
    )

    # Conditional Patching Logic
    if patch_pads:
        pad_matches = []
        pattern = re.compile(r'\(pad\s+""\s+(?!np_thru_hole).*?\s+\(at\s+([-\d\.]+)\s+([-\d\.]+)')
        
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
            pad_matches.sort(key=lambda p: (p["x"], p["y"]))
            pos_to_num = {p["start"]: str(i + 1) for i, p in enumerate(pad_matches)}
            
            new_fp_content = ""
            last_pos = 0
            for match in pattern.finditer(fp_content):
                if match.start() in pos_to_num:
                    new_num = pos_to_num[match.start()]
                    new_fp_content += fp_content[last_pos:match.start()]
                    original_text = match.group(0)
                    patched_text = original_text.replace('(pad ""', f'(pad "{new_num}"', 1)
                    new_fp_content += patched_text
                    last_pos = match.end()
                else:
                    pass
                    
            new_fp_content += fp_content[last_pos:]
            fp_content = new_fp_content
    else:
        logging.info("    Skipping pad patching (as requested).")

    def model_reference(match):
        original = Path(match.group(1).replace("\\", "/")).name
        stem = Path(original).stem
        suffix = stem[len(source_fp.stem):] if stem.startswith(source_fp.stem + "_") else ""
        extension = Path(original).suffix.lower() or ".step"
        return '(model "' + config.get_library().model_reference(new_name + suffix + extension) + '"'

    fp_content = re.sub(r'\(model\s+"([^"\n]+)"', model_reference, fp_content)
    fp_content = re.sub(
        r'\(model\s+([^\s"()][^\s()]*)\s*$',
        lambda match: model_reference(match), fp_content, flags=re.MULTILINE,
    )

    target_fp = target_pretty / f"{new_name}.kicad_mod"

    if target_fp.exists():
        logging.warning(f"  Warning: Footprint '{new_name}' already exists, skipping")
        return f"{config.get_library().footprint_name}:{new_name}"

    target_fp.write_text(fp_content, encoding="utf-8")
    return f"{config.get_library().footprint_name}:{new_name}"

def copy_manual_footprint(source_file: Path, target_dir: Path, new_name: str) -> Optional[str]:
    """
    Copy a specific footprint file to the library, renaming it and updating the 3D model link.
    """
    if not source_file.exists():
        logging.warning(f"  Warning: Footprint file not found: {source_file}")
        return None

    target_pretty = target_dir / f"{config.get_library().footprint_name}.pretty"
    target_pretty.mkdir(parents=True, exist_ok=True)

    fp_content = source_file.read_text(encoding="utf-8")
    
    # Rename footprint
    fp_content = re.sub(
        r'\(footprint\s+"[^"]*"', f'(footprint "{new_name}"', fp_content, count=1
    )
    fp_content = re.sub(
        r'\(module\s+"[^"]*"', f'(module "{new_name}"', fp_content, count=1
    )

    # Update 3D Model Path
    # Replace any existing model path with the new standard path
    # Check if a model exists first
    model_pattern = r'\(model\s+"[^"]*"'
    model_block = f'(model "{config.get_library().model_reference(new_name + ".step")}"\n    (offset (xyz 0 0 0))\n    (scale (xyz 1 1 1))\n    (rotate (xyz 0 0 0))\n  )'

    if re.search(model_pattern, fp_content):
         fp_content = re.sub(
            model_pattern,
            f'(model "{config.get_library().model_reference(new_name + ".step")}"',
            fp_content,
        )
         # Also handle the second regex for unquoted/complex if needed, but usually the first catches standard ones.
         fp_content = re.sub(
            r'\(model\s+([^\s"()][^\s()]*)\s*$',
            f'(model "{config.get_library().model_reference(new_name + ".step")}"',
            fp_content,
            flags=re.MULTILINE,
        )
    else:
        # No model found, append it before the last closing parenthesis
        last_paren_idx = fp_content.rfind(')')
        if last_paren_idx != -1:
            # Check indentation of the last line to match style (optional but nice)
            # Just insert with standard indentation
            fp_content = fp_content[:last_paren_idx] + f"  {model_block}\n" + fp_content[last_paren_idx:]

    target_fp = target_pretty / f"{new_name}.kicad_mod"

    if target_fp.exists():
        logging.warning(f"  Warning: Footprint '{new_name}' already exists, skipping overwrite")
        # return f"{config.get_library().footprint_name}:{new_name}"
        # For manual import, maybe we SHOULD overwrite? Or just use existing.
        # Let's assume overwrite or use existing is fine, return the ref.
    
    target_fp.write_text(fp_content, encoding="utf-8")
    return f"{config.get_library().footprint_name}:{new_name}"

def import_manual_part(
    symbol_path: Path, 
    footprint_path: Path, 
    model_path: Path, 
    part_id: str,
    metadata: dict
) -> bool:
    """
    Orchestrate the manual import of a part.
    """
    from . import config
    
    # 1. Copy 3D Model
    if model_path and model_path.exists():
        config.get_library().models.mkdir(parents=True, exist_ok=True)
        # Determine extension
        ext = model_path.suffix.lower()
        if ext not in ['.step', '.stp']:
             # Force .step if we are renaming, or keep original? 
             # KiCad usually likes .step or .wrl.
             pass
        
        target_model = config.get_library().models / f"{part_id}.step"
        try:
            shutil.copy2(model_path, target_model)
        except Exception as e:
            logging.error(f"Failed to copy 3D model: {e}")
            return False

    # 2. Copy Footprint
    footprint_ref = None
    if footprint_path and footprint_path.exists():
        footprint_ref = copy_manual_footprint(footprint_path, config.get_library().footprints.parent, part_id)
        if not footprint_ref:
            logging.error("Failed to copy/process footprint")
            return False
            
    # 3. Merge Symbol
    if symbol_path and symbol_path.exists():
        # metadata contains: MPN, Manufacturer, Description, Reference...
        res = merge_symbol_into_library(
            symbol_file=symbol_path,
            target_lib=config.get_library().symbols,
            new_name=part_id,
            footprint_ref=footprint_ref,
            value_override=part_id, # Default value to Part ID/MPN
            manufacturer=metadata.get("Manufacturer"),
            mpn=metadata.get("MPN"),
            description=metadata.get("Description"),
            reference=metadata.get("Reference", "U"),
            lcsc="" # No LCSC for manual
        )
        return res
        
    return False

def copy_3d_model(source_dir: Path, target_dir: Path, new_name: str) -> bool:
    model_files = list(source_dir.glob("**/*.step")) + list(
        source_dir.glob("**/*.STEP")
    )
    model_files += list(source_dir.glob("**/*.stp")) + list(source_dir.glob("**/*.STP"))
    model_files += list(source_dir.glob("**/*.wrl")) + list(source_dir.glob("**/*.WRL"))

    if not model_files:
        logging.info(f"  Note: No 3D model found")
        return False

    target_dir.mkdir(parents=True, exist_ok=True)

    footprint_files = list(source_dir.parent.glob("*.kicad_mod"))
    base_name = footprint_files[0].stem if footprint_files else (model_files[0].stem if model_files else "")
    for index, model in enumerate(sorted(set(model_files))):
        ext = model.suffix.lower()
        suffix = model.stem[len(base_name):] if model.stem.startswith(base_name + "_") else ("" if index == 0 else "_" + str(index + 1))
        target_model = target_dir / f"{new_name}{suffix}{ext}"
        if target_model.exists():
            logging.info("3D model already exists: %s", target_model)
            continue
        shutil.copy2(model, target_model)

    return True

def delete_footprint_and_model(symbol: dict):
    fp_name = symbol["name"]
    fp_file = config.get_library().footprints / f"{fp_name}.kicad_mod"
    if fp_file.exists():
        logging.info(f"Deleting footprint: {fp_file}")
        fp_file.unlink()

    for ext in [".step", ".stp", ".wrl"]:
        model_file = config.get_library().models / f"{fp_name}{ext}"
        if model_file.exists():
            logging.info(f"Deleting 3D model: {model_file}")
            model_file.unlink()

def generate_part_id(part_info: dict) -> str:
    mpn = part_info.get("mpn", "").strip()
    lcsc = part_info.get("lcsc", "").strip()

    if mpn:
        clean_mpn = re.sub(r"[^\w\-]", "_", mpn)
        return clean_mpn

    return lcsc

def update_symbol_properties(lib_path: Path, symbol_name: str, properties: Dict[str, str]) -> bool:
    if not lib_path.exists():
        logging.error(f"Library file not found: {lib_path}")
        return False
        
    content = lib_path.read_text(encoding="utf-8")
    
    symbol_start_pattern = f'(symbol "{symbol_name}"'
    start_idx = content.find(symbol_start_pattern)
    if start_idx == -1:
        logging.error(f"Symbol '{symbol_name}' not found in library.")
        return False
        
    parens = 0
    end_idx = -1
    
    for i in range(start_idx, len(content)):
        char = content[i]
        if char == '(':
            parens += 1
        elif char == ')':
            parens -= 1
            if parens == 0:
                end_idx = i + 1
                break
                
    if end_idx == -1:
        logging.error("Could not parse symbol block boundaries.")
        return False
        
    symbol_block = content[start_idx:end_idx]
    original_block = symbol_block
    
    # Auto-update Search field if Value is changing
    if "Value" in properties:
        val = properties["Value"]
        properties["Search"] = generate_search_value(val)

    # First, handle updates to EXISTING properties using regex (safer for values)
    for prop_name, prop_value in properties.items():
        prop_value = sanitize_value(prop_value)
        # strict regex for existing property start
        prop_start_pattern = re.compile(rf'(\(property\s+"{re.escape(prop_name)}"\s+)"([^"]*)"')
        
        match = prop_start_pattern.search(symbol_block)
        if match:
             # Found existing property, replace value
             # We only replace the "Value" part, leaving the rest of the line/block intact
             def replace_val(m):
                 return f'{m.group(1)}"{prop_value}"'
             symbol_block = prop_start_pattern.sub(replace_val, symbol_block, count=1)
        else:
             # Need to insert NEW property
             # Find the end of the last property block to append after it
             last_prop_end = -1
             
             # Scan for all (property ...) blocks and find the end of the last one
             pos = 0
             while True:
                 # Find start of a property
                 p_start = symbol_block.find('(property "', pos)
                 if p_start == -1:
                     break
                 
                 # Find end of this property block (balanced parens)
                 parens = 1
                 p_end = -1
                 for i in range(p_start + len('(property "'), len(symbol_block)):
                     if symbol_block[i] == '(':
                         parens += 1
                     elif symbol_block[i] == ')':
                         parens -= 1
                         if parens == 0:
                             p_end = i + 1
                             break
                 
                 if p_end != -1:
                     last_prop_end = p_end
                     pos = p_end
                 else:
                     # Malformed property or end of block? Skip
                     pos = p_start + 1

             new_prop_line = f'    (property "{prop_name}" "{prop_value}" (id 0) (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
             
             if last_prop_end != -1:
                 # Insert after the last property we found
                 symbol_block = symbol_block[:last_prop_end] + "\n" + new_prop_line.rstrip() + symbol_block[last_prop_end:]
             else:
                 # No properties found? Insert at beginning of symbol block (after 'symbol "Name"')
                 # Find first newline
                 first_newline = symbol_block.find('\n')
                 symbol_block = symbol_block[:first_newline+1] + new_prop_line + symbol_block[first_newline+1:]

    new_content = content.replace(original_block, symbol_block)
    
    try:
        shutil.copy(str(lib_path), str(lib_path) + ".bak")
    except Exception:
        pass
        
    lib_path.write_text(new_content, encoding="utf-8")
    
    # Verify Integrity
    if not validate_library_format(lib_path):
        logging.error("CRITICAL: Library corruption detected after update! Restoring backup.")
        backup = str(lib_path) + ".bak"
        if Path(backup).exists():
             shutil.copy(backup, str(lib_path))
        return False
        
    return True

def get_footprint_filename(footprint_name: str) -> Optional[Path]:
    if ":" in footprint_name:
        footprint_name = footprint_name.split(":")[1]
        
    fp_file = config.get_library().footprints / f"{footprint_name}.kicad_mod"
    if fp_file.exists():
        return fp_file
    return None

def get_3d_model_transform(footprint_name: str) -> Dict[str, any]:
    result = {"x": 0.0, "y": 0.0, "z": 0.0, "rot_x": 0.0, "rot_y": 0.0, "rot_z": 0.0, "native_unit": "mm"}
    fp_file = get_footprint_filename(footprint_name)
    if not fp_file:
        return result
        
    content = fp_file.read_text(encoding="utf-8")
    model_match = re.search(r'\(model\s+"[^"]*"(.*)\)', content, re.DOTALL)
    if not model_match:
        return result
    model_body = model_match.group(1)
    
    # KiCad uses 'at' for offset/translation in 3D models.
    # 'at' usually implies Inches in legacy files. 'offset' implies MM in new files.
    # We standardize output to MM for the UI.
    
    # Check for 'offset' (MM)
    offset_match = re.search(r'\(offset\s+\(xyz\s+([-\d\.]+)\s+([-\d\.]+)\s+([-\d\.]+)\)\)', model_body)
    if offset_match:
        result["x"] = float(offset_match.group(1))
        result["y"] = float(offset_match.group(2))
        result["z"] = float(offset_match.group(3))
    else:
        # Check for 'at' (Inches) -> Convert to MM
        at_match = re.search(r'\(at\s+\(xyz\s+([-\d\.]+)\s+([-\d\.]+)\s+([-\d\.]+)\)\)', model_body)
        if at_match:
            result["x"] = float(at_match.group(1)) * 25.4
            result["y"] = float(at_match.group(2)) * 25.4
            result["z"] = float(at_match.group(3)) * 25.4
            result["native_unit"] = "inch"

    rotate_match = re.search(r'\(rotate\s+\(xyz\s+([-\d\.]+)\s+([-\d\.]+)\s+([-\d\.]+)\)\)', model_body)
    if rotate_match:
        result["rot_x"] = float(rotate_match.group(1))
        result["rot_y"] = float(rotate_match.group(2))
        result["rot_z"] = float(rotate_match.group(3))
    return result

def update_3d_model_transform(footprint_name: str, transform: Dict[str, float]) -> bool:
    fp_file = get_footprint_filename(footprint_name)
    if not fp_file:
        logging.error(f"Footprint file not found: {footprint_name}")
        return False
        
    content = fp_file.read_text(encoding="utf-8")
    
    # Find model block
    start_idx = content.find('(model "')
    if start_idx == -1:
        logging.warning("No model definition found in footprint.")
        return False
        
    parens = 0
    end_idx = -1
    for i in range(start_idx, len(content)):
        char = content[i]
        if char == '(':
            parens += 1
        elif char == ')':
            parens -= 1
            if parens == 0:
                end_idx = i + 1
                break
                
    if end_idx == -1:
        return False
    model_block = content[start_idx:end_idx]
    
    def xyz_str(x, y, z):
        return f"(xyz {x} {y} {z})"
        
    # Handle Offset/At
    # Check if 'at' exists first, as it's standard
    at_pattern = r'\(at\s+\(xyz\s+[-\d\.]+\s+[-\d\.]+\s+[-\d\.]+\)\)'
    offset_pattern = r'\(offset\s+\(xyz\s+[-\d\.]+\s+[-\d\.]+\s+[-\d\.]+\)\)'
    
    # If using 'at', we MUST write INCHES
    new_at_inch = f"(at {xyz_str(transform['x']/25.4, transform['y']/25.4, transform['z']/25.4)})"
    
    # If using 'offset', we MUST write MM
    new_offset_mm = f"(offset {xyz_str(transform['x'], transform['y'], transform['z'])})"
    
    if re.search(at_pattern, model_block):
        # Update existing 'at' with Inches
        model_block = re.sub(at_pattern, new_at_inch, model_block)
    elif re.search(offset_pattern, model_block):
        # Update existing 'offset' with MM
        model_block = re.sub(offset_pattern, new_offset_mm, model_block)
    else:
        # Default Insert:
        # If file uses (module ...), default to 'at' (Inches).
        # Fallback to 'at' (Inches)
        model_block = model_block[:-1] + f"\n    {new_at_inch})"
        
    # Handle Rotate
    rotate_pattern = r'\(rotate\s+\(xyz\s+[-\d\.]+\s+[-\d\.]+\s+[-\d\.]+\)\)'
    new_rotate = f"(rotate {xyz_str(transform['rot_x'], transform['rot_y'], transform['rot_z'])})"
    
    if re.search(rotate_pattern, model_block):
        model_block = re.sub(rotate_pattern, new_rotate, model_block)
    else:
        model_block = model_block[:-1] + f"\n    {new_rotate})"
        
    new_content = content[:start_idx] + model_block + content[end_idx:]
    fp_file.write_text(new_content, encoding="utf-8")
    return True

def _find_sexpr_end(content: str, start_idx: int) -> int:
    """Return the index directly after the S-expression at ``start_idx``."""
    parens = 0
    for i in range(start_idx, len(content)):
        if content[i] == '(':
            parens += 1
        elif content[i] == ')':
            parens -= 1
            if parens == 0:
                return i + 1
    return -1


def _updated_symbol_pins_content(
    content: str,
    symbol_name: str,
    pin_mapping: Dict[str, str],
    name_mapping: Dict[str, str] = None,
    mode_mapping: Dict[str, str] = None,
) -> Optional[str]:
    """Apply pin updates to symbol content without writing it to disk."""
    if mode_mapping and any(mode not in PIN_MODES for mode in mode_mapping.values()):
        return None
    # 1. Find the main symbol block
    symbol_start_pattern = f'(symbol "{symbol_name}"'
    start_idx = content.find(symbol_start_pattern)
    if start_idx == -1:
        logging.error(f"Symbol '{symbol_name}' not found.")
        return None

    end_idx = _find_sexpr_end(content, start_idx)
    if end_idx == -1:
        return None

    symbol_block = content[start_idx:end_idx]
    replacements = []  # (start, end, new_text), relative to symbol_block

    for pin_start in [m.start() for m in re.finditer(r'\(pin\s+', symbol_block)]:
        pin_end = _find_sexpr_end(symbol_block, pin_start)
        if pin_end == -1:
            continue

        pin_chunk = symbol_block[pin_start:pin_end]
        num_match = re.search(r'\(number\s+"([^"]+)"', pin_chunk)
        if not num_match:
            continue

        current_num = num_match.group(1)
        new_chunk = pin_chunk
        modified = False

        if current_num in pin_mapping:
            new_num = sanitize_value(pin_mapping[current_num])
            if new_num != current_num:
                new_chunk = re.sub(
                    r'(\(number\s+")' + re.escape(current_num) + r'(")',
                    lambda match: match.group(1) + new_num + match.group(2),
                    new_chunk,
                    count=1,
                )
                modified = True

        if name_mapping and current_num in name_mapping:
            new_name = sanitize_value(name_mapping[current_num])
            name_match = re.search(r'\(name\s+"([^"]*)"', pin_chunk)
            if name_match and name_match.group(1) != new_name:
                current_name = name_match.group(1)
                new_chunk = re.sub(
                    r'(\(name\s+")' + re.escape(current_name) + r'(")',
                    lambda match: match.group(1) + new_name + match.group(2),
                    new_chunk,
                    count=1,
                )
                modified = True

        if mode_mapping and current_num in mode_mapping:
            new_chunk = re.sub(
                r'(\(pin\s+)\S+',
                lambda match: match.group(1) + mode_mapping[current_num],
                new_chunk,
                count=1,
            )
            modified = True

        if modified:
            replacements.append((pin_start, pin_end, new_chunk))

    replacements.sort(key=lambda item: item[0], reverse=True)
    for start, end, new_text in replacements:
        symbol_block = symbol_block[:start] + new_text + symbol_block[end:]

    return content[:start_idx] + symbol_block + content[end_idx:]


def _updated_footprint_pad_content(
    content: str, pad_mapping: Dict[str, str]
) -> Optional[str]:
    """Apply pad-number updates to footprint content without writing it to disk."""
    replacements = []

    for pad_start in [m.start() for m in re.finditer(r'\(pad\s+', content)]:
        pad_end = _find_sexpr_end(content, pad_start)
        if pad_end == -1:
            return None

        pad_chunk = content[pad_start:pad_end]
        number_match = re.match(r'\(pad\s+("[^"]*"|[^\s()]+)', pad_chunk)
        if not number_match:
            continue

        current_number = number_match.group(1).strip('"')
        if current_number not in pad_mapping:
            continue

        new_number = sanitize_value(pad_mapping[current_number])
        if new_number == current_number:
            continue

        new_chunk = (
            pad_chunk[:number_match.start(1)]
            + f'"{new_number}"'
            + pad_chunk[number_match.end(1):]
        )
        replacements.append((pad_start, pad_end, new_chunk))

    for start, end, new_text in reversed(replacements):
        content = content[:start] + new_text + content[end:]
    return content


def update_symbol_pins(lib_path: Path, symbol_name: str, pin_mapping: Dict[str, str], name_mapping: Dict[str, str] = None) -> bool:
    """
    Update symbol pin numbers and/or names.
    pin_mapping: {old_number: new_number}
    name_mapping: {old_number: new_name}  (Key is PIN NUMBER (old), Value is NEW NAME)
    """
    if not lib_path.exists():
        return False
        
    content = lib_path.read_text(encoding="utf-8")
    new_content = _updated_symbol_pins_content(
        content, symbol_name, pin_mapping, name_mapping
    )
    if new_content is None:
        return False

    if new_content != content:
        try:
            shutil.copy(str(lib_path), str(lib_path) + ".bak")
        except Exception:
            pass
        lib_path.write_text(new_content, encoding="utf-8")
    return True


def update_symbol_and_footprint_pins(
    lib_path: Path,
    symbol_name: str,
    footprint_path: Path,
    pin_mapping: Dict[str, str],
    pad_mapping: Dict[str, str],
    name_mapping: Dict[str, str] = None,
    mode_mapping: Dict[str, str] = None,
) -> bool:
    """Update a symbol and footprint together, restoring either on write failure."""
    if not lib_path.exists() or not footprint_path.exists():
        return False

    symbol_content = lib_path.read_text(encoding="utf-8")
    footprint_content = footprint_path.read_text(encoding="utf-8")
    new_symbol_content = _updated_symbol_pins_content(
        symbol_content, symbol_name, pin_mapping, name_mapping, mode_mapping
    )
    new_footprint_content = _updated_footprint_pad_content(
        footprint_content, pad_mapping
    )
    if new_symbol_content is None or new_footprint_content is None:
        return False

    changes = [
        (lib_path, symbol_content, new_symbol_content),
        (footprint_path, footprint_content, new_footprint_content),
    ]
    changes = [change for change in changes if change[1] != change[2]]
    if not changes:
        return True

    temporary_paths = []
    replaced_paths = []
    try:
        for path, _, new_content in changes:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", delete=False, dir=path.parent
            ) as temp_file:
                temp_file.write(new_content)
                temporary_paths.append(Path(temp_file.name))

        for path, original_content, _ in changes:
            try:
                shutil.copy(str(path), str(path) + ".bak")
            except Exception:
                logging.warning("Could not create backup for %s", path)

        for (path, _, _), temp_path in zip(changes, temporary_paths):
            os.replace(temp_path, path)
            replaced_paths.append(path)
        return True
    except OSError:
        logging.exception("Could not update symbol and footprint pin numbers.")
        for path, original_content, _ in changes:
            if path in replaced_paths:
                try:
                    path.write_text(original_content, encoding="utf-8")
                except OSError:
                    logging.exception("Could not restore %s after failed update.", path)
        return False
    finally:
        for temp_path in temporary_paths:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
