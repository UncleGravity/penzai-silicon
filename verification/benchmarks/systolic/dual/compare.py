# SPDX-License-Identifier: Apache-2.0
"""Summarize power comparisons with the same cases and a verified netlist per design."""

import argparse
import csv
import json
from pathlib import Path

CASES = ("q8-step", "q8-step_b1-write-fp", "q2_tile256", "q4_tile256")


def read(path):
    return json.loads(path.read_text())


def audit(mode, power, energy, rails, hashes):
    cases = CASES
    pipeline = mode in {"fast", "fast2", "guard"}
    if pipeline:
        cases += ("q8-step_b1-write-mac", "q2_tile256_b0-read-mac", "q4_tile256_b0-read-mac")
    if mode == "fast2":
        cases += ("q8-step_both-read-fp",
                  "q2_tile256_both-read-fp", "q4_tile256_both-read-fp")
    for case in cases:
        trace = power / "captures" / case
        activity = read(trace / "activity.json")
        assert activity["status"] == "PASS" and activity["mode"] == "powered_gate"
        assert activity["lanes"] == (16 if mode == "streamed" else 32)
        if case == "q8-step":
            phases = read(trace / "census.json")["peak_phase"]
            required = {"mac"} if mode == "streamed" else {"mac", "pair"}
            if pipeline:
                required.add("fp")
            assert all(set(p) == required for p in phases)
        if case.endswith("tile256"):
            e = read(trace / "energy.json")
            # The earlier designs return data in their peak windows. The
            # pipelines also exercise a separate write-only peak capture.
            selected = read(trace / "census.json")["search"]["b0-read-mac"]
            required = {"mac"} if mode == "streamed" else {"mac", "pair"}
            if pipeline:
                # Q2 fast interleaves an activation read among four
                # weight reads. With two reads per cycle all five can issue.
                n = 4 if mode in {"fast", "guard"} and case == "q2_tile256" else 5
                assert selected["best_overlap"] == n
                assert sum(b == 0 or isinstance(b, list) and 0 in b
                           for b, op in selected["commands"] if op == "read") == n
                assert all("mac" in p for p in selected["phases"])
            else:
                assert all(set(p) == required for p in selected["phases"])
                assert selected["best_overlap"] == 4
            peak = read(trace / "transient-ir-report.json")
            assert peak["vcd_sha256"] == activity["vcd_sha256"]
            assert e["netlist_sha256"] == activity["netlist_sha256"]
            ns = e["total_ns"]
            assert ns == e["census"]["cycles"] * 40
            nj = [s["total_nominal_nJ"] for s in e["sram"].values()]
            energy.append(
                {
                    "mode": mode,
                    "work": case,
                    "ns": ns,
                    "sram_ops": e["counters"]["sram_ops"],
                    "peak_first": activity["high_activity"]["first_cycle_zero_based"],
                    "peak_fixture_V": peak["v_src_low_minus_ripple_V"],
                    "peak_core_only_min_V": round(
                        min(r["min_vdd_minus_vss_V"] for r in peak["transient_cases"]),
                        6,
                    ),
                    "logic_nJ": round(e["logic_nominal_nJ"], 3),
                    "total_min_nJ": round(min(nj), 3),
                    "total_max_nJ": round(max(nj), 3),
                    "average_max_mW": round(1000 * max(nj) / ns, 3),
                }
            )
            selected_case = case + "_b0-read-mac"
            window = read(power / "captures" / selected_case / "activity.json")
            for key in ("netlist_sha256", "vcd_sha256", "lanes"):
                assert window[key] == activity[key]
            assert (
                window["high_activity"]["first_cycle_zero_based"] == selected["first"]
            )
            assert window["sram_commands"] == selected["commands"]
            if not pipeline:
                case, activity = selected_case, window
        for scenario in ("stress", "short-low", "short-high"):
            for skew in ("routed", "aligned"):
                if skew == "aligned" and (
                    not case.startswith("q8") or scenario == "stress"
                ):
                    continue
                rows = [
                    read(
                        power
                        / case
                        / f"coupled-{scenario}-{skew}-{i}-5ps"
                        / "rail.json"
                    )
                    for i in (range(4) if skew == "routed" else (2,))
                ]
                for row in rows:
                    assert row["case"] == case and row["scenario"] == scenario
                    assert row["skew"] == skew and row["step_ps"] == 5
                    assert row["netlist"] == activity["netlist_sha256"]
                    assert row["commands"] == activity["sram_commands"]
                    assert row["high_activity"] == activity["high_activity"]
                    assert row["max_iteration_error_V"][-1] < 1e-5
                    assert hashes.setdefault(mode, (row["layout"], row["netlist"])) == (
                        row["layout"],
                        row["netlist"],
                    )
                low = min(rows, key=lambda r: r["min_V"])
                record = {
                    "mode": mode,
                    "work": case,
                    "supply": scenario,
                    "launch": skew,
                    "corners": len(rows),
                    "first": activity["high_activity"]["first_cycle_zero_based"],
                    "min_index": low["index"],
                }
                for key in (
                    "rise_min_V",
                    "fall_min_V",
                    "min_V",
                    "min_sram_V",
                    "max_V",
                    "io_min_V",
                    "io_max_V",
                ):
                    fn = max if "max" in key else min
                    record[key] = round(fn(r[key] for r in rows), 6)
                rails.append(record)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for v in ("streamed", "sync", "phased", "out"):
        p.add_argument("--" + v, type=Path, required=True)
    args = p.parse_args()
    targets, power_rows, origins = [], [], {}
    for design in ("streamed", "sync", "phased"):
        audit(design, getattr(args, design), targets, power_rows, origins)
    for i in range(2):
        assert len({x["sram_ops"] for x in targets[i::2]}) == 1
        assert targets[2 + i]["ns"] == targets[4 + i]["ns"]
    assert len(set(origins.values())) == 3
    args.out.mkdir(exist_ok=True, parents=True)
    for file, data in (
        ("energy", targets),
        ("rails", power_rows),
        (
            "sources",
            [
                {"mode": k, "def_sha256": v[0], "netlist_sha256": v[1]}
                for k, v in origins.items()
            ],
        ),
    ):
        with (args.out / f"{file}.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
