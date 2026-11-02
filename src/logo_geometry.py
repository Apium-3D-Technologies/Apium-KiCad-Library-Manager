"""Bounded image import, immutable normalized contours and native logo footprints."""
from dataclasses import dataclass, asdict
from functools import lru_cache
import hashlib
import io
import json
import math
from pathlib import Path
import re
import uuid
import unicodedata
import xml.etree.ElementTree as ET

import numpy as np
from contourpy import contour_generator
from shapely import Polygon, MultiPolygon, constrained_delaunay_triangles, union_all
from shapely.affinity import translate, scale
from PyQt5.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt, QRectF
from PyQt5.QtGui import QImage, QImageReader, QPainter
from PyQt5.QtSvg import QSvgRenderer

from .sexpr import quoted

DEFAULT_SIZES = (3, 5, 7.5, 10, 15, 20, 25, 30)
MODES = {"SilkS": ("SilkS",), "Cu": ("Cu",), "CuMask": ("Cu", "Mask"), "Mask": ("Mask",)}
SUPPORTED = {".svg", ".png", ".jpg", ".jpeg", ".dxf", ".bmp"}
QUALITY = {"draft": (1024, 0.0005), "normal": (2048, 0.0002), "fine": (4096, 0.00005)}


class LogoError(ValueError):
    def __str__(self):
        from .localization import tr
        return tr(super().__str__())


class LogoCancelled(LogoError):
    pass


def checkpoint(cancel):
    if cancel and cancel():
        raise LogoCancelled("Logo operation cancelled.")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


@dataclass(frozen=True)
class LogoRecipe:
    mode: str = "auto"
    threshold: int = 128
    invert: bool = False
    crop: bool = True
    quality: str = "normal"
    version: int = 1

    def validate(self):
        if (self.version != 1 or self.mode not in ("auto", "brightness", "alpha") or
                self.quality not in QUALITY or type(self.threshold) is not int or not 1 <= self.threshold <= 254 or
                type(self.crop) is not bool or type(self.invert) is not bool):
            raise LogoError("Invalid logo conversion settings.")


@dataclass(frozen=True)
class ConvertedLogo:
    source: bytes
    suffix: str
    recipe: LogoRecipe
    geometry: bytes
    preview: bytes
    original: QImage
    warnings: tuple
    resolution: tuple
    original_name: str = ""


def _svg(data, resolution, cancel):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise LogoError("Invalid SVG image.") from error
    text_warning = False
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in {"filter", "mask", "clipPath", "foreignObject", "script", "animate", "animateTransform"}:
            raise LogoError("SVG contains unsupported effects. Convert text and effects to paths first.")
        text_warning |= tag in {"text", "tspan"}
        if tag == "style" and ("@import" in (node.text or "") or any(
                not reference.strip(" '\"").startswith("#") for reference in re.findall(r"url\(([^)]*)\)", node.text or ""))):
            raise LogoError("External image references are not supported. Embed the image first.")
        for key, value in node.attrib.items():
            if key.rsplit("}", 1)[-1] == "href" and not value.startswith(("#", "data:")):
                raise LogoError("External image references are not supported. Embed the image first.")
            if any(not reference.strip(" '\"").startswith("#") for reference in re.findall(r"url\(([^)]*)\)", value)):
                raise LogoError("External image references are not supported. Embed the image first.")
    checkpoint(cancel)
    renderer = QSvgRenderer(QByteArray(data))
    if not renderer.isValid():
        raise LogoError("Invalid SVG image.")
    bounds = renderer.viewBoxF()
    if bounds.isEmpty():
        raise LogoError("Logo image is empty.")
    factor = resolution / max(bounds.width(), bounds.height())
    size = QSize(max(1, round(bounds.width() * factor)), max(1, round(bounds.height() * factor)))
    image = QImage(size, QImage.Format_RGBA8888)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    try:
        renderer.render(painter, QRectF(0, 0, size.width(), size.height()))
    finally:
        painter.end()
    return image, (["Text uses installed fonts. Verify the preview before saving."] if text_warning else [])


