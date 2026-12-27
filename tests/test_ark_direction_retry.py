"""仅在临时目录构造 ADB 事件，复核同一落点的一次选向补发。"""

import copy
import unittest

from ark import study
from tests import test_ark_adb_study as fixtures


class DirectionRetryTest(unittest.TestCase):
    def setUp(self):
        trial = self.trial = fixtures.AdbStudyTest()
        self.addCleanup(trial.doCleanups)
        trial.setUp()
        self.slot = "E1-P0"
        folder, events = trial.fixture(self.slot, terminal="failed")
        self.folder = folder
        self.config = study._read(folder / "settings.json")
        self.config.update(
            direction_retries=1, speed_after_battle_ms=25000, calibration="round2-720p-v1-1-7"
        )
        fixtures.dump(folder / "settings.json", self.config)

        def get(kind):
            return next(item for item in events if item["event"] == kind)

        old = get("receipt")
        pos = events.index(old)
        geo = get("geometry")
        geo["midpoint"] = [424, 360]
        # 第一张反馈帧未形成有效回执。下一张独立截图重新确认同一选向框。
        original = events[pos - 1]
        failed = dict(old, ok=False, located=False, absent=False, after=old["before"])
        retry = dict(
            event="direction_retry",
            action=old["action"],
            image="009-retry.png",
            geometry={k: v for k, v in geo.items() if k not in ("event", "t_ms")},
        )
        swipe = next(e for e in events if e.get("reason") == "direction-right")
        resent = dict(swipe, frame=retry["image"], params=[420, 360, 585, 360, 700])
        returned = dict(event="returned", kind="swipe", reason="direction-right")
        second = dict(original, image="010-feedback.png")
        events[pos + 1]["image"] = "011-failure.png"
        events[pos : pos + 1] = [
            failed,
            dict(original, image=retry["image"]),
            retry,
            resent,
            returned,
            second,
            dict(old, image=second["image"]),
        ]
        for name in ["009-retry.png", "010-feedback.png", "011-failure.png", "004-speed.png"]:
            (folder / name).write_bytes(fixtures.png("feedback"))
        speed = next(i for i, e in enumerate(events) if e.get("reason") == "speed")
        events[speed - 1]["image"] = "004-speed.png"
        events[speed]["frame"] = "004-speed.png"
        events.insert(speed, dict(event="speed_check", measured=1, image="004-speed.png"))
        for i, e in enumerate(events):
            e["t_ms"] = i * 10 + (25000 if i >= speed - 1 else 0)
        self.events = events

    def test_single_placement_and_no_strategy_attribution(self):
        row = self.trial.finish(self.slot, self.events, self.folder)
        self.assertEqual((row["actions"], row["confirmed"], row["calls"]), (1, 1, 2))
        self.assertEqual(row["failures"], ["execution"])
        doc = study._unlock(self.trial.root / "study.json")
        with self.assertRaisesRegex(ValueError, "策略"):
            study._context(self.trial.root, doc, "P", self.slot, "005-view.png", "测试")

    def test_required_prior_evidence_new_frame_and_same_swipe(self):
        for change in (
            "before",
            "image",
            "action",
            "requested",
            "offset",
            "limit",
            "midpoint",
            "direction",
            "dest",
            "second",
            "missing",
            "speed",
        ):
            ev = copy.deepcopy(self.events)
            i = next(i for i, e in enumerate(ev) if e["event"] == "direction_retry")
            retry = ev[i]
            if change == "before":
                del ev[i - 2]
            if change == "image":
                retry["image"] = "008-feedback.png"
            if change == "action":
                retry["action"] = dict(retry["action"], operator="乙")
            if change == "requested":
                retry["geometry"]["requested"] = [460, 360]
            if change == "offset":
                retry["geometry"]["offset_px"] = 33
            if change == "limit":
                retry["geometry"]["limit_px"] = 33
            if change == "midpoint":
                retry["geometry"]["midpoint"] = [470, 360]
            if change == "direction":
                ev[i + 1]["reason"] = "direction-left"
            if change == "dest":
                ev[i + 1]["params"][2] += 1
            if change == "second":
                ev[i + 4] = dict(ev[i - 2], image="010-feedback.png")
                ev[i + 5 : i + 5] = copy.deepcopy(ev[i - 1 : i + 5])
                ev[i + 5]["image"] = ev[i + 6]["image"] = ev[i + 7]["frame"] = "011-retry.png"
                (self.folder / "011-retry.png").write_bytes(fixtures.png("feedback"))
                for j, e in enumerate(ev[i + 5 :]):
                    e["t_ms"] = ev[i + 4]["t_ms"] + 10 * (j + 1)
            if change == "missing":
                del ev[i + 3]
            if change == "speed":
                for e in ev[8:]:
                    e["t_ms"] -= 25000
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.trial.finish(self.slot, ev, self.folder)

    def test_retry_missing_or_invalid_registration(self):
        for n in [None, 0, True, 2]:
            config = dict(self.config, direction_retries=n)
            if n is None:
                config.pop("direction_retries")
            fixtures.dump(self.folder / "settings.json", config)
            with self.subTest(n=n), self.assertRaisesRegex(ValueError, "重试"):
                self.trial.finish(self.slot, self.events, self.folder)
