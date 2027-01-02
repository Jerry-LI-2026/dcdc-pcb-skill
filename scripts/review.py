"""Read local EDA PCB records and produce a portable, offline layout review."""
import argparse
from collections import Counter
from dataclasses import dataclass, field
import io
import json
import math
from pathlib import Path
import zipfile
import zlib

from demo import board as synthetic, gate, fault, sensor
from parallel import MIL, measure, point, segment, straight_runs, comparable_count


@dataclass
class PCB:
    title: str = ""
    unit: str = ""
    items: list = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def documents(stream, footprints=None):
    """A META title can occur near the end of a PCB. Do not assume its position."""
    pcb, started, library = None, False, None
    for no, line in enumerate(stream, 1):
        line = line.strip()
        if not line:
            continue
        try:
            left, right = line.removesuffix("|").split("||", 1)
            header = json.loads(left)
            kind = header["type"]
            if kind == "DOCHEAD":
                started = True
                if pcb is not None:
                    yield pcb
                doc = json.loads(right)
                pcb = PCB() if doc["docType"] == "PCB" else None
                library = None
                if footprints is not None and doc["docType"] == "FOOTPRINT":
                    uid = doc["uuid"]
                    if uid in footprints:
                        raise ValueError("重复封装标识")
                    library = footprints[uid] = []
                continue
            if library is not None and kind == "PAD" and right:
                library.append((header, json.loads(right)))
                continue
            if pcb is None:
                if not started:
                    raise ValueError("首条记录应为 DOCHEAD")
                continue
            pcb.counts[kind] += 1
            if footprints is not None and kind in ("PAD","COMPONENT","ATTR","PAD_NET","POUR","POURED","FILL"):
                if right:
                    pcb.items.append((header, json.loads(right), no))
            elif kind == "META":
                pcb.title = json.loads(right)["title"]
                if not isinstance(pcb.title, str) or not pcb.title.strip():
                    raise ValueError("板名为空")
            elif kind == "CANVAS":
                pcb.unit = json.loads(right)["unit"]
            elif kind in ("LINE", "VIA", "ARC", "POLYLINE", "POLY"):
                body = json.loads(right)
                if not isinstance(body, dict) or not isinstance(body.get("netName", ""), str):
                    raise ValueError("图元网络字段错误")
                pcb.items.append((header, body, no))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f"输入第 {no} 行无法解析，{exc}") from exc
    if pcb is not None:
        yield pcb


def read_project(path, footprints=None):
    path = Path(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            entries = [e for e in archive.infolist() if e.filename.lower().endswith(".epru")]
            if not entries and 'project.json' in archive.namelist():
                from legacy import read_legacy
                try:
                    boards = read_legacy(archive, footprints, PCB)
                except (IndexError, KeyError, TypeError, AttributeError) as exc:
                    raise ValueError(f'旧版工程记录不完整：{exc}') from exc
            else:
                if len(entries) != 1:
                    raise ValueError("工程压缩包内须有且只有一个 .epru")
                entry = entries[0]
                if entry.file_size > 128 * 1024**2 or entry.flag_bits & 1:
                    raise ValueError("不支持加密或解压后超过 128 MiB 的 .epru")
                # Never extract attachments or trust a filename from an archive as a path.
                with archive.open(entry) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig") as f:
                    boards = list(documents(f, footprints))
    else:
        with path.open(encoding="utf-8-sig") as f:
            boards = list(documents(f, footprints))
    if not boards:
        raise ValueError("找不到 PCB 文档")
    if any(b.counts["META"] > 1 for b in boards):
        raise ValueError("PCB 存在多条 META，无法唯一定位")
    if len(boards) > 1 and any(not b.title for b in boards):
        raise ValueError("多板工程缺少板名，须先导出单板快照")
    for b in boards:
        if not b.title:
            b.title = path.stem
    if len({b.title for b in boards}) != len(boards):
        raise ValueError("工程中存在重名 PCB，请使用单板快照")
    return {b.title: b for b in boards}


def select(boards, name):
    if name is None and len(boards) == 1:
        return next(iter(boards.values()))
    if name not in boards:
        raise ValueError("请指定准确的 PCB 名称。可选 " + " / ".join(boards))
    return boards[name]


def traces(pcb, nets, ref):
    if pcb.unit != "mil" or pcb.counts["CANVAS"] != 1:
        raise ValueError(f"{pcb.title} 需要唯一的 CANVAS 和已确认的 mil 坐标")
    lines = {n: [] for n in nets}
    vias = {n: [] for n in nets | {ref}}
    ids, skip = set(), Counter()
    for head, body, no in pcb.items:
        net, kind = body.get("netName"), head["type"]
        if net not in nets and not (net == ref and kind == "VIA"):
            continue
        try:
            uid = head["id"]
            if not isinstance(uid, str) or not uid.strip() or uid in ids:
                raise ValueError("图元 ID 缺失或重复")
            ids.add(uid)
            if kind == "VIA" and body.get("viaType") == "NORMAL":
                xy = body["centerX"], body["centerY"]
                if any(type(x) not in (int, float) or not math.isfinite(x) or abs(x) > 1e9 for x in xy):
                    raise ValueError("过孔中心无效")
                vias[net].append((uid, complex(*xy)*MIL))
            elif kind == "LINE" and type(body["layerId"]) is int and body["layerId"] in (1, 2):
                lines[net].append(segment(head, body))
            else:
                skip[kind] += 1
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"{pcb.title} 第 {no} 行图元异常，{exc}") from exc
    for n in sorted(nets):
        if not lines[n]:
            raise ValueError(f"{pcb.title} 缺少 {n} 的外层直线。请检查网络名，不能据此认定改版通过")
    return lines, vias, skip


