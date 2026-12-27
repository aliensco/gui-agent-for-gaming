"""实拍编队页与离线扰动。输入原图保持只读，不生成标定会话。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ark.formation import REGIONS, compare, run
from vision.images import crop, read_image, save_image

ROOT = Path(__file__).resolve().parents[1] / "data" / "ready-1848"
FIRST, SECOND = (ROOT / f"capture-{i:05}.png" for i in (1, 2))
SOURCE_SHA256 = "1c2d3144f1ad3a8b4b64704c455855c3bbd365f7821aa3bf64a938352a9e2b7f"


class InvalidFrameTests(unittest.TestCase):
    def test_uniform_reference_cannot_match_itself(self):
        blank = np.zeros((720, 1280, 3), np.uint8)
        with self.assertRaisesRegex(ValueError, "纹理"):
            compare(blank, blank)

    def test_non_png_or_wrong_dimensions_do_not_create_output(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.png"
            out = Path(tmp) / "check"
            path.write_bytes(b"not a PNG")
            with self.assertRaisesRegex(ValueError, "PNG"):
                run(path, path, out)
            save_image(path, np.zeros((540, 960, 3), np.uint8))
            with self.assertRaisesRegex(ValueError, "1280"):
                run(path, path, out)
            self.assertFalse(out.exists())


@unittest.skipUnless(FIRST.is_file() and SECOND.is_file(), "缺少真实编队图 data/ready-1848")
class CapturedFormationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = read_image(ROOT, FIRST.name)
        cls.sample = read_image(ROOT, SECOND.name)

    def test_same_pixels_are_reported_without_claiming_stage_or_permission(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "match"
            result = run(FIRST, SECOND, out)
            self.assertEqual(result["reference"]["sha256"], SOURCE_SHA256)
            self.assertEqual(result["sample"]["file"], SECOND.name)
            self.assertTrue(result["identical_files"])
            self.assertTrue(result["matches_reference"])
            self.assertEqual(result["matching_slots"], 12)
            self.assertEqual(len(result["regions"]), 16)
            self.assertTrue(all(region["similarity"] == 1 for region in result["regions"].values()))
            self.assertIsNone(result["stage"])
            self.assertFalse(result["practice_confirmed"])
            self.assertFalse(result["click_authorized"])
            self.assertEqual(result["actions"], 0)
            self.assertEqual({p.name for p in out.iterdir()}, {"overlay.png", "report.json"})
            self.assertEqual(json.loads((out / "report.json").read_text(encoding="utf8")), result)
            self.assertEqual(read_image(out, "overlay.png").shape[1], 1280)
            with self.assertRaises(FileExistsError):
                run(FIRST, SECOND, out)

    def test_each_of_sixteen_regions_detects_its_own_occlusion(self):
        for name, rect in REGIONS.items():
            with self.subTest(region=name):
                changed = self.sample.copy()
                crop(changed, rect)[:] = 0
                result = compare(self.ref, changed)
                self.assertFalse(result["matches_reference"])
                misses = [key for key, row in result["regions"].items() if not row["matched"]]
                self.assertEqual(misses, [name])

    def test_changed_skill_is_detected_even_if_full_slot_matches(self):
        changed = self.sample.copy()
        # 局部遮挡仅占整卡的一小部分。
        changed[292:300, 198:206] = 0
        result = compare(self.ref, changed)
        slot = result["regions"]["slot-01"]
        self.assertGreaterEqual(slot["parts"]["whole"], result["threshold"])
        self.assertLess(slot["parts"]["skill"], result["threshold"])
        self.assertEqual(result["matching_slots"], 11)
        self.assertFalse(result["matches_reference"])

    def test_swapping_two_cards_only_rejects_their_positions(self):
        changed = self.sample.copy()
        a = crop(changed, REGIONS["slot-01"])
        b = crop(changed, REGIONS["slot-12"])
        a[:], b[:] = b.copy(), a.copy()
        result = compare(self.ref, changed)
        self.assertEqual(result["matching_slots"], 10)
        self.assertFalse(result["regions"]["slot-01"]["matched"])
        self.assertFalse(result["regions"]["slot-12"]["matched"])
        self.assertFalse(result["matches_reference"])

    def test_changed_reference_support_marker_is_rejected(self):
        altered = self.ref.copy()
        altered[182:237, 1104:1109] = 0
        with self.assertRaisesRegex(ValueError, "加号"):
            compare(altered, altered)
