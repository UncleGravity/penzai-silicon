"""Match a powered inactive-bank read to the 30-wire routed PEX transition pair."""

import argparse
import re
import sys
from pathlib import Path

import numpy as np
from core import BASE, LAYOUT, OUT, ROOT, digest, ir, power_activity, read, write
from network import Network, inject, local
from returns import apply, correlate, waveform

sys.path.append(str(Path(__file__).resolve().parent.parent / "package"))
from analyse import SOLVERS, duration
from analyse import read as raw_read


def prove(d):
    """Check all data, clock and handshake pins throughout the selected window."""
    activity = read(d / "activity.json")
    assert activity["mode"] == "powered_gate" and activity["status"] == "PASS"
    assert not activity["forced_gate_pins"] and activity["workload"] in (
        "q8-readback",
        "q8-readback-high",
    )
    assert digest(d / "busy.vcd") == activity["vcd_sha256"]
    expected = 0xA5C2395F if activity["workload"].endswith("-high") else 0x53865AB9
    buf = (d / "high-activity.vcd").read_bytes()
    hdr, trace = buf.split(b"#0\n$dumpvars\n", 1)

    def code(name):
        (item,) = re.findall(rb"\$var wire \d+ (\S+) " + name + rb" ", hdr)
        return re.escape(item)

    def changes(pattern):
        now = 0
        for a, b in re.findall(rb"(?m)^(?:#(\d+)|" + pattern + rb")$", trace):
            if a:
                now = int(a)
            else:
                yield now, b

    pad = list(changes(rb"b([01zx]+) " + code(b"bidir_PAD")))
    offset = power_activity.capture_offset(hdr)
    assert offset == activity["high_activity"].get("window_offset_ps", 0)
    assert [stamp for stamp, _ in pad] == [0, 100000 - offset, 140000 - offset]
    assert list(changes(rb"b([01zx]+) " + code(b"input_PAD"))) == [(0, b"10")]
    assert list(changes(rb"([01zx])" + code(b"rst_n_PAD"))) == [(0, b"1")]
    initial = b"0" if offset else b"1"
    edges = [(10000, b"1"), (33000, b"0")] if offset else [(1000, b"0"), (18000, b"1")]
    assert list(changes(rb"([01zx])" + code(b"clk_PAD"))) == [(0, initial)] + [
        (40000 * i + dt, z) for i in range(5) for dt, z in edges
    ]
    for (_, word), data in zip(pad, [0, 255, 0], strict=True):
        assert len(word) == 46
        assert (
            word[-46:-40] == b"z11z10"
        )  # reserved, select, IRQ, reserved, VALID, READY
        assert int(word[-40:-32], 2) == data and int(word[-32:], 2) == expected
    assert all(op in ("read", "idle") for _, op in activity["sram_commands"])
    assert [1, "read"] in activity["sram_commands"]
    return {
        "netlist_sha256": activity["netlist_sha256"],
        "vcd_sha256": activity["vcd_sha256"],
        "high_activity_sha256": digest(d / "high-activity.vcd"),
        "held_crc": hex(expected),
        "cycles": activity["high_activity"],
        "commands": activity["sram_commands"],
        "return_bytes": [0, 0, 255, 0, 0],
        "valid_irq": True,
        "ready": False,
    }


def range_ns(t, lo, hi):
    return {
        "min_V": float(lo.min()),
        "max_V": float(hi.max()),
        "t_min_ns": float(t[lo.argmin()]),
        "t_max_ns": float(t[hi.argmax()]),
        "below_3V_ns": float(duration(t, -lo, -3.0)),
        "above_3V63_ns": float(duration(t, hi, 3.63)),
        "above_3V6_ns": float(duration(t, hi, 3.6)),
    }


def stimulus(path):
    meta = read(path / "params.json")
    result = read(path / "summary.json")
    for file, h in result["sha256"].items():
        assert digest(path / file) == h
    assert meta["def_sha256"] == result["def_sha256"] == digest(LAYOUT / "chip_top.def")
    assert result["solver"] == SOLVERS.get(
        meta["simulator_sha256"], "unrecognized build"
    )
    assert meta["options"] == result["options"] and result["logic"]
    assert meta["options"]["pattern"] == "routed" and meta["options"]["irq_high"]
    assert not meta["options"].get("slow_byte")
    assert meta["options"]["series"] == 47 and meta["options"]["skew"] == 0
    assert meta["params"]["interval"] == 40 and meta["params"]["bond"] == "center"
    assert meta["params"]["cap"] == 47 and meta["params"]["cl"] == 0.6
    assert meta["view"]["inputs"]["min.spef"] == digest(
        LAYOUT / "signoff/spef/min.spef"
    )
    assert (
        result["outputs"]["10"]["pin"]["V"][0] > 2
        and result["outputs"]["9"]["pin"]["V"][0] > 2
    )
    assert result["outputs"]["8"]["pin"]["V"][1] < 0.8
    t, d = raw_read(path)
    rail = np.stack([d[f"vp{i}"] - d[f"vn{i}"] for i in range(1, 73)])
    ring = range_ns(t, rail.min(axis=0), rail.max(axis=0))
    ring["min_pin"] = int(np.unravel_index(rail.argmin(), rail.shape)[0]) + 1
    ring["max_pin"] = int(np.unravel_index(rail.argmax(), rail.shape)[0]) + 1
    ring["worst_site_above_3V63_ns"] = float(result["max_site_ns_over_3v63"])
    ring["worst_site_below_3V_ns"] = float(max(duration(t, -q, -3.0) for q in rail))
    return ring, result


