"""Geometry, input validation and command-line regression tests."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import subprocess
import tempfile
import unittest

from demo import CASES, board, gate, fault
from parallel import audit


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name)
        for name, text in CASES.items():
            (self.temp / name).write_text(text, encoding="utf-8")

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-X", "utf8", str((ROOT / "scripts/parallel.py")),
                               *args], cwd=self.temp, encoding="utf-8", capture_output=True)

    def review(self, text, length=3, gap=0.5):
        path = self.temp / "test"
        path.write_text(text, encoding="utf-8-sig")
        return audit(path, ["HO_DR", "FAULT_N"], length, gap)

    def test_before_after(self):
        proc = self.run_cli("before", "--nets", "HO_DR", "FAULT_N", "--after", "after")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        pair, = result["before"]["pairs"]
        self.assertEqual(pair["ids"], ["D1", "P1"])
        self.assertEqual(pair["on_first_mm"], [[1.27, 0], [8.89, 0]])
        self.assertEqual(pair["length_mm"], 7.62)
        self.assertEqual(pair["gap_mm"], 0.254)
        self.assertEqual(result["after"]["count"], 0)
        self.assertIsNone(result["after"]["longest_mm"])

    def test_threshold_change(self):
        result = self.review(CASES["after"], gap=1)
        self.assertAlmostEqual(result["pairs"][0]["gap_mm"], 0.762)
        self.assertEqual(self.review(CASES["before"], 7.62, 0.254)["count"], 1)

    def test_diagonal_and_opposite_layer(self):
        result = audit(self.temp / "diagonal", ["ADC_I", "PWM_A"], 3, 0.5)
        pair, = result["pairs"]
        self.assertEqual(pair["ids"], ["S1", "C1"])
        # Endpoints (10,30) and (210,230) project to (20,20) and (220,220).
        self.assertEqual(pair["on_first_mm"], [[0.508, 0.508], [5.588, 5.588]])
        self.assertAlmostEqual(pair["length_mm"], 200 * 2**0.5 * 0.0254, places=5)
        self.assertAlmostEqual(pair["gap_mm"], (10 * 2**0.5 - 8) * 0.0254, places=5)

    def test_reject_missing_after(self):
        proc = self.run_cli("before", "--nets", "HO_DR", "FAULT_N", "--after", "missing")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("FAULT_N", proc.stderr)

    def test_wrong_unit_and_missing_header(self):
        for bad in [board(gate, fault, unit="mm"), board(gate, fault).split("\n", 1)[1]]:
            with self.assertRaises(ValueError):
                self.review(bad)

    def test_final_delimiter_optional(self):
        self.assertEqual(self.review(CASES["before"].rstrip("|"))["count"], 1)

    def test_duplicate_and_invalid_lines(self):
        for bad in [gate, (*gate[:3], 0, 0, 0, 0, 8), (*gate[:-1], 0),
                    (*gate[:-1], float("nan")), (*gate[:-1], True)]:
            with self.assertRaises(ValueError):
                self.review(board(gate, fault, bad))
        with self.assertRaises(ValueError):
            self.review(CASES["before"] + "\ntruncated")

    def test_orthogonal_disjoint_and_touching_ends(self):
        for coords in [(5, 0, 5, 200), (401, 15, 610, 15), (400, 15, 600, 15)]:
            self.assertEqual(self.review(board(gate, (*fault[:3], *coords, 8)), 0)["count"], 0)

    def test_overlap_takes_priority(self):
        near = (*fault[:3], 0, 9, 10, 9, 8)
        self.assertLess(self.review(board(gate, near))["pairs"][0]["gap_mm"], 0)

    def test_bad_parameters(self):
        for args in [("HO_DR", "HO_DR"), ("HO_DR", "FAULT_N", "--max-gap", "-1"),
                     ("HO_DR", "FAULT_N", "--min-length", "nan")]:
            self.assertEqual(self.run_cli("before", "--nets", *args).returncode, 2)


if __name__ == "__main__":
    unittest.main()
