"""No real input, screen capture or API access on any OS."""

import json
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image

from agents.budget import Budget
from agents.coordinator import Coordinator
from agents.deepseek_client import DeepSeek, request_body
from agents.gui_planner import GuiStep, play
from agents.roles import Simulated
from environment.bluestacks.platform_io import desktop
from environment.live import LiveCamera
from evaluation.logger import RunLog


def step(frame, op="click", **fields):
    data = dict(frame=frame, screen="battle", previous="none", reason="测试", op=op)
    if op in ("click", "drag"):
        data["point"] = [60, 90]
    if op == "drag":
        data["end"] = [300, 240]
    return data | fields


class BridgeTests(unittest.TestCase):
    def test_c_jpeg(self):
        with TemporaryDirectory() as tmp:
            log = RunLog(Path(tmp), "trial")
            folder = log.folder / "capture"
            folder.mkdir()
            Image.new("RGB", (160, 90)).save(folder / "test.jpg")
            rec = Mock(folder=folder)
            rec.frame.return_value = dict(image="test.jpg", frame_id=10, size=[160, 90])
            cam = LiveCamera(rec)
            planner = Coordinator(
                log.folder,
                Simulated(),
                dict(description="test", calib_id="test", legal={"芬": [[2, 2]]}),
            )
            for i, phase in enumerate(["unknown", "battle"]):
                frame = log.emit("frame", frame_id=i, **cam.capture(log.folder, i))
                state = log.emit(
                    "state",
                    frame_id=i,
                    cost=12,
                    life=3,
                    kills=1,
                    phase=phase,
                    calib_id="test",
                    cards=[dict(name="芬", available=True, cost=9, center=[5, 8])],
                    occupied=[],
                )
                action = planner.decide(frame, state, {"group": "G1", "run_id": "trial"}, [])
                self.assertEqual(action["type"], "wait" if not i else "deploy")
                body = request_body("mock", "", "", log.folder / frame["image"], "")
                url = body["messages"][1]["content"][1]["image_url"]["url"]
                self.assertTrue(url.startswith("data:image/jpeg;base64,/9j/"))

    def test_gui_schema(self):
        for change in [
            {"frame": 1},
            {"op": "start"},
            {"op": "shell"},
            {"end": [20, 0]},
            {"point": [960, 2]},
            {"point": [False, 3]},
            {"screen": "direction"},
            {"point": [-1, 2]},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                GuiStep.model_validate(step(2) | change).command({"frame": 2, "size": [960, 540]})
        for screen in ("result", "unsafe"):
            self.assertEqual(
                GuiStep.model_validate(step(2, screen=screen)).command({"frame": 2}), {"op": "stop"}
            )

    def test_geometry(self):
        self.assertEqual(desktop((-2000, 50, 1200, 700), (2400, 1400), (1200, 700)), (-1400, 400))
        with self.assertRaises(ValueError):
            desktop((0, 0, 1200, 700), (2400, 1400), (2400, 1))


@unittest.skipUnless(find_spec("cv2"), "requires requirements-gui.txt")
class GuiLoopTests(unittest.TestCase):
    def setUp(self):
        import numpy as np

        from environment.bluestacks.agent import GUI
        from environment.bluestacks.client import Game
        from environment.bluestacks.recorder import Recorder

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "trial"
        self.win = Mock(rect=(0, 0, 1280, 720), scale=(1280, 720))
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[:360] = 190
        self.win.grab.return_value = image
        rec = Recorder(self.win, self.folder)
        self.addCleanup(lambda: rec.video.release() if rec.video is not None else None)
        self.gui = GUI(Game(rec, armed=True, max_age_ms=15000))
        self.mouse = self.enterContext(patch("environment.bluestacks.client.Mouse"))
        self.enterContext(patch("environment.bluestacks.client.sleep"))
        self.enterContext(patch("environment.bluestacks.agent.sleep"))
        self.responses = []
        self.contexts = []

        def fake_http(path, key, body, timeout):
            self.assertEqual(path, "/chat/completions")
            parts = body["messages"][1]["content"]
            self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))
            self.contexts.append(json.loads(parts[0]["text"]))
            return dict(
                choices=[
                    dict(
                        finish_reason="stop",
                        message=dict(content=json.dumps(self.responses.pop(0))),
                    )
                ],
                usage=dict(prompt_tokens=100, completion_tokens=40),
            )

        self.client = DeepSeek(
            "deepseek-flash",
            10,
            key="fixture",
            send=fake_http,
            budget=Budget(Path(tmp.name) / "ledger.db"),
        )

    def test_real_gui_and_fake_http(self):
        self.responses = [
            step(1, "drag"),
            step(
                3,
                "drag",
                screen="direction",
                previous="confirmed",
                point=[300, 240],
                end=[100, 240],
            ),
            step(5, previous="confirmed"),
            step(7, "stop", screen="result", previous="confirmed"),
        ]
        self.assertEqual(play(self.gui, self.client), "result")
        self.assertEqual([c["frame"] for c in self.contexts], [1, 3, 5, 7])
        self.assertEqual(self.contexts[1]["pending"]["op"], "drag")
        self.assertEqual(self.contexts[1]["visual_feedback"], "unchanged")
        calls = self.mouse.return_value.gesture.call_args_list
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0].args, ([80, 120], [400, 320]))
        logs = (self.folder / "events.jsonl").read_text(encoding="utf8")
        self.assertNotIn("base64", logs)
        self.assertEqual(logs.count('"event": "gui_receipt"'), 3)

    def test_disarmed(self):
        self.gui.game.armed = False
        self.responses = [step(1)]
        self.assertEqual(play(self.gui, self.client), "preview")
        self.mouse.assert_not_called()

    def test_old_response(self):
        self.responses = [step(99)]
        self.assertEqual(play(self.gui, self.client), "invalid_reply")
        self.mouse.assert_not_called()

    def test_unknown_no_repeat(self):
        self.responses = [step(1), step(3, previous="uncertain"), step(4, previous="failed")]
        self.assertEqual(play(self.gui, self.client), "failed_gesture")
        self.assertEqual(self.mouse.return_value.gesture.call_count, 1)

    def test_repeated_gesture(self):
        self.responses = [step(1), step(3, previous="confirmed")]
        self.assertEqual(play(self.gui, self.client), "repeat_guard")
        self.assertEqual(self.mouse.return_value.gesture.call_count, 1)

    def test_changed_image(self):
        image = self.win.grab.return_value
        self.win.grab.side_effect = [image, 255 - image, image]
        self.responses = [step(1)]
        self.assertEqual(play(self.gui, self.client), "rejected")
        self.mouse.assert_not_called()


