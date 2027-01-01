"""Convert supported EasyEDA Pro records into a board-neutral mm snapshot."""
from collections import Counter, defaultdict
import json
import math
from parallel import MIL
from review import read_project, select


def outline(path, scale):
    # Saved copper can contain lines and circular sweeps. Chords <= 5 degrees.
    pts = [complex(*path[:2])]
    j = 2
    while j < len(path):
        angle = 0
        if path[j] == 'L':
            j += 1
        elif path[j] == 'ARC':
            angle = math.radians(path[j+1])
            j += 2
        q = complex(path[j], path[j+1])
        j += 2
        if angle:
            if abs(angle) >= 2*math.pi or pts[-1] == q:
                raise ValueError("unsupported sweep")
            a = pts[-1]
            center = (a+q)/2 + 0.5j*(q-a)/math.tan(angle/2)
            n = math.ceil(abs(angle)*36/math.pi)
            for k in range(1, n):
                t = angle*k/n
                pts.append(center+(a-center)*complex(math.cos(t),math.sin(t)))
        pts.append(q)
    return [[p.real*scale*MIL,p.imag*scale*MIL] for p in pts]


def convert(path, name, refs, scale):
    f = {}
    b = select(read_project(path, f), name)
    if b.unit != 'mil' or b.counts['CANVAS'] != 1:
        raise ValueError("需要唯一 mil 画布")
    out = dict(title=b.title, unit="mm", lines=[], vias=[], pads=[], planes=[])
    skipped = Counter()
    attrs, nets, pours = defaultdict(dict), {}, {}
    wanted = set(refs.values())
    for h,d,_ in b.items:
        kind = h['type']
        if kind == 'ATTR':
            attrs[d['parentId']][d['key']] = d.get('value')
        elif kind == 'PAD_NET':
            _,owner,num,pid = json.loads(h['id'])
            nets[owner,str(num),pid] = d.get('padNet') or ''
        elif kind == 'POUR':
            pours[h['id']] = (d['layerId'],d.get('netName',''))
    invalid = set()
    seen = set()
    for h,d,_ in b.items:
        kind = h['type']
        uid = h.get('id')
        layer,net = d.get('layerId'),d.get('netName') or ''
        if kind == 'LINE' and layer in (1,2):
            out['lines'].append([uid,net,layer]+[d[k]*MIL for k in
                                 ('startX','startY','endX','endY','width')])
        elif kind == 'VIA' and d.get('viaType') == 'NORMAL':
            out['vias'].append([uid,net,d['centerX']*MIL,d['centerY']*MIL,d['viaDiameter']*MIL])
        elif kind == 'COMPONENT':
            a = attrs[uid]
            pads = f.get(a.get('Footprint'))
            ref = a.get('Designator') or uid
            if not pads or layer != 1 or d.get('pinSwap') or d.get('footprintPrimitives') is False:
                skipped['缺封装、底面或自定义器件'] += 1
                continue
            theta = math.radians(d['angle'])
            rot = complex(math.cos(theta),math.sin(theta))
            rows = []
            for head,p in pads:
                num = str(p['num'])
                shape = p['defaultPad']
                if (p['layerId'] not in (1,12) or shape['padType'] not in ('RECT','OVAL','ELLIPSE')
                        or math.hypot(p.get('padOffsetX',0),p.get('padOffsetY',0)) > 0.05):
                    skipped['不支持的焊盘所属器件'] += 1
                    break
                pos = (complex(d['x'],d['y']) + rot*complex(p['centerX'],p['centerY']))*MIL
                rows.append([ref,num,nets.get((uid,num,head['id']),''),p['layerId'],
                             pos.real,pos.imag,shape['width']*MIL,shape['height']*MIL,
                             p.get('padAngle',0)+d['angle'],shape['padType']])
            else:
                out['pads'].extend(rows)
        elif kind == 'POURED' and wanted and scale:
            pid = json.loads(uid)[1]
            pair = pours.get(pid)
            if pair not in wanted:
                continue
            seen.add(pid)
            try:
                for region in d['pourFill']:
                    if not region['fill']:
                        skipped['参考面非填充描边'] += 1
                        continue
                    shell,*holes = [outline(z,scale) for z in region['path']]
                    out['planes'].append([*pair,shell,holes])
            except (TypeError,KeyError,ValueError,IndexError,ArithmeticError):
                invalid.add(pair)
        elif kind in ('ARC','POLYLINE','POLY','LINE','VIA','PAD') and (layer in (1,2,12) or kind=='VIA'):
            skipped[kind] += 1
    invalid.update(pair for pid,pair in pours.items() if pair in wanted and pid not in seen)
    if invalid:
        skipped['未确认比例、缺铺铜或不支持的参考面'] += len(invalid)
        out['planes'] = [s for s in out['planes'] if tuple(s[:2]) not in invalid]
    out['skipped'] = dict(skipped)
    return out
