"""Estimate incremental idle bias using the routed grid, supply network and full I/O ring at DC."""

import numpy as np
from core import BASE, MODELS, digest, read
from network import Network
from nonlinear import TRACE, WRITE, W, calibration, model, static_high


def solve(case, ideal=False):
    from source_ac import Feed, cases

    _, mesh, meta = model(case)
    idx = static_high(case, meta)
    net = (Network if ideal else Feed)(mesh, 1.25e-12)
    profile = "center" if ideal else "high"
    net.package(profile, forced=False)
    if not ideal:
        net.source(*cases["stress"])

    metal = "cu" if ideal else "au2"
    # Use the same wire resistance as the nonlinear deck, not the package defaults.
    b = read(W / "bonds" / f"{metal}.json")
    assert b["pins"][:16] == read(MODELS / "bonds.json")["pins"][:16]
    ids = [net.names[f"bond{j}"] for j in range(16)]
    net.g[np.ix_(ids, ids)] = np.diag(b[profile]["R85_ohm"][:16])
    n = len(net.names)
    g = net.g[:n, :n]
    u = np.zeros(n)
    for i in idx:
        # 10 kOhm to remote board ground, 1 percent low. Even the lowest
        # supply is charged at the full 3.63 V I/O maximum for this bound.
        u[net.names[f"vp{i}"]] = -3.63 / 9900
    x = np.linalg.solve(g, u)
    kcl = float(np.abs(g @ x - u).max())
    assert kcl < 1e-10 and abs(x[ids[:5]].sum() + u.sum()) < 1e-10

    def delta(side, values):
        coeff = np.r_[values[0], mesh["g" + side][1:3] @ values]
        return mesh["h" + side][:, :3] @ coeff

    dv = delta("v", x[: net.n]) - delta("g", x[net.n : 2 * net.n])
    assert np.isfinite(dv).all()
    return {
        "case": case,
        "source": "ideal" if ideal else "stress",
        "pins": idx,
        "extra_mA": -1e3 * u.sum(),
        "probes": len(dv),
        "min_change_mV": 1e3 * float(dv.min()),
        "max_change_mV": 1e3 * float(dv.max()),
        "residual": kcl,
        "netlist_sha256": meta["netlist_sha256"],
        "vcd_sha256": digest(BASE / case / "busy.vcd"),
    }


if __name__ == "__main__":
    import csv
    import sys

    calibration()
    rows = [solve(case, ideal) for case in (TRACE, WRITE) for ideal in (False, True)]
    w = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
