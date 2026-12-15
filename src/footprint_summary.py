"""Reuse parsed geometry across checks. Always resolve dependencies against live files."""
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
import re

from .sexpr import parse


@dataclass(frozen=True)
class FootprintSummary:
    kind: str
    pads: frozenset[str]
    models: tuple[str, ...]
    tags: str
    digest: str


# Process-local, so changing the parser automatically invalidates the cache.
_cache = OrderedDict()
_lock = Lock()
_MAX_ENTRIES = 4096


# logo_geometry exports one complete triangle per line. Match only that
# exact grammar. All unfamiliar or malformed lines still go through parse().
# These leaf shapes carry no references, tags or pad numbers.
_NUMBER = r"-?\d+(?:\.\d+)?"
_TRIANGLE = re.compile(
    rf'^  \(fp_poly \(pts(?: \(xy {_NUMBER} {_NUMBER}\)){{3}}\) '
    r'\(stroke \(width 0\) \(type solid\)\) \(fill solid\) '
    r'\(layer "[FB]\.[A-Za-z]+"\) \(uuid "[0-9a-f-]{36}"\)\)\r?$',
    re.MULTILINE,
)


def footprint_summary(path):
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    with _lock:
        if digest in _cache:
            _cache.move_to_end(digest)
            return _cache[digest]

    text = data.decode("utf-8")
    if "apium-logo-family:" in text:
        text = _TRIANGLE.sub("", text)
    root = parse(text)
    summary = FootprintSummary(
        root.kind,
        frozenset(n.value() for n in root.children if n.kind == "pad" and n.value()),
        tuple(n.value() for n in root.children if n.kind == "model"),
        next((n.value() for n in root.children if n.kind == "tags"), ""),
        digest,
    )
    with _lock:
        _cache[digest] = summary
        if len(_cache) > _MAX_ENTRIES:
            _cache.popitem(last=False)
    return summary
