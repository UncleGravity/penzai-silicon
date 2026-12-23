# SPDX-License-Identifier: Apache-2.0
"""Public FFN replay and faults that can escape a final-output comparison."""
from dataclasses import replace

import numpy as np

from .. import OUT
from ..core.graph import certificate
from ..core.graph import check as check_graph
from ..penzai.capture import HOST, raw_projection
from ..penzai.conformer import plans, replay
from ..shohin.schedule import schedule


def reject_changes(folder, spec, plan, capacity):
    """Mutate the separate-slot execution, keeping the reference fixed."""
    by_name = {s.name: s for s in plan if s.op != "wait"}

    def change(name, **fields):
        return [replace(s, **fields) if s is by_name[name] else s for s in plan]

    def trace(candidate):
        return certificate(spec, "out", candidate, capacity, device_ops={"dot"})

    early = [s for s in plan if not (s.op == "wait" and s.name == "raw1")]
    clobber = change("half", offset=by_name["x"].offset + 4)
    busy = list(plan)
    busy.remove(by_name["b1"])
    busy.insert(busy.index(by_name["raw1"]) + 1, replace(by_name["b1"], offset=by_name["codes1"].offset))
    for bad, reason in ((early, "read before completion"), (clobber, "overwritten x"),
                        (busy, "overwrite during raw1"), (change("half", offset=capacity), "outside workspace")):
        try:
            trace(bad)
        except ValueError as exc:
            if reason not in str(exc):
                raise
        else:
            raise AssertionError(f"Accepted {reason}")

    # All reads here are initialized, in bounds and shape-compatible.
    for label, bad in (
        ("stale-scale", change("rows2", args=("raw2", "sx1"))),
        ("skip-bias", change("hidden", args=("scaled1",))),
        ("wrong-residual", change("out", args=("norm", "half"))),
        ("group-scale", change("sx1", op="k32-scale-f16")),
    ):
        check_graph(folder, {label: trace(bad)}, error="operation/operand mismatch")


def check():
    rng = np.random.default_rng(803)
    x = rng.standard_normal((3, 176), dtype=np.float32)
    x[0] = 0
    inputs = {"x": x, "gamma": np.ones(176, np.float32), "beta": np.zeros(176, np.float32)}
    for i, n, k in ((1, 704, 176), (2, 176, 704)):
        inputs[f"w{i}"] = rng.integers(-1, 2, (n, k), np.int8)
        inputs[f"sw{i}"] = np.full(n, 1/32, np.float32)
        # Skipping the first bias is numerically invisible.
        inputs[f"b{i}"] = np.full(n, 0 if i == 1 else 0.125, np.float32)

    def norm(a, g, b):
        return (a - a.mean(1, keepdims=True)) / np.sqrt(a.var(1, keepdims=True) + np.float32(1e-5)) * g + b

    calls = []

    def project(j, codes, weights):
        raw, call = raw_projection(HOST / "capture", codes[None], weights)
        calls.append(call.trace)
        return raw[0], call

    spec, steps, values = replay(inputs, norm, lambda a: a / (1 + np.exp(-a)), project)
    print(schedule("conformer", "".join(calls)), flush=True)
    np.testing.assert_array_equal(values["out"][0], np.full(176, 0.0625, np.float32))
    expected = values["raw2"].astype(np.float32) * values["sx2"] / 32 + np.float32(0.125)
    np.testing.assert_array_equal(values["out"], x + expected / 2, strict=True)
    separate, reuse = plans(spec, steps, values)
    if reuse[1] >= separate[1]:
        raise AssertionError("Expected storage reuse")
    folder = OUT / "graph"
    check_graph(folder, {"separate": separate[2], "reuse": reuse[2]})
    reject_changes(folder, spec, *separate[:2])
    print("Both FFN plans passed, eight incorrect plans rejected", flush=True)
