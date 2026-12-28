import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch


@unittest.skipUnless(find_spec("cv2"), "optional GUI dependencies")
class CalibrationTests(unittest.TestCase):
    def test_previews_in_chinese_directory(self):
        import numpy as np

        from environment.bluestacks.calibrate import calibrate
        from vision.images import read_image

        first = np.zeros((90, 160, 3), np.uint8)
        first[20:50, 30:60] = (10, 90, 200)
        second = 255 - first
        window = Mock(wid=1, rect=(0, 0, 160, 90), original=(0, 0, 160, 90))
        window.grab.side_effect = [first, second]
        with TemporaryDirectory() as root, patch("environment.bluestacks.calibrate.sleep"):
            target = Path(root) / "蓝叠 标定" / "第一局"
            calibrate(window, target)
            np.testing.assert_array_equal(read_image(target, "preview0.png"), first)
            np.testing.assert_array_equal(read_image(target, "preview1.png"), second)
            ruler = read_image(target, "ruler.png")
            self.assertEqual(ruler.shape, first.shape)
            self.assertFalse(np.array_equal(ruler, first))


@unittest.skipUnless(
    sys.platform == "darwin" and find_spec("Quartz") and find_spec("cv2"),
    "optional macOS capture dependencies",
)
class MacTests(unittest.TestCase):
    def test_retina_negative_origin(self):
        from environment.bluestacks.capture import desktop

        self.assertEqual(desktop((-1300, 68, 1196, 673), (2392, 1346), (1196, 672)), (-702, 404))
        with self.assertRaises(ValueError):
            desktop((26, 68, 1196, 673), (1196, 673), (1196, 100))

    def test_image_guard(self):
        import numpy as np

        from environment.bluestacks.client import check_reference

        im = np.zeros((250, 250, 3), np.uint8)
        im[:120] = 255
        check_reference(im, im.copy(), [[45, 40]])
        other = im.copy()
        other[30:50, 35:55] = 0
        with self.assertRaises(RuntimeError):
            check_reference(im, other, [[45, 40]])

    def test_up_after_abort(self):
        from environment.bluestacks.mouse import Mouse

        rec = Mock()
        rec.stop.is_set.return_value = False
        rec.window.rect = (26, 68, 1196, 673)
        rec.window.scale = (2392, 1346)
        rec.window.guard.side_effect = [None, RuntimeError("lost focus")]
        with patch("environment.bluestacks.mouse.q") as q:
            with self.assertRaisesRegex(RuntimeError, "lost focus"):
                Mouse(rec).gesture([10, 10], [100, 110])
            self.assertEqual(
                [call.args[1] for call in q.CGEventCreateMouseEvent.call_args_list],
                [q.kCGEventLeftMouseDown, q.kCGEventLeftMouseUp],
            )

    def test_recording(self):
        import cv2
        import numpy as np

        from environment.bluestacks.recorder import Recorder

        win = Mock(rect=(0, 32, 320, 181))
        win.grab.return_value = np.full((181, 320, 3), 125, np.uint8)
        with TemporaryDirectory() as tmp:
            rec = Recorder(win, Path(tmp) / "clip")
            try:
                row = rec.frame()
            finally:
                rec.video.release()
            self.assertEqual(tuple(row["size"]), (320, 181))
            cap = cv2.VideoCapture(str(rec.folder / "run.mp4"))
            try:
                self.assertEqual(cap.read()[1].shape[:2], (182, 320))
            finally:
                cap.release()

    def test_local_game(self):
        import numpy as np

        from environment.bluestacks.client import Game
        from environment.bluestacks.recorder import Recorder

        win = Mock(rect=(10, 20, 320, 180), scale=(320, 180))
        image = np.full((180, 320, 3), 75, np.uint8)
        image[:80] = 200
        win.grab.return_value = image
        with (
            TemporaryDirectory() as tmp,
            patch("environment.bluestacks.client.Mouse") as mouse,
            patch("environment.bluestacks.client.sleep"),
        ):
            rec = Recorder(win, Path(tmp) / "run")
            try:
                game = Game(rec)
                fid = game.observe()["frame_id"]
                self.assertEqual(game.drag(fid, [10, 20], [80, 80])["status"], "preview")
                self.assertEqual(game.click(fid, [10, 20])["status"], "rejected")
                mouse.assert_not_called()
                game = Game(rec, armed=True)
                fid = game.observe()["frame_id"]
                sent = game.start_once(fid, [20, 25])
                self.assertEqual(sent["status"], "unknown")
                self.assertGreater(sent["after_frame"], fid)
                self.assertEqual(
                    game.start_once(game.observe()["frame_id"], [20, 25])["status"], "rejected"
                )
                mouse.return_value.gesture.assert_called_once()
            finally:
                rec.video.release()

    def test_json_tool_loop(self):
        import numpy as np

        from environment.bluestacks.agent import GUI
        from environment.bluestacks.client import Game
        from environment.bluestacks.recorder import Recorder

        win = Mock(rect=(26, 68, 1196, 673), scale=(2392, 1346))
        image = np.full((1346, 2392, 3), 85, np.uint8)
        image[:650] = 211
        win.grab.return_value = image
        with (
            TemporaryDirectory() as tmp,
            patch("environment.bluestacks.client.Mouse") as mouse,
            patch("environment.bluestacks.client.sleep"),
        ):
            rec = Recorder(win, Path(tmp) / "run")
            try:
                gui = GUI(Game(rec, armed=True))
                frame = gui.request(dict(op="observe"))
                self.assertEqual(frame["size"], (960, 540))
                crop = gui.request(dict(op="crop", box=[100, 100, 40, 30], frame=1))
                self.assertTrue(Path(crop["image"]).exists())
                for bad in [
                    dict(op="click", point=[960, 300]),
                    dict(op="shell"),
                    dict(op="click", point=[15, 20], repeat=2),
                ]:
                    with self.assertRaises(ValueError):
                        gui.request(dict(bad, frame=1))
                action = dict(op="drag", frame=1, point=[0, 0], end=[480, 270], ms=300)
                result = gui.request(action)
                self.assertEqual(result["visual_feedback"], "unchanged")
                self.assertGreater(result["frame"], result["after"])
                self.assertTrue(Path(result["image"]).exists())
                with self.assertRaises(ValueError):
                    gui.request(action)
                mouse.return_value.gesture.assert_called_once_with(
                    [1, 1], [1197, 674], duration=0.30
                )
                win.grab.return_value = 255 - image
                rejected = gui.request(dict(op="click", frame=result["frame"], point=[400, 300]))
                self.assertEqual(rejected["status"], "rejected")
                self.assertEqual(mouse.return_value.gesture.call_count, 1)
            finally:
                rec.video.release()

    def test_empty_player_overlay_only(self):
        from environment.bluestacks.capture import transparent_overlay

        layer = dict(kCGWindowOwnerPID=123, kCGWindowLayer=3)
        with patch("environment.bluestacks.capture.empty_pixels", return_value=True) as check:
            self.assertFalse(transparent_overlay(layer, (0, 0, 1, 1), 999))
            check.assert_not_called()
            self.assertTrue(transparent_overlay(layer, (0, 0, 1, 1), 123))
            check.return_value = False
            self.assertFalse(transparent_overlay(layer, (0, 0, 1, 1), 123))
