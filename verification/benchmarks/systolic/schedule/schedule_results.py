# SPDX-License-Identifier: Apache-2.0
"""Reduce the grant and clock experiments to comparable rail envelopes."""

import argparse
import csv
from itertools import product
from pathlib import Path

from core import BASE, OUT, read

WINDOWS = {
    "guard": ("b1-write-fp", "meta-fp-mac", "b1-write-snapshot"),
    "serial": ("fixed", "meta-fp-mac"),
    "meta": ("fixed", "meta-fp-mac", "b1-write-fp", "b1-write-snapshot"),
    "early": ("fixed", "meta-fp-mac", "b1-write-fp"),
    "quiet": ("fixed", "meta-fp-mac", "b1-write-fp", "b1-write-snapshot"),
}
CASE = "q8-step_b1-write-fp"


def envelope(path, name, shift=0, grid=False):
    with (path / (name + ".csv")).open() as f:
        rows = list(csv.DictReader(f))
    assert all(r["case"] == name and int(r.get("shift_ps", 0)) == shift for r in rows)
    lo, hi = (3.42877, 3.46323)
    a, b = (3.2835, 3.3165)
    expected = (
        set(product(("Au", "Cu"), (lo, hi), (a, b), ("aligned", "routed"), range(4)))
        if grid
        else {
            ("Au", lo, a, "aligned", 2),
            ("Cu", lo, b, "aligned", 2),
            ("Cu", hi, b, "aligned", 2),
            ("Cu", hi, a, "routed", 0),
        }
    )
    samples = {
        (r["wire"], float(r["core_V"]), float(r["io_V"]), r["skew"], int(r["index"])) for r in rows
    }
    assert samples == expected and len(rows) == len(samples)
    return {
        k: func(float(r["cycle_" + k]) for r in rows)
        for k, func in [
            ("rise_min_V", min),
            ("fall_min_V", min),
            ("max_V", max),
            ("min_sram_V", min),
        ]
    }


def screens(path):
    for mode, windows in WINDOWS.items():
        tag = "q8-step" if mode == "guard" else "q8-step_" + mode
        census = read(BASE / tag / "census.json")
        assert census["operations"]["b1-write"] == 1024
        if mode == "early":
            assert census["search"]["b1-write-snapshot"]["count"] == 0
        for label in (*windows, "peak"):
            name = tag + "_" + label
            meta = read(BASE / name / "activity.json")
            first = meta["high_activity"]["first_cycle_zero_based"]
            if label == "peak":
                expected = read(BASE / tag / "activity.json")["high_activity"][
                    "first_cycle_zero_based"
                ]
            else:
                expected = 534 if label == "fixed" else census["search"][label]["first"]
            assert first == expected
            yield dict(
                policy=mode,
                window=label,
                first=first,
                writes=meta["sram_commands"].count([1, "write"]),
                **envelope(path / "screens", name),
            )
    yield dict(
        policy="idle-current-only",
        window="b1-write-fp",
        first=534,
        writes=0,
        **envelope(path / "idle", CASE),
    )
    for shift in (0, -250, -350):
        yield dict(
            policy="guard",
            window=f"grid{shift:+d}ps",
            first=534,
            writes=4,
            **envelope(path / f"grid{shift}", CASE, shift, True),
        )


def feedback(folder):
    for name in (
        "trim-min",
        "trim-max",
        "deferred-min",
        "early-min",
        "handoff-min",
        "fp350-min",
        "fp350-max",
    ):
        d = folder / name
        check = read(d / "check.json")
        result = read(d / "result.json")
        params = read(d / "params.json")
        assert read(d / "op.json")["pass_dc"]
        assert (params["step_ps"], params["minbreak_ps"]) == (
            (6.25, 0.75) if name == "early-min" else (12, 0.5)
        )
        assert check["ready_ok"] and check["error_mV"] < 0.35 and check["residual"] < 1e-7
        assert result["passes_current_check"] and result["bus_ok"] and result["io_ok"]
        assert params["io_V"] == 3.3165 and params["index"] == 2 and params["launch"] == "aligned"
        assert params["case_args"]["dc"] == (3.42877 if name.endswith("-min") else 3.46323)
        assert params["window"] == {
            "deferred-min": "q8-step_quiet_meta-fp-mac",
            "early-min": "q8-step_early_meta-fp-mac",
            "handoff-min": "q8-step_quiet_b1-write-snapshot",
        }.get(name, CASE)
        yield {
            "case": name,
            "first": params["capture"]["first_cycle_zero_based"],
            "source_V": params["case_args"]["dc"],
            "min_V": round(result["core"]["min_V"], 7),
            "max_V": round(result["core"]["max_V"], 7),
            "min_ns": round(result["core"]["t_min_ns"], 4),
            "min_sram_V": round(result["sram"]["min_V"], 7),
            "step_ps": params["step_ps"],
            "replay_error_mV": round(check["error_mV"], 5),
        }


def readback():
    for offset, tight, low in ((0, False, 3.42877), (-350, False, 3.42877), (-350, True, 3.437385)):
        folder = OUT / f"readback{offset}{'-tight' if tight else ''}"
        r = read(folder / "return-q8-readback-ff-data-12-split-low-index0/review.json")
        assert r["upstream_V"] == low and r["io_upstream_V"] == 3.2835
        assert r["case"] == "q8-readback" and r["index"] == 0 and r["launch"] == "ff-data"
        assert r["dc"]["pass_dc"] and r["passes_current_check"] and r["io_screen"]
        assert not r["rx_crossing_errors"]
        yield {
            "shift_ps": offset,
            "source_V": low,
            "min_V": round(r["core"]["min_V"], 7),
            "max_V": round(r["core"]["max_V"], 7),
            "min_ns": round(r["core"]["t_min_ns"], 4),
            "min_sram_V": round(r["sram"]["min_V"], 7),
            "rx_min_V": round(r["rx_min_V"], 6),
            "rx_max_V": round(r["rx_max_V"], 6),
            "rx_crossing_errors": len(r["rx_crossing_errors"]),
        }


def save(path, entries):
    rows = list(entries)
    with path.open("x") as f:
        out = csv.DictWriter(f, rows[0], lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    a = p.parse_args()
    if not __debug__:
        p.error("Enable assertions")
    save(a.work / "schedule-rails.csv", screens(a.work))
    save(a.work / "return-spice.csv", readback())
    save(a.work / "schedule-spice.csv", feedback(OUT / "calibration/runs"))
