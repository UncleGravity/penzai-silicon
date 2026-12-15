# SPDX-License-Identifier: Apache-2.0
"""Read the small Guard archive without rebuilding or touching the routed candidate."""

import os
from contextlib import contextmanager
from functools import lru_cache
from unittest.mock import patch

import rail_fixture
import return_paths
import return_window
import supply
from core import BASE, LAYOUT, OUT, ROOT, digest, read, write

WRITE = "q8-step_b1-write-fp"
READ = "q8-readback"
ARCH = LAYOUT.parent
POWER = ARCH / "power"


@lru_cache
def manifest():
    index = ARCH / "SHA256SUMS"
    assert digest(index) == "506d2f869d75a0ab0b360fb206e05b8814d48426f855513935ff2e887aea65be"
    return {name: sha for sha, name in (line.split("  ", 1) for line in index.read_text().splitlines())}


def checked(path):
    expected = manifest()[str(path.relative_to(ARCH))]
    assert digest(path) == expected, path
    return expected


def prepare():
    """Stage hash-checked captures and response matrices in a new POWER_OUT."""
    assert OUT != POWER and not OUT.is_relative_to(ARCH)
    BASE.mkdir(exist_ok=True)
    for case in (WRITE, READ):
        src = POWER / "captures" / case
        (BASE / case).symlink_to(src)
        folder = OUT / case
        folder.mkdir()
        paths = [
            LAYOUT / "chip_top.pnl.v",
            LAYOUT / "chip_top.def",
            LAYOUT / "phase-gates/phase-gates.json",
            POWER / "calibration/runs/trim-min/events.json",
            POWER / READ / "return-paths.json",
            *src.iterdir(),
            *(POWER / case).glob("*.npz"),
        ]
        hashes = {os.path.relpath(p, ROOT): checked(p) for p in paths}
        for f in (POWER / case).glob("*.npz"):
            (folder / f.name).symlink_to(f)
        write(folder / "inputs.json", hashes)
    # The archived rail summaries omit the raw per-bit current templates.
    for dc, io in [(3.42877, 3.2835), (3.46323, 3.3165)]:
        for wire in ("short-low", "short-high"):
            with patch.dict(rail_fixture.VOLTAGE, {wire: dc}):
                for bit in return_window.BITS:
                    return_window.pulse(bit, wire, io)


def paths(case, bus, _):
    assert case == READ
    rec = read(POWER / case / "return-paths.json")
    assert rec["trace"] == digest(BASE / case / "high-activity.vcd")
    assert rec["netlist"] == digest(LAYOUT / "chip_top.pnl.v")
    return {int(i): r for i, r in rec["corners"]["min"]["offset_ramp_ns"].items()}


@lru_cache
def read_events(case):
    # The retained VCD is the five-cycle window, not the full busy trace.
    # Confirm the held CRC, return sequence, reset, bit launches and pad clocks.
    assert case == READ
    import re

    data = (BASE / case / "high-activity.vcd").read_bytes()
    assert b"$comment rail replay origin +8000ps" in data
    assert b"$var wire 46 & bidir_PAD [45:0]" in data and b"$var wire 1 ' clk_PAD" in data
    clk, bus = [], []
    for stamp, word, edge in re.findall(rb"(?m)^(?:#(\d+)|b([01zx]+) &|([01])')$", data):
        if stamp:
            t = int(stamp) / 1000
        elif word:
            assert len(word) == 46 and word[:6] == b"z11z10" and int(word[-32:], 2) == 0x53865AB9
            bus.append((t, int(word[-42:-32], 2)))
        elif t:
            clk.append((t, 32, "rise" if edge == b"1" else "fall"))
    assert clk == [(t + 40 * i, 32, e) for i in range(5) for t, e in [(10, "rise"), (33, "fall")]]
    assert bus == [(0, 512), (92, 767), (132, 512)]
    return_paths.verify_trace(case, bus)
    return clk, bus


def write_events(case):
    assert case == WRITE
    return read(POWER / "calibration/runs/trim-min/events.json")


@contextmanager
def fixture():
    if not __debug__ or not os.environ.get("POWER_OUT"):
        raise RuntimeError("Set POWER_OUT and keep assertions enabled")
    supply.verify_models()
    supply.calibration()
    with (
        patch.object(return_window, "events", read_events),
        patch.object(return_paths, "paths", paths),
        patch.object(supply, "current_events", write_events),
    ):
        yield
