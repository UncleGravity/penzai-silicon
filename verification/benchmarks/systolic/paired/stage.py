# SPDX-License-Identifier: Apache-2.0
"""Build a scratch source tree for one of the two paired-row experiments."""

import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

RTL = Path("hardware/ip/accelerator/core/fp32_matmul_engine.sv")
DIGESTS = {
    "streamed": "a580541c8dcd697f727feca380506f644ab25d51cdea6b7bd44b1b086981e3e5",
    "cached": "0e44ed9379ab0cfc879b00c7b1a95f6b2022f2bc6d5eb90218366be8c6707dac",
}


def release_engine(root):
    """Read the original one-row engine from the immutable comparison revision."""
    src = subprocess.check_output(
        ["git", "show", f"d52d4109961c7e402c8087d9a7bc0c0483e1904b:{RTL}"], cwd=root
    )
    if hashlib.sha256(src).hexdigest() != "31aaca33bdea5180ee93881289399dab41ee51ff08a4a96f6ebcb1b35edf340e":
        raise ValueError("Unexpected release engine")
    return src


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
    engine = out / RTL
    if args.variant == "cached":
        engine.write_text(
            engine.read_text().replace("bit OVERLAP = 1'b1", "bit OVERLAP = 1'b0")
        )
    if hashlib.sha256(engine.read_bytes()).hexdigest() != DIGESTS[args.variant]:
        raise ValueError(f"{engine} differs from the benchmarked design")
    if args.variant == "cached":
        eq = out / "verification/formal/profile2_equivalence.py"
        old = '== 4813, "Unexpected V2 state count"'
        text = eq.read_text()
        if text.count(old) != 1:
            raise ValueError("Expected the V2 register check")
        eq.write_text(text.replace(old, '== 5325, "Unexpected cached state count"'))
    print(engine)


if __name__ == "__main__":
    main()
