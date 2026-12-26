import unittest

from evolution.fitness import scores
from evolution.population import load_policy, pairings


class Evolution(unittest.TestCase):
    def test_pairs(self):
        rows = []
        for i, (p, e) in enumerate(pairings()):
            spec, texts = load_policy("G2", dict(p_id=p, e_id=e, generation=0))
            self.assertTrue(all(texts))
            rows.append(
                dict(
                    event="result",
                    t_ms=0,
                    run_id=str(i),
                    group="G2",
                    stage="test",
                    p_id=p,
                    e_id=e,
                    outcome="win" if i == 0 else "loss",
                    manual=False,
                    log="events.jsonl",
                    mode="demo",
                    life=0,
                    kills=2,
                )
            )
        self.assertEqual(scores(rows, mode="demo")["p_id"], {"P1": 0.5, "P2": 0})
        with self.assertRaises(ValueError):
            scores(rows[:-1], mode="demo")
