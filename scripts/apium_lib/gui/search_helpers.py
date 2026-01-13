
from collections import Counter
from typing import List, Dict, Optional

def filter_symbols(symbols: List[dict], query: str) -> List[dict]:
    """
    Filter symbols based on the query string.
    
    Search Order/Priority:
    1. Strict match on LCSC, MPN, Name, or Value.
    2. If query is a 4-digit number: Strict match on Odoo-ID.
    
    Args:
        symbols: List of symbol dictionaries (parsed from library).
        query: The search string.
        
    Returns:
        List of matching symbol dictionaries.
    """
    if not query:
        return symbols

    unique = {}
    is_four_digit = len(query) == 4 and query.isdigit()

    for sym in symbols:
        # 1. Broad check on main identifiers
        mpn = sym.get("mpn", "") or ""
        lcsc = sym.get("lcsc", "") or ""
        name = sym.get("name", "") or ""
        
        # Check standard fields
        found = (
            query in name.lower() 
            or query in mpn.lower() 
            or query in lcsc.lower()
        )
        
        # 2. Check Value
        if not found:
            val = sym.get("properties", {}).get("Value", "")
            if val and query in str(val).lower():
                found = True
        
        # 3. Check Odoo-ID (strictly if 4 digits)
        if not found and is_four_digit:
            odoo = str(sym.get("properties", {}).get("Odoo-ID", ""))
            if query == odoo:
                found = True
                
        if found:
            unique[sym["name"]] = sym
            
    return list(unique.values())


def get_duplicate_status(symbols: List[dict]) -> Dict[str, bool]:
    """
    Identify duplicates within a list of symbols.
    
    A symbol is considered a duplicate if:
    - Its MPN appears more than once in the list.
    - OR Its LCSC number appears more than once in the list (ignoring invalid/empty LCSC).
    
    Args:
        symbols: List of symbol dictionaries.
        
    Returns:
        Dictionary mapping symbol 'name' to a Boolean (True if duplicate).
    """
    all_mpns = []
    all_lcscs = []
    
    # First pass: Collect all identifiers
    for sym in symbols:
        m = sym.get("mpn") or sym.get("name")
        l = sym.get("lcsc", "")
        if not l: 
            l = sym.get("properties", {}).get("LCSC", "?")
        
        all_mpns.append(m)
        
        # Only count valid LCSCs
        if l and l != "?" and str(l).upper() != "NO LCSC":
            all_lcscs.append(l)
            
    mpn_counts = Counter(all_mpns)
    lcsc_counts = Counter(all_lcscs)
    
    # Second pass: Determine status for each symbol
    dup_map = {}
    
    for sym in symbols:
        name = sym["name"]
        mpn = sym.get("mpn") or sym.get("name")
        lcsc = sym.get("lcsc", "")
        if not lcsc:
             lcsc = sym.get("properties", {}).get("LCSC", "?")
        
        is_mpn_dup = mpn_counts[mpn] > 1
        is_lcsc_dup = False
        
        if lcsc and lcsc != "?" and str(lcsc).upper() != "NO LCSC":
            is_lcsc_dup = lcsc_counts[lcsc] > 1
            
        dup_map[name] = is_mpn_dup or is_lcsc_dup
        
    return dup_map
