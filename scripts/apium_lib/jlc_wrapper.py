
import sys
import logging
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from .config import JLC2KICAD_PATH

# Ensure JLC2KiCad submodule is in path
if JLC2KICAD_PATH.exists():
    sys.path.insert(0, str(JLC2KICAD_PATH.parent))
else:
    logging.error(f"Error: JLC2KiCad submodule not found at {JLC2KICAD_PATH}")
    logging.error("Please run: git submodule update --init --recursive")
    # We don't exit here to allow importing this module even if submodule is missing, 
    # but functionality will be broken.

try:
    from JLC2KiCadLib import helper as jlc_helper
    from JLC2KiCadLib.JLC2KiCadLib import add_component
except ImportError as e:
    logging.error(f"Error importing JLC2KiCadLib: {e}")

def run_jlc2kicad(lcsc_number: str, output_dir: Path) -> bool:
    """
    Run JLC2KiCad to download component files using the submodule directly.
    
    Args:
        lcsc_number: The LCSC part number.
        output_dir: Directory to save downloaded files.
        
    Returns:
        True if successful, False otherwise.
    """
    # Create args namespace to pass to add_component
    args = SimpleNamespace(
        output_dir=str(output_dir),
        footprint_creation=True,
        symbol_creation=True,
        symbol_lib="temp_symbol",
        symbol_lib_dir="symbol",
        footprint_lib="temp_footprint",
        model_dir="packages3d",
        model_base_variable="",
        skip_existing=False,
        models="STEP",
    )

    try:
        add_component(lcsc_number, args)
        return True
    except Exception as e:
        logging.error(f"  Error running JLC2KiCad: {e}")
        return False

def extract_value_from_symbol(symbol_file: Path) -> Optional[str]:
    """
    Extract component value from JLC2KiCad generated symbol.

    JLC2KiCad adds properties like "Resistance", "Capacitance", "Inductance", "Frequency"
    with the actual component value. This function reads those properties.
    """
    if not symbol_file.exists():
        return None

    content = symbol_file.read_text(encoding="utf-8")

    # Look for value properties that JLC2KiCad generates
    value_properties = ["Resistance", "Capacitance", "Inductance", "Frequency"]

    for prop_name in value_properties:
        # Pattern: (property "Resistance" "220Ω" ...)
        match = re.search(rf'\(property\s+"{prop_name}"\s+"([^"]+)"', content)
        if match:
            return match.group(1)

    return None

def configure_jlc_logging(verbose: bool):
    """Configure logging for the JLC2KiCad library."""
    log_level = logging.INFO if verbose else logging.CRITICAL
    jlc_helper.set_logging(log_level, False)
