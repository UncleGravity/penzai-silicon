"""Sweep uniform loads on the eleven return pins without editing the routed SDC.

Require the static timing and pad models used by close_streamed.py.
The original chip constraints and all extracted interconnect remain fixed.
"""

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from close_streamed import configure


def worst(load, pads, host):
    points = [
        (max(p["rise_ns"], p["fall_ns"]), c["corner"], name, c["max_transition_ns"], p)
        for c in pads
        for name, p in c["cases"]["board"].items()
    ]
    if len(points) != 99 or len(host) != 9 or {row[3] for row in points} != {5.0}:
        raise ValueError(
            "Expected 11 outputs at 9 corners, with a 5 ns transition limit"
        )
    if any(row[-1]["over_capacitance"] for row in points):
        raise ValueError("Pad capacitance limit exceeded")
    slew, corner, pin, limit, p = max(points)

    def slack(mode):
        return min(r["groups"][f"host_return_{mode}"]["worst_slack_ns"] for r in host)

    return {
        "external_pf": load,
        "pin": pin,
        "corner": corner,
        "total_pf": p["total_pf"],
        "slew_ns": slew,
        "slew_headroom_percent": round(100 * (1 - slew / limit), 3),
        "input_ramp_outside_table": p["a_outside_table"],
        "return_setup_ns": slack("max"),
        "return_hold_ns": slack("min"),
    }


def sweep(layout, cfg, out, load):
    from host_link_review import RETURNS, audit_corner
    from pad_load_review import PVT_CORNERS, RC_CORNERS, audit

    out.mkdir(parents=True)
    loads = {k: load for k, _, _ in RETURNS}
    text = (layout / "chip_top.sdc").read_text()
    for _, port, _ in RETURNS:
        cmd = f"set_load -pin_load 5.0000 [get_ports {{{port}}}]"
        if text.count(cmd) != 1:
            raise ValueError(f"Unexpected fixture for {port}")
        text = text.replace(cmd, cmd.replace("5.0000", str(load)))
    sdc = out / "fixture.sdc"
    sdc.write_text(text)

    def job(pair):
        pvt, rc = pair
        pads = audit(layout, out, cfg, pvt, rc, loads)
        host = audit_corner(
            layout / "chip_top.odb",
            sdc,
            layout / "signoff/spef" / f"{rc}.spef",
            cfg,
            out / "host",
            pvt,
            rc,
        )
        return pads, host

    with ThreadPoolExecutor(3) as pool:
        pads, host = zip(
            *pool.map(job, [(pvt, rc) for pvt, _ in PVT_CORNERS for rc in RC_CORNERS])
        )
    (out / "rows.json").write_text(json.dumps(pads, indent=2) + "\n")
    (out / "host.json").write_text(json.dumps(host, indent=2) + "\n")
    return worst(load, pads, host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--layout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--openroad-tcl", type=Path)
    a = parser.parse_args()
    configure(a.openroad_tcl)
    cfg = json.loads((a.build / "resolved-config.json").read_text())
    writer = None
    for load in (12, 13, 13.5, 14, 16):
        result = sweep(a.layout.resolve(), cfg, a.out.resolve() / str(load), load)
        if writer is None:
            writer = csv.DictWriter(
                sys.stdout, fieldnames=list(result), lineterminator="\n"
            )
            writer.writeheader()
        writer.writerow(result)
        sys.stdout.flush()


if __name__ == "__main__":
    main()
