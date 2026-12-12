"""Read only completed runs. All event times are interpolated in ns."""

import json
import math
import sys
from pathlib import Path

import numpy as np
from bundle import sha

SOLVERS = {
    # Template 1.6.3, nix-eda 8.0.0 on Apple silicon. The diagnostic
    # build has a separate hash and is never accepted as the stock solver.
    "6964d059df151f9a4796a66bd45a9b22db4acc8b95d0655dae26c6e2a6a6a985": "stock-47",
    "2784abeb765f8d57292372e8440c8a57d5edd93224b9a2d5a1ffe8edf2a70e34": "sidewall-diagnostic-47",
    # Retain the solver identities for the frozen Lean reports.
    "51b47408ba37bd982ddad28cfa70a30ca0c89d633d2465ded329185304a80413": "stock-47",
    "900655ecf3026bea5629334f88a8ef2e214b9ff442ce9554594b2f1252dc4a69": "sidewall-diagnostic-47",
}


def read(d):
    f = d / "signals.raw"
    if "aborted" in (d / "log").read_text().lower():
        raise ValueError(f"Aborted simulation in {d}")
    with f.open("rb") as src:
        header = []
        while (line := src.readline()) != b"Binary:\n":
            if not line or len(header) > 20000:
                raise ValueError("Missing binary data")
            header.append(line.decode().strip())
        offset = src.tell()
    names = [line.split()[1] for line in header[header.index("Variables:") + 1 :]]
    n = int(next(line for line in header if line.startswith("No. Points:")).split()[-1])
    if f.stat().st_size - offset != n * len(names) * 8 or n < 2 or names[0] != "time":
        raise ValueError("Raw length mismatch")
    data = np.memmap(f, offset=offset, dtype="<f8", mode="r", shape=(n, len(names)))
    t = data[:, 0] * 1e9
    if (
        abs(t[-1] - json.loads((d / "params.json").read_text())["params"]["stop"])
        > 0.0001
        or np.any(np.diff(t) <= 0)
        or not np.isfinite(data).all()
    ):
        raise ValueError("Invalid or incomplete time series")
    return t, {
        k[2:-1] if k.startswith("v(") else k: np.ascontiguousarray(x)
        for k, x in zip(names, data.T, strict=True)
    }


def edges(t, x, level=0.0):
    y = x - level
    ix = np.flatnonzero((y[1:] >= 0) != (y[:-1] >= 0))
    return (t[ix] - y[ix] * (t[ix + 1] - t[ix]) / (y[ix + 1] - y[ix])).tolist()


def duration(t, x, level):
    ev = edges(t, x, level)
    if x[0] >= level:
        ev.insert(0, float(t[0]))
    if x[-1] >= level:
        ev.append(float(t[-1]))
    return sum(b - a for a, b in zip(ev[::2], ev[1::2], strict=True))


def span(x):
    return [float(x.min()), float(x.max())]


def stress(t, v, fets):
    by = {}
    seen = set()
    for name, dev, d, g, s, b in fets:
        kind = "thin" if "03v3" in dev else "thick"
        tag = (
            (
                "input"
                if name.startswith("xin")
                else "output"
                if name.startswith("xo")
                else "clamp"
            )
            + "_"
            + kind
        )
        slot = by.setdefault(tag, {"count": 0, "gate_V": 0.0, "any_V": 0.0})
        slot["count"] += 1
        for a, c, gate in (
            (g, s, True),
            (g, d, True),
            (g, b, True),
            (d, s, False),
            (d, b, False),
            (s, b, False),
        ):
            if (tag, a, c, gate) in seen:
                continue
            seen.add((tag, a, c, gate))
            q = np.abs(v[a] - v[c])
            j = int(q.argmax())
            if q[j] > slot["any_V"]:
                slot.update(any_V=q[j], instance=name, nodes=[a, c], time_ns=t[j])
            if gate:
                slot["gate_V"] = max(slot["gate_V"], q[j])
    return by


