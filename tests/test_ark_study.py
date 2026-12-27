"""训练和审计边界，仅在临时目录构造虚拟记录，不操作客户端、模型服务或真实实验。"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from ark import study


class ArkStudyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "unit"
        self.plan = study.initialize(self.root, "train", "transfer", "reserved")

    def record(self, slot, **changes):
        t = study.ticket(self.root, slot)
        t.pop("p_text")
        t.pop("e_text")
        r = dict(
            **t,
            run_id=slot,
            mode="ark-live",
            started=True,
            manual=False,
            outcome="win",
            life=2,
            max_life=3,
            kills=4,
            total_enemies=5,
            invalid=0,
            confirmed=1,
            first_deploy_ok=True,
            calls=2,
            cost_micro_cny=10,
            duration_ms=12000,
            failures=[],
            actions=1,
            video="run.avi",
            events="events.jsonl",
            settlement="frames/end.png",
        )
        r.update(changes)
        f = self.root / "runs" / slot
        (f / "frames").mkdir(parents=True)
        (f / "ticket.json").write_text(json.dumps(study.ticket(self.root, slot)), encoding="utf8")
        (f / "settings.json").write_text(
            json.dumps(dict(model=t["model"], max_calls=20)), encoding="utf8"
        )
        for file in ["run.avi", "events.jsonl", "frames/end.png", "frames/tactical.png"]:
            (f / file).write_bytes(b"UNIT TEST ONLY")
        p = f / "result.json"
        p.write_text(json.dumps(r), encoding="utf8")
        return p

    def gen(self, group, generation, changes=None):
        changes = changes or {}
        for slot in self.plan["missing"]:
            if slot.startswith(f"{group}{generation}-"):
                self.record(slot, **changes.get(slot, {}))

    def test_design(self):
        self.assertEqual(self.plan["started"], 0)
        self.assertEqual(len(self.plan["missing"]), 28)
        self.assertFalse((self.root / "report.json").exists())
        self.assertFalse(list((self.root / "runs").iterdir()))
        self.assertEqual(study.ticket(self.root, "base-C")["e_text"], "")
        for slot in ("base-D", "transfer-D"):
            d = study.ticket(self.root, slot)
            self.assertEqual(d["e_id"], "E1")
            self.assertEqual(d["p_id"], "P1")
            self.assertIn("可用", d["e_text"])
        with self.assertRaises(FileExistsError):
            study.initialize(self.root, "train", "transfer", "reserved")
        with self.assertRaises(ValueError):
            study.initialize(self.root / "dup", "train", "transfer", "TRAIN")
        with self.assertRaises(ValueError):
            study.ticket(self.root, "../base-D")
        with self.assertRaises(FileNotFoundError):
            study.ticket(self.root, "F2-00")

    def test_independent_and_cooperative(self):
        self.gen("E", 1, {"E1-P0": {"outcome": "loss", "life": 0}})
        s = study.rank(self.root, "E", 1)["candidates"]
        self.assertEqual(s["P2"]["place"], 1)
        self.assertEqual(s["E1"]["runs"], ["E1-E0"])
        self.assertTrue(s["E1"]["tied"])
        self.gen("F", 1, {"F1-00": {"outcome": "loss", "life": 0}})
        c = study.rank(self.root, "F", 1)["candidates"]
        for k in ("P1", "E1"):
            self.assertEqual(c[k]["win_rate"], 0.5)
            self.assertEqual(len(c[k]["runs"]), 2)

    def test_conservative_missing_manual_and_interrupted(self):
        self.gen(
            "F",
            1,
            {
                "F1-00": {"manual": True},
                "F1-01": {"life": None},
                "F1-10": {"outcome": "interrupted", "settlement": None, "video": None},
                "F1-11": {"life": 3},
            },
        )
        r = study.rank(self.root, "F", 1)["candidates"]
        self.assertIsNone(r["P1"]["life_ratio"])
        self.assertNotIn("life_ratio", r["P2"]["metrics"])
        self.assertTrue(r["P1"]["tied"])
        s = study.report(self.root)["groups"][0]
        self.assertEqual((s["wins"], s["completed"], s["manual"], s["interrupted"]), (2, 2, 1, 1))
        self.assertEqual(s["win_rate"], 0.5)

    def test_failures_tiebreak(self):
        self.gen(
            "E",
            1,
            {
                "E1-P0": {"outcome": "loss", "kills": 2, "life": 0},
                "E1-P1": {"outcome": "loss", "kills": 3, "life": 0},
                "E1-E0": {"invalid": 1},
            },
        )
        s = study.rank(self.root, "E", 1)["candidates"]
        self.assertEqual(s["P2"]["kill_ratio"], 0.6)
        self.assertEqual(s["P2"]["place"], 1)
        self.assertEqual(s["E2"]["place"], 1)

    def test_advance_and_freeze(self):
        for g in ("E", "F"):
            self.gen(g, 1, {"E1-P0": {"outcome": "loss", "life": 0}})
            study.advance(self.root, g, reviewer="unit")
            self.gen(g, 2)
            frozen = study.freeze(self.root, g)
            if g == "E":
                self.assertEqual(frozen["winners"], ["P2", "E1"])
                self.assertEqual(study.ticket(self.root, "E2-E0")["p_id"], "P1")
                with self.assertRaises(FileNotFoundError):
                    study.ticket(self.root, "test-E1")
        for name in self.plan["missing"]:
            if not (self.root / "runs" / name).exists():
                self.record(name)
        self.assertEqual(study.report(self.root)["started"], 28)
        self.assertEqual(study.ticket(self.root, "test-F1")["e_id"], "E1")
        self.assertTrue((self.root / "report.md").is_file())
        with self.assertRaises(FileExistsError):
            study.freeze(self.root, "E")

    def test_disallow_changing_history(self):
        self.gen("F", 1)
        study.advance(self.root, "F", reviewer="unit")
        p = self.root / "runs/F1-00/result.json"
        r = json.loads(p.read_text(encoding="utf8"))
        r["duration_ms"] += 2
        p.write_text(json.dumps(r), encoding="utf8")
        with self.assertRaises(ValueError):
            study.ticket(self.root, "F2-11")

    def test_no_failure_or_other_stage_for_proposal(self):
        self.gen("F", 1, {"F1-00": {"life": 3}, "F1-01": {"failures": ["vision"]}})
        for slot in ("F1-00", "F1-01", "test-F1", "base-D"):
            with self.assertRaises(ValueError):
                study.propose(
                    self.root, "P", slot, "frames/tactical.png", "test", self.root / "draft"
                )
        with self.assertRaises(ValueError):
            study.propose(
                self.root, "P", "F1-11", "../F1-00/frames/tactical.png", "test", self.root / "draft"
            )

    def test_proposal_binds_only_one_priority_to_reviewed_axis(self):
        self.gen("F", 1)
        answer = dict(choice="reach", prediction="示例预期", reason="测试依据")
        path = self.root / "runs/F1-00/frames/tactical.png"
        Image.new("RGB", (8, 8), "blue").save(path)
        proposal = dict(
            event="proposal",
            frame_id=1,
            t_ms=3,
            input_image="frames/tactical.png",
            trace=dict(calls=2, image_sha256=hashlib.sha256(path.read_bytes()).hexdigest()),
            board=dict(frame_sha256=hashlib.sha256(path.read_bytes()).hexdigest()),
        )
        (path.parent.parent / "events.jsonl").write_text(json.dumps(proposal), encoding="utf8")
        usage = dict(
            model="deepseek-flash",
            prompt_tokens=200,
            completion_tokens=30,
            elapsed_ms=1,
            cost_micro_cny=640,
        )
        with patch("ark.brain.DeepSeek") as model:
            client = model.return_value
            client.preflight.return_value = None
            client.ask.return_value = (json.dumps(answer), usage)
            d = study.propose(
                self.root,
                "P",
                "F1-00",
                "frames/tactical.png",
                "测试证据",
                self.root / "proposal.json",
                True,
            )
            client.preflight.assert_called_once()
            client.ask.assert_called_once()
            args = client.ask.call_args.args
            self.assertEqual(args[0], "revision")
            self.assertEqual(args[3].read_bytes(), path.read_bytes())
            self.assertEqual(args[4], d["context"])
            self.assertEqual(d["usage"], usage)
        with self.assertRaises(ValueError):
            study.advance(self.root, "F", reviewer="unit", resource=d)
        d["answer"]["extra"] = "do not trust"
        with self.assertRaises(ValueError):
            study.advance(self.root, "F", reviewer="unit", spatial=d)
        del d["answer"]["extra"]
        study.advance(self.root, "F", reviewer="unit", spatial=d)
        r = study.ticket(self.root, "F2-10")
        self.assertIn("未受保护", r["p_text"])
        self.assertEqual(r["p_id"], "P3-F")
        self.assertEqual(r["e_id"], "E1")

    def test_invalid_or_unverified_records(self):
        p = self.record("base-C")
        orig = json.loads(p.read_text(encoding="utf8"))
        for wrong in (
            dict(mode="demo"),
            dict(run_id="wrong"),
            dict(p_hash="anything"),
            dict(manual="no"),
            dict(calls=-1),
            dict(settlement="nonexistent.png"),
            dict(confirmed=2),
            dict(kills=7),
            dict(started=False),
        ):
            p.write_text(json.dumps(orig | wrong), encoding="utf8")
            with self.assertRaises(ValueError):
                study.report(self.root)

    def test_start_denominator(self):
        self.record(
            "base-B",
            started=False,
            outcome="interrupted",
            first_deploy_ok=False,
            settlement=None,
            video=None,
            confirmed=0,
            actions=0,
            calls=0,
        )
        self.record("base-A", outcome="interrupted", settlement=None, video=None)
        s = study.report(self.root)
        self.assertEqual(s["started"], 1)
        self.assertIn("base-B", s["missing"])
        self.assertNotIn("base-A", s["missing"])
        self.assertIsNone(s["groups"][1]["win_rate"])

    def test_media_checks_original_png_timestamps_and_hold_slots(self):
        import cv2
        import numpy as np

        folder = self.record("base-A", actions=0, confirmed=0, first_deploy_ok=False).parent
        (folder / "device.json").write_text(
            json.dumps(dict(size=[96, 64], fps=10)), encoding="utf8"
        )
        frame = folder / "frames/end.png"
        Image.new("RGB", (96, 64), "blue").save(frame)
        digest = hashlib.sha256(frame.read_bytes()).hexdigest()
        events = [
            dict(event="frame", frame_id=1, image="frames/end.png", sha256=digest, t_ms=40),
            dict(event="state", frame_id=1, t_ms=40),
        ]
        video = [
            dict(
                t_ms=t + 2,
                capture_start_ms=t - 1,
                capture_end_ms=t,
                sample=i,
                inserted=put,
                video_frame=idx,
                video_ms=idx * 100,
            )
            for i, (t, idx, put) in enumerate([(10, 0, True), (20, 0, False), (210, 2, True)], 1)
        ]
        pointer = [
            dict(phase=p, gesture=1, t_ms=10 + i, accepted=True)
            for i, p in enumerate(["down", "move", "verify", "up"])
        ]

        def trace(name, rows):
            (folder / (name + ".jsonl")).write_text(
                "".join(json.dumps(r) + "\n" for r in rows), encoding="utf8"
            )

        trace("events", events)
        trace("video", video)
        trace("pointer", pointer)
        writer = cv2.VideoWriter(
            str(folder / "run.avi"), cv2.VideoWriter_fourcc(*"MJPG"), 10, (96, 64)
        )
        self.assertTrue(writer.isOpened())
        for i in range(3):
            writer.write(np.full((64, 96, 3), i * 80, np.uint8))
        writer.release()
        report = study.verify_media(self.root, "base-A")
        self.assertEqual(
            (report["frames"], report["held_video_frames"], report["drags"]), (3, 1, 1)
        )
        trace("pointer", [pointer[0], pointer[1], pointer[3]])
        with self.assertRaises(ValueError):
            study.verify_media(self.root, "base-A")
        trace("pointer", pointer)
        trace("video", video[:-1])
        with self.assertRaises(ValueError):
            study.verify_media(self.root, "base-A")
        trace("video", video)
        trace("events", [events[0], events[1] | {"t_ms": 39}])
        with self.assertRaises(ValueError):
            study.verify_media(self.root, "base-A")
        trace("events", events)
        Image.new("RGB", (96, 64), "red").save(frame)
        with self.assertRaises(ValueError):
            study.verify_media(self.root, "base-A")

    def test_replan_after_feedback_requires_real_second_call(self):
        folder = self.root / "runs" / "base-D"
        folder.mkdir()
        events = []
        for start in (1, 4):
            path = folder / f"input-{start}.png"
            Image.new("RGB", (8, 8), (start, 0, 0)).save(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            action = dict(operator="测试", tile=[start, 0], direction="right")
            events.extend(
                [
                    dict(event="frame", frame_id=start),
                    dict(
                        event="proposal",
                        frame_id=start,
                        trace=dict(frame_id=start, calls=2, image_sha256=digest),
                        input_image=path.name,
                        board=dict(frame_sha256=digest),
                        action=action,
                    ),
                    dict(event="frame", frame_id=start + 1),
                    dict(event="authorized", proposal=start, fresh_frame=start + 1),
                    dict(event="action", payload=dict(action, action_id=start, frame_id=start + 1)),
                    dict(event="frame", frame_id=start + 2),
                    dict(
                        event="receipt",
                        action_id=start,
                        after_frame=start + 2,
                        result=dict(status="confirmed"),
                        t_ms=500 * start,
                    ),
                ]
            )
        audit = study._audit_actions(folder, events, dict(confirmed=2))
        self.assertTrue(audit["new_image_replanned"])
        events[8]["trace"]["calls"] = 0
        self.assertFalse(
            study._audit_actions(folder, events, dict(confirmed=2))["new_image_replanned"]
        )
        with self.assertRaises(ValueError):
            study._audit_actions(folder, events + [events[-1]], dict(confirmed=2))

    def test_unknown_folder(self):
        (self.root / "runs/new").mkdir()
        (self.root / "runs/new/result.json").write_text("{}", encoding="utf8")
        with self.assertRaises(ValueError):
            study.report(self.root)

    def test_reject_different_decision_budget(self):
        self.record("base-A")
        with self.assertRaises(ValueError):
            study.check_settings(self.root, "base-B", dict(model="deepseek-flash", max_calls=30))
        self.record("base-B")
        s = self.root / "runs" / "base-B" / "settings.json"
        s.write_text(json.dumps(dict(model="deepseek-flash", max_calls=30)), encoding="utf8")
        with self.assertRaises(ValueError):
            study.report(self.root)
