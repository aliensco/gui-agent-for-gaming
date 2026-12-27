import csv
import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from vision.evaluate import evaluate
from vision.geometry import Geometry


class FixtureVision:
    """模拟已知误差，单独复算评测逻辑。投影用真实的 Geometry。"""

    size = (100, 80)
    source = "synthetic"

    def __init__(self):
        points = [[0, 0, 4, 4], [5, 0, 84, 4], [0, 3, 4, 64], [5, 3, 84, 64]]
        layers = {"ground": points, "high": points}
        self.geo = Geometry(
            dict(
                grid=[5, 3],
                size=self.size,
                revision="test",
                tiles=dict(
                    ground=[[i, j] for i in range(5) for j in (0, 1)],
                    high=[[i, 2] for i in range(5)],
                ),
                views=dict(battle=layers, drag=layers, direction=layers),
            )
        )
        self.reference_hashes = set()
        self.reference_pixels = set()
        self.after = [dict(name="星", center=[30, 74])]
        self.errors = {0: None, 19: 18}
        self.peak_after = 0.34

    def inspect(self, folder, frame):
        if set(frame) != {"image", "view", "size", "frame_id"}:
            raise AssertionError("下发给视觉的请求夹带标注字段")
        n = frame["frame_id"]
        before = [dict(name="风", center=[30, 74]), dict(name="星", center=[65, 74])]
        cost = self.errors.get(n, n)
        return (
            dict(cost=cost, life=3, kills=n, cards=before if n == 0 else self.after),
            dict(
                view="battle",
                avatar_threshold=0.84,
                scores={"cost": 0.9, "avatars": {"风": self.peak_after if n else 1.0}},
                reasons=[] if cost is not None else ["低分"],
            ),
        )


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "报告"
        self.vision = FixtureVision()
        self.frames = []
        for i in range(20):
            name = f"战斗{i}.png"
            Image.new("RGB", self.vision.size, (i, i, i)).save(self.root / name)
            self.frames.append(dict(image=name, view="battle", cost=i, kills=i, life=3))
        self.centers = [
            dict(image="战斗0.png", view="battle", tile=[x, y], pixel=[12 + 16 * x, 14 + 20 * y])
            for x in range(5)
            for y in (0, 2)
        ]
        self.centers[0]["pixel"][0] += 4  # 恰好 1/4 格，计为未通过。
        self.labels = dict(
            source="synthetic",
            frames=self.frames,
            centers=self.centers,
            reorder=dict(
                before="战斗0.png",
                after="战斗1.png",
                name="星",
                removed="风",
                before_center=[65, 74],
                after_center=[30, 74],
                tolerance_px=2,
            ),
        )

    def report(self):
        path = self.root / "labels.json"
        path.write_text(json.dumps(self.labels), encoding="utf-8")
        return evaluate(self.vision, path, self.out)

    def test_exact_thresholds_and_unknown_not_zero(self):
        result = self.report()
        self.assertTrue(result["passed"])
        self.assertEqual((result["cost_correct"], result["cost_unknown"]), (18, 1))
        self.assertEqual((result["center_correct"], result["life_correct"]), (9, 20))
        self.assertEqual(json.loads((self.out / "summary.json").read_text("utf8")), result)
        self.assertTrue(json.loads((self.out / "reorder.json").read_text("utf8"))["disappeared"])
        for name, count in (("costs", 20), ("centers", 10)):
            with (self.out / f"{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), count)
            self.assertEqual(rows[0]["passed"], "False")
            if name == "costs":
                self.assertEqual((rows[0]["predicted"], rows[0]["reasons"]), ("", "低分"))

    def test_minimum_counts_and_both_heights(self):
        for c in self.centers:
            if c["tile"][1] == 2:
                c["tile"][1], c["pixel"][1] = 1, 34
        self.assertFalse(self.report()["center_passed"])
        self.frames.pop()
        self.centers.pop(0)
        result = self.report()
        self.assertFalse(result["cost_passed"])
        self.assertFalse(result["center_passed"])

    def test_view_audit_separate_from_projection(self):
        Image.new("RGB", self.vision.size, (25, 30, 45)).save(self.root / "单独格心.png")
        self.centers[-1].update(image="单独格心.png", view="direction")
        result = self.report()
        self.assertEqual(result["center_view_correct"], 9)
        with (self.out / "centers.csv").open(encoding="utf-8-sig", newline="") as stream:
            row = list(csv.DictReader(stream))[-1]
        self.assertEqual((row["view_match"], row["passed"]), ("False", "True"))

    def test_reorder_requires_next_card_and_removal(self):
        self.vision.peak_after = 0.97
        self.assertFalse(self.report()["reorder_passed"])
        self.vision.peak_after = 0.34
        for cards in (
            [],
            [dict(name="星", center=[65, 74])],
            [dict(name="星", center=[30, 74]), dict(name="风", center=[65, 74])],
        ):
            self.vision.after = cards
            self.assertFalse(self.report()["reorder_passed"])

    def test_source_leakage_and_renamed_frames(self):
        self.labels["source"] = "capture"
        with self.assertRaisesRegex(ValueError, "来源"):
            self.report()
        self.labels["source"] = "synthetic"
        file = self.root / "战斗0.png"
        self.vision.reference_hashes.add(sha256(file.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "标定图"):
            self.report()
        self.vision.reference_hashes.clear()
        self.vision.reference_pixels.add(sha256(bytes(100 * 80 * 3)).hexdigest())
        with self.assertRaisesRegex(ValueError, "标定图"):
            self.report()
        self.vision.reference_pixels.clear()
        Image.new("RGB", self.vision.size, (0, 0, 0)).save(
            self.root / "战斗1.png", compress_level=0
        )
        with self.assertRaisesRegex(ValueError, "重复图像"):
            self.report()

    def test_reject_bad_paths_duplicate_or_fitted_centers(self):
        self.centers.append(self.centers[0])
        with self.assertRaisesRegex(ValueError, "格心重复"):
            self.report()
        self.centers.pop()
        self.frames[-1]["image"] = "../fake.png"
        with self.assertRaisesRegex(ValueError, "路径"):
            self.report()
        self.vision.geo.control_points["battle", "ground"] = {(0.5, 0.5)}
        with self.assertRaisesRegex(ValueError, "拟合"):
            self.report()
