"""Extract core timing at clock Y, forward Y and return A, including both phases."""

import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "hardware/targets/gf180-asic/profile2-fp32"))
from host_link_review import FORWARD, PVT_CORNERS, RC_CORNERS, RETURNS, corner_libs
from signoff import run_openroad

INPUTS = [("link_clk", "clk_PAD", "clk_pad/Y"), *FORWARD]
CORNERS = sorted(f"{rc}_{pvt}" for pvt in PVT_CORNERS for rc in RC_CORNERS)
EDGES = ("rise", "fall")


def reset_pins(netlist):
    """Use actual flop names and verify their Q nets in the routed database too."""
    text = netlist.read_text()
    pins = []
    for index in (0, 1):
        net = f"i_chip_core.matrix_fp32.frontend.reset_sync[{index}]"
        drivers = re.findall(r"__df\w*_\d+\s+(\w+)\s*\([^;]*?\.Q\(\\" + re.escape(net) + r"\s*\)", text)
        if len(drivers) != 1:
            raise ValueError(f"Expected one reset flop for {net}, found {drivers}")
        pins.append((drivers[0] + "/Q", net))
    return pins


def setup(layout, cfg, name, loads, reset):
    rc, pvt = name.split("_", 1)
    lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, pvt)]
    lines += [
        f"read_db {{{layout}/chip_top.odb}}",
        f"read_spef {{{layout}/signoff/spef/{rc}.spef}}",
        f"read_sdc {{{layout}/chip_top.sdc}}",
        "set_propagated_clock [all_clocks]",
        "set_cmd_units -capacitance pF -time ns",
        "set sta_report_default_digits 4",
    ]
    if reset:
        lines.append("set_case_analysis 1 [get_ports rst_n_PAD]")
        for pin, net in reset:
            lines.extend(
                [
                    f"set q [get_pins {{{pin}}}]",
                    r"set actual [string map {\\ {}} [get_full_name [get_nets -of_objects $q]]]",
                    f'if {{$actual ne {{{net}}}}} {{error "Wrong reset driver {pin}"}}',
                    "set_case_analysis 1 $q",
                ]
            )
    for signal, port, _ in RETURNS:
        lines.append(f"set_load {loads[signal]} [get_ports {{{port}}}]")
    lines.append("report_check_types -max_slew -max_capacitance -max_fanout -violators -digits 6 -no_line_splits")
    return "\n".join(lines) + "\n"


def annotate(rows, corrections, rc, inputs=INPUTS):
    # Preserve the existing net's slew degradation at receiving pins. Driver
    # liberty uses 10–90%, core logic uses 30–70% divided by the 0.5 derate.
    text = """if {[llength [info commands sta::scenes]]} {
    set views [sta::scenes]
    set method slew
    set args {}
} else {
    set views [sta::corners]
    set method slew_corner
    set args $views
}
if {[llength $views] != 1} {error "Expected one timing view"}
set corner [lindex $views 0]
set annotations {}
"""
    values = {(r["signal"], r["edge"]): r for r in rows}
    if len(values) != len(rows) or len(rows) != 2 * len(inputs):
        raise ValueError("Incomplete forward slew table")
    for sig, _, pin in inputs:
        text += f"set pin {{{pin}}}\n"
        for edge in EDGES:
            row = values[sig, edge]
            corr = corrections[sig][rc][edge] if corrections else {}
            raw, core = [
                row[key] * corr.get(key, 1.0) * scale
                for key, scale in (("y_slew_10_90_ns", 1e-9), ("y_slew_30_70_ns", 2e-9))
            ]
            if not all(0 < n < math.inf for n in (raw, core)):
                raise ValueError(f"Bad annotation on {sig} {edge}")
            text += f"set edge {edge}\nset raw {raw:.16g}\nset core {core:.16g}\n"
            text += """set driver [sta::get_port_pin_error pin $pin]
set d [lindex [$driver vertices] 0]
foreach mode {min max} {
    lappend annotations [list $d $mode $edge $raw]
    set original [$d $method $edge {*}$args $mode]
    foreach load [get_pins -of_objects [get_nets -of_objects [get_pins $pin]]] {
        if {[get_property $load direction] ne "input"} {continue}
        set lp [sta::get_port_pin_error pin [get_full_name $load]]
        foreach v [$lp vertices] {
            set delta [expr {max(0.0, [$v $method $edge {*}$args $mode] - $original)}]
            lappend annotations [list $v $mode $edge [expr {$core+$delta}]]
        }
    }
}
"""
    return (
        text
        + """foreach a $annotations {
    lassign $a vertex mode edge slew
    sta::set_annotated_slew $vertex $corner $mode $edge $slew
}
"""
    )


