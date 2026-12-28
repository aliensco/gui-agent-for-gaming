"""Offline checks for guide inputs, sealed comparisons and interrupted-video evidence."""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np

from ark import field_guide as fg
from ark import partial_record, round2, round2_rules, skill_pairs, study, transfer
from ark.brain import Brain, _Board, _State
from ark.formal import sha
from vision.images import read_image


class GuideTests(unittest.TestCase):
    def test_scoped_profile(self):
        original = fg.maps.EXTRA_SITES["3-1"]
        original_scene = transfer.scene
        with fg.profile():
            new = fg.config("3-1")
            ground = fg.maps.EXTRA_SITES["3-1"][0]
            self.assertNotIn((8, 2, "down"), ground)
            self.assertIn((6, 2, "left"), ground)
            self.assertEqual(len(fg.SLOTS), 9)
            self.assertEqual(new["max_placements"], 8)
            self.assertEqual(new["max_calls"], 20)
            self.assertEqual(new["guide_lanes"], [[6, 2], [7, 3], [7, 4]])
        self.assertIs(fg.maps.EXTRA_SITES["3-1"], original)
        self.assertIs(transfer.scene, original_scene)

    def test_cue_does_not_invent_lines(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        self.assertTrue(all(length == 0 for _, length in fg.route_support(im, "2-2")))
        cv2.line(im, (780, 185), (916, 242), (60, 65, 125), 3)
        scores = fg.route_support(im, "2-2")
        self.assertGreater(scores[0][1], 90)
        self.assertEqual(scores[2][1], 0)

    def test_rotation_and_facing(self):
        for d in ("up", "left", "right", "down"):
            site = (5, 2, d)
            zone = fg.footprint(site, "夜莺")
            self.assertEqual(len(zone), 12)
            for x in range(10):
                for y in range(7):
                    self.assertEqual((x, y) in zone, round2.covers(site, (x, y)))
        self.assertIn((7, 4), fg.footprint((6, 3, "right"), "能天使"))
        self.assertNotIn((7, 4), fg.footprint((5, 2, "right"), "能天使"))

    def test_keeps_legal_subsequence_and_blocks_invalid(self):
        state = dict(occupied=[], cards=[dict(name=n) for n in ("讯使", "克洛丝", "夜莺")])
        board = dict(
            legal={"讯使": [[7, 2]], "克洛丝": [[6, 3]], "夜莺": [[5, 2]]},
            directions=[
                dict(tile=[7, 2], direction="left"),
                dict(tile=[6, 3], direction="right"),
                dict(tile=[5, 2], direction="right"),
            ],
        )
        plan = [
            dict(operator=n, tile=[x, y], direction=d)
            for n, x, y, d in [
                ("讯使", 7, 2, "left"),
                ("克洛丝", 7, 4, "left"),
                ("夜莺", 5, 2, "right"),
            ]
        ]
        self.assertEqual(round2_rules.legal_opening(plan + plan, state, board), [plan[0], plan[2]])

    def test_two_receipts_for_casualty(self):
        lost = dict(operator="讯使", tile=[7, 2])
        ev = dict(
            image="a.png",
            action={"operator": "克洛丝"},
            absent=True,
            located=True,
            before=dict(slots=7),
            after=dict(slots=7),
            ok=True,
            exchange=dict(
                departed=lost, before_visible=True, after_visible=False, cooldown_added=True
            ),
        )
        first = dict(ev, image="prev.png", ok=False)
        self.assertTrue(round2_rules.valid_exchange(ev, first, [lost]))
        self.assertFalse(round2_rules.valid_exchange(ev, None, [lost]))
        self.assertFalse(round2_rules.valid_exchange(ev, first, []))
        self.assertFalse(round2_rules.valid_exchange(ev, dict(first, image="a.png"), [lost]))

    def test_shared_image_and_context(self):
        # Actual public frame if embedded in the submission. No device or network.
        folder = Path("runs/round2c/runs/base-A")
        if not (folder / "events.jsonl").exists():
            self.skipTest("public practice frames not installed")

        class Model:
            def preflight(self):
                pass

            def ask(self, role, system, skill, path, context):
                a = {"frame_id": context["frame_id"], "reason": "测试"}
                if role == "spatial":
                    a["candidates"] = [dict(operator="讯使", tile=[7, 2], direction="left")]
                else:
                    a.update(priority=["讯使"], reserve=0, wait=False)
                return json.dumps(a), dict(
                    model="deepseek-flash",
                    prompt_tokens=200,
                    completion_tokens=30,
                    elapsed_ms=30,
                    cost_micro_cny=640,
                )

        obs = next(
            e for e in study._timeline(folder / "events.jsonl") if e["event"] == "observation"
        )
        file = folder / obs["image"]
        with fg.profile():
            _, state, board = fg.scene("2-2", read_image(folder, obs["image"]), [], sha(file))
        obs.update(state=state, board=board)
        context = dict(
            frame_id=obs["frame_id"],
            state=_State.model_validate(state).model_dump(),
            recent_confirmed=[],
            **_Board.model_validate(board).model_dump(exclude_unset=True),
        )
        h = hashlib.sha256(json.dumps(context, ensure_ascii=False).encode()).hexdigest()
        doc = dict(model="deepseek-flash", skills=[study._digest(t) for t in fg.texts()])
        case = dict(id="probe", observation=obs, context_sha256=h)
        for cond in "CD":
            b = Brain(cond, *(fg.texts() if cond == "D" else ("", "")), max_calls=2, client=Model())
            action, tr = b.decide(file, obs["frame_id"], state, board)
            answer = dict(id="probe", condition=cond, trace=tr, action=action)
            skill_pairs.check(doc, case, cond, answer)
            with self.assertRaises(ValueError):
                skill_pairs.check(doc, dict(case, context_sha256="0" * 64), cond, answer)

    def test_unrelated_recovery_is_rejected(self):
        with TemporaryDirectory() as t:
            path = Path(t) / "sample.mp4"
            path.write_bytes(b"????mdat")
            with self.assertRaises(ValueError):
                list(partial_record.units(path, damaged=True))
            with self.assertRaises(ValueError):
                partial_record.verify_partial({"slot": "E1-E1"}, {"clips": []}, path.parent)

    def test_video_handoff_does_not_stop_secondary(self):
        from types import SimpleNamespace

        t = object.__new__(round2.Registered)
        t.primary = SimpleNamespace()
        t.proc = SimpleNamespace(poll=lambda: None)
        t.video = SimpleNamespace(stat=lambda: SimpleNamespace(st_size=4096))
        t.overlap_started = 10
        with (
            patch.object(t, "check"),
            patch.object(round2.Opening, "observe", return_value=0),
            patch.object(round2.pilot.Pilot, "stop_video") as stop,
            patch.object(round2.time, "monotonic", side_effect=[21, 22]),
        ):
            t.observe("probe")
            stop.assert_not_called()
            t.observe("probe")
            t.observe("probe")
            stop.assert_called_once_with(t.primary)
