# SPDX-License-Identifier: Apache-2.0
"""Check the selected physical design and its split-rail scheduling cases."""

import csv
import hashlib
import json
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STUDIES = Path(os.environ.get("POWER_STUDIES", ROOT / "artifacts/studies")).resolve()
SCHEDULE = STUDIES / "shohin-scheduling-2026-12-15"
DEF = "49c6f56fb7c3393c3277526aea7d49b338f3157f73d905b8d18bc3b4253d6ccf"
NET = "8d43a70bb1caf6077505d70117fc5580d63ed56e0df1db9bb5a531fa0ee8b71c"
EXTREMA = ("min_V", "max_V", "min_sram_V", "feed_min_V", "feed_max_V",
           "io_min_V", "io_max_V", "rise_min_V", "fall_min_V")
TAPS = ("uv_tap_margin_mV", "ov_tap_margin_mV", "skew_tap_margin_mV")

# Each key selects a five-cycle VCD interval and the rail/model corners to solve.
WINDOWS = {
    "fullserial": {
        4763: "hot cold alt halfL halfH altL",
        1919: "hot cold halfH",
        855: "hot cold alt",
        1377: "hot cold",
        3683: "hot cold",
        4598: "hot cold",
        6184: "hot cold halfH",
    },
    "full0": {1506: "hot alt halfL", 605: "cold halfH"},
}
SMOKE = (("fullserial", 4763, "hot"), ("fullserial", 1919, "cold"))


def rails(name, core, io, *samples):
    if not (3.030 <= core[0] <= core[1] <= 3.600 and 3.000 <= io[0] <= io[1] <= 3.630
            and all(3.030 <= v <= 3.600 for v in samples)):
        raise ValueError(f"{name} outside rail screen or invalid extrema")


def index(group):
    return 38 if group in ("cold", "halfH") else 33


def check(key, data):
    tag, _, group = key
    if not all(math.isfinite(float(v)) for v in data.values()):
        raise ValueError(f"{key} non-finite sample")
    for k, limit in (("residual", 1e-7), ("kcl_A", 1e-7), ("iteration_error_V", 1e-5)):
        if not 0 <= data[k] < limit:
            raise ValueError(f"{key} solver {k}")
    if min(data[k] for k in TAPS) < 0 or any(data[a] > data[b] for a, b in
            (("min_V", "max_V"), ("feed_min_V", "feed_max_V"), ("io_min_V", "io_max_V"))):
        raise ValueError(f"{key} invalid tap or rail extrema")
    lo = min(data[k] for k in ("min_V", "min_sram_V", "feed_min_V", "rise_min_V", "fall_min_V"))
    hi = max(data["max_V"], data["feed_max_V"])
    margin = min(lo - 3.030, 3.600 - hi, data["io_min_V"] - 3.000, 3.630 - data["io_max_V"])
    # Overlap at these endpoints is deliberately retained as a negative control.
    if tag == "full0" and group in ("alt", "halfL", "halfH"):
        if margin >= 0:
            raise ValueError(f"{key} missing expected overlap excursion")
    else:
        rails(key, (lo, hi), (data["io_min_V"], data["io_max_V"]))
    return 1000 * margin


def evidence(base, key, expected, *, saved=False):
    tag, start, group = key
    capture = f"s{tag}t{start}c{index(group)}"
    label = f"r14f{capture}{group}"
    path = base / "study/results" / label
    a = json.loads((path / "result.json").read_text())
    b = json.loads((path / "checked.json").read_text())
    r, m = b["row"], b["metrics"]
    cap = base / "windows" / f"{capture}.json" if saved else (
        base / "work/replay/restored/solver/data" / capture / "complete.json")
    c = json.loads(cap.read_text())
    if ((a["netlist"], a["layout"], a["tag"]) != (NET, DEF, m["tag"])
            or (r["tag"], r["offset"], r["rail"]) != key
            or (r["label"], r["cap_key"], r["period"], r["cap"]) != (label, c["digest"], 40, 1000)
            or a["high_activity"]["first_cycle_zero_based"] != start
            or c["activity"]["status"] != "PASS" or c["activity"]["forced_gate_pins"]
            or a["commands"] != c["activity"]["sram_commands"]
            or (float(m["step_ps"]), int(m["probes"])) != (2.5, 39241)):
        raise ValueError(f"{label} activity, model or layout mismatch")
    if not saved:
        original = json.loads((SCHEDULE / "study/results" / label / "checked.json").read_text())
        # The capture digest includes generated files with run-specific paths.
        if r != dict(original["row"], cap_key=c["digest"]):
            raise ValueError(f"{label} changed electrical inputs")
    data = {k: float(m[k]) for k in ("residual", "kcl_A", "iteration_error_V")}
    if saved and any(v != expected[k] for k, v in data.items()):
        raise ValueError(f"{label} archived convergence metrics changed")
    for k in EXTREMA + TAPS:
        data[k] = a[k]
        tol = 1e-6 if k in EXTREMA else 1e-3  # 1 µV, including mV taps
        if (k in EXTREMA and float(m[k]) != a[k]) or abs(data[k] - expected[k]) > tol:
            raise ValueError(f"{label} {k} changed from {expected[k]} to {data[k]}")
    return check(key, data)


def cases():
    release = json.loads((ROOT / "releases/gf180mcu/manifest.json").read_text())
    route = release["route"]
    table = HERE / "windows.csv"
    if hashlib.sha256(table.read_bytes()).hexdigest() != release["integration"][table.relative_to(ROOT).as_posix()]:
        raise ValueError("Power table does not match release manifest")
    if (route["chip_top.def"], route["chip_top.pnl.v"]) != (DEF, NET):
        raise ValueError("Power results belong to a different route")
    data = {}
    with table.open() as f:
        for row in csv.DictReader(f):
            key = row.pop("tag"), int(row.pop("first")), row.pop("group")
            if key in data:
                raise ValueError(f"Duplicate power case {key}")
            data[key] = {k: float(v) for k, v in row.items()}
    wanted = {(t, n, g) for t, windows in WINDOWS.items()
              for n, groups in windows.items() for g in groups.split()}
    if data.keys() != wanted:
        raise ValueError(f"Unexpected power coverage {data.keys() ^ wanted}")
    margins = {k: check(k, v) for k, v in data.items()}
    if SCHEDULE.exists():
        for key, row in data.items():
            evidence(SCHEDULE, key, row, saved=True)
        print("Matched local scheduling evidence.")
    else:
        print("Compact saved results only. Private scheduling study unavailable.")
    for key in SMOKE:
        print(f"Serialized {key[2]} cycle {key[1]} rail margin {margins[key]:+.3f} mV")
    print("21 serialized cases and 5 overlap controls, including 3 expected excursions.")
    return data


if __name__ == "__main__":
    cases()
