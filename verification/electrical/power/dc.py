"""Reconstruct the prior artificial 100 mA busy-logic load, without SRAM."""

import argparse

import numpy as np
from core import BASE, OUT, power_activity, read, write


def prepare(case):
    src = BASE / case
    dest = OUT / case / "dc100"
    dest.mkdir(parents=True, exist_ok=True)
    r = read(src / "transient-ir-report.json")
    labels = list(np.load(OUT / case / "mesh.npz")["labels"])
    edge = r["logic_edges"]
    tree = power_activity.measure_clocks(src / "busy.vcd")
    weight = np.zeros(len(labels))
    weight[labels.index("logic")] = edge["busy_mw"]
    for domain, kind, _, mw in edge["clocks"]["busy_bins_mw"]:
        weight[labels.index("clock:" + domain)] += (
            mw * sum(tree["enable"][domain][kind]) / 5
        )
    for domain, mw in r["registers"]["busy"]["domain_mw"].items():
        weight[labels.index("registers:" + domain)] = mw
    current = weight * 0.1 / weight.sum()
    pos = np.asarray(r["dc_100mA_vdd_pad_mA"]) * 0.001
    neg = np.asarray(r["dc_100mA_vss_pad_mA"]) * 0.001
    assert max(abs(x.sum() - 0.1) for x in (current, pos, neg)) < 1e-8
    np.savez(
        dest / "injections.npz",
        internal_A=-current[None, 3:],
        positive_A=pos[None, :],
        negative_A=-neg[None, :],
    )
    write(
        dest / "summary.json",
        {
            "scope": __doc__,
            "positive_mA": (pos * 1e3).tolist(),
            "negative_mA": (neg * 1e3).tolist(),
        },
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cases", nargs="+")
    for case in ap.parse_args().cases:
        prepare(case)
