# SPDX-License-Identifier: Apache-2.0
"""Dense, sparse, repeated and two-layer projection fixtures."""
import csv
import random
import subprocess

from .. import OUT
from ..core.report import run
from ..penzai.capture import HOST, pair, paired_calls
from ..shohin.schedule import LEAN, schedule
from . import controls


# (M, N, K, tileK). The middle pair exercises two partitions of identical inputs.
CASES = [(3, 64, 768, 256), (9, 128, 256, 256), (9, 67, 320, 256),
         (9, 67, 320, 128), (17, 65, 128, 128), (1, 1, 64, 64)]


# Reuse one GGUF packing and one live client across changes in row count.
# Each case also includes equal data at different coordinates and a silent call.
SERIES = [(65, 192, 192), (65, 704, 192), (65, 2048, 256)]
LENGTHS = [(1, 8, 16, 1), (16, 8, 1, 16)]


def sweep():
    rng = random.Random(803)
    for _ in range(64):
        yield (rng.choice([1, 2, 3, 7, 8, 9, 10, 15, 16, 17, 19]),
               rng.choice([1, 2, 3, 15, 16, 17, 30, 32, 33, 63, 64, 65, 67, 127, 128, 129]),
               rng.choice([64, 128, 192, 256, 320, 384, 448, 512, 576, 768, 1024]),
               rng.choice([64, 128, 192, 256]))


def sparse_cases(exe, mode, traces, inject):
    # The first two encodings share weights, scales and activations.
    common = [(1, 1, 64, 64), (9, 67, 320, 256), (17, 65, 192, 192), (8, 64, 704, 192)]
    tails = [(1, 1, 32, 32), (17, 65, 288, 192), (3, 17, 96, 64), (10, 63, 352, 256)]
    if inject:
        common.extend([(11, 257, 192, 192), (20, 129, 256, 256)])
        tails.extend([(9, 129, 256, 256), (21, 257, 192, 192)])

    def weights(text):
        return sum(int(line.split()[2]) for line in text.splitlines()
                   if line.startswith(("WRITE 0 ", "WRITE 4096 ")))

    for shape in common:
        dense, sparse = (pair(exe, mode, (*shape, fmt)).trace for fmt in ("sparse", "sherry"))
        traces.extend((dense, sparse))
        # Count padded weight data only. All other transfers have the same dimensions.
        if 8 * weights(sparse) != 5 * weights(dense):
            raise SystemExit(f"Wrong Sherry payload size for {shape}")
    if inject and mode == "seq":
        example = traces[-1]
        schedule("sherry-as-q2", example.replace(" 2 64\n", " 1 64\n", 1), "bad weight tile")
        wrong = example.replace("RUN 1284 ", "RUN 772 ", 1)
        if example == wrong:
            raise SystemExit("Missing Sherry control descriptor")
        schedule("sherry-flags", wrong, "RUN differs")
    for shape in tails:
        traces.append(pair(exe, mode, (*shape, "sherry32")).trace)
    return 2 * sum(m*n for m, n, _, _ in common) + sum(m*n for m, n, _, _ in tails)


