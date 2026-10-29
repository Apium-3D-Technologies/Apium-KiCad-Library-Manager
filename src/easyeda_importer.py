from apium_lib.localization import tr
"""Native EasyEDA Standard to KiCad converter; no converter package is required.

The field layout and workflow were studied in the original converter. Conversion,
HTTP access, validation, geometry and KiCad serialization are maintained here.
"""
import json
import logging
import math
from pathlib import Path
import re
import urllib.error
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import threading
import time

from .svg_geometry import svg_paths

API = "https://easyeda.com/api"
STEP_BUCKET = "https://modules.easyeda.com/qAxj6KHrDKw4blvCG8QJPs7Y"
LAYERS = {"1": "F.Cu", "2": "B.Cu", "3": "F.SilkS", "4": "B.SilkS", "5": "F.Paste", "6": "B.Paste", "7": "F.Mask", "8": "B.Mask", "10": "Edge.Cuts", "12": "F.Fab"}


def quoted(value):
    return json.dumps(str(value), ensure_ascii=False)


def number(value):
    return f"{float(value):.6f}".rstrip("0").rstrip(".") or "0"


def mm(value):
    # EasyEDA Standard drawing units are 10 mil (0.254 mm).
    return float(value) * 0.254


def safe_name(value):
    return re.sub(r'[\s<>:"/\\|?*()]', '_', str(value)).strip("._") or "Component"


