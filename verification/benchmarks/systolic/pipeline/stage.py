# SPDX-License-Identifier: Apache-2.0
"""Stage a compile-time V2 schedule without changing the release or the default engine."""
import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
IP = Path("hardware/ip/accelerator")
SRC = ROOT / IP / "pipeline"
ENGINE = "fp32_matmul_engine.sv"
PLATFORM = ("fp32_bank_arbiter.sv", "fp32_matmul_endpoint.sv")
# Each comparison builds the same interfaces. Never select hardware at runtime.
STREAM = ("CONTINUOUS",)
EARLY = STREAM + ("PREFETCH",)
BUFFER = EARLY + ("BUFFERED",)
LOCAL = BUFFER + ("RESIDENT",)
FAST = LOCAL + ("RECYCLE",)
MODES = {
    "sync": (), "split": (), "stream": STREAM, "early": EARLY, "wide": EARLY,
    "buffer": BUFFER, "dual": BUFFER, "cache": LOCAL, "cache2": LOCAL,
    "fast": FAST, "fast2": FAST, "guard": FAST, "banked": FAST,
}
PAIRED_READS = {"wide", "dual", "cache2", "fast2"}


def stage(mode, out, tree=False):
    if tree:
        subprocess.run([sys.executable, HERE.parent / "paired/stage.py", "streamed", out],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        core, platform = out / IP / "core", out / IP / "platform"
    else:
        core = platform = out
        out.mkdir(parents=True)
        for name in PLATFORM:
            shutil.copyfile(ROOT / IP / "platform" / name, out / name)
    engine = core / ENGINE
    if mode == "sync":
        dual = HERE.parent / "dual"
        sys.path.insert(0, str(ROOT))
        from verification.benchmarks.systolic.dual.stage import ENGINES

        if not tree:
            shutil.copyfile(ROOT / IP / "core" / ENGINE, engine)
        subprocess.run(["patch", "-s", "-F", "0", engine, "-i", dual / "sync.patch"], check=True)
        if hashlib.sha256(engine.read_bytes()).hexdigest() != ENGINES["sync"]:
            raise ValueError("Sync reference changed")
        return
    names = ("operand_fetch.sv", "compute_array.sv", "scale_accumulate.sv", ENGINE)
    data = "\n".join((SRC / name).read_text() for name in names)
    for key in MODES[mode]:
        param = f"parameter bit {key} = 1'b0"
        if data.count(param) != 1:
            raise ValueError(key)
        data = data.replace(param, f"parameter bit {key} = 1'b1")
    engine.write_text(data)
    if mode in ("guard", "banked"):
        subprocess.run(["patch", "-s", "-F", "0", engine, "-i", SRC / "snapshot-clock.patch"],
                       check=True)
    if mode == "banked":
        subprocess.run(["patch", "-s", "-F", "0", engine, "-i", SRC / "accumulator-clock.patch"],
                       check=True)
    if mode in PAIRED_READS:
        subprocess.run(["patch", "-s", "-p0", "-F", "0", "-i", SRC / "paired-reads.patch"],
                       cwd=platform, check=True)
    if tree:
        # Interrupt the first live scaler stage through the staged netlist.
        monitor = out / "verification/sim/bridge_recovery.svh"
        old = "engine.scaler.valid[0]"
        new = "engine.scale.scaler.valid[0]"
        text = monitor.read_text()
        if text.count(old) != 1:
            raise ValueError("Review the bridge recovery probe")
        monitor.write_text(text.replace(old, new))
        # Exact mapped register count is an independent equivalence check.
        eq = out / "verification/formal/profile2_equivalence.py"
        count = 6287 if "RESIDENT" in MODES[mode] else 5789 if "BUFFERED" in MODES[mode] else 4826
        if mode in ("guard", "banked"):
            count += 1  # Falling-edge enable for the snapshot.
        if mode == "banked":
            count += 8  # Four words per gated group, two rows of 16 words.
        old = '== 4813, "Unexpected V2 state count"'
        source = eq.read_text()
        if source.count(old) != 1:
            raise ValueError("Review register check")
        eq.write_text(source.replace(old, f'== {count}, "Unexpected pipeline state count"'))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=MODES)
    p.add_argument("out", type=Path)
    p.add_argument("--tree", action="store_true", help="Stage full git inputs for powered simulation or equivalence")
    args = p.parse_args()
    stage(args.mode, args.out.resolve(), args.tree)
