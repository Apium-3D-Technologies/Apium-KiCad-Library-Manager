"""Lossless S-expression spans. Only edited spans are serialized anew."""
from dataclasses import dataclass, field
import json
import re
import uuid


@dataclass
class Node:
    start: int
    end: int = 0
    atoms: list = field(default_factory=list)
    children: list = field(default_factory=list)

    @property
    def kind(self):
        return self.atoms[0][0] if self.atoms else ""

    def value(self, index=1):
        return self.atoms[index][0] if len(self.atoms) > index else ""


def parse(text):
    stack, roots = [], []
    tokens = re.finditer(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', text)
    cursor = 0
    for match in tokens:
        if text[cursor:match.start()].strip():
            raise ValueError("Malformed S-expression")
        cursor = match.end()
        token = match.group()
        if token == "(":
            node = Node(match.start())
            (stack[-1].children if stack else roots).append(node)
            stack.append(node)
        elif token == ")":
            if not stack:
                raise ValueError("Unbalanced S-expression")
            stack.pop().end = match.end()
        else:
            if not stack:
                raise ValueError("Unexpected atom")
            value = json.loads(token) if token.startswith('"') else token
            stack[-1].atoms.append((value, match.start(), match.end()))
    if stack or text[cursor:].strip() or len(roots) != 1:
        raise ValueError("Unbalanced S-expression")
    return roots[0]


def quoted(value):
    return json.dumps(str(value), ensure_ascii=False)


def properties(node):
    return {child.value(): child for child in node.children if child.kind == "property"}


def replace_spans(text, changes):
    for start, end, replacement in sorted(changes, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def set_properties(text, symbol_name, values):
    root = parse(text)
    symbol = next((n for n in root.children if n.kind == "symbol" and n.value() == symbol_name), None)
    if symbol is None:
        raise ValueError("Symbol not found")
    changes = []
    props = properties(symbol)
    additions = []
    for key, value in values.items():
        if key in props:
            atom = props[key].atoms[2]
            changes.append((atom[1], atom[2], quoted(value)))
        else:
            additions.append(f'\n    (property {quoted(key)} {quoted(value)} (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))')
    if additions:
        changes.append((symbol.end - 1, symbol.end - 1, "".join(additions)))
    return replace_spans(text, changes)


def ensure_part_ids(text, relative_path, legacy=True):
    changes = []
    for node in parse(text).children:
        if node.kind != "symbol" or "ApiumPartId" in properties(node):
            continue
        name = node.value()
        identifier = uuid.uuid5(uuid.NAMESPACE_URL, "apium-part:" + relative_path + "\0" + name) if legacy else uuid.uuid4()
        changes.append((node.end - 1, node.end - 1,
                        f'\n    (property "ApiumPartId" {quoted(identifier)} (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'))
    return replace_spans(text, changes)


def symbol_records(text, root=None):
    from .search import lcsc_number
    records = []
    for node in (root if root is not None else parse(text)).children:
        if node.kind != "symbol":
            continue
        props = {key: prop.value(2) for key, prop in properties(node).items()}
        records.append({"name": node.value(), "properties": props, "body": text[node.start:node.end],
                        "mpn": props.get("MPN") or props.get("Value") or node.value(),
                        "lcsc": lcsc_number(props)})
    return records
