"""Compare two evidence states without editing the synthetic board on disk."""
import json
from pathlib import Path
from audit7 import audit

def main():
    board = json.loads((Path(__file__).resolve().parents[1] / 'examples/sample7.json').read_text(encoding="utf8"))
    refs = {int(k): tuple(v) for k, v in board["references"].items()}
    for label, data in [("A  隐去参考铜", dict(board, planes=[])), ("B  恢复原始参考铜", board)]:
        result = audit(data, refs)
        rule = result["rules"][4]
        print(f'{label}  |  第五项 {rule["status"]}  |  已检查 {rule["checked"]} 段')
        for item in rule["items"]:
            print("  ", *item["objects"], item["xy_mm"], item["reason"])
        for task in result["follow_up"]:
            if task.get("rule") == 5:
                print("  ", task["action"])
        print("  第四项", result["rules"][3]["status"])

if __name__ == "__main__":
    main()
