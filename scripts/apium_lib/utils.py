
import re
from typing import Optional

def extract_lcsc_number(input_str: str) -> Optional[str]:
    """Extract LCSC part number from input string (URL or direct number)."""
    match = re.search(r"C(\d+)", input_str, re.IGNORECASE)
    if match:
        return f"C{match.group(1)}"
    return None
