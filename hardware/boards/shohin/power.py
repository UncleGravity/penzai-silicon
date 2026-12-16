"""Check the P4 carrier and optionally rerun its behavioral regulator startup model."""

import argparse
import csv
import hashlib
import json
import math
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path("build/boards/shohin")
CORE_TOL = 0.002
IO_TOL = 0.0025


def check_static():
    with (HERE / "bom.csv").open() as stream:
        values = {
            ref: row["Value"]
            for row in csv.DictReader(stream)
            for ref in row["Designator"].split(",")
        }

    def ohms(ref):
        return float(values[ref].replace("k", ".").rstrip("R")) * (
            1000 if "k" in values[ref] else 1
        )

    ratio = ohms("R20") / ohms("R21")
    core, io = ohms("R23"), ohms("R26")
    # Initial tolerance plus a 45 °C excursion. R21 has the lower temperature coefficient.
    e = 0.001 + 25e-6 * 45 * 1.001
    b = 0.001 + 10e-6 * 45 * 1.001

    def output(r, sign):
        # Reference initial, temperature, assembly, early drift and line allowances.
        ref = 3.3 * (1 + sign * (200 + 330 + 200 + 25 + 20) * 1e-6) + sign * 30e-6
        base = ref * (1 + ratio * (1 + sign * e) / (1 - sign * b))
        return base + 100e-6 * (1 + sign * 0.02) * r * (1 + sign * e) + sign * 0.002

    for name, r, target, tolerance, rating in (
        ("VCORE", core, 3.4002, CORE_TOL, 100),
        ("VIO", io, 3.3741, IO_TOL, 110),
    ):
        if not math.isclose(3.3 * (1 + ratio) + 100e-6 * r, target):
            raise SystemExit(f"Unexpected {name} divider")
        worst = 1000 * max(abs(output(r, s) - target) for s in (-1, 1))
        limit = 1000 * target * tolerance
        fault = 5500 / (r * (1 - e))  # mA at 5.5 V
        print(
            f"{name} {target:.4f} V, DC error {worst:.3f} / {limit:.3f} mV, "
            f"SET fault {fault:.2f} mA, {fault * 5.5:.2f} / {rating} mW"
        )
        if worst > limit or fault >= 20 or fault * 5.5 >= rating:
            raise SystemExit(f"{name} exceeds DC or SET limits")
    return 1 + ratio, core, io


def check_saved():
    review = json.loads((HERE / "carrier.json").read_text())
    for path, digest in review["inputs"].items():
        if hashlib.sha256((HERE / path).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"{path} changed. Review the board results before reuse.")
    ramp = review["startup"]
    if (
        ramp["normal_pass_36"] != 36
        or ramp["faults_48"] != 48
        or ramp["tracking_min_dynamic_mV"] <= 0
    ):
        raise SystemExit("Saved startup screen failed")
    print(
        f"Saved startup guard {ramp['tracking_min_dynamic_mV']:.2f} mV across 36 ramps, 48 faults detected."
    )
    for group, corners in (("matched", 3), ("limits", 6)):
        for leg, count in (("H", 36), ("B", 10)):
            stats = review["receiver"][group][leg]
            if (
                stats["cases"] != count * corners
                or stats["midpoint_repeats"]
                or stats["clock_repeats"]
            ):
                raise SystemExit(f"Channel failure in {group} {leg}")
            print(
                f"Saved {leg} {group} cases {stats['cases']}, repeated pin thresholds {stats['pin_repeats']}"
            )
    return ramp


