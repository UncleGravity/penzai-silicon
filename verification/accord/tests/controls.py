# SPDX-License-Identifier: Apache-2.0
"""Inject faults into test copies. Each must fail for the expected reason."""
import shutil

from .. import OUT
from ..core.report import run
from ..penzai.capture import HOST, PENZAI, pair
from ..shohin.bridge import BYTE_CHECK, DUT, SBY
from ..shohin.schedule import LEAN, schedule


def change(src, dest, old, new):
    text = src.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"Expected exactly one occurrence of {old!r} in {src}")
    dest.write_text(text.replace(old, new))


# task, expected failing assertion, original fragment, replacement
FAULTS = [
    ("header", "status_bytes", "2'd1: address   <= h2c_data;", "2'd1: address   <= h2c_data | 32'd4;"),
    ("write", "write_address", "if (mem_fire) address <= address + 32'd4;", "if (mem_fire) address <= address + 32'd8;"),
    ("run", "launch_once", "reserved_nonzero || (|h2c_data)", "reserved_nonzero ^ (|h2c_data)"),
    ("write", "handshake", "if (write_count == 2'd0 && pending == 3'd0)", "if (write_count == 2'd0)"),
    ("write", "write_payload", "write_phase ? write_fifo[write_head]", "write_phase ? ~write_fifo[write_head]"),
    ("run", "launch_once", "if (job_start_valid && job_start_ready)", "if (job_start_valid)"),
    ("header", "status_bytes", ") <= 13'd4096", ") < 13'd4096"),
]


def controller():
    for i, (task, assertion, old, new) in enumerate(FAULTS):
        case = OUT / f"fault-{i}-{assertion}"
        case.mkdir(exist_ok=True)
        for name in ("policy.sv", "transactions.sby", "transactions.sv"):
            shutil.copyfile(OUT / name, case / name)
        change(OUT / DUT.name, case / DUT.name, old, new)
        run(case, "controller", [*SBY, task], code=2, expect=f"failed assertion transactions.{assertion} ")
        if not (case / f"transactions_{task}/engine_0/trace.vcd").is_file():
            raise SystemExit(f"No counterexample for {assertion}")
    print("SBY produced the seven expected counterexamples.", flush=True)


def circuits():
    # Drop one exponent step from the shift. Require an actual SAT witness.
    src = (OUT / "fp32_epilogue.sv").read_text()
    (OUT / "bad_shift.sv").write_text(src.replace("5'd11 + {2'd0, qy_dexp", "5'd10 + {2'd0, qy_dexp"))
    mutant = BYTE_CHECK.replace("fp32_epilogue.sv", "bad_shift.sv").replace("-verify ", "")
    run(OUT, "bad_shift", ["yosys", "-QT", "-p", mutant], expect="SAT proof finished - model found: FAIL!")

    # Both edits leave well-formed circuits. Demand a counterexample for each.
    access = (OUT / "access_policy.aag").read_text()
    swapped = access.replace("addr[0]", "addr[swap]").replace("addr[2]", "addr[0]")
    swapped = swapped.replace("addr[swap]", "addr[2]")
    (OUT / "swapped.aag").write_text(swapped)

    gates = (OUT / "run_policy.aag").read_text().splitlines()
    inputs = int(gates[0].split()[2])
    # One output, dense gate numbers. Flip one edge of its driving AND.
    index = 1 + int(gates[inputs + 1]) // 2
    lhs, a, b = gates[index].split()
    gates[index] = f"{lhs} {int(a) ^ 1} {b}"
    (OUT / "flipped.aag").write_text("\n".join(gates) + "\n")
    proof = (OUT / "Equiv.lean").read_text()
    drift = proof.replace("access_policy.aag", "swapped.aag").replace("run_policy.aag", "flipped.aag")
    (OUT / "Drift.lean").write_text(drift)
    result = run(OUT, "drift", [*LEAN, "-s", "65536", "Drift.lean"], code=1)
    if result.stdout.count("found a counterexample") != 2:
        raise SystemExit("Expected two policy counterexamples, see drift.log")

    # Exercise structural checks separately from the equivalence proofs.
    example = 'import Aiger\n#check fun (x : BitVec 1) => aag% "bad.aag" [x] returns y : 1\n'
    (OUT / "Reject.lean").write_text(example)
    tiny = "aag 2 1 0 1 1\n2\n4\n4 2 1\ni0 x\no0 y\n"
    for name, image, error in (
        ("latch", tiny.replace("1 0 1", "1 1 1"), "combinational AAG header"),
        ("cycle", tiny.replace("4 2 1", "4 4 1"), "undefined AIGER literal"),
        ("port", tiny + "i0 x\n", "duplicate AAG symbol"),
    ):
        (OUT / "bad.aag").write_text(image)
        run(OUT, "reject-" + name, [*LEAN, "Reject.lean"], code=1, expect=error)
    print("Lean detected swapped address bits and a flipped gate input. Rejected malformed AAGs.", flush=True)


def engine():
    case = OUT / "fault-clear-prior"
    case.mkdir(exist_ok=True)
    for name in ("fp32_block_scaler.sv", "fp32_weight_unpack.sv", "fp32_epilogue.sv",
                 "accumulation.sby", "accumulation.sv"):
        shutil.copyfile(OUT / name, case / name)
    source = "fp32_matmul_engine.sv"
    change(OUT / source, case / source, "clear_prior(d_first && block_idx == 0)",
           "clear_prior(block_idx == 0)")
    run(case, "engine", ["sby", "-f", "accumulation.sby", "resume"],
        code=2, expect="failed assertion accumulation.sum ")
    if not (case / "accumulation_resume/engine_0/trace.vcd").is_file():
        raise SystemExit("No accumulator counterexample")


