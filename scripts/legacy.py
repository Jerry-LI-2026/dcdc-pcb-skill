"""Read the EasyEDA Pro 1.8 array format in memory, without extracting attachments."""
import json
from pathlib import PurePosixPath


def read_legacy(z, footprints, board_type):
    files = [e for e in z.infolist() if e.filename == 'project.json'
             or e.filename.startswith('PCB/') and e.filename.endswith('.epcb')
             or footprints is not None and e.filename.startswith('FOOTPRINT/') and e.filename.endswith('.efoo')]
    if (len({e.filename for e in files}) != len(files) or any(e.flag_bits & 1 for e in files)
            or sum(e.file_size for e in files) > 128 * 1024**2):
        raise ValueError('旧版工程成员重复、加密或超过 128 MiB')

    def records(entry):
        for no, text in enumerate(z.read(entry).decode('utf-8-sig').splitlines(), 1):
            if text.strip():
                r = json.loads(text)
                if not isinstance(r, list) or not r or not isinstance(r[0], str):
                    raise ValueError(f'{entry.filename} 第 {no} 行格式错误')
                yield no, r

    titles = json.loads(z.read('project.json').decode('utf-8-sig'))['pcbs']
    boards = []
    for entry in files:
        key = PurePosixPath(entry.filename).stem
        if entry.filename.endswith('.efoo'):
            if key in footprints:
                raise ValueError('重复封装标识')
            pads = footprints[key] = []
            for _, r in records(entry):
                if r[0] == 'PAD':
                    shape, w, h = r[10][:3]
                    pads.append((dict(id=r[1]),dict(layerId=r[4],num=r[5],centerX=r[6],centerY=r[7],
                        padAngle=r[8],defaultPad=dict(padType=shape,width=w,height=h))))
            continue
        if not entry.filename.endswith('.epcb'):
            continue
        pcb = board_type(title=titles[key])
        if not isinstance(pcb.title,str) or not pcb.title.strip():
            raise ValueError('旧版 PCB 名称缺失')
        for no,r in records(entry):
            kind = r[0]
            pcb.counts[kind] += 1
            if kind=='DOCTYPE':
                if r[1:3]!=['PCB','1.8']:
                    raise ValueError('仅支持已核对的 PCB 1.8 数组格式')
                continue
            if kind=='CANVAS':
                if r[3] not in ('mil','mm'):
                    raise ValueError('不支持的显示单位')
                # The 1.8 canvas unit is for display. Primitive coordinates are mil.
                pcb.unit='mil'
                continue
            if kind not in ('LINE','VIA','ARC','POLYLINE','POLY','PAD','ATTR','PAD_NET',
                            'COMPONENT','POUR','POURED','FILL','TEARDROP','NET'):
                continue
            uid=r[1]
            if kind=='NET':
                body=dict(declared=r[1])
            elif kind=='ATTR':
                body=dict(parentId=r[3],key=r[7],value=r[8])
            elif kind=='PAD_NET':
                uid=json.dumps([kind,r[1],r[2],r[4]])
                body=dict(padNet=r[3])
            elif kind=='COMPONENT':
                body=dict(layerId=r[3],x=r[4],y=r[5],angle=r[6],legacy18=True)
            elif kind=='VIA':
                body=dict(netName=r[3],centerX=r[5],centerY=r[6],viaDiameter=r[8],
                          viaType='NORMAL' if r[9]==0 else 'OTHER')
            elif kind=='POURED':
                uid=json.dumps([kind,r[2],r[1]])
                body=dict(strokeId=r[1],pourFill=[dict(fill=r[4],path=r[5])])
            elif kind=='TEARDROP':
                body={}
            else:
                body=dict(layerId=r[4],netName=r[3])
                if kind=='PAD':
                    body['freePad']=r
                if kind=='POUR' and len(r)>9 and isinstance(r[9],list) and r[9][:1]==['SOLID'] and len(r[9])==2:
                    body['solidParameter']=r[9][1]
                if kind=='FILL':
                    body['legacyPaths']=r[7]
                if kind=='LINE':
                    body.update(startX=r[5],startY=r[6],endX=r[7],endY=r[8],width=r[9])
            pcb.items.append((dict(type=kind,id=uid),body,no))
        if pcb.counts['DOCTYPE']!=1 or pcb.counts['CANVAS']!=1:
            raise ValueError('旧版工程缺少唯一的 PCB 类型或画布')
        boards.append(pcb)
    return boards
