"""Read-only pin matching audit: python -m apium_lib.pin_mode_audit LIBRARY."""
import argparse
from collections import Counter
from pathlib import Path

from .pin_mode_matching import CATEGORIES, component_kind, match_pins
from .pin_mode_profiles import find_profile
from .pin_modes import content_hash, symbol_snapshot
from .sexpr import symbol_records


def audit_library(path):
    content = Path(path).read_bytes()
    counts = Counter()
    rows, open_pins, differences, warnings = [], [], [], []
    for record in symbol_records(content.decode("utf-8")):
        snapshot = symbol_snapshot(content, record["name"])
        kind = component_kind(snapshot.metadata, snapshot.pins)
        category = kind if kind in CATEGORIES else "IC"
        matches = match_pins(snapshot, category)
        profile, warning = find_profile(snapshot.metadata, snapshot.pins)
        counts["symbols"] += 1
        counts["pins"] += len(snapshot.pins)
        counts["profiles"] += bool(profile)
        if warning:
            warnings.append((snapshot.name, warning))
        undefined = automatic = remaining = mismatches = 0
        for pin in snapshot.pins:
            match = matches[pin.identity]
            if pin.mode == "unspecified":
                undefined += 1
                if match.automatic_mode:
                    automatic += 1
                else:
                    remaining += 1
                    options = "; ".join(c.mode + ": " + c.reason for c in match.recommendations)
                    open_pins.append((snapshot.name, pin.number, pin.name, pin.unit, pin.body_style,
                                      options or match.warning))
            elif match.automatic_mode and match.automatic_mode != pin.mode:
                mismatches += 1
                differences.append((snapshot.name, pin.number, pin.name, pin.mode, match.automatic_mode))
        counts.update(undefined=undefined, automatic=automatic, remaining=remaining, mismatches=mismatches)
        counts["affected_symbols"] += bool(undefined)
        rows.append((snapshot.name, category, "yes" if profile else "no", undefined, automatic, remaining, mismatches))
    if content_hash(Path(path).read_bytes()) != content_hash(content):
        raise RuntimeError("Library changed while the audit was running; repeat the audit.")
    return counts, rows, open_pins, differences, warnings, content_hash(content)


def table(headers, rows):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"] +
                     ["| " + " | ".join(map(cell, row)) + " |" for row in rows])


def render_report(path, data):
    counts, rows, open_pins, differences, warnings, digest = data
    return f"""# Pin mode matching audit

Read-only audit of `{Path(path).name}`. No library data was changed.
SHA-256 before and after: `{digest}`.
Counts include repeated pin entries and alternate unit/body representations.
Each component uses its detected category (IC fallback); this report does not simulate manual choices.

{table(['Measure', 'Count'], counts.items())}

## Components

{table(['Symbol', 'Category', 'Verified profile', 'Originally unspecified', 'Automatic suggestions', 'Still open', 'Existing mode differences'], rows)}

## Unresolved pins

{table(['Symbol', 'Number', 'Name', 'Unit', 'Body', 'Options / uncertainty'], open_pins)}

## Existing mode differences (never automatically overwritten)

{table(['Symbol', 'Number', 'Name', 'Existing mode', 'Recommendation'], differences)}

## Rejected profiles

{table(['Symbol', 'Warning'], warnings)}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path)
    parser.add_argument("--output", type=Path, help="Write a Markdown report to a separate file")
    args = parser.parse_args()
    if args.output and args.output.resolve() == args.library.resolve():
        parser.error("The output must not replace the symbol library.")
    data = audit_library(args.library)
    report = render_report(args.library, data)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
        print(dict(data[0]))
        print(f"Report: {args.output}")
    else:
        print(report)


if __name__ == "__main__":
    main()