def receiver(t, x, mode):
    cr = [edges(t, x, k) for k in [0.8, 1.5, 2.0]]
    if mode == "pulse":
        ok = (
            x[0] < 0.8
            and x[-1] < 0.8
            and all(len(c) == 2 and 0 < c[0] < 40 < c[1] for c in cr)
        )
    elif mode == "fall":
        ok = x[0] > 2 and x[-1] < 0.8 and all(len(c) == 1 for c in cr)
    elif mode == "low":
        ok = x.max() < 0.8
    else:
        ok = x.min() > 2.0
    window = abs(cr[0][-1] - cr[2][-1]) if mode in ("fall", "pulse") and ok else None
    return {
        "V": span(x),
        "edges_ns": cr,
        "logic": bool(ok),
        "fall_2V_to_0v8_ns": window,
        "rise_0v8_to_2V_ns": (cr[2][0] - cr[0][0]) if mode == "pulse" and ok else None,
    }


def captured_receiver(t, x, levels):
    """Require the captured levels and exactly the expected crossings in each clock cycle."""
    if len(levels) != 3 or any(bit not in (0, 1) for bit in levels) or not (t[0] < 40 < t[-1]):
        raise ValueError("Expected three binary levels over two 25 MHz launches")
    cr = [edges(t, x, k) for k in (0.8, 1.5, 2.0)]
    expected = [j for j in range(2) if levels[j] != levels[j + 1]]
    ok = all(
        len(c) == len(expected) and all(40 * j < edge < 40 * (j + 1) for j, edge in zip(expected, c))
        for c in cr
    )
    samples = (x[0], np.interp(40, t, x), x[-1])
    ok = ok and all(v > 2 if bit else v < 0.8 for bit, v in zip(levels, samples))
    return {"V": span(x), "levels": levels, "edges_ns": cr, "logic": bool(ok)}