def io_feed(net, state, waves):
    """Supply at the I/O die terminals up to unchanged imposed-current terms.

    With every I/O and signal current fixed, only finger voltage and induced
    voltage from the six core bonds vary. Subtract the two model solutions
    to cancel identical self, mutual I/O and signal terms.
    """
    b = waves[5]
    core = [net.node(f"bond{i}") for i in range(10, 16)]
    feeds = [net.node(f"cobU102_{j}") for j in b["pins"][:10]]
    L = np.asarray(b["center"]["L_nH"])[:10, 10:16] * 1e-9
    return (
        state[:, feeds]
        - np.diff(state[:, core], axis=0, prepend=net.initial[core][None, :])
        @ L.T
        / net.dt
    )


def reference_feed(waves, delay):
    meta = waves[4]
    net = Network({"gv": [[0.0]], "gg": [[0.0]], "c": [meta["core_nf"] * 1e-9]}, 5e-12)
    net.package("center", forced=True)
    src = np.zeros((40000, len(net.names)))
    src[:, 0] = -meta["params"]["current"]
    src[:, 1] = -src[:, 0]
    apply(net, src, waves, delay)
    state, _ = net.integrate(src, dc_state=True)
    return io_feed(net, state, waves)


def main(case, path, indices):
    data = BASE / case
    proof = prove(data)
    for source, sha in read(OUT / case / "inputs.json").items():
        assert digest(ROOT / source) == sha, source
    assert digest(LAYOUT / "chip_top.pnl.v") == proof["netlist_sha256"]
    ring, analog = stimulus(path)
    high = case.endswith("-high")
    assert analog["options"]["d31_high"] == high
    d31 = analog["inputs"]["44"]
    assert d31["core_V"][0] > 2 if high else d31["core_V"][1] < 0.8
    waves = waveform(path)
    meta = waves[4]
    assert len(waves[5]["pins"]) == 30
    _, leaf = ir.power_edges._arrivals((data / "busy-edges.log").read_text())
    # FF centered on the third core rise (90 ns). Preserve all measured launch
    # offsets relative to the first 50% receiver threshold on the clock pad.
    delay = 90 - leaf - analog["inputs"]["1"]["pad_mid_ns"][0]
    out = OUT / case / path.name
    out.mkdir(parents=True, exist_ok=True)
    report = {
        "proof": proof,
        "solver": analog["solver"],
        "simulator_sha256": meta["simulator_sha256"],
        "diagnostic_only": analog["solver"] != "stock-47",
        "calibration": correlate(waves),
        "source_V": meta["params"]["dc"],
        "pex_sha256": analog["sha256"],
        "delay_ns": delay,
        "median_ff_ns": leaf,
        "ring_raw": ring,
        "D31_raw": d31,
        "runs": {},
    }
    assert report["calibration"]["max_abs_differential_error_mV"] < 1.0
    print("Evidence", proof, "I/O", ring, flush=True)
    m = dict(np.load(OUT / case / "mesh.npz"))
    net = Network(m, 5e-12)
    net.package("center", forced=True)
    original = reference_feed(waves, delay)
    for index in indices:
        d = out / str(index)
        d.mkdir(exist_ok=True)
        src = inject(net, case, index, 5, m)
        apply(net, src, waves, delay)
        state, res = net.integrate(src, dc_state=True)
        local(net, state, m, src, meta["params"]["dc"], d)
        # Only the 61 ns captured by the full nonlinear deck have both sets
        # of currents. Earlier activity warms up the core grid. Later values
        # are deliberately excluded from all reported matched extrema.
        with np.load(d / "extrema.npz") as z:
            t = z["time_ns"] - delay
            mask = (t >= 0) & (t <= analog["end_ns"])
            lo = z["min_V"][mask]
            hi = z["max_V"][mask]
            t = t[mask]
        shift = (io_feed(net, state, waves) - original)[mask]
        bounds = np.column_stack(
            [
                shift[:, :5].min(axis=1) - shift[:, 5:].max(axis=1),
                shift[:, :5].max(axis=1) - shift[:, 5:].min(axis=1),
            ]
        )
        entry = {
            "fixed_current_io_feed_change_mV": [
                float(bounds.min() * 1e3),
                float(bounds.max() * 1e3),
            ],
            "fixed_current_io_single_rail_max_abs_mV": float(np.max(abs(shift)) * 1e3),
            "residual": res,
            "logic": range_ns(t, lo[:, 16], hi[:, 16]),
            "sram": range_ns(t, lo[:, :16].min(axis=1), hi[:, :16].max(axis=1)),
        }
        report["runs"][index] = entry
        print(index, entry, flush=True)
        write(out / "summary.json", report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("deck", type=Path)
    p.add_argument(
        "--case", choices=["q8-readback", "q8-readback-high"], default="q8-readback"
    )
    p.add_argument(
        "--indices", nargs="+", type=int, choices=range(4), default=[0, 2, 1, 3]
    )
    x = p.parse_args()
    main(x.case, x.deck, x.indices)