def board_loads(work, script):
    # Match the four decimal pF loads in the host I/O audit. Return ramps
    # come from the loaded, uncorrected reference-slew fixture at nine digits.
    for sig, _, pin in INPUTS:
        script += f"puts {{NET {sig}}}\nreport_net [get_full_name [get_nets -of_objects [get_pins {{{pin}}}]]]\n"
    script += "set sta_report_default_digits 9\n"
    for sig, _, pin in RETURNS:
        script += f"report_slews [get_pins {{{pin}}}]\n"
    raw = run_openroad(work, "query", script, 1)
    caps = {}
    for block in raw.split("\nNET ")[1:]:
        sig, body = block.split("\n", 1)
        pair = re.search(r"Total capacitance:\s+([\d.]+)(?:\s*-\s*([\d.]+))?", body)
        caps[sig] = float(pair[2] or pair[1])
    ramps = {}
    for sig, _, pin in RETURNS:
        m = re.search(re.escape(pin) + r" \^ ([\d.eE+-]+):([\d.eE+-]+) v ([\d.eE+-]+):([\d.eE+-]+)", raw)
        ramps[sig] = {"rise": [float(m[1]), float(m[2])], "fall": [float(m[3]), float(m[4])]}
    if set(caps) != {sig for sig, _, _ in INPUTS} or min(caps.values()) <= 0:
        raise ValueError(f"Missing routed pad loads in {work}")
    return caps, ramps


def pin_time(body, pin):
    (value,) = re.findall(r"([\d.eE+-]+)\s+[\^v]\s+" + re.escape(pin) + r"\s+\(", body)
    return float(value)


def byte_launch(body):
    """Identify the *actual* routed maximum launch, before channel composition."""
    (flop,) = re.findall(r"^Startpoint: (\S+) \(rising edge-triggered flip-flop clocked by link\)", body, re.MULTILINE)
    _, path = body.split(" " + flop + "/Q ")
    (net,) = re.findall(r"^\(\S+\)\s+(\S+) \(net\)", path)
    launch = {"pin": flop + "/Q", "net": net, "stages": len(re.findall(r"/Y \(\S+__dlybuff_4\)", path))}
    if "bidir[39].pad/A " in path:
        # On the direct bit, identify the final AND input from the real path.
        # Record neither a generic reset cone nor a gate selected by instance ID.
        cells = re.findall(r"(\S+)/(\w+) \((\w+)\)", path.split("bidir[39].pad/A ")[0])
        while len(cells) >= 2 and cells[-1][2].startswith("gf180mcu_as_sc_mcu7t3v3__buff_"):
            cell, _, model = cells[-1]
            if cells[-2:] != [(cell, "A", model), (cell, "Y", model)]:
                break
            del cells[-2:]
        if len(cells) >= 2:
            gate, side, model = cells[-2]
            if (model == "gf180mcu_as_sc_mcu7t3v3__and2_2"
                    and cells[-1] == (gate, "Y", model)
                    and (side == "B" or (side == "A" and len(cells) == 2))):
                launch["mask_input"] = gate + "/" + side
    return launch


def boundaries(work, script):
    pins = {}
    for kind, records in [("forward", FORWARD), ("return", RETURNS)]:
        for sig, port, pin in records:
            pins[sig] = pin
            for mode in ("max", "min"):
                for edge in EDGES:
                    select = (
                        f"-{edge}_from [get_ports {{{port}}}]"
                        if kind == "forward"
                        else f"-{edge}_through [get_pins {{{pin}}}]"
                    )
                    script += f"""puts {{PATH_BEGIN {kind} {sig} {mode} {edge}}}
report_checks {select} -path_delay {mode} -format full_clock_expanded -fields {{slew cap input net fanout}} -group_path_count 1 -endpoint_path_count 1 -sort_by_slack -digits 9
puts PATH_END
"""
    raw = run_openroad(work, "query", script + "puts BOUNDARY_COMPLETE\n", 1)
    data = {}
    for block in raw.split("PATH_BEGIN ")[1:]:
        title, body = block.split("\n", 1)
        kind, sig, mode, edge = title.split()
        body = body.split("PATH_END")[0].replace("\\", "")
        cp, bp = pin_time(body, "clk_pad/Y"), pin_time(body, pins[sig])
        if kind == "forward":
            arrival = float(re.search(r"^\s*([\d.eE+-]+)\s+data arrival time", body, re.MULTILINE)[1])
            required = float(re.search(r"^\s*([\d.eE+-]+)\s+data required time", body, re.MULTILINE)[1])
            boundary = required - cp - (arrival - bp)
        else:
            boundary = bp - cp
            if mode == "max" and sig.startswith("c2h_data["):
                data[sig, edge, "launch"] = byte_launch(body)
        data[sig, edge, mode] = boundary
    if "BOUNDARY_COMPLETE" not in raw or len(data) != 180 + 16:
        raise ValueError(f"Incomplete STA paths in {work}")
    return data


