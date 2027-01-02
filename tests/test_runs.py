"""Independent contract checks for straight runs, eligibility and missing evidence."""
import io
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import demo
import parallel
import review

if find_spec('shapely'):
    from audit7 import audit, render

A = ('a','A',1,0,0,4,0,.2)
B = ('b','B',1,0,.7,2,.7,.2)
C = ('c','B',1,4,.7,2,.7,.2)


class Comparison(unittest.TestCase):
    def test_both_readers(self):
        text = demo.board(('a','A',1,0,0,160,0,8), ('b','B',1,0,20,80,20,8),
                          ('c','B',1,160,20,80,20,8))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'board.txt'
            p.write_text(text, encoding='utf8')
            flat = parallel.audit(p,['A','B'],3,.5)
        pcb, = review.documents(io.StringIO(text))
        report = review.analyse(pcb,[['A','B']],'GND',3,.5)
        for group in (flat,report['groups'][0]):
            self.assertEqual(group['count'],1)
            pair, = group['pairs']
            self.assertEqual(pair['length_mm'],4.064)
            self.assertCountEqual(pair['ids'],['a','b','c'])
            self.assertCountEqual(pair['source_ids'][1],['b','c'])
        self.assertEqual(report['line_counts']['B'],[2,0])


@unittest.skipUnless(find_spec('shapely'), '七项复核需要 Shapely 2')
class Screening(unittest.TestCase):
    def check6(self,*lines):
        return audit(dict(unit='mm',lines=lines))['rules'][5]

    def test_split_reverse_and_reorder(self):
        for lines in [(A,B,C),(C,A,B),(B,C,A)]:
            r = self.check6(*lines)
            self.assertEqual(r['count'],1)
            self.assertIn('4.000 mm',r['items'][0]['reason'])
            self.assertCountEqual(r['items'][0]['objects'],['a','b','c','A','B'])

    def test_do_not_bridge(self):
        for tail in [('c','B',1,4,.7,2.01,.7,.2), (*C[:-1],.3),
                     ('c','B',2,*C[3:]), ('c','D',1,*C[3:]),
                     ('c','B',1,2,.7,4,.9,.2)]:
            self.assertEqual(self.check6(A,B,tail)['count'],0)
        self.assertEqual(self.check6(A,B,C,('d','B',1,2,.7,2,2,.2))['count'],0)

    def test_direct(self):
        pads=[('U1',str(i),'A',1,x,0,.6,.6,0,'RECT') for i,x in enumerate([0,1])]
        lines=[('x','A',1,0,0,.5,0,.2),('y','A',1,1,0,.5,0,.2)]
        r=audit(dict(unit='mm',lines=lines,pads=pads))['rules'][3]
        self.assertEqual(r['status'],'按场景复核')
        self.assertCountEqual(r['items'][0]['objects'],['U1.0','U1.1','A','x','y'])

    def test_no_comparable_pair(self):
        for lines in [(A,), (A,('b','A',1,*B[3:])), (A,('b','B',2,*B[3:]))]:
            r=self.check6(*lines)
            self.assertEqual((r['comparable_pairs'],r['status']),(0,'无适用对象'))
        self.assertEqual(self.check6(A,B)['status'],'所查范围未命中')

    def test_blank(self):
        result=audit(dict(unit='mm',lines=[A,('b','  ',1,0,.6,4,.6,.2)]))
        self.assertEqual(result['rules'][5]['status'],'待确认')
        self.assertTrue(result['skipped'])
        self.assertIn('待确认',render(result))

    def test_reference_validation(self):
        for refs in [{1:(1,'GND')},{1:(8,23)},{1:(8,' ')},{1:'8G'}]:
            with self.assertRaisesRegex(ValueError,'参考'):
                audit(dict(unit='mm',lines=[A]),refs)

    def test_both_diagonal_runs(self):
        lines=[]
        for net,y in [('A',0),('B',.5)]:
            for i in [1,0,2]:
                lines.append((net+str(i),net,1,i,i+y,i+1,i+1+y,.2))
        r=self.check6(*lines)
        self.assertEqual((r['checked'],r['comparable_pairs'],r['count']),(6,1,1))
        # Each axis is 3*sqrt(2) long. The 0.5 vertical offset shifts its projection by 0.5/sqrt(2).
        self.assertIn('3.889 mm',r['items'][0]['reason'])
        self.assertCountEqual(r['items'][0]['objects'],[t[0] for t in lines]+['A','B'])

    def test_actual_miss_and_missing_data(self):
        far=('b','B',1,0,.701,4,.701,.2)
        r=self.check6(A,far)
        self.assertEqual((r['comparable_pairs'],r['status']),(1,'所查范围未命中'))
        result=audit(dict(unit='mm',lines=[A],skipped={'ARC':1}))
        self.assertEqual(result['rules'][5]['status'],'待确认')
        self.assertEqual(self.check6()['status'],'待确认')

    def test_readme_json_cli(self):
        import json
        import subprocess
        root=Path(__file__).resolve().parents[1]
        result=subprocess.run([sys.executable,'-X','utf8','scripts/audit7.py','examples/sample7.json'],
                              cwd=root,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr.decode())
        report=json.loads(result.stdout)
        self.assertEqual([r['count'] for r in report['rules']],[1]*7)
        self.assertEqual(report['rules'][5]['comparable_pairs'],15)
