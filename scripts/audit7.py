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
from parallel import Trace, measure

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


def audit(doc, refs=None, limits=None):
    refs=refs or {}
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

    # Rule 1: find near-collinear triples by the neighbours of a middle via.
    vias=doc.get('vias',[])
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
                break

    groups=defaultdict(list)
    for ref,num,net,layer,x,y,w,h,angle,shape in doc.get('pads',[]):
        if not isinstance(ref,str) or not ref.strip() or not isinstance(net,str) or type(layer)!=int or layer<=0:
            raise ValueError('焊盘位号、网络或层号无效')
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
                if ga.distance(gb)<=c.pad_gap and ta & tb:
                    for i in sorted(ta & tb):
                        hit(4,traces[i].layer,middle,pair+[na,traces[i].uid],
                            f'同一段铜线连接两盘，盘距 {ga.distance(gb):.3f} mm，按用途判断')
                continue
            if len(pads)!=2 or la!=lb or la not in (1,2):
                continue
            # Geometry-only proxy, not a prediction of solder defects.
            covered[1]+=1
            wa=sum(traces[i].width for i in ta)
            wb=sum(traces[i].width for i in tb)
            if not min(wa,wb):
                skipped['一端无同网直线，不能比较接线宽度']+=1
            if (max(ga.area,gb.area)/min(ga.area,gb.area)>=c.ratio or
                    (min(wa,wb)>0 and max(wa,wb)/min(wa,wb)>=c.ratio)):
                hit(2,la,middle,pair,f'焊盘面积 {ga.area:.3f} / {gb.area:.3f} mm²，接线宽度和 {wa:.3f} / {wb:.3f} mm')
            covered[2]+=1
            gap=ga.union(gb).convex_hull.difference(ga.union(gb))
            for i in sorted(tree.query(gap,predicate='intersects')):
                if traces[i].layer==la and nets[i] and nets[i] not in (na,nb) and axes[i].intersects(gap):
                    hit(3,la,axes[i].intersection(gap).centroid,pair+[traces[i].uid,nets[i]],'异网线中心经过两焊盘间区域')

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
    for i,t in enumerate(traces):
        if not nets[i]:
            continue
        ref=refs.get(t.layer)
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
        covered[5]+=1
        for j in sorted(tree.query(copper[i].buffer(c.gap))):
            if j<=i or not nets[j] or nets[j]==nets[i]:
                continue
            m=measure(t,traces[j])
            if m and m['gap_mm']<=c.gap and (m['length_mm']>=c.parallel or m['gap_mm']<=0):
                hit(6,t.layer,LineString(m['on_first_mm']).centroid,m['ids']+[nets[i],nets[j]],
                    f"同层平行 {m['length_mm']:.3f} mm，铜边距 {m['gap_mm']:.3f} mm")
    rules=[]
    for index,(label,items,n) in enumerate(zip(NAMES,findings,covered),1):
        if index==5:
            items.sort(key=lambda item: not item['reason'].startswith('跨内部'))
        state='按场景复核' if items and index==4 else '候选' if items else '所查范围未命中' if n else '待确认'
        rules.append(dict(id=index,name=label,status=state,checked=n,count=len(items),items=items,hint=HINTS[index-1]))
    missing=sorted({t.layer for t,net in zip(traces,nets)
                    if net and refs.get(t.layer) not in planes})
    follow=[]
    if missing:
        follow.append(dict(rule=5,layers=missing,action='核实走线层 '+str(missing)+
                           ' 的参考层、网络、坐标倍率与实际铺铜，未覆盖部分待确认。'))
    if findings[4]:
        follow.append(dict(rule=5,action='按坐标回查参考铜，先看内部缺口，再判断端部避空与回流绕行。'))
    if findings[3]:
        follow.append(dict(rule=4,action='核实同网引脚的载流、散热与阻焊条件，保留合理直连。'))
    pending=[r['id'] for r in rules if not r['checked'] and not (missing and r['id']==5)]
    if pending:
        follow.append(dict(rules=pending,action=f'第 {pending} 项缺少可比较对象，核对输入覆盖范围与适用性。'))
    return dict(title=doc.get('title','PCB'),unit='mm',thresholds=asdict(c),follow_up=follow,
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
    for r in report['rules']:
        parts.append(f'<details{" open" if 0<r["count"]<=3 else ""}><summary>{r["id"]:02}　{r["name"]}　'
                     f'<b>{r["status"]} · {r["count"]} 条</b></summary><p>{r["hint"]}</p>')
        if r['items']:
            parts.append('<div><table><tr><th>层</th><th>位置 (mm)</th><th>图元 / 网络</th><th>证据</th></tr>')
            for item in r['items']:
                fields=[item['layer'],item['xy_mm'],' / '.join(item['objects']),item['reason']]
                parts.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in fields)+'</tr>')
            parts.append('</table></div>')
        parts.append('</details>')
    parts.append('<small>筛选参数 '+esc(report['thresholds'])+'　参考层配置 '+esc(report['reference'])+'</small></html>')
    return ''.join(parts)


def main():
    cli=argparse.ArgumentParser(description="通用 PCB 七项只读几何复核")
    cli.add_argument('source',type=Path,help='嘉立创 .epro2 / .epru 或 mm JSON')
    cli.add_argument('--pcb',help='多板工程内准确板名')
    cli.add_argument('--ref',action='append',default=[],metavar='1:15:NET',help='走线层:参考层:参考网，可重复')
    cli.add_argument('--pour-scale',type=float,help='已核准的 POURED 坐标至 mil 的倍率')
    cli.add_argument('--html',type=Path,help='写新 HTML 文件，省略时输出 JSON')
    for key,default in asdict(Limits()).items():
        cli.add_argument('--'+key.replace('_','-'),type=float,default=default)
    a=cli.parse_args()
    try:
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
                refs={int(k):tuple(v) for k,v in doc.get('references',{}).items()}
        else:
            if a.pour_scale is not None:
                positive(a.pour_scale)
            doc=convert(a.source,a.pcb,refs,a.pour_scale)
        for source,(target,net) in refs.items():
            if type(target)!=int or source==target or min(source,target)<1 or not net.strip():
                raise ValueError('无效参考层')
        result=audit(doc,refs,Limits(**{key:getattr(a,key) for key in asdict(Limits())}))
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
