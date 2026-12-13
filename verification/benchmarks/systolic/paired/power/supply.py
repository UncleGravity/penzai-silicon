"""Two-way package sensitivity using powered SRAM/logic and receiver rail feedback."""

import argparse
import os
import shutil
import sys
import tarfile
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
from core import BASE, LAYOUT, MODELS, OUT, ROOT, digest, ir, read, write
from lean import INPUTS, SHA256
from models import INPUTS as MODELS_ROOT
from models import unpack, verify_models
from network import Network, loads, local
from replay import current_events, input_mutual

current_events = lru_cache(maxsize=8)(current_events)
BIAS = 3.285
OVERLAY = OUT / "calibration"


def space():
    if not os.environ.get("POWER_OUT") or not os.environ.get("POWER_BUILD"):
        raise ValueError("Set POWER_OUT and POWER_BUILD to distinct experiment paths")
    if not __debug__ or shutil.disk_usage(OUT).free < 30 * (1 << 30):
        raise RuntimeError("Requires assertions and at least 30 GiB free")


def calibration():
    """Verify executable calibration before import. Keep release files read-only."""
    space()
    if digest(INPUTS) != SHA256:
        raise ValueError("Unexpected Lean calibration")
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        with tarfile.open(INPUTS) as t:
            for f in t:
                if not f.isfile():
                    raise ValueError(f.name)
                t.extract(f, tmp, filter="data")
        if not OVERLAY.exists():
            Path(tmp).rename(OVERLAY)
        else:
            for f in Path(tmp).rglob("*"):
                if f.is_file() and digest(f) != digest(OVERLAY / f.relative_to(tmp)):
                    raise ValueError(f"Changed calibration {f}")
    sys.path[:0] = [str(OVERLAY), str(OVERLAY / "board")]
    os.environ["WRITE_DRIVES"] = str(OVERLAY / "drives")

    # Preserve the authenticated host launch timing and fixture flight times.
    # The enclosing archive, driver manifest and each consumed file are pinned.
    import write_drives

    archive = OVERLAY / "write-drives.tar.gz"
    info = read(OVERLAY / "inputs.json")
    assert digest(Path(write_drives.__file__)) == info["driver_verifier"]
    assert digest(archive) == write_drives.ARCHIVE
    base = OVERLAY / "drives"
    base.mkdir(exist_ok=True)
    with tarfile.open(archive) as t:
        for filename in ("manifest.json", "flight.json", "launch.json"):
            item = t.getmember(filename)
            assert item.isfile()
            if not (base / filename).exists():
                t.extract(item, base, filter="data")
    assert digest(base / "manifest.json") == info["manifest"]
    manifest = read(base / "manifest.json")
    for f in ("flight.json", "launch.json"):
        assert digest(base / f) == manifest["files"][f]


