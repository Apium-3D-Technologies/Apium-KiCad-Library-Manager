"""Atomic, reviewable logo creation, extension, deletion and library presets."""
from dataclasses import asdict
from pathlib import Path
import uuid
import json

from .library_transactions import LibraryTransaction, file_hash
from .logo_geometry import (LogoError, digest, json_bytes, logo_name, normalize_sizes, footprint_name, DEFAULT_SIZES,
                            footprint_content, MODES, checkpoint)
from .logo_catalog import families, family_state, stored_geometry, safe_asset, read_json
from .sexpr import symbol_records


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _preserve_logo_bytes(library):
    """Keep complete logo families tracked and their hashes stable across clients."""
    ignore = library.root / ".gitignore"
    ignored = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    # Append explicit parent-directory rules so allowlist-style libraries also
    # track nested recipes, normalized contours and original artwork.
    rules = ["!/assets/", "!/assets/logos/", "!/assets/logos/**", "!/.gitattributes"]
    # Rules must follow any existing exclusions; an earlier occurrence can be
    # overridden by a later user rule.
    marker = "# Keep managed PCB logo sources and metadata portable."
    block = marker + "\n" + "\n".join(rules) + "\n"
    if not ignored.endswith(block):
        if ignored and not ignored.endswith("\n"):
            ignored += "\n"
        _write(ignore, (ignored + block).encode("utf-8"))
    path = library.root / ".gitattributes"
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    footprint_pattern = library.footprints.relative_to(library.root).as_posix() + "/Logo_*.kicad_mod"
    rules = ["assets/logos/** -text", json.dumps(footprint_pattern, ensure_ascii=False) + " text eol=lf"]
    missing = [rule for rule in rules if rule not in content.splitlines()]
    if missing:
        if content and not content.endswith("\n"):
            content += "\n"
        _write(path, (content + "# Preserve PCB logo sources and generated footprint hashes.\n" + "\n".join(missing) + "\n").encode("utf-8"))


def _check_expected(library, identifier, expected):
    if expected is None or family_state(library, identifier) != expected:
        raise LogoError("Logo family changed since it was opened. Reload before saving.")


def _variants(library, family_id, name, geometry, sizes, selections, description, keywords, cancel):
    choices = sorted(set(tuple(c) for c in selections))
    if not choices or any(side not in ("F", "B") or mode not in MODES for side, mode in choices):
        raise LogoError("Select at least one logo layer variant.")
    existing = {p.name.casefold() for p in library.footprints.glob("*.kicad_mod")}
    family = next((f for f in families(library, False) if f.id == family_id), None)
    owned = {(round(v.size, 3), v.side, v.mode) for v in family.variants} if family else set()
    plans, skipped = [], 0
    for size in normalize_sizes(sizes):
        for side, mode in choices:
            checkpoint(cancel)
            if (size, side, mode) in owned:
                skipped += 1
                continue
            filename = footprint_name(name, geometry, size, side, mode) + ".kicad_mod"
            if filename.casefold() in existing:
                raise LogoError("A footprint with this generated name already exists. Choose another logo name or size.")
            existing.add(filename.casefold())
            identifier = str(uuid.uuid5(uuid.UUID(family_id), f"{size:.3f}/{side}/{mode}"))
            content = footprint_content(name, geometry, size, side, mode, family_id, description, keywords, cancel).encode("utf-8")
            record = {"version": 1, "id": identifier, "family_id": family_id, "size": size, "side": side,
                      "mode": mode, "filename": filename, "generated_hash": digest(content)}
            plans.append((record, content))
    return plans, skipped