def simulate(folder, gain, core, io, signs, profile, delays):
    """Open-loop comparator model. Time zero is RUN after V5 and the reference settle."""
    import numpy as np

    sc, si = signs
    case, vc, vi, ramp, v5 = profile
    delay_c, delay_i = delays
    deck = f"""Shohin common ramp, independent SET and startup skew
V5 v5 0 {v5}
Vstep in 0 pulse(0 3.3 0 100n 100n 50m 100m)
R16 in x 1k
R19 x ramp 4.7k
C17 ramp 0 {ramp}n
R44 ramp pos 1k
E6 bus 0 pos 0 {gain}
"""
    for name, rset, cap, delay, error in (
        ("c", core, vc, delay_c, sc * CORE_TOL),
        ("i", io, vi, delay_i, si * IO_TOL),
    ):
        deck += f"""
V{name}on en{name} 0 pulse(0 1 {delay}u 0.5u 0.5u 50m 100m)
B{name}set 0 s{name} i=100u*v(en{name})
R{name}set bus s{name} {rset}
C{name}set s{name} 0 10n
B{name}ldo 0 {name} i=v(en{name})*min(0.16,max(0,(v(s{name})*{1 + error}-v({name}))/0.05))
R{name}pre {name} 0 470
R{name}pg {name} 0 53510
C{name}out {name} 0 {cap}u
R{name}h {name} {name}hi 10k
R{name}l {name} {name}lo 10k
R{name}up v5 {name}hi 470k
R{name}g {name}lo 0 470k
C{name}h {name}hi 0 100p
C{name}l {name}lo 0 100p
"""
    deck += """
.control
set wr_singlescale
save all @bcldo[i] @bildo[i]
tran 1u 25m 0 1u
wrdata trace v(c) v(i) v(chi) v(clo) v(ihi) v(ilo) @bcLdo[i] @biLdo[i]
quit
.endc
.end
"""
    (folder / "start.cir").write_text(deck)
    subprocess.run(
        ["ngspice", "-n", "-b", "start.cir"],
        cwd=folder,
        stdout=subprocess.DEVNULL,
        check=True,
    )
    t, c, i, ch, cl, ih, il, ic, ii = np.loadtxt(folder / "trace").T
    if t[-1] < 0.024999 or not np.isfinite([c, i, ch, cl, ih, il, ic, ii]).all():
        raise SystemExit("Incomplete ngspice startup trace")
    guard = np.minimum(ch - il, ih - cl)
    trip = np.flatnonzero(guard < 0)
    ready = np.flatnonzero(np.minimum(c, i) > 3.34072)
    fault = max(delays) > 25
    if bool(len(trip)) != fault or (not fault and not len(ready)):
        raise SystemExit(f"Startup failure in {case}, delays {delays}, signs {signs}")
    delta = i - c
    return {
        "case": case,
        "core_sign": sc,
        "io_sign": si,
        "delay_c_us": delay_c,
        "delay_i_us": delay_i,
        "first_trip_us": round(t[trip[0]] * 1e6, 2) if fault else None,
        "min_headroom_mV": round(guard.min() * 1000, 2),
        "both_UV_ms": None if fault else round(t[ready[0]] * 1000, 3),
        "min_io_minus_core_mV": None if fault else round(delta.min() * 1000, 3),
        "max_io_minus_core_mV": None if fault else round(delta.max() * 1000, 3),
    }


def replay(settings, reference):
    # Effective output capacitors in µF, C17 in nF, input in V. Delays in µs.
    profiles = [
        ("typ", 41.16, 38.496, 470, 5),
        ("fast", 28.17, 44.2, 330, 4.75),
        ("slow", 47, 27.242, 520, 5.15),
    ]
    delays = [(0, 0), (25, 0), (0, 25), (100, 0), (0, 100), (50000, 0), (0, 50000)]
    OUT.mkdir(parents=True, exist_ok=True)

    def run(case):
        with tempfile.TemporaryDirectory(dir=OUT) as folder:
            return simulate(Path(folder), *settings, *case)

    cases = product(product((-1, 1), repeat=2), profiles, delays)
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(run, cases))
    path = OUT / "startup.csv"
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    good = [r for r in rows if r["first_trip_us"] is None]
    faults = [r for r in rows if r["first_trip_us"] is not None]
    results = {
        "normal_pass_36": len(good),
        "tracking_min_dynamic_mV": min(r["min_headroom_mV"] for r in good),
        "latest_UV_ms": max(r["both_UV_ms"] for r in good),
        "faults_48": len(faults),
        "latest_fault_us": max(r["first_trip_us"] for r in faults),
        "dV_min_mV": min(r["min_io_minus_core_mV"] for r in good),
        "dV_max_mV": max(r["max_io_minus_core_mV"] for r in good),
    }
    for key, value in results.items():
        if not math.isclose(value, reference[key], abs_tol=0.001):
            raise SystemExit(
                f"Startup regression in {key}, expected {reference[key]}, got {value}"
            )
    print(f"ngspice matched the saved ramp and fault summary. See {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", action="store_true", help="Run the ngspice startup sweep"
    )
    args = parser.parse_args()
    settings = check_static()
    reference = check_saved()
    if args.replay:
        replay(settings, reference)
    print("Check coupled die voltage and bridge timing separately.")
