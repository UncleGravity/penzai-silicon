"""Export verified 25 MHz burst extrema, excluding any startup cycle from scoring."""

import argparse
import csv
import sys
from pathlib import Path

import numpy as np
from core import digest, read
from readback import raw_read


def summary(d):
    if not __debug__:
        raise ValueError("Enable assertions for summary checks")
    params = read(d / "params.json")
    result = read(d / "result.json")
    rc = read(d / "check.json")
    assert result["params_sha256"] == digest(d / "params.json")
    assert result["raw_sha256"] == digest(d / "signals.raw")
    assert rc["residual"] < 1e-7 and rc["error_mV"] < 0.35 and rc["ready_ok"]
    assert result["passes_current_check"] and result["bus_ok"] and result["io_ok"]
    a = params["case_args"]
    assert a["upstream"] == "ideal" or read(d / "op.json")["pass_dc"]
    z = np.load(d / "extrema.npz")
    start = params.get("preamble_ns", 0)
    t = z["time_ns"] - start
    pick = t >= 0
    full = a["stop"]
    assert abs(t[-1] - full) < 1e-4 and abs(200 - full) < 1e-4
    v = z["min_V"]
    rise = ((t - 10) % 40) < 23
    rx = read(d / "receivers.json")
    events = read(d / "events.json")
    rows = [(j, k) for t, j, k in events if t >= start]
    assert sum(len(e["receiver_ns"]) for e in rx) == sum(
        bit != 33 for t, bit, edge in events
    )

    ready = read(d / "output.json") if (d / "ready.json").exists() else {}
    if ready:
        assert ready["ready_ok"] and len(ready["edges_ns"]) == sum(
            j == 33 for _, j, _ in events
        )
    repeat = read(d / "repetition.json") if (d / "repetition.json").exists() else {}
    if repeat:
        assert (
            repeat["raw_sha256"] == result["raw_sha256"] and repeat["residual"] < 1e-7
        )

    # Quantities used by the motherboard bring-up procedure. U12.6 is
    # downstream of the modeled switch. Neither U12 node gives the voltage
    # directly across the R210/R211 overvoltage divider.
    feed = {}
    if a["upstream"] != "ideal":
        _, waves = raw_read(d)
        pre = waves["kpreu12_5"]
        post = waves["mbu12_6"]
        feedback = waves["kprer200_1"] - waves["mbr201_2"]
        current = 1e3 * waves["i(lupfeed)"]
        assert np.allclose(
            [post.min(), post.max()], result["upstream_V"], atol=1e-10, rtol=0
        )
        for label, signal in (
            ("U12_5", pre),
            ("feedback", feedback),
            ("F_minus_D", feedback - (pre - post)),
            ("U12_6", post),
        ):
            feed[label + "_min_V"] = round(float(signal.min()), 7)
            feed[label + "_max_V"] = round(float(signal.max()), 7)
        feed["feed_min_mA"] = round(float(current.min()), 4)
        feed["feed_max_mA"] = round(float(current.max()), 4)
        feed["feed_mean_mA"] = round(result["mean_mA"], 4)
    else:
        for key in ("U12_5", "feedback", "F_minus_D", "U12_6"):
            feed[key + "_min_V"] = feed[key + "_max_V"] = (
                a["dc"] if key == "U12_6" else ""
            )
        feed.update(feed_min_mA="", feed_max_mA="", feed_mean_mA="")

    def peak(x):
        return round(float(np.min(x)), 7)

    return {
        "case": d.name,
        "capture": params["window"],
        "cycle": params["capture"]["first_cycle_zero_based"],
        "launch": params["launch"],
        "source_V": a["dc"],
        "profile": params["profile"],
        **feed,
        "metal": a["metal"],
        "upstream": a["upstream"],
        "charge_scale": round(params["scale"], 7),
        "preamble_ns": start,
        "data_edges": sum(bit < 32 for bit, _ in rows),
        "ready_edges": sum(bit == 33 for bit, _ in rows),
        "core_min_V": peak(v[pick]),
        "core_max_V": -peak(-z["max_V"][pick]),
        "logic_min_V": peak(v[pick, -1]),
        "sram_min_V": peak(v[pick, :16]),
        "rise_min_V": peak(v[pick & rise]),
        "fall_min_V": peak(v[pick & ~rise]),
        "t_min_ns": round(float(t[pick][v[pick].min(axis=1).argmin()]), 4),
        "io_min_V_all": round(result["io_V"][0], 7),
        "io_max_V_all": round(result["io_V"][1], 7),
        "core_min_V_all": round(result["core"]["min_V"], 7),
        "core_max_V_all": round(result["core"]["max_V"], 7),
        "below_3V_ns_all": round(result["core"]["below_3V_ns"], 5),
        "receiver_midpoint_clearance_ns": round(
            result["bus"]["receiver_midpoint_clearance_ns"], 5
        ),
        "receiver_overshoot_V": round(result["bus"]["max_over_V"], 6),
        "receiver_undershoot_V": round(result["bus"]["max_under_V"], 6),
        "probes": result["probes"],
        "feed_kcl_uA": round(result["residuals"]["modal_feed_KCL_A"] * 1e6, 6),
        "replay_error_mV": round(rc["error_mV"], 6),
        "step_ps": a["step"],
        "break_ps": params["minbreak_ps"],
        "abstol_pA": params.get("abstol_pA", 10),
        "idle_loads": len(params.get("idle_pins", [])),
        "ready_timing": ("tt_early" if params.get("ready_early_ns") else "vcd")
        if ready
        else "",
        "sram_write": "projected" if a["wave"] else "guard",
        "fixed_period_min_V": round(repeat["min_V"], 7) if repeat else "",
        "fixed_period_max_V": round(repeat["max_V"], 7) if repeat else "",
        "fixed_period_change_mV": round(repeat["change_mV"], 6) if repeat else "",
        "shunt_S": params["shunt_S"],
        "gmin_S": params.get("gmin_S", params["shunt_S"]),
        "pnl_sha256": params["netlist_sha256"],
        "def_sha256": params["def_sha256"],
        "raw_sha256": result["raw_sha256"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    results = [summary(d) for d in args.folders]
    if len({(r["def_sha256"], r["pnl_sha256"]) for r in results}) != 1:
        parser.error("Compare captures from one routed candidate per summary")
    writer = csv.DictWriter(
        sys.stdout, fieldnames=list(results[0]), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(results)
