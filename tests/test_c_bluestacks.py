import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch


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
