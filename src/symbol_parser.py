import re
from dataclasses import dataclass, field, replace
from typing import List, Tuple, Optional

PIN_MODES = (
    "input", "output", "bidirectional", "tri_state", "passive", "free",
    "unspecified", "power_in", "power_out", "open_collector", "open_emitter",
    "no_connect",
)

@dataclass
class SymbolPin:
    number: str
    name: str
    x: float
    y: float
    rotation: float # 0, 90, 180, 270
    length: float
    orientation: str # "L", "R", "U", "D" implied by rotation usually, or directly stored?
                     # KiCad (at X Y R) where R is rotation.
                     # 0: Right (Pin sticks out to Right? No, line goes Right from X,Y usually)
                     # Let's trust (at X Y R)
    type: str # input, output, passive etc.

@dataclass
class SymbolRect:
    start: Tuple[float, float]
    end: Tuple[float, float]

@dataclass
class SymbolLine:
    points: List[Tuple[float, float]]

@dataclass
class SymbolCircle:
    center: Tuple[float, float]
    radius: float

@dataclass
class SymbolData:
    pins: List[SymbolPin] = field(default_factory=list)
    rectangles: List[SymbolRect] = field(default_factory=list)
    lines: List[SymbolLine] = field(default_factory=list)
    circles: List[SymbolCircle] = field(default_factory=list)

    def for_scene(self):
        """KiCad uses Y up; Qt scenes use Y down. Keep parser data native."""
        point = lambda p: (p[0], -p[1])
        return SymbolData(
            [replace(pin, y=-pin.y) for pin in self.pins],
            [SymbolRect(point(rect.start), point(rect.end)) for rect in self.rectangles],
            [SymbolLine([point(p) for p in line.points]) for line in self.lines],
            [SymbolCircle(point(circle.center), circle.radius) for circle in self.circles])

