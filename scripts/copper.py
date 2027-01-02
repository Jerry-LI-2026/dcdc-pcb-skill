"""Read-only same-net copper geometry. No inference across components or disjoint islands."""
from collections import defaultdict, deque
from itertools import combinations
import math
from shapely import STRtree, Polygon, LineString, Point
from parallel import MIL


def copper_report(doc, traces, nets, copper, rings, groups, requests, free=(), roles=None, rails=(), stroke_unit=None):
    nodes=[]
    labels=defaultdict(list)
    def add(uid,net,layer,shape,kind):
        if not net.strip():
            return
        labels[uid].append(len(nodes))
        nodes.append((uid,net,layer,shape,kind))

    for t,n,g in zip(traces,nets,copper):
        add(t.uid,n,t.layer,g,'LINE')
    for (uid,n,*_),g in zip(doc.get('vias',[]),rings):
        add(uid,n,12,g,'VIA')
    for ref,pads in groups.items():
        for num,n,layer,g,_ in pads:
            add(ref+'.'+num,n,layer,g,'PAD')
    for uid,n,l,shape in free:
        add(uid,n,l,shape,'FREE_PAD')
    fills=[]
    for uid,n,layer,shell,holes in doc.get('fills',[]):
        if not isinstance(uid,str) or not uid.strip() or uid in labels or not isinstance(n,str) or not n.strip():
            raise ValueError('填充铜需要唯一 ID 和非空网名')
        if type(layer)!=int or layer not in (1,2):
            raise ValueError('仅支持外层填充铜')
        g=Polygon(shell,holes)
        if not g.is_valid or g.area<=0:
            raise ValueError(f'无效填充轮廓 {uid}')
        add(uid,n,layer,g,'FILL')
        fills.append(dict(id=uid,net=n,layer=layer,area_mm2=round(g.area,6),bounds_mm=list(g.bounds)))
    # A pour is a collection of islands. Never make an entire net a single vertex.
    island_owner={}
    owners=doc.get('plane_sources',[])
    for i,(layer,n,shell,holes) in enumerate(doc.get('planes',[])):
        g=Polygon(shell,holes)
        if g.is_valid and g.area>0:
            if i<len(owners) and n.strip():
                island_owner[len(nodes)]=owners[i]
            add(f'plane[{i}]',n,layer,g,'POURED')
    # Inner-layer centerlines require a matching filled layer, net and pour.
    targets={(nodes[i][2],nodes[i][1],pid) for i,pid in island_owner.items() if pid}
    for uid,n,layer,points in doc.get('strokes',[]):
        owner=doc.get('stroke_meta',{}).get(uid,(None,None))[0]
        supported=(type(layer)==int and (layer in (1,2) or
                   (15<=layer<=46 and (layer,n,owner) in targets)))
        if len(points)!=2 or not supported or uid in labels or not n.strip() or points[0]==points[1]:
            raise ValueError('无效铺铜连接线')
        add(uid,n,layer,LineString(points),'STROKE')
    tree=STRtree([v[3] for v in nodes])
    edges=defaultdict(set)
    hints=defaultdict(set)
    for i,(_,n,l,g,_) in enumerate(nodes):
        for idx in tree.query(g):
            j=int(idx)
            if j<=i:
                continue
            _,other,k,q,_=nodes[j]
            if other!=n or (l!=k and 12 not in (l,k)):
                continue
            if 'STROKE' in (nodes[i][4],nodes[j][4]):
                if g.intersects(q):
                    hints[i].add(j)
                    hints[j].add(i)
            elif g.intersection(q).area>1e-8:
                edges[i].add(j)
                edges[j].add(i)

    # Width units are independent of the polygon coordinate scale.
    if stroke_unit not in (None,'mil','mm'):
        raise ValueError('连接线宽度单位须为 mil 或 mm')
    checks=[]
    spokes=[]
    for i,(uid,n,layer,line,kind) in enumerate(nodes):
        if kind!='STROKE':
            continue
        owner,width=doc.get('stroke_meta',{}).get(uid,(None,None))
        info=doc.get('stroke_info',{}).get(uid,{})
        raw=info.get('raw_width',width)
        unit=stroke_unit if info else ('mil' if width is not None else None)
        valid=type(raw) in (int,float) and math.isfinite(raw) and raw>0
        width_mm=raw*(MIL if unit=='mil' else 1) if valid and unit else None
        check=dict(id=uid,net=n,layer=layer,owner=owner,raw_width=raw,
                   source=info.get('source','stroke_meta' if valid else '缺失'),
                   pour_parameter=info.get('pour_parameter'),unit=unit,width_mm=width_mm,
                   gap_mm=None,anchor=None,plane=None)
        checks.append(check)
        if not owner:
            continue
        coords=list(line.coords)
        for start,end in (coords,coords[::-1]):
            anchors=[k for k in hints[i] if nodes[k][4] in ('PAD','FREE_PAD','VIA')
                     and nodes[k][3].covers(Point(start))]
            if len(anchors)!=1:
                continue
            for key,pid in island_owner.items():
                name,net,l,region,_=nodes[key]
                if pid!=owner or net!=n or layer!=l:
                    continue
                gap=region.distance(Point(end))
                if region.distance(Point(start))<=gap:
                    continue
                if check['gap_mm'] is None or gap<check['gap_mm']:
                    check.update(gap_mm=round(gap,6),anchor=nodes[anchors[0]][0],plane=name)
                if width_mm is None or gap>width_mm/2+1e-8:
                    continue
                hints[i].add(key)
                hints[key].add(i)
                spokes.append(dict(id=uid,anchor=nodes[anchors[0]][0],plane=name,net=n,
                                   layer=layer,owner=owner,width_mm=width_mm,gap_mm=round(gap,6)))
    def route(start,end):
        for name in (start,end):
            if len(labels[name])!=1:
                raise ValueError(f'端点 {name} 不存在、无网名或标识重复')
        a,b=labels[start][0],labels[end][0]
        if nodes[a][1]!=nodes[b][1]:
            raise ValueError(f'{start} 与 {end} 不同网，请分段查询')
        for allow_hints in (False,True):
            previous={a:None}
            pending=deque([a])
            while pending and b not in previous:
                v=pending.popleft()
                neighbours=edges[v] | hints[v] if allow_hints else edges[v]
                for u in sorted(neighbours):
                    if u not in previous:
                        previous[u]=v
                        pending.append(u)
            if b in previous:
                break
        path=[]
        if b in previous:
            cursor=b
            while cursor is not None:
                name,_,layer,_,kind=nodes[cursor]
                path.append(dict(id=name,layer=layer,kind=kind))
                cursor=previous[cursor]
        # Diagnostic only: never close a gap or infer a width from proximity.
        nearby=None
        if not path:
            other={b}
            pending=deque([b])
            while pending:
                v=pending.popleft()
                for u in edges[v] | hints[v]:
                    if u not in other:
                        other.add(u)
                        pending.append(u)
            if len(previous)*len(other)<=50000:
                distances=((nodes[x][3].distance(nodes[y][3]),nodes[x][0],nodes[y][0])
                           for x in previous for y in other
                           if nodes[x][2]==nodes[y][2] or 12 in (nodes[x][2],nodes[y][2]))
                closest=min(distances,default=None)
                if closest:
                    nearby=dict(distance_mm=round(closest[0],6),ids=list(closest[1:]))
        return dict(start=start,end=end,net=nodes[a][1],path=path[::-1],nearby=nearby,
                    status='待确认' if not path else ('中心线提示，待核实' if allow_hints else '找到几何链'))
    bottom=[]
    for i,(uid,n,l,g,kind) in enumerate(nodes):
        if kind=='PAD' and l==2:
            bottom.append(dict(pad=uid,net=n,xy_mm=[round(x,6) for x in g.centroid.coords[0]],
                               contacts=[nodes[k][0] for k in sorted(edges[i]) if nodes[k][4]!='PAD']))
    independent=[dict(id=uid,net=n,layer=l,drill_mm=doc.get('free_drills',{}).get(uid),xy_mm=list(g.centroid.coords[0]),
                      contacts=[nodes[k][0] for k in sorted(edges[i])])
                 for i,(uid,n,l,g,kind) in enumerate(nodes) if kind=='FREE_PAD']
    rail_rows,ground_pairs=power_review(nodes,labels,roles or {},rails,route,tree)
    return dict(rails=rail_rows,ground_pairs=ground_pairs,stroke_checks=checks,spokes=spokes,free_pads=independent,fills=fills,stroke_count=len(doc.get('strokes',[])),bottom=bottom,paths=[route(*pair) for pair in requests])


