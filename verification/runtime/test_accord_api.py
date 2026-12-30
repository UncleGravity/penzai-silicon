# SPDX-License-Identifier: Apache-2.0
"""Exercise the same public tone captures through Python and the Accord CLI."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import onnx

from shohin import Model
from verification import accord


class Accord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.tone = cls.root / "tone"
        subprocess.run([sys.executable, "-m", "examples.tone", cls.tone], check=True, stdout=subprocess.DEVNULL)
        cls.wav = cls.tone / "high.wav"
        cls.ref, cls.onnx = cls.root / "ref", cls.root / "onnx"
        for backend, dest in (("ref", cls.ref), ("onnx", cls.onnx)):
            Model.load(cls.tone, backend=backend).run(cls.wav, capture=dest)

    def test_coverage(self):
        with patch("shutil.which", return_value=None):
            report = accord.check(str(self.ref), model=str(self.tone), input=self.wav)
        self.assertEqual(report["projections"], 2)
        self.assertIn("V3 frames and schedule", report["checks"])
        self.assertIn("split graph", report["checks"])
        self.assertEqual(set(report["skipped"]),
                         {"Lean schedule", "RTL replay", "Lean graph proof", "host buffer lifetimes"})
        self.assertTrue(set(report["checks"]).isdisjoint(report["skipped"]))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            accord.check(self.ref, input=self.tone / "low.wav")

    def test_unsupported_matmul_tap(self):
        from verification.accord.host.offline import full_dots

        graph = onnx.load(self.tone / "full.onnx")
        product = next(n for n in graph.graph.node if n.op_type == "MatMul")
        product.input[0] = "unrecognized_input"
        with self.assertRaisesRegex(ValueError, "Cast.*a8_0.*bands"):
            full_dots(graph.SerializeToString(), {}, {}, ["bands"])

    def test_onnx_scope_and_cli(self):
        report = accord.check(self.onnx)
        self.assertIn("full graph outputs", report["checks"])
        self.assertIn("V3 frames and schedule", report["skipped"])
        cli = subprocess.check_output([sys.executable, "-m", "verification.accord.cli", "check", self.onnx, "--json"])
        self.assertEqual(json.loads(cli), report)
        with self.assertRaisesRegex(ValueError, "no projections"):
            accord.check(self.onnx, rtl=True)

    def test_runner_error_does_not_exit_python(self):
        with patch("shutil.which", return_value="lean"), \
                patch("verification.accord.shohin.schedule.prepare_schedule", side_effect=SystemExit("proof failed")), \
                self.assertRaisesRegex(RuntimeError, "proof failed"):
            accord.check(self.ref)

    def test_wire_fault_with_unchanged_decision(self):
        altered = shutil.copytree(self.ref, self.root / "altered")
        with np.load(altered / "tensors.npz") as data:
            tensors = dict(data)
        for key in ("tx0", "tx1"):
            tensors[key][24] ^= 1
        np.savez(altered / "tensors.npz", **tensors)
        with self.assertRaisesRegex(ValueError, "bands: .*CRC-32C"):
            accord.check(altered)
        first = accord.diff(self.ref, str(altered))
        self.assertEqual(first["status"], "different")
        self.assertEqual(len(first["differences"]), 1)
        self.assertIn("bands TX byte[24]", first["differences"][0])
        both = accord.diff(self.ref, altered, all=True)
        self.assertEqual(len(both["differences"]), 2)
        self.assertIn("readout TX byte[24]", both["differences"][1])
        outputs = accord.diff(self.onnx, altered)
        self.assertEqual(outputs["status"], "passed")
        self.assertIn("projections", outputs["skipped"])

    def test_kernel_scope(self):
        capture = self.root / "bench"
        subprocess.run([sys.executable, "-m", "shohin", "bench", "matmul", "--backend", "ref",
                        "--capture", capture], check=True, stdout=subprocess.DEVNULL)
        with self.assertRaisesRegex(ValueError, "Kernel captures"):
            accord.check(capture)
        self.assertEqual(accord.diff(capture, capture)["compared"], "TX and FP32 output bits")
        with self.assertRaisesRegex(ValueError, "kernel benchmark with inference"):
            accord.diff(capture, self.ref)
