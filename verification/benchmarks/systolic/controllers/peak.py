# SPDX-License-Identifier: Apache-2.0
"""Estimate routed block TT current using warmed-up gate traces and STA arrivals.

Distribute Liberty power over observed output transitions. Calibrate the missing
internal register energy in ngspice and include only enabled clock edges.
Current units are mA. The waveforms screen relative pulse demand at cell rails.
Package, grid and voltage feedback require a separate integrated simulation.
"""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import tarfile
import tempfile
from array import array
from pathlib import Path

import numpy as np

V = 3.3
B = 20  # 50 ps bins per ns
SPAN = 40 * B
LEAD = 4 * B  # Begin each cycle 4 ns before ideal clock rise


def clean(name):
    return name.replace("\\", "")


def clocks(path):
    text = path.read_text()
    stamps = {}
    for group in text.split("PIN ")[1:]:
        pin, _, body = group.partition("\n")
        for edge, up, down in re.findall(r"\(clk ([\^v])\) r (\S+) f (\S+)", body):
            for level, span in enumerate((down, up)):
                if "---" not in span and "INF" not in span:
                    lo, hi = map(float, span.split(":"))
                    # Clock AND enable data is also launched on the falling edge.
                    # The first falling arrival closes the gate. Late enable data
                    # cannot produce another clock fall while the source is low.
                    clk = pin.endswith("/CLK") or pin.startswith(
                        ("clkbuf", "clkload", "clknet")
                    )
                    stamps[clean(pin), edge, level] = (
                        lo if clk and edge == "v" and level == 0 else (lo + hi) / 2
                    )
    slopes = re.findall(r"/CLK \^ ([\d.]+):[\d.]+ v ([\d.]+):", text)
    ramps = np.median(np.asarray(slopes, float), axis=0) / 0.4  # 30–70% to full ramp
    return stamps, [round(v, 3) or 0.150 for v in ramps]


def calibrate(args, ramps):
    """Reuse the release's unloaded cell-VDD characterization with measured clock ramps."""
    base = args.root / "hardware/targets/gf180-asic/profile2-fp32/power_grid"
    sys.path.insert(0, str(base))
    import power_registers

    cache = args.out.parent / f"reg-{ramps[0]}-{ramps[1]}.npz"
    if not cache.exists():
        with tempfile.TemporaryDirectory() as tmp:
            data = power_registers.characterize(
                Path(tmp), *ramps, args.root / "artifacts/pdk-18519922/gf180mcuD"
            )
            with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
                np.savez(f, **data)
            Path(f.name).replace(cache)
    with np.load(cache) as data:
        # The SPICE cycle starts 10 ns before rise. Divide at 22 ns as in power_registers.
        return {
            k: np.roll(y.reshape(SPAN, -1).mean(axis=1) * 1e3, -10 * B)
            for k, y in data.items()
        }


