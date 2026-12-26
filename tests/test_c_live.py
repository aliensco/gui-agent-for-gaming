import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from contracts import check
from environment.live import LiveCamera, LiveController
from evaluation.logger import RunLog


class LivePortTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sleep = patch("environment.live.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        self.log = RunLog(Path(tmp.name), "trial")
        folder = self.log.folder / "capture"
        folder.mkdir()
        (folder / "stub.jpg").write_bytes(b"fixture")
        self.rec = Mock(folder=folder, stop=Event())
        self.rec.window.scale = (1280, 720)
        self.rec.frame.return_value = dict(image="stub.jpg", size=[1280, 720], frame_id=11)
        self.clock = Mock(return_value=1.0)
        self.cam = LiveCamera(self.rec, clock=self.clock)
        self.mouse = Mock()
        self.inspect = Mock()
        self.confirm = Mock(return_value=True)
        self.vision = Mock()
        self.vision.grid_center.return_value = [400, 300]
        self.driver = LiveController(
            self.cam,
            self.mouse,
            calib_id="cal",
            inspect=self.inspect,
            confirm=self.confirm,
            max_age_ms=600,
            armed=True,
        )
        self.action = self.log.emit(
            "action",
            frame_id=0,
            action_id="a",
            type="deploy",
            operator="芬",
            tile=[2, 3],
            direction="up",
        )
        self.state = self.log.emit(
            "state",
            frame_id=0,
            phase="battle",
            cost=10,
            cards=[dict(name="芬", center=[200, 610], available=True, cost=9)],
            occupied=[],
            life=3,
            kills=1,
            calib_id="cal",
        )
        self.fresh = dict(
            self.state, safe=True, cards=[dict(self.state["cards"][0], center=[250, 610])]
        )
        self.panel = dict(
            phase="direction",
            safe=True,
            tile=[2, 3],
            calib_id="cal",
            origin=[410, 295],
            ends=dict(up=[410, 130]),
        )
        self.inspect.side_effect = [self.fresh, self.panel]
        self.log.emit("frame", frame_id=0, **self.cam.capture(self.log.folder, 0))

    def execute(self):
        return self.driver.execute(self.action, self.state, self.vision)

    def after(self):
        self.cam.capture(self.log.folder, 1)
        return dict(self.state, frame_id=1, occupied=[[2, 3]])

    def test_ports_and_receipt(self):
        sent = self.execute()
        self.assertEqual(sent, "sent")
        self.assertEqual(self.execute(), "duplicate")
        self.assertEqual(
            [c.args for c in self.mouse.gesture.call_args_list],
            [([250, 610], [400, 300]), ([410, 295], [410, 130])],
        )
        status, reason = self.driver.verify(self.action, self.after(), sent)
        self.assertEqual(status, "ok")
        check(self.log.emit("receipt", action_id="a", after_frame=1, status=status, reason=reason))

    def test_fresh_cost(self):
        self.fresh["cost"] = 8
        self.assertEqual(self.execute(), "cost")
        self.mouse.gesture.assert_not_called()

    def test_disabled(self):
        self.driver.armed = False
        self.assertEqual(self.execute(), "disarmed")
        self.mouse.gesture.assert_not_called()

    def test_wrong_tile_stops(self):
        self.panel["tile"] = [3, 2]
        sent = self.execute()
        self.assertEqual(self.mouse.gesture.call_count, 1)
        self.assertEqual(self.driver.verify(self.action, self.after(), sent)[0], "unknown")
        self.assertTrue(self.driver.halted)

    def test_invalid_marker(self):
        self.confirm.return_value = False
        sent = self.execute()
        self.assertEqual(self.driver.verify(self.action, self.after(), sent)[0], "unknown")
        self.assertTrue(self.driver.halted)

    def test_expired_even_with_new_action_timestamp(self):
        self.clock.return_value = 1.8
        self.assertEqual(self.execute(), "stale")
        self.mouse.gesture.assert_not_called()

    def test_popup(self):
        self.fresh["safe"] = False
        self.assertEqual(self.execute(), "check_failed")
        self.assertTrue(self.driver.halted)
        self.mouse.gesture.assert_not_called()

    def test_skill_uses_tile(self):
        self.action = self.log.emit(
            "action", frame_id=0, action_id="skill", type="skill", tile=[2, 3]
        )
        self.fresh["occupied"] = self.state["occupied"] = [[2, 3]]
        self.panel.update(phase="selected", skill_enabled=True, skill=[250, 111])
        self.assertEqual(self.execute(), "sent")
        self.assertEqual(
            [c.args for c in self.mouse.gesture.call_args_list], [([400, 300],), ([250, 111],)]
        )

    def test_wait(self):
        self.action = self.log.emit("action", frame_id=0, action_id="w", type="wait")
        self.assertEqual(self.execute(), "wait")
        self.mouse.gesture.assert_not_called()
