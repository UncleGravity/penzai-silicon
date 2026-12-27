"""Audit the Rev 3 external reset exception on a routed ASIC and Penzai host.

Check rising reset at the first synchronizer and both register launch paths.
Use --channel for the routed reset path. With no channel report, neighboring
ribbon and U8 signals give only an estimate of release margin.
"""

import argparse
import json
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from implement import DEFAULT_BUILD, ROOT, digest, read_json, routed_layout
from signoff import run_openroad

sys.path.insert(0, str(ROOT / "verification/boards/legacy/link"))
import rev3_sta as sta

RELEASE = ROOT / "artifacts/releases/sherry-2026-11-27"
LINK = RELEASE / "link/eco"
RESERVE_NS = 1.0

# With reset held for four rises, stage 1 is still low when the host
# releases the pad. Only stage 0 should see that rising edge. Check the
# unmasked clocks first, before case analysis prunes the downstream paths.
AUDIT = r"""
set rst [get_ports rst_n_PAD]
set first [get_pins $sync0/D]
set second [get_pins $sync1/D]
set chain [get_fanout -flat -from [get_pins $sync0/Q] -endpoints_only]
if {[llength $chain] != 1 || [get_full_name $chain] ne "$sync1/D"} {error "Unexpected sync0 fanout"}
proc check_path {tag from src dst {to -to}} {
    foreach mode {min max} {
        puts "BEGIN $tag $mode"
        report_checks $from $src $to $dst -path_delay $mode -format full_clock_expanded -fields slew -group_path_count 1 -endpoint_path_count 1 -sort_by_slack -digits 8 -no_line_splits
        puts "END_CHECK"
    }
}
set regs [all_registers -data_pins]
# Assertion must be compared with the last and first real clocks, not
# an assumed free-running 40 ns cycle. Report pad-Y separation requirements.
check_path assertion_rise -fall_from $rst [get_clocks link] -rise_to
check_path assertion_fall -fall_from $rst [get_clocks link] -fall_to
check_path raw -rise_from $rst $regs
check_path chain -from [get_pins $sync0/CLK] $second
check_path release -from [get_pins $sync1/CLK] $regs
set_case_analysis 0 [get_pins $sync1/Q]
foreach pin [get_fanout -flat -from $rst -endpoints_only] {
    set name [get_full_name $pin]
    set ref [get_property [get_cells -of_objects $pin] ref_name]
    puts "MASKED $name $ref"
    if {$name ne "$sync0/D" && ![string match *__diode_* $ref] && ![string match *__nand2_* $ref]} {
        error "Unexpected raw reset endpoint $name"
    }
}
foreach mode {min max} {
    set paths [find_timing_paths -rise_from $rst -path_delay $mode -group_path_count 5000]
    if {[llength $paths] != 1 || [get_full_name [get_property [lindex $paths 0] endpoint]] ne "$sync0/D"} {
        error "External reset bypassed the synchronizer"
    }
}
foreach ramp {0.08 0.50 1.00} {
    set_input_transition $ramp $rst
    check_path capture_$ramp -rise_from $rst $first
}
"""


