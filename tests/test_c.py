import unittest

from environment.capture import DemoCamera
from environment.controller import DemoController
from vision.analyzer import DemoVision


class Actions(unittest.TestCase):
    def setUp(self):
        self.camera = DemoCamera()
        self.c = DemoController(self.camera)
        self.action = dict(
            event="action",
            action_id="a",
            frame_id=1,
            t_ms=0,
            run_id="test",
            type="deploy",
            tile=[2, 2],
            direction="up",
            operator="芬",
        )
        self.state = dict(
            event="state",
            frame_id=1,
            t_ms=0,
            run_id="test",
            phase="battle",
            life=3,
            kills=0,
            cards=[dict(name="芬", available=True, center=[20, 30], cost=9)],
            cost=12,
            occupied=[],
            calib_id="demo-v1",
        )

    def test_reject(self):
        for i, change in enumerate(
            [
                dict(frame_id=2),
                dict(cost=8),
                dict(occupied=[[2, 2]]),
                dict(cards=[]),
                dict(calib_id=None),
                dict(phase="loss"),
            ]
        ):
            self.assertNotEqual(
                self.c.execute(
                    {**self.action, "action_id": str(i)}, {**self.state, **change}, DemoVision()
                ),
                "sent",
            )
        self.assertFalse(self.camera.marks)

    def test_duplicate(self):
        for expected in ("sent", "duplicate"):
            self.assertEqual(self.c.execute(self.action, self.state, DemoVision()), expected)
        self.assertEqual(len(self.camera.marks), 1)
        self.assertEqual(self.c.verify(self.action, self.state, "sent")[0], "unknown")
