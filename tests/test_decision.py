import json
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agents.budget import HOLD, Budget, BudgetExceeded
from agents.coordinator import Coordinator
from agents.deepseek_client import DeepSeek, read_key
from agents.roles import Simulated
from main import run_demo


class DecisionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def simulate(self, mutate, group="G2"):
        calls = []

        class Stub(Simulated):
            def ask(self, role, system, skill, path, context):
                calls.append((role, skill))
                raw, meta = super().ask(role, system, skill, path, context)
                return json.dumps(mutate(role, json.loads(raw), context)), meta

        result = run_demo(group, "case", self.root, client=Stub())
        content = (self.root / "case" / "decisions.jsonl").read_text(encoding="utf-8")
        return result, [json.loads(x) for x in content.splitlines()], calls

    def test_priority_over_spatial(self):
        def reverse(role, d, ctx):
            if role == "resource":
                d["priority"].reverse()
            return d

        result, events, calls = self.simulate(reverse)
        self.assertEqual(events[0]["action"]["operator"], "克洛丝")
        self.assertEqual(events[1]["action"]["operator"], "芬")
        self.assertEqual(result["outcome"], "win")
        self.assertTrue(all(skill for _, skill in calls))

    def test_expensive_first_then_fallback(self):
        def limit(role, d, ctx):
            if role == "resource" and d["frame_id"] == 0:
                d.update(priority=["克洛丝", "芬"], reserve=14)
            return d

        _, events, _ = self.simulate(limit)
        self.assertEqual(events[0]["action"]["operator"], "芬")
        self.assertEqual(events[0]["rejected"], ["cost_or_reserve"])

    def test_illegal_and_occupied(self):
        def invalid(role, d, ctx):
            if role == "spatial" and d["frame_id"] == 1:
                for tile in ([10, 10], [2, 2]):
                    d["candidates"].insert(0, dict(operator="克洛丝", direction="right", tile=tile))
            return d

        _, events, _ = self.simulate(invalid)
        self.assertEqual(events[1]["rejected"], ["occupied", "illegal_tile"])
        self.assertEqual(events[1]["action"]["tile"], [4, 3])

    def test_reselect_once(self):
        def conflict(role, d, ctx):
            if role == "spatial" and d["frame_id"] == 0 and "constraint" not in ctx:
                d["candidates"] = []
            return d

        _, events, calls = self.simulate(conflict)
        self.assertIn("reselect", events[0])
        self.assertEqual(len(calls), 5)

    def test_stale_response_stops(self):
        def stale(role, d, ctx):
            d["frame_id"] += 1
            return d

        result, events, calls = self.simulate(stale, "G1")
        self.assertEqual(result["outcome"], "interrupted")
        self.assertEqual([e["action"]["type"] for e in events], ["wait", "stop"])
        self.assertEqual(len(calls), 2)
        self.assertFalse(any(skill for _, skill in calls))

    def test_bad_direction(self):
        def invalid(role, d, ctx):
            if role == "spatial":
                d["candidates"][0]["direction"] = "north"
            return d

        _, events, _ = self.simulate(invalid)
        self.assertEqual(events[0]["reason"], "ValidationError")

    def test_opening_once(self):
        _, _, calls = self.simulate(lambda r, d, c: d, "G0")
        self.assertEqual(calls, [("opening", "")])

    def test_timeout(self):
        class Slow:
            def ask(self, *args):
                time.sleep(0.1)

        (self.root / "a.png").touch()
        p = Coordinator(
            self.root, Slow(), {"calib_id": "test", "legal": {}, "description": ""}, 0.02
        )
        frame = {"frame_id": 0, "view": "battle", "run_id": "x", "image": "a.png"}
        state = {"frame_id": 0, "run_id": "x", "calib_id": "test", "phase": "battle", "cost": 12}
        self.assertEqual(
            p.decide(frame, state, {"group": "G1", "run_id": "x"}, []), {"type": "wait"}
        )
        self.assertTrue(p.blocked)

    def test_budget_parallel(self):
        budget = Budget(self.root / "db", HOLD)

        def take(i):
            try:
                return budget.reserve()
            except BudgetExceeded:
                return None

        with ThreadPoolExecutor(2) as pool:
            valid = [x for x in pool.map(take, range(2)) if x]
        self.assertEqual(len(valid), 1)
        self.assertEqual(budget.totals(), (HOLD, 1))
        budget.settle(valid[0], dict(prompt_tokens=100, completion_tokens=20))
        self.assertEqual(Budget(self.root / "db").totals(), (360, 0))
        with self.assertRaises(ValueError):
            Budget(self.root / "db", 100_000_001)

    def test_fake_http(self):
        budget = Budget(self.root / "db")

        def send(path, key, body=None, timeout=None):
            if path == "/models":
                return {"data": [{"id": "deepseek-flash"}]}
            self.assertEqual(path, "/chat/completions")
            msg = body["messages"][1]["content"]
            self.assertTrue(msg[1]["image_url"]["url"].startswith("data:image/png;base64,"))
            state = json.loads(msg[0]["text"])
            meta = dict(frame_id=state["frame_id"], reason="mock")
            name = state["state"]["cards"][0]["name"]
            if "priority" in body["messages"][0]["content"]:
                meta.update(priority=[name], wait=False, reserve=0)
            else:
                meta["candidates"] = [
                    dict(operator=name, tile=state["legal"][name][0], direction="left")
                ]
            return {
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(meta)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }

        client = DeepSeek("deepseek-flash", 3, key="test-secret", budget=budget, send=send)
        client.preflight()
        result = run_demo("G2", "http", self.root, client=client)
        self.assertEqual(result["outcome"], "win")
        self.assertEqual(budget.totals(), (1440, 0))
        for path in (self.root / "http").glob("*.json*"):
            self.assertNotIn("test-secret", path.read_text(encoding="utf8"))

    def test_missing_usage_keeps_reservation(self):
        budget = Budget(self.root / "db")
        client = DeepSeek("deepseek-flash", 3, key="test", budget=budget, send=lambda *a, **kw: {})
        result = run_demo("G2", "missing", self.root, client=client)
        self.assertEqual(result["outcome"], "interrupted")
        self.assertEqual(budget.totals(), (2 * HOLD, 2))

    def test_key_precedence(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            dsh = self.root / ".dsh"
            dsh.mkdir()
            (dsh / ".credentials.yaml").write_text("refs:\n  DEEPSEEK_API_KEY: harness")
            self.assertEqual(read_key(self.root, self.root), "harness")
            (self.root / ".env").write_text("DEEPSEEK_API_KEY=local")
            self.assertEqual(read_key(self.root, self.root), "local")
            os.environ["DEEPSEEK_API_KEY"] = "env"
            self.assertEqual(read_key(self.root, self.root), "env")
