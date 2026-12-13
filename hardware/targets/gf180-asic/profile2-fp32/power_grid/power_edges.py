"""Estimate logic switching times from routed STA and gate-level activity."""

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from signoff import corner_libs, run_openroad

from .power_activity import PERIOD_PS, capture_offset, clock_only_arcs


def _arrivals(log):
    # Keep both output polarities for each launch edge. The nominal midpoint
    # of the STA envelope is a proxy for a sensitized path's propagation time.
    times = {}
    leaves = []
    for section in log.split("PIN ")[1:]:
        pin, _, body = section.partition("\n")
        for clock, rise, fall in re.findall(r"\((link [\^v]|host_forward \^)\) r (\S+) f (\S+)", body):
            for level, span in ((b"1", rise), (b"0", fall)):
                if "INF" in span or "---" in span:
                    continue
                midpoint = sum(map(float, span.split(":"))) / 2
                times[pin, clock, level] = midpoint
                if pin.endswith("/CLK") and ".mem/" not in pin and clock == "link ^" and level == b"1":
                    leaves.append(midpoint)
    return times, median(leaves)


def _histogram(vcd, report, arrivals, reference, expected_mw, clock_cells, *, by_cycle=False):
    """Return energy fractions by STA delay or (VCD cycle, STA delay)."""
    header, data = vcd.read_bytes().split(b"#0\n$dumpvars\n", 1)
    # In this library all dynamic standard-cell outputs are Y or Q.
    outputs = {}
    for block in header.split(b"$scope module ")[1:]:
        match = re.search(rb"\$var wire 1 (\S+) (Y|Q) \$end", block)
        if match:
            cell = block.split(b" ", 1)[0].decode()
            outputs[cell] = (match[1], cell + "/" + match[2].decode())

    # Functional pad delays are enough to identify the active half-cycle.
    # Replace the zero-delay logic's timestamps with the extracted arrivals.
    offset = capture_offset(header)
    edges = {(0, "link ^"): Counter(), (0, "link v"): Counter()}
    changes = data.split(b"\n$end\n", 1)[1]
    for event in changes.removeprefix(b"#").split(b"\n#"):
        stamp, _, values = event.partition(b"\n")
        edge = "link ^" if (int(stamp) + offset) % PERIOD_PS >= 17_000 else "link v"
        cycle = int(stamp) // PERIOD_PS if by_cycle else 0
        if (cycle, edge) not in edges:
            edges[cycle, edge] = Counter()
        edges[cycle, edge].update(line for line in values.splitlines() if line.startswith((b"0", b"1")))

    bins = Counter()
    for row in report.read_text().splitlines()[3:]:
        _, _, _, watts, name = row.split()
        # report_power escapes bus brackets in generated instance names.
        # Icarus scopes and report_arrival both use literal brackets.
        name = name.replace(r"\[", "[").replace(r"\]", "]")
        if name not in outputs or name in clock_cells or name.endswith((".pad", "_pad")) or not float(watts):
            continue
        code, pin = outputs[name]
        counts = {(cycle, edge, level): events[level + code] for (cycle, edge), events in edges.items()
                  for level in (b"0", b"1")}
        total = sum(counts.values())
        for (cycle, edge, level), count in counts.items():
            if not count:
                continue
            # Ingress data can change at the host launch without a falling-edge source flop.
            if edge == "link v" and (pin, edge, level) not in arrivals:
                edge = "host_forward ^"
            delay = round((arrivals[pin, edge, level] - reference) * 4) / 4
            key = (cycle, delay) if by_cycle else delay
            bins[key] += float(watts) * 1000 * count / total
    measured = sum(bins.values())
    if measured <= 0 or abs(measured - expected_mw) > 0.001 * expected_mw:
        raise ValueError(f"{vcd.name} assigned {measured} of {expected_mw} mW of non-clock logic")
    return [[time, power / measured] for time, power in sorted(bins.items())]


