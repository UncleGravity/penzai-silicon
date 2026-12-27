# SPDX-License-Identifier: Apache-2.0
"""Compare Q2 and Sherry tile depths on the runtime and Shohin's Verilated endpoint."""
import argparse
import csv
from typing import NamedTuple

from verification.accord import OUT
from verification.accord.core.report import run
from verification.accord.host.capture import build_host, pair
from verification.accord.shohin.schedule import prepare_schedule, schedule_command


class Candidate(NamedTuple):
    mode: str
    encoding: str
    tile_k: int
    jobs: int
    cycles: int
    wire_bytes: int
    sent: int
    received: int
    weights: int
    activations: int
    scales: int
    outputs: int


def measure(mode, encoding, tile_k, replay):
    # Split SRAM payloads by destination. The transport counts all framed bytes.
    w = x = scales = y = jobs = 0
    for line in replay.trace.splitlines():
        fields = line.split()
        if fields[0] == "RUN":
            jobs += 1
        elif fields[0] == "READ":
            y += int(fields[2])
        elif fields[0] == "WRITE":
            addr, size = map(int, fields[1:3])
            if addr < 8192:
                w += size
            elif addr == 8192:
                x += size
            else:
                scales += size
    return Candidate(mode, encoding, tile_k, jobs, replay.cycles, replay.wire_bytes,
                     replay.sent, replay.received, w, x, scales, y)


def search(host, shape, mode, folder, sherry):
    m, n, k = shape
    rows, paths = [], []
    variants = (("q2", 1, "sparse"), ("sherry", 2, "sherry")) if sherry else (("q2", 1, ""),)
    # Limits greater than the full K produce exactly the same partition.
    for depth in range(64, min(k, 256) + 1, 64):
        for encoding, fmt, fixture in variants:
            args = (*shape, depth, fixture) if fixture else (*shape, depth)
            replay = pair(host / "capture", mode, args)
            if not replay.trace.startswith(f"PROJECT {m} {n} {k} {fmt} 64\n"):
                raise SystemExit(f"Wrong projection captured for {shape}, K limit {depth}")
            path = folder / f"{mode}-{encoding}-{depth}.trace"
            path.write_text(replay.trace)
            paths.append(path.relative_to(OUT))
            rows.append(measure(mode, encoding, depth, replay))

    label = str((folder / mode).relative_to(OUT))
    cmd = schedule_command(*paths, allow_overlap=mode == "overlap")
    report = run(OUT, label, cmd)
    for path, row in zip(paths, rows):
        if not any(line.startswith(f"{path}: {row.jobs} jobs, ") for line in report.stdout.splitlines()):
            raise SystemExit(f"Unexpected schedule in {path}")
    return sorted(rows, key=lambda r: (r.cycles, r.wire_bytes, r.tile_k != 128, r.tile_k))


def compare(host, shape, overlap, sherry):
    folder = OUT / "search" / "x".join(map(str, shape))
    if sherry:
        folder /= "sherry"
    folder.mkdir(parents=True, exist_ok=True)
    groups = [search(host, shape, "seq", folder, sherry)]
    if overlap:
        groups.append(search(host, shape, "overlap", folder, sherry))
    baseline = next(r for r in groups[0] if r.encoding == "q2" and r.tile_k == min(128, shape[2]))
    print(f"\nM × N × K = {' × '.join(map(str, shape))}  (25 MHz, stats off)")
    with (folder / "results.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["m", "n", "k", *Candidate._fields, "ms_25mhz"])
        for rows in groups:
            title = "Wait first" if rows[0].mode == "seq" else "Overlap (simulation only)"
            print(f"{title} · change vs wait-first Q2 K{baseline.tile_k}")
            print(" format  tileK   jobs      cycles         ms    wire bytes    time change")
            for r in rows:
                ms = r.cycles / 25000
                writer.writerow([*shape, *r, ms])
                print(f" {r.encoding:7}{r.tile_k:6} {r.jobs:6} {r.cycles:11,} {ms:10.4f} {r.wire_bytes:13,}"
                      f" {r.cycles / baseline.cycles - 1:+13.2%}")
            fastest = rows[0]
            lightest = min(rows, key=lambda r: (r.wire_bytes, r.cycles))
            if lightest != fastest:
                print(f"{lightest.encoding} K{lightest.tile_k} saves "
                      f"{fastest.wire_bytes - lightest.wire_bytes:,} bytes vs fastest "
                      f"at +{(lightest.cycles - fastest.cycles) / 25000:.4f} ms")
    print(folder / "results.csv", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shape", nargs=3, type=int, action="append", required=True,
                        metavar=("M", "N", "K"), help="repeat for multiple projections")
    parser.add_argument("--sherry", action="store_true", help="use the same 3:4 matrix in both Q2 and Sherry")
    parser.add_argument("--overlap", action="store_true", help="also measure experimental overlap separately")
    args = parser.parse_args()
    for shape in args.shape:
        if not all(1 <= d <= 4096 for d in shape) or shape[2] % 64:
            parser.error("Dimensions must be 1..4096 and K must be a multiple of 64.")
    prepare_schedule()
    host = build_host()
    for shape in args.shape:
        compare(host, shape, args.overlap, args.sherry)


if __name__ == "__main__":
    main()
