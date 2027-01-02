"""Explain geometric candidates without treating inferred net names as electrical facts."""
import re
from collections import Counter
from shapely import Point, STRtree, box
from shapely.ops import nearest_points

LABELS = dict(ground='地网', power='电源', analog='模拟', digital='数字', unknown='待确认')


def infer(net):
    name = net.upper()
    if re.fullmatch(r'(?:[APDS]?GND|VSS)(?:_?\d+)?', name):
        return 'ground'
    if re.fullmatch(r'(?:[AD]?V(?:CC|DD)|VIN|VBUS|SUPPLY)(?:_?[0-9.]+V?\d*)?|[+-]?\d+(?:\.\d+)?V\d*(?:_\d+)?', name):
        return 'power'
    if re.match(r'^(ADC|DAC|AIN|AOUT|VREF|ISENSE|VSENSE)(?:\d|_|$)', name):
        return 'analog'
    if re.match(r'^(GPIO|PWM|EPWM|SPI|UART|I2C|SCL|SDA|CLK|MOSI|MISO|SCK)(?:\d|_|$)', name):
        return 'digital'
    return 'unknown'


def classify(names, overrides):
    known = {s for s in names if s.strip()}
    if not isinstance(overrides, dict):
        raise ValueError('net_roles 须为网络名到类别的映射')
    for net, role in overrides.items():
        if net not in known or not isinstance(role,str) or role not in LABELS:
            raise ValueError(f'未识别的网络或类别：{net} / {role}')
    return {s:dict(role=overrides.get(s,infer(s)), source='指定' if s in overrides else '名称推测')
            for s in sorted(known)}


def describe(names, roles, via=False):
    kinds = [roles[n]['role'] if n.strip() else 'unknown' for n in names]
    if via:
        if set(kinds)=={'ground'}:
            if len(set(names))==1:
                return '同地网孔组，先查接地与散热用途，核对其他层避空'
            return '不同地网孔组，核对分区和隔离要求'
        if 'unknown' in kinds:
            return '孔组含未确认网络，回查用途与避空'
        return '含信号或电源孔，检查换层回流与避空'
    if set(kinds)=={'power'}:
        note='优先查载流和电源耦合'
    elif 'analog' in kinds and 'digital' in kinds:
        note='优先查采样时序与开关边沿'
    elif 'unknown' in kinds:
        note='先核实引脚功能'
    else:
        note='复核边沿和回流'
    return ' / '.join(LABELS[k] for k in kinds)+'，'+note


def corridors(groups, traces, nets, tree, axes, pitch, limit):
    """Closed diameter disk excludes diagonals. Count segment observations separately."""
    rows=[]
    checked=unmapped=0
    for ref,pads in groups.items():
        if len(pads)<3:
            continue
        centers=[p[3].centroid for p in pads]
        index=STRtree(centers)
        for i,center in enumerate(centers):
            x,y=center.x,center.y
            for j in sorted(index.query(box(x-pitch,y-pitch,x+pitch,y+pitch))):
                if j<=i:
                    continue
                a,na,la,ga,_=pads[i]
                b,nb,lb,gb,_=pads[j]
                dist=center.distance(centers[j])
                if dist>pitch+1e-9 or dist<1e-9 or ga.intersects(gb):
                    continue
                if la!=lb and 12 not in (la,lb):
                    continue
                mid=Point((x+centers[j].x)/2,(y+centers[j].y)/2)
                radius=dist/2+1e-8
                bounds=box(mid.x-radius,mid.y-radius,mid.x+radius,mid.y+radius)
                if any(k not in (i,j) and centers[k].distance(mid)<=radius and
                       pads[k][2] in (la,lb,12) for k in index.query(bounds)):
                    continue
                checked+=1
                if not na or not nb:
                    unmapped+=1
                gap=ga.union(gb).convex_hull.difference(ga.union(gb))
                for k in sorted(tree.query(gap,predicate='intersects')):
                    t=traces[k]
                    if la not in (12,t.layer) or lb not in (12,t.layer):
                        continue
                    if nets[k] and nets[k] in (na,nb):
                        continue
                    cut=axes[k].intersection(gap)
                    if cut.length<1e-8:
                        continue
                    nearest=min((ga,gb),key=axes[k].distance)
                    copper=axes[k].distance(nearest)-t.width/2
                    loc=nearest_points(axes[k],nearest)[0]
                    level=('网络待确认' if not (na and nb and nets[k]) else
                           '接触或重叠' if copper<=1e-9 else
                           '低于筛选值' if copper<limit-1e-9 else '仅记录')
                    rows.append(dict(pads=[ref+'.'+a,ref+'.'+b],uid=t.uid,net=nets[k],
                                     layer=t.layer,gap_mm=round(copper,6),level=level,
                                     xy_mm=[round(loc.x,5),round(loc.y,5)]))
    rows.sort(key=lambda row:(row['gap_mm'],row['uid']))
    return dict(checked=checked,unknown_pairs=unmapped,levels=dict(Counter(r['level'] for r in rows)),
                observations=rows,unique_lines=len({r['uid'] for r in rows}))
