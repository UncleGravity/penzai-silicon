"""Check complete coupled captures, physical evidence, controls and numerical refinements."""

import argparse

import numpy as np
from core import (
    BASE,
    GDS,
    LAYOUT,
    OUT,
    RISE_NS,
    ROOT,
    digest,
    power_activity,
    read,
    write,
)


def check_window(selection, captured_edges):
    """Reject pre-alignment reports and check all gated branches in the actual clip."""
    if selection.get("window_offset_ps") != power_activity.WINDOW_OFFSET_PS:
        raise ValueError("Regenerate the capture with complete clock pulses")
    if not captured_edges or any(
        rise != fall or len(rise) != 5 for rise, fall in captured_edges.values()
    ):
        raise ValueError("A power window contains incomplete clock pulses")


def validated(case):
    report = read(BASE / case / "transient-ir-report.json")
    assert report["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert report["capacitance"]["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert report["vcd_sha256"] == digest(BASE / case / "busy.vcd")
    assert report["grid"] == [16, 12]
    assert report["step_ps"] == 5 and report["core_current_scale"] == 1.1
    assert not report["forced_gate_pins"]
    clip = BASE / case / "high-activity.vcd"
    edges = power_activity.measure_clocks(clip)["enable"]
    check_window(report["window_selection"], edges)
    assert edges == report["registers"]["high-activity"]["edge_fractions"]
    assert [list(op) for op in power_activity.sram_commands(clip)] == report[
        "sram_commands"
    ]
    return report


def check(case, physical, sweep=False, wire=False):
    dest = OUT / case
    report = validated(case)
    for path, h in read(dest / "inputs.json").items():
        assert digest(ROOT / path) == h, path
    if case == "q1-read-stress":
        assert {op for _, op in report["sram_commands"]} == {"read", "write"}
    assert len(report["transient_cases"]) == 4
    rows = []
    for i, ref in enumerate(report["transient_cases"]):
        path = dest / f"measured-{i}"
        d = read(path / "summary.json")
        assert d["mode"] == "measured" and d["step_ps"] == 5 and d["profile"] == "high"
        assert (
            d["current_profile"] == ref["profile"]
            and d["sram_skew"] == ref["skew_bound"]
        )
        assert d["matrix_residual"] < 1e-7 and d["case"] == case
        assert d.get("bond_ohm") is None
        assert d.get("periodic_cycles", 0) == 0
        assert d["mutual"] and d["drive"]["data_vs_pad_fall_ns"] == -4
        assert d["drive"].get("first_register_rise_ns") == RISE_NS, (
            "Re-run the write replay with the same clock origin as the current traces"
        )
        assert d["source_V"] == report["v_src_low_minus_ripple_V"]
        assert d["cap_nf"] == 47 and d["contact_nh"] == 0.6 and d["io_cap_scale"] == 1
        with np.load(path / "extrema.npz") as data:
            lo, hi = data["min_V"], data["max_V"]
            assert lo.shape == hi.shape == (40000, 17)
            assert np.all(hi >= lo) and np.isfinite(hi).all() and np.isfinite(lo).all()
            assert d["min_V"] == lo.min() and d["max_V"] == hi.max()
            assert d["min_sram_V"] == lo[:, :16].min()
            assert np.allclose(data["time_ns"], np.arange(40000) * 0.005)
            d["logic_low_ps"] = int((lo[:, 16] < 3).sum() * 5)
            d["logic_high_ps"] = int((hi[:, 16] > 3.6).sum() * 5)
            d["sram_low_ps"] = int((lo[:, :16].min(axis=1) < 3).sum() * 5)
            d["sram_high_ps"] = int((hi[:, :16].max(axis=1) > 3.6).sum() * 5)
            d["max_sram_V"] = float(hi[:, :16].max())
            d["max_logic_V"] = float(hi[:, 16].max())
        rows.append(d)
    assert len(rows) == 4
    assert len({str(r["drive"]) for r in rows}) == 1
    worst = min(rows, key=lambda q: q["min_V"])
    if case == "q1-read-stress":
        ready = [edge for _, bit, edge in worst["drive"]["events"] if bit == 33]
        assert {"rise", "fall"} <= set(ready), (
            "Select a mixed window with READY activity"
        )
    result = {
        "netlist_sha256": report["netlist_sha256"],
        "vcd_sha256": report["vcd_sha256"],
        "sram_skew": worst["sram_skew"],
        "current_profile": worst["current_profile"],
        "max_mean_abs_feed_mA": max(max(d["feed_abs_mean_mA"]) for d in rows),
        "max_mean_abs_io_wire_mA": max(max(d["io_wire_abs_mean_mA"]) for d in rows),
        "max_mean_abs_contact_mA": max(d["max_contact_abs_mean_mA"] for d in rows),
        "feed_limit_85C_mA": report["em_85C_limit_per_pad_mA"],
        "max_dc_feed_mA": max(
            report["dc_100mA_vdd_pad_mA"] + report["dc_100mA_vss_pad_mA"]
        ),
        "first_cycle": report["window_selection"]["first_cycle_zero_based"],
        "sram_commands": report["sram_commands"],
        "transitions": worst["drive"]["data_transitions"],
        "min_core_V": worst["min_V"],
        "max_core_V": max(x["max_V"] for x in rows),
        "min_sram_V": min(x["min_sram_V"] for x in rows),
        "min_logic_V": min(x["min_logic_V"] for x in rows),
        "max_logic_V": max(x["max_logic_V"] for x in rows),
        "max_sram_V": max(x["max_sram_V"] for x in rows),
        "duration_max_ps": {
            k: max(x.get(k, 0) for x in rows)
            for k in (
                "logic_low_ps",
                "logic_high_ps",
                "sram_low_ps",
                "sram_high_ps",
                "io_below_3V_ps",
                "io_above_3V63_ps",
            )
        },
        "min_io_V": min(x["io_min_V"] for x in rows),
        "max_io_V": max(x["io_max_V"] for x in rows),
        "conservative_source_V": worst["source_V"],
        "worst_t_ns": worst["worst_ns"],
        "worst_xy_um": worst["worst_xy_um"],
        "vdd_at_min_V": worst["local_vdd_V"],
        "vss_at_min_V": worst["local_vss_V"],
        "margin_mV": (worst["min_V"] - 3) * 1e3,
        "max_residual": max(x["matrix_residual"] for x in rows),
    }
    result["captured_voltage_screen"] = (
        min(result["min_io_V"], result["min_core_V"]) >= 3
        and result["max_io_V"] <= 3.63
        and result["max_core_V"] <= 3.6
    )
    if case in ("q8-step", "q8-flip"):
        assert max(result["transitions"]) == 32
    if case == "q8-step":
        for cycle, count in enumerate(result["transitions"]):
            edges = {
                edge
                for t, bit, edge in worst["drive"]["events"]
                if bit < 32 and int(t // 40) == cycle
            }
            assert count in (0, 32) and len(edges) <= 1
        result["center_min_V"] = min(
            read(dest / f"center-{i}/summary.json")["min_V"] for i in (0, 2)
        )
    result["min_source_U12_6_to_U11_8_V"] = (
        3 + worst["source_V"] - min(result["min_core_V"], result["min_io_V"])
    )
    # Translate the already-solved linear grid at fixed currents. Device and
    # driver currents will in reality vary with bias, so keep this separate
    # from the low-source result and the nonlinear readback simulation.
    delta = 3.442 - worst["source_V"]
    result["max_source_U12_6_to_U11_8_V"] = worst["source_V"] + min(
        3.6 - result["max_core_V"], 3.63 - result["max_io_V"]
    )
    result["fixed_current_high_source"] = {
        "source_V": 3.442,
        "max_logic_V": result["max_logic_V"] + delta,
        "max_sram_V": result["max_sram_V"] + delta,
        "max_io_V": result["max_io_V"] + delta,
        "headroom_mV": (result["max_source_U12_6_to_U11_8_V"] - 3.442) * 1e3,
    }
    if wire and case in ("q8-stress", "q8-step"):
        periodic = [read(dest / f"periodic-{i}/summary.json") for i in (0, 2)]
        cycles = 2 if case == "q8-step" else 5
        assert all(
            d["periodic_cycles"] == cycles and d["drive"] == worst["drive"]
            for d in periodic
        )
        result["periodic_initial_state"] = {
            "periodic_cycles": cycles,
            "min_V": min(d["min_V"] for d in periodic),
            "min_sram_V": min(d["min_sram_V"] for d in periodic),
            "min_io_V": min(d["io_min_V"] for d in periodic),
            "max_io_V": max(d["io_max_V"] for d in periodic),
        }
        fixed = [read(dest / f"r300-{i}/summary.json") for i in (0, 2)]
        assert all(d["bond_ohm"] == 0.3 and d["drive"] == worst["drive"] for d in fixed)
        low = min(min(d["min_V"], d["io_min_V"]) for d in fixed)
        result["fixed_0_3_ohm_sensitivity"] = {
            "min_V": low,
            "minus_20mV_V": low - 0.02,
            "min_source_U12_6_to_U11_8_V": 3 + worst["source_V"] - low,
        }
    if not physical:
        return result
    if case == "q8-step":
        return add_em(result, physical, case, dest)
    for i in (0, 2):
        primary = rows[i]
        ctrl = read(dest / f"control-{i}/summary.json")
        assert (
            ctrl["mode"] == "baseline"
            and abs(ctrl["min_V"] - primary["baseline_V"]) < 1e-6
        )
        fine = read(dest / f"half-{i}/summary.json")
        assert fine["step_ps"] == 10 and fine["drive"] == primary["drive"]
        quiet = read(dest / f"quiet-{i}/summary.json")
        assert quiet["mode"] == "quiet" and quiet["profile"] == primary["profile"]
        result[f"coupling_delta_{i}_mV"] = 1000 * (primary["min_V"] - quiet["min_V"])
        result[f"step_change_{i}_mV"] = 1000 * (primary["min_V"] - fine["min_V"])
    if sweep:
        result["sensitivity"] = {}
        for tag, profile, shift in [("center", "center", -4), ("late", "high", 4)]:
            for i in (0, 2):
                d = read(dest / f"{tag}-{i}/summary.json")
                assert (
                    d["profile"] == profile
                    and d["drive"]["data_vs_pad_fall_ns"] == shift
                )
                assert d["drive"]["events"] == rows[i]["drive"]["events"]
                result["sensitivity"][f"{tag}-{i}"] = {
                    k: d[k]
                    for k in ("min_V", "max_V", "min_sram_V", "io_min_V", "io_max_V")
                }
    return add_em(result, physical, case, dest)


def add_em(result, physical, case, dest):
    result["em"] = {}
    for tag in ("measured-0", "measured-2", "dc100"):
        for rail in ("VDD", "VSS"):
            key = f"{case}/{tag}/{rail}"
            groups = read(dest / tag / f"{rail}-em.json")["groups"]
            row = read(dest / tag / f"{rail}-rows.json")
            assert all(
                g["omitted_rms_upper_fraction"] <= g["top"][0]["fraction85"]
                for g in groups.values()
            )
            assert row["max_row_kcl_mA"] < 1e-4
            assert key in physical["checks"]
            spot = physical["checks"][key]["upper"]
            assert all(s.get("offset_um", 0) < 3 for s in spot.values())
            item = {
                "edges": sum(g["count"] for g in groups.values()),
                "row_segments": row["n_rows"],
                "cuts": row["n_cuts"],
                "via1_groups": row["n_via1_groups"],
                "max_row_kcl_mA": row["max_row_kcl_mA"],
                "row_fraction85": row["cut"]["fraction85"],
                "cell_mA": row["cell"]["mean_abs_mA"],
                "cell": physical["checks"][key]["tap"],
                "m1_abstract_fraction85": groups["M1"]["top"][0]["fraction85"],
                "upper_metal_fraction85": max(
                    spot["M" + str(j)]["fraction85"] for j in range(2, 6)
                ),
                "via_fraction85": max(
                    spot["Via" + str(j)]["fraction85"] for j in range(1, 5)
                ),
            }
            result["em"][key] = item
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mixed", action="store_true")
    ap.add_argument("--warm", action="store_true")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--wire", action="store_true")
    ap.add_argument("--flip", action="store_true")
    a = ap.parse_args()
    physical = read(OUT / "physical.json")
    assert physical["gds_sha256"] == digest(GDS)
    assert physical["def_sha256"] == digest(LAYOUT / "chip_top.def")
    results = {
        case: check(case, physical, a.sweep, a.wire)
        for case in ["q8-stress", "q1-stress"]
    }
    if a.mixed:
        results["q1-read-stress"] = check("q1-read-stress", None)
    if a.flip:
        results["q8-flip"] = check("q8-flip", None)
        results["q8-step"] = check("q8-step", physical, wire=a.wire)
    summary = {"physical": physical, "captures": results}
    if a.warm:
        warm = validated("warm-reset")
        assert (
            warm["workload"] == "warm-reset"
            and warm["sram_commands"] == [[None, "idle"]] * 5
        )
        assert warm["reset_metadata_pin"] is None
        v = min(x["min_vdd_minus_vss_V"] for x in warm["transient_cases"])
        summary["warm_reset_core_only"] = {
            "min_V": v,
            "pass": warm["as_placed_pass_3V"],
            "netlist_sha256": warm["netlist_sha256"],
            "vcd_sha256": warm["vcd_sha256"],
        }
        print("Warm reset, core only", v)
    write(OUT / "summary.json", summary)
    for k, v in results.items():
        print(
            k,
            "core",
            v["min_core_V"],
            "SRAM",
            v["min_sram_V"],
            "I/O",
            v["min_io_V"],
            v["max_io_V"],
            "margin mV",
            v["margin_mV"],
        )
    if not all(v["captured_voltage_screen"] for v in results.values()):
        raise SystemExit("A captured rail exceeded the core or I/O voltage screen")
    if a.warm and not summary["warm_reset_core_only"]["pass"]:
        raise SystemExit("Warm reset core voltage dropped below 3 V")
    for x in results.values():
        if max(x["max_dc_feed_mA"], x["max_mean_abs_feed_mA"]) > x["feed_limit_85C_mA"]:
            raise SystemExit("85 C feed current limit exceeded")
        if any(abs(x.get(f"step_change_{i}_mV", 0)) > 1 for i in (0, 2)):
            raise SystemExit("5 vs 10 ps core refinement exceeds 1 mV")
        for k, e in x.get("em", {}).items():
            if (
                max(
                    e["row_fraction85"],
                    e["upper_metal_fraction85"],
                    e["via_fraction85"],
                )
                > 1
            ):
                raise SystemExit(f"85 C interconnect screen failed: {k}")
