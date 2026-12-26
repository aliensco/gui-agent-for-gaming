import unittest

from evaluation.metrics import summarize


class Metrics(unittest.TestCase):
    def test_report(self):
        row = dict(
            t_ms=1,
            event="result",
            run_id="one",
            mode="demo",
            group="G1",
            p_id=None,
            e_id=None,
            stage="sample",
            outcome="win",
            manual=False,
            log="events.jsonl",
            life=1,
            kills=3,
        )
        rows = [
            row,
            {**row, "run_id": "two", "manual": True},
            {**row, "run_id": "three", "outcome": "interrupted"},
        ]
        self.assertEqual(summarize(rows, mode="demo")["win_rate"], 1 / 3)
        with self.assertRaises(ValueError):
            summarize(rows)
        with self.assertRaises(ValueError):
            summarize([row, row], mode="demo")
        self.assertIsNone(summarize([])["win_rate"])