def create_family(library, converted, name, sizes, selections, description="", keywords="", cancel=None):
    name = name.strip()
    slug = logo_name(name)
    identifier = str(uuid.uuid4())
    base = Path("assets/logos") / identifier
    source_file = "source" + converted.suffix
    metadata = {"version": 1, "id": identifier, "name": name, "slug": slug,
                "description": description.strip(), "keywords": keywords.strip(), "source_file": source_file,
                "original_filename": converted.original_name,
                "source_hash": digest(converted.source), "geometry_hash": digest(converted.geometry),
                "recipe": asdict(converted.recipe)}
    with LibraryTransaction(library, "feat: Add PCB logo family", include_models=False, normalize_ids=False) as transaction:
        staged = transaction.staged
        if any(f.slug.casefold() == slug.casefold() for f in families(staged, False)):
            raise LogoError("A logo family with this name already exists.")
        _preserve_logo_bytes(staged)
        plans, _ = _variants(staged, identifier, name, converted.geometry, sizes, selections, description, keywords, cancel)
        for filename, content in (("logo.json", json_bytes(metadata)), (source_file, converted.source),
                                  ("geometry.json", converted.geometry), ("preview.png", converted.preview)):
            _write(staged.root / base / filename, content)
        if not (staged.logo_assets / "presets.json").exists():
            _write(staged.logo_assets / "presets.json", json_bytes({"version": 1, "sizes": list(DEFAULT_SIZES)}))
        _save_plans(staged, identifier, plans, cancel)
    return identifier, len(plans)


def _save_plans(library, identifier, plans, cancel):
    for record, content in plans:
        checkpoint(cancel)
        _write(library.footprints / record["filename"], content)
        _write(library.logo_assets / identifier / "variants" / (record["id"] + ".json"), json_bytes(record))


def add_variants(library, identifier, sizes, selections, expected, cancel=None):
    identifier = str(uuid.UUID(identifier))
    with LibraryTransaction(library, "feat: Add PCB logo variants", include_models=False, normalize_ids=False) as transaction:
        _check_expected(library, identifier, expected)
        family = next((f for f in families(library, False) if f.id == identifier), None)
        if not family:
            raise LogoError("Logo family no longer exists.")
        geometry = stored_geometry(library, family)
        _preserve_logo_bytes(transaction.staged)
        plans, skipped = _variants(transaction.staged, identifier, family.name, geometry, sizes, selections,
                                    family.description, family.keywords, cancel)
        _save_plans(transaction.staged, identifier, plans, cancel)
    return len(plans), skipped


def deletion_files(library, identifier, variant_ids=(), whole_family=False):
    family = next((f for f in families(library, False) if f.id == identifier), None)
    if not family:
        raise LogoError("Logo family no longer exists.")
    selected = set(variant_ids)
    if not whole_family and (not selected or not selected.issubset({v.id for v in family.variants})):
        raise LogoError("Select logo variants to delete.")
    paths = []
    for variant in family.variants:
        if whole_family or variant.id in selected:
            paths.extend((library.footprints / variant.filename,
                          library.logo_assets / identifier / "variants" / (variant.id + ".json")))
    if whole_family:
        paths.extend(p for p in (library.logo_assets / identifier).rglob("*") if p.is_file())
    return sorted({p.relative_to(library.root).as_posix() for p in paths})


def delete_variants(library, identifier, expected, variant_ids=(), whole_family=False):
    paths = deletion_files(library, identifier, variant_ids, whole_family)
    logo_paths = [p for p in paths if p.startswith("assets/logos/")]
    message = "chore: Remove PCB logo family" if whole_family else "chore: Remove PCB logo variants"
    with LibraryTransaction(library, message, include_models=False, normalize_ids=False, logo_paths=logo_paths) as transaction:
        _check_expected(library, identifier, expected)
        references = {r["properties"].get("Footprint") for r in symbol_records(transaction.staged.symbols.read_text(encoding="utf-8"))}
        if any(library.footprint_name + ":" + Path(p).stem in references for p in paths if p.endswith(".kicad_mod")):
            raise LogoError("A library symbol references a selected logo footprint. Remove the reference first.")
        for name in paths:
            safe_asset(transaction.staged, name).unlink(missing_ok=True)
    return len(paths)


def save_presets(library, sizes, expected):
    sizes = normalize_sizes(sizes)
    name = "assets/logos/presets.json"
    with LibraryTransaction(library, "chore: Update logo size presets", include_models=False, normalize_ids=False) as transaction:
        path = library.root / name
        if (file_hash(path) if path.exists() else None) != expected:
            raise LogoError("Logo presets changed. Reload before saving.")
        _preserve_logo_bytes(transaction.staged)
        _write(transaction.staged.root / name, json_bytes({"version": 1, "sizes": sizes}))