def channel_rows(path, layout, replay, r67):
    if not path:
        if r67 is not None:
            raise ValueError("An R67 comparison requires --channel")
        return {}
    receipt = read_json(path)
    if receipt.get("shunt_pf", 0):
        raise ValueError("This timing comparison only supports resistor substitutions")
    expected = receipt["as_routed"] if r67 is None else r67 == receipt["R67_ohm"]
    if not expected or not receipt["logic_monotone"] or not receipt["numerical_pass"]:
        raise ValueError("Reset simulation requires review or uses a different termination")
    inputs = {Path(k).resolve(): v for k, v in receipt["inputs"].items()}
    for file in [layout / "chip_top.odb", *(layout / "signoff/spef" / f"{rc}.spef" for rc in sta.RC_CORNERS)]:
        if inputs.get(file.resolve()) != digest(file):
            raise ValueError(f"Reset channel used a different layout at {file}")
    route = Path(read_json(replay / "bridge-review.json")["route"])
    (model,) = [p for p, h in inputs.items() if h == receipt["host_ibis_sha256"]]
    if digest(model) != receipt["host_ibis_sha256"] or re.sub(
        r"(?m)^\[Date\].*$", "", model.read_text()
    ) != re.sub(r"(?m)^\[Date\].*$", "", (route / "host.ibs").read_text()):
        raise ValueError("Rerun reset simulation with the selected host IBIS")
    rows = receipt["rows"]
    keyed = {(r["corner"], r["edge"]): r for r in rows}
    expected = {(c, e) for c in sta.CORNERS for e in sta.EDGES}
    if len(rows) != len(expected) or set(keyed) != expected:
        raise ValueError("Expected both reset edges at all nine corners")
    for key, row in keyed.items():
        if not (0 < row["early_ns"] <= row["late_ns"] < math.inf) or row["threshold_recrossing"]:
            raise ValueError(f"Invalid or non-monotone reset channel at {key}")
    return keyed


def measured_slews(replay, channel, name):
    rc, pvt = name.split("_")[:2]
    clocks = [
        r for r in read_json(LINK / "forward.json")["rows"] if r["corner"] == pvt and r["signal"] == "link_clk"
    ]
    delta = read_json(replay / f"delta/link_clk-{pvt}/result.json")[rc]
    for row in clocks:
        for key in ("y_slew_10_90_ns", "y_slew_30_70_ns"):
            row[key] *= delta[row["edge"]][key]
    rows = [*clocks, *[{**channel[name, edge], "signal": "reset_n"} for edge in sta.EDGES]]
    inputs = [sta.INPUTS[0], ("reset_n", "rst_n_PAD", "rst_n_pad/Y")]
    return sta.annotate(rows, {}, rc, inputs)


def audit(layout, cfg, work, sdc, pins, name, replay, channel):
    setup = sta.setup(layout, cfg, name, {sig: 5.0 for sig, _, _ in sta.RETURNS}, [])
    setup = setup.split("report_check_types")[0].replace(str(layout / "chip_top.sdc"), str(sdc))
    for i, (q, net) in enumerate(pins):
        setup += f"set sync{i} {q.removesuffix('/Q')}\n"
        setup += f'if {{[get_full_name [get_nets -of_objects [get_pins {q}]]] ne {{{net}}}}} {{error "Wrong stage {i}"}}\n'
    script = AUDIT
    if channel:
        # Reuse only the slew at each pad output. Board flight time is added
        # once below, after the SDC clock and reset pad delays are removed.
        setup += measured_slews(replay, channel, name)
        script = script.split("foreach ramp")[0] + "check_path capture_channel -rise_from $rst $first\n"
    raw = run_openroad(work / name, "reset", setup + script, 1)
    result = {}
    for tag, mode, body in re.findall(r"BEGIN (\S+) (min|max)\n(.*?)END_CHECK", raw, re.DOTALL):
        (value,) = re.findall(r"([-+.0-9]+)\s+slack \(", body)
        entry = {"slack_ns": float(value), "endpoint": re.search(r"Endpoint: (\S+)", body)[1]}
        if tag.startswith("assertion_"):
            delta = sta.pin_time(body, "rst_n_pad/Y") - sta.pin_time(body, "clk_pad/Y")
            entry["reset_minus_clock_limit_ns"] = delta + (1 if mode == "max" else -1) * (
                entry["slack_ns"] - RESERVE_NS
            )
        if tag.startswith("capture_"):
            # Remove the SDC fixture's pad delays once. Use measured clock
            # and conditional reset channel times relative to the pad Y pins.
            # Setup uses the next clock rise (+40 ns), hold the preceding
            # rise. Express both relative to the preceding clock-pad Y.
            delta = sta.pin_time(body, "rst_n_pad/Y") - sta.pin_time(body, "clk_pad/Y")
            if mode == "max":
                delta += 40.0
            entry["limit_ns"] = delta + (1 if mode == "max" else -1) * (entry["slack_ns"] - RESERVE_NS)
        result.setdefault(tag, {})["setup" if mode == "max" else "hold"] = entry
    if len(result) != (6 if channel else 8) or any(len(v) != 2 for v in result.values()):
        raise ValueError(f"Incomplete reset timing in {name}")
    return result


