
import logging
import json
import requests
from typing import Dict, Any, Optional

def validate_footprint(lcsc_number: str) -> Dict[str, Any]:
    """
    Validate the footprint quality for a given LCSC number by checking EasyEDA data.
    
    Returns a dictionary with:
        - valid: bool (True if no critical issues found)
        - warning: str (Description of issues, if any)
        - empty_pads: int (Count of pads with empty names)
        - total_pads: int (Total number of pads)
    """
    result = {
        "valid": True,
        "warning": None,
        "empty_pads": 0,
        "total_pads": 0,
        "geometry_available": True,
    }
    
    try:
        # Step 1: Get Component UUID
        # API: https://easyeda.com/api/products/{lcsc_number}/svgs
        url_uuid = f"https://easyeda.com/api/products/{lcsc_number}/svgs"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
        resp_uuid = requests.get(url_uuid, headers=headers, timeout=5)
        
        if resp_uuid.status_code != 200:
            result["valid"] = False
            result["warning"] = f"Failed to fetch UUID (Status {resp_uuid.status_code})"
            return result
            
        data_uuid = resp_uuid.json()
        if not data_uuid.get("success"):
            result["valid"] = False
            result["geometry_available"] = False
            # Clearer message to indicate missing models
            result["warning"] = "No Symbol/Footprint/3D Model found for this part."
            return result
            
        # The result is a list. Usually the last item is the footprint?
        # JLC2KiCadLib uses: footprint_component_uuid = data["result"][-1]["component_uuid"]
        if not data_uuid.get("result"):
            result["valid"] = False
            result["geometry_available"] = False
            result["warning"] = "Part exists but has no Symbol/Footprint data."
            return result
            
        footprint_uuid = data_uuid["result"][-1].get("component_uuid")
        if not footprint_uuid:
            result["valid"] = False
            result["geometry_available"] = False
            result["warning"] = "No Footprint UUID found."
            return result
            
        # Step 2: Get Footprint Data
        # API: https://easyeda.com/api/components/{uuid}
        url_fp = f"https://easyeda.com/api/components/{footprint_uuid}"
        resp_fp = requests.get(url_fp, headers=headers, timeout=5)
        
        if resp_fp.status_code != 200:
            logging.warning(f"Validation: Failed to fetch footprint data for {footprint_uuid}")
            return result
            
        data_fp = resp_fp.json()
        if not data_fp.get("success"):
            logging.warning(f"Validation: EasyEDA API (footprint) returned success=False")
            return result
            
        # Parse shape data
        # data["result"]["dataStr"]["shape"] is a list of strings
        try:
            shape_data = data_fp["result"]["dataStr"]["shape"]
        except KeyError:
            logging.warning("Validation: Could not parse shape data structure")
            return result
            
        # Step 3: Analyze Pads
        # Format: "PAD~shape~x~y~w~h~layer~net~number~..."
        # We care about index 7 (number) - wait, let's check JLC2KiCadLib handler
        # h_PAD data:
        # 0: shape type
        # ...
        # 6: pad number (index 6 in the split list AFTER removing "PAD")
        # So in the raw string "PAD~...", it is index 7.
        
        total_pads = 0
        empty_pads = 0
        
        for line in shape_data:
            if not isinstance(line, str) or not line.startswith("PAD~"):
                continue
                
            parts = line.split("~")
            # parts[0] is "PAD"
            # parts[1] is shape type
            # ...
            # parts[7] is net (often empty)
            # parts[8] is pad number
            
            if len(parts) > 8:
                pad_num = parts[8]
                total_pads += 1
                if not pad_num or pad_num.strip() == "":
                    empty_pads += 1
                    
        result["total_pads"] = total_pads
        result["empty_pads"] = empty_pads
        
        if empty_pads > 0:
            result["valid"] = False
            result["warning"] = f"Warning: {empty_pads} of {total_pads} pads have no name! Auto-patching will be attempted."
        elif total_pads == 0:
             result["valid"] = False
             result["warning"] = "Footprint has 0 pads (empty footprint?)"
            
    except Exception as e:
        logging.error(f"Validation error for {lcsc_number}: {e}")
        
    return result
