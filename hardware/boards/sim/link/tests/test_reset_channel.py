"""Reset sweep bookkeeping without KiCad, ngspice or PDK inputs."""

import argparse
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reset_channel as reset


class ResetChannel(unittest.TestCase):
    def test_mesh_identity_excludes_only_series_value(self):
        series = {"name": "R67.2", "value": "39", "xy_mm": [1, 2]}
        pull = {"name": "RN20.1", "value": "10k"}
        graph = {"raw": {"pads": [series, pull], "tracks": [{"width_mm": 0.2}]}}
        digest = reset.mesh_digest(graph)
        self.assertEqual(series["value"], "39")
        series["value"] = "40.2"
        self.assertEqual(reset.ohms(series["value"]), 40.2)
        self.assertEqual(reset.mesh_digest(graph), digest)
        pull["value"] = "1k"
        self.assertNotEqual(reset.mesh_digest(graph), digest)
        pull["value"] = "10k"
        graph["raw"]["tracks"][0]["width_mm"] = 0.15
        self.assertNotEqual(reset.mesh_digest(graph), digest)

    def test_reviewed_reset_tree_rejects_loops_and_route_changes(self):
        expected = "fc9aa960075960c43f1cbd144def2f0b2865054473f53afcb3a1943e9044fe02"
        with patch.object(reset, "mesh_digest", return_value=expected):
            reset.check_reset_route({"cycle_rank": 0})
            with self.assertRaises(ValueError):
                reset.check_reset_route({"cycle_rank": 1})
        with patch.object(reset, "mesh_digest", return_value="other"), self.assertRaises(ValueError):
            reset.check_reset_route({"cycle_rank": 0})

    def test_two_distinct_time_steps(self):
        self.assertEqual(reset.refined_pair(lambda ps: ps), [10, 5])
        self.assertEqual(reset.refined_pair(lambda ps: None if ps == 5 else ps), [10, 4])
        self.assertEqual(reset.refined_pair(lambda ps: ps if ps <= 5 else None), [5, 4])
        with self.assertRaises(ValueError):
            reset.refined_pair(lambda ps: ps if ps == 5 else None)

    def test_termination_cases_stay_separate(self):
        def path(r, c):
            return reset.sim_dir(Path("out"), "corner", "weak", "pad", reset.ohms(r), 5, c)

        self.assertEqual(path("39", 0), path("39.0", 0))
        self.assertEqual(len({path(r, c) for r in ("0", "38.61", "39", "39.39") for c in (0, 10)}), 8)
        for value in ("nan", "inf", "-1"):
            with self.assertRaises(argparse.ArgumentTypeError):
                reset.ohms(value)
