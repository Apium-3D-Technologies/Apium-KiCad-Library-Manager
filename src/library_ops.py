
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import List, Dict, Optional

from . import config
from .symbol_parser import PIN_MODES
from .library_transactions import transactional, LibraryError
from .footprint_summary import footprint_summary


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
    from .search import library_records
    return library_records(lib_path)


def remove_symbol_from_library(lib_path: Path, symbol_name: str) -> bool:
    from .sexpr import parse, replace_spans
    if not lib_path.exists():
        return False
    text = lib_path.read_text(encoding="utf-8")
    root = parse(text)
    node = next((n for n in root.children if n.kind == "symbol" and n.value() == symbol_name), None)
    if node is None:
        return False
    lib_path.write_text(replace_spans(text, [(node.start,node.end,"")]), encoding="utf-8", newline="\n")
    return True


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

    from .sexpr import parse, properties as symbol_properties, set_properties
    from .search import keywords
    original_props = {key: prop.value(2) for key, prop in symbol_properties(parse(original_symbol_block)).items()}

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
    if original_props.get('Search') and original_props['Search'] != generate_search_value(original_props.get('Value', '')):
        search_val = original_props['Search']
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
        return False

    last_paren = target_content.rfind(")")
    if last_paren == -1:
        logging.error(f"  Error: Invalid library file format")
        return False

    final_props = {key: prop.value(2) for key, prop in symbol_properties(parse(symbol_content)).items()}
    wrapper = set_properties('(kicad_symbol_lib ' + symbol_content + ')', new_name,
                             {'ki_keywords': keywords(final_props, original_props)})
    imported = next(n for n in parse(wrapper).children if n.kind == 'symbol')
    symbol_content = wrapper[imported.start:imported.end]
    new_content = (
        target_content[:last_paren].rstrip() + "\n  " + symbol_content.strip() + "\n)\n"
    )

    # Validate in memory before replacing the staged file.
    if parse(new_content).kind != "kicad_symbol_lib":
        return False
    target_lib.write_text(new_content, encoding="utf-8")
    return True


def import_collision(part_id):
    library = config.get_library()
    return (any(row["name"].casefold() == part_id.casefold()
                for row in parse_symbols_from_library(library.symbols))
            or (library.footprints / f"{part_id}.kicad_mod").exists())


def check_editor_version(expected):
    """Compare the locked transaction copy with the bytes used by the editor."""
    if expected is None:
        return
    from .library_transactions import file_hash
    library = config.get_library()
    root, symbols_hash, path, footprint_hash = expected
    if symbols_hash != file_hash(library.symbols):
        raise LibraryError("Library changed; reload the part before saving.")
    if path:
        target = library.root / Path(path).relative_to(root)
        actual = file_hash(target) if target.is_file() else None
        if actual != footprint_hash:
            raise LibraryError("Library changed; reload the part before saving.")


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

def _keep_target_models(content, target):
    """Replacing a footprint must not implicitly replace or invent 3D assets."""
    from .sexpr import parse, replace_spans
    old = target.read_text(encoding="utf-8") if target.is_file() else '(footprint "")'
    models = [old[n.start:n.end] for n in parse(old).children if n.kind == "model"]
    tree = parse(content)
    edits = [(n.start, n.end, "") for n in tree.children if n.kind == "model"]
    if models:
        edits.append((tree.end-1, tree.end-1, "\n  " + "\n  ".join(models)))
    return replace_spans(content, edits)


def copy_footprint(source_dir: Path, target_dir: Path, new_name: str, patch_pads: bool = True, *, replace=False) -> Optional[str]:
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

    if target_fp.exists() and not replace:
        logging.warning(f"  Warning: Footprint '{new_name}' already exists, skipping")
        return f"{config.get_library().footprint_name}:{new_name}"

    if replace:
        fp_content = _keep_target_models(fp_content, target_fp)
    target_fp.write_text(fp_content, encoding="utf-8")
    return f"{config.get_library().footprint_name}:{new_name}"

def copy_manual_footprint(source_file: Path, target_dir: Path, new_name: str, *, replace=False) -> Optional[str]:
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

    if replace:
        fp_content = _keep_target_models(fp_content, target_fp)
    elif target_fp.exists():
        return None
    target_fp.write_text(fp_content, encoding="utf-8")
    return f"{config.get_library().footprint_name}:{new_name}"

