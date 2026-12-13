"""Compare the same Rev 3 engine with and without phase gates during reset."""

from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "hardware/ip/accelerator/core"


def main() -> None:
    # Icarus preprocesses the files in order. Only the reference module needs
    # a different name so both variants can run in the same simulation.
    source = (CORE / "fp32_matmul_engine.sv").read_text()
    if source.count("module fp32_matmul_engine #(") != 1 or "`ifdef FP32_PHASE_GATES" not in source:
        raise ValueError("Expected the Rev 3 engine with selectable phase gates")
    with TemporaryDirectory() as directory:
        reference = Path(directory) / "reference.sv"
        reference.write_text(source.replace("module fp32_matmul_engine #(", "module fp32_reference #(")
                             + "\n`define FP32_PHASE_GATES\n")
        image = Path(directory) / "reset.vvp"
        run([
            "iverilog", "-g2012", "-DSYNCHRONOUS_STATE_RESET", "-s", "phase_reset_tb", "-o", image,
            reference, CORE / "fp32_matmul_engine.sv", CORE / "fp32_weight_unpack.sv",
            CORE / "fp32_epilogue.sv", CORE / "fp32_block_scaler.sv", Path(__file__).with_name("phase_reset_tb.sv"),
        ], check=True)
        run(["vvp", image], check=True, timeout=90)


if __name__ == "__main__":
    main()
