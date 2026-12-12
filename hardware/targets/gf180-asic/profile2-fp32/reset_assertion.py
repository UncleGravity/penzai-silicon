"""Check software warm reset between the last clock and restart, with U8 enabled.

Use reset_timing.py for the same channel and route first. Power loss, hard
disarm and rail ramps do not have this controlled clock sequence.
"""

import argparse
import csv
import json
import re
from pathlib import Path

from implement import digest, read_json
from reset_timing import LINK, channel_rows, sta


def pin_delay(report, host, mode, polarity):
    text = report.read_text()
    if (
        f"{mode.title()} at {host} Process Corner" not in text
        or not re.search(r"Source:\s+\S+/u_host/link_rst_n_reg/C\b", text)
        or not re.search(rf"\b{polarity}\s+reset_n \(OUT\)", text)
    ):
        raise ValueError(f"Wrong pin path in {report}")
    (time,) = re.findall(
        r"net \(fo=0\)\s+[-\d.]+\s+([-\d.]+)\s+reset_n\s*$", text, re.MULTILINE
    )
    (uncertainty,) = re.findall(r"Clock Uncertainty:\s+([\d.]+)ns", text)
    return float(time) + (1 if mode == "max" else -1) * float(uncertainty)


def pin_arrival(report, pin, sign):
    """Input arrival accumulated on the net immediately above the pin."""
    lines = report.read_text().splitlines()
    (uncertainty,) = [
        float(m[1])
        for line in lines
        if (m := re.search(r"Clock Uncertainty:\s+([\d.]+)ns", line))
    ]
    (net,) = [
        lines[i - 1]
        for i, line in enumerate(lines)
        if re.search(rf"/{pin}(?:\s|$)", line) and "SLICE_" in line
    ]
    if "net (fo=" not in net or "routed" not in net:
        raise ValueError(f"Review net delay to {pin} in {report}")
    return float(net.split()[-2]) + sign * uncertainty


def clock_stop(directory, route, route_hashes):
    # Compare asynchronous assertion at the clear pin against the real
    # launch clock arrivals. Vivado includes the +1/+4 ns static phases.
    def clock_report(name):
        path = route / name
        if route_hashes.get(name) != digest(path):
            raise ValueError(f"Missing or changed bridge clock report: {name}")
        return path

    windows = []
    for host in ("Slow", "Fast"):
        for branch in ("early", "late"):
            reg = f"link_clock_{branch}_reg"
            earliest = pin_arrival(
                directory / f"stop-{host}-min-{reg}.rpt", reg + "/CLR", -1
            )
            latest = pin_arrival(
                directory / f"stop-{host}-max-{reg}.rpt", reg + "/CLR", 1
            )
            prev = pin_arrival(
                clock_report(f"clock-{host}-max-fall-{branch}.rpt"), reg + "/C", 1
            )
            future = pin_arrival(
                clock_report(f"clock-{host}-min-rise-{branch}.rpt"), reg + "/C", -1
            )
            # The falling decision was launched at base +20, CTRL at +30,
            # and the next potential rise would be launched at +40.
            windows.append(
                {
                    "host": host,
                    "branch": branch,
                    "after_final_fall_ns": 10 + earliest - prev,
                    "before_next_rise_ns": 10 + future - latest,
                }
            )
    if (
        min(min(w["after_final_fall_ns"], w["before_next_rise_ns"]) for w in windows)
        <= 0
    ):
        raise ValueError(f"Clock stop may race a launch: {windows}")
    return windows


def host_paths(directory):
    launch = {}
    for host in ("Slow", "Fast"):
        bounds = {}
        for mode in ("min", "max"):
            prefix = f"stop-{host}-{mode}-"
            internal = (directory / (prefix + "register.rpt")).read_text()
            if (
                "asic_rst_n_reg/C" not in internal
                or "link_rst_n_reg/D" not in internal
                or f"{mode.title()} at {host} Process Corner" not in internal
            ):
                raise ValueError(f"Missing software reset path at {host} {mode}")
            slacks = re.findall(r"Slack \(MET\)\s*:\s*([-\d.]+)ns", internal)
            if not slacks or "VIOLATED" in internal:
                raise ValueError(f"Check CTRL to socket register at {host} {mode}")
            bounds[f"register_{mode}"] = min(map(float, slacks))
            for tag, polarity in (("reset", "f"), ("release", "r")):
                file = directory / (prefix + tag + ".rpt")
                bounds[f"{tag}_{mode}"] = pin_delay(file, host, mode, polarity)
        launch[host.upper()] = bounds
    return launch


