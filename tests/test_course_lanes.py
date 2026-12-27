import unittest

from ark import lane_audit


class LaneCoverage(unittest.TestCase):
    @staticmethod
    def area(name, x, y, d):
        return lane_audit.zone({"action": {"operator": name, "tile": [x, y], "direction": d}})

    def test_exclude_spawn_goal_and_grass(self):
        points = [(-1, 2), (0, 3), (10, 3), (4, 4), (5, 2), (20, 2), (2, 1), (6, 2)]
        self.assertEqual(lane_audit.road_cells(points), [(6, 2)])

    def test_cover_three_rows(self):
        old = self.area("克洛丝", 5, 2, "left")
        new = self.area("克洛丝", 6, 4, "up")
        for zone, expected in [(old, {2, 3}), (new, {2, 3, 4})]:
            rows = {y for _, y in lane_audit.road_cells(zone)}
            self.assertEqual(rows, expected)

    def test_frontline_does_not_imply_both_archers(self):
        new = self.area("夜莺", 7, 2, "down")
        self.assertGreaterEqual(new, lane_audit.FRONT)
        self.assertIn((6, 4), new)
        self.assertNotIn((5, 2), new)