def board_cases(replay, paths, channel):
    bridge = read_json(replay / "bridge-review.json")
    route = Path(bridge["route"])
    if digest(route / "routed.dcp") != bridge["route_sha256"]["routed.dcp"]:
        raise ValueError("Penzai routed checkpoint changed")
    launch = {}
    for row in (route / "datasheet.rpt").read_text().splitlines():
        f = [s.strip() for s in row.split("|")]
        if len(f) < 9 or f[1] != "reset_n":
            continue
        if f[0] != "clk_pl_0" or f[5] != f[7] or f[8] or any(not f[k].endswith("(r)") for k in (4, 6)):
            raise ValueError(f"Unexpected reset launch {row}")
        launch[f[5]] = (float(f[6].split()[0]), float(f[4].split()[0]))
    if launch.keys() != {"FAST", "SLOW"}:
        raise ValueError("Missing routed reset launch")
    clock = {r["corner"]: r for r in bridge["clock_edges"] if r["edge"] == "rise"}
    transport = read_json(LINK / "transport.json")["rows"]
    pads = read_json(LINK / "forward.json")["rows"]
    # Reset uses J21.7 -> U8.7 and U8.13 -> R67 -> J1.7. These channels
    # share the ribbon or U8 + in_c pad type, but have different routing.
    ribbon = [
        r
        for r in transport
        if r["direction"] == "host"
        and r["polarity"] == "rise"
        and r["signal"] in {f"h2c_data[{i}]" for i in range(16, 32)}
    ]
    (clk,) = [r for r in transport if r["signal"] == "link_clk" and r["polarity"] == "rise"]
    if not channel and len(ribbon) != 16:
        raise ValueError("Missing ribbon channels")
    for name, checks in paths.items():
        rc, pvt = name.split("_")[:2]
        captures = [v for tag, v in checks.items() if tag.startswith("capture_")]
        latest = min(c["setup"]["limit_ns"] for c in captures)
        earliest = max(c["hold"]["limit_ns"] for c in captures)
        fwd = {r["signal"]: r for r in pads if r["edge"] == "rise" and r["corner"] == pvt}
        diff = read_json(replay / f"delta/link_clk-{pvt}/result.json")[rc]["rise"]["delta_ns"]
        if channel:
            rst = channel[name, "rise"]
            dmin, dmax = rst["early_ns"], rst["late_ns"]
        else:
            # 1.0–5.6 ns buffer bounds from the retained LVC541A forward study.
            controls = [fwd[k] for k in ("h2c_valid", "c2h_ready")]
            dmin = min(r["early_ns"] for r in ribbon) + 1.0 + min(r["early_ns"] for r in controls)
            dmax = max(r["late_ns"] for r in ribbon) + 5.6 + max(r["late_ns"] for r in controls)
        for host, (rmin, rmax) in launch.items():
            cmin = clock[host]["min_or_hold_ns"] + clk["early_ns"] + 1.0 + fwd["link_clk"]["early_ns"] + diff
            cmax = clock[host]["max_or_setup_ns"] + clk["late_ns"] + 5.6 + fwd["link_clk"]["late_ns"] + diff
            # Reset launches at base +20 ns. The +1 ns rise phase is in
            # the Vivado timing already. No additional +3 ns on rising edges.
            lo, hi = earliest + cmax - 20 - rmin, latest + cmin - 20 - rmax
            label = "routed" if channel else "proxy"
            yield {
                "corner": name,
                "host": host,
                "reset_launch_min_ns": rmin,
                "reset_launch_max_ns": rmax,
                "channel_min_required_ns": lo,
                "channel_max_allowed_ns": hi,
                f"{label}_min_ns": dmin,
                f"{label}_max_ns": dmax,
                f"{label}_setup_ns": hi - dmax,
                f"{label}_hold_ns": dmin - lo,
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--replay", type=Path, help="Penzai link replay for this route")
    parser.add_argument("--channel", type=Path, help="Routed reset channel summary from ngspice")
    parser.add_argument("--compare-r67", type=float, help="Explicit alternate R67 in ohms for simulation only")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build, work = args.build.resolve(), args.out.resolve()
    layout = routed_layout(build)
    replay = args.replay or build / "qualification/link-gated-pre-gds"
    work.mkdir(parents=True, exist_ok=True)
    src = (layout / "chip_top.sdc").read_text()
    if "-name host_forward -period 40.0000 -waveform {20.0000 40.0000}" not in src:
        raise ValueError("Expected a 20 ns host launch phase")
    fixture, count = re.subn(
        r"set_false_path\\\s+-from \[get_ports \{rst_n_PAD\}\]",
        "set_input_delay 0 -clock [get_clocks host_forward] [get_ports rst_n_PAD]",
        src,
    )
    if count != 1:
        raise ValueError("Expected one external reset exception")
    sdc = work / "reset.sdc"
    sdc.write_text(fixture)
    cfg = read_json(build / "resolved-config.json")
    pins = sta.reset_pins(layout / "chip_top.pnl.v")
    channel = channel_rows(args.channel, layout, replay, args.compare_r67)
    with ThreadPoolExecutor(2) as pool:
        paths = dict(
            zip(
                sta.CORNERS,
                pool.map(lambda n: audit(layout, cfg, work, sdc, pins, n, replay, channel), sta.CORNERS),
            )
        )
    cases = list(board_cases(replay, paths, channel))
    label = "routed" if channel else "proxy"
    worst = {
        f"{tag}_{kind}_ns": min(p[tag][kind]["slack_ns"] for p in paths.values())
        for tag in ("raw", "chain", "release")
        for kind in ("setup", "hold")
    }
    worst.update(
        {
            k: min(c[k] for c in cases)
            for k in ("channel_max_allowed_ns", f"{label}_setup_ns", f"{label}_hold_ns")
        }
    )
    worst["channel_min_required_ns"] = max(c["channel_min_required_ns"] for c in cases)
    report = {
        "scope": __doc__,
        "reserve_ns": RESERVE_NS,
        "channel": label,
        "comparison_r67_ohm": args.compare_r67,
        "pins": pins,
        "worst": worst,
        "paths": paths,
        "cases": cases,
        "limitations": "Conditional release only. Requires four full reset clocks and four settling clocks. "
        "Excludes stopped clocks, shortened final pulses, assertion races, channel ringing and rail ramps.",
        "inputs": {
            str(p): digest(p)
            for p in (
                layout / "chip_top.odb",
                layout / "chip_top.sdc",
                layout / "chip_top.pnl.v",
                replay / "bridge-review.json",
                *([args.channel] if args.channel else []),
            )
        },
    }
    if args.channel:
        receipt = read_json(args.channel)
        report["channel_screen"] = {
            k: receipt[k]
            for k in (
                "status", "as_routed", "R67_ohm", "passive_sensitivity",
                "logic_monotone", "pin_screen_monotone", "electrical_screen",
            )
        }
        print(f"Separate channel screen: {receipt['status']} (R67 = {receipt['R67_ohm']} ohm)")
    (work / "reset.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(worst, indent=2))
    if len(cases) != 18 or any(
        v < 0 for k, v in worst.items() if k.startswith(("chain_", "release_", f"{label}_"))
    ):
        raise SystemExit("Failed reset timing screen")


if __name__ == "__main__":
    main()
