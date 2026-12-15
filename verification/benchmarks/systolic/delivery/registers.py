# SPDX-License-Identifier: Apache-2.0
"""Reconstruct scaler clock charge from the powered trace and the mapped register sinks."""

import re
from functools import lru_cache
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

import numpy as np
from core import BASE, LAYOUT, OUT, PDK, ir, power_activity, power_registers, read


@lru_cache
def pulses(rise, fall):
    with TemporaryDirectory(dir=OUT) as tmp:
        w = power_registers.characterize(Path(tmp), rise, fall, PDK)
    return (w["p0"] + w["phigh"]) / 2, w["palt"]


def written_words(vcd, words):
    head, raw = vcd.read_bytes().split(b"#0\n$dumpvars\n", 1)
    leaves = power_activity.clock_tree(head)[-1]
    code = {leaves[name][1]: word for name, word in words.items()}
    assert len(code) == 1024
    changed = [set() for _ in range(5)]
    for event in raw.split(b"\n$end\n", 1)[1].removeprefix(b"#").split(b"\n#"):
        stamp, _, values = event.partition(b"\n")
        for line in values.splitlines():
            if line[1:] in code:
                changed[int(stamp) // 40000].add(code[line[1:]])
    assert all(len(row) == 1 for row in changed)
    return [next(iter(row)) for row in changed]


@lru_cache
def clock_pulses(case):
    root = BASE / case
    vcd = root / "high-activity.vcd"
    report = read(root / "transient-ir-report.json")
    static, alt = pulses(*report["registers"]["ramp_ns"])
    trace = power_activity.measure_clocks(vcd)
    sinks = {name for name, domain in trace["registers"].items() if domain == "_46429_"}
    text = (LAYOUT / "chip_top.pnl.v").read_text()
    cells = dict(re.findall(r"__dfxtp_2 (\S+) ([^;]+);", text))
    assert len(sinks) == 1678 and sinks <= cells.keys()
    words = {}
    for name in sinks:
        m = re.search(r"\.scale\.(prior|partner)\[(\d+)\]\[\d+\]", cells[name])
        if m:
            words[name] = int(m[2]) + 16 * (m[1] == "partner")
    assert len(words) == 1024 and len(set(words.values())) == 32
    active = written_words(vcd, words)
    times, _ = ir.power_edges._arrivals((root / "busy-edges.log").read_text())
    ref = median(times[name + "/CLK", "link ^", b"1"] for name in trace["registers"])
    total = np.zeros(8000)
    by_word = np.zeros((32, 8000))
    for name in sorted(sinks):
        frac = trace["toggles"][name]
        for i, (edge, level) in enumerate([("link ^", b"1"), ("link v", b"0")]):
            t = times[name + "/CLK", edge, level] - ref - 23 * i
            offset = round(t * 200)
            idx = slice(4400, 8000) if i else slice(0, 4400)
            dst = (np.arange(idx.start, idx.stop) + offset) % 8000
            total[dst] += (1 - frac) * static[idx] + frac * alt[idx]
            if name in words:
                by_word[words[name], dst] += static[idx]
    scale = report["core_current_scale"]
    return scale * total, scale * by_word, active


def gated(case, groups, original):
    full, words, active = clock_pulses(case)
    np.testing.assert_allclose(original.reshape(5, -1), np.tile(full, (5, 1)), atol=1e-9, rtol=1e-7)
    # Pre-enable the block containing the written word. Preserve all switching
    # charge, the existing tree and the remaining register clocks.
    blocks = words.reshape(groups, 32 // groups, -1).sum(1)
    remove = blocks.sum(0) - blocks[np.asarray(active) // (32 // groups)]
    return original - remove.ravel()
