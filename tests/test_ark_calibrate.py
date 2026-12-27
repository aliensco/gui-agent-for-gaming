"""标注结构与错误边界。测试图只用于文件检查，不生成实机标定。"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from ark import calibrate as c


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "检查.png"
        Image.new("RGB", (48, 32), "gray").save(self.path)
        self.item = dict(image=self.path.name, sha256=c._hash(self.path), rect=[0, 0, 48, 32])

    def test_reverse_selection_and_boundaries(self):
        self.assertEqual(c._rect([4, 5], [0, 0]), [0, 0, 5, 6])
        self.assertTrue(c._inside([1, 2, 3, 4], [4, 6]))
        self.assertFalse(c._inside([1, 2, 4, 4], [4, 6]))
        self.assertFalse(c._inside([True, 2, 3, 4], [4, 6]))

    def test_card_offsets_and_attack_range(self):
        info = {
            k: dict(image="cal/selected.png", rect=v)
            for k, v in {
                "icon": [36, 42, 12, 12],
                "card": [30, 30, 50, 40],
                "cost": [32, 32, 10, 9],
                "ready": [70, 60, 10, 5],
            }.items()
        }
        info["icon"].update(layer="ground", range="0,0；1，-1; 2 0")
        card = c._card(info, [0, 25, 80, 45])
        self.assertEqual(card["range"], [[0, 0], [1, -1], [2, 0]])
        self.assertEqual(card["cost_rect"], [-4, -10, 10, 9])
        self.assertEqual(card["center"], [19, 8])
        self.assertEqual(card["ready_offset"], [34, 18])
        info["cost"]["rect"][0] = 0
        with self.assertRaisesRegex(ValueError, "整卡"):
            c._card(info, [0, 25, 80, 45])
        info["cost"]["image"] = "cal/other.png"
        with self.assertRaisesRegex(ValueError, "同一张"):
            c._card(info, [0, 25, 80, 45])

    def test_input_file_digest_and_size(self):
        size, refs = c._sources(self.root, {"a": self.item, "b": self.item})
        self.assertEqual(size, [48, 32])
        self.assertEqual(len(refs), 1)
        with self.assertRaisesRegex(ValueError, "越界"):
            c._sources(self.root, {"a": dict(self.item, rect=[0, 0, 49, 32])})
        with self.assertRaisesRegex(ValueError, "变化"):
            c._sources(self.root, {"a": dict(self.item, sha256="mismatch")})
        other = self.root / "尺寸不同.png"
        Image.new("RGB", (128, 64)).save(other)
        with self.assertRaisesRegex(ValueError, "不一致"):
            c._sources(
                self.root, {"a": self.item, "b": dict(image=other.name, sha256=c._hash(other))}
            )

    def test_path_containment_and_export_gate(self):
        for name in ["../a.png", self.path.as_posix(), "a.jpg"]:
            with self.assertRaises(ValueError):
                c._capture(self.root, name)
        out = self.root / "out"
        with self.assertRaisesRegex(ValueError, "需要确认"):
            c.export(self.root, out, {})
        self.assertFalse(out.exists())
        out.mkdir()
        with self.assertRaisesRegex(ValueError, "已存在"):
            c.export(self.root, out, {}, confirmed=True)

    def test_practice_requires_independent_regions(self):
        marks = {
            k: dict(image="start.png", rect=[10 * i, 0, 10, 10]) for i, k in enumerate(c.PRACTICE)
        }
        self.assertEqual(c._practice(marks)["mode"], [10, 0, 10, 10])
        marks["mode"]["rect"][0] = 9
        with self.assertRaisesRegex(ValueError, "重叠"):
            c._practice(marks)
        marks["stage"]["image"] = "x.png"
        with self.assertRaisesRegex(ValueError, "同一帧"):
            c._practice(marks)

    def test_key_identity(self):
        f = dict(xy="3，4", view="drag", layer="high", direction="left", name="干员甲")
        self.assertEqual(c._key("grid", f), "grid/drag/high/3,4")
        self.assertEqual(c._key("occupied", f), "occupied/high/3,4/left")
        self.assertEqual(c._key("operator/ready", f), "operator/干员甲/ready")
        with self.assertRaises(ValueError):
            c._key("operator/icon", dict(f, name="甲/乙"))
        with self.assertRaises(ValueError):
            c._offsets("0,0;0,0")


if __name__ == "__main__":
    unittest.main()
