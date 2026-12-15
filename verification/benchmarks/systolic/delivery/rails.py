# SPDX-License-Identifier: Apache-2.0
"""Controlled power-delivery sensitivities for the routed Guard layout."""

import argparse
import csv
from contextlib import ExitStack
from dataclasses import dataclass, replace
from functools import lru_cache, partial
from itertools import product
from pathlib import Path
from unittest.mock import patch

import dispersive
import network
import numpy as np
import rail_fixture
import return_window
import supply
from core import BASE, LAYOUT, OUT, read
from cycle_power import pulses
from fill import fillers
from fp_stagger import moved
from guard import READ, WRITE, fixture, prepare
from registers import gated
from split_supply import separate


@dataclass(frozen=True)
class Trial:
    bond: float = 1
    grid: float = 1
    board: float = 1
    advance: int = 0
    groups: int = 0
    tree: float = 0
    mapped: bool = False
    # 1 replaces every eligible cell. Larger values specify added pF.
    fill: float = 0
    local: bool = False


TRIALS = {
    "control": Trial(),
    "advance": Trial(advance=350),
    "bond90": Trial(bond=0.90),
    "bond75": Trial(bond=0.75),
    "bond50": Trial(bond=0.50),
    "grid90": Trial(grid=0.90),
    "grid80": Trial(grid=0.80),
    "board50": Trial(board=0.50),
    "spread20": Trial(fill=20),
    "local20": Trial(fill=20, local=True),
    "spread100": Trial(fill=100),
    "fill4": Trial(fill=1),
    "rows": Trial(groups=2),
    "groups": Trial(groups=8),
    "groups-cts": Trial(groups=8, tree=0.5),
    "advance-groups": Trial(advance=350, groups=8),
    "advance-grid": Trial(advance=350, grid=0.90),
    "advance-fill": Trial(advance=350, fill=100),
    "advance-bond": Trial(advance=350, bond=0.90),
    "rows-fill": Trial(groups=2, fill=1),
    "groups-fill": Trial(groups=8, fill=1),
    "groups-100": Trial(groups=8, fill=100),
    "groups-200": Trial(groups=8, fill=200),
    "rows-200": Trial(groups=2, fill=200),
    "groups-bond": Trial(groups=8, bond=0.90),
    "advance-4": Trial(advance=350, fill=1),
    "advance-200": Trial(advance=350, fill=200),
    "bond110": Trial(bond=1.1),
    "base": Trial(grid=1 / 1.28),
    "groups-cts-4": Trial(groups=8, tree=0.5, fill=1),
    "base-fill": Trial(grid=1 / 1.28, fill=1),
    "base-groups": Trial(grid=1 / 1.28, groups=8),
    "base-both": Trial(grid=1 / 1.28, groups=8, fill=1),
}


def change_mesh(mesh, trial, lossy=False):
    # Reference potential columns stay unity. Only the impedance columns
    # of the probe reconstruction scale with sheet resistance.
    if trial.grid != 1:
        for g, h in [("gv", "hv"), ("gg", "hg")]:
            mesh[g] /= trial.grid
            assert np.all(mesh[h][:, 0] == 1)
            mesh[h][:, 1:] *= trial.grid
    if lossy:
        assert trial.fill in (0, 1)
        delta, poles = fillers(LAYOUT, mesh, trial.fill, lossy)
        mesh["c"] += delta
        return poles
    if trial.fill:
        delta, _ = fillers(LAYOUT, mesh, True, False)
        if trial.local:
            # Use zones within one tile of either baseline dip.
            for j in np.flatnonzero(delta):
                _, x, y = mesh["labels"][j].split("_")
                if min(max(abs(int(x) - a), abs(int(y) - b)) for a, b in [(10, 10), (4, 5)]) > 1:
                    delta[j] = 0
        if trial.fill > 1:
            assert trial.fill * 1e-12 < delta.sum()
            delta *= trial.fill * 1e-12 / delta.sum()
        mesh["c"] += delta
    return []


