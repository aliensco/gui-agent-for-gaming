import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ark.hud import audit, report, run_case, save, scoped_merge, sha, zoom
from vision.images import save_image

VALUES = dict(kills=0, total=53, life=3, cost=10, slots=8)


class Fake:
    def preflight(self):
        pass

    def ask(self, role, system, skill, path, context):
        assert role == "hud"
        got = VALUES.copy()
        if not skill:
            got.update(cost=None, tool="none")
        elif context["round"] == "full":
            got.update(cost=8, tool="both")
        else:
            assert context["previous"]["tool"] == "both"
            got["tool"] = None
        return json.dumps(got), dict(
            model="deepseek-flash",
            prompt_tokens=300,
            completion_tokens=25,
            cost_micro_cny=800,
            elapsed_ms=40,
        )


class HUDTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="战斗读数-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        inputs = self.root / "inputs"
        inputs.mkdir()
        self.image = inputs / "one.png"
        save_image(self.image, np.zeros((180, 320, 3), np.uint8))
        self.label = dict(sha256=sha(self.image.read_bytes()), values=VALUES)
        save(inputs / "labels.json", dict(one=self.label))
        self.target = self.root / "one"

    def test_usage_and_independent_reference(self):
        self.assertEqual(run_case(self.image, self.target, client=Fake())["calls"], 3)
        info = report(self.root)
        self.assertEqual((info["distinct_calls"], info["cost_micro_cny"]), (3, 2400))
        self.assertEqual(info["cases"]["one"]["direct"]["errors"], ["cost"])
        self.assertEqual(info["cases"]["one"]["skill"]["correct"], 5)
        self.assertFalse(info["counts_toward_study"])

    def test_tamper(self):
        run_case(self.image, self.target, client=Fake())
        (self.target / "skill-crop.png").write_bytes(b"edited")
        with self.assertRaises(ValueError):
            audit(self.target, self.label)
        with self.assertRaises(FileExistsError):
            run_case(self.image, self.target, client=Fake())

    def test_crop_choices(self):
        for name in ("upper", "lower", "both"):
            _, areas = zoom(self.image.read_bytes(), name)
            self.assertEqual(len(areas), 2 if name == "both" else 1)
        with self.assertRaises(ValueError):
            zoom(self.image.read_bytes(), "outside")

    def test_scoped_updates_keep_unseen_values_including_zero(self):
        first = dict(VALUES, slots=0, cost=42)
        next_read = dict(VALUES, slots=None, cost=None, kills=6)
        self.assertEqual(scoped_merge(first, next_read, ["upper"]), dict(first, kills=6))
        self.assertEqual(
            scoped_merge(first, next_read, ["lower"]), dict(first, slots=None, cost=None)
        )
