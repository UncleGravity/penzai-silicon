"""Overlay FF/min STA on the fixed package model from one routed candidate."""

import argparse
import json
import re
import subprocess
from pathlib import Path

import numpy as np
from bundle import DEFAULT_PD, ROOT, sha
from network import placements

PINS = {"1": "clk_pad", "2": "rst_n_pad", "44": "bidir[31].pad"}


def controls(netlist, legacy=False):
    """Check pin mapping and every DC pin assumed by the transistor models."""
    text = netlist.read_text().replace(chr(92), "")
    tied = {
        n: int(k == "ONE")
        for k, n in re.findall(r"__tie[hl]_\d+ \S+\s+\(\.(ONE|ZERO)\((\w+)\)\);", text)
    }
    status = {}
    for pin in [
        "clk_pad",
        "rst_n_pad",
        *(f"bidir[{i}].pad" for i in [*range(31, 42), 43]),
    ]:
        m = re.search(
            rf"gf180mcu_ocd_io__(\w+) {re.escape(pin)}\s+\((.*?)\);", text, re.DOTALL
        )
        if not m:
            raise ValueError(f"Missing routed pad {pin}")
        ports = dict(re.findall(r"\.(\w+)\((\S+)\s*\)", m[2]))
        expected = {"PD": 0, "PU": 0}
        if pin.startswith("bidir"):
            rx = pin == "bidir[31].pad"
            expected.update(CS=0, SL=0, IE=int(rx), OE=int(not rx))
            if rx:
                expected["A"] = 0
            pad = pin[:-4].replace("bidir", "bidir_PAD")
        else:
            pad = pin.replace("_pad", "_PAD")
        if ports["PAD"] != pad:
            raise ValueError(f"Incorrect package pin {pin}")
        for k, want in expected.items():
            if (
                legacy
                and k == "OE"
                and not rx
                and int(pin.split("[")[1].split("]")[0]) < 40
            ):
                continue
            if tied.get(ports[k]) != want:
                raise ValueError(f"Check {pin}/{k} before reusing the fixed model")
        status[pin] = tied.get(ports.get("OE"))
    return status


def output_ids(include_controls):
    # Physical return order in the package model, followed by READY, VALID, IRQ.
    return [*range(32, 40)] + ([40, 41, 43] if include_controls else [])


def read_view(text, include_controls=False):
    loads = {}
    for site, pin in PINS.items():
        chunk = text.split("NET " + site + "\n")[1].split("Load pins")[0]
        if pin + "/Y output" not in chunk or "Number of loads: 1\n" not in chunk:
            raise ValueError(f"Review fanout on {pin}")
        loads[site] = float(
            re.search(r"Total capacitance: (?:[.\d]+-)?([.\d]+)", chunk)[1]
        )
    data = []
    clk = []
    for i in output_ids(include_controls):
        row = []
        for edge in ("rise", "fall"):
            chunk = text.split(f"BIT {i} {edge}\n")[1].split("END_BIT")[0]
            if "clock link (rise edge)" not in chunk:
                raise ValueError(f"Unexpected launch clock on {i}")
            m = re.search(
                rf"([\d.]+)\s+[\d.]+\s+([\d.]+) [\^v] bidir\[{i}\].pad/A ", chunk
            )
            if m is None:
                raise ValueError(f"Missing routed output {i} {edge}")
            clk.append(float(re.search(r"([.\d]+) \^ clk_pad/Y ", chunk)[1]))
            row.append([float(m[1]), float(m[2])])
        data.append(row)
    if max(clk) - min(clk) > 0.001:
        raise ValueError("Inconsistent clock arc")
    v = np.array(data)
    if not np.all((v > 0) & (v < 12)) or not all(
        0.001 < load < 1 for load in loads.values()
    ):
        raise ValueError("Unexpected routed delay or pad load")
    return {
        "loads_pf": loads,
        "clock_arc_ns": clk[0],
        "ramps_ns": v[:, :, 0].tolist(),
        "arrival_ns": v[:, :, 1].tolist(),
    }