def read_events(path, scope, sram):
    """Read one Icarus dump with a whole number of 17 ns low + 23 ns high periods."""
    with path.open("rb") as f:
        header = []
        for line in f:
            if line.startswith(b"$enddefinitions"):
                break
            header.append(line)
        header = b"".join(header)
        assert re.search(rb"\$timescale\s+1ps\s+\$end", header)
        prefix = b"".join(
            b"$scope module " + s.encode() + b" $end\n" for s in scope.split("/")
        )
        top = header.split(prefix, 1)[1]
        root_clk = re.search(rb"\$var wire 1 (\S+) clk \$end", top)[1]
        ids = {}

        def code(key):
            return ids.setdefault(key, len(ids))

        main = code(root_clk)
        outputs, clock = {}, {}
        for block in top.split(b"$scope module ")[1:]:
            name = clean(block.split(b" ", 1)[0].decode())
            pins = {
                p.decode(): code(s)
                for s, p in re.findall(rb"\$var wire 1 (\S+) (Q|Y|CLK) \$end", block)
            }
            if pins:
                out = "Q" if "Q" in pins else "Y"
                outputs[name] = (pins[out], name + "/" + out)
                if "CLK" in pins:
                    clock[name] = pins["CLK"]
        # Match only relevant scalar codes. 2*id+value preserves the output polarity.
        lookup = {
            str(v).encode() + key + b"\n": 2 * i + v
            for key, i in ids.items()
            for v in range(2)
        }
        checks = {}
        signals = [None, None]
        accepted = []
        if sram:
            for i, pin in enumerate((b"req", b"grant")):
                name = re.search(rb"\$var wire 1 (\S+) " + pin + rb" \$end", top)[1]
                for bit, value in (
                    (b"0", False),
                    (b"1", True),
                    (b"x", None),
                    (b"z", None),
                ):
                    checks[bit + name + b"\n"] = i, value
        changes = array("I")
        index = []
        start = None
        for line in f:
            if checks and line in checks:
                i, value = checks[line]
                signals[i] = value
            if line.startswith(b"#"):
                t = int(line[1:])
                if start is None:
                    start = t
                else:
                    assert t - start == (len(index) // 2) * 40000 + (
                        40000 if len(index) % 2 else 17000
                    ), t
                    if sram and len(index) % 2 == 0:
                        # Values immediately before the rising edge. Access is one cycle later.
                        assert None not in signals
                        accepted.append(all(signals))
                    index.append(len(changes))
            elif index:
                hit = lookup.get(line)
                if hit is not None:
                    changes.append(hit)
        index.append(len(changes))
    assert start % 40000 == 0 and len(index) % 2 == 1 and len(index) > 1
    reads = None
    if sram:
        assert not accepted[-1] and any(accepted)
        reads = np.roll(np.asarray(accepted), 1)
        if path.with_suffix(".csv").exists():
            with path.with_suffix(".csv").open() as f:
                rows = list(csv.DictReader(f))
            cursor = 0
            for row in rows:
                stop = cursor + int(row["cycles"])
                assert (
                    int(row["weights"]) + int(row["inputs"]) == reads[cursor:stop].sum()
                )
                cursor = stop
            assert cursor == len(reads)
    return (
        np.frombuffer(changes, dtype=np.uint32),
        np.asarray(index),
        outputs,
        clock,
        len(ids),
        main,
        reads,
    )


