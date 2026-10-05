"""Small SVG path reader for EasyEDA drawings; curves are flattened to polylines."""
from apium_lib.localization import tr
import math
import re


def arc_points(start, rx, ry, rotation, large, sweep, end):
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry or start == end:
        return [end]
    phi = math.radians(rotation)
    c, s = math.cos(phi), math.sin(phi)
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    x, y = c * dx + s * dy, -s * dx + c * dy
    scale = math.sqrt(max(1, x*x/(rx*rx) + y*y/(ry*ry)))
    rx, ry = rx * scale, ry * scale
    divisor = rx*rx*y*y + ry*ry*x*x
    factor = (-1 if bool(large) == bool(sweep) else 1) * math.sqrt(max(0, (rx*rx*ry*ry - divisor) / divisor)) if divisor else 0
    cxp, cyp = factor * rx * y / ry, -factor * ry * x / rx
    cx, cy = c*cxp - s*cyp + (start[0]+end[0])/2, s*cxp + c*cyp + (start[1]+end[1])/2
    angle = math.atan2((y-cyp)/ry, (x-cxp)/rx)
    finish = math.atan2((-y-cyp)/ry, (-x-cxp)/rx)
    delta = (finish-angle) % (2*math.pi)
    if not sweep: delta -= 2*math.pi
    count = max(8, math.ceil(abs(delta) / math.radians(2)))
    return [(cx + rx*math.cos(angle+delta*i/count)*c - ry*math.sin(angle+delta*i/count)*s,
             cy + rx*math.cos(angle+delta*i/count)*s + ry*math.sin(angle+delta*i/count)*c)
            for i in range(1, count+1)]


def svg_paths(path):
    tokens = re.findall(r"[A-Za-z]|[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?", path)
    paths, points = [], []
    current, start, control, previous = (0., 0.), (0., 0.), None, ""
    i, command = 0, None
    counts = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        if not command: raise ValueError(tr('SVG path requires a command'))
        kind, relative = command.upper(), command.islower()
        if kind == "Z":
            if points and points[-1] != start: points.append(start)
            current, control, previous, command = start, None, kind, None
            continue
        if kind not in counts: raise ValueError(tr('Unsupported SVG command: {p0}', p0=command))
        count = counts[kind]
        values = list(map(float, tokens[i:i+count]))
        if len(values) != count: raise ValueError(tr('Incomplete SVG coordinates'))
        i += count
        def pt(x, y): return (x+current[0], y+current[1]) if relative else (x, y)
        old = current
        if kind == "M":
            if points: paths.append(points)
            current = start = pt(*values)
            points = [current]
            command = "l" if relative else "L"
        elif kind in {"L", "H", "V"}:
            current = pt(*values) if kind == "L" else ((values[0]+old[0] if relative else values[0], old[1]) if kind == "H" else (old[0], values[0]+old[1] if relative else values[0]))
            points.append(current)
        elif kind == "A":
            current = pt(values[5], values[6])
            points.extend(arc_points(old, *values[:5], current))
        else:
            if kind in {"C", "S"}:
                first = pt(*values[:2]) if kind == "C" else ((2*old[0]-control[0], 2*old[1]-control[1]) if control and previous in {"C", "S"} else old)
                second = pt(*values[-4:-2])
                current = pt(*values[-2:])
                for step in range(1, 33):
                    t = step/32
                    points.append(tuple((1-t)**3*old[k]+3*(1-t)**2*t*first[k]+3*(1-t)*t*t*second[k]+t**3*current[k] for k in (0,1)))
                control = second
            else:
                first = pt(*values[:2]) if kind == "Q" else ((2*old[0]-control[0],2*old[1]-control[1]) if control and previous in {"Q","T"} else old)
                current = pt(*values[-2:])
                for step in range(1,33):
                    t = step/32
                    points.append(tuple((1-t)**2*old[k]+2*(1-t)*t*first[k]+t*t*current[k] for k in (0,1)))
                control = first
        if kind not in {"C", "S", "Q", "T"}: control = None
        previous = kind
    if points: paths.append(points)
    return paths
