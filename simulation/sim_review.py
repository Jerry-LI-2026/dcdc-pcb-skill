"""Read-only review of simulation CSV files. Uses the Python standard library."""
import argparse
from collections import Counter
import csv
import json
from math import isclose, isfinite
from pathlib import Path

STATES = {"pass": "符合", "deviation": "偏差", "needs_test": "需实测"}
LABEL = {**STATES, **{s: s for s in STATES.values()}}
DEMO = Path(__file__).with_name("simulation_example.csv")
CRITERION = "last 2 ms max abs error <= 1% and post-event max abs error <= 15%"
CASES = {"buck_load": 12, "buck_dip": 12, "buck_overload": 12,
         "boost_load": 24, "boost_dip": 24}


def rows(path, required):
    with Path(path).open(encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp, strict=True)
        head = reader.fieldnames or []
        if not head or len(head) != len(set(head)) or any(not c.strip() for c in head):
            raise ValueError(f"{path.name} 表头为空或重复")
        missing = sorted(set(required) - set(head))
        if missing:
            raise ValueError(f"{path.name} 缺少列 {', '.join(missing)}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path.name} 第 {reader.line_num} 行列数不符")
            yield reader.line_num, row


def load(path):
    """Never guess an unknown status or count the same case twice."""
    db = {}
    for line, raw in rows(Path(path), ["key", "status", "criterion"]):
        key = raw["key"].strip()
        criterion = raw["criterion"].strip()
        state = LABEL.get(raw["status"].strip())
        if not key or not criterion or state is None:
            raise ValueError(f"第 {line} 行缺少工况、判据或状态无效")
        if key in db:
            raise ValueError(f"第 {line} 行工况重复 {key}")
        db[key] = dict(raw, key=key, status=state, criterion=criterion)
    if not db:
        raise ValueError("无工况数据")
    return db


def summary(db):
    count = Counter(x["status"] for x in db.values())
    return {"total": len(db), "counts": {k: count[k] for k in STATES.values()},
            "deviations": [{"key": k, "criterion": row["criterion"]}
                           for k, row in db.items() if row["status"] == "偏差"],
            "needs_test": [k for k, row in db.items() if row["status"] == "需实测"]}


def compare(before, after):
    if set(before) != set(after):
        raise ValueError("工况集合不一致，请先核对新增和缺失的 key")
    changes = []
    for key, old in before.items():
        new = after[key]
        if old["criterion"] != new["criterion"]:
            raise ValueError(f"{key} 判据变化，无法直接比较")
        if old["status"] != new["status"]:
            changes.append({"key": key, "before": old["status"], "after": new["status"]})
    return changes


def number(row, key):
    x = float(row[key])
    if not isfinite(x):
        raise ValueError(f"{key} 不是有限数")
    return x


def verify_traces(db, directory):
    """Recompute the public demo's four metrics and status from its samples."""
    if set(db) != set(CASES):
        raise ValueError("波形复算仅适用于 dcdc_sim 的五组公开工况")
    metrics = {}
    for key, target in CASES.items():
        record = db[key]
        if record["criterion"] != CRITERION or number(record, "target_V") != target:
            raise ValueError(f"{key} 不符合示例判据或目标电压")
        tail = peak = amps = 0.0
        n = 0
        fields = ["time_ms", "out_V", "inductor_A", "duty", "command_A", "input_V", "load_S"]
        for _, row in rows(Path(directory) / (key + ".csv"), fields):
            t, v, i, duty, cmd, vin, g = (number(row, field) for field in fields)
            if not isclose(t, n * 0.002, rel_tol=0, abs_tol=1e-9):
                raise ValueError(f"{key} 时间轴缺样或步长不符")
            if not 0.02 <= duty <= 0.95 or min(v, i, vin, g) <= 0 or cmd < 0:
                raise ValueError(f"{key} 波形超出示例范围")
            error = abs(v-target) * 100 / target
            if n >= 2500:
                peak = max(peak, error)
            if n >= 11500:
                tail = max(tail, error)
            amps = max(amps, i)
            n += 1
        if n != 12501:
            raise ValueError(f"{key} 需要 12501 个样点，实际 {n}")
        measured = dict(tail_pct=tail, peak_pct=peak, peak_A=amps, final_V=v)
        for field, value in measured.items():
            if not isclose(value, number(record, field), rel_tol=1e-8, abs_tol=1e-8):
                raise ValueError(f"{key} 的 {field} 与波形不符")
        state = "符合" if tail <= 1 and peak <= 15 else "偏差"
        if state != record["status"]:
            raise ValueError(f"{key} 状态与复算不符")
        metrics[key] = dict(measured, samples=n)
    return metrics


def main():
    cli = argparse.ArgumentParser(description="复核 MATLAB 仿真记录与示例波形")
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true", help="读取随附合成示例汇总，不运行仿真")
    group.add_argument("--csv", type=Path, help="UTF-8 工况汇总表")
    cli.add_argument("--after", type=Path, help="比较相同 key 和判据下的状态")
    cli.add_argument("--traces", action="store_true", help="从每份汇总表同目录读取示例波形复算")
    cli.add_argument("--key", help="仅展开一个指定工况的记录")
    a = cli.parse_args()
    if a.traces and a.demo:
        cli.error("--demo 只带结果表。先运行 dcdc_sim，再指定 --csv 和 --traces")
    try:
        out = {"mode": "波形复算" if a.traces else "已有状态汇总", "solver_run": False}
        base = None
        for label, path in (("before", DEMO if a.demo else a.csv), ("after", a.after)):
            if path is None:
                continue
            db = load(path)
            detail = summary(db)
            if a.key is not None:
                if a.key not in db:
                    raise ValueError(f"找不到工况 {a.key}")
                detail["selected"] = db[a.key]
            if a.traces:
                detail["recomputed"] = verify_traces(db, path.parent)
            if base is not None:
                out["status_changes"] = compare(base, db)
            base = db
            out[label] = detail
    except (ValueError, OSError, KeyError, csv.Error) as exc:
        cli.error(str(exc))
    print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
