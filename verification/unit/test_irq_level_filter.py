"""Compile the standalone IRQ filter and exercise timed digital inputs with Icarus.

No board top is modified; these tests do not model analog metastability.
Set IVERILOG/VVP when not on PATH and IRQ_TEST_OUTPUT to retain all artifacts.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "hardware/targets/kr260-host/rtl/irq_level_filter.sv"
PHASES = sorted(set(range(1, 10000, 100)) | {2359, 2361, 4999, 6999, 9999})
WIDTHS = (2640, 5000, 8000)

TESTBENCH = r"""
`timescale 1ps/1ps
module irq_filter_tb;
    parameter integer STABLE_SAMPLES = 3;
    reg clk = 0, rst_n = 0, irq_async = 0;
    wire irq_level;
    reg watch = 0, expected = 0;
    integer glitches = 0, responses = 0, p, w, polarity, repetitions;
    time earliest = 1000000, latest = 0;
    irq_level_filter #(.STABLE_SAMPLES(STABLE_SAMPLES)) dut (.*);
    always #5000 clk = !clk;
    always @(posedge clk) begin
        #2;
        if (watch && irq_level !== expected)
            $fatal(1, "Unexpected qualified level at %0t: expected %b, got %b",
                   $time, expected, irq_level);
    end

    function integer phase_ps(input integer index);
        case (index)
            @PHASE_CASES@
            default: $fatal(1, "Bad phase index");
        endcase
    endfunction
    function integer width_ps(input integer index);
        case (index)
            0: width_ps = 2640;
            1: width_ps = 5000;
            2: width_ps = 8000;
            default: $fatal(1, "Bad width index");
        endcase
    endfunction

    task settle(input bit level);
        watch = 0;
        @(negedge clk); irq_async = level;
        repeat (STABLE_SAMPLES + 4) @(negedge clk);
        if (irq_level !== level) $fatal(1, "Level did not settle");
        expected = level; watch = 1;
    endtask

    task pulse_train(input bit baseline, input integer width,
                     input integer phase, input integer pulses);
        integer n;
        settle(baseline);
        @(negedge clk); #(phase);
        for (n = 0; n < pulses; n = n + 1) begin
            irq_async = !baseline;
            #(width); irq_async = baseline;
            #(40000 - width);
        end
        repeat (STABLE_SAMPLES + 4) @(negedge clk);
        if (irq_level !== baseline) $fatal(1, "Pulse train changed level");
        glitches = glitches + 1;
    endtask

    task wait_for_level(input bit level, input time started);
        integer cycles;
        time delay_ps;
        cycles = 0;
        while (irq_level !== level && cycles < STABLE_SAMPLES + 4) begin
            @(posedge clk); #1; cycles = cycles + 1;
        end
        if (irq_level !== level) $fatal(1, "Sustained level was lost");
        delay_ps = $time - started;
        if (delay_ps < (STABLE_SAMPLES + 1) * 10000 ||
            delay_ps > (STABLE_SAMPLES + 2) * 10000 + 2)
            $fatal(1, "Unexpected latency %0t at depth %0d", delay_ps, STABLE_SAMPLES);
        if (delay_ps < earliest) earliest = delay_ps;
        if (delay_ps > latest) latest = delay_ps;
    endtask

    task response_level(input integer phase);
        time started;
        settle(0); watch = 0;
        @(negedge clk); #(phase); irq_async = 1; started = $time;
        wait_for_level(1, started);
        expected = 1; watch = 1;
        // Five accepted status/CRC bytes at 25 MHz: IRQ HIGH for 200 ns.
        #(200000 - ($time - started));
        watch = 0; irq_async = 0; started = $time;
        wait_for_level(0, started);
        expected = 0; watch = 1;
        repeat (4) @(negedge clk);
        responses = responses + 1;
    endtask

    initial begin
        repeat (3) @(negedge clk);
        if (irq_level !== 0) $fatal(1, "Reset output not inactive");
        rst_n = 1;
        for (p = 0; p < @PHASE_COUNT@; p = p + 1) begin
            for (w = 0; w < 3; w = w + 1)
                for (polarity = 0; polarity < 2; polarity = polarity + 1) begin
                    pulse_train(polarity != 0, width_ps(w), phase_ps(p), 1);
                    pulse_train(polarity != 0, width_ps(w), phase_ps(p), 16);
                end
            response_level(phase_ps(p));
        end

        // STABLE_SAMPLES-1 sampled highs must not accumulate across a low.
        pulse_train(0, (STABLE_SAMPLES - 1) * 10000, 1, 1);
        pulse_train(1, (STABLE_SAMPLES - 1) * 10000, 1, 1);

        // Reset must discard partial qualification and the sync pipeline.
        settle(0); watch = 0;
        @(negedge clk); irq_async = 1;
        repeat (STABLE_SAMPLES + 1) @(posedge clk);
        #1;
        if (irq_level !== 0) $fatal(1, "Partial qualification asserted early");
        @(negedge clk); rst_n = 0;
        repeat (3) @(negedge clk);
        if (irq_level !== 0) $fatal(1, "Reset retained partial level");
        irq_async = 0; rst_n = 1;
        repeat (STABLE_SAMPLES + 4) @(negedge clk);
        if (irq_level !== 0) $fatal(1, "Stale qualification escaped reset");

        settle(1); watch = 0;
        @(negedge clk); rst_n = 0;
        @(posedge clk); #1;
        if (irq_level !== 0) $fatal(1, "Reset failed to clear active IRQ");
        @(negedge clk); irq_async = 0; rst_n = 1;
        expected = 0; watch = 1;
        repeat (STABLE_SAMPLES + 4) @(negedge clk);
        $display("PASS depth=%0d glitch_cases=%0d responses=%0d min_latency_ps=%0d max_latency_ps=%0d",
                 STABLE_SAMPLES, glitches, responses, earliest, latest);
        $finish;
    end
    initial begin #10000000000; $fatal(1, "Testbench timeout"); end
endmodule
"""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class IrqLevelFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.iverilog = os.environ.get("IVERILOG") or shutil.which("iverilog")
        if not cls.iverilog:
            raise unittest.SkipTest("IRQ RTL tests require Icarus Verilog")
        cls.vvp = os.environ.get("VVP") or str(Path(cls.iverilog).with_name("vvp"))
        cls.temp = None
        if os.environ.get("IRQ_TEST_OUTPUT"):
            cls.output = Path(os.environ["IRQ_TEST_OUTPUT"]).resolve()
            cls.output.mkdir(parents=True, exist_ok=True)
        else:
            cls.temp = tempfile.TemporaryDirectory(prefix="irq-filter-")
            cls.output = Path(cls.temp.name)

    @classmethod
    def tearDownClass(cls):
        if cls.temp:
            cls.temp.cleanup()

    def run_rtl(self, depth, invalid=False):
        directory = self.output / f"depth-{depth}"
        directory.mkdir()
        tb = directory / "testbench.sv"
        tb.write_text(TESTBENCH.replace("@PHASE_COUNT@", str(len(PHASES))).replace(
            "@PHASE_CASES@", "\n            ".join(
                f"{i}: phase_ps = {phase};" for i, phase in enumerate(PHASES))))
        binary = directory / "simulation.vvp"
        compile_command = [self.iverilog, "-g2012", "-Wall", "-s", "irq_filter_tb",
                           f"-Pirq_filter_tb.STABLE_SAMPLES={depth}", "-o", str(binary),
                           str(SOURCE), str(tb)]
        compiled = subprocess.run(compile_command, capture_output=True, text=True, timeout=30)
        (directory / "compile.log").write_text(compiled.stdout + compiled.stderr)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run_command = [self.vvp, str(binary)]
        result = subprocess.run(run_command, capture_output=True, text=True, timeout=30)
        (directory / "simulation.log").write_text(result.stdout + result.stderr)
        if invalid:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("requires STABLE_SAMPLES >= 2", result.stdout)
            self.assertNotIn("PASS depth=", result.stdout)
            measurements = {"invalid_configuration_rejected": True}
        else:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            match = re.search(r"PASS depth=(\d+) glitch_cases=(\d+) responses=(\d+) "
                              r"min_latency_ps=(\d+) max_latency_ps=(\d+)", result.stdout)
            self.assertIsNotNone(match, result.stdout)
            values = list(map(int, match.groups()))
            self.assertEqual(values[:3], [depth, len(PHASES) * len(WIDTHS) * 4 + 2, len(PHASES)])
            measurements = dict(zip(("depth", "glitch_cases", "responses",
                                      "min_latency_ps", "max_latency_ps"), values))
        receipt = dict(status="PASS", measurements=measurements,
                       compile_command=compile_command, run_command=run_command,
                       simulation_returncode=result.returncode,
                       source_sha256={str(p): sha(p) for p in (SOURCE, Path(__file__), tb)},
                       tools_sha256={str(p): sha(p) for p in (self.iverilog, self.vvp)},
                       artifacts_sha256={str(p): sha(p) for p in (binary, directory / "compile.log",
                                                                  directory / "simulation.log")})
        (directory / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")

    def test_default_three_samples(self):
        self.run_rtl(3)

    def test_two_samples(self):
        self.run_rtl(2)

    def test_five_samples(self):
        self.run_rtl(5)

    def test_invalid_one_sample_is_rejected(self):
        self.run_rtl(1, invalid=True)


if __name__ == "__main__":
    unittest.main()
