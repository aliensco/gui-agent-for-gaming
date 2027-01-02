import unittest

from ark.spatial_review import check_proposal, covers


class SpatialTests(unittest.TestCase):
    def setUp(self):
        self.move = dict(operator="甲", tile=[1, 1], direction="left")
        self.ctx = dict(
            state=dict(occupied=[[2, 2]]),
            legal={"甲": [[1, 1], [2, 2]]},
            directions=[
                dict(tile=t, direction=d) for t in ([1, 1], [2, 2]) for d in ("left", "right", "up")
            ],
            ranges={"甲": [[1, 0]]},
        )

    def test_rotation(self):
        for face, x, y in (("up", 1, -2), ("down", -1, 2), ("left", -2, -1), ("right", 2, 1)):
            self.assertEqual(covers(((0, 0), face), [[2, 1]], {(x, y)}), {(x, y)})

    def test_intended_gate_only(self):
        zones = {(3, 1): {(2, 1)}, (0, 2): {(0, 1)}}

        def review(gate):
            return check_proposal(self.ctx, self.move, "damage", gate, zones, [])

        self.assertIsNone(review(None))
        self.assertIsNone(review([4, 4]))
        self.assertIsNone(review([0, 2]))
        self.assertEqual(review([3, 1])["alternative"], [[1, 1], "right"])
        self.ctx["directions"].pop(1)
        self.assertIsNone(review([3, 1]))

    def test_visible_healer_target(self):
        allies = [dict(visible=False, tile=[2, 1]), dict(visible=True, tile=[3, 2])]

        def review():
            return check_proposal(self.ctx, self.move, "protect", None, {}, allies, medic=True)

        self.assertIsNone(review())
        allies[0]["visible"] = True
        self.assertEqual(review()["covered"], [[2, 1]])
        self.ctx["ranges"].clear()
        self.assertIsNone(review())
