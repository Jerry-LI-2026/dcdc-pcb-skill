"""Synthetic legacy archive, pad exits and multiple return domains."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from importlib.util import find_spec

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from review import read_project, select
if find_spec('shapely'):
    from audit7 import audit,render
    from board7 import convert


def fixture(folder,version='1.8'):
    path=Path(folder)/'fixture.epro'
    def encode(rows):
        return '\n'.join(map(json.dumps,rows))
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('project.json',json.dumps({'pcbs':{'a':'Alpha','b':'Beta'}}))
        base=[['DOCTYPE','PCB',version],['CANVAS',0,0,'mm']]
        z.writestr('PCB/b.epcb',encode(base))
        z.writestr('PCB/a.epcb',encode(base+[
            ['LINE','l',0,'TX',1,0,0,150,0,10,0],
            ['VIA','v',0,'TX','',150,0,10,20,0],
            ['COMPONENT','u',0,1,100,0,90],
            ['ATTR','a',0,'u',3,None,None,'Footprint','f'],
            ['ATTR','b',0,'u',3,None,None,'Designator','U1'],
            ['PAD_NET','u','1','TX','p',0],
            ['POUR','g',0,'G1',2],['POURED','c','g',0,True,[[-1,-1,'L',16,-1,16,1,-1,1,-1,-1]]]]))
        z.writestr('FOOTPRINT/f.efoo',encode([['PAD','p',0,'',1,'1',50,0,0,[],['RECT',20,30]]]))
    return path


class Legacy(unittest.TestCase):
    def test_multiboard(self):
        with tempfile.TemporaryDirectory() as d:
            boards=read_project(fixture(d))
            self.assertEqual(select(boards,'Alpha').counts['LINE'],1)
            with self.assertRaises(ValueError):
                select(boards,None)

    def test_unknown_version(self):
        with tempfile.TemporaryDirectory() as d,self.assertRaises(ValueError):
            read_project(fixture(d,'unknown'))


@unittest.skipUnless(find_spec('shapely'),'需要 Shapely 2')
class Geometry(unittest.TestCase):
    def test_legacy_coordinates(self):
        with tempfile.TemporaryDirectory() as d:
            b=convert(fixture(d),'Alpha',{},10,compare=True)
        self.assertAlmostEqual(b['lines'][0][5],3.81)
        self.assertAlmostEqual(b['vias'][0][-1],.508)
        self.assertEqual(b['pads'][0][:4],['U1','1','TX',1])
        self.assertAlmostEqual(b['pads'][0][5],1.27)
        r=audit(b,compare=True)
        self.assertEqual(r['coverage'][0]['covered_mm'],3.81)
        self.assertEqual(r['rules'][4]['checked'],0)

    def balance(self,segments):
        pads=[['C','1','A',1,0,0,2,2,0,'RECT'],['C','2','B',1,5,0,2,2,0,'RECT']]
        lines=[[str(i),'A',1,x,0,y,0,.2] for i,(x,y) in enumerate(segments)]
        lines.append(['b','B',1,5,0,7,0,.2])
        return audit(dict(unit='mm',pads=pads,lines=lines))

    def test_inside_and_exact_boundary(self):
        r=self.balance([(0,.3),(.3,1),(1,2)])
        self.assertEqual(r['balance'][0]['widths_mm'],[.2,.2])
        self.assertEqual(r['rules'][1]['count'],0)

    def test_pass_through(self):
        r=self.balance([(-2,2)])
        self.assertEqual(r['balance'][0]['widths_mm'],[.4,.2])
        self.assertEqual(r['rules'][1]['count'],1)

    def test_outside_contact_only(self):
        self.assertEqual(self.balance([(1,2)])['balance'][0]['widths_mm'][0],0)

    def test_net_domains(self):
        b=dict(unit='mm',lines=[['a','A',1,0,0,5,0,.2],['b','B',1,0,2,5,2,.2]],
               planes=[[2,'G1',[[-1,-1],[6,-1],[6,1],[-1,1]],[]],
                       [2,'G2',[[-1,1],[6,1],[6,3],[-1,3]],[]]])
        r=audit(b,{1:(2,'G1')},net_refs={(1,'B'):(2,'G2')},compare=True)
        self.assertEqual((r['rules'][4]['checked'],r['rules'][4]['count']),(2,0))
        self.assertEqual(len(r['coverage']),4)
        self.assertIn('多地网',render(r))
        partial=audit(b,net_refs={(1,'A'):(2,'G1')})
        self.assertEqual(partial['rules'][4]['checked'],1)
        self.assertEqual(partial['follow_up'][0]['layers'],[1])
        with self.assertRaises(ValueError):
            audit(b,net_refs={(1,'typo'):(2,'G1')})