def chains(exe, inject):
    shapes = [(6, 32, 192), (16, 64, 128), (1, 32, 64), (8, 64, 256)]
    if inject:
        shapes = [(m, n, k) for k in range(64, 257, 64) for n in (32, 64)
                  for m in range(1, min(16, 2048 // k) + 1)]
    traces = []
    with (OUT / "chain.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["m", "n", "k", "host_bytes", "resident_bytes", "host_cycles", "resident_cycles"])
        for shape in shapes:
            result = subprocess.run([exe, *map(str, shape)], text=True, capture_output=True, timeout=30)
            if result.returncode:
                raise SystemExit(f"Chain {shape} failed: {result.stderr}")
            traces.append(result.stdout)
            stats = dict(line.split("=") for line in result.stderr.splitlines())
            host, resident = [int(stats[f"{p}_sent"]) + int(stats[f"{p}_received"]) for p in ("host", "resident")]
            m, n, k = shape
            headers = [line for line in result.stdout.splitlines() if line.startswith("CHAIN ")]
            if headers != [f"CHAIN {m} {n} {k} 0 {host}", f"CHAIN {m} {n} {k} 1 {resident}"]:
                raise SystemExit(f"Wrong chain pair for {shape}")
            if host - resident != 324 * m + 85:
                raise SystemExit(f"Unexpected transfer savings for {shape}")
            writer.writerow([*shape, host, resident, stats["host_cycles"], stats["resident_cycles"]])
    (OUT / "chain.trace").write_text("".join(traces))
    cmd = [*LEAN, "--run", "Chain.lean"]
    run(OUT, "chain", [*cmd, "chain.trace"], expect=f"{2*len(shapes)} chain traces checked")
    if inject:
        run(OUT, "corrupt", [exe, "6", "32", "192", "corrupt"], code=1, expect="bank 2 activation bytes")
        for name, old, new in (("early-layer", "WAIT\n", ""),
                               ("overwrite", "WAIT\nWRITE 4096", "WAIT\nWRITE 8192"),
                               ("no-requant", "RUN 197892", "RUN 66820")):
            path = OUT / (name + ".trace")
            path.write_text(traces[0].replace(old, new, 1))
            run(OUT, name, [*cmd, path.name], code=1, expect="expected ")
    print(f"{len(shapes)} two-layer cases matched at the hidden bytes, scales and final FP32 words.", flush=True)


def quick():
    # One multi-slice projection with a tail and one sparse projection.
    dense = pair(HOST / "capture", "seq", (9, 67, 320, 192))
    sparse = pair(HOST / "capture", "seq", (3, 17, 96, 64, "sherry32"))
    print(schedule("quick", dense.trace + sparse.trace), flush=True)


def replay(inject):
    cases = CASES + (list(sweep()) if inject else [])
    for mode in ("seq", "overlap"):
        traces = []
        for shape in cases:
            result = pair(HOST / "capture", mode, shape)
            if shape in CASES:
                print(f"{mode} {shape}: {result.cycles} cycles")
            traces.append(result.trace)
        for test, expected in (("unit", 2), ("rounded", 1)):
            traces.append(pair(HOST / "capture", mode, [test], value=expected).trace)
        exact = sum(m*n for m,n,_,_ in cases) + 2
        for n, k, depth in SERIES:
            for lengths in LENGTHS:
                calls = paired_calls(HOST / "capture", mode, ("series", n, k, *lengths))
                text = "".join(call.trace for call in calls)
                starts = [line for line in text.splitlines() if line.startswith("PROJECT ")]
                if starts != [f"PROJECT {m} {n} {k} 1 64" for m in lengths] or not text.splitlines()[1].endswith(f" 0 {depth}"):
                    raise SystemExit(f"Unexpected production packing for {n} × {k}, {lengths}")
                traces.append(text)
                exact += n * sum(lengths)
        exact += sparse_cases(HOST / "capture", mode, traces, inject)
        # Exercise the speech replay path with a negative dot product and a zero.
        raw = bytes([255, 1] + [0] * 62) + bytes([3] + [0] * 63) + bytes(64)
        answers = (-3).to_bytes(4, "little", signed=True) + bytes(4)
        recorded = pair(HOST / "capture", mode, ("raw", 1, 64, 2), tensors=raw + answers)
        if recorded != pair(HOST / "capture", mode, (2, 1, 64, 64)):
            raise SystemExit("Synthetic and recorded schedules have different commands or cost")
        traces.append(recorded.trace)
        exact += 2
        summary = schedule(mode, "".join(traces), allow_overlap=mode == "overlap")
        if mode == "overlap":
            schedule("unrequested-overlap", traces[0], "wait-first violation")
        print(f"{summary}, {exact} exact outputs", flush=True)
        if mode == "seq" and inject:
            controls.schedules(CASES[0], traces[0])
