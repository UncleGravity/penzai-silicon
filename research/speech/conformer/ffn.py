# SPDX-License-Identifier: Apache-2.0
"""Observe the 22 residual feed-forward blocks of a frozen native speech export."""
from pathlib import Path

import numpy as np

from verification.accord.host.inputs import cpu_session


def require(ok, port):
    if not ok:
        raise ValueError(f"Unsupported Conformer graph at {port}")


class Probe:
    def __init__(self, path: Path, *, split: bool):
        try:
            import onnx
        except ImportError:
            raise SystemExit("Graph replay requires the optional onnx package") from None
        model = onnx.load(path)
        graph = model.graph
        require([(op.domain, op.version) for op in model.opset_import] == [("", 18)], "opset")
        sources = {out: node for node in graph.node for out in node.output}
        params = {v.name: onnx.numpy_helper.to_array(v) for v in graph.initializer}
        self.outputs = [v.name for v in graph.output]
        raw_ports = [f"raw{i}" for i in range(44)] if split else []
        require([v.name for v in graph.input] == ["mel", "lengths", *raw_ports], "input ports")
        outputs = set(self.outputs)
        self.blocks, self.constants = [], {}

        def inputs(port, op, **attrs):
            node = sources.get(port)
            require(node is not None and not node.domain and node.op_type == op, port)
            require({a.name: onnx.helper.get_attribute_value(a) for a in node.attribute} == attrs, port)
            return tuple(node.input)

        def constant(port, expected):
            node = sources.get(port)
            require(node is not None and not node.domain and node.op_type == "Constant", port)
            require(np.array_equal(onnx.numpy_helper.to_array(node.attribute[0].t), expected), port)

        def clip(port, limit):
            value, lo, hi = inputs(port, "Clip")
            constant(lo, -limit)
            constant(hi, limit)
            return value

        # Full exports express both rounders as round(x) + (x - x).
        def rounded(port):
            rnd, zero = inputs(port, "Add")
            value, = inputs(rnd, "Round")
            require(inputs(zero, "Sub") == (value, value), zero)
            return value

        for pair in range(22):
            layer, which = divmod(pair, 2)
            prefix = f"model.encoder.layers.{layer}."
            ffn = f"feed_forward{which + 1}"
            out = f"/layers.{layer}/{'Add_3' if which else 'Add'}_output_0"
            x, half = inputs(out, "Add")
            previous = f"/layers.{layer-1}/norm_out/LayerNormalization_output_0" if layer else "/Mul_output_0"
            require(x == (f"/layers.{layer}/Add_2_output_0" if which else previous), x)
            affine, factor = inputs(half, "Mul")
            constant(factor, 0.5)
            taps = {"x": x, "half": half, "out": out}
            for i in (2, 1):
                j = pair * 2 + i - 1
                key = f"{prefix}{ffn}.linear{i}"
                scaled, bias = inputs(affine, "Add")
                rows, sw = inputs(scaled, "Mul")
                raw, sx = inputs(rows, "Mul")
                require((sw, bias) == (key + ".scale", key + ".bias"), affine)
                if split:
                    require(inputs(raw, "Cast", to=onnx.TensorProto.FLOAT) == (f"raw{j}",), raw)
                    codes = f"a8_{j}"
                    clipped, = inputs(codes, "Cast", to=onnx.TensorProto.INT8)
                    ratio, = inputs(clip(clipped, 127), "Round")
                else:
                    codes, trans = inputs(raw, "MatMul")
                    w, = inputs(trans, "Transpose", perm=[1, 0])
                    taps[f"w{i}"] = w
                    flat, divisor = inputs(clip(rounded(w), 1), "Div")
                    require(inputs(flat, "Flatten", axis=1) == (key + ".weight",), flat)
                    require(np.array_equal(params[divisor], params[sw][:, None]), divisor)
                    ratio = clip(rounded(codes), 127)
                value, denominator = inputs(ratio, "Div")
                fp32, minimum, upper = inputs(sx, "Clip")
                require(denominator == sx and upper == "", ratio)
                constant(minimum, 2**-24)
                fp16, = inputs(fp32, "Cast", to=onnx.TensorProto.FLOAT)
                peak_scale, = inputs(fp16, "Cast", to=onnx.TensorProto.FLOAT16)
                peak, divisor = inputs(peak_scale, "Div")
                constant(divisor, 127)
                absolute, axis = inputs(peak, "ReduceMax", keepdims=1)
                constant(axis, [-1])
                require(inputs(absolute, "Abs") == (value,), peak)
                taps.update({f"sx{i}": sx, f"codes{i}": codes, f"raw{i}": raw, f"rows{i}": rows,
                             f"scaled{i}": scaled, f"affine{i}": affine, f"sw{i}": sw, f"b{i}": bias})
                if i == 2:
                    taps["hidden"] = value
                    affine, sigmoid = inputs(value, "Mul")
                    require(inputs(sigmoid, "Sigmoid") == (affine,), value)
            norm = prefix + "norm_" + ffn
            taps.update(norm=value, gamma=norm + ".weight", beta=norm + ".bias")
            require(inputs(value, "LayerNormalization", axis=-1, epsilon=float(np.float32(1e-5))) ==
                    (x, taps["gamma"], taps["beta"]), value)
            for key, port in taps.items():
                if key in ("gamma", "beta", "sw1", "sw2", "b1", "b2"):
                    self.constants[port] = params[port]
                elif port not in outputs:
                    graph.output.append(onnx.helper.make_tensor_value_info(port, onnx.TensorProto.FLOAT, None))
                    outputs.add(port)
            self.blocks.append(taps)
        self.session = cpu_session(model.SerializeToString())

    def run(self, feeds, original):
        result = self.session.run(None, feeds)
        for name, before, after in zip(self.outputs, original, result[:len(self.outputs)], strict=True):
            np.testing.assert_array_equal(before, after, strict=True, err_msg=f"Probe changed {name}")
        ports = dict(zip((v.name for v in self.session.get_outputs()), result, strict=True))
        ports.update(self.constants)

        def tensor(key, port):
            value = ports[port]
            if port in self.constants or key in ("w1", "w2"):
                return value
            require(value.ndim == 3 and value.shape[0] == 1, port)
            return value[0]

        return [{key: tensor(key, v) for key, v in block.items()} for block in self.blocks]


