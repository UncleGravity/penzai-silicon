#!/usr/bin/env python3
"""ASIC pin-boundary screen with the SDC fixture and provisional external loads."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from implement import DEFAULT_BUILD, routed_layout

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

RC_CORNERS = ("min", "nom", "max")
PVT_CORNERS = ("ss_125C_3v00", "tt_025C_3v30", "ff_n40C_3v60")

FORWARD = [
    *[(f"h2c_data[{i}]", f"bidir_PAD[{i}]", f"bidir[{i}].pad/Y") for i in range(32)],
    ("h2c_valid", "input_PAD[0]", "inputs[0].pad/Y"),
    ("c2h_ready", "input_PAD[1]", "inputs[1].pad/Y"),
]
RETURNS = [
    *[(f"c2h_data[{i}]", f"bidir_PAD[{i + 32}]", f"bidir[{i + 32}].pad/A") for i in range(8)],
    ("h2c_ready", "bidir_PAD[40]", "bidir[40].pad/A"),
    ("c2h_valid", "bidir_PAD[41]", "bidir[41].pad/A"),
    ("irq", "bidir_PAD[43]", "bidir[43].pad/A"),
]


def corner_libs(cfg: dict, pvt: str) -> list[str]:
    key = f"*_{pvt}"
    libs = [*cfg["CELL_LIBS"][key], *cfg["PAD_LIBS"][key]]
    for m in cfg["MACROS"].values():
        for lk, lv in m.get("lib", {}).items():
            if lk in ("*", key):
                libs.extend(lv)
    return libs


def audit_corner(odb: Path, sdc: Path, spef: Path, cfg: dict, work: Path, pvt: str, rc: str) -> dict:
    name = f"{rc}_{pvt}"
    cdir = work / name
    cdir.mkdir(parents=True, exist_ok=True)
    lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, pvt)] + [
        f"read_db {{{odb}}}",
        f"read_spef {{{spef}}}",
        f"read_sdc {{{sdc}}}",
        "set_propagated_clock [all_clocks]",
        "set_cmd_units -capacitance pF -time ns",
        "set sta_report_default_digits 4",
        # Clock pad load & slew
        "puts {NET_BEGIN link_clk clk_pad/Y}",
        "report_net [get_full_name [get_nets -of_objects [get_pins {clk_pad/Y}]]]",
        "report_slews [get_pins {clk_pad/Y}]",
        "puts NET_END",
    ]
    for sig, port, pin in FORWARD:
        lines += [
            f"puts {{NET_BEGIN {sig} {pin}}}",
            f"report_net [get_full_name [get_nets -of_objects [get_pins {{{pin}}}]]]",
            f"report_slews [get_pins {{{pin}}}]",
            "puts NET_END",
        ]
    for sig, port, pin in RETURNS:
        lines += [
            f"puts {{NET_BEGIN {sig} {pin}}}",
            f"report_net [get_full_name [get_nets -of_objects [get_pins {{{pin}}}]]]",
            f"report_slews [get_pins {{{pin}}}]",
            "puts NET_END",
        ]
    # Forward (host_forward -> link) and Return (link -> host_return) setup & hold across all pins
    for grp, sel in (("host_forward", "-from [get_clocks host_forward]"),
                     ("host_return", "-to [get_clocks host_return]")):
        for mode in ("max", "min"):
            lines += [
                f"puts {{GROUP_BEGIN {grp} {mode}}}",
                f"report_checks {sel} -path_delay {mode} -format summary -group_path_count 40",
                "puts GROUP_END",
            ]
    tcl = cdir / "io_audit.tcl"
    log = cdir / "io_audit.log"
    tcl.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with log.open("w", encoding="utf-8") as fh:
        r = subprocess.run(["openroad", "-threads", "1", "-no_init", "-exit", str(tcl)],
                           cwd=cdir, stdout=fh, stderr=subprocess.STDOUT)
    text = log.read_text(encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"io_audit failed for {name}: {log}")

    num = r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    nets = {}
    for blk in text.split("NET_BEGIN ")[1:]:
        hdr, body = blk.split("\n", 1)
        body = body.split("NET_END")[0]
        sig, pin = hdr.strip().split()
        caps = re.findall(r"Total capacitance:\s+" + num + r"(?:\s*-\s*" + num + r")?", body)
        cap_pf = max(float(x) for m in caps for x in m if x) if caps else 0.0
        # Count logic loads vs antenna diodes
        diode_loads = len(re.findall(r"diode_2\)", body))
        m_loads = re.search(r"Number of loads:\s*(\d+)", body)
        total_loads = int(m_loads.group(1)) if m_loads else 0
        logic_loads = max(0, total_loads - diode_loads)
        slew_m = re.search(re.escape(pin) + r"\s+\^\s+" + num + r":" + num + r"\s+v\s+" + num + r":" + num, body)
        if not caps or not m_loads or not slew_m:
            raise RuntimeError(f"Incomplete OpenROAD net report for {name} {pin}")
        max_slew = max(float(slew_m.group(i)) for i in range(1, 5))
        nets[sig] = {
            "cap_pf": round(cap_pf, 4),
            "total_loads": total_loads,
            "logic_loads": logic_loads,
            "diode_loads": diode_loads,
            "max_slew_ns": round(max_slew, 4),
        }

    groups = {}
    for blk in text.split("GROUP_BEGIN ")[1:]:
        hdr, body = blk.split("\n", 1)
        body = body.split("GROUP_END")[0]
        grp, mode = hdr.strip().split()
        slacks = []
        for ln in body.splitlines():
            parts = ln.split()
            if len(parts) >= 3 and re.fullmatch(r"[-+]?\d+(?:\.\d+)?", parts[-1]):
                slacks.append((float(parts[-1]), parts[0], parts[1]))
        if slacks:
            worst = min(slacks, key=lambda x: x[0])
            groups[f"{grp}_{mode}"] = {
                "worst_slack_ns": worst[0],
                "startpoint": worst[1],
                "endpoint": worst[2],
                "count": len(slacks),
            }
        else:
            groups[f"{grp}_{mode}"] = {"worst_slack_ns": None, "count": 0}

    fwd_sigs = [s for s, _, _ in FORWARD]
    ret_sigs = [s for s, _, _ in RETURNS]
    for sig in fwd_sigs:
        if nets[sig]["logic_loads"] != 1:
            raise RuntimeError(f"{name} {sig} must drive exactly one logic input")
    return {
        "corner": name,
        "clk_y_cap_pf": nets["link_clk"]["cap_pf"],
        "clk_y_slew_ns": nets["link_clk"]["max_slew_ns"],
        "fwd_max_logic_loads": max(nets[s]["logic_loads"] for s in fwd_sigs),
        "fwd_max_cap_pf": max(nets[s]["cap_pf"] for s in fwd_sigs),
        "fwd_max_slew_ns": max(nets[s]["max_slew_ns"] for s in fwd_sigs),
        "ret_max_cap_pf": max(nets[s]["cap_pf"] for s in ret_sigs),
        "ret_max_a_slew_ns": max(nets[s]["max_slew_ns"] for s in ret_sigs),
        "groups": groups,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--layout", type=Path, help="Layout dir (default: selected candidate or <build>/eco-final)")
    args = parser.parse_args()

    build = args.build.resolve()
    layout = (args.layout or routed_layout(build)).resolve()
    work = layout / "host-link-review"
    cfg = json.loads((build / "resolved-config.json").read_text())
    odb = layout / "chip_top.odb"
    sdc = layout / "chip_top.sdc"
    spef_dir = layout / "signoff/spef"

    t0 = time.perf_counter()
    jobs = [(pvt, rc) for rc in RC_CORNERS for pvt in PVT_CORNERS]
    with ThreadPoolExecutor(9) as pool:
        rows = list(pool.map(lambda j: audit_corner(odb, sdc, spef_dir / f"{j[1]}.spef", cfg, work, j[0], j[1]), jobs))

    print(f"9-corner ASIC pin-boundary screen ({time.perf_counter()-t0:.1f}s)\n")
    print(f"{'Corner':18s} {'ClkY(pF)':>8s} {'FwdLd':>5s} {'FwdSlew':>7s} {'RetASlw':>7s} {'FwdSet':>7s} {'FwdHld':>7s} {'RetSet':>7s} {'RetHld':>7s}")
    print("-" * 82)
    for r in rows:
        g = r["groups"]
        print(
            f"{r['corner']:18s} {r['clk_y_cap_pf']:8.3f} {r['fwd_max_logic_loads']:5d} "
            f"{r['fwd_max_slew_ns']:7.3f} {r['ret_max_a_slew_ns']:7.3f} "
            f"{g['host_forward_max']['worst_slack_ns']:7.2f} {g['host_forward_min']['worst_slack_ns']:7.2f} "
            f"{g['host_return_max']['worst_slack_ns']:7.2f} {g['host_return_min']['worst_slack_ns']:7.2f}"
        )

    all_pass = all(
        r["fwd_max_logic_loads"] == 1
        and r["fwd_max_slew_ns"] <= 1.5
        and r["ret_max_a_slew_ns"] <= 1.5
        and all((g["worst_slack_ns"] or -1) > 0 for g in r["groups"].values())
        for r in rows
    )
    report = {"scope": __doc__, "all_pass": all_pass, "corners": rows}
    (work / "host-link-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nSaved {work / 'host-link-report.json'}  (all_pass={all_pass})")
    if not all_pass:
        raise SystemExit("ASIC pin-boundary screen failed")


if __name__ == "__main__":
    main()
