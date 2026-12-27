"""固定脚本的临时内存/目录测试。禁止访问真实设备、云端及实测目录。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ark import fixed_practice as fixed
from tests.test_ark_adb_study import png


class FixedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        bind = patch.multiple(fixed, ROOT=base / "study", PRIVATE=base / "private")
        bind.start()
        self.addCleanup(bind.stop)
        self.study = fixed.initialize()
        self.slot = "fixed-22-1"
        self.spec = fixed.ticket(self.slot)
        self.hud = dict(life=10, slots=8, cost=20)
        self.card = dict(name="讯使", cost=10, center=[190, 660], available=True)
        self.state = dict(cards=[self.card], occupied=[], cost=20)
        self.board = dict(
            legal={"讯使": [[7, 2]]}, directions=[dict(tile=[7, 2], direction="left")]
        )

    def test_six_slots_wait_without_substitution(self):
        self.assertEqual(len(self.study["slots"]), 6)
        with self.assertRaises(ValueError):
            fixed.initialize()
        snap = (self.hud, self.state, self.board)
        self.assertEqual(fixed.choose(self.spec, 0, snap, 3)["operator"], "讯使")
        self.assertIsNone(fixed.choose(self.spec, 1, snap, 4))
        self.card["cost"] = 21
        self.assertIsNone(fixed.choose(self.spec, 0, snap, 3))
        self.card.update(cost=10, available=False)
        self.assertIsNone(fixed.choose(self.spec, 0, snap, 3))
        self.card.update(available=True)
        self.board["directions"][0]["direction"] = "right"
        self.assertIsNone(fixed.choose(self.spec, 0, snap, 3))

    def test_eight_confirmations_both_stages(self):
        operators = ["讯使", "能天使", "夜莺", "塞雷娅", "艾雅法拉", "煌", "棘刺", "炎熔"]
        expected = {
            "2-2": [
                "72left",
                "63right",
                "52right",
                "74down",
                "64right",
                "73left",
                "62up",
                "42down",
            ],
            "2-4": ["13up", "24left", "23left", "15up", "25left", "22right", "45right", "53right"],
        }
        for spec in self.study["slots"].values():
            self.assertEqual(len(spec["eligible"]), 12)
            self.assertEqual(spec["max_placements"], 8)
            self.assertEqual([step["operator"] for step in spec["plan"]], operators)
            self.assertEqual(
                [f"{p['tile'][0]}{p['tile'][1]}{p['direction']}" for p in spec["plan"]],
                expected[spec["stage"]],
            )
            ledger = fixed._Ledger(spec)
            occupied = []
            for i, p in enumerate(spec["plan"]):
                card = dict(self.card, name=p["operator"])
                state = dict(self.state, cards=[card], occupied=occupied)
                board = dict(
                    legal={p["operator"]: [p["tile"]]},
                    directions=[dict(tile=p["tile"], direction=p["direction"])],
                )
                snap = (dict(self.hud, slots=8 - i), state, board)
                action = fixed.choose(spec, i, snap, i + 1)
                ledger.confirm(action)
                occupied.append(p["tile"])
            self.assertEqual((ledger.count, ledger.calls), (8, 0))
            self.assertIsNone(fixed.choose(spec, 8, snap, 9))
            with self.assertRaises(ValueError):
                ledger.confirm(action)

    def test_mismatched_round2_limits_are_rejected(self):
        config = dict(max_placements=4, eligible=self.spec["eligible"])
        with patch.object(fixed.round2, "settings", return_value=config):
            with self.assertRaisesRegex(ValueError, "上限"):
                fixed._config("2-2")
            config.update(max_placements=8)
            cfg = fixed._config("2-2")
        self.assertEqual(cfg["max_placements"], 8)
        self.assertEqual(cfg["max_calls"], 0)
        self.assertFalse(cfg["opening_filter"])

    def test_isolated_trial_no_model_and_audit(self):
        cfg = dict(
            model=None,
            max_calls=0,
            max_placements=8,
            eligible=self.spec["eligible"],
            opening=fixed.PROTOCOL,
            opening_filter=False,
            simultaneous_casualty=True,
        )
        with (
            patch.object(fixed.pilot, "adb_path", return_value=None),
            patch.object(fixed.pilot, "local_serials", return_value=[fixed.pilot.SERIAL]),
            patch.object(fixed.pilot, "foreground", return_value="com.u8.sdk.U8UnityContext"),
            patch.object(fixed.pilot, "client_for", side_effect=AssertionError("禁止云端")),
            patch.object(fixed.formal, "Brain", side_effect=AssertionError("禁止模型")),
            patch.object(fixed, "sha", return_value=fixed.round2.REF),
        ):
            trial = fixed.Fixed(self.slot, cfg)

        def shot(kind):
            trial.number += 1
            path = trial.root / f"{trial.number:03}-{kind}.png"
            path.write_bytes(png(kind))
            trial.log("frame", image=path.name, sha256=fixed.sha(path))
            return path

        def swipe(frame, reason, params, kind="swipe"):
            trial.log("dispatch", frame=frame.name, kind=kind, reason=reason, params=params)
            trial.log("returned", kind=kind, reason=reason)

        trial.log("recording", video="unit-test")
        swipe(shot("formation"), "one_practice", [1102, 513], "tap")
        shot("battle")
        trial.log("battle", hud=self.hud)
        confirmed = []
        for i, target in enumerate(self.spec["plan"]):
            image = shot("view")
            name = target["operator"]
            direction = target["direction"]
            tile = target["tile"]
            hud = dict(self.hud, slots=8 - i)
            board = dict(
                frame_sha256=fixed.sha(image),
                legal={name: [tile]},
                directions=[dict(tile=tile, direction=direction)],
            )
            state = dict(
                self.state,
                cards=[dict(self.card, name=name)],
                occupied=[a["tile"] for a in confirmed],
            )
            action = fixed.choose(self.spec, i, (hud, state, board), trial.number)
            trial.log(
                "fixed_step",
                step=i,
                image=image.name,
                frame_id=trial.number,
                action=action,
                hud=hud,
                state=state,
                board=board,
            )
            before = shot("pre-drop")
            trial.log("authorized", action=action, image=before.name, hud=hud)
            x, y = fixed.round2.maps.center("2-2", *tile, side=True, high=name in fixed.round2.HIGH)
            swipe(before, "place-" + name, [190, 660, x, y, 1600])
            selected = shot("selector")
            trial.log("geometry", aligned=True, requested=[x, y], limit_px=32, offset_px=0)
            dx, dy = fixed.pilot.FACING[direction]
            swipe(selected, "direction-" + direction, [x, y, x + dx, y + dy, 780])
            extra = {}
            after = dict(hud, slots=7 - i)
            if i == 7:
                after = dict(hud)
                extra = dict(
                    exchange=dict(
                        departed=confirmed[0],
                        before_visible=True,
                        after_visible=False,
                        cooldown_added=True,
                    )
                )
                trial.log(
                    "receipt",
                    image=shot("feedback").name,
                    action=action,
                    before=hud,
                    after=after,
                    absent=True,
                    located=True,
                    ok=False,
                    **extra,
                )
            trial.log(
                "receipt",
                image=shot("feedback").name,
                action=action,
                before=hud,
                after=after,
                absent=True,
                located=True,
                ok=True,
                **extra,
            )
            confirmed.append(action)
        shot("settlement")
        shot("settlement")
        trial.log("settlement", count=2)
        trial.log("end", video="unit-test", dispatched=confirmed, api_calls=0, api_micro=0)
        fixed.formal.write(trial.root / "recording.json", dict(source_sha256="d" * 64))
        row = fixed.finalize(self.slot)
        self.assertEqual(
            (row["outcome"], row["stars"], row["calls"], row["confirmed"]), ("win", 3, 0, 8)
        )
        self.assertEqual(len(row["exchanges"]), 1)
        self.assertEqual(row["exchanges"][0]["departed"]["operator"], "讯使")
        self.assertEqual(fixed.report()["groups"][0]["wins"], 1)
        with self.assertRaises(FileExistsError):
            fixed.finalize(self.slot)
        path = trial.root / "events.jsonl"
        original = path.read_bytes()
        events = fixed._timeline(path)
        first = next(e for e in events if "exchange" in e)
        first["exchange"]["cooldown_added"] = False
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "落地证据不全"):
            fixed.report()
        path.write_bytes(original)
        image.write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError, "SHA"):
            fixed.report()
