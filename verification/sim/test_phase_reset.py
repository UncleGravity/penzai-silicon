"""Compare the same engine with and without phase gates during reset."""

import re
import sys
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "hardware/ip/accelerator/core"


def main() -> None:
    # Both copies share the external arithmetic cells. Rename the local
    # modules so each copy elaborates its own phase and accumulator clocks.
    source = (CORE / "fp32_matmul_engine.sv").read_text()
    names = re.findall(r"^module (\w+)", source, re.MULTILINE)
    reference_source = re.sub(r"\b(" + "|".join(names) + r")\b", r"\1_ref", source)
    with TemporaryDirectory() as directory:
        reference = Path(directory) / "reference.sv"
        reference.write_text(reference_source + "\n`define FP32_PHASE_GATES\n" + source)
        image = Path(directory) / "reset.vvp"
        compile_result = run([
            "iverilog", "-g2012", "-DSYNCHRONOUS_STATE_RESET", "-s", "phase_reset_tb", "-o", image,
            reference, CORE / "fp32_weight_unpack.sv",
            CORE / "fp32_epilogue.sv", CORE / "fp32_block_scaler.sv", Path(__file__).with_name("phase_reset_tb.sv"),
        ], text=True, capture_output=True)
        # Icarus reports its wider sensitivity list once for every bit select.
        for line in compile_result.stderr.splitlines():
            if compile_result.returncode or "sorry: constant selects in always_*" not in line:
                print(line, file=sys.stderr)
        compile_result.check_returncode()
        run(["vvp", image], check=True, timeout=90)


if __name__ == "__main__":
    main()
