"""Repeatable Rev 3 transactions from randomized register and SRAM power-up states."""

import argparse
import json
import random
import subprocess
from collections import Counter
from pathlib import Path

from test_fp32_endpoint import (
    ROOT,
    WireScript,
    body_frame,
    build_sim,
    m,
    make_weights,
    queue_tile_check,
    status_frame,
    verify_output,
    wire,
)


def campaign(exe, seed, count):
    rng = random.Random(seed)
    sc = WireScript()
    totals = Counter()

    def check_reset():
        sc.v3_info()
        sc.send_words(m.proto_request(m.OP_STATS))
        # Only the DONE status is set. All counters, flags and the active bank clear.
        sc.expect_rx(status_frame(m.STATUS_ACCEPT) + body_frame(bytes([m.STATUS_DONE << 3]) + bytes(19)))

    check_reset()
    for i in range(count):
        sc.set_stalls(rng.choice((False, True)))
        case = rng.randrange(16)
        if case == 0 or i == 0:
            rows, cols, k = rng.randint(1, 3), rng.randint(1, 16), rng.choice(m.VALID_K)
            fmt, group = rng.choice(m.VALID_WFORMATS), rng.choice((m.WSCALE_K32, m.WSCALE_K64, m.WSCALE_K128))
            desc = m.FP32Descriptor(rows, cols, k, wformat=fmt, wbank=rng.randrange(2),
                                    wscale_group=group, act_mode=rng.choice(m.VALID_ACT_MODES))
            x = [[rng.randint(-128, 127) for _ in range(k)] for _ in range(rows)]
            w = make_weights(rng, fmt, k, cols)

            def scales(n, width):
                return [[m.f16_to_bits(rng.uniform(-0.25, 0.25)) for _ in range(width)] for _ in range(n)]

            queue_tile_check(sc, bytearray(m.PROFILE2_CAPACITY), x, w, scales(rows, k // 32),
                             scales(m.wscale_rows(k, group), cols), desc)
            totals[f"tile_format_{fmt}"] += 1
            continue

        size = 4 * rng.randint(2, 64)
        addr = rng.randrange(0, m.PROFILE2_CAPACITY - size + 1, 4)
        payload = rng.randbytes(size)
        if case == 1:
            sc.send_words(m.proto_request(m.OP_WRITE, addr, size)[:rng.randint(1, 3)])
            totals["partial_header"] += 1
        elif case == 2:
            sc.send_words(m.proto_request(m.OP_WRITE, addr, size))
            sc.expect_rx(status_frame(m.STATUS_ACCEPT))
            sc.send_words(wire.bytes_to_words(payload)[:rng.randint(1, size // 4)])
            totals["partial_write"] += 1
        elif case == 3:
            sc.write_mem(addr, payload)
            sc.send_words(m.proto_request(m.OP_READ, addr, size))
            sc.expect_rx(status_frame(m.STATUS_ACCEPT) + body_frame(payload)[:rng.randint(1, size + 3)])
            totals["partial_read"] += 1
        elif case == 4:
            sc.send_words(m.proto_request(m.OP_RUN, 0, 32))
            sc.expect_rx(status_frame(m.STATUS_ACCEPT))
            sc.send_words([rng.getrandbits(32) for _ in range(rng.randint(1, 8))])
            totals["partial_descriptor"] += 1
        elif case == 5:
            header = m.proto_request(m.OP_INFO)
            header[rng.randrange(4)] ^= 1 << rng.randrange(32)
            sc.send_words(header)
            sc.expect_rx(status_frame(m.STATUS_BAD_CRC))
            totals["bad_crc"] += 1
        else:
            sc.write_mem(addr, payload)
            sc.read_mem(addr, payload)
            totals["write_read"] += 1
            continue
        sc.reset()
        check_reset()

    # A fresh simulator per seed changes the power-up values, including
    # unreset storage. Preserve the exact failing script for diagnosis.
    cmd, rx = exe.parent / "cmd.bin", exe.parent / "rx.bin"
    cmd.write_bytes(sc.buf)
    subprocess.run([exe, cmd, rx, "+verilator+rand+reset+2", f"+verilator+seed+{seed}"],
                   check=True, timeout=60)
    verify_output(sc, rx.read_bytes())
    assert sum(totals.values()) == count
    totals["checked_bytes"] = len(sc.expected_rx)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/verification/phase1/random")
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--boots", type=int, default=32)
    parser.add_argument("--sequences", type=int, default=128)
    args = parser.parse_args()
    if min(args.boots, args.sequences, args.seed) < 1:
        parser.error("Use a positive seed, boot count and sequence count")
    summary = args.output / "fuzz.json"
    summary.unlink(missing_ok=True)
    exe = build_sim(args.output.resolve() / "verilator", phase_gates=True)
    totals = Counter()
    for seed in range(args.seed, args.seed + args.boots):
        print(f"Power-up seed {seed}", flush=True)
        totals.update(campaign(exe, seed, args.sequences))
    result = {"first_seed": args.seed, "boots": args.boots, "sequences_per_boot": args.sequences, "counts": totals}
    summary.write_text(json.dumps(result, indent=2) + "\n")
    print("PASS", result)


if __name__ == "__main__":
    main()
