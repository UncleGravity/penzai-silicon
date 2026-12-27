"""Estimate traffic for two feed-forward pairs per Conformer layer.

Cycle counts assume a single row of 16 lanes at a time. They omit
Shohin’s second row and serve only as a serial scheduling baseline.
Serial RUN/WAIT at 25 MHz, INT8 inputs, K64 weight scales, FP32 readback.
No ping-pong, host stalls, Q4 zero skipping, nonlinearities or other ops.
This estimates the projection portion only, not WAV-to-decision latency.
"""

from collections import Counter


def _tile_cycles(m, n, k, bits, first):
    """Dense engine STATS fitted to the one-row schedule without competing traffic.

    For each of 1..4 panels and 1..16 rows, K64 reloads scales once per
    panel. K128 reloads them twice per row. Accumulation reads 16 prior
    outputs in 19 clocks. Q4 adds 43 clocks per K32 block.
    """
    panel = 11 + 166 * m if k == 64 else 335 * m
    if not first:
        panel += 19 * m
    if bits == 4:
        panel += 43 * (k // 32) * m
    return 1 + (n // 16) * panel


def _projection(frames, inputs, outputs, bits):
    # the runtime pack_dense_projection and AsicTiler with 16x64x128 tiles.
    k_pad = (inputs + 63) // 64 * 64
    n_pad = (outputs + 15) // 16 * 16
    total = Counter(macs=frames * inputs * outputs, padded_macs=frames * k_pad * n_pad)
    for i in range(0, frames, 16):
        m = min(16, frames - i)
        for j in range(0, n_pad, 64):
            n = min(64, n_pad - j)
            for b in range(0, k_pad, 128):
                k = min(128, k_pad - b)
                # Single K tile retains W/Sw across M chunks. If M also fits,
                # X/Sx can stay in Bank 2 for all output panels.
                writes = []
                if k_pad > 128 or i == 0:
                    writes.extend([n * k * bits // 8, 2 * n * (k // 64)])
                if k_pad > 128 or frames > 16 or j == 0:
                    writes.extend([m * k, 2 * m * (k // 32)])
                total["write_bytes"] += sum(writes)
                total["writes"] += len(writes)
                total["tiles"] += 1
                total["engine_cycles"] += _tile_cycles(m, n, k, bits, b == 0)
            total["read_bytes"] += 4 * m * n
            total["reads"] += 1
    return total


def estimate(frames, width=176, hidden=704, layers=11, bits=2):
    """Return FFN costs after subsampling, padding K to 64 and N to 16."""
    if any(type(x) is not int or x <= 0 for x in (frames, width, hidden, layers)):
        raise ValueError("frames, width, hidden and layers must be positive integers")
    if type(bits) is not int or bits not in (2, 4):
        raise ValueError("Choose 2 (ternary Q2) or 4 (signed Q4) weight bits")
    pair = _projection(frames, width, hidden, bits) + _projection(
        frames, hidden, width, bits
    )
    t = Counter({name: value * 2 * layers for name, value in pair.items()})

    # V3 headers, status and CRCs, summed across both directions. RUN + WAIT
    # use 88 wire bytes. One-time reset, INFO and STATS are excluded.
    t["wire_bytes"] = (
        t["write_bytes"]
        + t["read_bytes"]
        + 30 * t["writes"]
        + 25 * t["reads"]
        + 88 * t["tiles"]
    )
    # Gated Verilator endpoint steady-state transaction deltas.
    # RUN+WAIT takes 35 clocks beyond STATS engine time, including overlap.
    t["serial_cycles"] = (
        t["engine_cycles"]
        + 35 * t["tiles"]
        + t["write_bytes"] // 4
        + 29 * t["writes"]
        + t["read_bytes"]
        + 25 * t["reads"]
    )
    return {
        **t,
        "serial_ms": t["serial_cycles"] / 25_000,
        "engine_ms": t["engine_cycles"] / 25_000,
    }


if __name__ == "__main__":
    import argparse
    import json

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--frames", type=int, required=True, help="Encoder frames after subsampling"
    )
    p.add_argument("--width", type=int, default=176)
    p.add_argument(
        "--hidden", type=int, help="FFN expansion width (default 4 times width)"
    )
    p.add_argument("--layers", type=int, default=11)
    p.add_argument("--bits", choices=(2, 4), type=int, default=2)
    args = p.parse_args()
    if args.hidden is None:
        args.hidden = 4 * args.width
    try:
        cost = estimate(**vars(args))
    except ValueError as error:
        p.error(str(error))
    print(
        json.dumps(
            {"scope": "FFN projections only, single-row baseline at 25 MHz, no paired execution", **vars(args), **cost},
            indent=2,
        )
    )
