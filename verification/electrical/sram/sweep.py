"""Run a serial branch sensitivity matrix, stopping on any unverified waveform."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--out", type=Path, required=True)
ap.add_argument("--rail", type=Path, required=True)
ap.add_argument("--ngspice", default="ngspice")
ap.add_argument("--explicit", action="store_true")
ap.add_argument("--skew-ns", type=float, default=-1.27773333)
ap.add_argument("--offset-ns", type=float, default=3.65, help="Extra delay for phase-stress cases only")
a = ap.parse_args()
a.out.mkdir(parents=True, exist_ok=True)
peak = ["--offset-ns", str(a.offset_ns)]
peak_read = [*peak, "--read-first"]
cases = {
    "reference": ["--fixed", "3.3"],
    "floor": ["--fixed", "3.0"],
    "mixed": [],
    "mixed-inverse": ["--initial", "0"],
    "read-first": ["--read-first"],
    "peak-write": peak,
    "peak-read": peak_read,
    "peak-read-fine": [*peak_read, "--step", "10"],
    "peak-read-fast": [*peak_read, "--corner", "ff", "--temp", "-40"],
    "peak-read-fs": [*peak_read, "--corner", "fs"],
    "peak-read-sf": [*peak_read, "--corner", "sf"],
    "short-weak-write": ["--width", "2", "--ron", "500"],
}
if a.explicit:
    cases["explicit"] = ["--explicit"]
results = {}
for name, options in cases.items():
    run = a.out / name
    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("bitline.py")),
            "--out",
            str(run),
            "--rail",
            str(a.rail),
            "--ngspice",
            a.ngspice,
            "--skew-ns",
            str(a.skew_ns),
            *options,
        ],
        check=True,
    )
    r = json.loads((run / "result.json").read_text())
    assert r["passed"]
    ops = r["operations"]
    results[name] = {
        "supply_V": r["supply_V"],
        "site": r["site"],
        "min_read_diff_V": min(x["read_diff_1ns_V"] for x in ops if x["operation"] == "read"),
        "max_write_ns": max(x["write_ns"] for x in ops if x["operation"] == "write"),
        "max_disturb_V": max(x["disturbed_low_V"] for x in ops if x["operation"] == "read"),
        "held_margin_V": min(x["held_margin_V"] for x in ops),
        "unselected_margin_V": r["unselected_margin_V"],
    }
(a.out / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
