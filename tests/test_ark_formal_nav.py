"""Offline checks with no device input, accounts or model calls."""

import unittest
from unittest.mock import patch

import numpy as np

from ark import formal_nav as nav


class NavigationChecks(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(123)
        self.ref = self.rng.integers(0, 255, (720, 1280, 3), dtype=np.uint8)

    def test_control_regions_are_individually_required(self):
        with patch.object(nav, "load", return_value=self.ref):
            self.assertTrue(nav.panel(self.ref, "1-7"))
            for roi in (
                np.s_[78:154, 852:991],
                np.s_[581:605, 1053:1078],
                np.s_[628:690, 832:1037],
            ):
                altered = self.ref.copy()
                altered[roi] = 0
                self.assertFalse(nav.panel(altered, "1-7"))

    def test_map_detects_duplicate_node_and_vanished_chapter(self):
        with patch.object(nav, "load", return_value=self.ref):
            self.assertEqual(nav.node(self.ref, "1-7"), (330, 220))
            duplicate = self.ref.copy()
            duplicate[199:242, 579:641] = self.ref[199:242, 299:361]
            self.assertIsNone(nav.node(duplicate, "1-7"))
            missing = self.ref.copy()
            missing[626:704, 949:1214] = 0
            self.assertIsNone(nav.node(missing, "1-7"))

    def test_stop_blocks_navigation_and_registration(self):
        with (
            patch.object(nav, "check", side_effect=ValueError("stop")),
            patch.object(nav, "Navigator") as navigator,
            patch.object(nav, "run") as run,
        ):
            with self.assertRaises(ValueError):
                nav.batch(["base-A"], None)
            navigator.assert_not_called()
            run.assert_not_called()

    def test_uncertain_panel_never_enters(self):
        navigator = object.__new__(nav.Navigator)
        with (
            patch.object(nav, "check"),
            patch.object(navigator, "shot", return_value=self.ref),
            patch.object(nav, "panel", side_effect=[True, False]),
            patch.object(navigator, "tap") as tap,
        ):
            with self.assertRaises(ValueError):
                navigator.prepare("1-7")
            tap.assert_not_called()

    def test_batch_is_finite_and_unique(self):
        with patch.object(nav, "Navigator") as device:
            for slots in ([], ["base-A", "base-A"], list(map(str, range(29)))):
                with self.assertRaises(ValueError):
                    nav.batch(slots, None)
            device.assert_not_called()
