
from pathlib import Path

# Base paths
# Assuming this file is in scripts/apium_lib/config.py
# REPO_ROOT is scripts/../.. -> apium-kicad-library
REPO_ROOT = Path(__file__).parent.parent.parent

# Submodule path
JLC2KICAD_PATH = REPO_ROOT / "JLC2KiCad" / "JLC2KiCadLib"

# Library paths
SYMBOLS_DIR = REPO_ROOT / "symbols"
FOOTPRINTS_DIR = REPO_ROOT / "footprints"
MODELS_DIR = REPO_ROOT / "3dmodels"
TEMP_DIR = REPO_ROOT / "~tmp"

# File paths
SYMBOLS_PATH = SYMBOLS_DIR / "Apium.kicad_sym"
FOOTPRINTS_PATH = FOOTPRINTS_DIR / "Apium.pretty"
MODELS_PATH = MODELS_DIR

# Library names
SYMBOL_LIB_NAME = "Apium"
FOOTPRINT_LIB_NAME = "Apium"
