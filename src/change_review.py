"""Immutable review snapshots and semantic changes, independent of Qt."""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from .sexpr import parse


@dataclass(frozen=True)
class ReviewDocument:
    path: str
    before: str | None
    after: str | None


@dataclass(frozen=True)
class ChangedValue:
    element: str
    field: str
    before: str
    after: str


@dataclass
class DocumentChanges:
    rows: list = field(default_factory=list)
    before_changed: set = field(default_factory=set)
    after_changed: set = field(default_factory=set)
    before_root: object = None
    after_root: object = None
    invalid: bool = False


def canonical(node, parent="footprint"):
    from .kicad_migrations import structure
    def normalize(value):
        if value is None:
            return None
        kind, atoms, children = value
        if kind in ("drill", "roundrect_rratio", "clearance", "solder_mask_margin", "solder_paste_margin"):
            atoms = tuple(numeric(a) for a in atoms)
        return kind, atoms, tuple(normalize(c) for c in children)
    return normalize(structure(node, parent))


def numeric(value):
    try:
        return format(Decimal(value).normalize(), "f")
    except InvalidOperation:
        return value


def child(node, kind):
    return next((n for n in node.children if n.kind == kind), None)


def identity(node):
    kind = canonical(node)[0]
    if kind in ("pad", "property", "symbol", "model"):
        return kind, canonical(node)[1][0] if canonical(node)[1] else ""
    layer = child(node, "layer")
    return kind, layer.value() if layer else ""


def element_name(node):
    kind, atoms, _ = canonical(node)
    names = {"pad": "Pad", "property": "Property", "symbol": "Symbol", "model": "3D model",
             "fp_line": "Line", "fp_rect": "Rectangle", "fp_circle": "Circle",
             "fp_arc": "Arc", "fp_poly": "Polygon", "fp_curve": "Curve", "fp_text": "Text"}
    name = names.get(kind, "Footprint")
    if kind in ("pad", "property", "symbol", "model") and atoms:
        name += " · " + (atoms[0] or "∅")
    elif kind.startswith("fp_"):
        layer = child(node, "layer")
        if layer:
            name += " · " + layer.value()
    return name


def fields(value, prefix=""):
    """Flatten named attributes; retain unknown fields and duplicate entries."""
    kind, atoms, children = value
    if kind in ("at", "start", "end", "mid", "center", "xy", "xyz", "size", "width",
                "thickness", "angle", "radius", "length", "offset"):
        atoms = tuple(numeric(a) for a in atoms)
    result = {}
    labels = {"at": "Position and rotation", "size": "Size", "drill": "Drill", "layer": "Layer",
              "layers": "Layers", "descr": "Description", "tags": "Tags", "width": "Width",
              "start": "Start", "end": "End", "mid": "Midpoint", "center": "Center",
              "radius": "Radius", "fill": "Fill", "angle": "Angle", "type": "Type",
              "offset": "Offset", "rotate": "Rotation", "scale": "Scale", "attr": "Attributes",
              "effects": "Text appearance", "font": "Font", "stroke": "Stroke", "pts": "Points",
              "xyz": "Coordinates", "length": "Length", "number": "Pin number", "name": "Pin name"}
    if atoms:
        if not prefix and kind == "pad":
            for index, label in enumerate(("Pad number", "Pad type", "Shape")):
                if index < len(atoms):
                    result[label] = atoms[index]
        elif not prefix and kind in ("property", "fp_text"):
            result["Value"] = " · ".join(atoms[1:])
        else:
            result[prefix or labels.get(kind, kind)] = ", ".join(atoms)
    counts = defaultdict(int)
    for nested in children:
        name = labels.get(nested[0], nested[0])
        if nested[0] in ("symbol", "pin", "property") and nested[1]:
            name += " · " + nested[1][0]
        counts[name] += 1
        suffix = f" [{counts[name]}]" if counts[name] > 1 else ""
        path = "/".join(p for p in (prefix, name + suffix) if p)
        result.update(fields(nested, path))
    if not atoms and not children:
        result[prefix or labels.get(kind, kind)] = "✓"
    return result


def analyze_document(document):
    result = DocumentChanges()
    try:
        result.before_root = parse(document.before) if document.before is not None else None
        result.after_root = parse(document.after) if document.after is not None else None
        groups = [[n for n in root.children if canonical(n, root.kind) is not None] if root else []
                  for root in (result.before_root, result.after_root)]
        old, new = groups
        pairs = []

        def match(key):
            for a in list(old):
                token = key(a)
                if token is None:
                    continue
                b = next((b for b in new if key(b) == token), None)
                if b is not None:
                    old.remove(a)
                    new.remove(b)
                    pairs.append((a, b))

        match(lambda n: (child(n, "uuid").value() if child(n, "uuid") else None))
        match(lambda n: canonical(n))
        match(identity)
        # A renumbered pad without a persistent UUID can still be paired by position.
        match(lambda n: ("pad", canonical(child(n, "at")))
              if n.kind == "pad" and child(n, "at") else None)
        pairs.extend((n, None) for n in old)
        pairs.extend((None, n) for n in new)
        for a, b in pairs:
            left, right = canonical(a) if a else None, canonical(b) if b else None
            if left == right:
                continue
            if a:
                result.before_changed.add(a.start)
            if b:
                result.after_changed.add(b.start)
            before, after = fields(left) if left else {}, fields(right) if right else {}
            name = element_name(b or a)
            first_row = len(result.rows)
            if left and right and left[0] != right[0]:
                result.rows.append(ChangedValue(name, "Element type", element_name(a).split(" · ")[0],
                                                 element_name(b).split(" · ")[0]))
            if left and right and left[0] == right[0] == "property" and left[1][0] != right[1][0]:
                result.rows.append(ChangedValue(name, "Name", left[1][0], right[1][0]))
            for key in dict.fromkeys([*before, *after]):
                if before.get(key) != after.get(key):
                    result.rows.append(ChangedValue(name, key, before.get(key, "—"), after.get(key, "—")))
            if len(result.rows) == first_row:
                result.rows.append(ChangedValue(name, "Other content", str(left or "—"), str(right or "—")))
        if result.before_root and result.after_root and result.before_root.value() != result.after_root.value():
            result.rows.insert(0, ChangedValue("Footprint", "Name", result.before_root.value(), result.after_root.value()))
        elif result.before_root is None and result.after_root:
            result.rows.insert(0, ChangedValue("File", "Presence", "—", result.after_root.value() or "✓"))
        elif result.after_root is None and result.before_root:
            result.rows.insert(0, ChangedValue("File", "Presence", result.before_root.value() or "✓", "—"))
    except (ValueError, TypeError, IndexError, ArithmeticError):
        result.invalid = True
    return result
