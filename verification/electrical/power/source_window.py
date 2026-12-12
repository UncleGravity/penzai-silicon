"""Screen the feasible source interval from two matched nonlinear I/O runs and the Q8 write controls."""

import argparse
from pathlib import Path

from core import LAYOUT, OUT, ROOT, digest, read, write


def interval(lo, hi):
    return {"min_source_V": lo, "max_source_V": hi, "width_mV": 1000 * (hi - lo)}


def screen(low, high, midpoint=None):
    assert low["solver"] == high["solver"]
    assert low["simulator_sha256"] == high["simulator_sha256"]
    assert low["pex_sha256"]["pad.inc"] == high["pex_sha256"]["pad.inc"]
    assert low["proof"] == high["proof"]
    assert len(low["runs"]) == len(high["runs"]) == 4
    x, y = low["source_V"], high["source_V"]
    assert (x, y) == (3.294495, 3.442)
    r, s = low["ring_raw"], high["ring_raw"]

    # Two independent affine fits to the minimum and maximum envelopes.
    # Do not assume the same pin or time sets both envelopes.
    def crossing(key, limit):
        assert r[key] < s[key]
        # Keep the interval inside the measured supply range. A limit
        # met at both ends needs no interpolation or extrapolation.
        if key == "min_V" and r[key] >= limit:
            return x
        if key == "max_V" and s[key] <= limit:
            return y
        assert r[key] <= limit <= s[key], "No tested source meets this limit"
        return x + (limit - r[key]) * (y - x) / (s[key] - r[key])

    lo = crossing("min_V", 3)
    hi = crossing("max_V", 3.63)
    result = {
        "solver": low["solver"],
        "diagnostic_only": low["diagnostic_only"] or high["diagnostic_only"],
        "source_V": [x, y],
        "io_range_V": [[w["min_V"], w["max_V"]] for w in (r, s)],
        "io_two_point_interpolation": interval(lo, hi),
        "io_limit_met_at_both_sources": {
            "minimum": r["min_V"] >= 3,
            "maximum": s["max_V"] <= 3.63,
        },
        "io_fixed_current": interval(x + 3 - r["min_V"], y + 3.63 - s["max_V"]),
        "source_shift_preserving_spread": interval(lo - x, hi - y),
    }
    if midpoint is not None:
        assert midpoint["proof"] == low["proof"]
        assert midpoint["solver"] == low["solver"]
        assert midpoint["simulator_sha256"] == low["simulator_sha256"]
        assert midpoint["pex_sha256"]["pad.inc"] == low["pex_sha256"]["pad.inc"]
        assert len(midpoint["runs"]) == 4
        z, m = midpoint["source_V"], midpoint["ring_raw"]
        assert x < z < y
        err = {
            key: 1000 * (m[key] - r[key] - (s[key] - r[key]) * (z - x) / (y - x))
            for key in ("min_V", "max_V")
        }
        result["interior_check"] = {
            "source_V": z,
            "io_range_V": [m["min_V"], m["max_V"]],
            "both_limits_exceeded": m["min_V"] < 3 and m["max_V"] > 3.63,
            "min_error_mV": err["min_V"],
            "max_error_mV": err["max_V"],
        }
    return result


def main(low, high, midpoint=None, output=None):
    case = OUT / "q8-readback"
    a, b = [read(case / p / "summary.json") for p in (low, high)]
    assert a["proof"]["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    bounds = screen(a, b, read(case / midpoint / "summary.json") if midpoint else None)
    bounds["netlist_sha256"] = a["proof"]["netlist_sha256"]
    bounds["def_sha256"] = digest(LAYOUT / "chip_top.def")
    bounds["readback_sha256"] = {
        p: digest(case / p / "summary.json") for p in (low, high, midpoint) if p
    }
    step = OUT / "q8-step"
    for source, sha in read(step / "inputs.json").items():
        assert digest(ROOT / source) == sha, source

    def q(tag):
        d = read(step / tag / "summary.json")
        assert d["case"] == "q8-step" and d["mode"] == "measured"
        assert d["source_V"] == (3.442 if tag.startswith("upper") else 3.294495)
        return d

    lower = min(q(tag)["min_V"] for tag in ("lower-center-fine-2", "lower-fine-2"))
    upper = q("upper-1.25ps-0")["max_V"]
    scaled = q("upper-scaled-fine-0")["max_V"]
    bounds["core_q8_step_fixed_current"] = interval(
        3.294495 + 3 - lower, 3.442 + 3.6 - upper
    )
    bounds["core_q8_step_extra_high_current"] = interval(
        3.294495 + 3 - lower, 3.442 + 3.6 - scaled
    )
    bounds["scope"] = (
        "U12 pin 6 relative to U11 pin 8. Negative width means no overlap in this screen. Sparse sampling cannot prove an absolute limit or establish lifetime."
    )
    write(output or OUT / "source-window.json", bounds)
    print(bounds)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("low", type=Path)
    p.add_argument("high", type=Path)
    p.add_argument("--midpoint", type=Path, help="Independent interior source replay")
    p.add_argument(
        "--output", type=Path, help="Separate report for an alternate solver"
    )
    a = p.parse_args()
    main(a.low.name, a.high.name, a.midpoint.name if a.midpoint else None, a.output)
