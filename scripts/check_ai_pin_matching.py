"""Explicit, read-only live AI smoke test; never changes a library or commits."""
import argparse
import asyncio
import json

from apium_lib.ai_pin_matching import AIPinMatchingService, request_data, response_schema
from apium_lib.config import LibraryPaths, SettingsStore
from apium_lib.pin_modes import symbol_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", required=True, help="Library folder")
    parser.add_argument("--symbol", required=True, help="Exact symbol name")
    parser.add_argument("--live", action="store_true", help="Send a billable request using the system-keychain API key")
    args = parser.parse_args()
    library = LibraryPaths.discover(args.library)
    snapshot = symbol_snapshot(library.symbols.read_bytes(), args.symbol)
    settings = SettingsStore().load().ai
    if not args.live:
        print(json.dumps({"preview": request_data(snapshot), "response_schema": response_schema()}, ensure_ascii=False, indent=2))
        return
    result = asyncio.run(AIPinMatchingService().match(snapshot, settings))
    print(json.dumps({"symbol": snapshot.name, "confidence_percent": result.confidence,
        "automatic_acceptance": result.can_apply(settings.minimum_confidence),
        "review_reasons": result.review_reasons(settings.minimum_confidence),
        "pins": [{"number": p.number, "unit": p.unit, "body_style": p.body_style,
                  "mode": result.suggestions[p.identity].mode if p.identity in result.suggestions else None}
                 for p in snapshot.pins], "sources": result.sources}, ensure_ascii=False, indent=2))
    if result.issues:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
