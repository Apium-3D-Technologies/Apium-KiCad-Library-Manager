"""Offline importer checks using EasyEDA Standard records and a fake HTTP client."""
from pathlib import Path
import sys
import tempfile
import unittest
import json
import io
from unittest.mock import patch

from apium_lib.easyeda_importer import download_component, FootprintWriter, SymbolWriter, EasyEDAClient, API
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
    def test_independent_drawings_download_concurrently_in_source_order(self):
        import threading
        barrier = threading.Barrier(2)
        class ConcurrentClient(FakeClient):
            def component(self, uuid):
                barrier.wait(timeout=3)
                return super().component(uuid)
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(download_component('C1234', folder, ConcurrentClient()))
            self.assertIn('(pin input', (Path(folder)/'symbol/temp_symbol.kicad_sym').read_text())

    def test_metadata_cache_has_a_byte_budget(self):
        EasyEDAClient._cache.clear()
        with patch.object(EasyEDAClient, '_cache_limit', 64), \
             patch.object(EasyEDAClient, '_fetch', return_value=b'x'*32) as fetch:
            for suffix in ('one', 'two', 'three', 'one'):
                EasyEDAClient().fetch(API + '/' + suffix)
            self.assertEqual(fetch.call_count, 4)
            self.assertLessEqual(sum(len(item[1]) for item in EasyEDAClient._cache.values()), 64)
        EasyEDAClient._cache.clear()

    def test_reference_import_does_not_download_unused_target_geometry(self):
        from apium_lib import config
        from apium_lib.part_processor import process_part
        import os
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'Test.pretty').mkdir()
            (root/'Test.kicad_sym').write_text('(kicad_symbol_lib)')
            library = config.LibraryPaths.discover(root)
            temp = root/'download'
            def download(number, output):
                (output/'symbol').mkdir(parents=True)
                (output/'symbol/temp_symbol.kicad_sym').write_text('(kicad_symbol_lib)')
                return True
            with config.library_scope(library), patch.dict(os.environ, {'APIUM_MANAGER_STATE_ROOT': str(root/'state')}), \
                 patch('apium_lib.part_processor.import_component', side_effect=download) as fetch, \
                 patch('apium_lib.part_processor.copy_footprint', return_value='Test:New'), \
                 patch('apium_lib.part_processor.merge_symbol_into_library', return_value=True), \
                 patch('apium_lib.part_processor.copy_3d_model', return_value=False):
                success, _ = process_part('C1234', temp, ref_symbol='C5678', ref_footprint='C5678',
                                          part_info={'mpn': 'New'}, value_override='New')
                self.assertTrue(success)
                self.assertEqual([call.args[0] for call in fetch.call_args_list], ['C5678'])

    def test_public_metadata_is_reused_but_models_are_not_cached(self):
        EasyEDAClient._cache.clear()
        calls = []
        def response(request, **kwargs):
            calls.append((request.full_url, kwargs))
            return io.BytesIO(b'{"success":true,"result":[]}')
        with patch('apium_lib.easyeda_importer.urllib.request.urlopen', side_effect=response):
            EasyEDAClient().fetch(API + '/products/C1234/svgs')
            EasyEDAClient().fetch(API + '/products/C1234/svgs')
            EasyEDAClient().fetch_model('https://modules.easyeda.com/model')
            EasyEDAClient().fetch_model('https://modules.easyeda.com/model')
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[-1][1]['timeout'], 10)
        EasyEDAClient._cache.clear()

    def test_expired_metadata_is_refetched(self):
        EasyEDAClient._cache.clear()
        with patch('apium_lib.easyeda_importer.time.monotonic', return_value=0), \
             patch.object(EasyEDAClient, '_fetch', return_value=b'old'):
            EasyEDAClient().fetch(API + '/test')
        with patch('apium_lib.easyeda_importer.time.monotonic', return_value=121), \
             patch.object(EasyEDAClient, '_fetch', return_value=b'new') as fetch:
            self.assertEqual(EasyEDAClient().fetch(API + '/test'), b'new')
            fetch.assert_called_once()
        EasyEDAClient._cache.clear()

    def test_optional_model_failure_is_not_retried(self):
        import urllib.error
        with patch('apium_lib.easyeda_importer.urllib.request.urlopen', side_effect=urllib.error.URLError('offline')) as fetch:
            with self.assertRaises(urllib.error.URLError):
                EasyEDAClient().fetch_model('https://modules.easyeda.com/model')
            fetch.assert_called_once()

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
