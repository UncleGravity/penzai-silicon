"""Compare aligned and per-pin FPGA launch times on the Q8-step capture."""

import argparse
import sys
from pathlib import Path

from core import OUT, ROOT, digest, read, write
from replay import execute

sys.path.insert(0, str(ROOT / "hardware/targets/kr260-host"))
from duty_review import clock_edges, datasheet, table, text


def offsets(route):
    clocks = table(route / "sampler-timing.tsv")[0]
    edges = clock_edges(route, hierarchy="u_host", branch_clocks=clocks)
    rows = datasheet(
        route,
        text(route / "datasheet.rpt"),
        primary=clocks["base"],
        sample=clocks["sample"],
        edges=edges,
    )
    for e in edges:
        if e["edge"] != "fall":
            continue
        assert e["nominal_extension_removed_ns"] == 3
        corner = e["corner"]
        pins = {
            d["port"]: d
            for d in rows["forward_ports_by_corner"]
            if d["corner"] == corner
        }
        for side in ("min_or_hold_ns", "max_or_setup_ns"):
            # Base +20 ns appears in both launch times. Restore the +3 ns
            # forwarded-clock extension normalized out of the clock report.
            v = [pins[f"h2c_data[{i}]"][side] - e[side] - 3 for i in range(32)]
            yield f"{corner.lower()}-{side[:3]}", v


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("route", type=Path)
    route = p.parse_args().route
    sources = [
        route / "sampler-timing.tsv",
        route / "datasheet.rpt",
        route / "routed.dcp",
        *sorted(route.glob("clock-*.rpt")),
    ]
    data = {"sha256": {p.name: digest(p) for p in sources}, "offsets_ns": {}}
    for name, shift in offsets(route):
        data["offsets_ns"][name] = shift
        for suffix, index, upper, scale in (
            ("", 0, True, 1),
            ("-scaled", 0, True, 1.04303),
            ("-lower", 2, False, 1),
        ):
            tag = "launch-" + name + suffix
            execute(
                "q8-step",
                index,
                tag,
                step=2.5,
                profile="center",
                shift=shift,
                upper=upper,
                core_scale=scale,
            )
            d = read(OUT / "q8-step" / f"{tag}-{index}" / "summary.json")
            print(
                tag,
                min(shift),
                max(shift),
                d["min_V"],
                d["max_V"],
                d.get("logic_high_ps"),
                flush=True,
            )
    assert len(data["offsets_ns"]) == 4
    write(OUT / "launch.json", data)
