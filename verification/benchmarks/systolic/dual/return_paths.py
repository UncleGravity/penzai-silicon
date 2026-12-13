# SPDX-License-Identifier: Apache-2.0
"""Isolate the eight registered data paths during a reset-free readback."""
import re
from functools import lru_cache
from itertools import pairwise

import supply
from core import BASE, LAYOUT, OUT, digest, write

DIRECT = (1, 2, 3, 7)
DELAYED = (0, 4, 5, 6)
MODES = ("ff-data", "ff-grouped")
NET = r"\i_chip_core.matrix_fp32.controller.c2h_data_reg"


@lru_cache
def registers():
    # Match the actual routed Q connection, independent of synthesis numbering.
    ports = re.findall(
        r"(?m)^ \w+ (\w+) \([^;]*?\.Q\(" + re.escape(NET) + r"\[(\d)\] \)\);",
        (LAYOUT / "chip_top.pnl.v").read_text(),
    )
    assert len(ports) == len({reg for reg, _ in ports}) == 8
    return dict(sorted((int(bit), reg) for reg, bit in ports))


def verify_trace(case, bus):
    text = (BASE / case / "high-activity.vcd").read_text()
    ids = {name: k for k, name in re.findall(r"(?m)^\$var wire 1 (\S+) (\S+) \$end$", text)}
    # The gate model launches the byte 1 ns before it appears on the pad.
    wanted = {ids[key]: [(0, "1")] for key in ("rst_n_PAD", r"\i_chip_core.core_rst_n")}
    assert all(word >> 8 == 2 for _, word in bus)
    for bit in range(8):
        values = [(0, str(bus[0][1] >> bit & 1))]
        for (_, old), (stamp, word) in pairwise(bus):
            if ((old ^ word) >> bit) & 1:
                values.append((round((stamp - 1) * 1000), str(word >> bit & 1)))
        wanted[ids[f"{NET}[{bit}]"]] = values
    readings = {k: [] for k in wanted}
    pattern = r"(?m)^(?:#(\d+)|([01xz])(" + "|".join(map(re.escape, wanted)) + r"))$"
    for stamp, value, key in re.findall(pattern, text):
        if stamp:
            t = int(stamp)
        else:
            readings[key].append((t, value))
    assert len(readings) == 10 and readings == wanted


def commands():
    for bit, reg in registers().items():
        for bound in ("min", "max"):
            for edge in ("rise", "fall"):
                yield f'puts "BYTE {bit} {bound} {edge}"'
                yield (
                    f"report_checks -from [get_pins {{{reg}/CLK}}] "
                    f"-{edge}_through [get_pins {{bidir[{32+bit}].pad/A}}] "
                    f"-path_delay {bound} -format full_clock_expanded "
                    "-fields {slew cap input net fanout} -digits 9 -no_line_splits"
                )
                yield 'puts "END_BYTE"'


@lru_cache
def paths(case, bus, fast_log):
    verify_trace(case, bus)
    corners = {}
    for rc in ("min", "nom", "max"):
        log = fast_log(case, rc)
        _, leaf = supply.ir.power_edges._arrivals(log)
        rows = {}
        for b, bound, edge, path in re.findall(r"BYTE (\d) (min|max) (rise|fall)\n(.*?)END_BYTE", log, re.DOTALL):
            bit = int(b)
            reg = registers()[bit]
            assert f"Startpoint: {reg} " in path and f" {reg}/Q " in path
            assert path.count("return_delay_cell/Y ") == (4 if bit in DELAYED else 0)
            slew, arrival = re.findall(rf"([.\d]+) +[.\d]+ +([.\d]+) [v^] bidir\[{32+bit}\].pad/A ", path)[0]
            # GF180 I/O slew is 10–90%. Convert to a full linear ramp.
            rows.setdefault(bit, {})[bound + "_" + edge] = [float(arrival) - leaf, float(slew) / 0.8]
        assert len(rows) == 8 and all(len(r) == 4 for r in rows.values())
        gaps = {
            edge: min(rows[i]["min_" + edge][0] for i in DELAYED)
            - max(rows[i]["max_" + edge][0] for i in DIRECT)
            for edge in ("rise", "fall")
        }
        print("FF register separation (ns)", rc, gaps, flush=True)
        corners[rc] = {"leaf_ns": leaf, "gap_ns": gaps, "offset_ramp_ns": rows}
    write(OUT / case / "return-paths.json", {
        "trace": digest(BASE / case / "high-activity.vcd"),
        "netlist": digest(LAYOUT / "chip_top.pnl.v"),
        "registers": registers(), "corners": corners,
    })
    return corners["min"]["offset_ramp_ns"]


def data_launch(case, bus, mode, fast_log):
    """FF/min-RC at the pad. Grouped stress aligns each group as closely as its intervals permit."""
    rows = paths(case, tuple(bus), fast_log)
    result = {}
    for (_, old), (stamp, word) in pairwise(bus):
        for group in (DIRECT, DELAYED):
            bits = {b: "rise" if (word >> b) & 1 else "fall" for b in group if ((old ^ word) >> b) & 1}
            if not bits:
                continue
            # Compress the gap by taking the latest common direct and earliest
            # common delayed edge. Never move a bit outside its measured interval.
            lo = {b: rows[b]["min_" + e] for b, e in bits.items()}
            hi = {b: rows[b]["max_" + e] for b, e in bits.items()}
            target = min(x[0] for x in hi.values()) if group == DIRECT else max(x[0] for x in lo.values())
            for bit, (start, ramp) in lo.items():
                if mode == "ff-grouped":
                    start = min(max(start, target), hi[bit][0])
                result[stamp, bit] = (stamp - 2 + start, ramp)
    return result
