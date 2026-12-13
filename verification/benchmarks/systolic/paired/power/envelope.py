"""Replay changes to the 16-lane board against verified nonlinear traces."""

import argparse
import csv
import sys
from pathlib import Path

import numpy as np
import supply
from core import LAYOUT, digest, read
from network import Network, loads
from nonlinear import W, calibration, extended, model, static_high
from rail_fixture import PARTS, VOLTAGE, bypass
from readback import raw_read
from replay import current_events
from write_grid import terminal_response

# Switch mOhm, loop nH, extra effective bypass nF, capacitor ESR mOhm, ESL nH.
FEED = {
    "existing": (45, 3, 0, 0, 0),
    "short-loop": (45, 1, 0, 0, 0),
    "post-cap": (45, 3, 47, 20, 0.5),
    "short-bypass": PARTS,
    "weak": (45, 1.5, 33, 25, 0.75),
    "strong": (30, 0.5, 68, 10, 0.3),
}
SUPPLY = {"gold": ("au2", "high"), "copper": ("cu", "center")}


def network(mesh, dt, profile, fixture):
    from source_ac import Feed, cases

    n = (Network if fixture == "ideal" else Feed)(mesh, dt)
    n.package(profile)
    if fixture != "ideal":
        r, loop, cap, esr, esl = FEED[fixture]
        n.source(r, loop, *cases["stress"][2:])
        if cap:
            bypass(n, cap, esr, esl)
    return n


def feed(n, x, dc):
    if not hasattr(n, "supply"):
        return {}
    pre = dc + x[:, n.names["U12.5"]]
    post = dc + x[:, n.supply]
    f = dc + x[:, n.names["R200.1"]] - x[:, n.names["mbR201_2"]]
    return {
        "pre": pre,
        "post": post,
        "F": f,
        "F_D": f - (pre - post),
        "i_mA": x[:, n.current] * 1e3,
    }


def trusted():
    with Path(supply.__file__).with_name("nonlinear.csv").open() as file:
        return {row["case"]: row for row in csv.DictReader(file)}


