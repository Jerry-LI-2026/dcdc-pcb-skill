"""Build synthetic text fixtures without writing into a PCB project."""
import json
from pathlib import Path
import argparse


def board(*rows, unit="mil"):
    out = [({"type": "DOCHEAD"}, {"docType": "PCB"}),
           ({"type": "CANVAS"}, {"unit": unit})]
    for uid, net, layer, x, y, u, v, w in rows:
        out.append(({"type": "LINE", "id": uid},
                    {"netName": net, "layerId": layer, "startX": x, "startY": y,
                     "endX": u, "endY": v, "width": w}))
    return "\n".join(json.dumps(h) + "||" + json.dumps(d) + "|" for h, d in out)


gate = ("D1", "HO_DR", 2, 0, 0, 400, 0, 12)
fault = ("P1", "FAULT_N", 2, 350, 20, 50, 20, 8)
sensor = ("S1", "ADC_I", 1, 10, 10, 260, 260, 6)
CASES = {
    "before": board(gate, fault),
    "after": board(gate, ("P2", "FAULT_N", 2, 350, 40, 50, 40, 8)),
    "diagonal": board(sensor,
                      ("C1", "PWM_A", 1, 210, 230, 10, 30, 10),
                      ("C2", "PWM_A", 2, 10, 20, 260, 270, 10)),
    "missing": board(gate, ("P3", "TRIP_N", 2, 350, 20, 50, 20, 8)),
}


def main():
    cli = argparse.ArgumentParser(description="将四份合成 PCB 片段写入新目录，不覆盖已有文件")
    cli.add_argument("directory", type=Path)
    dest = cli.parse_args().directory
    try:
        dest.mkdir(parents=True, exist_ok=False)
        for name, text in CASES.items():
            (dest / f"{name}.txt").write_text(text + "\n", encoding="utf-8")
    except OSError as exc:
        cli.error(str(exc))
    print(f"Created {len(CASES)} synthetic PCB snapshots in {dest}")


if __name__ == "__main__":
    main()
