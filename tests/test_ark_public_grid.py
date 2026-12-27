import csv
import hashlib
import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ark.public_grid import EARLY, HASHES, INPUTS, LATE, _verify, evaluate, run


class PublicGridTest(unittest.TestCase):
    def test_original_points_and_local_width(self):
        result = evaluate()
        fit, test = result["fit"], result["holdout"]
        self.assertEqual((fit["n"], test["n"]), (9, 6))
        self.assertAlmostEqual(test["mean_px"], 0.999616, places=4)
        self.assertAlmostEqual(test["max_px"], 1.709821, places=4)
        self.assertAlmostEqual(test["mean_cells"], 0.007389, places=5)
        self.assertAlmostEqual(test["max_cells"], 0.012747, places=5)
        self.assertLess(test["points"][0]["width_px"], test["points"][-1]["width_px"])
        for p in test["points"]:
            err = math.hypot(p["pred_x"] - p["x"], p["pred_y"] - p["y"])
            self.assertAlmostEqual(err / p["width_px"], p["error_cells"])

    def test_no_holdout_in_fit(self):
        changed = ((5, 3, 1310, 491), *LATE[1:])
        base, now = evaluate(), evaluate(late=changed)
        self.assertEqual(base["matrix"], now["matrix"])
        self.assertEqual(base["fit"], now["fit"])
        self.assertGreater(now["holdout"]["max_cells"], 1)

    def test_disjoint_and_in_bounds(self):
        for row in (EARLY[0], LATE[-1], (5, 3, 2340, 491), (11, 3, 1170, 491)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                evaluate(late=(row, *LATE[1:]))
        with self.assertRaises(ValueError):
            evaluate(late=LATE[:2])

    def test_reject_wrong_file_or_invalid_bytes(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "sv-early.png"
            path.write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "指纹"):
                run(Path(td), Path(td) / "out")
            self.assertFalse((Path(td) / "out").exists())
            with self.assertRaisesRegex(ValueError, "原尺寸"):
                _verify(path, hashlib.sha256(path.read_bytes()).hexdigest())

    @unittest.skipUnless(all((INPUTS / f).is_file() for f in HASHES), "需另备两张公开原图")
    def test_package_with_public_screenshots(self):
        with TemporaryDirectory() as td:
            out = Path(td)
            inputs = out / "inputs"
            inputs.mkdir()
            for filename in HASHES:
                (inputs / filename).write_bytes((INPUTS / filename).read_bytes())
            out = out / "grid"
            run(inputs, out)
            self.assertEqual(
                {p.name for p in out.iterdir()}, {"index.html", "report.json", "points.csv"}
            )
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["sha256"], HASHES)
            with (out / "points.csv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 15)
            self.assertEqual(sum(r["split"] == "holdout" for r in rows), 6)
            page = (out / "index.html").read_text(encoding="utf-8")
            for filename in HASHES:
                self.assertIn(f"../inputs/{filename}", page)
            self.assertEqual(page.count("<circle "), 30)
