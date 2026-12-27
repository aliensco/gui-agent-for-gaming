"""合成白框夹具。只测试复算口径与导出，不读取实机目录。"""

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ark import round2_coordinates as coords


class CoordinatesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.im = np.zeros((720, 1280, 3), np.uint8)
        quad = np.array([[490, 150], [735, 360], [490, 570], [245, 360]], np.int32)
        cv2.polylines(self.im, [quad], True, (255, 255, 255), 3)

    def _trial(self, dx, measured=True, retry=False):
        events = []

        def log(event, **data):
            events.append(dict(event=event, t_ms=len(events) * 10, **data))

        def frame(name):
            path = self.folder / name
            path.write_bytes(cv2.imencode(".png", self.im)[1].tobytes())
            log("frame", image=name, sha256=coords.sha(path))
            return name

        action = dict(operator="山", tile=[2, 3], direction="up", frame_id=1)
        req = [490 + dx, 360]
        pre = frame("002-pre-drop.png")
        log("authorized", image=pre, action=action)
        log(
            "dispatch",
            kind="swipe",
            reason="place-山",
            params=[100, 650, *req, 1500],
            frame=pre,
        )
        frame("003-selector.png")
        if measured:
            _, g = coords._pixel_geometry("formal28", self.im, req)
            log("geometry", **g)
            if g["aligned"]:
                if retry:
                    log("receipt", image=frame("004-feedback.png"), action=action, ok=False)
                    log("direction_retry", image=frame("005-retry.png"), action=action, geometry=g)
                log(
                    "receipt",
                    image=frame("006-feedback.png"),
                    action=action,
                    ok=True,
                    absent=True,
                    located=True,
                )
        else:
            log("no_placement")
        return events

    def _rows(self, ev):
        return coords.slot_rows("formal28", self.folder, "base-A", "1-7", ev)

    def test_total_includes_no_frame_fit_and_wrong_tile_and_no_retry_duplication(self):
        rows = (
            self._rows(self._trial(14, retry=True))
            + self._rows(self._trial(50))
            + self._rows(self._trial(0, False))
        )
        s = coords.summary(rows)
        self.assertEqual(
            (s["selectors"], s["measured"], s["unmeasured"], s["over_32"]), (3, 2, 1, 1)
        )
        self.assertEqual((s["confirmed"], s["retried"], s["no_placement"]), (1, 1, 1))
        self.assertEqual((s["conditional"], s["all_selectors"]), (0.5, 0.333333))
        self.assertEqual((s["median_px"], s["p95_px"]), (32.0, 48.2))
        self.assertEqual(rows[0]["projected_px"], [449, 357])
        self.assertIsNone(coords.summary([rows[2]])["p95_px"])
        self.assertIsNone(coords.summary([])["all_selectors"])
        self.assertEqual(rows[2]["status"], "no_placement")
        out = self.folder / "overlay.png"
        coords.overlay(self.im, rows[0], out)
        with Image.open(out) as img:
            self.assertEqual(img.size, (1560, 870))

    def test_geometry_boundary_and_corruption(self):
        events = self._trial(32)
        self.assertTrue(self._rows(events)[0]["within_32"])
        geometry = next(e for e in events if e["event"] == "geometry")
        geometry["midpoint"][1] += 1
        with self.assertRaisesRegex(ValueError, "几何"):
            self._rows(events)
        events = self._trial(10)
        (self.folder / "003-selector.png").write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self._rows(events)

    def test_wrong_receipt_and_unmatched_selector_rejected(self):
        self.assertEqual(self._rows([]), [])
        events = self._trial(15)
        events[-1]["action"] = dict(events[-1]["action"], operator="煌")
        with self.assertRaisesRegex(ValueError, "反馈"):
            self._rows(events)
        with self.assertRaisesRegex(ValueError, "关联"):
            self._rows([e for e in events if e["event"] != "authorized"])
