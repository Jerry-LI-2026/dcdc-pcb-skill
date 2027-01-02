"""Conservative case-only aliases for legacy PCB snapshots, never change the project."""
from collections import defaultdict


def resolve_names(doc, apply=False):
    declared=defaultdict(set)
    observed=defaultdict(set)
    endpoints=defaultdict(set)
    fields={'lines':1,'vias':1,'pads':2,'free_pads':2,'fills':1,'planes':1,'strokes':1}
    for n in doc.get('declared_nets',[]):
        if not isinstance(n,str):
            raise ValueError('NET 声明须为字符串')
        declared[n.lower()].add(n)
    for name,col in fields.items():
        for row in doc.get(name,[]):
            net=row[col]
            if not isinstance(net,str):
                raise ValueError('网名须为字符串')
            if net.strip():
                observed[net.lower()].add(net)
    for uid,n,l,x,y,u,v,w in doc.get('lines',[]):
        endpoints[n].update([(l,x,y),(l,u,v)])
    mappings={}
    audit=[]
    for key,names in sorted(observed.items()):
        if len(names)<2:
            continue
        target=declared[key]
        common=set.intersection(*(endpoints[n] for n in names))
        if len(target)!=1 or len(names)!=2 or not target.issubset(names):
            reason='声明缺失、冲突或存在多个变体'
        elif not all(n.isascii() for n in names) or not common:
            reason='缺少同层共端点证据或含非 ASCII 名称'
        elif not apply:
            reason='可对照，保留原名'
        else:
            reason='已按唯一声明对照'
            mappings.update({n:next(iter(target)) for n in names})
        audit.append(dict(names=sorted(names),declared=sorted(target),joints=sorted(common),
                          decision=reason,applied=bool(names.intersection(mappings))))
    if not mappings:
        return doc,audit
    result=doc.copy()
    for name,col in fields.items():
        result[name]=[]
        for row in doc.get(name,[]):
            item=list(row)
            item[col]=mappings.get(item[col],item[col])
            result[name].append(item)
    roles={}
    for name,role in doc.get('net_roles',{}).items():
        n=mappings.get(name,name)
        if n in roles and role!=roles[n]:
            raise ValueError('网络别名的角色冲突')
        roles[n]=role
    result['net_roles']=roles
    return result,audit
