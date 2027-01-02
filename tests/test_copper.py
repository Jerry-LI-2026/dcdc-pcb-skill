"""Geometry paths must not bridge different nets, layers, holes or component pins."""
import sys,unittest,tempfile,json,zipfile
from pathlib import Path
from importlib.util import find_spec
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
if find_spec('shapely'):
    from audit7 import audit,render
    from board7 import convert

@unittest.skipUnless(find_spec('shapely'),'需要 Shapely 2')
class Copper(unittest.TestCase):
    def setUp(self):
        self.doc=dict(unit='mm',pads=[['A','1','N',1,0,0,.5,.5,0,'RECT'],
                                      ['B','1','N',1,4,0,.5,.5,0,'RECT']],
                      fills=[['f','N',1,[[0,-1],[4,-1],[4,1],[0,1]],[]]])

    def route(self):
        return audit(self.doc,paths=[('A.1','B.1')])['geometry']['paths'][0]

    def test_filled(self):
        self.assertEqual([n['id'] for n in self.route()['path']],['A.1','f','B.1'])
        self.assertEqual(audit(self.doc)['geometry']['fills'][0]['area_mm2'],8)

    def test_hole_and_disjoint(self):
        self.doc['pads'][1][4]=2
        self.doc['fills'][0][4]=[[[1,-.8],[3,-.8],[3,.8],[1,.8]]]
        self.assertEqual(self.route()['status'],'待确认')
        self.doc['fills']=[]
        self.doc['planes']=[[1,'N',[[x,-1],[x+1,-1],[x+1,1],[x,1]],[]] for x in [0,2]]
        self.assertFalse(self.route()['path'])

    def test_via(self):
        self.doc['pads'][1][3]=2
        self.assertFalse(self.route()['path'])
        self.doc['vias']=[['v','N',4,0,.4]]
        self.assertEqual(self.route()['path'][-2]['id'],'v')

    def test_net_and_duplicate(self):
        self.doc['fills'][0][1]='other'
        self.assertFalse(self.route()['path'])
        self.doc['pads'][1][2]='other'
        with self.assertRaisesRegex(ValueError,'不同网'):
            self.route()
        self.doc['pads'].append(self.doc['pads'][0])
        with self.assertRaisesRegex(ValueError,'重复'):
            self.route()

    def test_strokes_are_not_copper_proof(self):
        self.doc['fills']=[]
        self.doc['strokes']=[['s','N',1,[[0,0],[4,0]]]]
        self.assertEqual(self.route()['status'],'中心线提示，待核实')
        self.doc['lines']=[['l','N',1,0,0,4,0,.1]]
        self.assertEqual(self.route()['status'],'找到几何链')

    def test_mirror_and_legacy_fill(self):
        def rows(*data):
            return '\n'.join(map(json.dumps,data))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'mirror.epro'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('project.json',json.dumps({'pcbs':{'a':'Board'}}))
                z.writestr('PCB/a.epcb',rows(['DOCTYPE','PCB','1.8'],['CANVAS',0,0,'mm'],
                    ['COMPONENT','u',0,2,100,200,90],
                    ['ATTR','a',0,'u',3,None,None,'Footprint','f'],['PAD_NET','u','1','N','p'],
                    ['PAD_NET','u','2','N','q'],
                    ['FILL','c',0,'N',2,0,0,[[110,200,'L',150,200,150,220,110,220,110,200]]],
                    ['FILL','slot',0,'',12,0,0,[['R',0,0,1,1,0,0]]]))
                z.writestr('FOOTPRINT/f.efoo',rows(
                    ['PAD','p',0,'',1,'1',10,20,30,[],['RECT',8,10]],
                    ['PAD','q',0,'',12,'2',10,40,0,[],['RECT',8,10]]))
            doc=convert(path,None,{},None)
        pad=doc['pads'][0]
        self.assertEqual((pad[3],pad[8],doc['pads'][1][3]),(2,60,12))
        self.assertAlmostEqual(pad[4],120*.0254)
        self.assertAlmostEqual(pad[5],210*.0254)
        self.assertEqual(doc['skipped']['FILL'],1)
        result=audit(doc,paths=[('u.1','u.2')])
        self.assertEqual(result['geometry']['bottom'][0]['contacts'],['c'])
        self.assertIn('找到几何链',render(result))
