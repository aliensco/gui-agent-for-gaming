"""Offline, synthetic tests. No experimental directory or recording is needed."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from ark import practice_fusion as pf


def image():
    rng = np.random.default_rng(120)
    im = rng.integers(0, 190, (720, 1280, 3), dtype=np.uint8)
    im[40:68, 1190:1201] = 250
    im[40:68, 1213:1224] = 250
    return im


def window():
    return [
        dict(
            slot="a", id=i, t_ms=i * 1000, title_visible=i != 2, hud=True, old=i != 2, sha256=str(i)
        )
        for i in range(1, 4)
    ]


class RecognitionTests(unittest.TestCase):
    def test_occluded_title_and_pause_dimming_are_distinct(self):
        ref = image()
        with patch.object(pf.baseline, "_reference", return_value=ref):
            self.assertTrue(pf.measure(ref, ref)["old"])
            sample = ref.copy()
            sample[35:73, 1185:1234] //= 2
            self.assertEqual(pf.measure(sample, ref)["rejected_by"], "pause")
            sample[51:72, 602:677] = 0
            result = pf.measure(sample, ref)
            self.assertEqual(result["rejected_by"], "title+pause")
            self.assertTrue(result["single"])
            self.assertFalse(result["title_visible"])
            sample[35:73, 1185:1234] = ref[35:73, 1185:1234]
            self.assertEqual(pf.measure(sample, ref)["rejected_by"], "title")
            for key in ("gear", "pause"):
                broken = sample.copy()
                pf.crop(broken, pf.HUD[key])[:] = 0
                self.assertFalse(pf.measure(broken, ref)["single"])
            pf.crop(sample, pf.HUD["tower"])[:] = 0
            self.assertTrue(pf.measure(sample, ref)["single"])
            pf.crop(sample, pf.HUD["cost"])[:] = 0
            self.assertFalse(pf.measure(sample, ref)["single"])

    def test_guard_rejects_single_sided_support_and_discontinuities(self):
        rows = window()
        pf.fuse(rows)
        self.assertEqual([r["added"] for r in rows], [False, True, False])
        for bad in [
            {"slot": "b"},
            {"t_ms": 2001 + pf.GAP_MS},
            {"t_ms": 2000},
            {"sha256": "1"},
            {"hud": False},
            {"title_visible": False},
            {"id": 4},
        ]:
            rows = window()
            rows[2].update(bad)
            pf.fuse(rows)
            self.assertFalse(rows[1]["fused"])
            self.assertTrue(rows[2]["fused"])
        rows = window()[:2]
        pf.fuse(rows)
        self.assertFalse(rows[1]["fused"])

    def test_only_looks_at_real_neighbor_evidence(self):
        # Identical HUD without a practice title could be a non-practice match.
        rows = window()
        for r in rows:
            r.update(old=False, title_visible=False)
        pf.fuse(rows)
        self.assertFalse(any(r["fused"] for r in rows))
        rows = window()
        rows[1]["hud"] = False
        pf.fuse(rows)
        self.assertFalse(rows[1]["fused"])


class EvidenceTests(unittest.TestCase):
    def test_labels_require_geometric_binding_and_ignore_success_flag(self):
        g = dict(event="geometry", aligned=True, requested=[620, 140])
        dispatch = dict(
            event="dispatch",
            kind="swipe",
            frame="a",
            reason="direction-left",
            params=[620, 140, 450, 140, 410],
        )
        self.assertEqual(pf.proxy("selector", "a", [g, dispatch], False)[1], "geometry")
        self.assertEqual(pf.proxy("selector", "b", [g, dispatch], False)[0], "unknown")
        r = dict(
            event="receipt",
            image="b",
            ok=False,
            absent=True,
            located=True,
            before={"slots": 6},
            after={"slots": 5},
        )
        self.assertEqual(
            pf.proxy("feedback", "b", [r], False), ("positive", "receipt", "unconfirmed")
        )
        r.update(ok=True, located=False)
        self.assertEqual(pf.proxy("feedback", "b", [r], False), ("unknown", "", "confirmed"))
        self.assertEqual(pf.proxy("transition", "b", [], False)[0], "unknown")
        self.assertEqual(pf.proxy("formation", "b", [], True)[0], "negative")
        self.assertEqual(pf.proxy("formation", "b", [], False)[0], "unknown")

    def test_tail_cut_before_access_or_filename_validation(self):
        events = [dict(event="dispatch", reason="one_practice")]
        events += [dict(event="frame", image=f"{i:03d}-view.png") for i in range(1, 34)]
        events.append({"event": "frame", "image": "../forbidden.png"})
        self.assertEqual(len(list(pf.included(events, "E1-E1"))), 33)
        with self.assertRaises(ValueError):
            list(pf.included(events, "base-A"))
        events.insert(-1, {"event": "result_title"})
        self.assertEqual(len(list(pf.included(events, "base-A"))), 33)

    def test_freeze_locks_the_algorithm_and_refuses_repeated_logs(self):
        prior = {
            "round": 1,
            "protocol": pf.protocol(),
            "events_sha256": {"s": "old"},
            "stages": {"s": "2-1"},
        }
        pf.check_frozen(prior, {"s": "new"}, prior["stages"])
        with self.assertRaises(ValueError):
            pf.check_frozen(prior, {"s": "old"}, prior["stages"])
        prior["protocol"]["anchor_ncc_gt"] = 0.2
        with self.assertRaises(ValueError):
            pf.check_frozen(prior, {"s": "new"}, prior["stages"])

    def test_two_extra_receipts_count_as_one_gesture_not_two_deployments(self):
        rows = [
            dict(slot="a", stage="2-1", selector_id=2),
            dict(
                slot="a",
                selector_id=2,
                receipt="unconfirmed",
                label_source="receipt",
                added=True,
                id=3,
            ),
            dict(
                slot="a",
                selector_id=2,
                receipt="unconfirmed",
                label_source="receipt",
                added=True,
                id=4,
            ),
            dict(
                slot="a",
                selector_id=2,
                receipt="confirmed",
                label_source="receipt",
                added=False,
                id=5,
            ),
            dict(slot="b", stage="2-1", selector_id=2),
        ]
        g = pf.gesture_counts(pf.by_gesture(rows))
        self.assertEqual(g["missing"], 1)
        self.assertEqual(g["extra_supported_frames"], 2)
        self.assertEqual(g["extra_directions"], 1)
        self.assertEqual(g["later_confirmed"], 1)
        self.assertEqual(g["still_unconfirmed"], 0)

    def test_round_trip_reports_and_rejects_tampered_screenshot(self):
        ref = image()
        blob = cv2.imencode(".png", np.zeros_like(ref))[1].tobytes()
        with TemporaryDirectory() as tmp, patch.object(pf.baseline, "_reference", return_value=ref):
            folder = Path(tmp).resolve()
            f = folder / "001-before.png"
            f.write_bytes(blob)
            events = [
                dict(event="frame", image=f.name, sha256=pf.sha(blob), t_ms=0),
                dict(event="dispatch", reason="one_practice"),
                dict(event="result_title"),
                dict(event="frame", image="002-settlement.png"),
            ]
            rows = pf.read_slot(folder, "1-7", events, ref)
            table = pf.summarize(rows)
            self.assertEqual(table[0]["frames"], 1)
            self.assertEqual(table[0]["fused"], 0)
            out = folder / "out"
            pf.save(
                out, rows, dict(summary=table, round=1, excluded=1, gestures=pf.gesture_counts([]))
            )
            self.assertEqual(json.loads((out / "report.json").read_bytes())["summary"], table)
            with (out / "differences.csv").open(encoding="utf-8-sig") as stream:
                self.assertEqual(list(csv.DictReader(stream)), [])
            with self.assertRaises(FileExistsError):
                pf.save(out, rows, dict(summary=table))
            f.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                pf.read_slot(folder, "1-7", events, ref)