def verify_block(block, ref, host, weights, calls):
    from verification.accord.host.conformer import plans, replay

    def equal(name, a, b):
        np.testing.assert_array_equal(a, b, strict=True, err_msg=f"FFN {block} {name}")

    start = 2 * block
    inputs = {k: host[k] for k in ("x", "gamma", "beta")}
    for i in (1, 2):
        call = calls[start + i - 1]
        name = call.name
        require(name == f"encoder.layers.{block//2}.feed_forward{block%2+1}.linear{i}", name)
        inputs[f"w{i}"] = call.w
        inputs[f"sw{i}"] = weights[name + ".scale_fp16"].astype(np.float32)
        inputs[f"b{i}"] = weights[name + ".bias_fp32"]

    def project(j, codes, w):
        idx = start + j
        equal(f"a8_{idx}", codes, calls[idx].x[0])
        equal(f"weight {idx}", w.astype(np.float32), ref[f"w{j+1}"])
        return calls[idx].y[0], calls[idx].replay

    # ORT executes these two floating point primitives. Compare their
    # inputs and outputs with the full export rather than approximating them.
    def silu(arg):
        equal("SiLU input", arg, host["affine1"])
        return host["hidden"]

    spec, steps, values = replay(inputs, lambda x, g, b: host["norm"], silu, project)
    require(values.keys() == ref.keys() == spec.keys(), f"FFN {block} taps")
    for name, value in values.items():
        equal(name, value.astype(np.float32, copy=False), ref[name])
        if name in host:
            equal(name, value.astype(np.float32) if name.startswith("raw") else value, host[name])
    return spec, plans(spec, steps, values)


def verify(folder, full, split, weights, calls):
    """Match each projection boundary to the actual call, including its position."""
    from verification.accord.core.graph import check
    from verification.accord.tests.conformer import reject_changes

    traces = {}
    sizes = []
    for block, (ref, host) in enumerate(zip(full, split, strict=True)):
        spec, (separate, reuse) = verify_block(block, ref, host, weights, calls)
        if block == 0:
            reject_changes(folder / "faults", spec, *separate[:2])
        sizes.append((separate[1], reuse[1]))
        traces[f"ffn-{block:02d}-separate"] = separate[2]
        traces[f"ffn-{block:02d}-reuse"] = reuse[2]

    check(folder, traces)
    separate_bytes, reuse_bytes = map(max, zip(*sizes))
    print(f"{len(full)} FFNs matched at every checkpoint, {len(traces)} plans accepted, 8 faults rejected. "
          f"Peak proposed FFN workspace {separate_bytes:,} → {reuse_bytes:,} bytes", flush=True)