class SymbolParser:
    """
    Parses KiCad symbol body text to extract info for visualization.
    """
    def __init__(self, symbol_body: str):
        self.body = symbol_body

    def parse(self) -> SymbolData:
        data = SymbolData()
        
        # We need to process the s-expression structurally because elements can be nested in (symbol "NAME_1_1" ...)
        # especially for multi-unit parts. However, for a preview, we might just want to grab ALL graphics 
        # from the top level and sub-symbols, assuming they compose the full part.
        
        # Simple tokenizing approach again, or regex loop.
        # Since we just need to render, identifying (pin ...), (rectangle ...), (polyline ...) is key.
        
        # 1. Pins
        # (pin TYPE SHAPE (at X Y R) (length L) (name "NAME" ...) (number "NUM" ...))
        # Regex is tricky due to nesting. Let's find '(pin ' and parse locally.
        
        # Find all start indices of "(pin "
        for match in re.finditer(r'\(pin\s+', self.body):
            pin_data = self._parse_pin(self.body, match.start())
            if pin_data:
                data.pins.append(pin_data)

        # 2. Rectangles
        # (rectangle (start X Y) (end X Y) ...)
        for match in re.finditer(r'\(rectangle\s+', self.body):
            rect = self._parse_rect(self.body, match.start())
            if rect:
                data.rectangles.append(rect)
                
        # 3. Polylines
        # (polyline (pts (xy X Y) (xy X Y) ... ) ...)
        for match in re.finditer(r'\(polyline\s+', self.body):
            line = self._parse_polyline(self.body, match.start())
            if line:
                data.lines.append(line)
                
        # 4. Circles
        # (circle (center X Y) (radius R) ...)
        for match in re.finditer(r'\(circle\s+', self.body):
            circle = self._parse_circle(self.body, match.start())
            if circle:
                data.circles.append(circle)

        for match in re.finditer(r'\(arc\s+', self.body):
            line = self._parse_arc(self.body, match.start())
            if line:
                data.lines.append(line)
                
        return data

    def _parse_arc(self, text, start):
        """Tessellate a native three-point KiCad arc for both Qt previews."""
        import math
        from .sexpr import parse
        root = parse(self._extract_sexpr(text, start))
        points = {node.kind: (float(node.value()), float(node.value(2)))
                  for node in root.children if node.kind in ('start', 'mid', 'end')}
        if set(points) != {'start', 'mid', 'end'}:
            return None
        a, b, c = (points[key] for key in ('start', 'mid', 'end'))
        ax, ay = a; bx, by = b; cx, cy = c
        divisor = 2 * (ax*(by-cy) + bx*(cy-ay) + cx*(ay-by))
        if abs(divisor) < 1e-12:
            return SymbolLine([a, b, c])
        aa, bb, cc = ax*ax+ay*ay, bx*bx+by*by, cx*cx+cy*cy
        ox = (aa*(by-cy)+bb*(cy-ay)+cc*(ay-by))/divisor
        oy = (aa*(cx-bx)+bb*(ax-cx)+cc*(bx-ax))/divisor
        first, middle, last = (math.atan2(y-oy, x-ox) for x,y in (a,b,c))
        sweep = (last-first) % (2*math.pi)
        if (middle-first) % (2*math.pi) > sweep:
            sweep -= 2*math.pi
        radius = math.hypot(ax-ox, ay-oy)
        result = [(ox+radius*math.cos(first+sweep*i/64), oy+radius*math.sin(first+sweep*i/64)) for i in range(65)]
        result[0], result[-1] = a, c
        return SymbolLine(result)

    def _extract_sexpr(self, text, start):
        """Helper to extract balanced parenthesis block."""
        parens = 0
        end = -1
        quoted = escaped = False
        for i in range(start, len(text)):
            if escaped:
                escaped = False
                continue
            if text[i] == '\\' and quoted:
                escaped = True
                continue
            if text[i] == '"':
                quoted = not quoted
                continue
            if quoted:
                continue
            if text[i] == '(': parens += 1
            elif text[i] == ')':
                parens -= 1
                if parens == 0:
                    end = i + 1
                    break
        if end == -1: return ""
        return text[start:end]

    def _parse_pin(self, text, start) -> Optional[SymbolPin]:
        content = self._extract_sexpr(text, start)
        if not content:
            return None
        from .sexpr import parse
        node = parse(content)
        children = {child.kind: child for child in node.children}
        at = children.get('at')
        x, y, rotation = (tuple(float(at.value(i)) for i in (1, 2, 3))
                          if at is not None else (0.0, 0.0, 0.0))
        length = float(children['length'].value()) if 'length' in children else 2.54
        name = children['name'].value() if 'name' in children else '?'
        number = children['number'].value() if 'number' in children else '?'
        return SymbolPin(number, name, x, y, rotation, length, '', node.value())

    def _parse_rect(self, text, start) -> Optional[SymbolRect]:
        content = self._extract_sexpr(text, start)
        if not content: return None
        
        # (start X Y) (end X Y)
        s_m = re.search(r'\(start\s+([-\d\.]+)\s+([-\d\.]+)\)', content)
        e_m = re.search(r'\(end\s+([-\d\.]+)\s+([-\d\.]+)\)', content)
        
        if s_m and e_m:
            return SymbolRect(
                (float(s_m.group(1)), float(s_m.group(2))),
                (float(e_m.group(1)), float(e_m.group(2)))
            )
        return None

    def _parse_polyline(self, text, start) -> Optional[SymbolLine]:
        content = self._extract_sexpr(text, start)
        if not content: return None
        
        from .sexpr import parse
        root = parse(content)
        pts = next((node for node in root.children if node.kind == 'pts'), None)
        if pts is None:
            return None
        points = [(float(node.value()), float(node.value(2))) for node in pts.children if node.kind == 'xy']
            
        if points:
            return SymbolLine(points)
        return None

    def _parse_circle(self, text, start) -> Optional[SymbolCircle]:
        content = self._extract_sexpr(text, start)
        if not content: return None
        
        c_m = re.search(r'\(center\s+([-\d\.]+)\s+([-\d\.]+)\)', content)
        r_m = re.search(r'\(radius\s+([-\d\.]+)\)', content)
        
        if c_m and r_m:
            return SymbolCircle(
                (float(c_m.group(1)), float(c_m.group(2))),
                float(r_m.group(1))
            )
        return None