def inputs(case):
    for name, expected in read(OUT / case / "inputs.json").items():
        assert digest(ROOT / name) == expected
    activity = read(BASE / case / "activity.json")
    assert activity["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert activity["mode"] == "powered_gate" and activity["status"] == "PASS"
    assert not activity["forced_gate_pins"]
    report = read(
        BASE
        / case
        / ("window.json" if (BASE / case / "window.json").exists() else "transient-ir-report.json")
    )
    assert report["sram_commands"] == activity["sram_commands"]
    assert report["core_current_scale"] == 1.1 and report["metal_r_scale"] == 1.28
    mesh = dict(np.load(OUT / case / "mesh.npz"))
    return mesh, activity, report


def edges(dest):
    # Distinguish 23 ns rising and 17 ns falling phases of each register clock.
    with np.load(dest / "extrema.npz") as z:
        phase = np.round(z["time_ns"] - 10, 7) % 40
        return {
            f"{key}_min_V": float(z["min_V"][mask].min())
            for key, mask in (("rise", phase < 23), ("fall", phase >= 23))
        }


def impulses(case, net, skew, upper, profile, events=None):
    b = read(MODELS / "bonds.json")
    names = [p[0] for p in b["positions"]]
    sites = [names.index(f"bidir[{i}].pad") + 1 for i in range(32)] + [1, 53]
    mutual = input_mutual(b, sites, profile)
    if events is None:
        events = current_events(case)
    _, leaf = ir.power_edges._arrivals((BASE / case / "busy-edges.log").read_text())
    launch = read(OVERLAY / "drives/launch.json")["offsets_ns"]["fast-min" if upper else "slow-min"]
    flight = read(OVERLAY / "drives/flight.json")
    ts = np.arange(round(200e-9 / net.dt)) * net.dt
    pulses = {}
    packets = []
    for when, i, direction in events:
        kind = "bi_24t" if i < 32 else ("in_s" if i == 32 else "ready")
        key = kind, direction
        if key not in pulses:
            folder = OUT / "pads" / f"{kind}-{direction}"
            home = OUT / "pads-high" / folder.name if upper else folder
            z = dict(np.load(home / "currents.npz" if i != 33 else OUT / "pads/ready" / f"{direction}.npz"))
            if upper and i != 33:
                assert read(home / "summary.json")["dc_V"] == 3.442
            # READY has only the original low-bias template. Scale its charge.
            if upper and i == 33:
                z["injection"] *= 3.442 / 3.294495
            if i != 33:
                raw = np.load(folder / "sensitivities.npz")
                assert str(raw["deck"]) == digest(folder / "deck.cir")
                x = raw["dIdV"]
                # High-source pulses reuse the low-source small-signal slopes.
                if upper:
                    base_t = np.load(folder / "currents.npz")["time"]
                    x = np.stack(
                        [np.interp(z["time"], base_t, col) for col in x.reshape(len(x), 20).T], axis=1
                    ).reshape(len(z["time"]), 5, 4)
                z["gradient"] = x
            pulses[key] = z
        z = pulses[key]
        offset = 0 if i >= 32 else (launch[i] + flight[i][direction] if skew == "routed" else -4)
        midpoint = (when if i == 33 else when - leaf + offset) * 1e-9
        sl = slice(*ts.searchsorted([midpoint + z["time"][0], midpoint + z["time"][-1]]))
        rel = ts[sl] - midpoint

        def sample(a, rel=rel, z=z):
            flat = a.reshape(len(a), -1)
            return np.array([np.interp(rel, z["time"], v) for v in flat.T]).T.reshape(len(rel), *a.shape[1:])

        packets.append(
            (
                sl,
                i,
                net.node(f"vp{sites[i]}"),
                net.node(f"vn{sites[i]}"),
                sample(z["injection"]),
                sample(z["gradient"]) if "gradient" in z else None,
            )
        )
    return packets, mutual


def solve(case, index, scenario="stress", skew="routed", step=5, measured=False,
          keep_currents=False, packet_source=impulses, io_dc=None, *, result_dir=None, logic_a=None):
    space()
    import rail_fixture

    short = scenario in rail_fixture.VOLTAGE
    if not short and scenario not in (
        "stress",
        "trim",
        "upper",
        "bypass",
        "split",
        "lower-r",
        "center-cu",
        "both",
        "plus25",
        "plus35",
        "plus45",
        "plus50",
        "plus65",
    ):
        raise ValueError(scenario)
    from source_ac import Feed, cases

    mesh, activity, _ = inputs(case)
    r, l, c, esr, esl, lb, gnd = cases["stress"]
    cap, contact = 47, 0.6
    dc = BIAS + (0.001 * float(scenario[4:]) if scenario.startswith("plus") else 0.0)
    if scenario in ("both", "lower-r"):
        r = 10
    if short:
        r, l = rail_fixture.PARTS[:2]
        dc = rail_fixture.VOLTAGE[scenario]
    if io_dc is not None and not short:
        raise ValueError("Use the split feed only for short-source scenarios")
    ideal = scenario == "upper"
    upper = ideal or scenario == "short-high"
    copper = upper or scenario == "center-cu"
    profile = "center" if copper else "high"
    if ideal:
        dc = 3.442
    net = (Network if ideal else Feed)(mesh, step * 1e-12)
    net.package(profile, contact_nh=contact, bypass_nf=47.0)
    for ref in range(101, 109):
        node = net.names[f"sl{ref}"]
        assert abs(net.c[node, node] - 47e-9) < 1e-15, "CoB capacitors must remain unchanged"
    # The three core-positive CoB fingers land on J1.9/62/46. All other
    # traces, the socket, CoB bypass and shared return remain unchanged.
    nodes = [f"mbJ1_{pin}" for pin in (9, 62, 46)]
    if scenario == "split":
        # Optimistic separate source sensitivity, 10 mOhm to each J1 core feed.
        for line in (MODELS / "deck.cir").read_text().splitlines():
            if line.startswith("Rdc") and any(x in nodes for x in line.split()[1:3]):
                _, a, b, rline = line.split()
                net.branch(net.g, a, b, -1 / float(rline))
        for node in nodes:
            net.branch(net.g, node, "0", 100)
    if scenario in ("bypass", "both"):
        for pos, neg in zip(nodes, ("mbJ1_10", "mbJ1_61", "mbJ1_45")):
            j = net.series("extra" + pos, pos, "extraC" + pos)
            net.c[j, j] = 0.5e-9
            net.g[j, j] = 0.010
            net.branch(net.c, "extraC" + pos, neg, 100e-9)
    if not ideal:
        net.source(r, l, c, esr, esl, lb, gnd)
        if io_dc is not None:
            # split_supply.separate adds the short bypass to both sources.
            assert "io:upost" in net.names
        elif short:
            rail_fixture.bypass(net, *rail_fixture.PARTS[2:])
        if scenario == "trim":
            dc = 3.290 + net.rdc * 0.050
    gold = read(OVERLAY / "bonds" / ("cu.json" if copper else "au2.json"))
    b = read(MODELS / "bonds.json")
    assert b["pins"][:16] == gold["pins"][:16]
    assert np.array_equal(np.array(b[profile]["L_nH"])[:16, :16], np.array(gold[profile]["L_nH"])[:16, :16])
    bonds = [net.node(f"bond{j}") for j in range(16)]
    net.g[np.ix_(bonds, bonds)] = np.diag(gold[profile]["R85_ohm"][:16])
    q = loads(case, index, step, mesh)
    if logic_a is not None:
        col = list(mesh["labels"]).index("logic")
        assert result_dir is not None and logic_a.shape == (5, 40000 // step)
        # The alternative timing must reproduce the entire mean pulse.
        assert np.allclose(q[:, col].reshape(5, -1), logic_a.mean(axis=0), rtol=1e-9, atol=1e-12)
        q[:, col] = logic_a.ravel()
    if measured:
        assert case == "q8-step" and index == 2 and step == 5 and not upper
        z = np.load(OVERLAY / "sram-wave.npz")
        assert np.allclose(q[:, 7:11], z["old_A"][:, None], rtol=0, atol=1e-14)
        q[:, 7:11] = z["new_A"][:, None]
    q *= (
        1.04303 if ideal else (dc / BIAS if short or scenario.startswith("plus") else 1.0)
    )  # switched-charge sensitivity when raising the supply
    packets, mutual = packet_source(case, net, skew, upper, profile)
    n = net.n
    monitored = list(range(2 * n)) + [net.names[f"v{side}{idx}"] for side in "pn" for idx in range(1, 73)]

    ring_dc = dc if io_dc is None else io_dc

    def forces(state=None):
        src = np.zeros((len(q), len(net.names)))
        src[:, :n] = -q
        src[:, n : 2 * n] = q
        pin = np.zeros((len(q), mutual.shape[1]))
        for sl, i, px, gx, x, grad in packets:
            if state is not None and grad is not None:
                template = 3.442 if upper else 3.294495
                d = np.column_stack(
                    (
                        state[sl, px] + (ring_dc - template),
                        state[sl, gx],
                        state[sl, :3].mean(axis=1) + (dc - template),
                        state[sl, n : n + 3].mean(axis=1),
                    )
                )
                x = x + np.einsum("tij,tj->ti", grad, d)
                assert abs(x.sum(axis=1)).max() < 1e-6
            src[sl, px] += x[:, 0]
            src[sl, gx] += x[:, 1]
            src[sl, :3] += x[:, 2, None] / 3
            src[sl, n : n + 3] += x[:, 3, None] / 3
            pin[sl, i] -= x[:, 4]
        # A high return bit already draws its static pulldown current at t=0.
        initial = 0 if packet_source is impulses else pin[:1]
        src[:, bonds] -= np.diff(pin, axis=0, prepend=initial) @ mutual.T / net.dt
        return src

    dest = OUT / case / f"coupled-{scenario}-{skew}-{index}-{step}ps{'-measured' if measured else ''}"
    if io_dc is not None:
        dest = dest.with_name(f"split-{dc:.6f}-{io_dc:.6f}-{dest.name}")
    if result_dir is not None:
        dest = result_dir
    dest.mkdir(exist_ok=result_dir is None)
    # Close the loop through four measured supply sensitivities at each live input.
    # Logic and SRAM draw their calibrated waveforms on every iteration.
    states = None
    errors = []
    for _ in range(10):
        src = forces(states)
        nxt, residual = net.integrate(src, dc_state=True)
        if states is not None:
            err = max(
                float(abs(nxt[j : j + 2000, monitored] - states[j : j + 2000, monitored]).max())
                for j in range(0, len(nxt), 2000)
            )
            errors.append(err)
            if err < 1.0e-5:
                break
        states = nxt
    else:
        raise RuntimeError(f"Coupling failed to settle: {errors}")
    result = local(net, nxt, mesh, src, dc, dest, keep_currents=keep_currents)
    result.update(edges(dest))
    ring = (
        ring_dc
        + nxt[:, [net.names[f"vp{i}"] for i in range(1, 73)]]
        - nxt[:, [net.names[f"vn{i}"] for i in range(1, 73)]]
    )
    result.update(io_min_V=float(ring.min()), io_max_V=float(ring.max()))
    i, j = np.unravel_index(ring.argmax(), ring.shape)
    result.update(
        io_peak_ns=float(i * step / 1000), io_peak_site=int(j + 1),
        io_gt_3v63_ns=float((ring > 3.63).any(axis=1).sum() * step / 1000),
    )
    marker = round(result["worst_ns"] * 1000 / step)
    v = nxt[marker]
    fingers = v[[net.names[f"cobU102_{p}"] for p in gold["pins"][10:16]]]
    terminal_drop = v[n : n + 3].mean() - v[:3].mean()
    finger_drop = fingers[3:].mean() - fingers[:3].mean()
    result.update(
        source_to_fingers_mV=1000 * float(finger_drop),
        wires_mV=1000 * float(terminal_drop - finger_drop),
        grid_mV=1000 * float(dc - terminal_drop - result["min_V"]),
        min_bias_fixed_V=dc + 3 - result["min_V"],
        min_bias_scaled_V=dc * 3 / result["min_V"],
    )
    result.update(
        case=case,
        index=index,
        step_ps=step,
        scenario=scenario,
        skew=skew,
        source_mohm=0 if ideal else r,
        dc_V=dc,
        cob_bypass_nF=cap,
        contact_nH=contact,
        measured=measured,
        residual=residual,
        max_iteration_error_V=errors,
        layout=digest(LAYOUT / "chip_top.def"),
        netlist=activity["netlist_sha256"],
        commands=activity["sram_commands"],
        probes=len(mesh["xy"]),
        high_activity=activity["high_activity"],
    )
    if io_dc is not None:
        result.update(io_dc_V=io_dc)
        assert residual < 1e-7
    write(dest / "rail.json", result)
    print(
        case,
        scenario,
        index,
        "core min/max",
        result["min_V"],
        result["max_V"],
        "IO peak",
        result["io_max_V"],
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", help="init or the activity capture name")
    p.add_argument("--indices", nargs="+", type=int, choices=range(4), default=[2])
    p.add_argument("--step", type=int, choices=(5, 10), default=5)
    p.add_argument("--currents", action="store_true", help="Keep core injection traces for current-density checks")
    p.add_argument("--measured", action="store_true")
    p.add_argument("--skew", choices=("routed", "aligned"), default="routed")
    p.add_argument("--scenarios", nargs="+", default=["stress"])
    opts = p.parse_args()
    if not os.environ.get("POWER_OUT") or not os.environ.get("POWER_BUILD"):
        p.error("Set POWER_BUILD and POWER_OUT")
    if opts.case == "init":
        import bias
        import pads
        import ready

        OUT.mkdir(exist_ok=True, parents=True)
        space()
        unpack(MODELS_ROOT)
        verify_models()
        for dc in (3.294495, 3.442):
            for cell, site in (("in_s", 1), ("bi_24t", 44)):
                for edge in ("rise", "fall"):
                    pads.characterize(cell, site, edge, dc)
        ready.ready()
        bias.characterize(("bi_24t", "in_s"))
        sys.exit(0)
    verify_models()
    calibration()
    for index in opts.indices:
        for scenario in opts.scenarios:
            solve(opts.case, index, scenario, opts.skew, opts.step, opts.measured, opts.currents)
