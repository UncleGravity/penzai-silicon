"""Bound SRAM clock displacement from register leaves on the routed power workload."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .power_activity import clock_only_arcs
from signoff import PVT_CORNERS, RC_CORNERS, corner_libs, run_openroad


def _bounds(rows):
    return {
        "min_ns": min(row["min_ns"] for row in rows),
        "max_ns": max(row["max_ns"] for row in rows),
    }


def measure(layout: Path, work: Path, cfg: dict | None = None) -> dict:
    """Measure rising CLK arrivals relative to the last shared clock buffer.

    Use opposite early/late derates on the diverging branches within one
    corner. The returned offsets shift a macro's local current waveform.
    """
    layout = layout.resolve()
    if cfg is None:
        cfg = json.loads((layout.parent / "resolved-config.json").read_text())
    # The new CTS build may omit the extra clk_root_buf_inst. Remove only
    # delay common to every path. Fall back to the input pad at a fork.
    netlist = (layout / "chip_top.pnl.v").read_text()
    roots = re.findall(r"__clkbuff_\d+ (\w+) \([^;]*?\.A\(clk_PAD2CORE\)", netlist)
    root_pin = roots[0] + "/Y" if len(roots) == 1 and netlist.count("(clk_PAD2CORE)") == 2 else "clk_pad/Y"
    clock_arcs = clock_only_arcs(layout)

    def corner(job):
        rc, pvt = job
        name = f"{rc}_{pvt}"
        lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, pvt)]
        lines += [
            f"read_db {{{layout}/chip_top.odb}}",
            f"read_spef {{{layout}/signoff/spef/{rc}.spef}}",
            f"read_sdc {{{layout}/chip_top.sdc}}",
            "set_propagated_clock [all_clocks]",
            *clock_arcs,
            "set sta_report_default_digits 8",
            "report_worst_slack -max",
            "set sinks [get_pins -hierarchical */CLK]",
            'puts "SINKS [llength $sinks]"',
            f"foreach p [concat [get_pins {root_pin}] $sinks] {{",
            '    puts "CLOCK [get_full_name $p]"',
            "    report_arrival $p",
            "    report_slews $p",
            "}",
        ]
        log = run_openroad(work.resolve() / "clock-arrivals", name, "\n".join(lines), threads=1)
        arrivals = {
            pin: (float(early), float(late))
            for pin, early, late in re.findall(r"CLOCK (\S+)\n\s*\(link \^\) r ([\d.]+):([\d.]+)", log)
        }
        root = arrivals.pop(root_pin)
        if len(arrivals) != int(re.search(r"SINKS (\d+)", log)[1]):
            raise ValueError(f"{name} has incomplete clock coverage")
        srams = [[] for _ in range(4)]
        logic = []
        for pin, (early, late) in arrivals.items():
            bank = re.search(r"banks\[(\d+)\]\.lanes\[\d+\]\.mem/CLK$", pin)
            group = srams[int(bank[1])] if bank else logic
            group.append({"min_ns": early - root[0], "max_ns": late - root[1]})
        if not logic or any(len(group) != 4 for group in srams):
            raise ValueError(f"{name} requires logic and 16 SRAM clock sinks")
        leaves = _bounds(logic)
        banks = []
        for group in srams:
            macro = _bounds(group)
            banks.append({
                "min_ns": macro["min_ns"] - leaves["max_ns"],
                "max_ns": macro["max_ns"] - leaves["min_ns"],
            })
        return {"corner": name, "register_count": len(logic), "registers": leaves, "banks": banks}

    jobs = [(rc, pvt) for rc in RC_CORNERS for pvt, _ in PVT_CORNERS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        corners = list(pool.map(corner, jobs))
    banks = [_bounds([c["banks"][b] for c in corners]) for b in range(4)]
    return {**_bounds(banks), "banks": banks, "corners": corners, "root_pin": root_pin}
