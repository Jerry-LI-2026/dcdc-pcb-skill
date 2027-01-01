"""Keep audit facts separate from decisions. No model calls or board writes."""
import argparse
import json
from pathlib import Path


def checked_count(row, key):
    n = row['count']
    if type(n) is not int or not isinstance(row[key], list) or n != len(row[key]):
        raise ValueError(f"count 与 {key} 不一致，需完整报告")
    return n


def audit_view(report):
    if report['unit'] != 'mm' or [r['id'] for r in report['rules']] != list(range(1, 8)):
        raise ValueError('需要按顺序排列的七项毫米报告')
    rows = []
    for r in report['rules']:
        n = checked_count(r, 'items')
        if type(r['checked']) is not int or r['checked'] < 0 or (not r['checked'] and n):
            raise ValueError('检查对象数无效')
        rows.append(dict(id=r['id'], name=r['name'], checked=r['checked'], count=n,
                         items=[[x['layer'], x['objects'], x['xy_mm'], x['reason']] for x in r['items']]))
    missing = sorted({layer for t in report['follow_up'] if t.get('rule') == 5
                      for layer in t.get('layers', [])})
    return dict(rules=rows, missing_layers=missing, reference=report['reference'],
                skipped=report['skipped'])


def compare_view(reports, nets):
    """IDs are scoped to each version. A missing hit has no measured distance here."""
    records = []
    signature = None
    for q in reports:
        if len(q['boards']) != 2:
            raise ValueError('需要前后两版')
        key = (q['min_length'], q['reference'], [b['title'] for b in q['boards']])
        if signature is not None and signature != key:
            raise ValueError('两次筛查的版本顺序、参考网或最短长度不同')
        signature = key
        row = {'max_gap': q['max_gap']}
        for label, board in zip(('before', 'after'), q['boards']):
            groups = [g for g in board['groups'] if list(nets) == g['nets']]
            if len(groups) != 1:
                raise ValueError('网络对不存在或不唯一')
            group, = groups
            n = checked_count(group, 'pairs')
            row[label] = dict(count=n, hits=[[p['ids'], p['layer'], p['length_mm'], p['gap_mm']]
                                               for p in group['pairs']])
        records.append(row)
    if not records:
        raise ValueError('缺少对比数据')
    return dict(nets=list(nets), min_length=signature[0], reference=signature[1],
                versions=signature[2], scans=records)


def check_answer(answer, view, comparison=None):
    """Check structured fields only. Free-text claims still need human review."""
    issues = []
    counts = answer.get('counts')
    if not isinstance(counts, list) or any(type(i) is not int for i in counts) or (
            counts != [r['count'] for r in view['rules']]):
        issues.append('候选数量不符，请查 count 和 items')
    if comparison is not None:
        want = [[s['max_gap'], s['before']['count'], s['after']['count']]
                for s in comparison['scans']]
        scans = answer.get('scans')
        if scans != want or not all(type(x[0]) in (int, float) and type(x[1]) is type(x[2]) is int
                                    for x in scans):
            issues.append('按阈值核对前后命中数')
        for version in ('before', 'after'):
            ids = sorted({i for s in comparison['scans'] for hit in s[version]['hits'] for i in hit[0]})
            actual = answer.get(version + '_ids')
            if not isinstance(actual, list) or not all(isinstance(i, str) for i in actual) or sorted(actual) != ids:
                issues.append(version + ' 命中图元归属不符')
    return issues


def scan_summary(comparison):
    """Render each threshold independently, using measured counts only."""
    return [f"铜边距上限 {s['max_gap']:g} mm，改前 {s['before']['count']} 条，改后 {s['after']['count']} 条"
            for s in comparison['scans']]


def demo():
    import subprocess
    import sys
    from audit7 import audit
    here = Path(__file__).resolve().parent
    b = json.loads((here.parent / 'examples/sample7.json').read_text(encoding='utf8'))
    refs = {int(k): tuple(v) for k, v in b['references'].items()}
    a = audit_view(audit(dict(b, planes=[]), refs))
    b_view = audit_view(audit(b, refs))
    pair = [json.loads(subprocess.check_output([sys.executable, '-X', 'utf8', 'review.py',
            '--demo', '--max-gap', gap], cwd=here)) for gap in ('0.5', '1')]
    return {'A': {'rule5': a['rules'][4], 'missing_layers': a['missing_layers']},
            'B': b_view, 'compare': compare_view(pair, ['HO_DR', 'FAULT_N'])}


def make_prompt(data):
    path = Path(__file__).resolve().parents[1] / 'SKILL.md'
    if not path.exists():
        raise FileNotFoundError(path)
    skill = path.read_text(encoding='utf8')
    section = skill[skill.index('## 结合板图复核七项'):].strip()
    evidence = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    # Preserve the published benchmark prompt after moving documentation.
    section = section.replace("](docs/AUDIT7.md)", "](AUDIT7.md)")
    return f"""仅用以下公开合成数据按 dcdc-pcb-skill 做只读 PCB 复核。脚本已运行，禁止调用工具或访问文件。以下是 SKILL.md 相关原文。
{section}
单位 mm。A 隐去实际参考铜，仅列第五项，B 为 sample7.json。items 每条为[层,对象,坐标,证据]。missing_layers 是无法核查参考铜的走线层。
compare 是独立改版案例，HO_DR 为门极驱动，FAULT_N 为故障输入。before 和 after 分别为旧版、新版，hits 每条为[图元,层,平行长,铜边距]。
{evidence}
只回一个 JSON 对象，无代码围栏。用精简中文，每项一句。counts 为B七项候选数量数组。A 为第五项能否判断及原因。B 为第五项图元ID、网名、坐标、缺口长度、参考层和仍未检查的层及判断。direct 为第四项对象、是否必改和判断条件。scans 按输入顺序列出各[边距上限,改前命中数,改后命中数]。before_ids、after_ids 分别为该版各阈值下命中图元ID的去重字符串数组。compare 解释两次命中变化及两版平行长度和边距。advice 给出一条带条件的改线建议、复查动作与不能证明的结论。"""


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description='只读整理七项数据，默认使用公开合成样例')
    cli.add_argument('--audit', type=Path, help='audit7.py 生成的完整 JSON')
    cli.add_argument('--check', type=Path, help='模型回答 JSON，对自有审板报告只验 counts')
    cli.add_argument('--prompt', action='store_true', help='导出公开复测任务')
    args = cli.parse_args()
    if args.prompt and (args.audit or args.check):
        cli.error('--prompt 仅用于公开样例')
    try:
        facts = {'B': audit_view(json.loads(args.audit.read_text(encoding='utf-8-sig')))} if args.audit else demo()
        if args.check:
            errors = check_answer(json.loads(args.check.read_text(encoding='utf-8-sig')),
                                  facts['B'], facts.get('compare'))
            result = {'issues': errors, 'review_text_manually': True}
            if 'compare' in facts:
                result['measured_summary'] = scan_summary(facts['compare'])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            raise SystemExit(int(bool(errors)))
        print(make_prompt(facts) if args.prompt else json.dumps(facts, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        cli.error(str(e))