@transactional("feat: Import library part", lazy_models=True)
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
    
    if import_collision(part_id):
        return False
    if not symbol_path or not symbol_path.is_file() or (footprint_path and not footprint_path.is_file()):
        return False
    if model_path and not model_path.is_file():
        return False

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
        from .library_transactions import stage_model
        stage_model(target_model)
        if target_model.exists():
            return False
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
        from .library_transactions import stage_model
        stage_model(target_model)
        if target_model.exists():
            logging.info("3D model already exists: %s", target_model)
            continue
        shutil.copy2(model, target_model)

    return True

def delete_footprint_and_model(symbol: dict):
    library = config.get_library()
    reference = symbol.get("properties", {}).get("Footprint", "")
    if not reference.startswith(library.footprint_name + ":"):
        return
    remaining = parse_symbols_from_library(library.symbols)
    if any(part["properties"].get("Footprint") == reference for part in remaining):
        return
    path = get_footprint_filename(reference)
    if path is None or not path.exists():
        return
    from .logo_catalog import managed_footprints
    if path.name in managed_footprints(library):
        return
    if not path.resolve().is_relative_to(library.footprints.resolve()):
        raise ValueError("Invalid footprint path")
    models = footprint_summary(path).models
    path.unlink()
    used = set()
    for footprint in library.footprints.glob("*.kicad_mod"):
        used.update(footprint_summary(footprint).models)
    prefix = "${" + library.model_variable + "}/"
    for model in models:
        if model not in used and model.startswith(prefix):
            target = library.root / model[len(prefix):]
            if target.resolve().is_relative_to(library.models.resolve()):
                from .library_transactions import stage_model
                stage_model(target)
                target.unlink(missing_ok=True)


def generate_part_id(part_info: dict) -> str:
    mpn = part_info.get("mpn", "").strip()
    lcsc = part_info.get("lcsc", "").strip()

    if mpn:
        clean_mpn = re.sub(r"[^\w\-]", "_", mpn)
        return clean_mpn

    return lcsc

@transactional("fix: Update part properties", include_models=False)
def update_symbol_properties(lib_path: Path, symbol_name: str, properties: Dict[str, str]) -> bool:
    from .sexpr import set_properties, symbol_records
    from .search import keywords
    if not lib_path.exists():
        return False
    values = dict(properties)
    try:
        text = lib_path.read_text(encoding="utf-8")
        previous = next(p['properties'] for p in symbol_records(text) if p['name'] == symbol_name)
        if ("Value" in values and "Search" not in values and
                ("Search" not in previous or previous["Search"] == generate_search_value(previous.get("Value", "")))):
            values['Search'] = generate_search_value(values['Value'])
        values['ki_keywords'] = keywords({**previous, **values}, previous)
        updated = set_properties(text, symbol_name, values)
    except (ValueError, StopIteration):
        return False
    lib_path.write_text(updated, encoding="utf-8", newline="\n")
    return True


@transactional("fix: Update library part", include_models=False)
def save_part(symbol_name, properties, transform=None, expected_editor=None):
    check_editor_version(expected_editor)
    path = config.get_library().symbols
    if not properties or transform:
        previous = next((row["properties"] for row in parse_symbols_from_library(path)
                         if row["name"] == symbol_name), None)
        if previous is None:
            return False
        # A transform belongs to the original footprint, never to a new reference.
        if transform and properties.get("Footprint") == previous.get("Footprint"):
            if not previous.get("Footprint") or not update_3d_model_transform(previous["Footprint"], transform):
                return False
    return not properties or update_symbol_properties(path, symbol_name, properties)


@transactional("chore: Remove library part", lazy_models=True)
def remove_part(symbol):
    library = config.get_library()
    current = next((row for row in parse_symbols_from_library(library.symbols)
                    if row["name"] == symbol["name"]), None)
    if current is None:
        return False
    # A name may have been reused since the confirmation dialog was opened.
    if (("body" in symbol and current["body"] != symbol["body"]) or
            any(current["properties"].get(k) != v for k, v in symbol.get("properties", {}).items())):
        raise LibraryError("Library changed; reload the part before saving.")
    if not remove_symbol_from_library(library.symbols, current["name"]):
        return False
    delete_footprint_and_model(current)
    return True


