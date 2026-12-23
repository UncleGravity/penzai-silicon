# SPDX-License-Identifier: Apache-2.0
"""A pre-normalized Conformer FFN with two raw ternary Penzai calls."""
import numpy as np

from ..core.graph import Node, Step, certificate, place
from ..core.quantization import row_codes, row_scale


def contract(m, width, hidden):
    """Logical values in dependency order. Scales are FP16 rounded, then widened."""
    spec = {}

    def node(name, shape, op=None, *args, dtype="float32"):
        spec[name] = Node(op or "input/" + name, args, shape, dtype)

    node("x", (m, width))
    node("gamma", (width,))
    node("beta", (width,))
    node("norm", (m, width), "layernorm-1e-5", "x", "gamma", "beta")
    for i, src, k, n in (("1", "norm", width, hidden), ("2", "hidden", hidden, width)):
        node("w"+i, (n, k), dtype="int8")
        node("sw"+i, (n,))
        node("b"+i, (n,))
        node("sx"+i, (m, 1), "row-scale-f16", src)
        node("codes"+i, (m, k), "ties-even", src, "sx"+i, dtype="int8")
        node("raw"+i, (m, n), "dot", "codes"+i, "w"+i, dtype="int32")
        node("rows"+i, (m, n), "row-mul", "raw"+i, "sx"+i)
        node("scaled"+i, (m, n), "column-mul", "rows"+i, "sw"+i)
        node("affine"+i, (m, n), "bias", "scaled"+i, "b"+i)
        if i == "1":
            node("hidden", (m, n), "silu", "affine1")
    node("half", (m, width), "half", "affine2")
    node("out", (m, width), "add", "x", "half")
    return spec


def replay(inputs, norm, silu, project):
    """Record the operands used by the host replay independently of the contract."""
    m, width = inputs["x"].shape
    spec = contract(m, width, inputs["w1"].shape[0])
    steps, values = [], {}

    operations = {
        "layernorm-1e-5": norm, "silu": silu, "row-scale-f16": row_scale, "ties-even": row_codes,
        "row-mul": lambda sums, scale: sums.astype(np.float32) * scale,
        "column-mul": np.multiply, "bias": np.add, "half": lambda x: x * np.float32(0.5), "add": np.add,
    }

    def record(name, op=None, *args):
        operands = [values[arg] for arg in args]
        if op == "dot":
            codes, weights = operands
            value, call = project(len(calls), codes, weights)
            n, k = weights.shape
            header = f"PROJECT {m} {n} {k + (-k % 64)} 1 64\n"
            if not call.trace.startswith(header) or call.trace.count("PROJECT ") != 1:
                raise ValueError(f"{name}: wrong projection geometry or format")
            calls.append(call)
        else:
            value = inputs[name] if op is None else operations[op](*operands)
        node = spec[name]
        if value.shape != node.shape or value.dtype != node.dtype or not np.isfinite(value).all():
            raise ValueError(f"{name}: expected finite {node.dtype} {node.shape}")
        values[name] = value
        steps.append(Step(name, op or "input/" + name, args))
        if op == "dot":
            steps.append(Step(name, "wait"))

    calls = []
    for name in ("x", "gamma", "beta"):
        record(name)
    record("norm", "layernorm-1e-5", "x", "gamma", "beta")
    for i, src in (("1", "norm"), ("2", "hidden")):
        record("sx"+i, "row-scale-f16", src)
        record("codes"+i, "ties-even", src, "sx"+i)
        record("w"+i)
        record("raw"+i, "dot", "codes"+i, "w"+i)
        record("rows"+i, "row-mul", "raw"+i, "sx"+i)
        record("sw"+i)
        record("b"+i)
        record("scaled"+i, "column-mul", "rows"+i, "sw"+i)
        record("affine"+i, "bias", "scaled"+i, "b"+i)
        if i == "1":
            record("hidden", "silu", "affine1")
    record("half", "half", "affine2")
    record("out", "add", "x", "half")
    return spec, steps, values


def plans(spec, steps, values):
    """Compare separate slots with first-fit reuse and an early bias load."""
    for reuse in (False, True):
        order = list(steps)
        if reuse:
            for i in ("1", "2"):
                bias = Step("b"+i, "input/b"+i)
                order.remove(bias)
                order.insert(order.index(Step("raw"+i, "wait")), bias)
        plan, capacity = place(spec, order, reuse=reuse)
        trace = certificate(spec, "out", plan, capacity, device_ops={"dot"})
        # Exercise the proposed offsets with captured bytes, including the
        # residual kept across both calls. Publish device results only on wait.
        arena = bytearray(capacity)
        views = {}
        for step in plan:
            for arg in step.args:
                if views[arg].tobytes() != values[arg].tobytes():
                    raise ValueError(f"{step.name}: storage changed {arg}")
            value = values[step.name]
            if step.op != "wait":
                views[step.name] = np.ndarray(value.shape, value.dtype, arena, step.offset)
            if step.op != "dot":
                views[step.name][...] = value
        if views["out"].tobytes() != values["out"].tobytes():
            raise ValueError("Storage changed final result")
        yield plan, capacity, trace
