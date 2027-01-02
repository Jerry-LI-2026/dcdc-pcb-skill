import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import unittest
from importlib.util import find_spec

from evidence import demo, audit_view, compare_view, check_answer, scan_summary, make_prompt


@unittest.skipUnless(find_spec('shapely'), '需安装 Shapely 2')
class EvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = demo()
        cls.answer = {'counts': [1]*7, 'before_ids': ['P1','D1'], 'after_ids': ['P2','D1'],
                      'scans': [[0.5,1,0],[1,1,1]]}

    def check(self, **changes):
        return check_answer(dict(self.answer, **changes), self.data['B'], self.data['compare'])

    def test_counts_are_not_coverage(self):
        self.assertEqual(self.check(), [])
        r = self.data['B']['rules']
        self.assertEqual((r[4]['checked'], r[4]['count']), (6,1))
        self.assertTrue(self.check(counts=[x['checked'] for x in r]))
        self.assertTrue(self.check(counts=[True]*7))

    def test_no_copper_remains_unknown(self):
        self.assertEqual(self.data['A']['missing_layers'], [1,2])
        self.assertEqual(self.data['A']['rule5']['checked'], 0)
        self.assertEqual(self.data['B']['missing_layers'], [2])

    def test_no_id_leak(self):
        self.assertTrue(self.check(before_ids=['D1','P1','P2']))
        self.assertTrue(self.check(after_ids=['D1','P1']))
        self.assertTrue(self.check(scans=[[0.5,1,0],[1,1,0]]))
        self.assertEqual(self.data['compare']['scans'][0]['after']['hits'], [])

    def test_separate_thresholds(self):
        self.assertEqual(scan_summary(self.data['compare']), [
            '铜边距上限 0.5 mm，改前 1 条，改后 0 条',
            '铜边距上限 1 mm，改前 1 条，改后 1 条'])

    def test_invalid_counts(self):
        report = dict(copy.deepcopy(self.data['B']), unit='mm', follow_up=[])
        for row in report['rules']:
            row.update(count=0, items=[])
        report['rules'][4]['count'] = 1
        with self.assertRaises(ValueError):
            audit_view(report)

    def test_multiple_hits_per_object(self):
        report = dict(copy.deepcopy(self.data['B']), unit='mm', follow_up=[])
        r = report['rules'][4]
        r.update(count=2, checked=1, items=[dict(layer=1,objects=['signal'],xy_mm=[x,0],
                                               reason='gap') for x in (0,2)])
        for other in report['rules']:
            if other is not r:
                other.update(count=0, items=[])
        self.assertEqual(audit_view(report)['rules'][4]['count'],2)

    def test_generic_pairs(self):
        def board(name, ids):
            group = dict(nets=['A','B'], count=1, pairs=[
                dict(ids=ids,layer=1,length_mm=3.0,gap_mm=0.2)])
            return dict(title=name,groups=[group])
        q = dict(max_gap=.5, min_length=2, reference='VSS',
                 boards=[board('v1',['a','b']),board('v2',['c','d'])])
        self.assertEqual(compare_view([q],['A','B'])['scans'][0]['after']['hits'][0][0],['c','d'])
        with self.assertRaises(ValueError):
            compare_view([q,dict(q,boards=q['boards'][::-1])],['A','B'])
        with self.assertRaises(ValueError):
            compare_view([q],['X','B'])

    def test_archived_runs(self):
        archive = json.loads((ROOT / 'benchmarks/benchmark.json').read_bytes())
        self.assertEqual(len(archive['criteria']), 8)
        self.assertEqual(make_prompt(self.data).replace('\r\n','\n'),archive['after']['prompt'])
        self.assertEqual(archive['final']['prompt'], archive['after']['prompt'])
        for tag, expected in [('before', 22), ('after', 23), ('final', 24)]:
            batch = archive[tag]
            self.assertEqual(sum(r['manual'].count('Y') for r in batch['runs'].values()), expected)
            digest = hashlib.sha256(batch['prompt'].encode()).hexdigest()
            self.assertEqual(batch['sha256'], digest)
            self.assertEqual(set(batch['runs']), {'OpenAI','Qwen','DeepSeek'})
            for name, row in batch['runs'].items():
                self.assertEqual(row['input_sha256'], digest)
                self.assertEqual(row['model_requested'],archive['before']['runs'][name]['model_requested'])
                self.assertEqual(len(row['manual']),len(archive['criteria']))
                self.assertTrue(set(row['manual']) <= set('YMN'))
                if tag in ('after', 'final'):
                    self.assertEqual(self.check(**row['answer']), [])
                else:
                    wrong = check_answer(row['answer'],self.data['B'])
                    self.assertEqual(bool(wrong), name == 'Qwen')