class EasyEDAClient:
    _cache = OrderedDict()
    _cache_lock = threading.Lock()
    _cache_limit = 8 * 1024 * 1024

    def fetch(self, url):
        # Validation and import often read the same component seconds apart.
        # Cache only public API responses, never models, errors or credentials.
        cacheable = url.startswith(API + '/')
        if cacheable:
            with self._cache_lock:
                item = self._cache.get(url)
                if item is not None and time.monotonic() - item[0] < 120:
                    self._cache.move_to_end(url)
                    return item[1]
        result = self._fetch(url)
        if cacheable and len(result) <= self._cache_limit:
            with self._cache_lock:
                self._cache[url] = (time.monotonic(), result)
                self._cache.move_to_end(url)
                while sum(len(item[1]) for item in self._cache.values()) > self._cache_limit:
                    self._cache.popitem(last=False)
        return result

    def fetch_model(self, url):
        # Optional geometry must not hold up the import for three 30s retries.
        return self._fetch(url, timeout=10, attempts=1)

    def _fetch(self, url, timeout=30, attempts=3):
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ApiumLibraryManager", "Accept": "application/json, */*"})
        for attempt in range(attempts):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == attempts-1: raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == attempts-1: raise
        raise RuntimeError(tr('Download failed'))

    def json(self, suffix):
        data = json.loads(self.fetch(API + suffix))
        if not isinstance(data, dict) or not data.get("success") or "result" not in data:
            raise ValueError(tr('EasyEDA did not return a component'))
        return data["result"]

    def component(self, uuid):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", str(uuid)): raise ValueError(tr('Invalid component identifier'))
        result = self.json("/components/" + uuid)
        if not isinstance(result, dict): raise ValueError(tr('Invalid component data'))
        drawing = result.get("dataStr")
        if isinstance(drawing, str): drawing = json.loads(drawing)
        if not isinstance(drawing, dict) or not isinstance(drawing.get("shape"), list):
            raise ValueError(tr('Missing EasyEDA Standard drawing'))
        return result, drawing


def points_text(points):
    return " ".join(f"(xy {number(x)} {number(y)})" for x,y in points)


class FootprintWriter:
    def __init__(self, result, drawing):
        self.name = safe_name(result.get("title", "Footprint"))
        self.drawing = drawing
        head = drawing.get("head", {})
        self.origin = (float(head.get("x", 0)), float(head.get("y", 0)))
        self.elements, self.models, self.bounds = [], [], []
        self.through_hole = False
        self.pad_count = 0

    def position(self, x, y):
        result = (mm(float(x)-self.origin[0]), mm(float(y)-self.origin[1]))
        self.bounds.append(result)
        return result

    def xy(self, x, y):
        return " ".join(map(number, self.position(x, y)))

    def polyline(self, points, layer, width, filled=False):
        if not layer or len(points) < 2: return
        if filled:
            self.elements.append(f'(fp_poly (pts {points_text(points)}) (stroke (width 0) (type default)) (fill solid) (layer {quoted(layer)}))')
        else:
            for start, end in zip(points, points[1:]):
                self.elements.append(f'(fp_line (start {number(start[0])} {number(start[1])}) (end {number(end[0])} {number(end[1])}) (stroke (width {number(width)}) (type default)) (layer {quoted(layer)}))')

    def pad(self, d):
        shape, x, y, w, h, layer, _, pin, hole, polygon, rotation, _, slot = d[:13]
        w, h, rotation = mm(w), mm(h), float(rotation or 0)
        if w <= 0 or h <= 0: raise ValueError(tr('Pad dimensions must be positive'))
        at = self.position(x, y)
        drill = 2*mm(hole or 0)
        plated = len(d) <= 14 or d[14] != "N"
        kind = ("thru_hole" if plated else "np_thru_hole") if layer == "11" else "smd"
        layers = ('"*.Cu" "*.Mask"' if layer == "11" else ('"B.Cu" "B.Paste" "B.Mask"' if layer == "2" else '"F.Cu" "F.Paste" "F.Mask"'))
        if layer not in {"1", "2", "11"}: raise ValueError(tr('Unsupported electrical pad layer {p0}', p0=layer))
        self.through_hole |= layer == "11"
        self.pad_count += 1
        shape = {"RECT": "rect", "OVAL": "oval", "ELLIPSE": "circle" if abs(w-h) < 1e-6 else "oval", "POLYGON": "custom"}.get(shape)
        if shape is None: raise ValueError(tr('Unsupported pad shape'))
        extras = ""
        if layer == "11":
            if drill <= 0: raise ValueError(tr('Through-hole pads need a drill'))
            slot_size = mm(slot or 0)
            if slot_size > drill:
                sizes = (drill, slot_size) if h > w else (slot_size, drill)
                extras += f' (drill oval {number(sizes[0])} {number(sizes[1])})'
            else: extras += f' (drill {number(drill)})'
        if shape == "custom":
            coords = list(map(float, polygon.split()))
            if len(coords) < 6 or len(coords) % 2: raise ValueError(tr('Invalid polygon pad'))
            # Primitive points are relative to the rotated pad's own coordinates.
            theta = math.radians(rotation)
            nodes = []
            for px,py in zip(coords[::2],coords[1::2]):
                dx,dy = mm(px-float(x)),mm(py-float(y))
                nodes.append((dx*math.cos(theta)-dy*math.sin(theta),dx*math.sin(theta)+dy*math.cos(theta)))
            extras += f' (options (clearance outline) (anchor rect)) (primitives (gr_poly (pts {points_text(nodes)}) (width 0) (fill yes)))'
            w,h = 0.1,0.1
        self.elements.append(f'(pad {quoted(pin)} {kind} {shape} (at {number(at[0])} {number(at[1])} {number(rotation)}) (size {number(w)} {number(h)}) (layers {layers}){extras})')

    def convert(self):
        for entry in self.drawing["shape"]:
            kind, *d = entry.split("~")
            try:
                if kind == "PAD": self.pad(d)
                elif kind == "TRACK":
                    values = list(map(float, d[3].split()))
                    self.polyline([self.position(x,y) for x,y in zip(values[::2],values[1::2])], LAYERS.get(d[1]), mm(d[0]))
                elif kind == "CIRCLE":
                    layer = LAYERS.get(d[4])
                    if layer:
                        center = self.position(d[0],d[1])
                        self.elements.append(f'(fp_circle (center {number(center[0])} {number(center[1])}) (end {number(center[0]+mm(d[2]))} {number(center[1])}) (stroke (width {number(mm(d[3]))}) (type default)) (fill none) (layer {quoted(layer)}))')
                elif kind in {"ARC", "SOLIDREGION"}:
                    layer = ("Edge.Cuts" if len(d)>3 and d[3]=="npth" else LAYERS.get(d[0])) if kind == "SOLIDREGION" else LAYERS.get(d[1])
                    path, width = (d[2],0) if kind == "SOLIDREGION" else (d[3],mm(d[0]))
                    for nodes in svg_paths(path):
                        self.polyline([self.position(x,y) for x,y in nodes],layer,width,kind=="SOLIDREGION" and layer!="Edge.Cuts")
                elif kind == "RECT":
                    x,y,w,h = map(float,d[:4])
                    nodes = [(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]
                    self.polyline([self.position(*p) for p in nodes],LAYERS.get(d[4]),mm(d[7] or 0),not float(d[7] or 0))
                elif kind in {"HOLE", "VIA"}:
                    x,y,r = d[:3]
                    diameter = mm(r)*(2 if kind=="HOLE" else 1)
                    drill = diameter if kind=="HOLE" else 2*mm(d[4])
                    pad_type = "np_thru_hole" if kind=="HOLE" else "thru_hole"
                    self.elements.append(f'(pad "" {pad_type} circle (at {self.xy(x,y)}) (size {number(diameter)} {number(diameter)}) (drill {number(drill)}) (layers "*.Cu" "*.Mask"))')
                    self.through_hole |= kind=="VIA"
                elif kind == "TEXT":
                    height=mm(d[5] or 4)
                    layer=LAYERS.get(d[6],"F.SilkS")
                    self.elements.append(f'(fp_text user {quoted(d[9])} (at {self.xy(d[1],d[2])} {number(d[4] or 0)}) (layer {quoted(layer)}) (effects (font (size {number(height)} {number(height)}) (thickness 0.15))))')
                elif kind == "SVGNODE":
                    self.models.append(json.loads("~".join(d))["attrs"])
                else:
                    raise ValueError(tr('Unsupported footprint element: {p0}', p0=kind))
            except (IndexError, TypeError, ValueError, KeyError) as error:
                raise ValueError(tr('Invalid {p0} footprint element: {p1}', p0=kind, p1=error)) from error
        if not self.pad_count: raise ValueError(tr('Footprint contains no electrical pads'))
        xs,ys=zip(*self.bounds)
        self.elements.insert(0,f'(fp_text reference "REF**" (at 0 {number(min(ys)-2)}) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))')
        self.elements.insert(1,f'(fp_text value {quoted(self.name)} (at 0 {number(max(ys)+2)}) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))')
        return self

    def content(self):
        return f'(footprint {quoted(self.name)} (version 20221018) (generator apium_library_manager) (layer "F.Cu")\n  (attr {"through_hole" if self.through_hole else "smd"})\n  '+"\n  ".join(self.elements)+"\n)\n"


class SymbolWriter:
    def __init__(self, name, footprint, datasheet, lcsc):
        self.name, self.footprint, self.datasheet, self.lcsc = name, footprint, datasheet, lcsc
        self.units, self.attributes = [], {}
        self.reference, self.hide_names, self.hide_numbers = "U", True, True
        self.pin_count = 0

    def add_unit(self, result, drawing, unit):
        head=drawing.get("head",{})
        origin=(float(head.get("x",0)),float(head.get("y",0)))
        attributes=head.get("c_para",{})
        self.attributes.update(attributes)
        package=result.get("packageDetail",{}).get("dataStr",{})
        if isinstance(package,str): package=json.loads(package)
        self.reference=package.get("head",{}).get("c_para",{}).get("pre",attributes.get("pre",self.reference)).replace("?","") or "U"
        elements=[]
        def pos(x,y): return (mm(float(x)-origin[0]),-mm(float(y)-origin[1]))
        def xy(x,y): return " ".join(map(number,pos(x,y)))
        def poly(nodes,filled=False):
            elements.append(f'(polyline (pts {points_text([pos(x,y) for x,y in nodes])}) (stroke (width 0) (type default)) (fill (type {"background" if filled else "none"})))')
        for entry in drawing["shape"]:
            kind,*d=entry.split("~")
            try:
                if kind=="P":
                    pin_mode={"0":"unspecified","1":"input","2":"output","3":"bidirectional","4":"power_in"}.get(d[1],"unspecified")
                    rotation=(float(d[5] or 0)+180)%360
                    # Path section is separated from later pin attributes by ^^.
                    path=next((part for part in d[8].split("^^") if re.match(r"\s*[Mm]", part)), "")
                    paths=svg_paths(path)
                    points=paths[0] if paths else []
                    length=mm(math.dist(points[0],points[-1])) if len(points)>1 else 2.54
                    if len(d[9].split("^^"))>1 and d[9].split("^^")[1]!="0": self.hide_names=False
                    if len(d[17].split("^^"))>1 and d[17].split("^^")[1]!="0": self.hide_numbers=False
                    elements.append(f'(pin {pin_mode} line (at {xy(d[3],d[4])} {number(rotation)}) (length {number(length)}) (name {quoted(d[13])} (effects (font (size 1 1)))) (number {quoted(d[2])} (effects (font (size 1 1)))))')
                    self.pin_count+=1
                elif kind=="R":
                    x,y=float(d[0]),float(d[1])
                    elements.append(f'(rectangle (start {xy(x,y)}) (end {xy(x+float(d[4]),y+float(d[5]))}) (stroke (width 0) (type default)) (fill (type background)))')
                elif kind=="E":
                    if len(d)>3 and abs(float(d[2])-float(d[3]))>1e-6:
                        nodes=[(float(d[0])+float(d[2])*math.cos(i*math.pi/90),float(d[1])+float(d[3])*math.sin(i*math.pi/90)) for i in range(181)]
                        poly(nodes)
                    else:
                        elements.append(f'(circle (center {xy(d[0],d[1])}) (radius {number(mm(d[2]))}) (stroke (width 0) (type default)) (fill (type background)))')
                elif kind in {"PL","PG"}:
                    values=list(map(float,d[0].split()))
                    nodes=list(zip(values[::2],values[1::2]))
                    if kind=="PG" and nodes: nodes.append(nodes[0])
                    poly(nodes,kind=="PG")
                elif kind in {"PT","A","AR"}:
                    path=d[5] if kind=="AR" else d[0]
                    for nodes in svg_paths(path): poly(nodes,kind in {"PT","AR"})
                elif kind=="T":
                    size=mm(float(d[6].replace("pt",""))) if d[6] else 1.27
                    elements.append(f'(text {quoted(d[11])} (at {xy(d[1],d[2])} {number(float(d[3] or 0)*10)}) (effects (font (size {number(size)} {number(size)}))))')
                elif kind in {"N","J"}:
                    logging.debug("Skip non-geometric symbol metadata %s",kind)
                else: raise ValueError(tr('Unsupported symbol element: {p0}', p0=kind))
            except (ValueError,IndexError,KeyError,TypeError) as error:
                raise ValueError(tr('Invalid {p0} symbol element: {p1}', p0=kind, p1=error)) from error
        self.units.append(f'(symbol {quoted(self.name+"_"+str(unit)+"_1")}\n      '+"\n      ".join(elements)+"\n    )")

    def content(self):
        if not self.pin_count: raise ValueError(tr('Symbol contains no pins'))
        props={"Reference":self.reference,"Value":self.name,"Footprint":self.footprint,"Datasheet":self.datasheet,"LCSC":self.lcsc}
        props.update({key:value for key,value in self.attributes.items() if key in {"Resistance","Capacitance","Inductance","Frequency"}})
        properties=[]
        for i,(key,value) in enumerate(props.items()):
            properties.append(f'(property {quoted(key)} {quoted(value)} (id {i}) (at 0 {number(-2.54*i)} 0) (effects (font (size 1.27 1.27))'+(' hide' if i>1 else '')+'))')
        flags=('(pin_names hide) ' if self.hide_names else '')+('(pin_numbers hide) ' if self.hide_numbers else '')
        return '(kicad_symbol_lib (version 20211014) (generator apium_library_manager)\n  '+f'(symbol {quoted(self.name)} {flags}(in_bom yes) (on_board yes)\n    '+"\n    ".join(properties+self.units)+"\n  )\n)\n"


def download_component(lcsc_number, output_dir, client=None):
    """Download and convert mandatory geometry; STEP models are optional."""
    client=client or EasyEDAClient()
    output=Path(output_dir)
    if not re.fullmatch(r"C\d+",lcsc_number,re.I): raise ValueError(tr('Invalid LCSC number'))
    references=client.json("/products/"+lcsc_number.upper()+"/svgs")
    if not isinstance(references,list) or len(references)<2: raise ValueError(tr('Component needs both symbol and footprint data'))
    # Fetch independent drawings together; preserve source ordering for units.
    with ThreadPoolExecutor(max_workers=4) as pool:
        drawings = list(pool.map(client.component, [item['component_uuid'] for item in references]))
    footprint_result,footprint_drawing=drawings[-1]
    fp=FootprintWriter(footprint_result,footprint_drawing).convert()
    head=footprint_drawing.get("head",{})
    datasheet=head.get("c_para",{}).get("link","")
    units=drawings[:-1]
    name=safe_name(units[0][0].get("title",lcsc_number))
    sym=SymbolWriter(name,"temp_footprint:"+fp.name,datasheet,lcsc_number)
    # EasyEDA multi-unit parts start with an aggregate representation.
    selected=units[1:] if len(units)>1 else units
    for i,(result,drawing) in enumerate(selected,1): sym.add_unit(result,drawing,i)
    symbol_text=sym.content()  # Validate all geometry before writing any files.
    fp_dir=output/"temp_footprint.pretty"
    symbol_dir=output/"symbol"
    fp_dir.mkdir(parents=True,exist_ok=True)
    symbol_dir.mkdir(parents=True,exist_ok=True)
    for index,attrs in enumerate(fp.models):
        uuid=str(attrs.get("uuid",""))
        if not re.fullmatch(r"[A-Za-z0-9_-]+",uuid): raise ValueError(tr('Invalid STEP model identifier'))
        try:
            model=getattr(client, 'fetch_model', client.fetch)(STEP_BUCKET+"/"+uuid)
            if b"ISO-10303-21" not in model[:1024]: raise ValueError(tr('Response is not a STEP model'))
            folder=fp_dir/"packages3d"
            folder.mkdir(exist_ok=True)
            model_name = fp.name + ("_"+str(index+1) if index else "") + ".step"
            (folder/model_name).write_bytes(model)
            origin=list(map(float,str(attrs.get("c_origin","0,0")).split(',')))
            rotation=list(map(float,str(attrs.get("c_rotation","0,0,0")).split(',')))
            offset=(mm(origin[0]-fp.origin[0]),-mm(origin[1]-fp.origin[1]),mm(attrs.get("z",0)))
            fp.elements.append(f'(model {quoted("packages3d/"+model_name)} (offset (xyz {" ".join(map(number,offset))})) (scale (xyz 1 1 1)) (rotate (xyz {" ".join(number(-v) for v in rotation)})))')
        except (urllib.error.URLError,TimeoutError,ValueError) as error:
            logging.warning("STEP model unavailable for %s: %s",lcsc_number,error)
    (symbol_dir/"temp_symbol.kicad_sym").write_text(symbol_text,encoding="utf-8")
    (fp_dir/(fp.name+".kicad_mod")).write_text(fp.content(),encoding="utf-8")
    return True


def import_component(lcsc_number, output_dir):
    try:
        return download_component(lcsc_number,output_dir)
    except Exception:
        logging.exception("Could not import %s from EasyEDA",lcsc_number)
        return False


def extract_value_from_symbol(symbol_file):
    if not Path(symbol_file).exists(): return None
    content=Path(symbol_file).read_text(encoding="utf-8")
    for key in ("Resistance","Capacitance","Inductance","Frequency"):
        match=re.search(r'\(property\s+"'+key+r'"\s+"([^"\\]*(?:\\.[^"\\]*)*)"',content)
        if match: return json.loads('"'+match.group(1)+'"')
    return None