def unpack():
    case = OUT / "fault-sherry"
    case.mkdir(exist_ok=True)
    for name in ("sherry.sby", "sherry.sv", "sherry_decode.sv"):
        shutil.copyfile(OUT / name, case / name)
    source = "fp32_weight_unpack.sv"
    change(OUT / source, case / source,
           "emit_idx[2] ? emit_buf[159:80] : emit_buf[79:0]",
           "emit_idx[2] ? emit_buf[79:0] : emit_buf[159:80]")
    run(case, "unpack", ["sby", "-f", "sherry.sby", "check"], code=2,
        expect="failed assertion sherry.weights ")


def tiler_sources():
    HOST.mkdir(parents=True, exist_ok=True)
    tiler = PENZAI / "runtime/core/asic_tiler.cpp"
    change(tiler, HOST / "miss_wait.cpp",
           "if (overlap_weights_) PENZAI_TRY_STATUS(client_.wait_done());",
           "if (overlap_weights_ && (ti != 0 || desc.m != 3)) PENZAI_TRY_STATUS(client_.wait_done());")
    upload = "PENZAI_TRY_STATUS(upload_weights(ti + 1u));"
    change(tiler, HOST / "active_rewrite.cpp", upload,
           "if (ti == 0 && desc.m == 3) PENZAI_TRY_STATUS(upload_weights(ti));\n            " + upload)
    change(tiler, HOST / "reset_mid.cpp", ".first = (tile.k0 == 0u),", ".first = true,")
    change(tiler, HOST / "swap_columns.cpp", "+ (tile.n0 + c)]", "+ ((tile.n0 ^ 64u) + c)]")
    change(tiler, HOST / "wrong_scale.cpp", "acts.sx[static_cast<size_t>(m0 + r)",
           "acts.sx[static_cast<size_t>(m0)")
    change(tiler, HOST / "repeat_row.cpp", "static_cast<size_t>(m0 + r) * acts.k",
           "static_cast<size_t>(m0) * acts.k")


def schedules(shape, sample):
    # A legal descriptor can select the wrong inputs or discard a partial sum.
    for test in ("unit", "rounded"):
        swapped = pair(HOST / "capture", "seq", [test, "swap"], mismatch=test == "rounded", value=2).trace
        schedule(test + "-swap", swapped, "expected K=256, got K=512")
    print("CPU and RTL agreed on both probes. Swapping the middle chunks kept 2 → 2 with unit "
          "scales and changed 1 → 2 with large scales. Lean rejected both swaps.", flush=True)
    reset = pair(HOST / "reset_mid", "seq", shape, mismatch=True).trace
    schedule("reset-mid", reset, "FIRST must be false at K=256")
    for fault in ("miss_wait", "active_rewrite"):
        # The CPU computes immediately and can still return correct numbers.
        args = list(map(str, shape))
        cpu = run(OUT, fault + "-cpu", [HOST / fault, "overlap", "cpu", *args])
        run(OUT, fault + "-rtl", [HOST / fault, "overlap", "rtl", *args], code=1, expect="WRITE header: BUSY")
        schedule(fault, cpu.stdout, "BUSY at byte")

    for kind, args, mismatch in (("dense", (1, 128, 64, 64), True),
                                  ("equal", ("series", 128, 64, 1), False)):
        columns = pair(HOST / "swap_columns", "seq", args, mismatch=mismatch).trace
        schedule(f"columns-{kind}", columns, "host destination (0,64), expected (0,0)")
    for backend in ("cpu", "rtl"):
        run(OUT, "scale-" + backend, [HOST / "wrong_scale", "seq", backend, "series", "65", "192", "8"],
            code=1, expect="scale payload mismatch")
    # The series has identical activation rows, so even wrong indexing gives the same outputs.
    run(OUT, "repeat-row", [HOST / "repeat_row", "seq", "cpu", "series", "65", "192", "8"],
        code=1, expect="wrong activation source")
    print("Caught wrong scales, repeated input rows and swapped host columns.", flush=True)

    for label, old, new, reason in [
        ("short-sx", "WRITE 10752 48", "WRITE 10752 44", "missing or insufficient scales"),
        ("short-sw", "WRITE 10240 512", "WRITE 10240 508", "missing or insufficient scales"),
        ("stale", "WRITE 4096 4096 0 64 256 256", "WRITE 4096 4096 0 64 0 256", "inputs at K=256"),
        ("early", "WAIT\n", "WAIT\nREAD 12288 768 0 0\n", "read before completing K"),
        ("coverage", "PROJECT 3 64", "PROJECT 4 64", "incomplete output coverage"),
        ("missing", "READ 12288 768 0 0\n", "", "missing read"),
    ]:
        if old not in sample:
            raise SystemExit(f"Missing control input for {label}")
        schedule(label, sample.replace(old, new, 1), reason)
    schedule("duplicate", sample + sample.split("\n", 1)[1], "duplicate or overlapping output")
    print("Caught lost partial sums, busy writes, stale weights, bad reads and missing or duplicate outputs.",
          flush=True)
