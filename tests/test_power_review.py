"""Public synthetic fixtures. No real board identifiers or coordinates."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from importlib.util import find_spec

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
if find_spec('shapely'):
    from audit7 import audit, render
    from board7 import convert


@unittest.skipUnless(find_spec('shapely'),'需要 Shapely 2')
class PowerReview(unittest.TestCase):
    def test_mirrored_bottom_and_single_net_fill(self):
        rows=[]
        def put(kind,uid,**body):
            rows.append(json.dumps(dict(type=kind,id=uid))+'||'+json.dumps(body)+'|')
        put('DOCHEAD','f',docType='FOOTPRINT',uuid='pkg')
        put('PAD','k',num='1',centerX=50,centerY=100,layerId=1,padAngle=30,
            defaultPad=dict(padType='RECT',width=20,height=40))
        put('DOCHEAD','b',docType='PCB')
        put('CANVAS','v',unit='mil')
        put('COMPONENT','u',x=100,y=0,angle=90,layerId=2)
        for key,value in [('Designator','A'),('Footprint','pkg')]:
            put('ATTR',key,parentId='u',key=key,value=value)
        put('PAD_NET',json.dumps(['PAD_NET','u','1','k']),padNet='N')
        for uid,bridge,extra in [('good',False,[]),('bridge',True,[]),('multi',False,['P'])]:
            put('FILL',uid,layerId=2,netName='N',fillStyle='SOLID',networkList=extra,
                isBridgingCopper=bridge,path=[[180,20,'L',220,20,220,80,180,80]])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'board.epro2'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr('example.epru','\n'.join(rows))
            doc=convert(path,None,{},None)
        pad,=doc['pads']
        self.assertEqual(pad[3],2)
        self.assertAlmostEqual(pad[4],5.08)
        self.assertAlmostEqual(pad[5],1.27)
        self.assertEqual(pad[8],60)
        self.assertEqual(doc['skipped']['FILL'],2)
        self.assertEqual(audit(doc)['geometry']['bottom'][0]['contacts'],['good'])

    def test_width_provenance(self):
        doc=dict(unit='mm',pads=[['A','1','N',1,0,0,.4,.4,0,'RECT']],
                 planes=[[1,'N',[[2,-1],[3,-1],[3,1],[2,1]],[]]],plane_sources=['g'],
                 strokes=[['s','N',1,[[0,0],[1.9,0]]]],stroke_meta={'s':['g',None]},
                 stroke_info={'s':dict(raw_width=8,source='strokeWidth',pour_parameter=100)})
        def run(unit):
            return audit(doc,paths=[('A.1','plane[0]')],stroke_unit=unit)['geometry']
        g=run(None)
        self.assertFalse(g['spokes'])
        self.assertEqual(g['stroke_checks'][0]['gap_mm'],.1)
        self.assertEqual(run('mil')['paths'][0]['status'],'中心线提示，待核实')
        doc['stroke_info']['s']['raw_width']=None
        self.assertFalse(run('mil')['spokes'])

    def setUp(self):
        self.doc=dict(unit='mm',pads=[[ref,num,net,1,x,y,.4,.4,0,'RECT']
            for ref,x in [('A',0),('B',3)] for num,net,y in [('1','VCC',0),('2','GND',2)]],
            lines=[['p','VCC',1,0,0,3,0,.15],['g','GND',1,0,2,3,2,.15]])
        self.rail=('A.1','A.2','B.1','B.2')

    def test_return_required(self):
        g=audit(self.doc,rails=[self.rail])['geometry']
        self.assertEqual(g['rails'][0]['status'],'两段均有几何链')
        self.doc['lines'].pop()
        self.assertEqual(audit(self.doc,rails=[self.rail])['geometry']['rails'][0]['status'],'需补证')

    def test_different_returns_never_join(self):
        self.doc['pads'][-1][2]='AGND'
        r=audit(self.doc,rails=[self.rail])
        pair,=r['geometry']['ground_pairs']
        self.assertEqual(pair['overlaps'],[['B.2','g']])
        self.assertFalse(r['geometry']['rails'][0]['return']['path'])
        self.assertIn('异网，需核对',render(r))
        self.doc['pads'][-1][3]=2
        self.assertFalse(audit(self.doc)['geometry']['ground_pairs'][0]['overlaps'])

    def test_shared_part_not_a_bridge(self):
        self.doc['pads'].append(['A','3','AGND',1,0,3,.4,.4,0,'RECT'])
        pair,=audit(self.doc)['geometry']['ground_pairs']
        self.assertEqual(pair['shared_parts'],{'A':[['A.3'],['A.2']]})
        self.assertFalse(pair['overlaps'])
        self.assertAlmostEqual(pair['nearest']['distance_mm'],.6)

    def test_invalid_rail(self):
        for pin in ('A.1','bad'):
            with self.assertRaises(ValueError):
                audit(self.doc,rails=[('A.1',pin,'B.1','B.2')])
