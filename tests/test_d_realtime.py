"""只读合成像素，设备与请求全部替换。用屏障检验调用顺序，不依赖 CPU 快慢。"""

import time
import unittest
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from ark.pilot import digest
from evolution import d_frozen as frozen
from evolution import d_realtime as rt
from evolution.d_sampling import save
from evolution.d_signals import FEATURES, OUTPUT, Screen, predict, preference, speed


class TestTiming(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.raw = np.random.default_rng(0).integers(0, 60, (720, 1280, 3), dtype=np.uint8)
        self.held = self.raw.copy()
        cv2.fillConvexPoly(
            self.held, np.int32([[1196, 34], [1196, 72], [1226, 53]]), (255, 255, 255)
        )
        self.before = dict(life=3, slots=6, cost=12, kills=0, total=50)
        self.after = self.before.copy()
        model = SimpleNamespace(
            scene=lambda *args: (
                self.before,
                dict(cards=[dict(name="A", cost=12, available=True)]),
                dict(legal={"A": [[1, 1]]}, description="", frame_sha256=None),
            ),
            decide=Mock(return_value=(dict(type="wait", frame_id=1), {})),
            calls=0,
            discard=Mock(),
        )
        self.events, self.order = [], []
        self.pause, self.confirmed, self.stop = Event(), Event(), Event()
        self.t = t = SimpleNamespace(
            root=root,
            number=0,
            actions=[],
            model=model,
            stage="2-4",
            process_view=Mock(),
            fresh=time.monotonic(),
            autoplay=True,
            battle_seen=True,
            log=lambda e, **kw: self.events.append((e, kw)),
            _send=self.send,
            observe=self.read,
        )
        t.save_frame = lambda im, name: save(t, im, name)
        self.monitor = Mock()
        self.monitor.observe.return_value = dict(ground=[], air=[], new_air=False)
        for mod in (rt, frozen):
            stack.enter_context(patch.object(mod, "playing", lambda stage, im: im is self.raw))
        stack.enter_context(patch.object(rt.formal, "speed_of", return_value=2))
        stack.enter_context(
            patch.object(
                rt.round2, "read_hud", lambda im: self.before if im is self.raw else self.after
            )
        )
        self.loop = stack.enter_context(rt.realtime(t, monitor=self.monitor, stop=self.stop.is_set))

    def read(self, label, keep):
        self.t.fresh = time.monotonic()
        self.order.append(label)
        if self.order.count("frozen") == 2:
            self.confirmed.set()
        return self.raw if label in ("resumed", "feedback") else self.held

    def send(self, kind, coords, reason):
        self.order.append(reason)
        if reason == "think_pause":
            self.pause.set()

    def test_pause_does_not_wait_for_png_or_http(self):
        real = rt.write_frame

        def locked(*args):
            self.assertTrue(self.pause.wait(2))
            return real(*args)

        def answer(path, fid, state, board):
            self.assertTrue(self.confirmed.wait(2))
            self.assertEqual(board["frame_sha256"], digest(path.read_bytes()))
            self.assertEqual(path.name, "001-view.png")
            np.testing.assert_array_equal(cv2.imread(str(path)), self.raw)
            return dict(type="wait", frame_id=fid), {}

        self.t.model.decide.side_effect = answer
        with patch.object(rt, "write_frame", locked):
            self.t.process_view(self.raw)
        self.assertEqual(
            self.order,
            [
                "think_pause",
                "frozen",
                "frozen",
                "held",
                "held",
                "think_resume",
                "resumed",
                "resumed",
            ],
        )
        self.assertEqual(self.loop.clock.state, "running")
        self.assertIn("pause_return", dict(self.events))

    def test_deploy_confirmed_after_both_paused_swipes(self):
        t, model = self.t, self.t.model
        action = dict(type="deploy", frame_id=1, operator="A", tile=[1, 1], direction="right")
        card = dict(name="A", cost=12, available=True, center=[101, 660])
        model.scene = lambda *args: (
            self.before,
            dict(cards=[card]),
            dict(legal={"A": [[1, 1]]}, directions=[dict(tile=[1, 1], direction="right")]),
        )
        model.decide.return_value = (action, {})
        model._pending = action
        model.confirm = Mock()

        def read(label, keep=True):
            if label == "frozen-feedback":
                self.after.update(slots=5, cost=0)
            im = self.read(label, keep)
            if keep:
                t.save_frame(im, label)
            return im

        t.observe = read
        with (
            patch.object(frozen.time, "sleep"),
            patch.object(t, "check", create=True),
            patch.object(rt.round2.maps, "center", return_value=(375, 340)),
            patch.object(rt.round2.maps, "anchors", return_value=dict(map_ok=True, side=False)),
            patch.object(
                frozen.transfer, "cards", side_effect=lambda im, c: [card] if c == 12 else []
            ),
            patch.object(
                frozen.transfer, "locate", side_effect=lambda *args: self.after["slots"] == 5
            ),
            patch.object(rt.round2, "geometry", return_value=dict(aligned=True)),
            patch.object(
                rt.round2,
                "read_hud",
                side_effect=lambda im: (
                    self.after.copy()
                    if im is self.held or "think_resume" in self.order
                    else self.before.copy()
                ),
            ),
        ):
            t.process_view(self.raw)
        self.assertLess(self.order.index("place-A"), self.order.index("direction-right"))
        self.assertLess(self.order.index("direction-right"), self.order.index("think_resume"))
        self.assertLess(self.order.index("think_resume"), self.order.index("feedback"))
        self.assertEqual(t.actions, [action])
        model.confirm.assert_called_once_with(action)

    def test_model_failure_releases(self):
        self.t.model.decide.side_effect = ValueError("refused")
        with self.assertRaisesRegex(ValueError, "refused"):
            self.t.process_view(self.raw)
        self.assertIn("think_resume", self.order)

    def test_change_before_pause_discarded(self):
        self.after["life"] = 2
        self.t.model.decide.return_value = (dict(type="deploy", frame_id=1), {})
        with patch.object(self.loop.clock, "frozen_drop") as drop:
            self.t.process_view(self.raw)
        drop.assert_not_called()
        self.t.model.discard.assert_called_once()
        self.assertEqual(self.loop.clock.state, "running")

    def test_stop_does_not_click(self):
        self.stop.set()
        with self.assertRaises(ValueError):
            self.t.process_view(self.raw)
        self.assertFalse(self.order)
        self.t.model.decide.assert_not_called()

    def test_timeout_no_blind_resume(self):
        self.t.observe = lambda *args: self.raw
        with patch.object(frozen.time, "sleep"), self.assertRaisesRegex(ValueError, "未确认"):
            self.t.process_view(self.raw)
        self.assertEqual(self.order, ["think_pause"])

    def test_late_or_wrong_frame(self):
        self.t.fresh -= 1
        self.t.process_view(self.raw)
        self.assertEqual(self.order, [])
        self.t.fresh = time.monotonic()
        with self.assertRaisesRegex(ValueError, "原图不符"):
            self.t.process_view(self.raw)
        self.assertIn("think_resume", self.order)

    def test_paid_or_missing_hud_invalidates_decision(self):
        self.assertFalse(rt.stable(self.before, dict(self.before, cost=11)))
        self.assertFalse(rt.stable(self.before, dict(self.before, slots=None)))

    def test_labels_and_first_deployment(self):
        screen = Screen()
        for case in product((0, 1), repeat=len(FEATURES)):
            if not case[1] or case[2]:
                self.assertEqual(predict(screen.tree, case), OUTPUT[preference(*case)])
        for cost, danger, expected in [(9, False, 2), (10, False, 1), (9, True, 1)]:
            self.assertEqual(
                speed(cost=cost, price=12, danger=danger, first=True, slow=True), expected
            )
        self.assertEqual(screen.step(self.before, set(), [], 0, None, 0, flight=True)[0], "notify")
        self.assertEqual(screen.step(self.before, {"A"}, [], 0, None, 1)[0], "pause")
        self.assertEqual(screen.step(self.before, {"A"}, [], 0, None, 2)[0], "skip")