def clock_pins(netlist):
    """Derive the pulse inventory from the routed flops and SRAM instances."""
    text = netlist.read_text()
    regs = re.findall(r"^\s*\w+__df\w+\s+(\w+)\s*\(", text, re.MULTILINE)
    mems = re.findall(r"^\s*gf180mcu_ocd_ip_sram__\w+\s+\\(\S+)\s*\(", text, re.MULTILINE)
    pins = {name + "/CLK" for name in regs + mems}
    if not regs or len(mems) != 16 or len(pins) != len(regs) + len(mems):
        raise ValueError("Missing or duplicate storage cells in routed netlist")
    return pins


def check_pulses(pins, pulses):
    expected = {(pin, edge) for pin in pins for edge in ("high", "low")}
    actual = {(pin.strip(), edge) for pin, edge, _ in pulses}
    if len(pulses) != len(expected) or actual != expected:
        raise ValueError("Expected one high and one low pulse check per routed clock pin")


def phases(work, script, name, clock, composition, pins):
    # Remove copied PAD→Y clock delay only in this dedicated pulse run.
    work.mkdir(parents=True)
    (work / "clock-pad-zero.sdf").write_text("""(DELAYFILE (SDFVERSION "3.0") (DESIGN "chip_top") (TIMESCALE 1ns)
 (CELL (CELLTYPE "gf180mcu_ocd_io__in_s") (INSTANCE clk_pad)
  (DELAY (ABSOLUTE (IOPATH PAD Y (0:0:0) (0:0:0))))))
""")
    script += (
        'if {[get_property [get_cells clk_pad] ref_name] ne "gf180mcu_ocd_io__in_s"} {error "Unexpected clock pad"}\n'
    )
    script += "read_sdf clock-pad-zero.sdf\n"
    for a, b in (EDGES, EDGES[::-1]):
        for mode in ("min", "max"):
            script += f"""puts BEGIN_{a}_{b}_{mode}
report_checks -{a}_from [get_clocks link] -{b}_to [get_clocks link] -path_delay {mode} -format full_clock_expanded -group_path_count 1 -endpoint_path_count 1 -sort_by_slack -digits 9
puts END_CHECK
"""
    raw = run_openroad(
        work, "phase",
        script + "report_check_types -min_pulse_width -max_count 100000 -digits 9 -no_line_splits > pulse.rpt\n",
        1,
    )
    checks = re.findall(r"BEGIN_(rise|fall)_(rise|fall)_(min|max)\n(.*?)END_CHECK", raw, re.DOTALL)
    pulses = re.findall(
        r"^(.+) \((high|low)\)\s+[\d.]+\s+[\d.]+\s+([-\d.]+) \((?:MET|VIOLATED)\)",
        (work / "pulse.rpt").read_text(),
        re.MULTILINE,
    )
    check_pulses(pins, pulses)
    if len(checks) != 4:
        raise ValueError(f"Missing functional or library pulse checks in {work}")
    worst = {"high": [], "low": []}
    for a, b, mode, body in checks:
        # OpenSTA gives the worst path per group. Gating checks can form
        # a second group, and either group can set the duty-cycle limit.
        paths = re.split(r"(?m)^Startpoint: ", body)[1:]
        if not paths or len(paths) != body.count("slack ("):
            raise ValueError(f"Incomplete {a}-{b} {mode} checks in {work}")
        phase = "high" if (a == "rise") == (mode == "max") else "low"
        for path in paths:
            if path.count("clk_pad/Y") != 2:
                raise ValueError(f"Wrong clock reference in {work}")
            slack = float(re.search(r"([-+.0-9]+)\s+slack \(", path)[1])
            worst[phase].append((slack, f"{a}-{b} {mode}", re.search("Endpoint: (.*)", path)[1]))
    rows = []
    pvt = name.split("_")[1]
    for phase, width in (("high", 23.0), ("low", 17.0)):
        pulse = min((float(v), "pulse", pin) for pin, edge, v in pulses if edge == phase)
        limiting = min([pulse] + worst[phase])
        shift = (clock["fall"]["delta_ns"] - clock["rise"]["delta_ns"]) * (1 if phase == "high" else -1)
        incoming = (
            min(
                r["minimum_clockY_width_ns"]
                for r in composition["clock_phase"]["rows"]
                if r["corner"] == pvt and r["phase"] == phase
            )
            + shift
        )
        required = width - limiting[0]
        rows.append(
            {
                "corner": name,
                "phase": phase,
                "pulses": len(pulses),
                "functional": worst[phase],
                "pulse": pulse,
                "limiting": limiting,
                "required": required,
                "incoming": incoming,
                "margin_after_1ns": round(incoming - required - 1.0, 6),
            }
        )
    return rows
