"""Adopt validated KiCad format upgrades without rewriting the user's files.

The caller holds RepositoryLock. Only unstaged, tracked library assets with a
newer KiCad format qualify. Unknown schema changes require a diff review.
"""
from decimal import Decimal, InvalidOperation

from .git_backend import GitError
from .library_transactions import asset_hashes, state_dir, validate_assets
from .external_changes import inspect_changes, finish_changes
from .sexpr import parse


def child(node, kind):
    return next((n for n in node.children if n.kind == kind), None)


def format_version(root):
    version = child(root, "version")
    return int(version.value()) if version and version.value().isdigit() else 0


def is_upgrade(before, after, suffix):
    expected, generator = (("footprint", "pcbnew") if suffix == ".kicad_mod"
                           else ("kicad_symbol_lib", "kicad_symbol_editor"))
    generated = child(after, "generator")
    def application_version(root):
        value = child(root, "generator_version")
        parts = value.value().split(".") if value else []
        return tuple(int(p) for p in parts) if parts and all(p.isdigit() for p in parts) else ()
    old_format, new_format = format_version(before), format_version(after)
    advanced = (new_format > old_format or
                (new_format == old_format and application_version(after) > application_version(before)))
    return (after.kind == expected and before.kind in ((expected, "module") if suffix == ".kicad_mod" else (expected,)) and
            before.value() == after.value() and generated is not None and
            generated.value() in (generator, "eeschema") and
            advanced)


def number(value):
    try:
        return str(Decimal(value).normalize())
    except InvalidOperation:
        return value


def structure(node, parent=""):
    """Conservative equivalence for known serialization-only conversions.

    Keep unknown fields and ordered point lists. Never normalize identifiers,
    pin numbers, pad numbers or text as if they were numeric coordinates.
    """
    kind = "footprint" if node.kind == "module" else node.kind
    atoms = [a[0] for a in node.atoms[1:]]
    children = list(node.children)
    roots = {"footprint", "module", "kicad_symbol_lib"}
    attributes = {"footprint", "pad", "fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly",
                  "fp_curve", "fp_text", "property", "effects", "font", "stroke", "model",
                  "offset", "at", "scale", "rotate", "symbol", "pin", "name", "number"}
    if (kind in ("version", "generator", "generator_version", "tedit") and parent in roots or
            kind in ("uuid", "tstamp") and parent in attributes | roots):
        return None
    if (atoms == ["no"] and
            (kind in ("embedded_fonts", "duplicate_pad_numbers_are_jumpers") and parent in roots or
             kind == "remove_unused_layers" and parent == "pad")):
        return None
    if kind == "property" and atoms in (["Datasheet", ""], ["Description", ""]):
        hidden = child(node, "hide")
        if hidden is not None and hidden.value() == "yes":
            return None
    if kind == "fp_text" and atoms and atoms[0] in ("reference", "value"):
        kind = "property"
        atoms[0] = {"reference": "Reference", "value": "Value"}[atoms[0]]
    if kind == "pad" and len(atoms) > 1 and atoms[1] == "np_thru_hole":
        atoms[0] = ""  # Modern KiCad removes electrical numbers from NPTHs.
    if kind == "layer" and atoms == [""]:
        atoms = ["Rescue"]
    numeric = {"at", "start", "end", "mid", "center", "xy", "xyz", "size",
               "width", "thickness", "angle", "radius", "length", "offset"}
    if kind in numeric:
        atoms = [number(value) for value in atoms]
    if kind == "at" and parent != "model" and len(atoms) == 2:
        atoms.append("0")
    if kind == "at" and parent == "model":
        # Legacy model (at (xyz ...)) is in inches; offset uses millimetres.
        xyz = child(node, "xyz")
        if xyz:
            return ("offset", (), (("xyz", tuple(number(str(Decimal(a[0]) * Decimal("25.4")))
                                                  for a in xyz.atoms[1:]), ()),))
    values = [value for n in children if (value := structure(n, kind)) is not None]
    if kind in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly", "fp_curve"):
        width = child(node, "width")
        if width is not None:
            values.remove(structure(width, kind))
            values.append(("stroke", (), tuple(sorted([
                structure(width, "stroke"), ("type", ("solid",), ())], key=repr))))
        if child(node, "fill") is None and kind in ("fp_rect", "fp_circle", "fp_poly"):
            values.append(("fill", ("yes" if kind == "fp_poly" else "no",), ()))
    if kind == "fill" and atoms == ["none"]:
        atoms = ["no"]
    # Point order defines the actual shape. Attribute and graphic order do not.
    if kind in attributes | roots:
        values.sort(key=repr)
    return kind, tuple(atoms), tuple(values)


def adopt_migrations(service):
    """Return adopted paths; retain ordinary external edits for manual handling."""
    library, backend = service.library, service.backend
    root = library.root
    directory = state_dir(library)
    if any((directory / name).exists() for name in ("transaction.json", "sync.json")):
        return []
    try:
        backend.clean(root, library.git.branch)
        return []
    except GitError as error:
        if error.kind != "external_changes":
            raise
    status = backend.run(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    entries = [entry for entry in status.split(b"\0") if entry]
    if not entries or any(not entry.startswith(b" M ") for entry in entries):
        return []  # Never absorb staged changes, additions, deletions or renames.
    head = backend.head(root)
    baseline = asset_hashes(library, include_models=False)
    paths, needs_review = [], False
    for entry in entries:
        name = entry[3:].decode("utf-8")
        path = root / name
        if (path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or
                not (path == library.symbols or
                     (path.parent == library.footprints and path.suffix == ".kicad_mod"))):
            return []
        original = backend.blob(root, head, name)
        if original is None:
            return []
        try:
            before = original.decode("utf-8")
            after = path.read_text(encoding="utf-8")
            old_tree, new_tree = parse(before), parse(after)
            if not is_upgrade(old_tree, new_tree, path.suffix):
                return []
            needs_review |= structure(old_tree) != structure(new_tree)
        except (ValueError, UnicodeError, InvalidOperation):
            return []
        paths.append(name)
    hashes = {name: baseline[name] for name in paths}
    if needs_review:
        review = inspect_changes(service, migration=True)
        if review is None:
            raise GitError("external_changes", "Library was changed by another application")
        raise review
    validate_assets(library)
    service.check_lfs()
    if (backend.head(root) != head or asset_hashes(library, include_models=False) != baseline or
            backend.run(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout != status):
        raise GitError("external_changes", "Library was changed by another application")

    finish_changes(service, head, hashes, migration=True)
    return paths
