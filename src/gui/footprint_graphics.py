"""Read-only silkscreen graphics in the footprint's native coordinates."""
import math

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QPainterPath, QPen, QTransform

from ..sexpr import parse


def _child(node, kind):
    return next((child for child in node.children if child.kind == kind), None)


def _point(node, kind):
    child = _child(node, kind)
    return float(child.value()), float(child.value(2))


def _arc_path(node):
    path = QPainterPath()
    a, c = _point(node, "start"), _point(node, "end")
    if _child(node, "mid") is None:  # Legacy: start is the centre.
        ox, oy = a
        radius = math.dist(a, c)
        start = math.atan2(c[1] - oy, c[0] - ox)
        sweep = math.radians(float(_child(node, "angle").value()))
        path.moveTo(*c)
    else:
        b = _point(node, "mid")
        ax, ay = a; bx, by = b; cx, cy = c
        denominator = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
        path.moveTo(*a)
        if abs(denominator) < 1e-12:
            path.lineTo(*b)
            path.lineTo(*c)
            return path
        aa, bb, cc = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
        ox = (aa * (by - cy) + bb * (cy - ay) + cc * (ay - by)) / denominator
        oy = (aa * (cx - bx) + bb * (ax - cx) + cc * (bx - ax)) / denominator
        start, middle, end = (math.atan2(y - oy, x - ox) for x, y in (a, b, c))
        sweep = (end - start) % (2 * math.pi)
        if (middle - start) % (2 * math.pi) > sweep:
            sweep -= 2 * math.pi
        radius = math.dist(a, (ox, oy))
    path.arcTo(ox - radius, oy - radius, 2 * radius, 2 * radius,
               -math.degrees(start), -math.degrees(sweep))
    return path


def add_silkscreen(scene, content):
    """Return non-interactive front/back silk items, including old KiCad syntax."""
    return add_footprint_graphics(scene, content, {"F.SilkS", "B.SilkS"})


def add_footprint_graphics(scene, content, layers=None):
    """Draw native footprint decorations; attach source spans for review highlights."""
    items = []
    for node in parse(content).children:
        layer = _child(node, "layer")
        if layer is None or (layers is not None and layer.value() not in layers):
            continue
        color = QColor("#eeeeee" if layer.value() == "F.SilkS" else "#e5bc72")
        stroke = _child(node, "stroke")
        width = _child(stroke or node, "width")
        item = None
        try:
            pen = QPen(color, float(width.value()) if width else 0.15)
            if width and float(width.value()) == 0:
                pen.setStyle(Qt.NoPen)
            if node.kind in ("fp_line", "fp_rect"):
                x, y = _point(node, "start")
                ex, ey = _point(node, "end")
                item = (scene.addLine(x, y, ex, ey, pen) if node.kind == "fp_line" else
                        scene.addRect(min(x, ex), min(y, ey), abs(ex - x), abs(ey - y), pen))
            elif node.kind == "fp_circle":
                x, y = _point(node, "center")
                radius = math.dist((x, y), _point(node, "end"))
                item = scene.addEllipse(x - radius, y - radius, 2 * radius, 2 * radius, pen)
            elif node.kind == "fp_arc":
                item = scene.addPath(_arc_path(node), pen)
            elif node.kind in ("fp_poly", "fp_curve"):
                points = [(float(p.value()), float(p.value(2)))
                          for p in _child(node, "pts").children if p.kind == "xy"]
                path = QPainterPath()
                path.moveTo(*points[0])
                if node.kind == "fp_curve" and len(points) == 4:
                    path.cubicTo(*points[1], *points[2], *points[3])
                else:
                    for point in points[1:]:
                        path.lineTo(*point)
                    path.closeSubpath()
                item = scene.addPath(path, pen)
            elif node.kind in ("fp_text", "property"):
                effects = _child(node, "effects")
                hidden = _child(node, "hide")
                if (any(atom[0] == "hide" for atom in node.atoms) or
                        (hidden is not None and hidden.value() == "yes") or
                        (effects and (_child(effects, "hide") is not None or
                                      any(atom[0] == "hide" for atom in effects.atoms)))):
                    continue
                text = node.value(2)
                if not text:
                    continue
                font_node = _child(effects, "font") if effects else None
                size = _point(font_node, "size") if font_node else (1, 1)
                item = scene.addSimpleText(text, QFont("Arial", 10))
                item.setBrush(color)
                bounds = item.boundingRect()
                scale = size[1] / max(bounds.height(), 1)
                transform = QTransform().scale(scale * size[0] / size[1], scale)
                item.setTransform(transform)
                item.setTransformOriginPoint(bounds.center())
                at = _child(node, "at")
                item.setRotation(-float(at.value(3) or 0))
                centre = item.mapToScene(bounds.center())
                item.setPos(float(at.value()) - centre.x(), float(at.value(2)) - centre.y())
            if item is not None:
                fill = _child(node, "fill")
                if fill and fill.value() in ("yes", "solid") and hasattr(item, "setBrush"):
                    item.setBrush(color)
                item.setAcceptedMouseButtons(Qt.NoButton)
                item.setZValue(-1)  # Pads and their double-click targets stay on top.
                item.setData(0, layer.value())
                item.setData(1, node.start)
                items.append(item)
        except (ValueError, AttributeError, IndexError, ZeroDivisionError):
            # Unsupported/malformed decoration must not prevent pad editing.
            if item is not None:
                scene.removeItem(item)
    return items
