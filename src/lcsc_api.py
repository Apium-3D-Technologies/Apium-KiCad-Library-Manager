
import json
import logging
import urllib.request
import urllib.error
from typing import Dict, Optional

def fetch_jlcpcb_status(lcsc_number: str) -> str:
    """
    Fetch JLCPCB library status (Basic/Extended).
    Returns "Basic", "Extended", or "Unknown".
    """
    url = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"
    payload = {
        "currentPage": 1,
        "pageSize": 25,
        "keyword": lcsc_number,
        "searchSource": "search"
    }
    
    try:
        data_bytes = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=data_bytes,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Content-Type": "application/json"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode())
            if data.get("code") == 200 and data.get("data") and data["data"].get("componentPageInfo"):
                list_data = data["data"]["componentPageInfo"]["list"]
                if list_data:
                    for item in list_data:
                        if item.get("componentCode") == lcsc_number:
                            lib_type = item.get("componentLibraryType")
                            if lib_type == "base":
                                return "Basic"
                            elif lib_type == "expand":
                                return "Extended"
                            return lib_type.capitalize() if lib_type else "Unknown"
    except Exception as e:
        logging.warning(f"  Warning: Could not fetch JLCPCB status: {e}")
        
    return "Unknown"

def search_lcsc_by_keyword(keyword: str) -> Optional[str]:
    """
    Search for a component by keyword (MPN) on JLCPCB and return the best matching LCSC number.
    Returns None if not found.
    """
    url = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"
    payload = {
        "currentPage": 1,
        "pageSize": 5,
        "keyword": keyword,
        "searchSource": "search"
    }
    
    try:
        data_bytes = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=data_bytes,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Content-Type": "application/json"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode())
            if data.get("code") == 200 and data.get("data") and data["data"].get("componentPageInfo"):
                list_data = data["data"]["componentPageInfo"]["list"]
                if list_data:
                    # Try to find exact match on MPN first
                    for item in list_data:
                        if item.get("componentModelEn", "").strip().upper() == keyword.strip().upper():
                             return item.get("componentCode")
                    
                    # Otherwise return the first result
                    return list_data[0].get("componentCode")
                    
    except Exception as e:
        logging.warning(f"  Warning: Keyword search failed: {e}")
        
    return None

def fetch_part_info(lcsc_number: str, *, include_status=True) -> Dict:
    """
    Fetch part information from LCSC API and JLCPCB API.
    
    Args:
        lcsc_number: The LCSC part number (e.g., C12345).
        
    Returns:
        A dictionary containing part details. Returns minimal dict with lcsc key on failure.
    """
    # Fetch Basic/Extended status from JLCPCB
    lib_type = fetch_jlcpcb_status(lcsc_number) if include_status else "Unknown"
    
    # Try LCSC product API
    lcsc_url = f"https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={lcsc_number}"
    try:
        req = urllib.request.Request(
            lcsc_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            },
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())

            if data.get("code") == 200 and data.get("result"):
                part_data = data["result"]
                return {
                    "lcsc": lcsc_number,
                    "mpn": part_data.get("productModel", ""),
                    "manufacturer": part_data.get("brandNameEn", ""),
                    "description": part_data.get("productIntroEn") or part_data.get("productDescEn", ""),
                    "package": part_data.get("encapStandard", ""),
                    "category": part_data.get("catalogName", ""),
                    "datasheet": part_data.get("pdfUrl", ""),
                    "stock": part_data.get("stockNumber", 0),
                    "price": "",
                    "basic": lib_type, # Use the fetched JLCPCB status
                    "preferred": "No",
                }
    except urllib.error.URLError as e:
        logging.warning(f"  Warning: Could not fetch part info from LCSC API: {e}")
    except json.JSONDecodeError:
        logging.warning(f"  Warning: Could not parse API response")
    except Exception as e:
        logging.warning(f"  Warning: Error fetching part info: {e}")

    return {"lcsc": lcsc_number, "basic": lib_type}
