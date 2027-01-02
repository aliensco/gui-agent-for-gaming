import unittest

from ark.gate_lanes import audit, fronts


class GateTests(unittest.TestCase):
    def test_independent_lanes_and_obstacle(self):
        doors = {(0, 2), (0, 3), (0, 4)}
        ground = {(x, y) for x in (1, 2, 3) for y in (2, 3, 4)} - {(2, 3)}
        lanes = fronts(doors, ground)
        self.assertEqual(lanes[(0, 3)], [(1, 3)])
        self.assertEqual(lanes[(0, 4)], [(1, 4), (2, 4), (3, 4)])
        context = dict(
            state=dict(
                cards=[dict(name="乙", cost=12, available=True)], occupied=[[1, 2]], cost=12
            ),
            legal={"乙": [[1, 3]]},
            directions=[dict(tile=[1, 3], direction="right")],
        )
        allies = [dict(operator="甲", tile=[1, 2], visible=True)]
        report = audit(lanes, allies, {"甲": 1, "乙": 2}, context)
        self.assertEqual([r[1] for r in report], [["甲"], [], []])
        self.assertEqual(report[1][2], [[12, "乙", [1, 3], 2]])
        allies[0]["visible"] = False
        self.assertFalse(any(r[1] for r in audit(lanes, allies, {"甲": 1}, context)))

    def test_reversed_and_ambiguous(self):
        self.assertEqual(fronts({(1, 2)}, {(1, 1)}), {})
        self.assertEqual(fronts({(1, 2), (2, 2)}, {(1, 1), (1, 3)}), {})
        self.assertEqual(
            fronts({(1, 2), (2, 2)}, {(1, 1), (2, 1)}), {(1, 2): [(1, 1)], (2, 2): [(2, 1)]}
        )
