"""Electrical search, lossless keyword refresh and cache invalidation."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import io
import os
import runpy

from apium_lib import search, sexpr
from apium_lib.semantic_merge import merge_file


def record(name='Part', **props):
    return {'name': name, 'mpn': props.get('MPN', name), 'lcsc': search.lcsc_number(props), 'properties': props}


def document(props, name='Part'):
    return sexpr.set_properties(f'(kicad_symbol_lib (symbol "{name}" (future_field "keep")))', name, props)


class SearchTests(unittest.TestCase):
    def test_equivalent_quantities(self):
        groups = [
            ['10Ω', '10Ω', '10Ohm', '10ohm', '10O', '10 ohms'],
            ['4k7', '4.7kΩ', '4700O'], ['4R7', '4,7ohm'], ['0R', '0Ω'],
            ['100nF', '0.1uF', '0.1µF', '0.1μF', '100000pF'],
            ['1mH', '1000uH', '1000µH', '1000μH', '1000000nH', '0.001H'],
            ['0.01H', '10mH'], ['1000mV', '1V'], ['1000mA', '1A'],
            ['1000kHz', '1MHz'], ['250mW', '0.25W'], ['10MO', '10megaohm'],
            ['10mO', '10milliohm'],
        ]
        for group in groups:
            expected = search.quantities(group[0])
            self.assertTrue(expected, group)
            for term in group:
                with self.subTest(term=term):
                    self.assertEqual(search.quantities(term), expected)
                    self.assertTrue(search.search_symbols([record(Value=group[0])], term))

    def test_dimensions_and_prefix_case_are_not_conflated(self):
        parts = [record('mega', Value='10MO'), record('milli', Value='10mO'),
                 record('inductor', Value='1mH'), record('capacitor', Value='1mF')]
        for part in parts:
            part['properties']['ki_keywords'] = search.keywords(part['properties'])
        for term, name in [('10MO', 'mega'), ('10mO', 'milli'), ('1mH', 'inductor'), ('1mF', 'capacitor')]:
            self.assertEqual([p['name'] for p in search.search_symbols(parts, term)], [name])
        self.assertFalse(search.quantities('0603 HC-MX3.0-2*1A C3294370'))

    def test_multi_field_and_search_literal_punctuation_and_ranking(self):
        parts = [record('z', MPN='HC-MX3.0-2*1A', LCSC='C3294370', Manufacturer='HCTL'),
                 record('a', MPN='HC-MX3.0-2*1A-other', Manufacturer='HCTL'),
                 record('b', Value='10µF', Manufacturer='Murata', Package='0603')]
        for term in ('C3294370', 'HC-MX3.0-2*1A', 'HC-MX3', 'hctl HC-MX3'):
            self.assertEqual(search.search_symbols(parts, term)[0]['name'], 'z' if term != 'HC-MX3' and term != 'hctl HC-MX3' else 'a')
        self.assertEqual(search.search_symbols(parts, 'murata 10000nF 0603')[0]['name'], 'b')
        self.assertFalse(search.search_symbols(parts, 'murata 10uF 0805'))

    def test_keywords_update_keep_manual_terms_and_are_idempotent(self):
        old = {'LCSC': 'C123', 'MPN': 'Old', 'Value': '1mH', 'Manufacturer': 'Maker', 'Search': 'custom'}
        old['ki_keywords'] = search.keywords(old, extras=['inductor', 'coil'])
        new = {**old, 'LCSC': 'C456', 'MPN': 'New', 'Value': '2mH'}
        new['ki_keywords'] = search.keywords(new, old)
        self.assertNotIn('C123', new['ki_keywords'].split())
        self.assertNotIn('Old', new['ki_keywords'].split())
        for term in ('C456', 'New', 'Maker', 'custom', 'inductor', 'coil', '2000uH'):
            self.assertIn(term, new['ki_keywords'].split())
        text = document(new)
        with patch('apium_lib.sexpr.parse', wraps=sexpr.parse) as parser:
            updated, preview = search.refresh_keywords(text)
        self.assertEqual(parser.call_count, 1)
        self.assertEqual((updated, preview), (text, []))

    def test_keyword_batch_changes_only_keyword_spans(self):
        text = document({'LCSC': 'C3294370', 'MPN': 'HC-MX3.0-2*1A', 'ki_keywords': 'male connector'})
        updated, preview = search.refresh_keywords(text)
        self.assertEqual(len(preview), 1)
        self.assertEqual(sexpr.parse(updated).children[0].value(), 'Part')
        self.assertIn('(future_field "keep")', updated)
        self.assertEqual(search.refresh_keywords(updated), (updated, []))

    def test_legacy_lcsc_is_one_identifier_only(self):
        for keywords, expected in [('male D-SUB connector', ''), ('C123 Maker 10uF', 'C123'), ('C123 C456', '')]:
            self.assertEqual(sexpr.symbol_records(document({'ki_keywords': keywords}))[0]['lcsc'], expected)
        self.assertEqual(search.lcsc_number({'LCSC': '', 'ki_keywords': 'C123'}), '')

    def test_record_cache_is_invalidated_and_does_not_share_mutable_records(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'test.kicad_sym'
            path.write_text(document({'Value': '1mH'}))
            search._records.cache_clear()
            with patch('apium_lib.sexpr.symbol_records', wraps=sexpr.symbol_records) as parser:
                first = search.library_records(path)
                first[0]['properties']['Value'] = 'mutated'
                self.assertEqual(search.library_records(path)[0]['properties']['Value'], '1mH')
                self.assertEqual(parser.call_count, 1)
                path.write_text(document({'Value': '2mH'}))
                self.assertEqual(search.library_records(path)[0]['properties']['Value'], '2mH')
                self.assertEqual(parser.call_count, 2)

    def test_merge_rebuilds_derived_keywords_without_conflicts(self):
        props = {'Value': '1mH', 'MPN': 'Old', 'LCSC': 'C123', 'Search': 'winding'}
        props['ki_keywords'] = search.keywords(props, extras=['coil'])
        base = document(props)
        local_props = {**props, 'MPN': 'New'}
        local_props['ki_keywords'] = search.keywords(local_props, props)
        remote_props = {**props, 'Value': '2mH'}
        remote_props['ki_keywords'] = search.keywords(remote_props, props)
        merged, conflicts = merge_file(base.encode(), document(local_props).encode(), document(remote_props).encode(), 'test.kicad_sym')
        self.assertFalse(conflicts)
        final = sexpr.symbol_records(merged.decode())[0]['properties']
        self.assertEqual(final['Search'], 'winding')
        for term in ('New', '2000uH', 'coil', 'winding'):
            self.assertIn(term, final['ki_keywords'].split())
        self.assertNotIn('Old', final['ki_keywords'].split())

    def test_property_edits_and_manual_import_refresh_keywords(self):
        from apium_lib import config
        from apium_lib.library_ops import update_symbol_properties, import_manual_part
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/'Test.kicad_sym'
            (root/'Test.pretty').mkdir()
            old = {'MPN': 'Old', 'Value': '1mH', 'Search': 'winding', 'Manufacturer': 'OldMaker'}
            old['ki_keywords'] = search.keywords(old, extras=['coil'])
            path.write_text(document(old), encoding='utf-8')
            library = config.LibraryPaths.discover(root)
            with patch.dict(os.environ, {'APIUM_MANAGER_STATE_ROOT': str(root/'state')}), config.library_scope(library):
                self.assertTrue(update_symbol_properties(path, 'Part', {'MPN': 'New', 'Manufacturer': 'NewMaker'}))
                final = sexpr.symbol_records(path.read_text(encoding='utf-8'))[0]['properties']
                self.assertIn('NewMaker', final['ki_keywords'].split())
                self.assertNotIn('OldMaker', final['ki_keywords'].split())
                source = root/'source.txt'
                source.write_text(document(old), encoding='utf-8')
                self.assertTrue(import_manual_part(source, None, None, 'Manual', {'MPN': 'ManualMPN', 'Manufacturer': 'NewMaker'}))
                final = sexpr.symbol_records(path.read_text(encoding='utf-8'))[1]['properties']
                for term in ('ManualMPN', 'NewMaker', 'coil', 'winding'):
                    self.assertIn(term, final['ki_keywords'].split())
                self.assertNotIn('Old', final['ki_keywords'].split())

    def test_migration_preview_apply_idempotence_and_rollback(self):
        from apium_lib import config
        from apium_lib.library_transactions import LibraryTransaction
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'Test.pretty').mkdir()
            path = root/'Test.kicad_sym'
            path.write_bytes(document({'LCSC': 'C123', 'Value': '1mH'}).replace('\n', '\r\n').encode())
            original = path.read_bytes()
            args = ['update_search_keywords.py', '--library', str(root)]
            script = Path(__file__).resolve().parents[2]/'scripts/update_search_keywords.py'
            with patch.dict(os.environ, {'APIUM_MANAGER_STATE_ROOT': str(root/'state')}):
                with patch('sys.argv', args), redirect_stdout(io.StringIO()):
                    runpy.run_path(str(script), run_name='__main__')
                self.assertEqual(path.read_bytes(), original)
                with patch('sys.argv', args + ['--apply']), redirect_stdout(io.StringIO()), \
                     patch.object(LibraryTransaction, 'commit', side_effect=RuntimeError('injected')):
                    with self.assertRaises(RuntimeError):
                        runpy.run_path(str(script), run_name='__main__')
                self.assertEqual(path.read_bytes(), original)
                for _ in range(2):
                    with patch('sys.argv', args + ['--apply']), redirect_stdout(io.StringIO()):
                        runpy.run_path(str(script), run_name='__main__')
                    if _ == 0:
                        updated = path.read_bytes()
                    self.assertEqual(path.read_bytes(), updated)
                self.assertIn(b'1000uH', updated)
