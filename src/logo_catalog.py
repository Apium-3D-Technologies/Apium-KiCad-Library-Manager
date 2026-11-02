"""Versioned logo families. Sources/contours are immutable; variants are independent."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import uuid

from .logo_geometry import DEFAULT_SIZES, MODES, LogoError, LogoRecipe, digest, load_geometry, normalize_sizes


def safe_asset(library, relative, fallback=None):
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise LogoError("Invalid logo asset path.")
    path = library.root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(library.root.resolve()):
        raise LogoError("Invalid logo asset path.")
    if not path.exists() and fallback is not None:
        path = Path(fallback) / relative
        if path.is_symlink() or not path.resolve().is_relative_to(Path(fallback).resolve()):
            raise LogoError("Invalid logo asset path.")
    return path


def read_json(path):
    try:
        return json.loads(path.read_bytes())
    except (ValueError, OSError) as error:
        raise LogoError("Logo metadata is missing or invalid.") from error


def logo_files(library, sources=True):
    if not library.logo_assets.exists():
        return []
    paths = []
    for path in library.logo_assets.rglob("*"):
        if path.is_symlink() or not path.resolve().is_relative_to(library.root.resolve()):
            raise LogoError("Invalid logo asset path.")
        if path.is_file() and (sources or path.name in ("logo.json", "presets.json") or
                               (path.parent.name == "variants" and path.suffix == ".json")):
            paths.append(path)
    return sorted(paths)


@dataclass(frozen=True)
class LogoVariant:
    id: str
    size: float
    side: str
    mode: str
    filename: str
    generated_hash: str
    modified: bool = False


@dataclass(frozen=True)
class LogoFamily:
    id: str
    name: str
    slug: str
    description: str
    keywords: str
    source_file: str
    source_hash: str
    geometry_hash: str
    recipe: dict
    variants: tuple


def load_presets(library):
    path = safe_asset(library, "assets/logos/presets.json")
    if not path.exists():
        return list(DEFAULT_SIZES)
    value = read_json(path)
    if value.get("version") != 1:
        raise LogoError("Logo metadata is missing or invalid.")
    return normalize_sizes(value["sizes"])


def families(library, inspect_footprints=True):
    result = []
    for path in sorted(library.logo_assets.glob("*/logo.json")):
        value = read_json(safe_asset(library, path.relative_to(library.root)))
        try:
            identifier = str(uuid.UUID(value["id"]))
            if value["version"] != 1 or path.parent.name != identifier:
                raise ValueError()
            LogoRecipe(**value["recipe"]).validate()
            variants = []
            for item in sorted((path.parent / "variants").glob("*.json")):
                item = safe_asset(library, item.relative_to(library.root))
                record = read_json(item)
                if (record["version"] != 1 or record["family_id"] != identifier or
                        str(uuid.UUID(record["id"])) != item.stem or record["mode"] not in MODES or record["side"] not in ("F", "B")):
                    raise ValueError()
                normalize_sizes([record["size"]])
                expected_id = str(uuid.uuid5(uuid.UUID(identifier), f"{record['size']:.3f}/{record['side']}/{record['mode']}"))
                if record["id"] != expected_id or not re.fullmatch(r"[0-9a-f]{64}", record["generated_hash"]):
                    raise ValueError()
                filename = record["filename"]
                if (Path(filename).name != filename or not filename.startswith("Logo_" + value["slug"] + "_") or
                        not filename.endswith(".kicad_mod") or "\\" in filename or "/" in filename):
                    raise ValueError()
                target = safe_asset(library, (library.footprints / filename).relative_to(library.root))
                modified = inspect_footprints and (not target.exists() or digest(target.read_bytes()) != record["generated_hash"])
                variants.append(LogoVariant(record["id"], record["size"], record["side"], record["mode"], filename,
                                            record["generated_hash"], bool(modified)))
            result.append(LogoFamily(identifier, value["name"], value["slug"], value["description"], value["keywords"],
                                     value["source_file"], value["source_hash"], value["geometry_hash"], value["recipe"],
                                     tuple(sorted(variants, key=lambda v: (v.size, v.side, v.mode)))))
        except (KeyError, ValueError, TypeError) as error:
            raise LogoError("Logo metadata is missing or invalid.") from error
    return sorted(result, key=lambda family: family.name.casefold())


def family_state(library, family_id):
    base = library.logo_assets / str(uuid.UUID(family_id))
    state = {}
    for path in sorted(base.rglob("*")):
        if path.is_file():
            path = safe_asset(library, path.relative_to(library.root))
            stat = path.stat()
            # Immutable bulk assets are checked by content before reuse, not on each UI scan.
            state[path.relative_to(library.root).as_posix()] = (digest(path.read_bytes()) if path.suffix == ".json" and path.name != "geometry.json"
                                                             else f"{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}")
    family = next((f for f in families(library, False) if f.id == family_id), None)
    if family:
        for variant in family.variants:
            path = safe_asset(library, (library.footprints / variant.filename).relative_to(library.root))
            state[path.relative_to(library.root).as_posix()] = digest(path.read_bytes()) if path.exists() else None
    return state


def stored_geometry(library, family):
    source = safe_asset(library, Path("assets/logos") / family.id / family.source_file)
    if digest(source.read_bytes()) != family.source_hash:
        raise LogoError("Stored logo source or contours were changed. Import a new family.")
    path = safe_asset(library, Path("assets/logos") / family.id / "geometry.json")
    data = path.read_bytes()
    if digest(data) != family.geometry_hash:
        raise LogoError("Stored logo source or contours were changed. Import a new family.")
    load_geometry(data)
    return data


def validate_logos(library, baseline=None, fallback=None):
    load_presets(library)
    if library.logo_assets.exists():
        for directory in library.logo_assets.iterdir():
            if directory.is_dir() and any(p.is_file() for p in directory.rglob("*")) and not (directory / "logo.json").is_file():
                raise LogoError("Logo metadata is missing or invalid.")
    names, owners = set(), {}
    for family in families(library, False):
        if family.slug.casefold() in names:
            raise LogoError("A logo family with this name already exists.")
        names.add(family.slug.casefold())
        for filename, expected in ((family.source_file, family.source_hash), ("geometry.json", family.geometry_hash)):
            if Path(filename).name != filename or "\\" in filename:
                raise LogoError("Invalid logo asset path.")
            name = (Path("assets/logos") / family.id / filename).as_posix()
            path = safe_asset(library, name, fallback)
            if not path.is_file():
                raise LogoError("Stored logo source or contours are missing.")
            if not str((baseline or {}).get(name, "")).startswith("stat:"):
                data = path.read_bytes()
                if digest(data) != expected:
                    raise LogoError("Stored logo source or contours were changed. Import a new family.")
                if filename == "geometry.json":
                    load_geometry(data)
        for variant in family.variants:
            if variant.filename.casefold() in owners:
                raise LogoError("Multiple logo variants own the same footprint.")
            owners[variant.filename.casefold()] = family.id
            if not (library.footprints / variant.filename).is_file():
                raise LogoError("A managed logo footprint is missing.")
    # The marker keeps generated footprints coupled to their recipes during merges.
    for path in library.footprints.glob("Logo_*.kicad_mod"):
        from .sexpr import parse
        text = path.read_text(encoding="utf-8")
        tags = next((node.value() for node in parse(text).children if node.kind == "tags"), "")
        markers = re.findall(r"apium-logo-family:([0-9a-f-]{36})", tags)
        if markers and owners.get(path.name.casefold()) != markers[-1]:
            raise LogoError("A managed logo footprint has no matching variant recipe.")


def managed_footprints(library):
    return {v.filename for f in families(library, False) for v in f.variants}


def search_families(items, query):
    words = query.casefold().split()
    result = []
    for family in items:
        text = " ".join(["Logo", family.name, family.description, family.keywords] +
                        [f"{v.filename} {v.size:g} {v.side} {v.mode}" for v in family.variants]).casefold()
        if all(word in text for word in words):
            result.append(family)
    return result
