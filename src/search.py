"""Shared, offline component keywords, quantities and cached search indexes."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from types import MappingProxyType
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
import re

PREFIXES = {'p': -12, 'n': -9, 'u': -6, 'µ': -6, 'μ': -6,
            'm': -3, '': 0, 'k': 3, 'K': 3, 'M': 6, 'G': 9}
ENGINEERING = {-12: 'p', -9: 'n', -6: 'u', -3: 'm', 0: '', 3: 'k', 6: 'M', 9: 'G'}
UNITS = {'Ω': 'Ω', 'Ω': 'Ω', 'O': 'Ω', 'R': 'Ω', 'ohm': 'Ω',
         'f': 'F', 'farad': 'F', 'h': 'H', 'henry': 'H',
         'v': 'V', 'volt': 'V', 'a': 'A', 'amp': 'A', 'ampere': 'A',
         'hz': 'Hz', 'hertz': 'Hz', 'w': 'W', 'watt': 'W'}
LONG_PREFIX = {'pico': -12, 'nano': -9, 'micro': -6, 'milli': -3,
               'kilo': 3, 'mega': 6, 'giga': 9}
NUMBER = r'(?:\d+(?:[.,]\d+)?|[.,]\d+)'
QUANTITY = re.compile(
    rf'(?<![\w.,*+\-])(?P<number>{NUMBER})\s*'
    r'(?P<prefix>[pnuµμmkKMG]?)(?P<unit>Ω|Ω|O|R|(?i:ohms?|farads?|henry|henries|volts?|amperes?|amps?|hertz|watts?|Hz|F|H|V|A|W))'
    r'(?![\w])|(?<![\w.,*+\-])(?P<rwhole>\d+)(?P<rprefix>[RrkKmM])(?P<rfraction>\d+)(?![\w])|'
    rf'(?<![\w.,*+\-])(?P<longnumber>{NUMBER})\s*(?P<longprefix>(?i:pico|nano|micro|milli|kilo|mega|giga))'
    r'(?P<longunit>(?i:ohms?|farads?|henry|henries|volts?|amps?|amperes?|hertz|watts?))(?![\w])')


def _unit(text):
    if text in ('Ω', 'Ω', 'O', 'R'):
        return 'Ω'
    text = text.casefold()
    if text == 'henries':
        text = 'henry'
    if text.endswith('s') and text != 'hz':
        text = text[:-1]
    return UNITS[text]


def quantity_matches(text):
    for match in QUANTITY.finditer(str(text)):
        try:
            if match['rwhole'] is not None:
                number = match['rwhole'] + '.' + match['rfraction']
                exponent = {'R': 0, 'r': 0, 'k': 3, 'K': 3, 'm': -3, 'M': 6}[match['rprefix']]
                unit = 'Ω'
            elif match['longnumber'] is not None:
                number, exponent, unit = match['longnumber'], LONG_PREFIX[match['longprefix'].casefold()], _unit(match['longunit'])
            else:
                number, exponent, unit = match['number'], PREFIXES[match['prefix']], _unit(match['unit'])
            yield match, (unit, Decimal(number.replace(',', '.')) * Decimal(10) ** exponent)
        except (InvalidOperation, KeyError):
            continue


def quantities(text):
    return frozenset(value for _, value in quantity_matches(text))


def _number(value):
    text = format(value, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def value_aliases(text):
    result = []
    for match, (unit, value) in quantity_matches(text):
        if value == 0:
            exponent = 0
        else:
            exponent = max(-12, min(9, (value.adjusted() // 3) * 3))
        for power in (exponent, exponent - 3, exponent + 3):
            if power not in ENGINEERING:
                continue
            number = _number(value / Decimal(10) ** power)
            if len(number) > 16:
                continue
            prefixes = ('u', 'µ', 'μ') if power == -6 else (ENGINEERING[power],)
            suffixes = ('Ω', 'Ω', 'Ohm', 'ohm', 'O') if unit == 'Ω' else (unit,)
            result.extend(number + prefix + suffix for prefix in prefixes for suffix in suffixes)
        if unit == 'Ω':
            word = {v: k for k, v in LONG_PREFIX.items()}.get(exponent, '') + 'ohm'
            result.append(_number(value / Decimal(10) ** exponent) + word)
    return list(dict.fromkeys(result))


def lcsc_number(props):
    # An explicit empty LCSC means "no LCSC"; keywords are a legacy fallback.
    if 'LCSC' in props:
        return props['LCSC']
    numbers = {number.upper() for number in re.findall(r'(?<!\w)C\d+(?!\w)', props.get('ki_keywords', ''), re.I)}
    return next(iter(numbers)) if len(numbers) == 1 else ''


def generated_terms(props):
    values = [lcsc_number(props), props.get('MPN', ''), props.get('Value', ''),
              props.get('Manufacturer', ''), props.get('Search', '')]
    terms = ' '.join(str(v) for v in values if v).split()
    for key in ('Value', 'Search'):
        terms.extend(value_aliases(props.get(key, '')))
    return list(dict.fromkeys(terms))


def custom_terms(props):
    generated = set(generated_terms(props))
    return [term for term in props.get('ki_keywords', '').split() if term not in generated]


def keywords(props, previous=None, extras=None):
    previous = props if previous is None else previous
    terms = generated_terms(props) + (custom_terms(previous) if extras is None else list(extras))
    return ' '.join(dict.fromkeys(terms))


def refresh_keywords(text):
    """One parse, one batch of span edits; return text and preview rows."""
    from .sexpr import parse, properties, quoted, replace_spans
    changes, preview = [], []
    for node in parse(text).children:
        if node.kind != 'symbol':
            continue
        nodes = properties(node)
        props = {key: value.value(2) for key, value in nodes.items()}
        updated = keywords(props)
        if updated == props.get('ki_keywords', ''):
            continue
        prop = nodes.get('ki_keywords')
        if prop:
            atom = prop.atoms[2]
            changes.append((atom[1], atom[2], quoted(updated)))
        else:
            changes.append((node.end - 1, node.end - 1,
                            f'\n    (property "ki_keywords" {quoted(updated)} (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))'))
        preview.append((node.value(), props.get('ki_keywords', ''), updated))
    return replace_spans(text, changes), preview


def library_stamp(path):
    stat = path.stat()
    return (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)


@lru_cache(maxsize=8)
def _records(path, stamp):
    from .sexpr import symbol_records
    raw = path.read_bytes()
    text = raw.decode("utf-8").replace("\r\n", "\n")
    return sha256(raw).hexdigest(), symbol_records(text)


def library_records(path):
    path = Path(path).resolve()
    if not path.exists():
        return []
    return deepcopy(_records(path, library_stamp(path))[1])


@dataclass(frozen=True)
class LibraryIndex:
    path: Path
    stamp: tuple
    digest: str
    rows: tuple
    entries: tuple
    duplicates: MappingProxyType

    def search(self, query):
        return search_symbols(self.rows, query, self.entries)


@lru_cache(maxsize=4)
def _index(path, stamp):
    digest, records = _records(path, stamp)
    rows = tuple(MappingProxyType({**r, "properties": MappingProxyType(r["properties"])})
                 for r in records)
    return LibraryIndex(path, stamp, digest, rows, tuple(_entry(row) for row in rows),
                        MappingProxyType(get_duplicate_status(rows)))


def get_duplicate_status(rows):
    """Duplicate flags belong to the whole library, independent of filters."""
    identifiers = [(r.get("mpn") or r["name"], r.get("lcsc") or r["properties"].get("LCSC", ""))
                   for r in rows]
    mpns = Counter(mpn for mpn, _ in identifiers)
    codes = Counter(code for _, code in identifiers if code and code.upper() not in ("?", "NO LCSC"))
    return {r["name"]: mpns[mpn] > 1 or codes[code] > 1
            for r, (mpn, code) in zip(rows, identifiers)}


def library_index(path):
    path = path.resolve()
    return _index(path, library_stamp(path))


def _entry(symbol):
    name, mpn, lcsc = symbol["name"], symbol.get("mpn", ""), symbol.get("lcsc", "")
    props = symbol.get("properties", {})
    texts = [name, mpn, lcsc] + [props.get(k, '') for k in
             ('Manufacturer', 'Value', 'Package', 'Description', 'Search', 'ki_keywords')]
    values = quantities(' '.join(props.get(k, '') for k in ('Value', 'Description', 'Search', 'ki_keywords')))
    return '\n'.join(texts).casefold(), values, tuple(v.casefold() for v in (lcsc, mpn, name) if v)


def search_symbols(symbols, query, entries=None):
    query = query.strip()
    if not query:
        return symbols
    requested = list(quantity_matches(query))
    remainder = list(query)
    for match, _ in requested:
        remainder[match.start():match.end()] = ' ' * (match.end() - match.start())
    words = ''.join(remainder).casefold().split()
    result = []
    folded = query.casefold()
    if entries is None:
        entries = map(_entry, symbols)
    for symbol, (text, values, ids) in zip(symbols, entries):
        if not all(value in values for _, value in requested) or not all(word in text for word in words):
            continue
        rank = 0 if folded in ids else 1 if any(item.startswith(folded) for item in ids) else 2
        result.append((rank, symbol['name'].casefold(), symbol['name'], symbol))
    return [item[-1] for item in sorted(result, key=lambda item: item[:3])]
