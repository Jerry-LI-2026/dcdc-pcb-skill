"""Synthetic inner-plane regressions for the seven-rule audit."""
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
if find_spec('shapely'):
    from audit7 import audit


@unittest.skipUnless(find_spec('shapely'), '需要 Shapely 2')
class InnerPlaneTests(unittest.TestCase):
    def trace(self, layer=15, plane=15, net='GND', owner='zone'):
        doc = dict(
            unit='mm',
            pads=[['A', '1', 'GND', 12, 0, 0, .4, .4, 0, 'RECT']],
            planes=[[plane, 'GND', [[2,-1],[3,-1],[3,1],[2,1]], []]],
            plane_sources=['zone'],
            strokes=[['s', net, layer, [[0,0],[2.1,0]]]],
            stroke_meta={'s': [owner, None]},
        )
        return audit(doc, paths=[('A.1', 'plane[0]')])['geometry']['paths'][0]

    def test_matching_inner_layers_only_provide_a_hint(self):
        for layer in (15, 16):
            with self.subTest(layer=layer):
                result = self.trace(layer, layer)
                self.assertEqual(result['status'], '中心线提示，待核实')
                self.assertEqual([p['kind'] for p in result['path']], ['PAD', 'STROKE', 'POURED'])

    def test_wrong_layer(self):
        with self.assertRaisesRegex(ValueError, '无效铺铜连接线'):
            self.trace(layer=16)

    def test_wrong_net(self):
        with self.assertRaisesRegex(ValueError, '无效铺铜连接线'):
            self.trace(net='VCC')

    def test_missing_or_unknown_owner(self):
        for owner in (None, '', 'other'):
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, '无效铺铜连接线'):
                self.trace(owner=owner)

    def test_non_copper_or_invalid_layer(self):
        for layer in (0, 3, 12, 15.0, 47):
            with self.subTest(layer=layer), self.assertRaises(ValueError):
                self.trace(layer, layer)
