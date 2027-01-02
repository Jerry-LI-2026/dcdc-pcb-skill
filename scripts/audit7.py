"""Read-only, board-neutral seven-point layout screening. Python 3.10+, Shapely 2."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
import html
from itertools import combinations
import json
import math
from pathlib import Path
from zipfile import BadZipFile
try:
    from shapely import Point, LineString, Polygon, box, STRtree, union_all, make_valid
    from shapely.affinity import rotate, scale
    from shapely.errors import GEOSException
except ImportError:
    raise SystemExit('需要 Shapely 2。请运行 python -m pip install "shapely>=2,<3"')
from board7 import convert
from copper import copper_report
from net_alias import resolve_names
from layout_context import classify, describe, corridors, LABELS
from parallel import Trace, measure, straight_runs

NAMES = ['过孔扇出','立碑风险','焊盘间穿线','同网直连','跨参考面缺口','平行串扰风险','走线角度']
HINTS = ['复核过孔避空是否连成槽，兼顾散热和载流。','核对两端接铜、钢网及焊接热平衡。',
         '复核阻焊、耦合与返修空间。','结合封装及载流判断，功率脚或散热焊盘可保留直连。',
         '回到铺铜层核实连续回流和换层条件。','结合边沿、参考面及差分意图判断，未计算实际串扰。',
         '核实逃线、紧凑回路及工艺，避免不必要的锐角。']


@dataclass
class Limits:
    via_gap: float = .30
    ratio: float = 2
    pad_gap: float = .8
    void: float = .5
    parallel: float = 3
    gap: float = .5
    angle: float = 2
    pin_pitch: float = 3.0
    pin_clearance: float = .15


def check_numbers(*values):
    if any(type(x) not in (float,int) or not math.isfinite(x) or abs(x)>1e7 for x in values):
        raise ValueError('坐标或尺寸无效')


def positive(*values):
    check_numbers(*values)
    if min(values)<=0:
        raise ValueError('尺寸必须为正')


def pad_shape(x,y,w,h,angle,shape):
    positive(w,h)
    check_numbers(x,y,angle)
    if shape=='RECT':
        g=box(-w/2,-h/2,w/2,h/2)
    elif shape=='ELLIPSE':
        g=scale(Point(0,0).buffer(1),w/2,h/2)
    elif shape=='OVAL':
        a,b=max(0,w-h)/2,max(0,h-w)/2
        g=LineString([(-a,-b),(a,b)]).buffer(min(w,h)/2)
    else:
        raise ValueError('仅支持 RECT / ELLIPSE / OVAL')
    from shapely.affinity import translate
    return translate(rotate(g,angle,origin=(0,0)),x,y)


def validate_refs(refs):
    for layer, pair in refs.items():
        if not isinstance(pair, (tuple, list)) or len(pair)!=2:
            raise ValueError('参考映射须为 [参考层号, 参考网名]')
        target, net = pair
        if type(layer)!=int or type(target)!=int or layer==target or min(layer,target)<1:
            raise ValueError('无效参考层：走线层与参考层须为不同的正整数')
        if not isinstance(net,str) or not net.strip():
            raise ValueError('参考网名须为非空字符串')


def exits(g, attached, axes, traces):
    """Count distinct crossings, including a trace split exactly on the boundary."""
    ports=defaultdict(dict)
    for i in sorted(attached):
        line=axes[i]
        cross=line.intersection(g.boundary)
        for p in getattr(cross,'geoms',[cross]):
            if p.is_empty or p.geom_type!='Point':
                continue
            key=(round(p.x,8),round(p.y,8))
            # Sample the two neighbouring intervals, not the whole segment.
            dist=line.project(p)
            for sign,room in [(-1,dist),(1,line.length-dist)]:
                if room<=1e-9:
                    continue
                q=line.interpolate(dist+sign*min(1e-7,room/2))
                side='inside' if g.contains(q) else 'outside'
                if g.boundary.distance(q)>1e-10:
                    ports[key].setdefault(side,[]).append(traces[i])
    return [dict(xy_mm=xy,width_mm=max(t.width for t in pair['outside']),
                 ids=sorted({t.uid for group in pair.values() for t in group}))
            for xy,pair in ports.items() if 'inside' in pair and 'outside' in pair]


def audit(doc, refs=None, limits=None, net_refs=None, compare=False, paths=(), resolve_aliases=False, rails=(), stroke_unit=None):
    doc,aliases=resolve_names(doc,resolve_aliases)
    refs=refs or {}
    validate_refs(refs)
    canonical={n:r['declared'][0] for r in aliases if r['applied'] for n in r['names']}
    refs={layer:(k,canonical.get(n,n)) for layer,(k,n) in refs.items()}
    mapped={}
    for (layer,signal),target in (net_refs or {}).items():
        validate_refs({layer:target})
        key=(layer,canonical.get(signal,signal))
        value=(target[0],canonical.get(target[1],target[1]))
        if key in mapped and mapped[key]!=value:
            raise ValueError('网络别名参考铜配置冲突')
        mapped[key]=value
    net_refs=mapped
    for (layer,signal),target in net_refs.items():
        validate_refs({layer:target})
        if not isinstance(signal,str) or not signal.strip() or signal==target[1]:
            raise ValueError('待检查网络必须非空且不同于参考网')
    def ref_for(layer,net):
        return net_refs.get((layer,net),refs.get(layer))
    c=limits or Limits()
    check_numbers(*asdict(c).values())
    if min(asdict(c).values())<0 or c.ratio<=1 or c.angle>=22.5:
        raise ValueError('阈值须非负，ratio > 1，angle < 22.5')
    if doc.get('unit')!='mm':
        raise ValueError('通用 JSON 必须声明 unit 为 mm')
    if any(type(n)!=int or n<0 for n in doc.get('skipped',{}).values()):
        raise ValueError('无效跳过计数')
    findings=[[] for _ in NAMES]
    covered=[0]*7
    skipped=Counter(doc.get('skipped',{}))
    ids=set()

    def identity(uid,net,layer):
        if not isinstance(uid,str) or not uid.strip() or uid in ids:
            raise ValueError('重复或无效图元 ID')
        if not isinstance(net,str) or type(layer)!=int or layer<=0:
            raise ValueError('网络或层号无效')
        ids.add(uid)

    def hit(rule,layer,where,objects,reason):
        findings[rule-1].append(dict(layer=layer,xy_mm=[round(where.x,4),round(where.y,4)],
             objects=objects,reason=reason))

    traces=[]; nets=[]; axes=[]; copper=[]
    ends=defaultdict(list)
    for uid,net,layer,x,y,u,v,w in doc.get('lines',[]):
        identity(uid,net,layer)
        if not net.strip():
            net=""
        check_numbers(x,y,u,v)
        positive(w,math.hypot(u-x,v-y))
        t=Trace(uid,layer,complex(x,y),complex(u,v),w)
        axis=LineString([(x,y),(u,v)])
        i=len(traces)
        traces.append(t); nets.append(net); axes.append(axis); copper.append(axis.buffer(w/2))
        covered[6]+=1
        angle=math.degrees(math.atan2(v-y,u-x))%180
        if abs(angle-round(angle/45)*45)>c.angle:
            hit(7,layer,axis.centroid,[uid,net],f'方向 {angle:.2f}°，偏离 45° 网格')
        if net:
            ends[layer,net,x,y].append((i,t.direction))
            ends[layer,net,u,v].append((i,-t.direction))
        else:
            skipped['无网走线，跳过依赖网络的判断']+=1
    for (layer,net,x,y),parts in ends.items():
        if len(parts)!=2:
            continue
        (i,a),(j,b)=parts
        angle=math.degrees(math.acos(max(-1,min(1,(a*b.conjugate()).real))))
        if angle<=90+c.angle:
            hit(7,layer,Point(x,y),[traces[i].uid,traces[j].uid,net],f'连接处内角 {angle:.2f}°')
    tree=STRtree(copper)

    # Rules 4 and 6 operate on continuous runs. Keep original edges for other rules.
    by_net=defaultdict(list)
    for t,net in zip(traces,nets):
        if net:
            by_net[net].append(t)
    runs=[]; run_nets=[]; run_index={}
    layer_counts=Counter()
    comparable_pairs=0
    for net,lines in by_net.items():
        net_runs=straight_runs(lines)
        for t in net_runs:
            run_index.update((uid,len(runs)) for uid in t.ids)
            runs.append(t)
            run_nets.append(net)
            comparable_pairs+=layer_counts[t.layer]
        layer_counts.update(t.layer for t in net_runs)
    # Retain the historical count of input lines screened, separate from pair count.
    covered[5]=sum(map(len,by_net.values()))

    # Rule 1: find near-collinear triples by the neighbours of a middle via.
    vias=doc.get('vias',[])
    roles=classify(nets+[v[1] for v in vias if isinstance(v[1],str)]+
                   [p[2] for field in ('pads','free_pads') for p in doc.get(field,[]) if isinstance(p[2],str)]+
                   [r[1] for field in ('fills','planes') for r in doc.get(field,[]) if isinstance(r[1],str)],
                   doc.get('net_roles',{}))
    via_names={v[0]:v[1] for v in vias}
    rings=[]
    for uid,net,x,y,d in vias:
        identity(uid,net,1)
        check_numbers(x,y); positive(d)
        rings.append(Point(x,y).buffer(d/2))
    vt=STRtree(rings)
    if len(vias)>=3:
        covered[0]=len(vias)
    for i,(uid,net,x,y,d) in enumerate(vias):
        near=[]
        for j in vt.query(rings[i].buffer(c.via_gap)):
            if i==j:
                continue
            name,_,u,v,diam=vias[j]
            vec=complex(u-x,v-y)
            gap=abs(vec)-(d+diam)/2
            if abs(vec)>0 and gap<=c.via_gap+1e-9:
                near.append((name,vec/abs(vec),gap))
        for (a,p,g),(b,q,h) in combinations(sorted(near),2):
            if (p*q.conjugate()).real <= -math.cos(math.radians(10)):
                hit(1,'贯通',Point(x,y),[a,uid,b],f'连续三孔，孔环铜边距 {g:.3f} / {h:.3f} mm')
                names=[via_names[key] for key in (a,uid,b)]
                findings[0][-1].update(networks=names,context=describe(names,roles,via=True))
                break

    balance=[]
    groups=defaultdict(list)
    for ref,num,net,layer,x,y,w,h,angle,shape in doc.get('pads',[]):
        if not isinstance(ref,str) or not ref.strip() or not isinstance(net,str) or type(layer)!=int or layer<=0:
            raise ValueError('焊盘位号、网络或层号无效')
        if not net.strip():
            net=""
        g=pad_shape(x,y,w,h,angle,shape)
        attached={int(i) for i in tree.query(g,predicate='intersects')
                  if (layer==12 or layer==traces[i].layer) and net and nets[i]==net
                  and axes[i].intersects(g)}
        groups[ref].append((str(num),net,layer,g,attached))

    for ref,pads in groups.items():
        skipped['缺网络的焊盘']+=sum(not p[1] for p in pads)
        for (a,na,la,ga,ta),(b,nb,lb,gb,tb) in combinations(pads,2):
            pair=[ref+'.'+a,ref+'.'+b]
            if not na or not nb:
                continue
            middle=LineString([ga.centroid,gb.centroid]).centroid
            if na==nb:
                if la!=lb and 12 not in (la,lb):
                    continue
                covered[3]+=1
                if ga.distance(gb)<=c.pad_gap:
                    common={run_index[traces[i].uid] for i in ta} & {run_index[traces[i].uid] for i in tb}
                    for i in sorted(common):
                        label='同一段铜线' if len(runs[i].ids)==1 else '连续共线铜线'
                        hit(4,runs[i].layer,middle,pair+[na,*runs[i].ids],
                            f'{label}连接两盘，盘距 {ga.distance(gb):.3f} mm，按用途判断')
                continue
            if len(pads)!=2 or la!=lb or la not in (1,2):
                continue
            # Geometry-only proxy, not a prediction of solder defects.
            covered[1]+=1
            ports=[exits(ga,ta,axes,traces),exits(gb,tb,axes,traces)]
            wa,wb=[sum(p['width_mm'] for p in side) for side in ports]
            balance.append(dict(pads=pair,ports=ports,widths_mm=[wa,wb]))
            if not min(wa,wb):
                skipped['至少一端无可核实的同网出口，不能比较接线宽度']+=1
            if (max(ga.area,gb.area)/min(ga.area,gb.area)>=c.ratio or
                    (min(wa,wb)>0 and max(wa,wb)/min(wa,wb)>=c.ratio)):
                hit(2,la,middle,pair,f'焊盘面积 {ga.area:.3f} / {gb.area:.3f} mm²，接线宽度和 {wa:.3f} / {wb:.3f} mm')
            covered[2]+=1
            gap=ga.union(gb).convex_hull.difference(ga.union(gb))
            for i in sorted(tree.query(gap,predicate='intersects')):
                if traces[i].layer==la and nets[i] and nets[i] not in (na,nb) and axes[i].intersects(gap):
                    hit(3,la,axes[i].intersection(gap).centroid,pair+[traces[i].uid,nets[i]],'异网线中心经过两焊盘间区域')

    multi=corridors(groups,traces,nets,tree,axes,c.pin_pitch,c.pin_clearance)
    skipped['多引脚相邻焊盘对缺网络']+=multi['unknown_pairs']
    skipped['多引脚穿线记录缺网络']+=multi['levels'].get('网络待确认',0)
    covered[2]+=multi['checked']-multi['unknown_pairs']
    for row in multi['observations']:
        if row['level'] in ('接触或重叠','低于筛选值'):
            hit(3,row['layer'],Point(row['xy_mm']),row['pads']+[row['uid'],row['net']],
                f"多引脚间穿线，估算铜边距 {row['gap_mm']:.6f} mm，{row['level']}")
    regions=defaultdict(list)
    for layer,net,shell,holes in doc.get('planes',[]):
        for ring in [shell,*holes]:
            for x,y in ring:
                check_numbers(x,y)
        poly=Polygon(shell,holes)
        if not poly.is_valid:
            skipped['参考面存在几何修复，需核图']+=1
            poly=make_valid(poly)
        if poly.area<=0:
            raise ValueError('空参考铜区')
        regions[layer,net].append(poly)
    planes={key:union_all(parts) for key,parts in regions.items()}
    if compare and not planes:
        raise ValueError('未解析到可对照的填充铜，请核实铺铜数据和倍率')
    unknown=set(net_refs)-{(t.layer,net) for t,net in zip(traces,nets)}
    if unknown:
        raise ValueError(f'未找到指定层的信号走线：{sorted(unknown)}')
    projections=defaultdict(Counter)
    for i,t in enumerate(traces):
        if compare and nets[i] and t.layer in (1,2):
            for (layer,ground),region in planes.items():
                if layer!=3-t.layer:
                    continue
                key=(t.layer,nets[i],layer,ground)
                projections[key]['total']+=axes[i].length
                projections[key]['covered']+=axes[i].intersection(region).length
        if not nets[i]:
            continue
        ref=ref_for(t.layer,nets[i])
        if not ref or ref not in planes:
            skipped['无已确认参考铜的线段']+=1
        elif nets[i]!=ref[1]:
            covered[4]+=1
            cuts=axes[i].difference(planes[ref])
            for part in getattr(cuts,'geoms',[cuts]):
                if not part.is_empty and part.length>0 and part.length>=c.void:
                    edge=any(part.distance(Point(p))<1e-8 for p in axes[i].coords)
                    kind='端部或整段缺铜' if edge else '跨内部缺口'
                    hit(5,t.layer,part.centroid,[t.uid,nets[i]],f'{kind}，投影超出 {ref[0]} 层 {ref[1]} 铜区 {part.length:.3f} mm')

    # Conservative bounds for spatial filtering; measure uses exact axes.
    boxes=[box(min(t.a.real,t.b.real)-t.width/2, min(t.a.imag,t.b.imag)-t.width/2,
               max(t.a.real,t.b.real)+t.width/2, max(t.a.imag,t.b.imag)+t.width/2)
           for t in runs]
    run_tree=STRtree(boxes)
    for i,t in enumerate(runs):
        for j in sorted(run_tree.query(boxes[i].buffer(c.gap+1e-9))):
            if j<=i or run_nets[j]==run_nets[i]:
                continue
            m=measure(t,runs[j])
            if m and m['gap_mm']<=c.gap and (m['length_mm']>=c.parallel or m['gap_mm']<=0):
                hit(6,t.layer,LineString(m['on_first_mm']).centroid,m['ids']+[run_nets[i],run_nets[j]],
                    f"同层平行 {m['length_mm']:.3f} mm，铜边距 {m['gap_mm']:.3f} mm")
                findings[5][-1]['context']=describe([run_nets[i],run_nets[j]],roles)
    rules=[]
    for index,(label,items,n) in enumerate(zip(NAMES,findings,covered),1):
        if index==5:
            items.sort(key=lambda item: not item['reason'].startswith('跨内部'))
        state='按场景复核' if items and index==4 else '候选' if items else '所查范围未命中' if n else '待确认'
        if index==3 and not items and multi['levels'].get('网络待确认'):
            state='待确认'
        if index==6 and not comparable_pairs:
            state='无适用对象' if traces and '' not in nets and not any(doc.get('skipped',{}).values()) else '待确认'
        rules.append(dict(id=index,name=label,status=state,checked=n,count=len(items),items=items,hint=HINTS[index-1]))
    rules[5]['comparable_pairs']=comparable_pairs
    missing=sorted({t.layer for t,net in zip(traces,nets)
                    if net and ref_for(t.layer,net) not in planes})
    follow=[]
    if missing:
        follow.append(dict(rule=5,layers=missing,action='核实走线层 '+str(missing)+
                           ' 的参考层、网络、坐标倍率与实际铺铜，未覆盖部分待确认。'))
    if findings[4]:
        follow.append(dict(rule=5,action='按坐标回查参考铜，先看内部缺口，再判断端部避空与回流绕行。'))
    if findings[3]:
        follow.append(dict(rule=4,action='核实同网引脚的载流、散热与阻焊条件，保留合理直连。'))
    pending=[r['id'] for r in rules if r['status']=='待确认' and not (missing and r['id']==5)]
    if multi['levels'].get('网络待确认'):
        follow.append(dict(rule=3,action='先补齐多引脚焊盘和走线网名，再判断是否异网穿线。'))
    if pending:
        follow.append(dict(rules=pending,action=f'第 {pending} 项缺少可比较对象，核对输入覆盖范围与适用性。'))
    coverage=[dict(layer=k[0],signal=k[1],target=k[2],ground=k[3],
                   length_mm=round(v['total'],5),covered_mm=round(v['covered'],5))
              for k,v in sorted(projections.items())]
    free=[]
    for uid,num,n,l,x,y,w,h,angle,shape in doc.get('free_pads',[]):
        identity(uid,n,l)
        if l not in (1,2,12) or not n.strip():
            raise ValueError('独立焊盘层号或网络无效')
        metal=pad_shape(x,y,w,h,angle,shape)
        drill=doc.get('free_drills',{}).get(uid)
        if drill is not None:
            positive(drill)
            if l!=12 or drill>=min(w,h):
                raise ValueError('独立通孔尺寸或层号无效')
            metal=metal.difference(Point(x,y).buffer(drill/2))
        free.append((uid,n,l,metal))
    geometry=copper_report(doc,traces,nets,copper,rings,groups,paths,free,roles,rails,stroke_unit)
    geometry['aliases']=aliases
    return dict(geometry=geometry,multi_pin=multi,net_roles=roles,balance=balance,coverage=coverage,pour_nets=doc.get('pour_nets',[]),
                net_reference=[[k,n,*v] for (k,n),v in net_refs.items()],
                title=doc.get('title','PCB'),unit='mm',thresholds=asdict(c),follow_up=follow,
                reference={str(k):v for k,v in refs.items()},skipped={k:v for k,v in skipped.items() if v},rules=rules)

def render(report):
    def esc(s):
        return html.escape(str(s))
    parts=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PCB 七项复核</title><style>
body{background:#f0f5f8;color:#142f42;max-width:1050px;margin:3% auto;padding:0 18px;
font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif}h1{font-size:26px;margin:0}
b{color:#086858}details{background:white;padding:16px;margin:12px 0;border-radius:10px}
summary{cursor:pointer;font-weight:bold;font-size:17px}small,p{color:#465f71}
table{width:100%;text-align:left;font-size:14px;border-collapse:collapse}
td,th{padding:7px;border-bottom:1px solid #dee6ed;overflow-wrap:anywhere}th{background:#eef5fa}
div{overflow:auto}strong{color:#9e4d12}small{overflow-wrap:anywhere}</style>
<b>PCB　/　七项布线与装配复核</b>''',f'<h1>{esc(report["title"])}</h1>',
        '<p>下列为几何筛查候选，按原坐标方向显示，单位 mm。未命中仅适用于已覆盖的图元。未执行原生 DRC 或电气仿真。</p>']
    if report['skipped']:
        parts.append('<strong>覆盖限制　'+' · '.join(f'{esc(k)} × {v}' for k,v in report['skipped'].items())+'</strong>')
    if report['follow_up']:
        parts.append('<h2>建议补证</h2><ul>'+''.join('<li>'+esc(task['action'])+'</li>'
                     for task in report['follow_up'])+'</ul>')
    parts.append('<p>网络类别按名称推测或按显式输入指定，仅帮助排序。地网孔组仍保留几何提示。</p>')
    for r in report['rules']:
        parts.append(f'<details{" open" if 0<r["count"]<=3 else ""}><summary>{r["id"]:02}　{r["name"]}　'
                     f'<b>{r["status"]} · {r["count"]} 条</b></summary><p>{r["hint"]}</p>')
        if r['id']==6:
            parts.append(f'<p>同层异网可比较直线对数：{r["comparable_pairs"]}（连续共线段合并后）</p>')
        if r['items']:
            parts.append('<div><table><tr><th>层</th><th>位置 (mm)</th><th>图元 / 网络</th><th>证据</th></tr>')
            for item in r['items']:
                fields=[item['layer'],item['xy_mm'],' / '.join(item['objects']),item['reason']]
                if item.get('context'):
                    fields[-1]+=' · '+' / '.join(item.get('networks',[]))+' '+item['context']
                parts.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in fields)+'</tr>')
            parts.append('</table></div>')
        parts.append('</details>')
    geometry=report['geometry']
    if any(geometry.values()):
        parts.append('<h2>铜几何复核</h2><p>填充面积为单图元轮廓面积。STROKE 仅为铺铜中心线提示，不作面积证据。路径只表示同网铜几何相交，未建模泪滴、实际电流分配和寄生参数。未找到路径需回查原图。七项的线宽和平行判据仍按直线计算。</p>')
    def table(title,headers,rows,opened=True):
        if rows:
            parts.append(f'<details{" open" if opened else ""}><summary>{title} · {len(rows)}</summary><div><table><tr>'+
                         ''.join('<th>'+esc(h)+'</th>' for h in headers)+'</tr>')
            for row in rows:
                parts.append('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>')
            parts.append('</table></div></details>')
    if any(i['applied'] for i in geometry['aliases']):
        parts.append('<strong>当前是别名对照结果，需与严格匹配报告和 EDA 网络高亮核对。</strong>')
    def leg_text(q):
        return q['start']+' → '+q['end']+' · '+q['net']+(' → '+q['end_net'] if 'end_net' in q else '')+' · '+q['status']
    table('供电与回流分段核验',['供电','回流','配对结果'],[
        [leg_text(v['feed']),leg_text(v['return']),v['status']] for v in geometry.get('rails',[])])
    if geometry.get('ground_pairs'):
        parts.append('<p>地网按名称、角色或指定回流端列出。共用器件不代表内部导通，未见重叠也不能证明隔离。需核对原理图、外接线和有意的跨网连接。间距为已建模同层图形估计。</p>')
    table('地网与回流域',['网络','共用器件引脚','异网面积重叠','最近图元 / mm'],[
        ['、'.join(v['nets']), '，'.join('/'.join(left)+' ↔ '+'/'.join(right) for left,right in v['shared_parts'].values()) or '未见',
         '，'.join('/'.join(pair) for pair in v['overlaps']) or '未见',
         '/'.join(v['nearest']['ids'])+' · '+str(v['nearest']['distance_mm']) if v['nearest'] else '未计算']
        for v in geometry.get('ground_pairs',[])])
    table('网名核验',['原始拼写','NET 声明','共端点数','处理'],[
        [' / '.join(i['names']),' / '.join(i['declared']),len(i['joints']),i['decision']] for i in geometry['aliases']])
    table('独立焊盘',['图元','网络','层','中心 mm','同网铜接触'],[
        [i['id'],i['net'],i['layer'],i['xy_mm'],' / '.join(i['contacts']) or '待确认'] for i in geometry['free_pads']])
    if geometry.get('stroke_checks'):
        parts.append('<p>热焊盘按同网、同层、所属铺铜和唯一锚点核对。SOLID 参数不作线宽。单位未知时不扩宽，指定宽度也只作提示。</p>')
        table('连接线宽度溯源',['图元','锚点 / 所属铜区','字段','原值','单位','端距 mm'],[
            [v['id'],(v['anchor'] or '待核')+' / '+str(v['owner']),v['source'],
             v['raw_width'] if v['raw_width'] is not None else '未知',v['unit'] or '待核',
             v['gap_mm'] if v['gap_mm'] is not None else '待核'] for v in geometry['stroke_checks']],opened=False)
    table('同网路径',['网络','端点','结论','图元与层'],[
        [p['net'],p['start']+' → '+p['end'],p['status'],
         ' → '.join(v['id']+' ('+str(v['layer'])+')' for v in p['path']) or
         ('最近图元 '+' / '.join(p['nearby']['ids'])+'，模型间距 '+str(p['nearby']['distance_mm'])+' mm，非实测断口' if p['nearby'] else '需补证')]
         for p in geometry['paths']])
    table('热焊盘连接线候选',['图元','层 / 网络','锚点','所属铜区','宽度 mm','端距 mm'],[
        [i['id'],str(i['layer'])+' / '+i['net'],i['anchor'],i['owner']+' / '+i['plane'],i['width_mm'],i['gap_mm']]
        for i in geometry['spokes']])
    table('底层有网焊盘',['焊盘','网络','中心 mm','相交同网图元'],[
        [p['pad'],p['net'],p['xy_mm'],' / '.join(p['contacts']) or '待确认'] for p in geometry['bottom']])
    table('独立填充铜',['图元','层','网络','面积 mm²'],[
        [p['id'],p['layer'],p['net'],p['area_mm2']] for p in geometry['fills']])
    multi=report['multi_pin']
    if multi['checked']:
        parts.append(f"<details><summary>多引脚间穿线 · {multi['checked']} 对相邻焊盘 · {multi['unique_lines']} 个走线图元</summary>")
        parts.append(f"<p>最大中心距 {report['thresholds']['pin_pitch']} mm，筛选值 {report['thresholds']['pin_clearance']} mm。"
                     f"网络不全的焊盘对 {multi['unknown_pairs']}。按线段与焊盘对记次，普通穿线不计为候选。{esc(multi['levels'])}</p>")
        parts.append('<table><tr><th>层 / 焊盘</th><th>图元 / 网络</th><th>位置 mm</th><th>估算铜边距 mm</th><th>结果</th></tr>')
        for row in multi['observations']:
            fields=[str(row['layer'])+' / '+'、'.join(row['pads']),row['uid']+' / '+row['net'],
                    row['xy_mm'],row['gap_mm'],row['level']]
            parts.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in fields)+'</tr>')
        parts.append('</table></details>')
    parts.append('<details><summary>网络类别与来源</summary><table>')
    for net,v in report['net_roles'].items():
        parts.append(f"<tr><td>{esc(net)}</td><td>{LABELS[v['role']]}</td><td>{v['source']}</td></tr>")
    parts.append('</table></details>')
    if report.get('pour_nets'):
        parts.append('<p>工程铺铜（层 / 网络） '+esc('，'.join(f'{k} / {n}' for k,n in report['pour_nets']))+'</p>')
    if report.get('coverage'):
        parts.append('<details><summary>多地网投影对照 · 不推断实际参考网</summary>'
                     '<p>仅统计相对外层已解析填充铜与走线中心线重合的长度，不能证明回流连续。</p>'
                     '<table><tr><th>层 / 信号</th><th>对层 / 铜网</th><th>重合 / 走线总长 (mm)</th></tr>')
        for r in report['coverage']:
            parts.append(f"<tr><td>{r['layer']} / {esc(r['signal'])}</td><td>{r['target']} / {esc(r['ground'])}</td>"
                         f"<td>{r['covered_mm']} / {r['length_mm']}</td></tr>")
        parts.append('</table></details>')
    if report.get('balance'):
        parts.append('<details><summary>立碑复核 · 焊盘边界出口</summary><table><tr><th>焊盘</th><th>两端出口宽度和 (mm)</th><th>出口图元</th></tr>')
        for row in report['balance']:
            ids=['、'.join('+'.join(p['ids']) for p in side) or '待确认' for side in row['ports']]
            parts.append('<tr><td>'+esc(' / '.join(row['pads']))+'</td><td>'+
                         ' / '.join(f'{w:.3f}' if w else '待确认' for w in row['widths_mm'])+
                         '</td><td>'+esc(' / '.join(ids))+'</td></tr>')
        parts.append('</table></details>')
    parts.append('<p>逐网参考 '+esc(report.get('net_reference',[]))+'</p>')
    parts.append('<small>筛选参数 '+esc(report['thresholds'])+'　参考层配置 '+esc(report['reference'])+'</small></html>')
    return ''.join(parts)


def main():
    cli=argparse.ArgumentParser(description="通用 PCB 七项只读几何复核")
    cli.add_argument('source',type=Path,help='嘉立创 .epro / .epro2 / .epru 或 mm JSON')
    cli.add_argument('--resolve-aliases',action='store_true',help='仅对照唯一声明且同层端点重合的大小写变体')
    cli.add_argument('--rail',nargs=4,action='append',default=[],metavar=('SRC','RET','OUT','BACK'),
                     help='源电源 源回流 负载电源 负载回流，可重复')
    cli.add_argument('--stroke-unit',choices=('mil','mm'),help='仅在独立核实 strokeWidth 单位后指定')
    cli.add_argument('--trace',nargs=2,action='append',default=[],metavar=('FROM','TO'),help='同网端点，例如 R1.1 U1.2，可重复')
    cli.add_argument('--role',action='append',default=[],metavar='NET=analog',help='网络角色 ground/power/analog/digital/unknown，可重复')
    cli.add_argument('--pcb',help='多板工程内准确板名')
    cli.add_argument('--ref',action='append',default=[],metavar='1:15:NET',help='走线层:参考层:参考网，可重复')
    cli.add_argument('--net-ref',action='append',default=[],metavar='1:2:AGND:TX',help='走线层:参考层:参考网:信号，优先于整层设置')
    cli.add_argument('--compare-planes',action='store_true',help='对照上下外层铜覆盖，不指定信号参考网')
    cli.add_argument('--pour-scale',type=float,help='已核准的 POURED 坐标至 mil 的倍率')
    cli.add_argument('--html',type=Path,help='写新 HTML 文件，省略时输出 JSON')
    cli.add_argument('--pin-pitch',type=float,default=3.,help='多引脚相邻焊盘最大中心距 mm，默认 3')
    cli.add_argument('--pin-clearance',type=float,default=.15,help='多引脚铜边距低于该值列为候选，默认 0.15 mm')
    for key,default in asdict(Limits()).items():
        if key in ('pin_pitch','pin_clearance'):
            continue
        cli.add_argument('--'+key.replace('_','-'),type=float,default=default)
    a=cli.parse_args()
    try:
        net_refs={}
        for spec in a.net_ref:
            source,target,ground,signal=spec.split(':',3)
            key=(int(source),signal)
            if key in net_refs:
                raise ValueError('重复指定信号参考网')
            net_refs[key]=(int(target),ground)
        refs={}
        for ref in a.ref:
            layer,target,net=ref.split(':',2)
            if int(layer) in refs:
                raise ValueError('重复指定走线层')
            refs[int(layer)]=(int(target),net)
        if a.source.suffix.lower()=='.json':
            if a.pcb or a.pour_scale is not None:
                raise ValueError('通用 JSON 不使用 --pcb 或 --pour-scale')
            doc=json.loads(a.source.read_text(encoding='utf-8-sig'))
            if not refs:
                mapping=doc.get('references',{})
                if not isinstance(mapping,dict):
                    raise ValueError('参考映射 references 须为对象')
                for k,v in mapping.items():
                    if not k.isascii() or not k.isdigit() or int(k) in refs:
                        raise ValueError('参考映射中的走线层须为唯一正整数')
                    refs[int(k)]=v
        else:
            if a.pour_scale is not None:
                positive(a.pour_scale)
            validate_refs(refs)
            if a.compare_planes and not a.pour_scale:
                raise ValueError('对照实际铺铜需先核实并提供 --pour-scale')
            doc=convert(a.source,a.pcb,refs,a.pour_scale,net_refs.values(),a.compare_planes)
        overrides={}
        for spec in a.role:
            net,role=spec.rsplit('=',1)
            if net in overrides:
                raise ValueError('重复指定网络角色')
            overrides[net]=role
        if overrides:
            doc['net_roles']={**doc.get('net_roles',{}),**overrides}
        result=audit(doc,refs,Limits(**{key:getattr(a,key) for key in asdict(Limits())}),net_refs,a.compare_planes,a.trace,a.resolve_aliases,a.rail,a.stroke_unit)
        if a.html:
            if a.html.suffix.lower()!='.html':
                raise ValueError('报告必须是 .html 文件')
            content=render(result)
            with a.html.open('x',encoding='utf8') as f:
                f.write(content)
            print(a.html)
        else:
            print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    except (KeyError,TypeError,IndexError,AttributeError,ValueError,ArithmeticError,OSError,GEOSException,RuntimeError,BadZipFile) as exc:
        cli.error(str(exc))


if __name__=='__main__':
    main()