def clock_histogram(report, arrivals, reference, expected_mw, trace=None):
    """Allocate OpenSTA's per-window clock energy only over observed edges.

    OpenSTA already accounts for the AND enable. Dividing by active edges
    before replay prevents a second duty-factor discount. The ungated tree
    remains at full rate. Use the polarity of the clock path, since an
    enable launched on the falling edge can add a second STA data arc.
    """
    bins = Counter()
    domains = Counter()
    count = 0
    for line in report.read_text().splitlines()[3:]:
        _, _, _, watts, name = line.split()
        name = name.replace("\\", "")
        if trace is None:
            if not name.startswith("clk") or name == "clk_pad" or not float(watts):
                continue
            domain, rate = "link", 1.
        else:
            if name not in trace["cells"]:
                continue
            domain = trace["cells"][name]
            rate = sum(map(sum, trace["enable"][domain])) / 10
        if not rate:
            if float(watts):
                raise ValueError(f"Clock power on inactive branch {name}")
            continue
        if not float(watts):
            raise ValueError(f"No power for active clock cell {name}")
        pin = name + "/Y"
        rise, = [bit for bit in (b"0", b"1") if (pin, "link ^", bit) in arrivals]
        fall = b"0" if rise == b"1" else b"1"
        for edge, (label, bit) in enumerate((("link ^", rise), ("link v", fall))):
            offset = round(arrivals[pin, label, bit] - reference, 2)
            energy = float(watts) * 500 / rate
            domains[domain, edge, offset] += energy
            edge_rate = sum(trace["enable"][domain][edge])/5 if trace else 1.
            bins[offset] += energy * edge_rate
        count += 1
    mw = sum(bins.values())
    if mw <= 0 or abs(mw - expected_mw) > 0.001 * expected_mw:
        raise ValueError(f"Clock cells sum to {mw} mW, OpenSTA reported {expected_mw} mW")
    return {"cells": count, "bins": [[t, w/mw] for t, w in sorted(bins.items())],
            "mw": mw, "domain_bins_mw": [[d, e, t, w] for (d, e, t), w in sorted(domains.items())]}


def stimulus_sdc(layout, work):
    """Time only the simulated warm-reset stimulus, launched with the falling clock.

    Reset is asynchronous to the interface in signoff. The testbench drives
    it at a known edge. Expose that arc only in the waveform estimator.
    """
    text = (layout / "chip_top.sdc").read_text()
    pattern = r"(?m)^set_false_path\\\n\s*-from \[get_ports \{rst_n_PAD\}\]$"
    text, count = re.subn(pattern, "set_input_delay -clock [get_clocks link] -clock_fall 0 [get_ports rst_n_PAD]", text)
    if count != 1:
        raise ValueError("Expected one reset exception in the routed SDC")
    path = work / "reset-stimulus.sdc"
    path.write_text(text)
    return path


def estimate(work: Path, layout: Path, cfg: dict, activity: dict, *, warm_reset=False) -> dict:
    work, layout = work.resolve(), layout.resolve()
    sdc = stimulus_sdc(layout, work) if warm_reset else layout / "chip_top.sdc"
    base = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, "tt_025C_3v30")]
    base += [f"read_db {{{layout}/chip_top.odb}}", f"read_spef {{{layout}/signoff/spef/nom.spef}}",
             f"read_sdc {{{sdc}}}", "set_propagated_clock [all_clocks]"]

    def analyze(name):
        lines = base + [
            f"read_vcd -scope matmul_chip_tb/chip {{{work}/{name}.vcd}}",
            "report_power -digits 8",
            f"report_power -instances [get_cells *] -digits 8 > {name}-cells.rpt",
        ]
        if name == "busy":
            lines += [
                *clock_only_arcs(layout),
                "set sta_report_default_digits 8",
                "report_worst_slack -max",
                "foreach n {CLK Y Q} {",
                "    foreach p [get_pins -hierarchical */$n] {",
                '        puts "PIN [get_full_name $p]"',
                "        report_arrival $p",
                "    }",
                "}",
            ]
        log = run_openroad(work, name + "-edges", "\n".join(lines), threads=1)
        groups = [float(line.split()[4]) for line in log.splitlines()
                  if line.startswith(("Sequential ", "Combinational ", "Clock "))]
        if len(groups) != 3 or not re.search(r"Annotated [1-9]\d+ pin activities", log):
            raise ValueError(f"Missing {name} logic activity")
        return log, sum(groups[:2]) * 1000, groups[2] * 1000

    with ThreadPoolExecutor(2) as pool:
        (log, busy, clk_busy), (_, peak, clk_peak) = pool.map(analyze, ("busy", "high-activity"))
    times, reference = _arrivals(log)
    tree = activity["busy"]
    clocks = {}
    for window, expected in (("busy", clk_busy), ("high-activity", clk_peak)):
        trace = activity[window]
        if any(trace[k] != tree[k] for k in ("cells", "gates", "registers")):
            raise ValueError("Clock topology differs across windows")
        check = clock_histogram(work / f"{window}-cells.rpt", times, reference, expected, trace)
        clocks[window + "_mw"] = check["mw"]
        clocks[window + "_bins_mw"] = check["domain_bins_mw"]
        if window == "busy":
            clocks.update(cells=check["cells"], bins=check["bins"])
    result = {
        "scope": "TT nominal SPEF. Each cell's modeled power is split by VCD output transitions "
                 "and binned at midpoint STA arrivals relative to median register rise. "
                 "The five-cycle window ranks scalar toggles. Glitch timing, individual cycle "
                 "differences remain unmodeled. Register internal energy is estimated separately.",
        "peak_mw": peak,
        "busy_mw": busy,
        "clocks": clocks,
    }
    for name, mw in (("busy", busy), ("high-activity", peak)):
        result[name] = _histogram(work / f"{name}.vcd", work / f"{name}-cells.rpt", times, reference, mw, tree["cells"])
    return result