def demand(trial, case, index, step, mesh):
    q = moved(-trial.advance)(case, index, step, mesh)
    if trial.groups:
        reg = read(BASE / case / "transient-ir-report.json")["registers"]["high-activity"]
        gate = "_46429_"
        assert reg["registers"][gate] == 1678 and np.all(np.array(reg["edge_fractions"][gate]) == 1)
        disabled = 1024 - 1024 // trial.groups
        # Static, clocked FF charge per period, TT estimate. No credit for
        # reduced logic or data transitions. Shared clock roots remain.
        charge = read(BASE / case / "transient-ir-report.json")["registers"]["charge_fc"]
        assert round((charge["p0"] + charge["phigh"]) / 2, 3) == 72.976
        saving_mw = disabled * 72.976e-15 * 3.3 * 25e6 * 1e3
        labels = list(mesh["labels"])
        col = labels.index("registers:" + gate)
        if trial.mapped:
            assert step == 5 and not trial.advance
            q[:, col] = gated(case, trial.groups, q[:, col])
        else:
            q[:, col] *= 1 - saving_mw / reg["domain_mw"][gate]
        q[:, labels.index("clock:" + gate)] *= 1 - trial.tree * disabled / 1678
    return q


def packets(source, factor, *args, **kwargs):
    packets, mutual = source(*args, **kwargs)
    if factor == 1:
        return packets, mutual
    net = args[1]
    ix = [net.names[f"bond{i}"] for i in range(16)]
    k = np.ones(16)
    k[10:] = np.sqrt(factor)
    # Diagonal congruence preserves coupling and positive definiteness.
    net.c[np.ix_(ix, ix)] *= np.outer(k, k)
    assert np.linalg.eigvalsh(net.c[np.ix_(ix, ix)])[0] > 0
    return packets, mutual * k[:, None]


wave = lru_cache(maxsize=2)(pulses)


def run(name, endpoint, root, nominal=3.446, lossy=False):
    trial = TRIALS[name]
    base, *cross = endpoint.split("-")
    reading = base.startswith("r")
    low = base.endswith("lo")
    case = READ if reading else WRITE
    wire = "short-low" if reading and low else "short-high"
    io = 3.2835 if wire == "short-low" else 3.3165
    src = round(nominal * (0.995 if low else 1.005), 6)
    launch, index = ("return-ff-data", 0) if reading else ("aligned", 2)
    if cross:
        material, index, metal = cross
        index = int(index)
        wire = "short-low" if material == "Au" else "short-high"
        if reading:
            io = 3.2835 if low else 3.3165
        elif material == "Au":
            launch, io = "routed", 3.2835
        if metal == "base":
            trial = replace(trial, grid=trial.grid / 1.28)
    dest = root / name / endpoint
    dest.parent.mkdir(parents=True, exist_ok=True)
    mesh, activity, report = supply.inputs(case)
    poles = change_mesh(mesh, trial, lossy)
    parts = rail_fixture.PARTS
    board = (parts[0] * trial.board, parts[1] * trial.board, *parts[2:])
    with (
        ExitStack() as stack,
        patch.object(rail_fixture, "PARTS", board),
        separate(),
        patch.dict(rail_fixture.VOLTAGE, {wire: src}),
        patch.object(supply, "inputs", lambda _: (mesh, activity, report)),
        patch.object(supply, "loads", partial(demand, trial)),
    ):
        if poles:

            def simulate(*args, **kw):
                return dispersive.integrate(*args, **kw, branches=poles)

            stack.enter_context(patch.object(network.Network, "integrate", simulate))
        if reading:
            for bit in return_window.BITS:
                if not (return_window.pulse_folder(bit, wire, io) / "pulse.npz").exists():
                    return_window.pulse(bit, wire, io)
            source = partial(return_window.returns, io_dc=io)
        else:
            source = supply.impulses
        # Preserve the write-vs-read initial current convention in supply.solve.
        fn = partial(packets, source, trial.bond)
        with patch.object(supply, "impulses", supply.impulses if reading else fn):
            supply.solve(
                case,
                index,
                wire,
                launch,
                io_dc=io,
                packet_source=fn,
                logic_a=wave(case),
                result_dir=dest,
            )
    r = read(dest / "rail.json")
    assert r["residual"] < 1e-7 and r["max_iteration_error_V"][-1] < 1e-5
    with np.load(dest / "extrema.npz") as z:
        pairs = z["feed_pos_V"] - z["feed_neg_V"]
    result = {
        "trial": name,
        "endpoint": endpoint,
        "source_V": src,
        "feed_min_V": float(pairs.min()),
        "feed_max_V": float(pairs.max()),
    }
    for k in (
        "rise_min_V",
        "fall_min_V",
        "min_V",
        "max_V",
        "min_sram_V",
        "io_min_V",
        "io_max_V",
        "worst_ns",
    ):
        result[k] = r[k]
    return {k: round(v, 7) if isinstance(v, float) else v for k, v in result.items()}


