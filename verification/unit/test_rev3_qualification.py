"""Small regressions for the Rev 3 power and physical bridge checks."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

TARGETS = Path(__file__).resolve().parents[2] / "hardware/targets"
sys.path.insert(0, str(TARGETS / "kr260-host"))
sys.path.insert(0, str(TARGETS / "gf180-asic/profile2-fp32"))
sys.path.insert(0, str(TARGETS.parents[1] / "verification/boards/legacy/link"))

import bridge_review
import reset_assertion
import rev3_sta
from power_grid import power_edges
from verification.system.candidate import check_host_route


class QualificationTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def test_clock_gate_group_can_limit_low_phase(self):
        pins = {"ff0/CLK", "ff1/CLK", "mem/CLK"}

        def run(work, step, script, threads):
            self.assertIn("report_check_types -min_pulse_width", script)
            (work / "pulse.rpt").write_text("".join(
                f"{pin} ({edge}) 1 11 10 (MET)\n" for pin in sorted(pins) for edge in ("high", "low")))
            regular = "Startpoint: launch\nEndpoint: capture\nclk_pad/Y\nclk_pad/Y\n8 slack (MET)\n"
            gating = regular.replace("capture", "gate").replace("8 slack", "2 slack")
            return "".join(
                f"BEGIN_{a}_{b}_{m}\n" + regular + (gating if a == "fall" and m == "max" else "") + "END_CHECK\n"
                for a, b in (("rise", "fall"), ("fall", "rise")) for m in ("min", "max"))

        clock = {edge: {"delta_ns": 0} for edge in ("rise", "fall")}
        rows = [{"corner": "tt", "phase": edge, "minimum_clockY_width_ns": w}
                for edge, w in (("high", 23), ("low", 17))]
        with patch.object(rev3_sta, "run_openroad", run):
            high, low = rev3_sta.phases(
                self.root / "sta", "", "nom_tt", clock, {"clock_phase": {"rows": rows}}, pins
            )
        self.assertEqual(high["margin_after_1ns"], 7)
        self.assertEqual(low["limiting"], (2, "fall-rise max", "gate"))
        self.assertEqual(low["margin_after_1ns"], 1)

    def test_clock_load_polarity_and_energy(self):
        path = self.root / "cells.rpt"
        path.write_text("title\nunits\n---\n0 0 0 0.003 clkbuf\n0 0 0 0.001 clkload\n"
                        "0 0 0 0.002 clk_pad\n0 0 0 0 clk_pad_tie\n")
        arrivals = {
            ("clkbuf/Y", "link ^", b"1"): 3.1, ("clkbuf/Y", "link v", b"0"): 26.2,
            ("clkload/Y", "link ^", b"0"): 3.2, ("clkload/Y", "link v", b"1"): 26.3,
        }
        summary = power_edges.clock_histogram(path, arrivals, 3., 4.)
        self.assertEqual(summary["cells"], 2)
        self.assertEqual(summary["bins"], [[.1, .375], [.2, .125], [23.2, .375], [23.3, .125]])
        with self.assertRaises(ValueError):
            power_edges.clock_histogram(path, arrivals, 3., 6.)

    def bridge_fixture(self):
        (self.root / "route.rpt").write_text(
            "# of routable nets... : 50 :\n# of fully routed nets... : 50 :\n# of nets with routing errors... : 0 :\n")
        (self.root / "drc.rpt").write_text("Checks found: 0\n")
        (self.root / "shifted.rpt").write_text(
            "checking no_clock (0)\nchecking unconstrained_internal_endpoints (0)\n"
            "All user specified timing constraints are met.\n")
        for name in ("host.ibs", "routed.dcp", "sampler-timing.tsv", "launch-topology.tsv"):
            (self.root / name).write_bytes(b"fixture")
        edges = []
        for corner in ("Slow", "Fast"):
            for edge in ("rise", "fall"):
                witnesses = {}
                for branch in ("early", "late"):
                    for delay in ("min", "max"):
                        name = f"clock-{corner}-{delay}-{edge}-{branch}.rpt"
                        (self.root / name).write_text(name)
                        witnesses[f"{branch}/{delay}"] = {"report": name}
                edges.append({"witnesses": witnesses})
        return edges

    def test_clock_reports_must_match_bridge_and_reset(self):
        edges = self.bridge_fixture()
        hashes = bridge_review.check_route(self.root)
        host = dict(route=str(self.root), clock_edges=edges, route_sha256=hashes)
        check_host_route(host)
        for name in ("launch-topology.tsv", "clock-Fast-min-fall-late.rpt"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Missing evidence"):
                check_host_route(dict(host, route_sha256={k: v for k, v in hashes.items() if k != name}))
        with self.assertRaisesRegex(ValueError, "Incomplete bridge clock"):
            check_host_route(dict(host, clock_edges=edges[:-1]))
        (self.root / "clock-Slow-max-fall-early.rpt").write_text("different")
        with self.assertRaisesRegex(ValueError, "File changed"):
            check_host_route(host)
        with patch.object(reset_assertion, "pin_arrival", return_value=0):
            with self.assertRaisesRegex(ValueError, "changed bridge clock"):
                reset_assertion.clock_stop(self.root, self.root, hashes)

    def test_export_must_include_the_routed_image(self):
        self.bridge_fixture()
        bit = self.root / "penzai-asic-bridge-f100.bit"
        bit.write_bytes(b"bridge")
        with ZipFile(bit.with_suffix(".xsa"), "w") as archive:
            archive.writestr("wrapper.bit", b"bridge")
        self.assertIn(bit.name, bridge_review.check_route(self.root))
        bit.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "bitstream differ"):
            bridge_review.check_route(self.root)
