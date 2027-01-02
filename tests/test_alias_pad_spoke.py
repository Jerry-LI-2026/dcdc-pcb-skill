"""Synthetic fixtures only. Verify alias, independent annulus and conditional spoke evidence."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from importlib.util import find_spec

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
if find_spec('shapely'):
    from audit7 import audit,render
    from board7 import convert


@unittest.skipUnless(find_spec('shapely'),'需要 Shapely 2')
class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        self.board=dict(unit='mm',declared_nets=['SENSE'],
                        lines=[['a','Sense',1,0,0,2,0,.2],['b','SENSE',1,2,0,4,0,.2]])

    def test_strict_and_opt_in(self):
        strict=audit(self.board)
        self.assertFalse(strict['geometry']['aliases'][0]['applied'])
        with self.assertRaisesRegex(ValueError,'不同网'):
            audit(self.board,paths=[('a','b')])
        result=audit(self.board,resolve_aliases=True,paths=[('a','b')])
        self.assertEqual(result['geometry']['paths'][0]['net'],'SENSE')
        self.assertIn('别名对照',render(result))
        self.assertEqual(self.board['lines'][0][1],'Sense')

    def test_missing_or_conflicting_net_declarations(self):
        for declarations in [[],['Sense','SENSE'],['sense']]:
            d=dict(self.board,declared_nets=declarations)
            self.assertFalse(audit(d,resolve_aliases=True)['geometry']['aliases'][0]['applied'])

    def test_not_joined(self):
        for layer,x in [(2,2),(1,2.01)]:
            self.board['lines'][1][2:4]=[layer,x]
            self.assertFalse(audit(self.board,resolve_aliases=True)['geometry']['aliases'][0]['applied'])

    def test_conflicting_settings(self):
        with self.assertRaisesRegex(ValueError,'角色冲突'):
            audit(dict(self.board,net_roles={'Sense':'analog','SENSE':'power'}),resolve_aliases=True)
        with self.assertRaisesRegex(ValueError,'参考铜配置冲突'):
            audit(self.board,net_refs={(1,'Sense'):(2,'A'),(1,'SENSE'):(2,'B')},resolve_aliases=True)

    def test_free_hole(self):
        doc=dict(unit='mm',free_pads=[['p','1','N',12,0,0,2,2,0,'ELLIPSE']],
                 free_drills={'p':1},lines=[['a','N',1,-.1,0,.1,0,.1],['b','N',2,.7,0,2,0,.1]])
        result=audit(doc,paths=[('a','p'),('b','p')])['geometry']
        self.assertEqual(result['free_pads'][0]['contacts'],['b'])
        self.assertFalse(result['paths'][0]['path'])
        self.assertEqual(result['paths'][1]['path'][-1]['kind'],'FREE_PAD')

    def test_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/'sample.epro'
            rows=[['DOCTYPE','PCB','1.8'],['CANVAS',0,0,'mm'],['NET','SIG'],
                  ['LINE','a',0,'SIG',1,0,0,80,0,10,0],
                  ['LINE','b',0,'Sig',1,80,0,100,0,10,0],
                  ['PAD','p',0,'Sig',12,'1',100,0,0,['ROUND',10,10],['RECT',30,30],[],0,0]]
            with zipfile.ZipFile(file,'w') as z:
                z.writestr('project.json',json.dumps({'pcbs':{'x':'test'}}))
                z.writestr('PCB/x.epcb','\n'.join(map(json.dumps,rows)))
            b=convert(file,None,{},None)
            result=audit(b,resolve_aliases=True,paths=[('a','p')])['geometry']
            self.assertEqual(result['paths'][0]['status'],'找到几何链')
            self.assertAlmostEqual(result['free_pads'][0]['drill_mm'],.254)

    def spoke(self,gap=.10,owner='g',width=8,anchor=True,layer=1):
        doc=dict(unit='mm',pads=[['U','1','N',1,0 if anchor else -1,0,.4,.4,0,'RECT']],
                 planes=[[layer,'N',[[2,-1],[3,-1],[3,1],[2,1]],[]]],plane_sources=['g'],
                 strokes=[['s','N',1,[[0,0],[2-gap,0]]]],stroke_meta={'s':[owner,width]})
        return audit(doc,paths=[('U.1','plane[0]')])['geometry']

    def test_spoke_is_only_hint(self):
        g=self.spoke()
        self.assertEqual(g['spokes'][0]['gap_mm'],.1)
        self.assertEqual(g['paths'][0]['status'],'中心线提示，待核实')

    def test_no_artificial_bridge(self):
        for options in [dict(gap=.103),dict(owner='x'),dict(width=None),dict(anchor=False),dict(layer=2)]:
            with self.subTest(options=options):
                g=self.spoke(**options)
                self.assertFalse(g['spokes'])
                self.assertEqual(g['paths'][0]['status'],'待确认')