# Each suite uses the same powered 200 ns windows. "base" uses the
# extracted grid without its 1.28 multiplier, retaining hot bond models.
MATCHED = [n for n in TRIALS if n != "groups-cts-4"]
AC = [
    "control",
    "fill4",
    "groups-fill",
    "groups",
    "rows-fill",
    "advance-4",
    "groups-cts-4",
    "advance",
    "rows",
    "groups-cts",
    "bond90",
    "bond75",
    "bond50",
    "bond110",
    "grid90",
    "grid80",
    "board50",
    "advance-groups",
    "advance-grid",
    "advance-bond",
    "groups-bond",
]
MAPPED = {
    "rows-mapped": Trial(groups=2, mapped=True),
    "groups-mapped": Trial(groups=8, mapped=True),
    "both-mapped": Trial(groups=8, mapped=True, fill=1),
    "base-mapped": Trial(groups=8, mapped=True, grid=1 / 1.28),
    "base-both-mapped": Trial(groups=8, mapped=True, fill=1, grid=1 / 1.28),
}
TRIALS.update(MAPPED)
FILL_CORNERS = {"slow-fill": "SS/125/3.0", "fast-fill": "FF/-40/3.6"}

CROSS = ["control", "fill4", "groups", "groups-fill"]
BIAS = ["control", "fill4", "groups-fill", "base", "base-fill", "base-both"]


def suite(scenario, ep):
    if scenario.startswith("mapped-"):
        for name in MAPPED:
            yield name, ep
        return
    if scenario.endswith("corners"):
        trials = CROSS if scenario == "corners" else ["both-mapped"]
        for metal, idx, wire, name in product(("base", "hot"), range(4), ("Cu", "Au"), trials):
            yield name, f"{ep}-{wire}-{idx}-{metal}"
    else:
        for name in {
            "static": MATCHED,
            "fitted": AC,
            **dict.fromkeys(["lower", "lower-static", *FILL_CORNERS], BIAS),
        }[scenario]:
            yield name, ep


SUITES = ["static", "fitted", "lower", "lower-static", *FILL_CORNERS]
SUITES += ["mapped-" + s for s in SUITES] + ["corners", "lower-corners", "lower-static-corners"]

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "scenario",
        choices=["prepare", *SUITES],
    )
    ap.add_argument("--out", type=Path)
    ap.add_argument("--endpoint", choices=["wlo", "whi", "rlo", "rhi"])
    args = ap.parse_args()
    with fixture():
        if args.scenario == "prepare":
            prepare()
        else:
            if args.endpoint is None or not args.out:
                ap.error("Specify --endpoint and --out")
            root = args.out / args.scenario
            root.mkdir(parents=True, exist_ok=True)
            mode = args.scenario.removeprefix("mapped-")
            loss = mode in ("fitted", "corners", "lower", "lower-corners")
            if mode in FILL_CORNERS:
                fitted = read(OUT / "fillers.json")[FILL_CORNERS[mode]]
                loss = {int(k): v for k, v in fitted.items()}
            nominal = 3.430 if mode.startswith("lower") else 3.446
            with (root / f"{args.endpoint}.csv").open("x") as f:
                for i, (name, ep) in enumerate(suite(args.scenario, args.endpoint)):
                    print(name, ep, flush=True)
                    row = run(name, ep, root, nominal, loss)
                    if not i:
                        w = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
                        w.writeheader()
                    w.writerow(row)
                    f.flush()
