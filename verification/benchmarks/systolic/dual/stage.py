# SPDX-License-Identifier: Apache-2.0
"""Make an isolated Shohin tree with two independent banks of sixteen lanes."""

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RTL = Path("hardware/ip/accelerator/core/fp32_matmul_engine.sv")
ENGINES = {
    "sync": "3303f1ce2be73705a2f48da67a1c808b0083ce5e67725b98b921c427e59453cc",
    "phased": "a03bcbf4268bde53163162b582cc50167b1628647546d78a611f4cc447c39eb7",
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=ENGINES)
    p.add_argument("out", type=Path, help="New scratch directory")
    args = p.parse_args()
    out = args.out.resolve()
    subprocess.run(
        [sys.executable, HERE.parent / "paired/stage.py", "streamed", out],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    for variant, sha in ENGINES.items():
        # Apply only to the scratch engine, checking the exact output of each step.
        subprocess.run(
            ["patch", "-s", "-F", "0", str(out / RTL), "-i", HERE / f"{variant}.patch"],
            check=True,
            cwd=out,
        )
        if hashlib.sha256((out / RTL).read_bytes()).hexdigest() != sha:
            raise ValueError(f"Unexpected {variant} RTL")
        if variant == args.mode:
            break
    if args.mode == "phased":
        # Operand capture and falling-edge control add 77 synthesized bits.
        check = out / "verification/formal/profile2_equivalence.py"
        text = check.read_text()
        count = '== 4813, "Unexpected V2 state count"'
        if text.count(count) != 1:
            raise ValueError("Expected the V2 register check")
        check.write_text(
            text.replace(count, '== 4890, "Unexpected phased state count"')
        )
    print(out / RTL)


if __name__ == "__main__":
    main()
