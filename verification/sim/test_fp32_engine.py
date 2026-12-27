# SPDX-License-Identifier: Apache-2.0
"""Exercise the paired engine at its SRAM interface, including revoked grants."""

import argparse
import itertools
import random
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def cases(m):
    for fmt, blocks, first, group in itertools.product(
        m.VALID_WFORMATS, range(1, 9), (False, True), range(3)
    ):
        rows = 2 + (blocks + group) % 5
        n = (16, 17, 32, 47, 64)[(fmt + blocks + group) % 5]
        if (
            fmt == m.WFORMAT_Q8_0
            and blocks * ((n + 15) // 16) > 8
            or fmt == m.WFORMAT_Q4_0
            and blocks * ((n + 15) // 16) > 16
            or group == m.WSCALE_K32
            and blocks * n > 256
        ):
            n = 16
        yield m.FP32Descriptor(rows, n, 32 * blocks, first, fmt, group, blocks % 2), 0
    # Wide row strides, maximum Bank 3 address, and the postprocessing path.
    for act, first in itertools.product(m.VALID_ACT_MODES, (False, True)):
        yield (
            m.FP32Descriptor(16, 64, 128, first, act_mode=act, requant_to_bank2=True),
            0,
        )
    # Small asymmetric panels and paired-row tails across both weight banks.
    rng = random.Random(0x5232)
    for fmt in m.VALID_WFORMATS:
        for n in (1, 2, 3, 7, 15, 18, 29, 31, 33, 49, 63):
            k = 32 * rng.randint(1, min(4, 8 // ((n + 15) // 16)))
            yield (
                m.FP32Descriptor(
                    rng.choice((1, 2, 3, 5)),
                    n,
                    k,
                    bool(n & 1),
                    fmt,
                    rng.randrange(3),
                    rng.randrange(2),
                    rng.choice(m.VALID_ACT_MODES),
                ),
                0,
            )
    for failure in range(1, 7):
        yield m.FP32Descriptor(2, 16, 96, False), failure


def write_vectors(root, path):
    sys.path.insert(0, str(root))
    from verification.reference import fp32_matmul as m
    from verification.sim.test_fp32_endpoint import make_weights

    rng = random.Random(803)
    jobs = list(cases(m))
    with path.open("w") as f:
        print(len(jobs), file=f)
        for d, fault in jobs:
            ram = bytearray(rng.randbytes(m.PROFILE2_CAPACITY))

            def put(addr, data, ram=ram):
                ram[addr : addr + len(data)] = data

            def scales(rows, cols):
                return m.pack_fp16_scales(
                    [
                        [m.f16_to_bits(rng.uniform(-1, 1)) for _ in range(cols)]
                        for _ in range(rows)
                    ]
                )

            x = [
                [
                    rng.choice([0, 0, -128, 127, rng.randrange(-128, 128)])
                    for _ in range(d.k)
                ]
                for _ in range(d.m)
            ]
            put(
                d.wbank * 4096,
                m.pack_weights(make_weights(rng, d.wformat, d.k, d.n), d.wformat),
            )
            put(m.X_BASE, m.pack_inputs_int8(x))
            put(m.SX_BASE, scales(d.m, d.k // 32))
            put(m.SW_BASE, scales(m.wscale_rows(d.k, d.wscale_group), d.n))
            for i in range(d.m * d.n):
                struct.pack_into("<f", ram, m.Y_BASE + 4 * i, rng.uniform(-32, 32))
            if fault in (1, 2, 3, 4):
                # Exercise both ends of each FP32 row, including the second row.
                off = (0, 15, 16, 31)[fault - 1]
                struct.pack_into("<I", ram, m.Y_BASE + 4 * off, 0x7FC00000)
            if fault in (5, 6):
                struct.pack_into(
                    "<H", ram, m.SX_BASE + (4 if fault == 5 else 10), 0x7C00
                )
            desc = d.encode_words()
            print(f"{desc[1]:08x}{desc[0]:08x}", int(bool(fault)), file=f)

            def emit(ram=ram):
                print(
                    " ".join(f"{v:08x}" for (v,) in struct.iter_unpack("<I", ram)),
                    file=f,
                )

            emit()
            try:
                m.execute_tile(ram, d)
            except m.ScaleFault:
                if not fault:
                    raise
            else:
                if fault:
                    raise ValueError("Missing fault in reference")
                emit()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, nargs="+", default=[803], help="Verilator grant-stall seeds")
    args = ap.parse_args()
    with TemporaryDirectory(prefix="shohin-engine-") as out:
        run_engine(Path(__file__).resolve().parents[2], Path(out), args.seeds)


def run_engine(root, out, seeds):
    core = root / "hardware/ip/accelerator/core"
    write_vectors(root, out / "vectors.txt")
    subprocess.run(
        [
            "verilator",
            "--binary",
            "--timing",
            "--top-module",
            "test_fp32_engine",
            "-j",
            "3",
            "-DSYNCHRONOUS_STATE_RESET",
            "-DFP32_PHASE_GATES",
            "--assert",
            "-DCHECK_ACC_GATES",
            "-Wno-TIMESCALEMOD",
            Path(__file__).resolve().with_suffix(".sv"),
            *(
                core / (name + ".sv")
                for name in (
                    "fp32_matmul_engine",
                    "fp32_block_scaler",
                    "fp32_epilogue",
                    "fp32_weight_unpack",
                )
            ),
        ],
        cwd=out,
        check=True,
    )
    for seed in seeds:
        print(f"SRAM stall seed {seed}", flush=True)
        subprocess.run(
            [out / "obj_dir/Vtest_fp32_engine", f"+verilator+seed+{seed}"],
            cwd=out, check=True, timeout=120,
        )


if __name__ == "__main__":
    main()