def geometry(t):
    return [point(t.a), point(t.b), round(t.width, 6)]


def proximity(vias, nets, ref):
    rows = []
    for net in sorted(nets - {ref}):
        for uid, centre in vias[net]:
            nearest = min(vias[ref], key=lambda p: abs(centre - p[1]), default=None)
            rows.append({"net": net, "id": uid, "xy": point(centre),
                         "reference_id": nearest[0] if nearest else None,
                         "reference_xy": point(nearest[1]) if nearest else None,
                         "distance_mm": round(abs(centre-nearest[1]), 6) if nearest else None})
    return sorted(rows, key=lambda v: -(v["distance_mm"] or 0))


def analyse(pcb, pairs, ref, minimum, maximum):
    nets = set(n for pair in pairs for n in pair)
    lines, vias, skip = traces(pcb, nets, ref)
    runs = {n: straight_runs(lines[n]) for n in nets}
    groups = []
    for a, b in pairs:
        matches = []
        if len(runs[a]) * len(runs[b]) > 2_000_000:
            raise ValueError("网络组合超过两百万线段对，请缩小输入范围")
        for x in runs[a]:
            for y in runs[b]:
                row = measure(x, y)
                if row is None:
                    continue
                if len(matches) >= 20_000:
                    raise ValueError("平行段过多，请缩小输入范围")
                row["geometry"] = [geometry(x), geometry(y)]
                matches.append(row)
        matches.sort(key=lambda r: (r["gap_mm"] > 0, -r["length_mm"], r["gap_mm"], r["ids"]))
        hits = [r for r in matches if r["gap_mm"] <= maximum and
                (r["length_mm"] >= minimum or r["gap_mm"] <= 0)]
        # Keep one excluded pair visible for diagnosing an empty selection.
        excluded = min((r for r in matches if r["length_mm"] >= minimum and r["gap_mm"] > maximum),
                       key=lambda r: r["gap_mm"], default=None)
        groups.append({"nets": [a, b], "count": len(hits), "pairs": hits,
                       "outside": excluded if not hits else None,
                       "comparable_pairs": comparable_count(runs[a], runs[b]),
                       "longest_mm": max((p["length_mm"] for p in hits), default=None)})
    return {"title": pcb.title, "groups": groups,
            "line_counts": {n: [sum(t.layer == i for t in lines[n]) for i in (1, 2)]
                            for n in sorted(nets)},
            "via_rows": proximity(vias, nets, ref), "reference_count": len(vias[ref]),
            "skipped": dict(skip)}


