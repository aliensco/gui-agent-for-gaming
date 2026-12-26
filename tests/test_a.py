import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from agents.deepseek_client import complete, request_body
from contracts import check
from main import run_demo


class Workflow(unittest.TestCase):
    def test_groups(self):
        with TemporaryDirectory() as tmp:
            for group in ("G0", "G1", "G2", "G3"):
                result = run_demo(group, group, Path(tmp))
                self.assertEqual((result["outcome"], result["mode"]), ("win", "demo"))
                folder = Path(tmp) / group
                rows = [
                    check(json.loads(line))
                    for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
                ]
                self.assertEqual(len(rows[0]["paths"]), 2 if group in ("G2", "G3") else 0)
                self.assertEqual(rows[-1], result)
                self.assertEqual(
                    [r["after_frame"] for r in rows if r["event"] == "receipt"], [1, 2]
                )
                self.assertTrue(all(a["t_ms"] <= b["t_ms"] for a, b in zip(rows, rows[1:])))
                with self.assertRaises(FileExistsError):
                    run_demo(group, group, Path(tmp))
            body = request_body("test", "role", "skill", folder / "frame-0000.png", "task")
            self.assertTrue(
                body["messages"][1]["content"][1]["image_url"]["url"].startswith(
                    "data:image/png;base64,"
                )
            )
            self.assertEqual(
                complete(body, lambda b: {"choices": [{"message": {"content": "ok"}}]}), "ok"
            )

    def test_invalid(self):
        base = dict(event="action", action_id="1", run_id="r", t_ms=1, frame_id=0, type="deploy")
        for fields in [
            {},
            dict(tile=[1, -1], direction="left", operator="x"),
            dict(tile=[0, 1], direction="bad", operator="x"),
        ]:
            with self.assertRaises(ValidationError):
                check({**base, **fields})

    def test_fixture(self):
        for line in (
            (Path(__file__).resolve().parents[1] / "examples" / "events.jsonl")
            .read_text(encoding="utf8")
            .splitlines()
        ):
            check(json.loads(line))