def _dxf(data, cancel):
    import ezdxf
    from ezdxf.entities import DXFGraphic
    from ezdxf.addons.drawing import Frontend, RenderContext, svg, layout, config
    try:
        if data.startswith(b"AutoCAD Binary DXF"):
            from ezdxf.document import Drawing
            from ezdxf.lldxf.tagger import binary_tags_loader
            document = Drawing.load(binary_tags_loader(data, errors="strict"))
        else:
            from ezdxf.filemanagement import dxf_stream_info
            info = dxf_stream_info(io.StringIO(data.decode("utf-8-sig", errors="ignore"), newline=None))
            document = ezdxf.read(io.StringIO(data.decode(info.encoding, errors="strict"), newline=None))
    except (ValueError, UnicodeError, ezdxf.DXFError) as error:
        raise LogoError("Invalid DXF image. Save a standalone text DXF file first.") from error
    allowed = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "HATCH",
               "SOLID", "TRACE", "INSERT", "TEXT", "MTEXT", "ATTRIB", "ATTDEF", "SEQEND", "VERTEX"}
    text_warning = False
    for entity in document.entitydb.values():
        checkpoint(cancel)
        kind = entity.dxftype()
        if isinstance(entity, DXFGraphic) and kind not in allowed:
            raise LogoError("DXF contains unsupported or 3D entities. Export a standalone 2D logo first.")
        if kind == "INSERT" and entity.block() and entity.block().block.dxf.flags & 12:
            raise LogoError("External DXF references are not supported.")
        if isinstance(entity, DXFGraphic):
            for key in ("start", "end", "center", "insert", "location", "elevation"):
                point = entity.dxf.get(key) if entity.dxf.hasattr(key) else None
                if point is not None and hasattr(point, "z") and abs(point.z) > 1e-9:
                    raise LogoError("DXF contains unsupported or 3D entities. Export a standalone 2D logo first.")
                if key == "elevation" and isinstance(point, (int, float)) and abs(point) > 1e-9:
                    raise LogoError("DXF contains unsupported or 3D entities. Export a standalone 2D logo first.")
        text_warning |= kind in ("TEXT", "MTEXT", "ATTRIB")
    backend = svg.SVGBackend()
    settings = config.Configuration(color_policy=config.ColorPolicy.BLACK,
                                    background_policy=config.BackgroundPolicy.WHITE)
    frontend = Frontend(RenderContext(document), backend, config=settings)
    def keep(entity):
        checkpoint(cancel)
        return True
    frontend.draw_layout(document.modelspace(), finalize=True, filter_func=keep)
    if not backend.player().bbox().has_data:
        raise LogoError("DXF contains no visible 2D logo geometry.")
    output = backend.get_string(layout.Page(0, 0)).encode("utf-8")
    return output, (["Text uses installed fonts. Verify the preview before saving."] if text_warning else [])


