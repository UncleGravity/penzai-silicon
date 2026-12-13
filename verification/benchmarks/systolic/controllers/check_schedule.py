# SPDX-License-Identifier: Apache-2.0
"""Check the no-stall schedule against RTL, then count every speech activation."""

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from measure import DESIGNS
from row_score import HZ, records

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from stimuli import speech


def clocks(mode, x, q4):
    """MAC clocks for batches of [live rows, 32 terms], including fill and flush."""
    live = x.shape[1]
    mesh = mode in ("systolic", "mesh")
    physical = {"baseline": 1, "alternate": 1, "systolic": 2, "wide": 2, "mesh": 4}[
        mode
    ]
    turns = 2 if mesh or live > physical else 1
    steps = np.full((len(x), 32), turns, np.int64)
    if q4:
        first = np.any(x[:, :physical] != 0, axis=1)
        steps += first
        if turns == 2:
            steps += first if mesh else np.any(x[:, physical:] != 0, axis=1)
    # Request one X word per row at the start of each four-term group.
    # The next W word waits until its slot is released by the previous user.
    slots = 2 if q4 else 4
    release = [0] * slots
    request = end = 0
    for k in range(32):
        request = (
            np.maximum(request + 1 + (live if k % 4 == 0 else 0), release[k % slots])
            + q4
        )
        # Three edges to return, one more before use. Q4 needs two words.
        release[k % slots] = np.maximum(request + 4, end)
        end = release[k % slots] + steps[:, k]
    return end + (physical + 6 if mesh else 0)


def count(layers, mode):
    rows = (1, 2, 2, 4, 4)[DESIGNS.index(mode)]
    groups = defaultdict(list)
    for bits, x, w in layers:
        for i in range(0, len(x), rows):
            part = x[i : i + rows].reshape(-1, x.shape[1] // 32, 32).swapaxes(0, 1)
            groups[bits, part.shape[1], len(w) // 16].append(part)
    cycles = 0
    for (bits, _, panels), terms in groups.items():
        # Ternary takes one step per term for every possible input value.
        if bits == 2:
            cycles += clocks(mode, terms[0][:1], 0)[0] * sum(map(len, terms)) * panels
        else:
            assert bits == 4
            cycles += clocks(mode, np.concatenate(terms), 1).sum() * panels
    return int(cycles)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("logs", "vectors", "audio"):
        p.add_argument("--" + name, required=True, type=Path)
    a = p.parse_args()
    release = {
        r["workload"]: r
        for r in records(Path(__file__).with_name("release_cycles.csv"))
    }
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["workload", "variant", "mac", "matched_s"])
    checked = 0
    for folder in ("rtl", "more"):
        for file in sorted((a.vectors / folder).glob("*.txt")):
            data = np.array(
                [
                    list(bytes.fromhex(line.split()[2])[::-1])
                    for line in file.read_text().splitlines()
                ]
            ).reshape(-1, 32, 4)
            for mode in DESIGNS:
                for r in records(a.logs / mode / (file.stem + ".csv")):
                    i = r["offset"]
                    x = data[r["group"], :, i : i + r["rows"]].T[None]
                    assert clocks(mode, x, r["q4"])[0] == r["mac"], (file, mode, r)
                    checked += 1
            if file.stem.startswith("bonsai"):
                continue
            arm, _, suffix = file.stem.partition("-")
            layers = list(speech(a.audio, arm, suffix or "ls_dev_clean-203"))
            for mode in DESIGNS:
                mac = count(layers, mode)
                if mode == "baseline":
                    anchor = mac
                out.writerow(
                    [
                        file.stem,
                        mode,
                        mac,
                        (release[file.stem]["clocks"] + mac - anchor) / HZ,
                    ]
                )
    if not checked:
        p.error("No RTL jobs found")
    print(f"Checked {checked} jobs against RTL", file=sys.stderr)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Keep Python assertions enabled")
    main()