def power_review(nodes, labels, roles, rails, route, tree):
    """Trace the two legs separately. Never join different nets via a part."""
    grounds={n for n,v in roles.items() if v['role']=='ground'}
    rows=[]
    def net(uid):
        if not isinstance(uid,str) or len(labels[uid])!=1:
            raise ValueError(f'端点 {uid} 不存在、无网名或标识重复')
        return nodes[labels[uid][0]][1]

    def leg(a,b):
        if net(a)!=net(b):
            return dict(start=a,end=b,net=net(a),end_net=net(b),path=[],status='异网，需核对连接关系')
        return route(a,b)

    for source,ret,out,back in rails:
        if net(source)==net(ret) or net(out)==net(back) or source==out:
            raise ValueError('电源与回流应分网，源端与负载电源端不能相同')
        grounds.update((net(ret),net(back)))
        feed=leg(source,out)
        reverse=leg(back,ret)
        status='两段均有几何链' if all(q['status']=='找到几何链' for q in (feed,reverse)) else '需补证'
        rows.append(dict(feed=feed,**{'return':reverse},status=status))

    members=defaultdict(list)
    parts=defaultdict(lambda:defaultdict(list))
    overlaps=defaultdict(list)
    for i,(uid,n,l,g,kind) in enumerate(nodes):
        if n not in grounds or kind=='STROKE':
            continue
        members[n].append(i)
        if kind=='PAD':
            parts[n][uid.rsplit('.',1)[0]].append(uid)
        for j in tree.query(g):
            other,m,k,q,tag=nodes[j]
            if m not in grounds or m<=n or tag=='STROKE' or (l!=k and 12 not in (l,k)):
                continue
            if g.intersection(q).area>1e-8:
                overlaps[n,m].append([uid,other])
    pairs=[]
    for a,b in combinations(sorted(members),2):
        shared={ref:[sorted(parts[a][ref]),sorted(parts[b][ref])]
                for ref in sorted(parts[a].keys() & parts[b].keys())}
        closest=None
        if len(members[a])*len(members[b])<=50000:
            ds=((nodes[x][3].distance(nodes[y][3]),nodes[x][0],nodes[y][0])
                for x in members[a] for y in members[b]
                if nodes[x][2]==nodes[y][2] or 12 in (nodes[x][2],nodes[y][2]))
            match=min(ds,default=None)
            if match:
                closest=dict(distance_mm=round(match[0],6),ids=list(match[1:]))
        pairs.append(dict(nets=[a,b],shared_parts=shared,overlaps=sorted(overlaps[a,b]),nearest=closest))
    return rows,pairs
