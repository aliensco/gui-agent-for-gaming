"""只测试本地 OpenCV，无设备、模型或网络调用。"""

import json
import unittest
from unittest.mock import patch

import numpy as np

from ark import real_digits as d


class RecognitionTests(unittest.TestCase):
    def test_no_automatic_constants_for_blank_image(self):
        blank = np.zeros((720, 1280, 3), np.uint8)
        values, details = d.predict(blank, [])
        self.assertEqual(values, dict.fromkeys(d.FIELDS))
        self.assertTrue(all(not r["hits"] for r in details.values()))
        with self.assertRaises(ValueError):
            d.predict(blank[:500], [])

    def test_weak_and_ambiguous_templates_are_rejected(self):
        vec = np.array([1.0, 0.0])
        near = np.array([0.98, 0.2])
        far = np.array([0.0, 1.0])
        for a, b in ((vec, near), (far, far)):
            self.assertEqual(d._match(vec, [("1", a), ("2", b)])["symbol"], "?")
        self.assertEqual(d._match(vec, [("1", vec), ("1", vec), ("9", far)])["symbol"], "1")

    def test_missing_digits_do_not_get_imputed_or_dropped_from_denominator(self):
        expected = dict(zip(d.FIELDS, next(iter(d.TEST.values())), strict=True))
        got = dict(expected, cost=None, slots=0)
        metrics = d.metrics([dict(predicted=got, label=expected)])
        self.assertEqual((metrics["n"], metrics["correct"], metrics["rejected"]), (5, 3, 1))
        self.assertEqual(metrics["exact_frames"], 0)

    def test_train_holdout_disjoint_and_duplicates_refused(self):
        self.assertFalse(set(d.TRAIN) & set(d.TEST))
        with patch.dict(d.TEST, d.TRAIN), self.assertRaisesRegex(ValueError, "重叠"):
            d.evaluate()
        with (
            patch.object(d, "train", return_value=([], {n: n for n in d.TRAIN})),
            patch.object(d, "_load", return_value=(None, next(iter(d.TRAIN)))),
            self.assertRaisesRegex(ValueError, "重复"),
        ):
            d.evaluate()


@unittest.skipUnless(
    all((d.SOURCE / f).is_file() for f in (*d.TRAIN, *d.TEST)), "需配套 18 张实机 PNG"
)
class RealFramesTests(unittest.TestCase):
    def test_full_run_uses_training_templates_only(self):
        report = d.evaluate()
        self.assertEqual(len({r["sha256"] for r in report["train"] + report["cases"]}), 18)
        self.assertEqual({row["file"] for row in report["templates"]}, set(d.TRAIN))
        self.assertEqual(set(report["template_counts"]), set("0123456789/"))
        self.assertEqual((report["metrics"]["correct"], report["metrics"]["n"]), (65, 65))
        self.assertEqual(report["metrics"]["exact_frames"], 13)
        self.assertEqual(sum(s["unseen_n"] for s in report["metrics"]["fields"].values()), 24)
        self.assertEqual(report["actions"], 0)
        self.assertFalse(report["counts_toward_study"])
        json.dumps(report, allow_nan=False)
        page = d._page(report, d.SOURCE, d.OUTPUT)
        for filename in d.TEST:
            self.assertIn("../ark-17-pilot/" + filename, page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)

    def test_changing_holdout_annotation_does_not_change_prediction(self):
        file = "late/capture-00001.png"
        with patch.dict(d.TEST, {file: (1, 0, 1, 1, 1)}, clear=True):
            report = d.evaluate()
        self.assertEqual(report["metrics"]["correct"], 0)
        self.assertEqual(
            report["cases"][0]["predicted"], dict(cost=59, slots=4, kills=33, total=41, life=10)
        )

    def test_missing_components_cause_rejection(self):
        bank, _ = d.train(d.SOURCE)
        image, _ = d._load(d.SOURCE / "044-pre-drop.png")
        normal = d.components

        def obscure(frame, box, red):
            chars = normal(frame, box, red)
            if box == d.BOXES["enemies"]:
                return chars[:2] + chars[3:]  # 15/41 缺失分隔符
            return [] if red else chars

        with patch.object(d, "components", side_effect=obscure):
            prediction, _ = d.predict(image, bank)
        self.assertEqual(prediction, dict(cost=34, slots=5, kills=None, total=None, life=None))