def png_bytes(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise LogoError("Could not encode logo preview.")
    return bytes(data)


@lru_cache(maxsize=8)
def load_geometry(data):
    try:
        value = json.loads(data)
        if value["version"] != 1 or not 0 < value["width"] <= 1 or not 0 < value["height"] <= 1:
            raise ValueError()
        shape = MultiPolygon([Polygon(p["outer"], p["holes"]) for p in value["polygons"]])
        if shape.is_empty or not shape.is_valid or not all(math.isfinite(c) for c in shape.bounds):
            raise ValueError()
        return shape, value
    except (KeyError, TypeError, ValueError, ArithmeticError) as error:
        raise LogoError("Stored logo contours are invalid.") from error


def convert_logo(path, recipe=LogoRecipe(), cancel=None):
    recipe.validate()
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED:
        raise LogoError("Unsupported logo image format.")
    if path.stat().st_size > 32 * 1024 * 1024:
        raise LogoError("Logo source exceeds the 32 MB import limit.")
    source = path.read_bytes()
    checkpoint(cancel)
    resolution, tolerance = QUALITY[recipe.quality]
    warnings = []
    if path.suffix.lower() in (".svg", ".dxf"):
        data = source
        if path.suffix.lower() == ".dxf":
            data, warnings = _dxf(data, cancel)
        image, svg_warnings = _svg(data, resolution, cancel)
        warnings.extend(svg_warnings)
    else:
        buffer = QBuffer()
        buffer.setData(QByteArray(source))
        buffer.open(QIODevice.ReadOnly)
        format_name = "jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else path.suffix.lower()[1:]
        reader = QImageReader(buffer, QByteArray(format_name.encode("ascii")))
        reader.setAutoDetectImageFormat(False)
        reader.setAutoTransform(True)
        size = reader.size()
        if not size.isValid():
            raise LogoError("Could not decode logo image.")
        if size.width() * size.height() > 32_000_000:
            raise LogoError("Logo image exceeds the 32 megapixel import limit.")
        if max(size.width(), size.height()) > resolution:
            reader.setScaledSize(size.scaled(resolution, resolution, Qt.KeepAspectRatio))
            warnings.append("The image was downsampled to the selected quality. Verify small details.")
        image = reader.read()
        if image.isNull():
            raise LogoError("Could not decode logo image.")
    original = image.copy()
    image = image.convertToFormat(QImage.Format_RGBA8888)
    array = np.frombuffer(image.bits().asstring(image.byteCount()), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())
    rgba = array[:, :image.width() * 4].reshape(image.height(), image.width(), 4)
    alpha = rgba[:, :, 3].astype(np.float32) / 255
    light = rgba[:, :, :3].astype(np.float32) @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    brightness = light * alpha + 255 * (1 - alpha)
    mode = recipe.mode
    if mode == "auto":
        mode = "alpha" if (np.any(alpha < 1) and not np.any(brightness < recipe.threshold)) else "brightness"
    mask = alpha * 255 >= recipe.threshold if mode == "alpha" else brightness < recipe.threshold
    if recipe.invert:
        mask = ~mask
    if not mask.any():
        raise LogoError("No logo foreground found. Adjust threshold, alpha mode or inversion.")
    checkpoint(cancel)
    if recipe.crop:
        ys, xs = np.nonzero(mask)
        mask = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    height, width = mask.shape
    factor = max(width, height)
    padded = np.pad(mask.astype(np.uint8), 1)
    generator = contour_generator(z=padded, name="serial", fill_type="OuterOffset")
    coordinates, offsets = generator.filled(0.5, 1.5)
    polygons = []
    for points, rings in zip(coordinates, offsets):
        checkpoint(cancel)
        boundaries = [(points[a:b] - (0.5 + width / 2, 0.5 + height / 2)) / factor for a, b in zip(rings[:-1], rings[1:])]
        polygon = Polygon(boundaries[0], boundaries[1:])
        if not polygon.is_valid:
            raise LogoError("Image contours could not be converted without changing the shape.")
        polygons.append(polygon)
    shape = union_all(polygons).simplify(tolerance, preserve_topology=True)
    if shape.is_empty or not shape.is_valid:
        raise LogoError("Image contours could not be converted without changing the shape.")
    parts = list(shape.geoms) if shape.geom_type == "MultiPolygon" else [shape]
    parts.sort(key=lambda p: (p.bounds, p.area))
    geometry = json_bytes({"version": 1, "width": width / factor, "height": height / factor,
                           "polygons": [{"outer": list(p.exterior.coords), "holes": [list(r.coords) for r in p.interiors]} for p in parts],
                           "resolution": [width, height], "tolerance": tolerance})
    if sum(len(p.exterior.coords) + sum(len(r.coords) for r in p.interiors) for p in parts) > 100_000:
        raise LogoError("Logo has too many contour points. Use a simpler image or lower quality.")
    # Cache a stable visual record of the converted motif, independent of fonts.
    pixels = np.where(mask, 0, 255).astype(np.uint8)
    preview = QImage(pixels.data, width, height, pixels.strides[0], QImage.Format_Grayscale8).copy()
    preview = preview.scaled(512, 512, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    checkpoint(cancel)
    return ConvertedLogo(source, path.suffix.lower(), recipe, geometry, png_bytes(preview), original,
                         tuple(dict.fromkeys(warnings)), (width, height), path.name)


def number(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") or "0"


def size_text(value):
    return f"{value:.3f}".rstrip("0").rstrip(".")


def logo_name(value):
    value = unicodedata.normalize("NFC", value.strip())
    clean = re.sub(r'[^\w.-]+', "_", value, flags=re.UNICODE).strip("_.")[:80]
    if not clean:
        raise LogoError("Enter a logo name containing letters or numbers.")
    return clean


def normalize_sizes(values):
    sizes = sorted({round(float(v), 3) for v in values})
    if not sizes or any(not math.isfinite(v) or not 0 < v <= 1000 for v in sizes):
        raise LogoError("Logo sizes must be between 0.001 and 1000 mm.")
    return sizes


def footprint_name(name, geometry, size, side, mode):
    _, info = load_geometry(geometry)
    if side not in ("F", "B") or mode not in MODES:
        raise LogoError("Invalid logo layer variant.")
    normalize_sizes([size])
    if min(round(info["width"] * size, 3), round(info["height"] * size, 3)) < .001:
        raise LogoError("This size is too small for the motif. Choose a larger size.")
    return f"Logo_{logo_name(name)}_{size_text(info['width'] * size)}x{size_text(info['height'] * size)}mm_{side}_{mode}"


def footprint_content(name, geometry, size, side, mode, family_id, description="", keywords="", cancel=None):
    shape, info = load_geometry(geometry)
    filename = footprint_name(name, geometry, size, side, mode)
    shape = scale(shape, xfact=-size if side == "B" else size, yfact=size, origin=(0, 0))
    triangles = constrained_delaunay_triangles(shape)
    if len(triangles.geoms) > 100_000:
        raise LogoError("Logo has too many contour points. Use a simpler image or lower quality.")
    pieces = []
    for triangle in triangles.geoms:
        # Canonical orientation/start point gives repeatable output and shared edges.
        points = [(round(x, 6), round(y, 6)) for x, y in list(triangle.exterior.coords)[:-1]]
        if len(set(points)) < 3 or Polygon(points).area == 0:
            raise LogoError("This size is too small for the motif. Choose a larger size.")
        start = min(range(len(points)), key=lambda i: points[i])
        points = points[start:] + points[:start]
        pieces.append(points)
    pieces.sort()
    elements = []
    for layer in MODES[mode]:
        for index, points in enumerate(pieces):
            checkpoint(cancel)
            identity = uuid.uuid5(uuid.UUID(family_id), f"{filename}/{layer}/{index}")
            pts = " ".join(f"(xy {number(x)} {number(y)})" for x, y in points)
            elements.append(f'(fp_poly (pts {pts}) (stroke (width 0) (type solid)) (fill solid) (layer "{side}.{layer}") (uuid "{identity}"))')
    tags = f"Logo {name} {size_text(size)}mm {side} {mode} {keywords} apium-logo-family:{family_id}".strip()
    effects = '(effects (font (size 1 1) (thickness 0.15)) hide)'
    return (f'(footprint {quoted(filename)} (version 20221018) (generator apium_library_manager) (layer "F.Cu")\n'
            f'  (descr {quoted(description or "PCB Logo " + name)}) (tags {quoted(tags)})\n'
            '  (attr board_only exclude_from_pos_files exclude_from_bom)\n'
            f'  (fp_text reference "REF**" (at 0 0) (layer "F.SilkS") {effects})\n'
            f'  (fp_text value {quoted(filename)} (at 0 0) (layer "F.Fab") {effects})\n  ' +
            "\n  ".join(elements) + "\n)\n")