def margins(bridge, replay, release, channel, launch):
    transport = {
        r["polarity"]: r
        for r in read_json(LINK / "transport.json")["rows"]
        if r["signal"] == "link_clk"
    }
    pads = {
        (r["edge"], r["corner"]): r
        for r in read_json(LINK / "forward.json")["rows"]
        if r["signal"] == "link_clk"
    }
    clocks = {(r["corner"], r["edge"]): r for r in bridge["clock_edges"]}
    for name in sta.CORNERS:
        rc, pvt = name.split("_")[:2]
        delta = read_json(replay / f"delta/link_clk-{pvt}/result.json")[rc]
        rst = channel[name, "fall"]
        for host, t in launch.items():
            for edge, phase in (("rise", 0), ("fall", 23)):
                clk = clocks[host, edge]
                board, pad = transport[edge], pads[edge, pvt]
                early = (
                    clk["min_or_hold_ns"]
                    + board["early_ns"]
                    + 1.0
                    + pad["early_ns"]
                    + delta[edge]["delta_ns"]
                )
                late = (
                    clk["max_or_setup_ns"]
                    + board["late_ns"]
                    + 5.6
                    + pad["late_ns"]
                    + delta[edge]["delta_ns"]
                )
                # Relative to the accepted CTRL at +30 ns, reset launches at
                # +10 ns, restart at +110 ns. Clock delays include +1 ns.
                first = 30 + 10 + t["reset_min"] + rst["early_ns"] - (phase + late)
                last = 10 + t["reset_max"] + rst["late_ns"] - (110 + phase + early)
                limits = release["paths"][name]["assertion_" + edge]
                yield {
                    "asic": name,
                    "host": host,
                    "edge": edge,
                    "last_hold_ns": first
                    - limits["hold"]["reset_minus_clock_limit_ns"],
                    "next_setup_ns": limits["setup"]["reset_minus_clock_limit_ns"]
                    - last,
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stop",
        type=Path,
        required=True,
        help="Digital stop.json from verify-clock-stop",
    )
    parser.add_argument(
        "--reports",
        type=Path,
        required=True,
        help="Vivado stop_paths.tcl report directory",
    )
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--channel", type=Path, required=True)
    parser.add_argument(
        "--release",
        type=Path,
        required=True,
        help="Routed reset.json from reset_timing.py",
    )
    args = parser.parse_args()
    stop = read_json(args.stop)
    if stop["warm_assert_ps"] != [10000] * 4 or stop["warm_restart_ps"] != [111000] * 4:
        raise ValueError("Unexpected software reset sequence")
    release = read_json(args.release)
    review = args.replay / "bridge-review.json"
    bridge = read_json(review)
    route = Path(bridge["route"])
    receipt = args.reports / "checkpoint-hash.txt"
    checkpoint = digest(route / "routed.dcp")
    if (
        checkpoint != bridge["route_sha256"]["routed.dcp"]
        or checkpoint not in receipt.read_text().lower()
    ):
        raise ValueError("Changed routed checkpoint")
    if (
        digest(route / "source_files.tsv")
        != bridge["export"]["manifest"]["source_sha256"]
    ):
        raise ValueError("Changed Vivado source manifest")
    with (route / "source_files.tsv").open() as stream:
        sources = {
            Path(r["path"]).name: r["sha256"]
            for r in csv.DictReader(stream, delimiter="\t")
        }
    tested = {Path(k).name: v for k, v in stop["inputs"].items()}
    rtl = {k: v for k, v in sources.items() if k.endswith((".sv", ".v"))}
    # The original input-only reports predate the IRQ mode field.
    mode = bridge.get("irq_mode", "legacy_input")
    if mode not in {"polling_guard", "legacy_input"} or mode != stop.get("irq_mode", "legacy_input"):
        raise ValueError("Clock stop and routed bridge used different IRQ modes")
    required = {"kr260_asic_bridge_top.v", "axi_asic_bridge.sv", "kr260_sample_clock.sv", "stream_link_host.sv"}
    if mode == "legacy_input":
        required.add("irq_level_filter.sv")
    if set(rtl) != required or any(tested.get(k) != v for k, v in rtl.items()):
        raise ValueError("Clock stop and implementation used different RTL")
    inputs = {Path(k).resolve(): v for k, v in release["inputs"].items()}
    if any(inputs.get(p.resolve()) != digest(p) for p in (review, args.channel)):
        raise ValueError("Host or channel changed since the reset timing check")
    (odb,) = [p for p in inputs if p.name == "chip_top.odb"]
    channel = channel_rows(
        args.channel, odb.parent, args.replay, release["comparison_r67_ohm"]
    )
    launch = host_paths(args.reports)
    rows = list(margins(bridge, args.replay, release, channel, launch))
    worst = {
        k: min(rows, key=lambda r: r[k]) for k in ("last_hold_ns", "next_setup_ns")
    }
    # Include pin-specific uncertainty in the release screen as well.
    for kind, mode in (("setup", "max"), ("hold", "min")):
        key = f"release_{kind}_ns"
        for row in release["cases"]:
            extra = (
                launch[row["host"]]["release_" + mode] - row[f"reset_launch_{mode}_ns"]
            )
            row[key] = row[f"routed_{kind}_ns"] + (-extra if mode == "max" else extra)
        worst[key] = min(release["cases"], key=lambda r: r[key])
    files = [
        args.stop,
        args.release,
        review,
        args.channel,
        receipt,
        *sorted(args.reports.glob("stop-*.rpt")),
    ]
    result = {
        "scope": __doc__,
        "launch": launch,
        "worst": worst,
        "rows": rows,
        "inputs": {str(p): digest(p) for p in files},
        "clear_windows": clock_stop(args.reports, route, bridge["route_sha256"]),
        "channel_screen": release["channel_screen"]["status"],
    }
    args.release.with_name("controlled-assertion.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print({k: r[k] for k, r in worst.items()})
    if (
        len(rows) != 36
        or len(release["cases"]) != 18
        or not all(r[k] >= 0 for k, r in worst.items())
    ):
        raise SystemExit("Check controlled reset timing")


if __name__ == "__main__":
    main()
