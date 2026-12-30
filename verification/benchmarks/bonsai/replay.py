# SPDX-License-Identifier: Apache-2.0
"""Replay the seven Q2 projections from recorded Bonsai-2 block 3 inputs."""
import csv

import numpy as np

from verification.accord import OUT
from verification.accord.host.capture import build_host, paired_calls, tensor_input
from verification.accord.shohin.schedule import prepare_schedule, schedule
from verification.benchmarks.bonsai import PROJECTIONS, inputs
from verification.benchmarks.validate_fp32_models import index_gguf

LENGTHS = (1, 8, 16)


def main():
    model, reference = inputs(f"m{m}/{name}/input.f32le" for name in PROJECTIONS for m in LENGTHS)
    prepare_schedule()
    capture = build_host() / "capture"
    offset, index = index_gguf(model)
    folder = OUT / "bonsai"
    folder.mkdir(exist_ok=True)
    rows = []
    with model.open("rb") as source:
        for name in PROJECTIONS:
            (k, n), kind, start = index[f"blk.3.{name}.weight"]
            if kind != 42 or k % 64:
                raise SystemExit(f"Expected Q2_0 weights for {name}")
            source.seek(offset + start)
            data = source.read(n * (k // 64) * 18)
            for m in LENGTHS:
                x = np.fromfile(reference / f"m{m}" / name / "input.f32le", dtype="<f4").reshape(m, k)
                data += tensor_input(x)
            calls = paired_calls(capture, "seq", ("tensor", n, k, *LENGTHS), tensors=data)
            print(schedule(f"bonsai/{name}", "".join(r.trace for r in calls)), flush=True)
            for m, r in zip(LENGTHS, calls, strict=True):
                if not r.trace.startswith(f"PROJECT {m} {n} {k} 1 64\n"):
                    raise ValueError(f"Unexpected projection for {name}")
                rows.append((name, m, n, k, r.cycles, r.sent, r.received))

    with (folder / "results.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("projection", "m", "n", "k", "cycles", "sent", "received"))
        writer.writerows(rows)
    for m in LENGTHS:
        group = [r for r in rows if r[1] == m]
        ms = sum(r[4] for r in group) / 25000
        wire = sum(r[5] + r[6] for r in group)
        print(f"M={m:2} · seven projections · {ms:,.2f} ms at 25 MHz · {wire:,} wire bytes")
    total = sum(m * n for _, m, n, *_ in rows)
    print(f"{total:,} output words matched the K128 CPU reference on both transports.")


if __name__ == "__main__":
    main()
