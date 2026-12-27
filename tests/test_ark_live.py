"""只使用临时目录、模拟传输和合成图的系统级回归。禁止将这些记录计入实战。"""

import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2

from ark.brain import Brain
from ark.connection import decode_png
from ark.device import DeviceError
from ark.live import Config, Mission, StartCheck, load_config, run, unchanged
from ark.study import _audit_actions, initialize, ticket
from vision.fixtures import _point, _render, generate
from vision.images import read_image, save_image
from vision.perception import BattleVision


class Transport:
    def __init__(self):
        self.seen = []

    def preflight(self):
        pass

    def ask(self, role, system, skill, png, context):
        self.seen.append((context["frame_id"], role, context["state"]["cost"], png.read_bytes()))
        first = not context["recent_confirmed"]
        name, tile = ("岩", [2, 2]) if first else ("星", [2, 1])
        reply = dict(frame_id=context["frame_id"], reason="合成回归检查")
        if role == "spatial":
            reply.update(candidates=[dict(operator=name, tile=tile, direction="right")])
        else:
            reply.update(priority=[name], reserve=0, wait=False)
        return json.dumps(reply), dict(
            model="deepseek-flash",
            prompt_tokens=100,
            completion_tokens=10,
            cost_micro_cny=280,
            elapsed_ms=1,
        )


class DeviceDouble:
    def __init__(self, base, names):
        self.started = time.monotonic()
        self.base, self.names, self.inputs = base, iter(names), []

    def record(self):
        pass

    def capture(self):
        return (self.base / (next(self.names) + ".png")).read_bytes()

    def check_stop(self):
        pass

    def tap(self, p):
        self.inputs.append(p)

    def loading(self, seconds):
        assert self.inputs and seconds == 20

    def drag(self, start, end, verify):
        self.inputs.append([start, end])
        if not verify(self.capture()):
            raise ValueError("拒绝松手")


class FieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        area = TemporaryDirectory()
        cls.addClassCleanup(area.cleanup)
        cls.root = Path(area.name)
        cls.base = cls.root / "images"
        generate(cls.base)
        cfg = json.loads((cls.base / "profile.json").read_text(encoding="utf-8"))
        after = _render("battle", 77, 4, 3, 7, placed=True)
        after[415:535, 48:187] = 0
        cx, cy = map(round, _point("battle", "high", 2.5, 1.5))
        cv2.circle(after, (cx, cy), 19, (70, 240, 185), -1)
        save_image(cls.base / "second.png", after)
        cfg["occupied"].append(dict(image="second.png", tile=[2, 1], direction="right"))
        (cls.base / "profile.json").write_text(json.dumps(cfg), encoding="utf8")
        cls.cfg = Config(
            stage="x",
            profile="profile.json",
            size=[960, 540],
            drag_px=90,
            practice=dict(
                image="holdout/01.png",
                mode=[52, 18, 155, 43],
                stage=[374, 18, 66, 43],
                button=[66, 433, 48, 48],
            ),
        )
        initialize(cls.root / "study", "x", "y", "z")
        cls.spec = ticket(cls.root / "study", "base-D")

    def build(self, names):
        self.eye = BattleVision(self.base / "profile.json")
        self.device = DeviceDouble(self.base, names)
        self.client = Transport()
        self.brain = Brain(
            "D", self.spec["p_text"], self.spec["e_text"], self.cfg.max_calls, client=self.client
        )
        self.target = self.root / self._testMethodName
        self.target.mkdir()
        return Mission(
            self.target,
            self.cfg,
            self.eye,
            StartCheck(self.base, self.cfg),
            self.device,
            self.brain,
            self.spec,
        )

    def test_two_deployments_feedback_and_terminal(self):
        names = [
            "holdout/" + n
            for n in (
                "01",
                "01",
                "01",
                "01",
                "drag",
                "direction",
                "direction",
                "02",
                "02",
                "02",
                "drag",
                "direction",
                "direction",
            )
        ]
        names += ["second", "holdout/win", "holdout/win"]
        engine = self.build(names)
        row = engine.run()
        records = [
            json.loads(line)
            for line in (self.target / "events.jsonl").read_text(encoding="utf8").splitlines()
        ]
        self.assertEqual(row["outcome"], "win", records[-2:])
        self.assertEqual(row["mode"], "test-only")
        self.assertTrue(row["first_deploy_ok"])
        self.assertEqual(row["actions"], 2)
        self.assertEqual((row["confirmed"], row["calls"], row["cost_micro_cny"]), (2, 4, 1120))
        self.assertEqual(len(self.device.inputs), 5)
        self.assertEqual([x[2] for x in self.client.seen], [24, 24, 16, 16])
        self.assertNotEqual(self.client.seen[0][3], self.client.seen[2][3])
        self.assertEqual(self.device.inputs[3][0], (117, 472))
        self.assertEqual(len([r for r in records if r["event"] == "authorized"]), 2)
        audit = _audit_actions(self.target, records, row)
        self.assertTrue(audit["new_image_replanned"])
        self.assertEqual(len(audit["confirmed_trace"]), 2)
        self.assertEqual(records[-1]["image"], row["settlement"])
        self.assertNotEqual(records[-1]["first_image"], row["settlement"])
        for record in records:
            if record["event"] == "proposal":
                board = record["board"]
                verified = [d["tile"] for d in board["directions"]]
                for tiles in board["legal"].values():
                    self.assertTrue(all(tile in verified for tile in tiles))

    def test_call_limit_after_deployment_keeps_observing_without_extra_requests(self):
        self.cfg = self.cfg.model_copy(update={"max_calls": 2})
        sequence = ["01"] * 4 + ["drag", "direction", "direction"] + ["02"] * 3 + ["win"] * 2
        engine = self.build(["holdout/" + name for name in sequence])
        with patch("ark.live.time.sleep"):
            row = engine.run()
        self.assertEqual((row["outcome"], row["confirmed"], row["calls"]), ("win", 1, 2))
        self.assertEqual((len(self.client.seen), len(self.device.inputs)), (2, 3))
        events = (self.target / "events.jsonl").read_text(encoding="utf8").splitlines()
        guards = [e for line in events if (e := json.loads(line))["event"] == "observe_only"]
        self.assertEqual([e["reason"] for e in guards], ["call_limit"])

    def test_720p_synthetic_deployment_pixels_and_ocr(self):
        # 仅缩放离线几何图案及配套标定，验证内容区像素，不接触模拟器。
        def scale(numbers):
            return [round(n * 4 / 3) for n in numbers]

        def scale_regions(entry):
            for key in ("rect", "center", "ready_offset", "cost_rect"):
                if key in entry:
                    entry[key] = scale(entry[key])
            return entry

        original, self.base = self.base, self.root / "images-720p"
        profile = json.loads(
            (original / "profile.json").read_text(encoding="utf8"), object_hook=scale_regions
        )
        profile["size"] = [1280, 720]
        profile["roi"] = {key: scale(rect) for key, rect in profile["roi"].items()}
        for view in profile["views"].values():
            for controls in view.values():
                for row in controls:
                    row[2:] = scale(row[2:])
        practice = self.cfg.practice.model_copy(
            update={k: scale(getattr(self.cfg.practice, k)) for k in ("mode", "stage", "button")}
        )
        self.cfg = self.cfg.model_copy(
            update=dict(size=profile["size"], drag_px=120, practice=practice)
        )
        sequence = ["01"] * 4 + ["drag", "direction", "direction", "02", "win", "win"]
        names = ["holdout/" + name for name in sequence]
        files = [p.relative_to(original) for p in (original / "cal").glob("*.png")]
        for file in [*files, "second.png", *(name + ".png" for name in set(names))]:
            image = cv2.resize(read_image(original, file), (1280, 720))
            save_image(self.base / file, image)
        (self.base / "profile.json").write_text(json.dumps(profile), encoding="utf8")
        engine = self.build(names)
        with patch("ark.live.time.sleep"):
            row = engine.run()
        self.assertEqual((row["mode"], row["confirmed"], row["outcome"]), ("test-only", 1, "win"))
        self.assertEqual([entry[2] for entry in self.client.seen], [24, 24])
        self.assertEqual(decode_png(self.client.seen[0][3]).shape[:2], (720, 1280))
        _, (card, landing), (face, end) = self.device.inputs
        self.assertEqual(card, tuple(scale([117, 472])))
        self.assertEqual(end, (face[0] + 120, face[1]))
        for view, actual in (("drag", landing), ("direction", face)):
            expected = scale(_point(view, "ground", 2.5, 2.5))
            self.assertLessEqual(max(abs(a - b) for a, b in zip(actual, expected, strict=True)), 1)

    def test_start_guard_refuses_other_image(self):
        engine = self.build(["holdout/win"])
        self.assertFalse(engine.run()["started"])
        self.assertFalse(self.device.inputs)

    def test_denied_tap_is_not_a_started_episode(self):
        engine = self.build(["holdout/01"] * 2)
        with patch.object(self.device, "tap", side_effect=DeviceError("拒绝过期输入")):
            row = engine.run()
        self.assertFalse(row["started"])
        self.assertEqual(row["failures"], ["execution"])
        self.assertFalse(self.device.inputs)

    def test_settlement_without_battle_is_not_a_result(self):
        engine = self.build(["holdout/" + n for n in ("01", "01", "win", "win")])
        row = engine.run()
        self.assertEqual(row["outcome"], "interrupted")
        self.assertEqual(row["failures"], ["vision"])
        self.assertIsNone(row["settlement"])
        self.assertEqual(row["calls"], 0)

    def test_conflicting_settlement_frames_stop_the_episode(self):
        engine = self.build(["holdout/" + n for n in ("01", "01", "01", "loss", "win")])
        with patch("ark.live.time.sleep"):
            row = engine.run()
        self.assertEqual(row["outcome"], "interrupted")
        self.assertEqual(row["failures"], ["vision"])
        self.assertIsNone(row["settlement"])
        self.assertEqual(len(self.device.inputs), 1)

    def test_win_before_dispatch_is_not_agent_success(self):
        engine = self.build(["holdout/" + n for n in ("01", "01", "01", "win", "win")])
        with patch("ark.live.time.sleep"):
            row = engine.run()
        self.assertEqual(row["outcome"], "interrupted")
        self.assertEqual(row["failures"], ["no_confirmed_deployment"])
        self.assertTrue((self.target / row["settlement"]).exists())
        self.assertEqual((row["actions"], row["confirmed"], len(self.device.inputs)), (0, 0, 1))

    def test_preflight_synthetic_denied(self):
        p = self.base / "session.json"
        p.write_text(self.cfg.model_dump_json(), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "实机必须"):
            load_config(p)
        with self.assertRaisesRegex(ValueError, "one-practice"):
            run(self.root / "study", "base-D", p)

    def test_preflight_checks_direction_instead_of_image_truth_value(self):
        # 只替换加载器的返回对象，不改夹具来源，不生成实机标定。
        path = self.base / "preflight.json"
        path.write_text(self.cfg.model_dump_json(), encoding="utf8")
        eye = BattleVision(self.base / "profile.json")
        with patch("ark.live.BattleVision") as loader:
            reader = loader.return_value
            reader.source, reader.size, reader.positive = "capture", eye.size, eye.positive
            self.assertIs(load_config(path)[1], reader)
            reader.positive = [(tile, None, img) for tile, _, img in eye.positive]
            with self.assertRaisesRegex(ValueError, "方向标注"):
                load_config(path)

    def test_discard_when_situation_changes(self):
        engine = self.build(["holdout/" + n for n in ("01", "01", "01", "02", "loss", "loss")])
        row = engine.run()
        self.assertEqual((row["outcome"], row["invalid"], len(self.device.inputs)), ("loss", 1, 1))

    def test_capture_time_counts_against_proposal_age(self):
        engine = self.build(["holdout/" + n for n in ("01", "01", "01", "01", "loss", "loss")])
        snapshot = engine.snapshot

        def delayed(role, data=None):
            frame = snapshot(role, data)
            if role == "observe":
                frame["capture_ms"] = engine.cfg.max_age_ms + 1
            return frame

        with patch.object(engine, "snapshot", delayed), patch("ark.live.time.sleep"):
            row = engine.run()
        self.assertEqual((row["outcome"], row["invalid"], len(self.device.inputs)), ("loss", 1, 1))

    def test_wrong_drag_does_not_send_direction(self):
        engine = self.build(["holdout/" + n for n in ("01", "01", "01", "01", "01")])
        row = engine.run()
        self.assertEqual((row["outcome"], len(self.device.inputs)), ("interrupted", 2))
        self.assertEqual((row["actions"], row["confirmed"]), (0, 0))
        self.assertFalse(row["first_deploy_ok"])

    def test_masks_hide_before_upload(self):
        engine = self.build(
            [
                "holdout/" + n
                for n in (
                    "01",
                    "01",
                    "01",
                    "01",
                    "drag",
                    "direction",
                    "direction",
                    "02",
                    "win",
                    "win",
                )
            ]
        )
        engine.cfg = engine.cfg.model_copy(update={"masks": [[0, 0, 50, 50]]})
        row = engine.run()
        self.assertEqual((row["confirmed"], row["outcome"]), (1, "win"))
        self.assertFalse(decode_png(self.client.seen[0][3])[:50, :50].any())

    def test_cost_window(self):
        card = dict(name="a", cost=5, available=True)
        state = dict(
            frame_id=1,
            cards=[card],
            phase="battle",
            occupied=[],
            life=3,
            kills=4,
            calib_id="s",
            cost=6,
        )
        action = dict(type="deploy", frame_id=1, operator="a")
        new = dict(state, frame_id=2, cost=7)
        self.assertFalse(unchanged(state, new, action))
        self.assertTrue(unchanged(state, new, action, 1))
        self.assertFalse(unchanged(state, dict(new, cost=5), action, 3))
        self.assertFalse(unchanged(state, dict(new, life=2), action, 3))

    def test_input_unconfirmed_is_not_replayed(self):
        engine = self.build(
            [
                "holdout/" + n
                for n in (
                    "01",
                    "01",
                    "01",
                    "01",
                    "drag",
                    "direction",
                    "direction",
                    "01",
                    "01",
                    "01",
                )
            ]
        )
        with patch("ark.live.time.sleep"):
            row = engine.run()
        self.assertEqual(len(self.device.inputs), 3)
        self.assertEqual(row["actions"], 1)
        self.assertFalse(row["first_deploy_ok"])
        self.assertEqual(row["confirmed"], 0)
        self.assertEqual(row["outcome"], "interrupted")

    def test_legacy_adb(self):
        png = (self.base / "second.png").read_bytes()
        self.assertTrue(
            (decode_png(png.replace(b"\n", b"\r\n")) == read_image(self.base, "second.png")).all()
        )
