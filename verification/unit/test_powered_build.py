"""A new chip or slot count must never inherit another simulation's binary."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class PoweredBuildTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_reusing_output_directory(self):
        from verification.sim.run_fp32_chip import build_simulator, get_runner

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("A", "B"):
                src = root / f"{name}.v"
                src.write_text(f'module top #(parameter SLOTS=1); initial $display("{name} %0d", SLOTS); endmodule\n')
                os.utime(src, (1700000000, 1700000000))
            for name, slots in (("A", 2), ("B", 2), ("B", 4)):
                build_simulator(get_runner("icarus"), [root / f"{name}.v"], "top", root, {}, slots)
                result = subprocess.check_output(["vvp", "sim_build/sim.vvp"], cwd=root, text=True)
                self.assertEqual(result.strip(), f"{name} {slots}")