def cell_energy(path, ff, outputs, regclk, arrivals, events, n, cycles):
    """Charge of one annotated transition for each driven scalar output."""
    count = np.bincount(events // 2, minlength=n)
    weights = np.zeros(n)
    position = np.zeros((2, 2 * n), int)
    assigned = np.zeros_like(position, bool)
    total = 0.0
    isclk = np.zeros(n, bool)
    isclk[regclk] = True
    for row in path.read_text().splitlines()[3:]:
        internal, _, _, power, raw = row.split()
        name = clean(raw)
        mw = float(power) * 1000
        total += mw
        if not mw:
            continue
        if name in ff and float(internal):
            raise ValueError("Register energy already included")
        code, pin = outputs[name]
        if name.startswith(("clkbuf", "clkload", "clknet")):
            isclk[code] = True
        if not count[code]:
            continue
        # Per-output integrated charge in pC distributed over observed transitions.
        weights[code] += mw * cycles * 40 / (V * count[code])
        for edge in (0, 1):
            for val in (0, 1):
                key = (pin, "^v"[edge], val)
                if key in arrivals:
                    assigned[edge, 2 * code + val] = True
                    position[edge, 2 * code + val] = round(arrivals[key] * B) + LEAD
    actual = weights @ count * V / (40 * cycles)
    leftover = total - actual
    if leftover > 0.01 * total:
        raise ValueError(f"{leftover:.4f}/{total:.4f} mW unattributed")
    return weights, position, assigned, isclk, total, leftover


def estimate(args):
    events, idx, outputs, clock, n, main, reads = read_events(
        args.vcd, args.scope, args.sram
    )
    cycles = len(idx) // 2
    arrivals, ramps = clocks(args.arrivals)
    waves = calibrate(args, ramps)
    ff = {
        clean(name): pol
        for pol, name in re.findall(
            r"__dfxt([pn])_2\s+(\S+)\s*\(", args.netlist.read_text()
        )
    }
    if not ff or ff.keys() != clock.keys():
        raise ValueError(
            f"Check flop types or VCD hierarchy: {len(ff)} vs {len(clock)}"
        )
    regclk = np.array([clock[r] for r in ff])
    regq = np.array([outputs[r][0] for r in ff])
    neg = np.array([ff[r] == "n" for r in ff])
    weights, position, assigned, isclk, total, leftover = cell_energy(
        args.power, ff, outputs, regclk, arrivals, events, n, cycles
    )
    leaf = np.array(
        [
            [round(arrivals[r + "/CLK", e, v] * B) for r in ff]
            for e, v in (("^", 1), ("v", 0))
        ]
    )
    # Output events use midpoint arrival within the matching clock/launch edge.
    # Gaussian widths follow the release logic and clock conventions.
    grid = np.arange(-3 * B, 3 * B + 1) / B
    kernels = []
    for width in (0.8, 0.7, 0.6):
        k = np.exp(-4 * np.log(2) * (grid / width) ** 2)
        kernels.append(k * B / k.sum())
    basis = []
    mask = (np.arange(SPAN) >= 12 * B) & (np.arange(SPAN) < 30 * B)
    for e in (0, 1):
        for polarity in "pn":
            still = (waves[polarity + "0"] + waves[polarity + "high"]) / 2
            for kernel in (still, waves[polarity + "alt"]):
                base = np.where(mask == e, kernel, 0)
                basis.append(np.roll(base, LEAD - 23 * B * e))
    # Accumulate histogram for each unique clock arrival, edge, polarity and activity.
    groups, inv = np.unique(np.concatenate([leaf[0], leaf[1]]), return_inverse=True)
    template = np.stack([np.roll(wave, g) for wave in basis for g in groups])
    inv = inv.reshape(2, -1)
    flags = np.zeros((2, 2 * n), bool)
    waveform = np.zeros((cycles, SPAN), np.float32)
    toggles = active = fallback = 0
    models = np.zeros(4, dtype=np.int64)
    unplaced = 0.0
    for c in range(cycles):
        for e in (0, 1):
            a, b = idx[2 * c + e : 2 * c + e + 2]
            evt = events[a:b]
            flags[e].fill(False)
            flags[e, evt] = True
            assert flags[e, 2 * main + 1 - e], c
            loc = position[e, evt]
            missing = ~assigned[e, evt]
            fallback += int(np.count_nonzero(missing & (weights[evt // 2] > 0)))
            if missing.any():
                loc[missing] = (23 * e + 1) * B + LEAD
                unplaced += float(weights[evt[missing] // 2].sum())
            code = evt // 2
            for choose, k in ((~isclk[code], kernels[e]), (isclk[code], kernels[2])):
                bins = np.bincount(
                    loc[choose] % SPAN, weights[code[choose]], minlength=SPAN
                )
                # Wrap pulse tails to preserve charge at a period boundary.
                conv = np.convolve(bins, k)
                conv[: len(k) - 1] += conv[SPAN:]
                waveform[c] += np.roll(conv[:SPAN], -(len(k) // 2))
        en = flags[0, 2 * regclk + 1]
        assert np.array_equal(en, flags[1, 2 * regclk]), c
        changed = flags[:, 2 * regq] | flags[:, 2 * regq + 1]
        assert not np.any(changed[0] & neg | changed[1] & ~neg)
        update = changed.any(axis=0)
        assert not np.any(update & ~en)
        toggles += int(update.sum())
        active += int(en.sum())
        typ = (2 * neg + update)[en]
        models += np.bincount(typ, minlength=4)
        hits = np.concatenate(
            [(typ + 4 * e) * len(groups) + inv[e, en] for e in (0, 1)]
        )
        waveform[c] += np.bincount(hits, minlength=len(template)) @ template
    waveform += leftover / V
    mw = float(waveform.mean(dtype=np.float64)) * V
    ff_mw = (
        V
        * (models @ np.mean(np.array(basis).reshape(2, 4, SPAN), axis=2).sum(axis=0))
        / cycles
    )
    if not np.isclose(mw, total + ff_mw, rtol=1e-6):
        raise ValueError(
            f"Current integral {mw} differs from source power {total + ff_mw}"
        )
    untimed_mw = unplaced * V / (40 * cycles)
    if untimed_mw > 0.01 * total:
        raise ValueError(f"Missing arrivals for {untimed_mw:.4f}/{total:.4f} mW")

    def smooth(length):
        width = int(B * length)
        return np.convolve(
            waveform.ravel(), np.ones(width) / width, mode="same"
        ).reshape(cycles, -1)

    avg = smooth(1)
    mask = np.roll(mask, LEAD)
    rise, fall = avg[:, ~mask], avg[:, mask]
    result = {
        "cycles": cycles,
        "flops": len(ff),
        "ramp_ns": ramps,
        "clocked_fraction": active / (cycles * len(ff)),
        "q_toggles": toggles,
        "untimed_events": fallback,
        "untimed_mw": untimed_mw,
        "liberty_mw": total,
        "unattributed_mw": max(0.0, leftover),
        "ff_mw": ff_mw,
        "total_mw": mw,
        "energy_nj": mw * cycles * 0.04,
        "avg_ma": mw / V,
        "peak_ma": float(waveform.max()),
        "peak_1ns_ma": float(avg.max()),
        "rise_1ns_ma": float(rise.max()),
        "fall_1ns_ma": float(fall.max()),
        "peak_500ps_ma": float(smooth(0.5).max()),
        "peak_2ns_ma": float(smooth(2).max()),
        "p95_1ns_ma": float(np.percentile(avg.max(axis=1), 95)),
        "worst_cycle": int(avg.argmax() // SPAN),
        "peak_cycle_ma": float(waveform.mean(1).max()),
    }

    if args.sram:
        result["sram"] = memory(args.root, avg, reads, mw, int(np.median(leaf[0])))
    return result


def memory(root, logic, reads, mw, delay):
    """Overlay 16 idle bytes, replacing four by reads only on granted cycles."""
    path = root / "artifacts/releases/lean-dec9/inputs/power-profiles.tar.gz"
    manifest = json.loads(
        (root / "verification/electrical/power/profiles.json").read_text()
    )
    result = {"reads": int(reads.sum()), "edge_ns": delay / B}
    # SRAM demand differs only between idle and read cycles. For each bin,
    # retain the highest logic activity of each kind and its originating cycle.
    slots = np.stack(
        [np.where(t[:, None], logic, -np.inf).argmax(axis=0) for t in (~reads, reads)]
    )
    maxima = logic[slots, np.arange(SPAN)]
    with tarfile.open(path) as tar:

        def checked(name):
            data = tar.extractfile("profiles/" + name).read()
            if hashlib.sha256(data).hexdigest() != manifest[name]["sha256"]:
                raise ValueError("Unexpected SRAM profile " + name)
            return data

        for profile in ("bank1b3", "bank3b1-highc"):
            stem = f"sram-{profile}-3310mv-50ps"
            meta = json.loads(checked(stem + ".json"))
            assert meta["period_ns"] == 40 and meta["high_ns"] == 23
            with np.load(io.BytesIO(checked(stem + ".npz"))) as data:
                phase = data["phase"]
                times = np.where(phase <= 1, phase * 23, 23 + (phase - 1) * 17)

                def byte(operation, times=times, meta=meta, data=data):
                    t = (np.arange(SPAN) + 0.5 - LEAD - delay) / B
                    wave = np.interp(t % 40, times, data[operation + "_A"])
                    pc = meta["operations"][operation]["profile_charge_pC"]
                    return wave * pc * B / wave.sum()  # mA, conserve measured charge

                idle = byte("idle")
                delta = 4 * (byte("read") - idle)
            idle_ma = float(16 * idle.mean())
            active_ma = float(delta.mean() * reads.mean())
            power = mw + (idle_ma + active_ma) * meta["supply_V"]
            # The same clock offsets apply to every byte. Smooth the two possible
            # pulses in a 1 ns window. Retain the block contribution at each peak.
            pulses = np.array([16 * idle, 16 * idle + delta])
            smooth = np.array(
                [
                    np.convolve(np.tile(w, 3), np.ones(B) / B, mode="same")[
                        SPAN : 2 * SPAN
                    ]
                    for w in pulses
                ]
            )
            peaks = []
            for shift in range(-15, 16):
                combined = maxima + np.roll(smooth, shift, axis=1)
                i, j = np.unravel_index(combined.argmax(), combined.shape)
                peaks.append(
                    (
                        float(combined[i, j]),
                        shift / B,
                        int(slots[i, j]),
                        float(maxima[i, j]),
                    )
                )
            peak, offset, cycle, block = max(peaks)
            result[profile] = {
                "avg_ma": mw / V + idle_ma + active_ma,
                "idle_ma": idle_ma,
                "increment_ma": active_ma,
                "total_mw": power,
                "energy_nj": power * len(reads) * 0.04,
                "peak_1ns_ma": peaks[15][0],
                "low_1ns_ma": min(peaks)[0],
                "worst_1ns_ma": peak,
                "worst_shift_ns": offset,
                "worst_cycle": cycle,
                "block_at_peak_ma": block,
                "sram_at_peak_ma": peak - block,
                "overlap": peak / (float(smooth.max()) + float(logic.max())),
            }
    return result


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions to validate the VCD")
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("vcd", "power", "netlist", "arrivals", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--sram", action="store_true", help="Overlay released GF180 SRAM byte profiles"
    )
    parser.add_argument("--scope", default="tb/dut")
    args = parser.parse_args()
    args.root = args.root.resolve()
    result = estimate(args)
    text = json.dumps(result, indent=2)
    args.out.write_text(text + "\n")
    print(text)
