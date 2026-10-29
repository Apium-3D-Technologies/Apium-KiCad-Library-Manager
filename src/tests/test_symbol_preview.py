"""Native KiCad geometry stays lossless; only scene coordinates are inverted."""
import unittest
from apium_lib.symbol_parser import SymbolParser


class SymbolPreviewTests(unittest.TestCase):
    def test_arc_contains_endpoints_and_follows_midpoint(self):
        data = SymbolParser('(symbol "T" (arc (start -1 0) (mid 0 1) (end 1 0) (stroke (width 0))))').parse()
        self.assertEqual(data.lines[0].points[0], (-1, 0))
        self.assertEqual(data.lines[0].points[-1], (1, 0))
        self.assertAlmostEqual(data.lines[0].points[32][1], 1)
        self.assertAlmostEqual(data.for_scene().lines[0].points[32][1], -1)

    def test_polyline_retains_last_point_and_closed_outline(self):
        for points in ['(xy 0 0) (xy 2 3)', '(xy 0 0) (xy 2 3) (xy 0 0)']:
            data = SymbolParser('(symbol "Test" (polyline (pts ' + points + ') (stroke (width 0)) (fill (type none))))').parse()
            expected = [(0, 0), (2, 3)] + ([(0, 0)] if points.endswith('(xy 0 0)') else [])
            self.assertEqual(data.lines[0].points, expected)

    def test_switch_pins_join_body_in_scene_coordinates(self):
        # C431540 has three pins at y=7.62, facing down into a body at y=2.54.
        text = '''(symbol "MSK12C02" (symbol "MSK12C02_1_1"
          (rectangle (start -7.62 2.54) (end 7.62 -5.08))
          (polyline (pts (xy -5.08 2.54) (xy -5.08 0)))
          (pin unspecified line (at -5.08 7.62 270) (length 5.08) (name "1") (number "1"))))'''
        native = SymbolParser(text).parse()
        scene = native.for_scene()
        self.assertEqual(native.pins[0].y, 7.62)
        self.assertEqual(scene.pins[0].y, -7.62)
        self.assertAlmostEqual(scene.pins[0].y + scene.pins[0].length, scene.rectangles[0].start[1])
        self.assertEqual(scene.lines[0].points[0], (-5.08, -2.54))

    def test_unbalanced_parenthesis_in_pin_label_does_not_hide_pin(self):
        data = SymbolParser('(symbol "T" (pin input line (at 1 2 0) (length 3) (name "A(") (number "1")))').parse()
        self.assertEqual(len(data.pins), 1)
        self.assertEqual(data.pins[0].name, 'A(')
