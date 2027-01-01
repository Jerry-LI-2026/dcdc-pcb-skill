"""Exercise the CLI against synthetic, multi-document EDA streams."""
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import subprocess
import tempfile
import unittest
import zipfile

from demo import CASES
from review import analyse, documents, read_project, render, sample, select


def fixture(title, version):
    # Real projects can put META after the copper records.
    return CASES[version] + '\n{"type":"META"}||' + json.dumps({"title": title}) + "|\n"


class ProjectReview(unittest.TestCase):
    def test_demo_matches_documented_snapshots(self):
        for after, version in enumerate(("before", "after")):
            doc, = documents(io.StringIO(CASES[version]))
            def groups(b):
                return analyse(b, [["HO_DR", "FAULT_N"]], "GND", 3, 0.5)["groups"]
            self.assertEqual(groups(sample(after)), groups(doc))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.board = self.root / "boards.epro2"
        with zipfile.ZipFile(self.board, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("pcb.epru", fixture("乙", "after") +
                       '{"type":"DOCHEAD"}||{"docType":"SYMBOL"}|\n' +
                       fixture("甲", "before"))
            z.writestr("../unwanted", b"do not unpack")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-X", "utf8", str((ROOT / "scripts/review.py")),
                               *args], cwd=self.root, capture_output=True, encoding="utf-8")

    def test_list_and_select(self):
        result = self.cli(self.board, "--list-boards")
        self.assertEqual([b["pcb"] for b in json.loads(result.stdout)], ["乙", "甲"])
        self.assertEqual(list(self.root.iterdir()), [self.board])
        docs = read_project(self.board)
        for label in [None, "不存在"]:
            with self.assertRaises(ValueError):
                select(docs, label)
        self.assertEqual(select(docs, "甲").title, "甲")

    def test_same_project_comparison(self):
        result = self.cli(self.board, "--pcb", "甲", "--after-pcb", "乙", "--pair", "HO_DR", "FAULT_N")
        self.assertEqual(result.returncode, 0, result.stderr)
        a, b = json.loads(result.stdout)["boards"]
        self.assertEqual(a["groups"][0]["pairs"][0]["gap_mm"], 0.254)
        self.assertEqual(b["groups"][0]["count"], 0)
        self.assertEqual(b["groups"][0]["outside"]["gap_mm"], 0.762)

    def test_separate_snapshots(self):
        for name in ("before", "after"):
            (self.root / name).write_text(CASES[name], encoding="utf8")
        result = self.cli("before", "--after", "after", "--pair", "HO_DR", "FAULT_N")
        self.assertEqual([b["title"] for b in json.loads(result.stdout)["boards"]], ["before", "after"])

    def test_demo_vias_and_empty_reference(self):
        def get(doc, ref):
            return analyse(doc, [["HO_DR", "FAULT_N"]], ref, 3, 0.5)["via_rows"][0]
        self.assertEqual(get(sample(), "GND")["distance_mm"], 5.08)
        self.assertEqual(get(sample(True), "GND")["distance_mm"], 1.143)
        self.assertIsNone(get(sample(), "AGND")["distance_mm"])

    def test_html_escape(self):
        pcb = sample()
        pcb.title = '</script><script>alert("unsafe")</script>'
        result = analyse(pcb, [["HO_DR", "FAULT_N"]], "GND", 3, 0.5)
        html = render({"boards": [result]})
        self.assertNotIn(pcb.title, html)
        self.assertNotIn("__PCB_REPORT_DATA__", html)
        self.assertNotIn("innerHTML", html)
        payload = html.split('id="payload">')[1].split("</script>")[0]
        self.assertEqual(json.loads(payload)["boards"][0]["title"], pcb.title)

    def test_no_overwrite(self):
        outfile = self.root / "board.html"
        result = self.cli("--demo", "--html", outfile)
        self.assertEqual(result.returncode, 0, result.stderr)
        outfile.write_text("keep", encoding="utf-8")
        self.assertEqual(self.cli("--demo", "--html", outfile).returncode, 2)
        self.assertEqual(outfile.read_text(encoding="utf8"), "keep")

    def test_ambiguous_or_invalid_archive(self):
        path = self.root / "bad.epro2"
        for entries in [{}, {"1.epru": "", "2.epru": ""},
                        {"x.epru": fixture("A", "before") + fixture("A", "after")},
                        {"x.epru": '{"type":"DOCHEAD"}||{"docType":"SYMBOL"}|'}]:
            with zipfile.ZipFile(path, "w") as z:
                for name, data in entries.items():
                    z.writestr(name, data)
            with self.assertRaises(ValueError):
                read_project(path)

    def test_missing_net_wrong_unit_and_malformed(self):
        for raw in (CASES["missing"], CASES["before"].replace('"mil"', '"mm"'), "?\n"):
            with self.assertRaises(ValueError):
                doc, = documents(io.StringIO(raw))
                analyse(doc, [["HO_DR", "FAULT_N"]], "GND", 3, 0.5)

    def test_invalid_combination(self):
        for args in [("--demo", "--pair", "X", "X"),
                     ("--demo", "--pair", "A", "B", "--pair", "B", "A"),
                     ("--demo", "--max-gap", "inf"),
                     ("--demo", "--min-length", "-1"),
                     ("--demo", "--pcb", "A"), ("--demo", "--html", "wrong.txt"),
                     (self.board, "--pcb", "甲", "--after-pcb", "甲", "--pair", "HO_DR", "FAULT_N")]:
            proc = self.cli(*args)
            self.assertEqual(proc.returncode, 2, args)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertFalse(proc.stdout)


if __name__ == "__main__":
    unittest.main()
