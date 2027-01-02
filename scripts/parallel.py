"""Read-only same-layer DC-DC trace comparison. Python 3.10+, standard library."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from math import hypot, isfinite
from pathlib import Path
import sys

MIL = 0.0254
EPS = 1e-9


@dataclass(frozen=True)
class Trace:
    uid: str
    layer: int
    a: complex
    b: complex
    width: float
    sources: tuple[str, ...] = ()

    @property
    def ids(self):
        return self.sources or (self.uid,)

    @property
    def direction(self):
        return (self.b - self.a) / abs(self.b - self.a)


def straight_runs(lines):
    """One net at a time. Only join two opposite edges at an exact shared endpoint."""
    ends = defaultdict(list)
    for i, t in enumerate(lines):
        ends[t.layer, t.a].append((i, t.b))
        ends[t.layer, t.b].append((i, t.a))
    links = {}
    for (_, joint), edges in ends.items():
        if len(edges) != 2:
            continue
        (i, a), (j, b) = edges
        if lines[i].width != lines[j].width:
            continue
        u, v = a - joint, b - joint
        ratio = (u / abs(u)) / (v / abs(v))
        if ratio.real < 0 and abs(ratio.imag) <= EPS:
            links[i, joint] = j, b
            links[j, joint] = i, a

    used = set()
    runs = []
    for i, t in enumerate(lines):
        if i in used:
            continue
        used.add(i)
        sides = []
        for start in (t.a, t.b):
            k, end, ids = i, start, []
            while (k, end) in links:
                k, end = links[k, end]
                if k in used:
                    raise ValueError("连续走线构成异常闭环")
                used.add(k)
                ids.append(lines[k].uid)
            sides.append((end, ids))
        (a, left), (b, right) = sides
        runs.append(Trace(t.uid, t.layer, a, b, t.width,
                          (*reversed(left), t.uid, *right)))
    return runs


def comparable_count(first, second):
    return sum(sum(t.layer == k for t in first) * sum(t.layer == k for t in second)
               for k in (1, 2))


def segment(head, data):
    uid = head["id"]
    if not isinstance(uid, str) or not uid.strip():
        raise ValueError("线段缺少 ID")
    fields = [data[k] for k in ("startX", "startY", "endX", "endY", "width")]
    if any(type(v) not in (float, int) or not isfinite(v) or abs(v) > 1e9 for v in fields):
        raise ValueError("坐标或线宽无效")
    x, y, u, v, w = fields
    if w <= 0 or hypot(x-u, y-v) * MIL <= EPS:
        raise ValueError("非正线宽或零长度线段")
    return Trace(uid, data["layerId"], complex(x, y)*MIL, complex(u, v)*MIL, w*MIL)


def load_board(path, nets):
    """Accept one mil-based PCB text snapshot, never an archive or executable."""
    groups = {n: [] for n in nets}
    ids = set()
    heads, units, skipped = [], [], {}
    with Path(path).open(encoding="utf-8-sig") as stream:
        for no, line in enumerate(stream, 1):
            line = line.strip()
            if not line:
                continue
            try:
                # The final record of a saved board can omit the terminal pipe.
                left, right = line.removesuffix("|").split("||", 1)
                head = json.loads(left)
                kind = head["type"]
                data = json.loads(right)
                if kind not in ("DOCHEAD", "CANVAS", "LINE", "ARC", "POLY", "POLYLINE"):
                    continue
                if kind == "DOCHEAD":
                    heads.append(data["docType"])
                elif kind == "CANVAS":
                    units.append(data["unit"])
                elif data.get("netName") in groups:
                    net = data["netName"]
                    if kind != "LINE" or type(data["layerId"]) is not int or data["layerId"] not in (1, 2):
                        skipped[kind] = skipped.get(kind, 0) + 1
                        continue
                    t = segment(head, data)
                    if t.uid in ids:
                        raise ValueError(f"重复线段 ID {t.uid}")
                    ids.add(t.uid)
                    groups[net].append(t)
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
                raise ValueError(f"{Path(path).name} 第 {no} 行无法解析，{exc}") from exc
    if heads != ["PCB"] or units != ["mil"]:
        raise ValueError("只支持单一 DOCHEAD PCB 和 CANVAS 单位 mil 的文本快照")
    for name, lines in groups.items():
        if not lines:
            raise ValueError(f"网络 {name} 缺少外层 LINE，请检查拼写、板版本和覆盖范围")
    return groups, skipped


def point(z):
    return [round(z.real, 6), round(z.imag, 6)]


def measure(a, b):
    """Project b onto a in its local coordinate frame, including reversed endpoints."""
    if a.layer != b.layer or abs((b.direction / a.direction).imag) > EPS:
        return None
    p, q = (b.a - a.a) / a.direction, (b.b - a.a) / a.direction
    lo = max(0.0, min(p.real, q.real))
    hi = min(abs(a.b - a.a), max(p.real, q.real))
    if hi - lo <= EPS:
        return None
    gap = abs(p.imag) - (a.width + b.width) / 2
    return {
        "layer": a.layer,
        "ids": [*a.ids, *b.ids],
        "source_ids": [list(a.ids), list(b.ids)],
        "length_mm": round(hi - lo, 6),
        "gap_mm": round(gap, 6),
        "on_first_mm": [point(a.a + t*a.direction) for t in (lo, hi)],
    }


def audit(path, nets, min_length, max_gap):
    groups, skipped = load_board(path, nets)
    first, second = (straight_runs(groups[n]) for n in nets)
    pairs = []
    for a in first:
        for b in second:
            row = measure(a, b)
            if row and row["gap_mm"] <= max_gap and (
                row["length_mm"] >= min_length or row["gap_mm"] <= 0
            ):
                pairs.append(row)
    pairs.sort(key=lambda r: (r["gap_mm"] > 0, -r["length_mm"], r["gap_mm"], r["ids"]))
    return {
        "board": Path(path).name,
        "lines_by_layer": {n: {k: sum(t.layer == k for t in ts) for k in (1, 2)}
                           for n, ts in groups.items()},
        "skipped": skipped,
        "comparable_pairs": comparable_count(first, second),
        "count": len(pairs),
        "longest_mm": max((r["length_mm"] for r in pairs), default=None),
        "pairs": pairs,
    }


def main():
    cli = argparse.ArgumentParser(description="双向 DC-DC 外层平行走线复核（只读）")
    cli.add_argument("board", type=Path)
    cli.add_argument("--nets", nargs=2, required=True, metavar=("FIRST", "SECOND"))
    cli.add_argument("--after", type=Path, help="可选改版快照")
    cli.add_argument("--min-length", type=float, default=3.0, help="最小共同投影，mm")
    cli.add_argument("--max-gap", type=float, default=0.5, help="最大铜边距，mm")
    args = cli.parse_args()
    if len(set(args.nets)) != 2 or any(not s.strip() for s in args.nets):
        cli.error("请选择两个不同的非空网络")
    if any(not isfinite(x) or x < 0 for x in (args.min_length, args.max_gap)):
        cli.error("长度和边距参数必须是非负有限数")
    result = {"nets": args.nets, "min_length_mm": args.min_length, "max_gap_mm": args.max_gap,
              "scope": "outer LINE pairs only; no electrical pass/fail"}
    try:
        for label, path in (("before", args.board), ("after", args.after)):
            if path:
                result[label] = audit(path, args.nets, args.min_length, args.max_gap)
    except (ValueError, OSError) as exc:
        cli.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
