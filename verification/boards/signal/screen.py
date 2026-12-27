"""Audit both KR260 routes against the measured Shohin carrier and ASIC timing."""

import argparse
import csv
import json
from math import isfinite
from pathlib import Path

from hardware.boards.shohin.revision import HERE, REFERENCE, check_inputs

DATA = Path(__file__).with_name("margins.json")
PROFILES = {"bringup": (40, 43.5, 46.5, 50), "centered": (23, 21, 19.5, 17)}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def audit(name, data, mapping):
    require(data["sha256"] == REFERENCE, "timing belongs to another PCB")
    require(tuple(data["phases"]) == PROFILES[name], "launch group mismatch")
    pins = data["pins"]
    require(
        len(pins) == len(mapping) == 44
        and {p: a for p, a, *_ in pins} == {p: a for p, (a, _) in mapping.items()},
        "missing, duplicated or swapped pin",
    )
    margins = [data["pulse"][edge] for edge in ("high", "low")]
    margins.extend(data["fpga"])
    for pair in [data["asic"], *(data["reset_edges"][k] for k in ("reset_n", "assert_rise", "assert_fall"))]:
        margins.extend([pair["setup"], pair["hold"]])
    margins.extend(v for _, _, setup, hold in pins for v in (setup, hold))
    require(all(isfinite(v) and v > 0 for v in margins), "setup, hold or pulse failed")
    reset = data["reset"]
    require(reset["passed"] and isfinite(data["immediate_ns"]), "reset failed")
    if name == "centered":
        require(
            reset["diagnostic_failures"] == 35
            and reset["bits"] == [0, 4, 5, 6]
            and data["immediate_ns"] < 0 < reset["minimum_settling_ns"] < 40
            and abs(reset["minimum_settling_ns"] - data["immediate_ns"] - 40) < 1e-6
            and min(data["hot_pulse"].values()) < 0,
            "reset or hot control changed",
        )
    else:
        require(not reset["diagnostic_failures"] and data["immediate_ns"] > 0, "slow reset failed")
    for direction in ("forward", "return"):
        group = [r for r in pins if mapping[r[0]][1] == direction]
        worst = [min(group, key=lambda r: r[i]) for i in (2, 3)]
        print(
            name,
            direction,
            "setup / hold (ns)",
            " / ".join(f"{r[i]:.3f} {r[0]}" for i, r in enumerate(worst, 2)),
        )
    print(name, "pulse margin (ns)", data["pulse"], "FPGA setup/hold (ns)", data["fpga"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="Check both recomposed profiles")
    args = parser.parse_args()
    channels = check_inputs()["channels"]
    require(
        channels["stimuli"] == channels["resolved"] == 660 and channels["all_finite"]
        and channels["midpoint_repeats"] == []
        and channels["clock_repeats"] == channels["clock_pulse_issues"] == channels["ground_gaps"] == 0,
        "incomplete or failing waveform or reference-plane screen",
    )
    with (HERE / "host.csv").open() as f:
        mapping = {
            r["signal"]: (r["socket_signal"], r["connection"])
            for r in csv.DictReader(f)
            if r["connection"] in ("forward", "return") and r["signal"] not in ("link_clk", "reset_n")
        }
    data = json.loads(DATA.read_text())
    require(data["bringup"]["channel_id"] == data["centered"]["channel_id"], "different channel graphs")
    for name in PROFILES:
        if args.replay:
            fresh = json.loads((args.replay / name / "profile.json").read_text())
            require(fresh == data[name], f"{name} differs from saved timing")
        audit(name, data[name], mapping)
    print("Sampled channels. Check threshold rebounds on the bench, especially RVALID at J6.2.")
    print("Four reset and four settling clocks required. Immediate reset and 125 C pulse stress fail at 25 MHz.")


if __name__ == "__main__":
    main()
