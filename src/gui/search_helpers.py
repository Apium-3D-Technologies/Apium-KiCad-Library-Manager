"""Compatibility imports for existing callers of the GUI search helpers."""
from ..search import get_duplicate_status, search_symbols as filter_symbols

__all__ = ["filter_symbols", "get_duplicate_status"]
