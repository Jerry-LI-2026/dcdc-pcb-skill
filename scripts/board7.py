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


def convert(path, name, refs, scale, extra=(), compare=False):
    f = {}
    b = select(read_project(path, f), name)
    if b.unit != 'mil' or b.counts['CANVAS'] != 1:
        raise ValueError("需要唯一 mil 画布")
    out = dict(title=b.title, unit="mm", lines=[], vias=[], pads=[], planes=[], fills=[], strokes=[], declared_nets=[], free_pads=[], free_drills={}, stroke_meta={}, stroke_info={}, plane_sources=[])
    skipped = Counter()
    attrs, nets, pours = defaultdict(dict), {}, {}
    settings={}
    wanted = set(refs.values()).union(extra)
    for h,d,_ in b.items:
        kind = h['type']
        if kind == 'NET':
            out['declared_nets'].append(d['declared'])
        elif kind == 'ATTR':
            attrs[d['parentId']][d['key']] = d.get('value')
        elif kind == 'PAD_NET':
            _,owner,num,pid = json.loads(h['id'])
            nets[owner,str(num),pid] = d.get('padNet') or ''
        elif kind == 'POUR':
            settings[h['id']]=(d.get('pourType') or {}).get('fineness') if isinstance(d.get('pourType'),dict) else d.get('solidParameter')
            pours[h['id']] = (d['layerId'],d.get('netName',''))
    if compare:
        wanted.update(pair for pair in pours.values() if pair[0] in (1,2) and pair[1])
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
        elif kind=='PAD' and 'freePad' in d:
            pad=d['freePad']
            if (not net.strip() or layer not in (1,2,12) or len(pad)<14 or not pad[10]
                or pad[10][0] not in ('RECT','OVAL','ELLIPSE') or pad[11] or pad[12] or pad[13]):
                skipped['不支持或无网的自由焊盘']+=1
                continue
            shape,w,hgt=pad[10][:3]
            if layer==12:
                hole=pad[9]
                if (not isinstance(hole,list) or len(hole)!=3 or hole[0]!='ROUND'
                        or hole[1]!=hole[2] or not 0<hole[1]<min(w,hgt)):
                    skipped['独立通孔钻孔不支持']+=1
                    continue
                out['free_drills'][uid]=hole[1]*MIL
            out['free_pads'].append([uid,str(pad[5]),net,layer,pad[6]*MIL,pad[7]*MIL,
                                     w*MIL,hgt*MIL,pad[8],shape])
        elif kind == 'COMPONENT':
            a = attrs[uid]
            pads = f.get(a.get('Footprint'))
            ref = a.get('Designator') or uid
            bottom = layer == 2
            if not pads or (layer != 1 and not bottom) or d.get('pinSwap') or d.get('footprintPrimitives') is False:
                skipped['缺封装、未支持的面或自定义器件'] += 1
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
                local = complex(p['centerX'],p['centerY'])
                angle = p.get('padAngle',0)
                if bottom:
                    local = local.conjugate()
                    angle = -angle
                pos = (complex(d['x'],d['y']) + rot*local)*MIL
                face = 12 if p['layerId']==12 else layer
                rows.append([ref,num,nets.get((uid,num,head['id']),''),face,
                             pos.real,pos.imag,shape['width']*MIL,shape['height']*MIL,
                             (angle+d['angle'])%360,shape['padType']])
            else:
                out['pads'].extend(rows)
        elif kind == 'POURED' and wanted and scale:
            pid = json.loads(uid)[1]
            pair = pours.get(pid)
            if pair not in wanted:
                continue
            try:
                for region in d['pourFill']:
                    if not region['fill']:
                        paths=region.get('path',[])
                        sid=region.get('id') or d.get('strokeId')
                        if sid and len(paths)==1 and len(paths[0])==5 and paths[0][2]=='L':
                            out['stroke_meta'][sid]=[pid,None]
                            out['stroke_info'][sid]=dict(raw_width=region.get('strokeWidth'),
                                source='strokeWidth' if 'strokeWidth' in region else '缺失',
                                pour_parameter=settings[pid])
                            out['strokes'].append([sid,pair[1],pair[0],outline(paths[0],scale)])
                        else:
                            skipped['参考面非填充描边'] += 1
                        continue
                    seen.add(pid)
                    shell,*holes = [outline(z,scale) for z in region['path']]
                    out['plane_sources'].append(pid)
                    out['planes'].append([*pair,shell,holes])
            except (TypeError,KeyError,ValueError,IndexError,ArithmeticError):
                invalid.add(pair)
        elif kind=='FILL' and layer in (1,2) and net.strip() and (
                d.get('legacyPaths') or (d.get('fillStyle')=='SOLID' and d.get('path')
                and not d.get('isBridgingCopper') and not d.get('networkList'))):
            paths=d.get('legacyPaths') or d['path']
            try:
                if len(paths)!=1 or isinstance(paths[0][0],str):
                    raise ValueError()
                shell=outline(paths[0],1)
                if len(shell)<3:
                    raise ValueError()
                out['fills'].append([uid,net,layer,shell,[]])
            except (ValueError,TypeError,IndexError,ArithmeticError):
                skipped['不支持的填充铜轮廓']+=1
        elif kind in ('FILL','TEARDROP'):
            skipped[kind] += 1
        elif kind in ('ARC','POLYLINE','POLY','LINE','VIA','PAD') and (layer in (1,2,12) or kind=='VIA'):
            skipped[kind] += 1
    out['pour_nets'] = sorted(set(pours.values()))
    invalid.update(pair for pid,pair in pours.items() if pair in wanted and pid not in seen)
    if invalid:
        skipped['未确认比例、缺铺铜或不支持的参考面'] += len(invalid)
        out['plane_sources']=[pid for pid,s in zip(out['plane_sources'],out['planes']) if tuple(s[:2]) not in invalid]
        out['planes'] = [s for s in out['planes'] if tuple(s[:2]) not in invalid]
        out['strokes'] = [s for s in out['strokes'] if (s[2],s[1]) not in invalid]
    if b.counts['TEARDROP']:
        skipped['TEARDROP']=b.counts['TEARDROP']
    out['skipped'] = dict(skipped)
    return out