def overlay(route, models, pdk, out, include_controls=False):
    layout = route / "chip_top.def"
    placements(layout)
    netlist = route / "chip_top.nl.v"
    control = controls(
        netlist,
        sha(layout)
        == "db22b67e9af7d1c4949a7639e60ee332a8bbd65a6654cb7fee8a480e9f502ada",
    )
    files = {
        "read_db": route / "chip_top.odb",
        "read_spef": route / "signoff/spef/min.spef",
        "read_sdc": route / "chip_top.sdc",
    }
    libs = [
        models / "gf180mcu_as_sc_mcu7t3v3__ff_n40C_3v60.lib",
        pdk / "libs.ref/gf180mcu_ocd_io/lib/gf180mcu_ocd_io__ff_n40C_3v63.lib",
        models / "gf180mcu_ocd_ip_sram__sram1024x8m8wm1__ff_n40C_3v60.lib",
        *sorted(
            (ROOT / "hardware/targets/gf180-asic/ip").glob(
                "gf180mcu_ws_ip__*/lib/*.lib"
            )
        ),
    ]
    if len(libs) != 8:
        raise ValueError("Review fixed macro libraries")
    hashes = {f.name: sha(f) for f in [*libs, *files.values(), netlist]}
    # Only the analysis copy exposes normally false-pathed reset-to-byte arcs.
    # A dedicated launch clock origin cancels when we subtract reset/Y.
    out.parent.mkdir(exist_ok=True, parents=True)
    sdc = files["read_sdc"].read_text()
    diag, n = re.subn(
        r"set_false_path\\\s+-from \[get_ports \{rst_n_PAD\}\]",
        "set_input_delay 0 -clock [get_clocks {host_forward}] [get_ports {rst_n_PAD}]",
        sdc,
    )
    if n != 1:
        raise ValueError("Review changed reset constraint")
    files["read_sdc"] = out.with_suffix(".sdc")
    files["read_sdc"].write_text(diag)
    hashes["analysis_reset.sdc"] = sha(files["read_sdc"])
    cmds = [f"read_liberty {{{f.resolve()}}}" for f in libs]
    cmds += [f"{cmd} {{{path.resolve()}}}" for cmd, path in files.items()]
    cmds += [
        "set_propagated_clock [all_clocks]",
        "set_cmd_units -capacitance pF -time ns",
        "set sta_report_default_digits 9",
    ]
    for site, pin in PINS.items():
        cmds += [
            f'puts "NET {site}"',
            f"report_net [get_full_name [get_nets -of_objects [get_pins {{{pin}/Y}}]]]",
        ]
    for i in output_ids(include_controls):
        for edge in ("rise", "fall"):
            cmds += [
                f'puts "BIT {i} {edge}"',
                (
                    f"report_checks -from [get_clocks link] -{edge}_through [get_pins {{bidir[{i}].pad/A}}] "
                    "-path_delay min -format full_clock_expanded -fields {slew cap input net fanout} -digits 9 -no_line_splits"
                ),
                'puts "END_BIT"',
            ]
    for i in [*range(32, 40), 41]:
        cmds += [
            f'puts "RESET {i}"',
            (
                f"report_checks -fall_from [get_ports {{rst_n_PAD}}] -fall_through [get_pins {{bidir[{i}].pad/A}}] "
                f"-to [get_ports {{bidir_PAD[{i}]}}] -path_delay min -format full_clock_expanded "
                "-fields {slew cap input net fanout} -digits 9 -no_line_splits"
            ),
            'puts "END_RESET"',
        ]
    script = out.with_suffix(".tcl")
    script.write_text("\n".join(cmds) + "\n")
    log = out.with_suffix(".log")
    with log.open("w") as stream:
        subprocess.run(
            ["openroad", "-no_init", "-threads", "1", "-exit", str(script)],
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
        )
    text = log.read_text()
    v = read_view(text, include_controls)
    if include_controls:
        v["output_ids"] = output_ids(True)
    reset = {}
    for i in [*range(32, 40), 41]:
        chunk = text.split(f"RESET {i}\n")[1].split("END_RESET")[0]
        y = re.search(r"([.\d]+) v rst_n_pad/Y ", chunk)
        a = re.search(rf"([.\d]+)\s+[.\d]+\s+([.\d]+) v bidir\[{i}\].pad/A ", chunk)
        if not y or not a or float(a[2]) <= float(y[1]):
            raise ValueError(f"Missing active-low reset path to {i}")
        reset[str(i)] = [float(a[2]) - float(y[1]), float(a[1])]
    v.update(
        reset_fall_ns=reset,
        def_sha256=sha(layout),
        oe_ties=control,
        inputs=hashes,
        tool=text.splitlines()[0],
        corner="min_ff_n40C_3v60",
    )
    out.write_text(json.dumps(v, indent=2) + "\n")
    print(v["loads_pf"], np.round(v["arrival_ns"], 3).tolist())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("route", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--models", type=Path)
    p.add_argument("--pdk", type=Path, default=DEFAULT_PD)
    p.add_argument("--include-controls", action="store_true",
                   help="Append FF/min READY, VALID and IRQ launch paths in package order")
    a = p.parse_args()
    overlay(a.route, a.models or a.route.parent / "models", a.pdk, a.output, a.include_controls)
