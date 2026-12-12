"""Compare a switching run to its quiet clock baseline."""

import argparse
import json
from pathlib import Path

import numpy as np
from bundle import sha


def load(path):
    out = json.loads((path / "summary.json").read_text())
    for file, digest in out["sha256"].items():
        if sha(path / file) != digest:
            raise ValueError(f"Changed evidence {path / file}")
    return out


def compare(reference, case):
    opts = case["options"]
    if any(reference["options"][k] != opts[k] for k in ("volts", "u8", "clock_ohm")):
        raise ValueError("Different sources or clock paths")
    if reference["options"]["pattern"] != "quiet":
        raise ValueError("First input must be a quiet run")
    if opts["pattern"] in ("warm", "reset-ref"):
        raise ValueError("No clock edges in a stopped-clock reset run")
    diff = None
    same_route = reference["def_sha256"] == case["def_sha256"]
    same_bond = reference["options"].get("bond", "center") == opts.get("bond", "center")
    same_bin = reference["options"]["window"] == opts["window"]
    same_d31 = reference["options"].get("d31_high", False) == opts.get(
        "d31_high", False
    )
    if (
        same_route
        and same_bond
        and same_bin
        and same_d31
        and reference["inputs"]["1"]["logic"]
        and case["inputs"]["1"]["logic"]
    ):
        diff = (
            1000
            * (
                np.array(case["inputs"]["1"]["core_mid_ns"])
                - reference["inputs"]["1"]["core_mid_ns"]
            )
        ).tolist()
    p = case["inputs"]["44"]
    return {
        "same_route": same_route,
        "same_step": reference["options"]["step"] == opts["step"],
        "same_solver": reference.get("solver") == case.get("solver")
        if "solver" in reference and "solver" in case
        else None,
        "same_bond": same_bond,
        "same_IBIS_bin": same_bin,
        "logic": case["logic"],
        "clock_edge_shift_ps": diff,
        "D31_low_V": p["pad_minus_DVSS_V"][0],
        "D31_exposure_ns": p["below_minus_300mV_ns"],
        "D31_above_DVDD_V": p["max_above_DVDD_V"],
        "D31_above_exposure_ns": p["above_plus_300mV_ns"],
        "same_D31": same_d31,
        "ring_V": case["ring_V"],
        "TI_pin_V": case["TI_pin_V"],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("quiet", type=Path)
    p.add_argument("cases", type=Path, nargs="+")
    a = p.parse_args()
    ref = load(a.quiet)
    print(
        json.dumps({path.name: compare(ref, load(path)) for path in a.cases}, indent=2)
    )