@unittest.skipUnless(
    sys.platform == "win32" and find_spec("win32gui") and find_spec("cv2"),
    "requires Windows GUI dependencies",
)
class WindowsTests(unittest.TestCase):
    def test_release_on_lost_focus(self):
        from environment.bluestacks import win32_backend as windows

        rec = Mock(stop=Event())
        rec.window.rect = (-600, 10, 500, 280)
        rec.window.scale = (500, 280)
        rec.window.guard.side_effect = [None, None, RuntimeError("lost focus")]
        with patch.object(windows, "win32api") as api, patch.object(windows, "win32gui") as gui:
            gui.WindowFromPoint.return_value = rec.window.wid
            api.GetCursorPos.return_value = (-590, 20)
            api.GetAsyncKeyState.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "lost focus"):
                windows.Mouse(rec).gesture([10, 10], [100, 100])
            self.assertEqual(
                [c.args[0] for c in api.mouse_event.call_args_list],
                [windows.win32con.MOUSEEVENTF_LEFTDOWN, windows.win32con.MOUSEEVENTF_LEFTUP],
            )

    def test_window_crop_and_guard(self):
        from environment.bluestacks import win32_backend as windows

        with (
            patch.object(windows, "player_pid", return_value=12),
            patch.object(windows, "client_rect", return_value=(30, 50, 1300, 780)),
            patch.object(windows, "win32gui") as gui,
            patch.object(windows, "win32api") as api,
            patch.object(windows.ImageGrab, "grab") as grab,
        ):
            api.GetAsyncKeyState.return_value = 0
            gui.GetForegroundWindow.return_value = 44
            gui.GetWindow.return_value = 0
            grab.return_value = Image.new("RGB", (1280, 720))
            win = windows.Window(44, (0, 60, 20, 0))
            self.assertEqual(win.grab().shape, (720, 1280, 3))
            grab.assert_called_once_with(bbox=(30, 110, 1310, 830), all_screens=True)
            gui.GetForegroundWindow.return_value = 45
            with self.assertRaisesRegex(RuntimeError, "lost focus"):
                win.grab()
            grab.assert_called_once()
