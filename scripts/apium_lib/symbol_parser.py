import re
from dataclasses import dataclass, field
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
                
        return data

    def _extract_sexpr(self, text, start):
        """Helper to extract balanced parenthesis block."""
        parens = 0
        end = -1
        for i in range(start, len(text)):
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
        if not content: return None
        
        # Extract at
        at_m = re.search(r'\(at\s+([-\d\.]+)\s+([-\d\.]+)\s+([-\d\.]+)\)', content)
        x, y, r = 0.0, 0.0, 0.0
        if at_m:
            x, y, r = float(at_m.group(1)), float(at_m.group(2)), float(at_m.group(3))
            
        # Extract length
        len_m = re.search(r'\(length\s+([-\d\.]+)\)', content)
        length = float(len_m.group(1)) if len_m else 2.54
        
        # Extract name
        name_m = re.search(r'\(name\s+"([^"]*)"', content)
        name = name_m.group(1) if name_m else "?"
        
        # Extract number
        num_m = re.search(r'\(number\s+"([^"]+)"', content)
        num = num_m.group(1) if num_m else "?"
        
        # Type
        # (pin TYPE SHAPE ...) -> 2nd token
        tokens = content.split()
        ptype = tokens[1] if len(tokens) > 1 else "passive"
        
        return SymbolPin(num, name, x, y, r, length, "", ptype)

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
        
        # (pts (xy X Y) (xy X Y) ...)
        pts_m = re.search(r'\(pts\s+(.*?)\)(?:\s+\(stroke|\))', content, re.DOTALL) # Capture content inside pts
        if not pts_m: return None
        
        points = []
        for xy in re.finditer(r'\(xy\s+([-\d\.]+)\s+([-\d\.]+)\)', pts_m.group(1)):
            points.append((float(xy.group(1)), float(xy.group(2))))
            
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
