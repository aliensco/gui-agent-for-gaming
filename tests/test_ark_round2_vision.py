"""Tests use only generated arrays, fixture CSVs and mocks for the archived recognizers."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from ark import round2_vision as v


def detection(name, x):
    return dict(name=name, center=[x, 668], available=True)


def frame_info(number=1):
    return dict(round=number, stage="1-7", slot="base-A", file="003-view.png", sha256="a" * 64)


class ScoringTests(unittest.TestCase):
    def test_cost_is_predicted_even_when_read_hud_rejects(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        for number, cost in [(1, None), (2, 12)]:
            with (
                patch.object(v.tv, "read_hud", return_value={"cost": cost}),
                patch.object(v.tv, "practice", return_value=True),
                patch.object(v.round2, "practice", return_value=False),
                patch.object(v.tv, "cards", return_value=[]) as one,
                patch.object(v.round2, "cardbar", return_value=[]) as two,
            ):
                pred, _ = v.predict(image, number)
                self.assertEqual(pred["practice"], int(number == 1))
                active, other = (one, two) if number == 1 else (two, one)
                active.assert_called_once_with(image, cost)
                other.assert_not_called()

    def test_all_labels_remain_in_recall_and_localization_denominators(self):
        rows = v.card_rows(
            frame_info(),
            {"A": 100, "B": 200, "C": 300},
            [detection("A", 110), detection("C", 330), detection("D", 418)],
            {"A", "C", "D"},
        )
        s = v.card_summary(rows)
        self.assertEqual((s["labeled"], s["misses"], s["unlabelled_predictions"]), (3, 1, 1))
        self.assertEqual(s["recall"], 2 / 3)
        self.assertEqual(s["localization_rate"], 1 / 3)
        self.assertEqual(s["center_mae_on_hits"], 20)
        self.assertEqual(s["center_p95_on_hits"], 30)
        self.assertIsNone(rows[1]["abs_error_px"])
        self.assertFalse(rows[1]["within_10px"])
        empty = v.card_summary(v.card_rows({}, {"C": 40}, [], set()))
        self.assertEqual(empty["recall"], 0)
        self.assertIsNone(empty["center_mae_on_hits"])

    def test_na_and_rejected_labels_are_not_interchangeable(self):
        rows = [
            v.field_row(
                frame_info(),
                "blind",
                {"cost": 7, "practice": 1},
                {"cost": None, "practice": 0},
                False,
            ),
            v.field_row(
                frame_info(),
                "blind",
                {"cost": None, "practice": None},
                {"cost": 2, "practice": 1},
                False,
            ),
            v.field_row(
                frame_info(), "blind", {"cost": 3, "practice": 1}, {"cost": 3, "practice": 1}, False
            ),
            v.field_row(frame_info(), "formation", {"practice": 0}, {"practice": 1}, False),
        ]
        s = v.summarize(rows, [])
        self.assertEqual(s["hud_fields"]["cost"]["rejected"], 1)
        self.assertEqual(s["hud_fields"]["cost"]["na"], 1)
        self.assertEqual(s["hud_accuracy"], 0.5)
        self.assertEqual(s["complete_hud_frames"], 0)
        self.assertEqual(s["blind_practice"]["fn"], 1)
        self.assertEqual(s["blind_practice"]["fp"], 0)
        self.assertEqual(s["formation_negatives"]["fp"], 1)
        self.assertIsNone(s["cards"]["recall"])

    def test_examples_mark_only_detections_and_leave_hud_pixels_intact(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        marked = v.draw(image, [detection("A", 150)])
        self.assertFalse(image.any())
        self.assertTrue(marked[668, 150].any())
        self.assertFalse(marked[668, 400].any())
        self.assertTrue(marked[489, 1205].any())
        for x, y, x2, y2 in v.real_digits.BOXES.values():
            self.assertFalse(marked[y:y2, x:x2].any())


class ArchiveTests(unittest.TestCase):
    def test_second_labels_use_the_scored_round_only(self):
        with patch.object(v.study, "_unlock", side_effect=FileNotFoundError) as unlock:
            with self.assertRaises(FileNotFoundError):
                v.evaluate_round(2, self.ann, set())
            unlock.assert_called_once_with(v.ROOT / "runs" / "round2c" / "study.json")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ann = self.root / "first"
        self.ann.mkdir()
        self.labels = self.ann / "labels.csv"
        self.cards = self.ann / "cards.csv"
        key = "base-A,003-view.png," + "a" * 64
        self.labels.write_text(
            ",".join((*v.KEY, *v.FIELDS)) + "\n" + key + ",10,8,NA,0,50,1\n", encoding="utf-8-sig"
        )
        self.card_line = key + ",风笛,104.5\n"
        self.cards.write_text("slot,file,sha256,name,x\n" + self.card_line, encoding="utf-8")

    def test_csv_identity_and_duplicate_protection(self):
        truth, hashes = v.annotations(self.ann)
        entry = truth["base-A", "003-view.png"]
        self.assertEqual(entry["cards"], {"风笛": 104.5})
        self.assertIsNone(entry["labels"]["life"])
        self.assertEqual(hashes["labels.csv"], v.digest(self.labels.read_bytes()))
        for bad in (
            self.card_line * 2,
            self.card_line.replace("a" * 64, "b" * 64),
            self.card_line.replace("104.5", "1280"),
            self.card_line.replace("003-view.png", "../foo.png"),
        ):
            self.cards.write_text("slot,file,sha256,name,x\n" + bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                v.annotations(self.ann)
        with self.assertRaises(ValueError):
            v.annotated_number("2", "practice")

    def test_never_enters_private_tail_and_prefers_formation(self):
        events = [
            dict(event="frame", image="001-before.png", sha256="a" * 64),
            dict(event="frame", image="002-formation.png", sha256="b" * 64),
            dict(event="dispatch", reason="one_practice"),
        ]
        events.extend(
            dict(event="frame", image=f"{i:03d}-view.png", sha256="c" * 64) for i in range(3, 34)
        )
        events.append(dict(event="frame", image="../private.png"))
        index, negative = v.eligible_frames(events, True)
        self.assertEqual(len(index), 33)
        self.assertEqual(negative, "002-formation.png")
        with self.assertRaises(ValueError):
            v.eligible_frames(events, False)
        events.insert(-1, dict(event="result_title"))
        self.assertEqual(len(v.eligible_frames(events, False)[0]), 33)

    def test_corrupt_or_wrong_size_screenshot_rejected(self):
        f = self.root / "003-view.png"
        f.write_bytes(cv2.imencode(".png", np.zeros((720, 1280, 3), np.uint8))[1].tobytes())
        self.assertEqual(v.load(self.root, f.name, v.digest(f.read_bytes())).shape, (720, 1280, 3))
        with self.assertRaises(ValueError):
            v.load(self.root, f.name, "d" * 64)
        f.write_bytes(cv2.imencode(".png", np.zeros((346, 400, 3), np.uint8))[1].tobytes())
        with self.assertRaises(ValueError):
            v.load(self.root, f.name, v.digest(f.read_bytes()))

    def test_reports_and_fresh_output_guard(self):
        def stub(number, folder, bank):
            info = frame_info(number)
            rows = [v.field_row(info, "blind", {"cost": 1}, {"cost": 2}, True)]
            cards = v.card_rows(info, {"A": 145}, [], bank)
            summary = v.summarize(rows, cards)
            summary.update(
                log_hashes={"base-A": str(number)},
                sample=dict(slot="base-A", file=info["file"], output=f"sample-r{number}.png"),
            )
            return rows, cards, summary, np.zeros((720, 1280, 3), np.uint8)

        out = self.root / "out"
        with (
            patch.object(v, "references", return_value={1: set(), 2: set()}),
            patch.object(v, "evaluate_round", side_effect=stub),
        ):
            result = v.run(self.ann, self.root / "second", out)
            self.assertEqual(result["rounds"]["合并"]["cards"]["misses"], 2)
            self.assertEqual(result, json.loads((out / "report.json").read_bytes()))
            self.assertIn("sample-r2.png", (out / "report.md").read_text(encoding="utf-8"))
            self.assertTrue((out / "sample-r1.png").is_file())
            with (out / "cards.csv").open(encoding="utf-8-sig") as stream:
                self.assertEqual([r["status"] for r in csv.DictReader(stream)], ["miss", "miss"])
            with self.assertRaises(ValueError):
                v.run(self.ann, self.root / "second", out)
