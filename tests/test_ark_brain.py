"""DeepSeek 的离线传输替身。仅测试协议和执行约束，不接入任何用户设备。"""

import base64
import json
import time
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from PIL import Image

from agents.budget import HOLD, Budget
from agents.deepseek_client import APIError, DeepSeek
from ark.brain import MODEL, Brain, BrainError, probe, request_revision

FIRST = dict(operator="芬", tile=[2, 2], direction="left")
SECOND = dict(operator="克洛丝", tile=[3, 1], direction="down")
USAGE = dict(
    model=MODEL, prompt_tokens=200, completion_tokens=30, cost_micro_cny=640, elapsed_ms=43
)


class Stub:
    def __init__(self, transform=None):
        self.log = []
        self.transform = transform
        self.checked = 0

    def preflight(self):
        self.checked += 1

    def ask(self, role, system, skill, path, context):
        self.log.append((role, skill, path.read_bytes(), context))
        result = {"frame_id": context.get("frame_id"), "reason": "画面下方有可用头像"}
        if role == "resource":
            result.update(priority=["克洛丝", "芬"], reserve=0, wait=False)
        else:
            result.update(candidates=[FIRST] if role == "single" else [FIRST, SECOND])
        if self.transform:
            result = self.transform(role, result)
        return (result if isinstance(result, str) else json.dumps(result)), USAGE


class ArkBrainTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.png = self.root / "sample.png"
        Image.new("RGB", (320, 180), "black").save(self.png)
        self.state = dict(
            phase="battle",
            calib_id="cam-0",
            life=3,
            kills=0,
            cost=14,
            occupied=[],
            cards=[
                dict(name="芬", cost=9, available=True, center=[90, 160]),
                dict(name="克洛丝", cost=13, available=True, center=[160, 160]),
            ],
        )
        self.grid = dict(
            description="实测用图位置占位",
            legal={"芬": [[2, 2]], "克洛丝": [[3, 1]]},
            ranges={"芬": [[0, 0], [1, 0]], "克洛丝": [[1, -1], [2, 1]]},
        )

    def run_frame(self, brain, fid=1):
        return brain.decide(self.png, fid, self.state, self.grid)

    def test_A_preserves_plan_when_cost_low_or_before_input_rejected(self):
        client = Stub()
        brain = Brain("A", client=client, max_calls=1)
        self.state["cost"] = 7
        action, trace = self.run_frame(brain)
        self.assertEqual(action["type"], "wait")
        self.assertIn("cost_or_reserve", trace["rejected"])
        self.state["cost"] = 10
        act, _ = self.run_frame(brain, 2)
        brain.discard(act)
        act, tr = self.run_frame(brain, 3)
        self.assertEqual(act, dict(FIRST, type="deploy", frame_id=3))
        self.assertEqual(tr["calls"], 0)
        with self.assertRaisesRegex(BrainError, "awaiting_receipt"):
            self.run_frame(brain, 4)
        with self.assertRaisesRegex(BrainError, "unmatched_receipt"):
            brain.confirm(dict(act, frame_id=2))
        brain.confirm(act)
        with self.assertRaises(BrainError):
            brain.confirm(act)
        self.state.update(cost=14, occupied=[[2, 2]])
        act, _ = self.run_frame(brain, 5)
        self.assertEqual(act, dict(SECOND, type="deploy", frame_id=5))
        brain.confirm(act)
        self.assertEqual(self.run_frame(brain, 6)[1]["reason"], "plan_end")
        self.assertEqual(brain.calls, 1)
        self.assertEqual(len(client.log), 1)

    def test_A_rejects_duplicate_plan(self):
        client = Stub(lambda r, d: dict(d, candidates=[FIRST, FIRST]))
        with self.assertRaisesRegex(BrainError, "invalid_reply"):
            self.run_frame(Brain("A", client=client))

    def test_B_uses_new_png_and_confirmed_history(self):
        client = Stub()
        brain = Brain("B", client=client)
        act, _ = self.run_frame(brain)
        brain.confirm(act)
        self.state["occupied"] = [[2, 2]]
        Image.new("RGB", (320, 180), "orange").save(self.png)
        action, trace = self.run_frame(brain, 2)
        self.assertEqual(action["type"], "wait")
        self.assertIn("occupied", trace["rejected"])
        self.assertEqual([r[0] for r in client.log], ["single", "single"])
        self.assertNotEqual(client.log[0][2], client.log[1][2])
        self.assertEqual(client.log[1][3]["recent_confirmed"][0]["frame_id"], 1)
        self.assertEqual(client.checked, 1)
        self.assertEqual(brain.cost_micro_cny, 1280)

    def test_CD_parallel_same_context_and_frame(self):
        barrier = Barrier(2, timeout=2)

        def merge(role, answer):
            barrier.wait()
            return dict(answer, reserve=2) if role == "resource" else answer

        for group in "CDEF":
            with self.subTest(group=group):
                client = Stub(merge)
                skills = ("", "") if group == "C" else ("覆盖道路", "留费优先")
                brain = Brain(group, *skills, client=client)
                act, trace = self.run_frame(brain)
                self.assertEqual(act["operator"], "芬")
                self.assertEqual(trace["cost_micro_cny"], 1280)
                self.assertEqual(trace["rejected"], ["cost_or_reserve"])
                self.assertEqual(client.log[0][2:], client.log[1][2:])
                self.assertEqual(
                    {name: s for name, s, *_ in client.log},
                    dict(zip(("spatial", "resource"), skills)),
                )
                self.assertEqual(brain.calls, 2)
                self.assertNotIn("base64", json.dumps(trace))

    def test_skills_must_match_group(self):
        for args in [
            ("G1",),
            ("B", "规则", "规则"),
            ("C", "x", ""),
            ("D",),
            ("E", "P", ""),
            ("F", "", "E"),
        ]:
            with self.assertRaises(ValueError):
                Brain(*args, client=Stub())

    def test_wrong_frame_no_command_and_preserves_usage(self):
        brain = Brain("C", client=Stub(lambda r, d: dict(d, frame_id=7) if r == "resource" else d))
        with self.assertRaisesRegex(BrainError, "stale_reply") as fail:
            self.run_frame(brain)
        self.assertEqual(fail.exception.trace["cost_micro_cny"], 1280)
        self.assertNotIn("action", fail.exception.trace)

    def test_unknown_card_cost_and_illegal_map(self):
        self.state["cards"][0]["cost"] = None
        self.grid["legal"]["克洛丝"] = []
        stub = Stub()
        act, _ = self.run_frame(Brain("B", client=stub))
        self.assertEqual(act["type"], "wait")
        self.assertEqual(stub.log, [])

    def test_direction_constraints_cover_all_groups(self):
        self.grid["directions"] = []
        client = Stub()
        with self.assertRaisesRegex(BrainError, "invalid_observation"):
            self.run_frame(Brain("B", client=client))
        self.assertEqual(client.log, [])
        self.grid["directions"] = [dict(tile=FIRST["tile"], direction="right")]
        with self.assertRaisesRegex(BrainError, "invalid_reply"):
            self.run_frame(Brain("A", client=client))
        action, trace = self.run_frame(Brain("B", client=client))
        self.assertEqual(action["type"], "wait")
        self.assertIn("unverified_direction", trace["rejected"])
        self.grid["directions"] = [dict(tile=FIRST["tile"], direction="left")]
        act, trace = self.run_frame(Brain("D", "P", "E", client=client))
        self.assertEqual(act["operator"], "芬")
        self.assertIn("unverified_direction", trace["rejected"])

    def test_forbid_non_battle_and_mismatch(self):
        for diff in [
            dict(phase="win"),
            dict(cost=True),
            dict(cost=None),
            dict(calib_id=None),
            dict(frame_id=0),
            dict(cards=self.state["cards"] * 2),
        ]:
            stub = Stub()
            with self.assertRaises(BrainError):
                Brain("B", client=stub).decide(self.png, 1, dict(self.state, **diff), self.grid)
            self.assertFalse(stub.log)

    def test_stale_input_and_calibration_change(self):
        stub = Stub()
        brain = Brain("B", client=stub)
        act, _ = self.run_frame(brain)
        brain.confirm(act)
        with self.assertRaisesRegex(BrainError, "stale_frame"):
            self.run_frame(brain)
        self.state["calib_id"] = "camera-changed"
        with self.assertRaisesRegex(BrainError, "invalid_observation"):
            self.run_frame(brain, 2)
        self.assertEqual(len(stub.log), 1)

    def test_invalid_json_schema_and_untrusted_commands(self):
        for response in [
            " ",
            '{"frame_id":1,"frame_id":1}',
            '{"frame_id":1,"candidates":[],"reason":"wait","click":[0,0]}',
            dict(frame_id=1, reason="不合规", candidates=[FIRST, SECOND]),
            dict(frame_id=1, reason="不合规", candidates=[dict(FIRST, tile=[False, 2])]),
        ]:
            with self.subTest(response=response):
                brain = Brain("B", client=Stub(lambda r, d: response))
                with self.assertRaises(BrainError):
                    self.run_frame(brain)
                self.assertEqual(brain.cost_micro_cny, 640)

    def test_timeout_no_late_action(self):
        def slow(role, d):
            time.sleep(0.2)
            return d

        brain = Brain("B", client=Stub(slow), timeout=0.08)
        with self.assertRaisesRegex(BrainError, "timeout") as fail:
            self.run_frame(brain)
        self.assertEqual(fail.exception.trace["unresolved_usage"], ["single"])
        self.assertTrue(brain.blocked)
        with self.assertRaisesRegex(BrainError, "session_disabled"):
            self.run_frame(brain, 2)

    def test_budget_requires_both_roles(self):
        stub = Stub()
        with self.assertRaisesRegex(BrainError, "call_limit"):
            self.run_frame(Brain("C", client=stub, max_calls=1))
        stub.budget = Budget(self.root / "ledger.sqlite", limit=HOLD)
        with self.assertRaisesRegex(BrainError, "budget_limit"):
            self.run_frame(Brain("C", client=stub))
        self.assertEqual(stub.log, [])
        self.assertEqual(stub.budget.totals(), (0, 0))

    def test_truncated_output_settled_but_transport_failure_held(self):
        def send(route, key, body=None, timeout=15):
            if route == "/models":
                return {"data": [{"id": MODEL}]}
            if self.failed:
                raise APIError("DeepSeek HTTP 503 private")
            return dict(
                usage=dict(prompt_tokens=200, completion_tokens=30),
                choices=[dict(finish_reason="length", message=dict(content="{}"))],
            )

        ledger = Budget(self.root / "test.db")
        client = DeepSeek(MODEL, 1, key="test", budget=ledger, send=send)
        self.failed = False
        with self.assertRaises(BrainError) as partial:
            self.run_frame(Brain("B", client=client))
        self.assertEqual(partial.exception.trace["cost_micro_cny"], 640)
        self.assertEqual(partial.exception.trace["unresolved_usage"], [])
        self.assertEqual(ledger.totals(), (640, 0))
        self.failed = True
        with self.assertRaisesRegex(BrainError, "http_503") as outage:
            self.run_frame(Brain("B", client=client))
        self.assertEqual(outage.exception.trace["unresolved_usage"], ["single"])
        self.assertEqual(ledger.totals(), (640 + HOLD, 1))

    def test_no_raw_errors(self):
        stub = Stub()
        with patch.object(
            stub, "preflight", side_effect=APIError("DeepSeek HTTP 401 private-text")
        ):
            with self.assertRaisesRegex(BrainError, "http_401") as fail:
                probe(client=stub)
        self.assertNotIn("private-text", json.dumps(fail.exception.trace))

    def test_image_probe_real_client_and_isolated_ledger_fake_transport(self):
        sent = []

        def send(route, key, body=None, timeout=15):
            sent.append(route)
            if route == "/models":
                return {"data": [{"id": MODEL}]}
            self.assertEqual(body["model"], MODEL)
            text, pic = body["messages"][1]["content"]
            self.assertEqual(json.loads(text["text"]), {"count": 6})
            prefix, image = pic["image_url"]["url"].split(",")
            self.assertEqual(prefix, "data:image/png;base64")
            with Image.open(BytesIO(base64.b64decode(image))) as img:
                self.assertEqual(img.size, (576, 96))
                self.assertEqual(img.getpixel((40, 40)), (239, 21, 21))
            return dict(
                usage=dict(prompt_tokens=200, completion_tokens=30),
                choices=[
                    dict(
                        finish_reason="stop",
                        message=dict(content=json.dumps(dict(order=["red"] * 6))),
                    )
                ],
            )

        ledger = Budget(self.root / "test.db")
        client = DeepSeek(MODEL, 1, key="test", budget=ledger, send=send)
        with patch("ark.brain.secrets.choice", return_value="red"):
            trace = probe(client=client)
        self.assertTrue(trace["ok"])
        self.assertEqual(trace["calls"], 1)
        self.assertEqual(ledger.totals(), (640, 0))
        self.assertEqual(sent, ["/models", "/chat/completions"])
        self.assertNotIn("image_url", json.dumps(trace))

    def test_revision_and_bad_png(self):
        stub = Stub(lambda r, d: dict(rule="x"))
        obj, usage = request_revision(stub, self.png, {"training": "failure"})
        self.assertEqual(obj, dict(rule="x"))
        self.assertEqual(usage, USAGE)
        self.assertEqual(stub.log[0][0], "revision")
        self.png.write_bytes(b"wrong")
        with self.assertRaisesRegex(BrainError, "invalid_png"):
            self.run_frame(Brain("B", client=stub))
        self.assertEqual(len(stub.log), 1)

    def test_digest_mismatch_and_pixel_mapping(self):
        client = Stub()
        decision = Brain("B", client=client)
        self.grid.update(frame_sha256="wrong", centers=[dict(tile=[2, 2], pixel=[121, 77])])
        with self.assertRaisesRegex(BrainError, "frame_digest_mismatch"):
            self.run_frame(decision)
        with self.assertRaisesRegex(BrainError, "frame_digest_mismatch"):
            request_revision(client, self.png, {"frame_sha256": "wrong"})
        self.assertEqual(client.log, [])
        self.grid.pop("frame_sha256")
        self.run_frame(decision, 2)
        self.assertEqual(client.log[0][3]["centers"], self.grid["centers"])


if __name__ == "__main__":
    unittest.main()
