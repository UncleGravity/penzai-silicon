# SPDX-License-Identifier: Apache-2.0
"""Build a scratch source tree for one of the two paired-row experiments."""

import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
RTL = Path("hardware/ip/accelerator/core/fp32_matmul_engine.sv")
DIGESTS = {
    "streamed": "a580541c8dcd697f727feca380506f644ab25d51cdea6b7bd44b1b086981e3e5",
    "cached": "0e44ed9379ab0cfc879b00c7b1a95f6b2022f2bc6d5eb90218366be8c6707dac",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=DIGESTS)
    parser.add_argument(
        "out", type=Path, help="New directory, preferably outside the checkout"
    )
    parser.add_argument(
        "--root", type=Path, default=Path.cwd(), help="Silicon checkout"
    )
    args = parser.parse_args()
    out, root = args.out.resolve(), args.root.resolve()
    if not (root / RTL).is_file():
        parser.error("run from the silicon root or set --root")
    files = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "hardware",
            "verification",
            "docs",
            "model",
            "Makefile",
        ],
        cwd=root,
    )
    out.mkdir(parents=True, exist_ok=False)
    for name in os.fsdecode(files).split("\0"):
        if not name or name.startswith("verification/benchmarks/systolic/"):
            continue
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, out / name)
    subprocess.run(
        ["git", "apply", "--no-index", HERE / "paired.patch"],
        cwd=out,
        env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(out.parent)),
        check=True,
    )
    if args.variant == "streamed":
        shutil.copytree(HERE / "proof", out / "proof")
    engine = out / RTL
    if args.variant == "cached":
        engine.write_text(
            engine.read_text().replace("bit OVERLAP = 1'b1", "bit OVERLAP = 1'b0")
        )
    if hashlib.sha256(engine.read_bytes()).hexdigest() != DIGESTS[args.variant]:
        raise ValueError(f"{engine} differs from the benchmarked design")
    # Keep the release checker's exact state count, adjusted for the selected netlist.
    eq = out / "verification/formal/profile2_equivalence.py"
    old = '== 4437, "Unexpected Lean state count"'
    count = {"streamed": 4813, "cached": 5325}[args.variant]
    text = eq.read_text()
    if text.count(old) != 1:
        raise ValueError("Expected the pinned release register check")
    eq.write_text(text.replace(old, f'== {count}, "Unexpected paired state count"'))
    print(engine)


if __name__ == "__main__":
    main()