def report(d):
    t, v = read(d)
    params = json.loads((d / "params.json").read_text())
    # The distributed Q8 run can include quiet inputs during the preceding
    # core activity. Receiver timing is relative to the original bus stimulus.
    start = params.get("feedback", {}).get("pre_ns", 0.0)
    if start:
        if not 0 < start < t[-1] or abs(t[-1] - start - 61) > 0.0001:
            raise ValueError("Incomplete readback window")
        first = t.searchsorted(start, side="right")
        for name, x in v.items():
            v[name] = np.r_[np.interp(start, t, x), x[first:]]
        t = np.r_[0.0, t[first:] - start]
    if any(sha(d / name) != digest for name, digest in params["views"].items()):
        raise ValueError("Simulator inputs differ from this run")
    if params["deck_sha256"] != sha(d / "deck.cir"):
        raise ValueError("Deck changed after generation")
    opt = params["options"]
    mode = opt["pattern"]
    stopped = mode in ("reset-ref", "warm")
    core = v["vcore"] - v["gcore"]
    rails = [v[f"vp{i}"] - v[f"vn{i}"] for i in range(1, 73)]
    out = {
        "options": opt,
        "solver": SOLVERS.get(params["simulator_sha256"], "unrecognized build"),
        "def_sha256": params["def_sha256"],
        "points": len(t),
        "end_ns": t[-1],
        "core_V": span(core),
        "ring_V": [min(x.min() for x in rails), max(x.max() for x in rails)],
        "max_site_ns_over_3v63": max(duration(t, x, 3.63) for x in rails),
        "max_site_ns_under_3V": max(duration(t, -x, -3.0) for x in rails),
    }
    if opt.get("stress") and not (d / "caps.json").is_file():
        raise ValueError("Stress case lacks capacitor checks")
    if (d / "caps.json").exists():
        caps = json.loads((d / "caps.json").read_text())
        low = min((v[p] - v[n]).min() for p, n in caps.values())
        error = (1 - math.tanh(6.25 * low - 4.1875)) * 0.00107 / 0.002177
        if error > 1e-7:
            raise ValueError("MOS capacitor linearization invalid")
        out.update(capacitors=len(caps), min_cap_bias_V=low, cap_error=error)
    if opt.get("stress"):
        out["stress"] = stress(t, v, json.loads((d / "fets.json").read_text()))
    out["inputs"] = {}
    for site in (1, 2, 44):
        x = v[f"p{site}"]
        n = v[f"vn{site}"]
        p = v[f"vp{site}"]
        y = v[f"y{site}"] - v["gcore"]
        u = y / core
        count = (
            3
            if site == 1 and not stopped
            else int(site == 2 and (mode == "release" or stopped))
        )
        crossings = [edges(t, u, k) for k in (0.3, 0.5, 0.7)]
        ok = all(len(c) == count for c in crossings)
        if site == 44 and opt.get("d31_high"):
            ok = ok and u.min() > 0.7
        elif site == 44 or (site == 1 and stopped):
            ok = ok and u.max() < 0.3
        if site == 2 and not count:
            ok = ok and u.min() > 0.7
        if site == 1 and not stopped:
            ok = (
                ok
                and u[0] < 0.3
                and 0
                < crossings[1][0]
                < 20
                < crossings[1][1]
                < 40
                < crossings[1][2]
                < 60
            )
        if site == 2 and stopped:
            ok = ok and u[0] > 0.7 and u[-1] < 0.3 and 3 < crossings[1][0] < 15
        if site == 2 and count and not stopped:
            ok = ok and u[0] < 0.3 and u[-1] > 0.7 and 20 < crossings[1][0] < 40
        j = int(np.argmin(x - n))
        branch = v[f"i(v.xin{site}.vlow)"]
        entry = {
            "pad_minus_DVSS_V": span(x - n),
            "max_above_DVDD_V": max(0.0, (x - p).max()),
            "below_minus_300mV_ns": duration(t, n - x, 0.3),
            "above_plus_300mV_ns": duration(t, x - p, 0.3),
            "min_at_ns": t[j],
            "board_V_at_min": x[j],
            "local_ground_V_at_min": n[j],
            "bond_peak_mA": np.abs(v[f"i(lbw{site})"]).max() * 1e3,
            "low_diode_branch_peak_uA": np.abs(branch).max() * 1e6,
            "low_diode_at_min_uA": branch[j] * 1e6,
            "pad_mid_ns": edges(t, (x - n) / (p - n), 0.5),
            "core_mid_ns": crossings[1],
            "core_V": span(y),
            "logic": bool(ok),
        }
        if site == 1 and ok and not stopped:
            entry.update(
                high_low_ns=np.diff(crossings[1]).tolist(),
                period_ns=crossings[1][2] - crossings[1][0],
            )
        out["inputs"][str(site)] = entry
    if mode in ("warm", "routed", "captured"):
        key = "2" if mode == "warm" else "1"
        y = out["inputs"][key]["core_mid_ns"]
        if y:
            target = (
                opt["reset_anchor"]
                if mode == "warm"
                else opt["clock_anchor"] + params["view"]["clock_arc_ns"]
            )
            out["anchor_error_ps"] = 1000 * (y[0] - target)
    out["outputs"] = {}
    if mode == "captured" and len(opt["captured_levels"]) != 11:
        raise ValueError("Missing clocked return pins")
    for i in range(11):
        if mode == "captured":
            out["outputs"][str(i)] = {
                k: captured_receiver(t, v[n], opt["captured_levels"][i])
                for k, n in [("pin", f"rx{i}"), ("die", f"xo{i}.xreceiver.die0")]
            }
            continue
        level = "pulse"
        if stopped:
            level = "fall" if mode == "warm" and i not in (8, 10) else "low"
        elif i == 10 and opt.get("irq_high"):
            level = "high"
        elif i in [8, 9]:
            level = (
                "high"
                if mode != "release"
                and not (i == 8 and (mode == "routed" or opt.get("irq_high")))
                else "low"
            )
        elif i == 10 or mode in ("release", "quiet") or (mode == "single" and i < 7):
            level = "low"
        out["outputs"][str(i)] = {
            k: receiver(t, v[n], level)
            for k, n in [("pin", f"rx{i}"), ("die", f"xo{i}.xreceiver.die0")]
        }
    out["logic"] = all(item["logic"] for item in out["inputs"].values()) and all(
        item["logic"] for part in out["outputs"].values() for item in part.values()
    )
    out["TI_pin_V"] = [
        min(v[f"rx{i}"].min() for i in range(11)),
        max(v[f"rx{i}"].max() for i in range(11)),
    ]
    out["sha256"] = {
        name: sha(d / name)
        for name in ["deck.cir", "params.json", "pad.inc", "signals.raw"]
    }
    (d / "summary.json").write_text(json.dumps(out, indent=2, allow_nan=False) + "\n")
    print(
        d.name,
        out["logic"],
        out["ring_V"],
        out["inputs"]["44"]["pad_minus_DVSS_V"],
        out["inputs"]["1"]["core_mid_ns"],
    )
    return out


if __name__ == "__main__":
    for name in sys.argv[1:]:
        report(Path(name))
