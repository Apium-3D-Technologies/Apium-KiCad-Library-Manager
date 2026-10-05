"""Inspect EasyEDA pad numbering with the manager's native HTTP client."""
from apium_lib.localization import tr
import logging
import re
from typing import Any, Dict

from .easyeda_importer import EasyEDAClient


def validate_footprint(lcsc_number: str, client=None) -> Dict[str, Any]:
    result = {
        "valid": True, "warning": None, "empty_pads": 0,
        "total_pads": 0, "geometry_available": True,
    }
    try:
        if not re.fullmatch(r"C\d+", lcsc_number):
            raise ValueError(tr('Invalid LCSC number'))
        client = client or EasyEDAClient()
        references = client.json(f"/products/{lcsc_number}/svgs")
        if not isinstance(references, list) or not references:
            raise ValueError(tr('Part exists but has no Symbol/Footprint data.'))
        uuid = references[-1].get("component_uuid")
        if not uuid:
            raise ValueError(tr('No Footprint UUID found.'))
        _, drawing = client.component(uuid)
        for line in drawing["shape"]:
            if not isinstance(line, str) or not line.startswith("PAD~"):
                continue
            fields = line.split("~")
            if len(fields) <= 8:
                raise ValueError(tr('Incomplete pad geometry.'))
            result["total_pads"] += 1
            if not fields[8].strip():
                result["empty_pads"] += 1
        if result["empty_pads"]:
            result["valid"] = False
            result["warning"] = (
                tr('Warning: {p0} of {p1} pads have no name! Auto-patching will be attempted.', p0=result['empty_pads'], p1=result['total_pads'])
            )
        elif not result["total_pads"]:
            result["valid"] = False
            result["warning"] = tr('Footprint has 0 pads (empty footprint?)')
    except Exception as error:
        logging.error("Validation error for %s: %s", lcsc_number, error)
        result.update(valid=False, geometry_available=False, warning=str(error))
    return result
