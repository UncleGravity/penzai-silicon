# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual scaler and running sums over eight K32 updates per output."""

import os
import random
import sys
from pathlib import Path

from measure import HERE, LIB, analyze, checked, guard


def test(root, w, mode, bank=None):
    sys.path.insert(0, str(root))
    from model.fp32_matmul import update_fp32

    rows = (1, 2, 2, 4, 4)[mode]
    rng = random.Random(37)
    # Same four logical rows and FP16 scales, rearranged for each physical schedule.
    data = []
    sums = [0] * 64
    for block in range(8):
        # A mixed arithmetic stress sequence, not an ISA descriptor.
        q4 = block // 4
        dots = [0] * 64
        operands = []
        for _ in range(32):
            a = [rng.randint(-128, 127) for _ in range(4)]
            b = [rng.randint(-8, 7) if q4 else rng.randint(-1, 1) for _ in range(16)]
            for r, x in enumerate(a):
                for c, y in enumerate(b):
                    dots[16 * r + c] += x * y
            operands.append(
                (bytes(x & 255 for x in a), bytes(x & 255 for x in reversed(b)))
            )
        sx = [rng.randint(0x1400, 0x38FF) for _ in range(4)]
        sw = [rng.randint(0x1400, 0x38FF) for _ in range(16)]
        expected = []
        for i, dot in enumerate(dots):
            x, y = sx[i // 16], sw[i % 16]
            sums[i] = update_fp32(sums[i], dot, x, y)
            expected.append(f"{x:04x}{y:04x}{sums[i]:08x}\n")
        data.append((q4, operands, expected))
    name = w / "scale.txt"
    oracle = w / "oracle.hex"
    with name.open("w") as vectors, oracle.open("w") as refs:
        for start in range(0, 4, rows):
            for q4, operands, expected in data:
                for a, b in operands:
                    vectors.write(
                        f"{q4} {rows} {a[start : start + rows][::-1].hex()} {b.hex()}\n"
                    )
                refs.writelines(expected[start * 16 : (start + rows) * 16])
    exe = w / "scale.sim"
    sources = [HERE / "prior_bank.sv"]
    vcd = []
    if bank:
        guard(w)
        sources = [
            bank / "routed.v",
            Path(os.environ["PDK"]) / "libs.ref" / LIB / "verilog" / f"{LIB}.v",
        ]
        vcd = [f"+vcd={w / 'bank.vcd'}"]
    checked(
        [
            "iverilog",
            "-g2012",
            "-s",
            "tb",
            f"-Ptb.MODE={mode}",
            "-DCHECK_SCALE",
            *(["-DPRIOR_GATES"] if bank else []),
            "-o",
            exe,
            HERE / "tile_mac.sv",
            HERE / "tb_tile.sv",
            *sources,
            HERE / "check_scale.sv",
            root / "hardware/ip/accelerator/core/fp32_block_scaler.sv",
        ],
        w,
        w / "scale.compile",
    )
    checked(
        [
            "vvp",
            exe,
            f"+vectors={name}",
            f"+oracle={oracle}",
            f"+csv={w / 'scale.csv'}",
            *vcd,
        ],
        w,
        w / "scale.test",
    )

    if bank:
        trace = w / "bank.vcd"
        try:
            stats = analyze(root, bank, trace, w / "priors", prior=True)
            print(mode, "FP32 storage nJ", stats["energy_nj"], flush=True)
        finally:
            trace.unlink(missing_ok=True)


if __name__ == "__main__":
    import argparse

    from measure import DESIGNS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", choices=DESIGNS)
    parser.add_argument(
        "bank", type=Path, help="freshly extracted prior bank for this mode"
    )
    args = parser.parse_args()
    root = Path.cwd()
    os.environ["PDK"] = str(root / "artifacts/pdk-18519922/gf180mcuD")
    bank = args.bank.resolve()
    if not (bank / "routed.spef").is_file() or not __debug__:
        parser.error("Expected an extracted bank and Python assertions enabled")
    work = bank / args.design
    work.mkdir()
    test(root, work, DESIGNS.index(args.design), bank)
