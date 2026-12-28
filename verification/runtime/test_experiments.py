"""Public projection measurements. The runtime test target supplies both simulators."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import numpy as np

from shohin import Matmul, measure, project
from shohin.device import backends


CLI = Path(__file__).resolve().parents[2] / "cli/shohin"


class Experiments(unittest.TestCase):
    def test_cli_and_python_agree(self):
        jobs = [Matmul(3, 17, 65, fmt) for fmt in ("q1", "q2", "q4", "q8", "sherry")]
        request = "".join(json.dumps(dict(id=i, **vars(j))) + "\n" for i, j in enumerate(jobs))
        out = subprocess.check_output([CLI, "bench", "matmul", "--batch", "-", "--backend", "ref"],
                                      input=request, text=True)
        for i, (r, line) in enumerate(zip(measure(iter(jobs), backend="ref"), out.splitlines(), strict=True)):
            expected = json.loads(line)
            actual = r.to_dict()
            self.assertEqual(expected.pop("id"), i)
            for row in (expected, actual):
                self.assertGreaterEqual(row.pop("execute_ms"), 0)
            self.assertEqual(actual, expected)
            self.assertIsNone(r.cycles)
            self.assertIsNone(r.device_ms_at_25mhz)
            self.assertEqual(r.wire_bytes, r.sent + r.received)
            self.assertEqual(len(r.worker_sha256), 64)
            self.assertFalse(actual["stats"])
            self.assertEqual(actual["scales"], "unit")
            with self.assertRaisesRegex(ValueError, "RTL cycles"):
                r.speedup_over(r)

    def test_validate(self):
        self.assertEqual(measure([]), [])
        for dim in (0, True, 1.5, 131073):
            with self.assertRaises(ValueError):
                Matmul(dim, 16, 32)
        with self.assertRaises(ValueError):
            Matmul(3, 15, 128, "int4")
        with self.assertRaises(TypeError):
            measure([(1, 2, 3)])
        with self.assertRaises(ValueError):
            measure([], backend="gpu")
        with self.assertRaises(ValueError):
            measure([Matmul(1, 1, 1)], backend="chip", reuse=True)
        with self.assertRaisesRegex(ValueError, "RTL backend"):
            measure([Matmul(2, 16, 128)], backend="ref", profile=True)

    def test_invalid_tensors_before_chip_startup(self):
        x = np.ones((3, 65), np.int8)
        oversized = np.broadcast_to(x[0], (65537, 65))
        with patch("shohin.device.worker", side_effect=AssertionError("unexpected chip startup")):
            for invalid in (x[0], x[:, 1:], x.astype("u1"), x[:0], oversized):
                with self.assertRaises(ValueError):
                    project(x, invalid, backend="chip")
                with self.assertRaises(ValueError):
                    project(invalid, x, backend="chip")
            with self.assertRaisesRegex(ValueError, "ternary"):
                project(x, x * 2, backend="chip")

    def test_actual_tensors(self):
        rng = np.random.default_rng(803)
        x = rng.integers(-128, 128, (4, 176), dtype=np.int8)[:, ::-1]
        w = rng.integers(-1, 2, (176, 17), dtype=np.int8).T
        for backend in ("ref", "rtl"):
            if backend not in backends():
                continue
            run = project(x, w, backend=backend)
            np.testing.assert_array_equal(run.output, x.astype("i4") @ w.T, strict=True)
            (synthetic,) = measure([Matmul(4, 17, 176)], backend=backend)
            for key in ("cycles", "sent", "received", "tiles", "padded_k", "layout_profile", "revision"):
                self.assertEqual(getattr(run.measurement, key), getattr(synthetic, key))
            self.assertEqual(run.measurement.operands, "supplied")
            if backend == "rtl":
                with self.assertRaisesRegex(ValueError, "operands"):
                    run.measurement.speedup_over(synthetic)

    @unittest.skipUnless("rtl" in backends(), "needs Verilator")
    def test_same_workload_with_stats(self):
        job = Matmul(2, 16, 128)
        base, = measure([job])
        diag, = measure([job], profile=True)
        self.assertTrue(diag.stats)
        self.assertGreater(min(diag.eng_compute, diag.eng_wait, diag.sram_ops), 0)
        self.assertEqual(diag.wire_bytes - base.wire_bytes, 45 * base.tiles)
        self.assertGreater(diag.cycles, base.cycles)
        with self.assertRaisesRegex(ValueError, "stats"):
            diag.speedup_over(base)
        raw = subprocess.check_output([CLI, "bench", "matmul", "--backend", "rtl", "--batch", "-", "--profile"],
                                      input=json.dumps(dict(id="probe", **vars(job))), text=True)
        row = json.loads(raw)
        self.assertEqual(row, dict(diag.to_dict(), id="probe", execute_ms=row["execute_ms"]))

    @unittest.skipUnless("rtl" in backends(), "needs Verilator")
    def test_reuse_and_pairing_boundary(self):
        a, b = Matmul(16, 15, 128), Matmul(16, 16, 128)
        base, padded, second = measure([a, b, a], reuse=True)
        self.assertIs(base, second)
        self.assertGreater(padded.speedup_over(base), 1)
        self.assertGreater(padded.wire_bytes, base.wire_bytes)
        self.assertEqual(base.device_ms_at_25mhz, base.cycles / 25_000)
        self.assertEqual(base.to_dict()["return_path"], "always_ready")
        with self.assertRaisesRegex(ValueError, "worker_sha256"):
            base.speedup_over(replace(base, worker_sha256="different"))
        first, second = measure([a, a])
        self.assertIsNot(first, second)
        self.assertEqual(first.cycles, second.cycles)
