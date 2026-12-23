# SPDX-License-Identifier: Apache-2.0
"""Relate the combinational hardware to its integer and Lean specifications."""
import shutil

from .. import OUT, ROOT
from ..core.report import run
from .schedule import CORE, HERE, LEAN

RTL = HERE / "rtl"
DUT = ROOT / "hardware/ip/accelerator/core/fp32_memory_controller.sv"
SBY = ["sby", "-f", "transactions.sby"]
SAT_PASS = "SAT proof finished - no model found: SUCCESS!"
BYTE_CHECK = (
    "read_verilog -sv requant.sv fp32_epilogue.sv; hierarchy -check -top rq_byte; "
    "proc; flatten; opt; wreduce; opt; check -assert; sat -verify -prove mismatch 0 -show-inputs"
)


def policies():
    for name in ("policy.sv", "sherry_decode.sv", "requant.sv"):
        shutil.copyfile(RTL / name, OUT / name)
    shutil.copyfile(DUT.parent / "fp32_epilogue.sv", OUT / "fp32_epilogue.sv")
    run(OUT, "rq_byte", ["yosys", "-QT", "-p", BYTE_CHECK], expect=SAT_PASS)
    for top, files in (("access_policy", "policy.sv"), ("run_policy", "policy.sv"),
                       ("sherry_decode", "sherry_decode.sv"), ("rq_scale", "requant.sv fp32_epilogue.sv")):
        # Read back the exact file Lean sees and compare its outputs against a
        # fresh elaboration of the original SystemVerilog.
        read = f"read_verilog -sv {files}; hierarchy -check -top {top}; proc; check -assert; "
        script = (
            f"{read}synth -flatten -noabc; abc -g AND; clean -purge; check -assert; "
            f"write_aiger -ascii -symbols {top}.aag; design -reset; "
            f"{read}flatten; opt; memory_map; opt; splitnets -ports; read_aiger -module_name image {top}.aag; "
            f"miter -equiv -flatten {top} image miter; hierarchy -check -top miter; "
            "check -assert; sat -verify -prove trigger 0"
        )
        run(OUT, top, ["yosys", "-QT", "-p", script], expect=SAT_PASS)

    shutil.copyfile(CORE / "Aiger.lean", OUT / "Aiger.lean")
    run(OUT, "aiger", [*LEAN, "-o", "Aiger.olean", "Aiger.lean"])
    for proof, names in (("Equiv", ("accessAgrees", "runAgrees")), ("Sherry", ("roundTrip", "allCodes")),
                         ("Requant", ("scaleAgrees",))):
        shutil.copyfile(HERE / (proof + ".lean"), OUT / (proof + ".lean"))
        report = run(OUT, proof.lower(), [*LEAN, "-s", "65536", proof + ".lean"]).stdout
        if not all(name in report for name in names) or "sorryAx" in report:
            raise SystemExit(f"Missing proof, see {proof.lower()}.log")
    print("Checked both policies, Sherry quartets and the on-chip requantizer.", flush=True)


def controller():
    for src in (DUT, RTL / "transactions.sby", RTL / "transactions.sv", RTL / "policy.sv"):
        shutil.copyfile(src, OUT / src.name)
    report = run(OUT, "controller", SBY).stdout
    for task in ("reset", "header", "run", "write", "header_cover", "run_cover", "write_cover"):
        if f"[transactions_{task}] DONE (PASS," not in report:
            raise SystemExit(f"Missing PASS for {task}")
    if report.count("reached cover statement transactions.") != 8:
        raise SystemExit("Expected eight cover witnesses")
    print("SBY passed reset induction, three bounded transactions and eight covers.", flush=True)


def engine():
    design = ("fp32_matmul_engine.sv", "fp32_block_scaler.sv", "fp32_weight_unpack.sv", "fp32_epilogue.sv")
    harness = ("accumulation.sby", "accumulation.sv")
    for name in design + harness:
        shutil.copyfile((DUT.parent if name in design else RTL) / name, OUT / name)
    cmd = ["sby", "-f", "accumulation.sby"]
    report = run(OUT, "engine", cmd).stdout
    for task in ("clear", "resume"):
        if f"[accumulation_{task}] DONE (PASS," not in report:
            raise SystemExit(f"Missing PASS for {task}")
    print("SBY checked FIRST and continuation on a 2×16×64 tile with symbolic prior sums.", flush=True)


def unpack():
    sources = (DUT.parent / "fp32_weight_unpack.sv", RTL / "sherry.sby", RTL / "sherry.sv", RTL / "sherry_decode.sv")
    for src in sources:
        shutil.copyfile(src, OUT / src.name)
    cmd = ["sby", "-f", "sherry.sby"]
    report = run(OUT, "unpack", cmd, expect="[sherry_check] DONE (PASS,").stdout
    if "[sherry_witness] DONE (PASS," not in report or report.count("reached cover statement sherry.") != 2:
        raise SystemExit("Expected both Sherry handoff witnesses")
    print("Sherry passed both codec proofs and unpacker induction across stalls and resets.", flush=True)