def sample(after=False):
    """Small, clearly synthetic topology for a portable demonstration."""
    line = ("P2", *fault[1:4], 40, fault[5], 40, fault[7]) if after else fault
    text = synthetic(gate, line, sensor, ("C1", "PWM_A", 1, 210, 230, 10, 30, 10),
                     ("C2", "PWM_A", 2, 10, 20, 260, 270, 10))
    for name, net, x, y in [("V1", "FAULT_N", 350, line[4]),
                            ("G1", "GND", 350, 220), ("G2", "GND", 500, 220)]:
        if after and name == "G1":
            y = 85
        text += "\n" + json.dumps({"type": "VIA", "id": name}) + "||" + json.dumps(
            {"netName": net, "viaType": "NORMAL", "centerX": x, "centerY": y}) + "|"
    doc, = documents(io.StringIO(text))
    doc.title = "改版 B" if after else "原版 A"
    return doc


def render(data):
    raw = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # Board names and IDs come from user-controlled files. Never inject them as markup.
    safe = raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (Path(__file__).resolve().parents[1] / "assets/viewer.html").read_text(encoding="utf-8").replace(
        "__PCB_REPORT_DATA__", safe, 1)


def main():
    cli = argparse.ArgumentParser(description="嘉立创 EDA 双向 DC-DC 布线复核与离线报告")
    cli.add_argument("project", nargs="?", type=Path)
    cli.add_argument("--list-boards", action="store_true", help="仅列出 PCB 名称、单位与图元数")
    cli.add_argument("--demo", action="store_true", help="使用内置合成样例")
    cli.add_argument("--pcb", help="原版 PCB 名称")
    cli.add_argument("--after", type=Path, help="另一份改版工程，省略时可在原工程内选板")
    cli.add_argument("--after-pcb", help="改版 PCB 名称")
    cli.add_argument("--pair", nargs=2, action="append", metavar=("A", "B"), help="可重复指定")
    cli.add_argument("--reference", default="GND", help="参考过孔网络")
    cli.add_argument("--min-length", type=float, default=3.0)
    cli.add_argument("--max-gap", type=float, default=0.5)
    cli.add_argument("--html", type=Path, help="生成新 HTML 文件，省略则输出 JSON")
    a = cli.parse_args()
    if not a.reference.strip() or any(not math.isfinite(v) or v < 0 for v in (a.min_length, a.max_gap)):
        cli.error("请检查参考网名称与筛选参数")
    if a.html and a.html.suffix.lower() != ".html":
        cli.error("报告文件须以 .html 结尾")
    try:
        if a.demo:
            if a.project or a.after or a.pcb or a.after_pcb or a.list_boards:
                cli.error("--demo 不接受外部工程或板名")
            boards = [sample(), sample(True)]
            pairs = a.pair or [["HO_DR", "FAULT_N"], ["ADC_I", "PWM_A"]]
        else:
            if not a.project:
                cli.error("请选择工程或 --demo")
            project = read_project(a.project)
            if a.list_boards:
                if a.html or a.pair or a.after or a.pcb or a.after_pcb:
                    cli.error("--list-boards 只列出工程内的 PCB")
                print(json.dumps([{"pcb": b.title, "unit": b.unit, "lines": b.counts["LINE"],
                                   "vias": b.counts["VIA"]} for b in project.values()], ensure_ascii=False, indent=2))
                return
            boards = [select(project, a.pcb)]
            if a.after or a.after_pcb:
                other = read_project(a.after) if a.after else project
                boards.append(select(other, a.after_pcb))
                if boards[0] is boards[1]:
                    cli.error("请在同一工程内选择两块不同的 PCB")
            pairs = a.pair
        if not pairs or any(x == y or not x.strip() or not y.strip() for x, y in pairs):
            cli.error("每个 --pair 需要两个不同的网络名")
        if len({frozenset(p) for p in pairs}) != len(pairs):
            cli.error("请勿重复或反向重复指定同一组网络")
        result = {"demo": a.demo, "reference": a.reference, "min_length": a.min_length,
                  "max_gap": a.max_gap, "boards": [
                      analyse(b, pairs, a.reference, a.min_length, a.max_gap) for b in boards]}
        if a.html:
            html = render(result)
            with a.html.open("x", encoding="utf-8", newline="\n") as f:
                f.write(html)
            print(a.html)
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError, zipfile.BadZipFile, EOFError, RuntimeError, zlib.error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