def local_footprint_path(library, reference):
    prefix, sep, name = reference.partition(":")
    if sep and prefix != library.footprint_name:
        return None
    name = name if sep else prefix
    if not name or any(c in name for c in "/\\:"):
        return None
    path = library.footprints / f"{name}.kicad_mod"
    if path.is_symlink() or not path.resolve().is_relative_to(library.footprints.resolve()):
        return None
    return path


def get_footprint_filename(footprint_name: str) -> Optional[Path]:
    path = local_footprint_path(config.get_library(), footprint_name)
    return path if path and path.is_file() else None


def _model_node(text):
    from .sexpr import parse
    return next((n for n in parse(text).children if n.kind == "model"), None)


def _xyz(node):
    xyz = next(child for child in node.children if child.kind == "xyz")
    return tuple(float(xyz.value(i)) for i in (1, 2, 3))


def get_3d_model_transform(footprint_name):
    result = dict(x=0., y=0., z=0., rot_x=0., rot_y=0., rot_z=0.,
                  native_unit="mm", available=False)
    path = get_footprint_filename(footprint_name)
    if not path:
        return result
    model = _model_node(path.read_text(encoding="utf-8"))
    if model is None:
        return result
    for node in model.children:
        if node.kind in ("at", "offset"):
            factor = 25.4 if node.kind == "at" else 1.
            result["native_unit"] = "inch" if node.kind == "at" else "mm"
            result["x"], result["y"], result["z"] = (v * factor for v in _xyz(node))
        elif node.kind == "rotate":
            result["rot_x"], result["rot_y"], result["rot_z"] = _xyz(node)
    result["available"] = True
    return result


def update_3d_model_transform(footprint_name, transform):
    """Patch only edited axes of the first model, including multiline legacy files."""
    from .sexpr import replace_spans
    path = get_footprint_filename(footprint_name)
    if not path:
        return False
    text = path.read_bytes().decode("utf-8")
    model = _model_node(text)
    if model is None:
        return False
    changes = []
    for field, names in (("offset", ("x", "y", "z")), ("rotate", ("rot_x", "rot_y", "rot_z"))):
        if not any(k in transform for k in names):
            continue
        nodes = [n for n in model.children if n.kind == field or (field == "offset" and n.kind == "at")]
        if not nodes:
            coords = " ".join(str(transform.get(k, 0)) for k in names)
            changes.append((model.end - 1, model.end - 1, f" ({field} (xyz {coords}))"))
            continue
        if len(nodes) > 1:
            return False
        node = nodes[0]
        xyz = next((c for c in node.children if c.kind == "xyz"), None)
        if xyz is None or len(xyz.atoms) != 4:
            return False
        for key, (_, start, end) in zip(names, xyz.atoms[1:]):
            if key in transform:
                value = transform[key] / 25.4 if node.kind == "at" else transform[key]
                changes.append((start, end, str(value)))
    path.write_bytes(replace_spans(text, changes).encode("utf-8"))
    return True


def _find_sexpr_end(content: str, start_idx: int) -> int:
    depth = 0
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', content[start_idx:]):
        if token.group() == "(":
            depth += 1
        elif token.group() == ")":
            depth -= 1
            if depth == 0:
                return start_idx + token.end()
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


def update_symbol_pin_modes(library, symbol_name, changes, expected_hash):
    """Save one type per pin occurrence under the captured library's transaction lock."""
    from .library_transactions import LibraryTransaction
    from .pin_modes import apply_mode_changes
    with LibraryTransaction(library, "fix: Define symbol pin modes", include_models=False,
                            normalize_ids=False) as transaction:
        path = transaction.staged.symbols
        content = path.read_bytes()
        updated = apply_mode_changes(content, symbol_name, changes, expected_hash)
        if updated != content:
            path.write_bytes(updated)
    return True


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


@transactional("fix: Update pin and pad mapping", include_models=False)
def update_symbol_and_footprint_pins(
    lib_path: Path,
    symbol_name: str,
    footprint_path: Path,
    pin_mapping: Dict[str, str],
    pad_mapping: Dict[str, str],
    name_mapping: Dict[str, str] = None,
    mode_mapping: Dict[str, str] = None,
    expected_editor=None,
) -> bool:
    """Update a symbol and footprint together, restoring either on write failure."""
    check_editor_version(expected_editor)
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
