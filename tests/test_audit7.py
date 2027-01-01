import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tempfile
import unittest
from importlib.util import find_spec

if find_spec("shapely"):
    from audit7 import audit, Limits, render
    from board7 import convert


@unittest.skipUnless(find_spec("shapely"), "七项复核需要 Shapely 2")
class LayoutChecks(unittest.TestCase):
    def setUp(self):
        self.board = json.loads((Path(__file__).resolve().parents[1] / 'examples/sample7.json').read_text(encoding='utf8'))
        self.refs = {1:(8,"COMMON")}

    def checks(self):
        return audit(self.board,self.refs)['rules']

    def test_seven(self):
        rules = self.checks()
        self.assertEqual([r['count'] for r in rules],[1]*7)
        self.assertEqual(rules[3]['status'],'按场景复核')
        self.assertIn('1.000 mm',rules[4]['items'][0]['reason'])

    def test_clean_layout(self):
        b = self.board
        b['vias'][1][3] += 1
        b['lines'][0][-1] = .15
        b['lines'][2][2] = 2
        b['lines'][3][5] = 8.25
        b['planes'][0][3] = []
        b['lines'][5][2] = 2
        b['lines'][7][5] = 14
        self.assertEqual([r['count'] for r in self.checks()],[0]*7)

    def test_no_assumed_plane(self):
        self.assertEqual(audit(self.board)['rules'][4]['status'],'待确认')
        self.board['planes'] = []
        self.assertEqual(self.checks()[4]['status'],'待确认')

    def test_evidence_changes_follow_up(self):
        partial=audit(self.board,self.refs)
        self.assertEqual(partial['follow_up'][0]['layers'],[2])
        self.assertEqual(partial['rules'][4]['count'],1)
        self.assertTrue(any('内部缺口' in t['action'] for t in partial['follow_up']))
        self.board['planes']=[]
        missing=audit(self.board,self.refs)
        self.assertEqual(missing['follow_up'][0]['layers'],[1,2])
        self.assertFalse(any('内部缺口' in t['action'] for t in missing['follow_up']))
        self.assertEqual(missing['rules'][3],partial['rules'][3])

    def test_context_and_threshold(self):
        b=self.board
        b['lines'][1][1]='MISO'
        b['pads'][1][2]='MISO'
        b['pads'][0][0]=b['pads'][1][0]='任意封装'
        self.assertEqual(self.checks()[1]['count'],1)
        self.assertEqual(audit(b, self.refs, Limits(ratio=4))['rules'][1]['count'],0)
        b['pads'][3][0]='OTHER'
        self.assertFalse(self.checks()[3]['count'])

    def test_corner_and_fork(self):
        self.board['lines'].append(['L9','STATUS',2,11,9,13,9,.15])
        self.assertEqual(self.checks()[6]['count'],0)
        self.board['lines'].append(['L10','A',1,12,3,14,4,.15])
        self.assertEqual(self.checks()[6]['count'],1)

    def test_invalid_and_safe_export(self):
        self.board['title']='<script>alert(1)</script>'
        self.assertNotIn('<script>',render(audit(self.board)))
        self.board['unit']='mil'
        with self.assertRaises(ValueError):
            self.checks()
        self.board['unit']='mm'
        self.board['lines'][0][-1]=float('nan')
        with self.assertRaises(ValueError):
            self.checks()

    def test_rotated_footprint_and_net(self):
        rows=[]
        def put(kind,uid,**body):
            rows.append(json.dumps(dict(type=kind,id=uid))+'||'+json.dumps(body)+'|')
        put('DOCHEAD','f',docType='FOOTPRINT',uuid='pkg')
        put('PAD','k',num='3',centerX=100,centerY=0,layerId=1,
            defaultPad=dict(padType='RECT',width=20,height=40))
        put('DOCHEAD','b',docType='PCB')
        put('CANVAS','v',unit='mil')
        put('COMPONENT','u',x=100,y=0,angle=90,layerId=1)
        for key,value in [('Designator','ABC'),('Footprint','pkg')]:
            put('ATTR',key,parentId='u',key=key,value=value)
        put('PAD_NET',json.dumps(['PAD_NET','u','3','k']),padNet='N')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'board.epru'
            path.write_text('\n'.join(rows),encoding='utf8')
            data=convert(path,None,{},None)
            pad,=data['pads']
            self.assertEqual(pad[:4],['ABC','3','N',1])
            for v in pad[4:6]:
                self.assertAlmostEqual(v,2.54)
            self.assertEqual(pad[8],90)
