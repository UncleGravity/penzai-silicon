"""Reproduce the data-only hold experiment on the exact measured DRT0 layout."""

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from physical import PROFILE, measure

# Each site records a destination flop, x/y in database units and orientation.
# Repeating a destination adds another stage between the first buffer and D.
REPAIRS = {
    "streamed": (
        "e220a9288719f3a47c1bf752feb61e1d3e1b5dfde5856f45417d86cc77e3e0d8",
        """
        _48960_ 6762560 1701280 R0
        _48968_ 6933920 1905120 R0
        _48969_ 6880160 1889440 R0
        _48973_ 6937280 1740480 MX
        _48974_ 6824160 1756160 MX
        _48968_ 6916000 1905120 R0
        _48969_ 6880160 1905120 R0
        _48973_ 6949600 1724800 MX
        _48974_ 6808480 1748320 R0
    """,
        {"_07351_", "_18488_", "net1635", "net2140", "net2983", "net5322", "net5323"},
    ),
    "cached": (
        "6c9b104a9a95a551b0ce4bf1998e34b5aa3d6d862dfb1ff8f1d13711a86f76db",
        """
        _49964_ 3356640 2610720 R0
        _51473_ 6130880 1089760 R0
        _51475_ 6432160 1066240 MX
        _51477_ 6218240 1097600 MX
        _51481_ 6061440 1191680 MX
        _51492_ 6118560 1168160 R0
        _51495_ 6264160 1144640 MX
        _51497_ 6372800 1152480 R0
        _51498_ 6420960 1191680 MX
        _51499_ 6257440 1168160 R0
        _51507_ 6078240 1144640 MX
        _51528_ 6264160 1152480 R0
        _51533_ 6179040 1168160 R0
    """,
        None,
    ),
}

ROUTE = """
set_propagated_clock [all_clocks]
set block [ord::get_db_block]
set master [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__buff_2]
remove_fillers
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_wire_rc -clock -layers {Metal4 Metal5}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5
global_route -start_incremental
set index 0
foreach {flop x y orientation} $sites {
    set sink [[$block findInst $flop] findITerm D]
    set old [$sink getNet]
    set buf [odb::dbInst_create $block $master eco_hold_buf_$index]
    set net [odb::dbNet_create $block eco_hold_net_$index]
    $buf setOrient $orientation
    $buf setLocation $x $y
    $buf setPlacementStatus PLACED
    $sink disconnect
    [$buf findITerm A] connect $old
    [$buf findITerm Y] connect $net
    $sink connect $net
    incr index
}
global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose
detailed_route -droute_end_iter 5 -or_seed 42 -drc_report_iter_step 4 -verbose 1 -output_drc drt.drc
if {![design_is_routed -verbose]} {error "Unrouted nets"}
filler_placement $fill_list
global_connect
check_placement -verbose
"""


def nets(path):
    header, section = path.read_text().split("\nNETS ")
    data, end = section.split("\nEND NETS")
    return header, {r.split()[0]: r for r in data.split("\n    - ")[1:]}, end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "work", type=Path, help="A mode directory created by physical.py"
    )
    parser.add_argument("--openroad-tcl", type=Path)
    args = parser.parse_args()
    b = args.work.resolve()
    digest, sites, neighbors = REPAIRS[b.name]
    src, out, profile = b / "drt0", b / "localroute", b / "src" / PROFILE
    if hashlib.sha256((src / "chip_top.def").read_bytes()).hexdigest() != digest:
        raise ValueError(
            "Different layout. Recompute violating endpoints and available sites."
        )
    if args.openroad_tcl:
        os.environ["OPENROAD_TCL"] = str(args.openroad_tcl.resolve(strict=True))
        os.environ["OPENROAD_PY"] = shutil.which("openroad") or parser.error(
            "Source the physical shell"
        )
        os.environ["PATH"] = str(b.parent / "tools") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(profile))
    from signoff import corner_libs, run_openroad, tech_lef_cmds

    cfg = json.loads((b / "resolved-config.json").read_text())
    out.mkdir()
    shutil.copy2(src / "chip_top.sdc", out / "chip_top.sdc")
    lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, "ff_n40C_3v60")]
    fill = " ".join(cfg["DECAP_CELLS"] + cfg["FILL_CELLS"])
    lines += [
        f"read_db {{{src}/chip_top.odb}}",
        "read_sdc chip_top.sdc",
        f"set sites {{{sites}}}",
        f"set fill_list {{{fill}}}",
        ROUTE,
    ]
    if neighbors is None:
        lines += [
            "write_db chip_top.odb",
            "write_def chip_top.def",
            "write_verilog -include_pwr_gnd chip_top.pnl.v",
            "write_verilog chip_top.nl.v",
        ]
    else:
        lines.append("write_def changed.def")
    run_openroad(out, "repair", "\n".join(lines), 3)
    if neighbors is not None:
        # Preserve all remote wires and clock branches from the original legal route.
        _, before, _ = nets(src / "chip_top.def")
        header, after, end = nets(out / "changed.def")
        for n, net in before.items():
            if (
                n not in neighbors
                and net.split(" + USE")[0] == after[n].split(" + USE")[0]
            ):
                after[n] = net
        body = "".join(f"    - {r}\n" for r in after.values())
        (out / "chip_top.def").write_text(
            f"{header}\nNETS {len(after)} ;\n{body}END NETS{end}"
        )
        tcl = tech_lef_cmds(cfg, "nom") + [
            "read_def chip_top.def",
            "check_placement -verbose",
            "write_db chip_top.odb",
            "write_verilog -include_pwr_gnd chip_top.pnl.v",
            "write_verilog chip_top.nl.v",
        ]
        run_openroad(out, "restore", "\n".join(tcl), 2)
    for step in ("signoff", "phase_gate_review", "host_link_review"):
        params = (
            [
                "--out",
                out / "signoff",
                "--sdc",
                out / "chip_top.sdc",
                "--odb",
                out / "chip_top.odb",
                "--def-file",
                out / "chip_top.def",
                "--threads",
                "3",
            ]
            if step == "signoff"
            else ["--layout", out]
        )
        with (out / f"{step}.log").open("w") as log:
            result = subprocess.run(
                [sys.executable, profile / f"{step}.py", "--build", b, *params],
                cwd=out,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        if result.returncode:
            print(f"Review failures in {log.name}", file=sys.stderr)
    row = measure(b.name, b, out)
    row["stage"] = "local_hold"
    writer = csv.DictWriter(sys.stdout, fieldnames=row, lineterminator="\n")
    writer.writeheader()
    writer.writerow(row)


if __name__ == "__main__":
    main()
