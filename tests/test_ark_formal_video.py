"""Small in-memory cases for the offline video gate. No game, real clips or cloud calls."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import numpy as np

from ark.formal_video import (
    HUD_BOXES,
    HUD_FILE,
    REFS,
    RUNS,
    TITLE31_BOXES,
    TITLE31_FILE,
    Cue,
    align,
    analyze,
    classify,
    digest,
    export,
    templates,
)
from ark.share_video import timeline

START = [
    Cue(0, "formation"),
    Cue(1, "black"),
    Cue(3, "loading"),
    Cue(5, "battle"),
    Cue(14, "battle"),
]
WIN = [
    Cue(14.2, "other"),
    Cue(15, "black"),
    Cue(17.6, "settlement", 0),
    Cue(18, "settlement", 2),
    Cue(18.3, "settlement", 3),
    Cue(20, "settlement", 3),
]
FAIL = [Cue(15, "other"), Cue(16, "failed"), Cue(19, "failed")]


class VideoGateTests(unittest.TestCase):
    def test_31_specific_loader_requires_every_landmark_and_never_counts_as_battle(self):
        rng = np.random.default_rng(31)
        refs = {
            k: rng.integers(0, 255, (y2 - y, x2 - x), np.uint8)
            for k, (_, (x, y, x2, y2)) in REFS.items()
        }
        im = np.full((720, 1280, 3), 64, np.uint8)
        loader = []
        for x, y, u, v in TITLE31_BOXES:
            patch31 = rng.integers(0, 255, (v - y, u - x), np.uint8)
            im[y:v, x:u] = cv2.cvtColor(patch31, cv2.COLOR_GRAY2BGR)
            loader.append(patch31)
        self.assertEqual(classify(im, 10, refs).kind, "other")
        refs["title31"] = loader
        self.assertEqual(classify(im, 10, refs).kind, "loading")
        for x, y, u, v in TITLE31_BOXES:
            partial = im.copy()
            partial[y:v, x:u] = 64
            self.assertEqual(classify(partial, 10, refs).kind, "other")
        with self.assertRaises(ValueError):
            analyze(START + [classify(im, 15, refs), Cue(16, "battle")])
        with self.assertRaises(ValueError):
            analyze(START + [classify(im, 15, refs)])

    @unittest.skipUnless((RUNS / TITLE31_FILE).is_file(), "3-1 screenshots unavailable")
    def test_31_public_cross_run_title_selector_and_failure(self):
        refs = templates("3-1")
        ordinary = templates("2-4")
        self.assertNotIn("title31", ordinary)
        for relative, expected in (
            ("transfer-C/005-transition.png", "loading"),
            ("transfer-D/006-transition.png", "loading"),
            ("transfer-C/008-battle.png", "battle"),
            ("transfer-D/013-selector.png", "battle"),
            ("transfer-D/024-transition.png", "battle"),
            ("transfer-C/015-failure.png", "failed"),
        ):
            file = (RUNS / TITLE31_FILE).parents[1] / relative
            with self.subTest(source=relative):
                im = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), 1)
                self.assertEqual(classify(im, 1, refs).kind, expected)
                if expected == "loading":
                    self.assertEqual(classify(im, 1, ordinary).kind, "other")
                    compressed = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 60])[1]
                    self.assertEqual(classify(cv2.imdecode(compressed, 1), 1, refs).kind, expected)

    def test_hidden_ribbon_needs_both_corners_and_top_and_bottom_battle_icons(self):
        rng = np.random.default_rng(96)
        frame = np.full((720, 1280, 3), 64, np.uint8)
        refs = {
            k: rng.integers(0, 255, (y2 - y, x2 - x), np.uint8)
            for k, (_, (x, y, x2, y2)) in REFS.items()
        }
        anchors = {}
        for key, (x, y, x2, y2) in HUD_BOXES.items():
            anchors[key] = rng.integers(0, 255, (y2 - y, x2 - x), np.uint8)
            frame[y:y2, x:x2] = cv2.cvtColor(anchors[key], cv2.COLOR_GRAY2BGR)
        self.assertEqual(classify(frame, 1, refs).kind, "other")
        refs["hud"] = anchors
        for missing, expected in [
            ((), "battle"),
            (("enemy",), "battle"),
            (("gear",), "other"),
            (("pause",), "other"),
            (("enemy", "tower"), "other"),
            (("cost", "remaining"), "other"),
            (("cost", "tower"), "other"),
        ]:
            with self.subTest(missing=missing):
                im = frame.copy()
                for key in missing:
                    x, y, x2, y2 = HUD_BOXES[key]
                    im[y:y2, x:x2] = 62
                self.assertEqual(classify(im, 1, refs).kind, expected)
        frame[166:245, 55:355] = cv2.cvtColor(refs["settlement"], cv2.COLOR_GRAY2BGR)
        self.assertEqual(classify(frame, 1, refs).kind, "settlement")
        self.assertEqual(classify(frame * 0, 1, refs).kind, "black")

    @unittest.skipUnless((RUNS / HUD_FILE).is_file(), "local practice captures unavailable")
    def test_2_1_direction_overlay_in_recorded_practice_screenshots(self):
        refs = templates("2-1")
        ordinary = templates("1-7")
        self.assertNotIn("hud", ordinary)
        folder = (RUNS / HUD_FILE).parent
        for name in ("017-selector.png", "023-selector.png"):
            im = cv2.imdecode(np.frombuffer((folder / name).read_bytes(), np.uint8), 1)
            self.assertEqual(classify(im, 1, ordinary).kind, "other")
            self.assertEqual(classify(im, 1, refs).kind, "battle")
            encoded = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 30])[1]
            self.assertEqual(classify(cv2.imdecode(encoded, 1), 1, refs).kind, "battle")

    def test_abort_discards_everything_after_first_hud_loss(self):
        unknown_tail = WIN + [Cue(21, "other"), Cue(26, "other"), Cue(30, "battle")]
        info = analyze(START + unknown_tail, privacy_abort=True)
        self.assertEqual(info["terminal"], "battle")
        self.assertTrue(info["full_black"])
        self.assertEqual(info["cutoff_s"], 13)
        self.assertEqual(info["last_hud_s"], 14)
        self.assertIsNone(info["first_terminal_pts_s"])
        self.assertIsNone(info["stable_badges"])
        with self.assertRaises(ValueError):
            analyze(START + unknown_tail)
        with self.assertRaises(ValueError):
            analyze(START[:-1] + unknown_tail, privacy_abort=True)

    @patch("ark.share_video.cv2.VideoCapture")
    def test_full_mask_checks_every_pixel_including_former_rating_area(self, capture):
        for value in (0, 1):
            frame = np.zeros((720, 1280, 3), np.uint8)
            frame[158, 190, 2] = value
            cap = Mock()
            cap.get.side_effect = [1280, 720, 0, 1800]
            cap.grab.side_effect = [True, True, False]
            cap.retrieve.return_value = (True, frame)
            capture.return_value = cap
            if value:
                with self.assertRaises(ValueError):
                    timeline("stub", 1, full_black=True)
            else:
                self.assertEqual(timeline("stub", 1, full_black=True), [0, 1.8])
            cap.release.assert_called_once()

    def test_early_mask_and_stable_stars(self):
        info = analyze(START + WIN)
        self.assertEqual(info["terminal"], "settlement")
        self.assertEqual(info["first_settlement_pts_s"], 17.6)
        self.assertEqual(info["black_transition_pts_s"], 15)
        self.assertEqual(info["cutoff_s"], 13.2)
        self.assertEqual(info["stable_badges"], 3)
        self.assertIsNone(analyze(START + WIN[:-1])["stable_badges"])

    def test_no_black_frame_still_masks(self):
        result = analyze(START + WIN[2:])
        self.assertEqual(result["cutoff_s"], 16.6)

    def test_failure_does_not_inherit_win_or_mask(self):
        outcome = analyze(START + FAIL)
        self.assertEqual(outcome["terminal"], "failed")
        self.assertIsNone(outcome["stable_badges"])
        self.assertIsNone(outcome["cutoff_s"])

    def test_reject_unconfirmed_scenes(self):
        for sequence in (
            START[1:],
            START + WIN + [Cue(25, "other")],
            START + FAIL + [Cue(22, "settlement")],
            START + [Cue(15, "other"), Cue(18, "other"), Cue(19, "battle")],
            START + [Cue(15, "failed")],
            [Cue(0, "battle"), Cue(0, "battle")],
        ):
            with self.subTest(sequence=sequence), self.assertRaises(ValueError):
                analyze(sequence)

    def test_synthetic_title_and_badge_crop(self):
        rng = np.random.default_rng(84)
        refs = {
            key: rng.integers(0, 255, (y2 - y, x2 - x), np.uint8)
            for key, (_, (x, y, x2, y2)) in REFS.items()
        }
        for key, (_, (x, y, x2, y2)) in REFS.items():
            frame = np.full((720, 1280, 3), 62, np.uint8)
            offset = 46 if key == "settlement" else 0
            frame[y + offset : y2 + offset, x:x2] = cv2.cvtColor(refs[key], cv2.COLOR_GRAY2BGR)
            if key == "settlement":
                for bx in (67, 142, 217):
                    frame[291:334, bx : bx + 40] = (250, 184, 20)
            cue = classify(frame, 1.3, refs)
            self.assertEqual(cue.kind, key)
            if key == "settlement":
                self.assertEqual(cue.badges, 3)

    def test_backup_requires_consistent_overlap(self):
        a = np.full((6, 6, 3), 10, np.uint8)
        b = np.full((6, 6, 3), 60, np.uint8)
        sync = align([(99.2, a), (102.2, b)], [(0, a), (3, b)], 99)
        self.assertEqual(sync["measured_offset_s"], 99.2)
        with self.assertRaises(ValueError):
            align([(99.2, b), (102.2, a)], [(0, a), (3, b)], 99)


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "private"
        self.out = self.root / "out"
        self.src.mkdir()
        self.out.mkdir()
        path = self.src / "raw.mp4"
        path.write_bytes(b"private footage")
        self.registration = self.out / "recording.json"
        self.registration.write_text(json.dumps({"source_sha256": digest(path)}))
        self.log = self.out / "events.jsonl"
        self.write_log("settlement")

    def write_log(self, status):
        entries = [
            dict(event="setup", slot="test", group_trial=True, stage="1-7"),
            dict(event="recording", utc="2026-01-01T00:00:00+00:00", t_ms=300),
            dict(event="dispatch", reason="one_practice"),
            dict(event=status),
            dict(event="end", t_ms=20700),
        ]
        self.log.write_text("".join(json.dumps(row) + "\n" for row in entries))

    def abort_log(self):
        entries = [json.loads(line) for line in self.log.read_text().splitlines()]
        entries[-2:-1] = [dict(event="result_title", t_ms=17500), dict(event="abort", t_ms=19300)]
        self.log.write_text("".join(json.dumps(row) + "\n" for row in entries))

    @patch("ark.formal_video.templates", return_value={})
    @patch("ark.formal_video.scan")
    def test_abort_requires_unconfirmed_result_title(self, scan, _):
        self.write_log("abort")
        with self.assertRaises(ValueError):
            export(self.src, self.out)
        scan.assert_not_called()
        self.abort_log()
        cues = START + WIN + [Cue(20.3, "other")]
        scan.return_value = analyze(cues, privacy_abort=True), [c.t for c in cues], []
        (self.src / "backup.mp4").write_bytes(b"never publish this")

        def fake(source, file, after, *, times, full_black):
            self.assertTrue(full_black)
            self.assertEqual(after, 13)
            file.write_bytes(b"redacted copy")
            return dict(
                masked_frames=sum(t >= after for t in times),
                peak_bgr_outside_crop=0,
                crop_xywh=[0] * 4,
            )

        with patch("ark.formal_video.redact", side_effect=fake):
            report = export(self.src, self.out)
        self.assertEqual(len(report["clips"]), 1)
        self.assertEqual(report["clips"][0]["source_sha256"], digest(self.src / "raw.mp4"))
        self.assertTrue(report["privacy_abort"])
        self.assertEqual(report["log_outcomes"], ["abort", "result_title"])
        self.assertFalse(report["covers_formation_to_result"])
        self.assertEqual(report["terminal"], "battle")
        self.assertEqual(report["video"]["retained_xywh"], [0] * 4)
        self.assertFalse((self.out / "continuation.mp4").exists())

    @patch("ark.formal_video.templates", return_value={})
    def test_wrong_source_rejected_before_reading_frames(self, _):
        self.registration.write_text('{"source_sha256":"other"}')
        with self.assertRaises(ValueError):
            export(self.src, self.out)
        self.assertFalse((self.out / "trial.mp4").exists())

    @patch("ark.formal_video.templates", return_value={})
    @patch("ark.formal_video.scan", return_value=(analyze(START), [0, 3, 5, 14], []))
    def test_incomplete_log_conflict_and_timeout(self, *_):
        with self.assertRaises(ValueError):
            export(self.src, self.out)
        self.write_log("timeout")
        with patch("ark.formal_video._remux", side_effect=lambda s, t, f: t.write_bytes(b"battle")):
            result = export(self.src, self.out)
        self.assertFalse(result["covers_formation_to_result"])
        self.assertEqual(result["terminal"], "battle")
        self.assertEqual(result["log_outcomes"], ["timeout"])

    @patch("ark.formal_video.templates", return_value={})
    @patch("ark.formal_video.scan", return_value=(analyze(START + WIN), [0, 3, 5, 14, 18, 20], []))
    def test_postcheck_failure_never_publishes_temp_file(self, *_):
        def bad_encode(source, out, after, **kwargs):
            out.write_bytes(b"broken")
            raise ValueError("failed outside-crop verification")

        with (
            patch("ark.formal_video.redact", side_effect=bad_encode),
            self.assertRaises(ValueError),
        ):
            export(self.src, self.out)
        self.assertFalse((self.out / "trial.mp4").exists())
        self.assertFalse((self.out / "video.json").exists())
        self.assertEqual((self.src / "raw.mp4").read_bytes(), b"private footage")
