"""Offline importer checks using EasyEDA Standard records and a fake HTTP client."""
from pathlib import Path
import sys
import tempfile
import unittest
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from apium_lib.easyeda_importer import download_component, FootprintWriter, SymbolWriter
from apium_lib.svg_geometry import svg_paths
from apium_lib.symbol_parser import SymbolParser
from apium_lib.footprint_parser import FootprintParser
from apium_lib.footprint_validator import validate_footprint


def drawing(shapes):return {"head":{"x":0,"y":0,"c_para":{"pre":"U?"}},"shape":shapes}

def pin():
    fields=[""]*25
    for index,value in {1:"1",2:"1",3:"0",4:"0",5:"180",8:"0^^M 0 0 h-10",9:"0^^1",13:'DATA',17:"0^^1"}.items():fields[index]=value
    return "P~"+"~".join(fields)

PAD="PAD~RECT~0~0~4~2~1~~1~0~~0~id~0~~Y"
MODEL='SVGNODE~'+json.dumps({"attrs":{"uuid":"model","c_origin":"0,0","c_rotation":"0,0,0","z":"1"}})

class FakeClient:
    def json(self,path):return [{"component_uuid":"symbol"},{"component_uuid":"footprint"}]
    def component(self,uuid):
        return ({"title":"Example"},drawing([pin()])) if uuid=="symbol" else ({"title":"Package"},drawing([PAD,MODEL]))
    def fetch(self,url):return b"ISO-10303-21;\nEND-ISO-10303-21;"

class ImporterTests(unittest.TestCase):
    def test_validator_uses_native_client_and_pad_number_field(self):
        self.assertTrue(validate_footprint("C1234", FakeClient())["valid"])
        class Unnamed(FakeClient):
            def component(self, uuid):
                return {}, drawing([PAD.replace("~1~0~~0~id", "~~0~~0~id")])
        result = validate_footprint("C1234", Unnamed())
        self.assertEqual(result["empty_pads"], 1)
        self.assertFalse(result["valid"])
        self.assertTrue(result["geometry_available"])

    def test_validator_reports_unavailable_geometry(self):
        class Missing(FakeClient):
            def json(self, path): return []
        result = validate_footprint("C1234", Missing())
        self.assertFalse(result["valid"])
        self.assertFalse(result["geometry_available"])

    def test_download_creates_parseable_symbol_footprint_and_step(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(download_component("C1234",folder,FakeClient()))
            symbol=SymbolParser((Path(folder)/"symbol/temp_symbol.kicad_sym").read_text()).parse()
            self.assertEqual([(p.number,p.name,p.type,p.length) for p in symbol.pins],[("1","DATA","input",2.54)])
            fp=Path(folder)/"temp_footprint.pretty/Package.kicad_mod"
            pads=FootprintParser(fp).get_pads()
            self.assertEqual(pads[0].size,(1.016,0.508))
            self.assertIn("(generator apium_library_manager)",fp.read_text())
            self.assertTrue((Path(folder)/"temp_footprint.pretty/packages3d/Package.step").exists())

    def test_multiple_models_have_distinct_files_and_references(self):
        class Multi(FakeClient):
            def component(self,uuid):
                result,data=super().component(uuid)
                if uuid=="footprint":data["shape"].append(MODEL)
                return result,data
        with tempfile.TemporaryDirectory() as folder:
            download_component("C1234",folder,Multi())
            fp=Path(folder)/"temp_footprint.pretty/Package.kicad_mod"
            self.assertIn("Package_2.step",fp.read_text())
            self.assertEqual(len(list(Path(folder).rglob("*.step"))),2)

    def test_polygon_pads_holes_and_bottom_layer(self):
        polygon="PAD~POLYGON~0~0~4~2~2~~2~0~-2 -1 2 -1 2 1 -2 1~90~id~0~~Y"
        writer=FootprintWriter({"title":"Polygon"},drawing([polygon,"HOLE~10~0~2"]))
        content=writer.convert().content()
        self.assertIn('"B.Cu" "B.Paste" "B.Mask"',content)
        self.assertIn("(options (clearance outline) (anchor rect))",content)
        self.assertIn('(pad "" np_thru_hole circle',content)
        self.assertIn("(drill 1.016)",content)

    def test_missing_geometry_and_unknown_pad_shape_fail(self):
        with self.assertRaises(ValueError):FootprintWriter({"title":"Empty"},drawing([])).convert()
        with self.assertRaises(ValueError):FootprintWriter({"title":"Bad"},drawing([PAD.replace("RECT","UNKNOWN")])).convert()
        with self.assertRaises(ValueError):SymbolWriter("Name","FP","","C1").content()

    def test_svg_paths_handle_relative_lines_curves_and_arcs(self):
        paths=svg_paths("M0 0 h10 v10 l-10 0 z M20 20 Q25 30 30 20 A5 5 0 0 1 40 20")
        self.assertEqual(paths[0],[(0,0),(10,0),(10,10),(0,10),(0,0)])
        self.assertAlmostEqual(paths[1][-1][0],40)
        self.assertAlmostEqual(paths[1][-1][1],20)
        self.assertGreater(len(paths[1]),40)

    def test_incomplete_paths_fail_instead_of_silent_truncation(self):
        with self.assertRaises(ValueError):svg_paths("M0 0 L10")

if __name__=="__main__":unittest.main()
