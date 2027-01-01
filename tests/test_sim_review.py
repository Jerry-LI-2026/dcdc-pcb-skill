"""Offline simulation audit tests. No MATLAB installation required."""
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "simulation"))
import subprocess
import tempfile
import unittest

from sim_review import CASES, CRITERION, DEMO, compare, load, summary, verify_traces


class SimulationReview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def tab(self, text):
        path = self.root / "review.csv"
        path.write_text(text, encoding="utf-8-sig")
        return path

    def test_recorded_example(self):
        data = load(DEMO)
        self.assertEqual(set(data), set(CASES))
        result = summary(data)
        self.assertEqual(result["counts"], {"符合": 4, "偏差": 1, "需实测": 0})
        self.assertEqual(result["deviations"], [{"key": "buck_overload", "criterion": CRITERION}])
        self.assertAlmostEqual(float(data["buck_overload"]["final_V"]), 7.5, places=5)
        for row in data.values():
            self.assertTrue(0 <= float(row["max_sample_delta"]) <= 1e-7)

    def test_three_states_with_optional_columns(self):
        rows = load(self.tab("key,status,criterion,extra\nA,需实测,scope,\n"
                             "B,符合,range,ok\nC,deviation,min,0\n"))
        self.assertEqual(summary(rows)["needs_test"], ["A"])
        self.assertEqual(summary(rows)["deviations"][0]["key"], "C")

    def test_reject_ambiguous_records(self):
        for text in ["", "key,status\nA,pass", "key,key,criterion,status\nA,B,x,pass",
                     "key,status,criterion\nA,unknown,x", "key,status,criterion\n",
                     "key,status,criterion\nA,pass,x\n A ,pass,x", "key,status,criterion\nA,pass,",
                     "key,status,criterion\n,pass,x", "key,status,criterion\nA,pass,x,extra"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                load(self.tab(text))

    def test_compare_by_key(self):
        old = load(self.tab("key,status,criterion\nA,pass,y\nB,pass,x\n"))
        new = load(self.tab("key,status,criterion\nB,pass,x\nA,deviation,y\n"))
        self.assertEqual(compare(old, new), [{"key": "A", "before": "符合", "after": "偏差"}])
        new["B"]["criterion"] = "other"
        with self.assertRaises(ValueError):
            compare(old, new)
        del new["B"]
        with self.assertRaises(ValueError):
            compare(old, new)

    def test_cli_invalid_input_no_partial_success(self):
        script = str((ROOT / "simulation/sim_review.py"))
        bad = self.tab("key,status,criterion\nA,pass,x\nA,pass,x\n")
        for args in [("--demo", "--after", str(bad)), ("--demo", "--key", "absent"),
                     ("--demo", "--traces")]:
            proc = subprocess.run([sys.executable, "-X", "utf8", script, *args],
                                  capture_output=True, cwd=self.root)
            self.assertEqual(proc.returncode, 2)
            self.assertFalse(proc.stdout)
            self.assertNotIn(b"Traceback", proc.stderr)
        out = subprocess.check_output([sys.executable, "-X", "utf8", script, "--demo",
                                       "--key", "boost_load"], cwd=self.root)
        self.assertFalse(json.loads(out)["solver_run"])

    def test_waveform_integrity(self):
        data = load(DEMO)
        for name, target in CASES.items():
            # Synthetic constant traces with a single post-event excursion.
            with (self.root / (name+".csv")).open("w", newline="", encoding="utf8") as f:
                writer = csv.writer(f)
                writer.writerow(["time_ms", "out_V", "inductor_A", "duty", "command_A",
                                 "input_V", "load_S"])
                for n in range(12501):
                    v = target*.9 if n == 2500 else target
                    writer.writerow([n*.002, v, 2, .5, 2, 12, .1])
            data[name].update(status="符合", final_V=target, tail_pct=0, peak_pct=10, peak_A=2)
        self.assertEqual(verify_traces(data, self.root)["buck_load"]["samples"], 12501)
        data["buck_load"]["status"] = "偏差"
        with self.assertRaisesRegex(ValueError, "状态"):
            verify_traces(data, self.root)
        data["buck_load"].update(status="符合", peak_pct="NaN")
        with self.assertRaisesRegex(ValueError, "有限数"):
            verify_traces(data, self.root)
        data["buck_load"]["peak_pct"] = 4
        with self.assertRaisesRegex(ValueError, "peak_pct"):
            verify_traces(data, self.root)
        path = self.root / "buck_load.csv"
        with path.open(encoding="utf8") as fp:
            head, first = next(fp), next(fp)
        path.write_text(head + first + first, encoding="utf8")
        with self.assertRaisesRegex(ValueError, "时间轴"):
            verify_traces(data, self.root)
        path.write_text(head + first, encoding="utf8")
        with self.assertRaisesRegex(ValueError, "12501"):
            verify_traces(data, self.root)


if __name__ == "__main__":
    unittest.main()