class Replay:
    def __init__(self, d, step):
        p = read(d / "params.json")
        r = read(d / "result.json")
        c = read(d / "check.json")
        assert r["params_sha256"] == digest(d / "params.json")
        assert (
            r["raw_sha256"]
            == digest(d / "signals.raw")
            == trusted()[d.name]["raw_sha256"]
        )
        assert r["passes_current_check"] and r["io_ok"] and r["bus_ok"]
        assert c["residual"] < 1e-7 and c["error_mV"] < 0.35 and c["ready_ok"]
        assert p["params"]["stop"] == 200 and p["def_sha256"] == digest(
            LAYOUT / "chip_top.def"
        )
        assert p["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
        for item in (
            "load.npz",
            "events.json",
            "bonds.json",
            "channels.json",
            "grid-check.json",
        ):
            assert digest(d / item) == p["files"][item]
        case = p["window"]
        _, self.mesh, m = model(case)
        assert m["high_activity"] == p["capture"]
        assert [list(e) for e in current_events(case)] == read(d / "events.json")
        assert p["case_args"]["upstream"] == "ideal" or read(d / "op.json")["pass_dc"]
        self.d = d
        self.source = p["params"]["dc"]
        self.feed = "ideal" if p["case_args"]["upstream"] == "ideal" else "existing"
        self.scale = p["scale"]
        self.wire = "gold" if p["profile"] == "high" else "copper"
        self.step = step
        self.dt = step * 1e-12
        self.idle = [] if p.get("idle_pins") else static_high(case, m)
        self.ready = (d / "ready.json").exists()
        self.sites = [z["site"] for z in read(d / "channels.json")]
        b = read(d / "bonds.json")
        assert b == read(W / "bonds" / (SUPPLY[self.wire][0] + ".json"))
        self.pins = b["pins"][:16]
        self.returns = b["returns"] + ([56] if self.ready else [])
        t, v = raw_read(d)
        self.ts = np.arange(0, 200, step * 0.001)

        def sample(cols):
            return np.column_stack([np.interp(self.ts, t, v[k]) for k in cols])

        self.current = sample(
            [f"i(lbw{i})" for i in b["pins"]] + (["i(lready)"] if self.ready else [])
        )
        self.ground = sample(
            [f"i(vcg{i})" for i in b["pins"][16:]]
            + (["i(vreturn)"] if self.ready else [])
        )
        self.vp = sample([f"vp{i}" for i in range(1, 73)])
        self.vn = sample([f"vn{i}" for i in range(1, 73)])
        self.pad = sample([f"p{i}" for i in self.sites])
        q = np.load(d / "load.npz")["values"]
        clean = loads(case, p["index"], 5, self.mesh) * self.scale
        if p["case_args"]["wave"]:
            # Only the active write SRAM lanes can differ on the measured case.
            clean[:, 7:11] = q[:, 7:11]
        assert np.array_equal(clean, q)
        levels, (kcl, error, e1, e2) = terminal_response(
            d, self.mesh, q, t, v, self.pins[10:]
        )
        assert kcl < 1e-6 and error < 1.1e-5 and max(e1, e2) < 1e-7
        self.levels = np.column_stack([np.interp(self.ts, t, x) for x in levels.T])
        self.q = (
            q
            if step == 5
            else np.column_stack(
                [
                    np.interp(self.ts, np.arange(len(q)) * 0.005, x, period=200)
                    for x in q.T
                ]
            )
        )
        self.materials = {name: self.material(name) for name in SUPPLY}
        self.R, self.L = self.materials[self.wire]
        self.external = self.anchor(r.get("upstream_V"))
        self.original = r

    def material(self, wire):
        key, profile = SUPPLY[wire]
        b = read(W / "bonds" / f"{key}.json")
        assert b["pins"][:16] == self.pins
        L = extended(b, profile)[0] if self.ready else np.asarray(b[profile]["L_nH"])
        return np.asarray(b[profile]["R85_ohm"][:16]), L[:16] * 1e-9

    def stimulus(self, n):
        a = np.zeros((len(self.ts), len(n.names)))
        for i, k in enumerate(self.pins):
            a[:, n.names[f"cobU102_{k}"]] -= self.current[:, i]
        for i, k in enumerate(self.returns):
            a[:, n.names[f"cobU102_{k}"]] -= self.ground[:, i]
        return a

    def anchor(self, post):
        # Isolate the board. It sees the 16 recorded feed currents and
        # each signal's measured return current. Recover finger voltages.
        n = network(self.mesh, self.dt, SUPPLY[self.wire][1], self.feed)
        ids = [n.names[f"bond{i}"] for i in range(16)]
        n.g[ids, :] = 0
        n.c[ids, :] = 0
        n.g[ids, ids] = 1
        # Ground the disconnected die so the DC solve stays nonsingular.
        for name in ("v0", "g0", "vp1", "vn1"):
            n.g[n.names[name], n.names[name]] += 1
        x, e = n.integrate(self.stimulus(n), dc_state=True)
        assert e < 1e-7
        self.feed_error = 0
        if post:
            u = feed(n, x, self.source)["post"]
            self.feed_error = max(abs(u.min() - post[0]), abs(u.max() - post[1]))
            assert self.feed_error < 0.001, self.feed_error
        return x[:, [n.names[f"cobU102_{j}"] for j in self.pins]]

    def evaluate(self, fixture, wire, dc, label=""):
        reference = label == "baseline"
        # Board nodes use absolute excursions from the chosen source, while
        # die nodes and 16 feed currents are deltas from measured activity.
        # Subtract the old R*i + L*di/dt branch drop from the new one.
        n = network(self.mesh, self.dt, SUPPLY[wire][1], fixture)
        r, L = self.materials[wire]
        ids = [n.names[f"bond{i}"] for i in range(16)]
        n.g[np.ix_(ids, ids)] = np.diag(r)
        n.c[np.ix_(ids, ids)] = L[:, :16]
        a = self.stimulus(n)
        a[:, ids] = self.current[:, :16] * (self.R - r) - self.external
        if wire != self.wire:
            di = np.diff(self.current, axis=0, prepend=self.current[:1]) / self.dt
            a[:, ids] += di @ (self.L - L).T
        if not reference:
            a[:, : n.n] -= self.q * (dc / (3.285 * self.scale) - 1)
            a[:, n.n : 2 * n.n] = -a[:, : n.n]
            for i in [] if label == "transfer" else self.idle:
                a[:, n.names[f"vp{i}"]] -= 3.63 / 9900
        x, res = n.integrate(a, dc_state=True)
        assert res < 1e-7
        shift = dc - self.source
        lo, hi, sram = self.core(n, a, x, shift)
        vp = self.vp + shift + x[:, [n.names[f"vp{i}"] for i in range(1, 73)]]
        vn = self.vn + x[:, [n.names[f"vn{i}"] for i in range(1, 73)]]
        io = vp - vn
        sites = np.asarray(self.sites) - 1
        row = {
            "run": self.d.name,
            "step_ps": self.step,
            "fixture": label or fixture,
            "wire": wire,
            "dc_V": dc,
            "core_min_V": lo,
            "core_max_V": hi,
            "sram_min_V": sram,
            "io_min_V": io.min(),
            "io_max_V": io.max(),
            "pin_over_V": max(0, (self.pad - vp[:, sites]).max()),
            "pin_under_V": max(0, (vn[:, sites] - self.pad).max()),
        }
        for name, vec in feed(n, x, dc).items():
            row[name + "_min"] = vec.min()
            row[name + "_max"] = vec.max()
        row["residual"] = float(f"{res:.3g}")
        row["feed_error_mV"] = 1000 * self.feed_error
        if reference:
            assert np.abs(x[:, : 2 * n.n]).max() < 1e-8
            err = max(
                abs(lo - self.original["core"]["min_V"]),
                abs(hi - self.original["core"]["max_V"]),
            )
            assert err < 0.0003, err
        return {
            k: round(float(s), 8) if isinstance(s, float) and k != "residual" else s
            for k, s in row.items()
        }

    def core(self, n, a, x, shift):
        v = x[:, : n.n]
        g = x[:, n.n : 2 * n.n]
        m = self.mesh
        hv, hg = m["hv"], m["hg"]
        c = np.diff(
            v - g,
            axis=0,
            prepend=(n.initial[: n.n] - n.initial[n.n : n.n * 2])[None, :],
        ) * (m["c"] / n.dt)
        u = a[:, 3 : n.n] - c[:, 3:]
        delta = np.column_stack(
            (v[:, 0] + shift, v @ m["gv"][1:3].T, g[:, 0], g @ m["gg"][1:3].T, u)
        )
        basis = np.column_stack((hv[:, :3], -hg[:, :3], hv[:, 3:] + hg[:, 3:])).T.copy()
        levels = self.levels + delta
        lo = 10
        hi = 0
        sram = 10
        for j in range(0, len(x), 192):
            values = levels[j : j + 192] @ basis
            lo = min(lo, values.min())
            hi = max(hi, values.max())
            sram = min(sram, values[:, : sum(m["sizes"])].min())
        return lo, hi, sram


# Two regulator targets at ±0.5% and ±10 mV external disturbance. Evaluate
# endpoints at the source so the impedance model accounts for droop once.
POINTS = {3.35: (3.32325, 3.37675), 3.36: tuple(VOLTAGE.values())}


def sweep(folder, step):
    calibration()
    run = Replay(folder, step)
    yield run.evaluate(run.feed, run.wire, run.source, "baseline")
    if folder.name in ("low", "raised"):
        yield run.evaluate(
            "existing", "gold", 3.32 if folder.name == "low" else 3.285, "transfer"
        )
    for fixture in FEED:
        for target, limits in POINTS.items():
            if step < 5 and (target != 3.36 or fixture not in ("short-bypass", "weak")):
                continue
            if step == 1.25 and fixture != "short-bypass":
                continue
            for dc in limits:
                for wire in SUPPLY:
                    yield run.evaluate(fixture, wire, dc)


def emit(rows):
    writer = None
    for row in rows:
        if writer is None:
            keys = list(row)
            if "pre_min" not in keys and "feed_error_mV" in keys:
                keys[-2:-2] = [
                    term + "_" + edge
                    for term in ("pre", "post", "F", "F_D", "i_mA")
                    for edge in ("min", "max")
                ]
            writer = csv.DictWriter(sys.stdout, fieldnames=keys, lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()


def summary(folder):
    anchors = trusted()
    records = []
    tests = []
    # Distinguish re-reading the original observation from actually predicting
    # another source. Only the low/raised pair uses identical interface timing.
    for name in anchors:
        with (folder / (name + ".csv")).open() as f:
            rows = list(csv.DictReader(f))
        assert all(
            row["run"] == name
            and float(row["step_ps"]) == 5
            and float(row["residual"]) < 1e-7
            for row in rows
        )
        for row in rows:
            fixture = row["fixture"]
            if fixture in FEED:
                records.append(row)
                continue
            assert fixture in ("baseline", "transfer")
            target = (
                name
                if fixture == "baseline"
                else {"low": "raised", "raised": "low"}[name]
            )
            original = anchors[target]
            assert row["dc_V"] == original["source_V"]

            def error(pairs, row=row, original=original):
                return round(
                    1e3
                    * max(abs(float(row[a]) - float(original[b])) for a, b in pairs),
                    5,
                )

            check = {
                "run": name,
                "against": target,
                "core_error_mV": error([(k, k) for k in ("core_min_V", "core_max_V")]),
                "io_error_mV": error(
                    [(k, k + "_all") for k in ("io_min_V", "io_max_V")]
                ),
                "post_error_mV": error(
                    [("post_" + j, "U12_6_" + j + "_V") for j in ("min", "max")]
                )
                if row["post_min"]
                else "",
            }
            assert (
                max(
                    check["core_error_mV"],
                    check["io_error_mV"],
                    check["post_error_mV"] or 0,
                )
                < 1
            )
            tests.append(check)
    assert len(tests) == len(anchors) + 2
    print(tests, file=sys.stderr)
    for target, limits in POINTS.items():
        for fixture in FEED:
            cases = [
                r
                for r in records
                if r["fixture"] == fixture and float(r["dc_V"]) in limits
            ]
            assert len(cases) == len(anchors) * 4
            assert len({(r["run"], r["wire"], r["dc_V"]) for r in cases}) == len(cases)
            row = {"target_V": target, "fixture": fixture, "corners": len(cases)}
            for key in (
                "core_min_V",
                "core_max_V",
                "sram_min_V",
                "io_min_V",
                "io_max_V",
                "pin_over_V",
                "pin_under_V",
                "pre_min",
                "pre_max",
                "post_min",
                "post_max",
                "F_min",
                "F_max",
                "F_D_min",
                "F_D_max",
                "i_mA_min",
                "i_mA_max",
            ):
                pick = min if "_min" in key else max
                peak = pick(cases, key=lambda x: float(x[key]))
                row[key] = round(float(peak[key]), 6)
                if key in ("core_min_V", "core_max_V", "io_max_V", "post_max"):
                    row[key + "_case"] = peak["run"] + "/" + peak["wire"]
            yield row


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    flags = cli.add_mutually_exclusive_group()
    flags.add_argument(
        "--step",
        type=float,
        choices=(1.25, 2.5, 5),
        default=5,
        help="integration step in ps. Finer settings repeat the 3.36 V shortlist",
    )
    flags.add_argument(
        "--summary", action="store_true", help="aggregate one CSV per captured run"
    )
    args = cli.parse_args()
    emit(summary(args.folder) if args.summary else sweep(args.folder, args.step))
