# Trying a model on Shohin

You can bring a list of layer sizes, two PyTorch tensors or an exported
classifier. Each answers a different question. Keep your training code and
checkpoints wherever you work.

Run these commands from the repository root on a CPU. The [Nix shell](../docs/workspace.md)
supplies the simulator, Lean and uv. The first build downloads tools and Python
packages. All the examples below generate their own inputs.

```sh
nix develop .#accord
make runtime
shohin info
```

Look for `ref` and `rtl`. The first runs the C++ reference. The second runs
the chip's digital logic in Verilator. Neither accesses a physical board.

## Before training

For a linear layer with input `[rows, inputs]` and weight `[outputs, inputs]`,
pass the three dimensions as `m`, `k` and `n`. Use rows **after** any subsampling.
This compares a layer with 63 outputs to one with 64.

```sh
python3 - <<'PY'
from shohin import Matmul, measure

jobs = [Matmul(m=28, k=176, n=n, format="q2") for n in (63, 64)]
for r in measure(jobs):
    print(r.n, r.cycles, r.sent, r.received)
PY
```

For this layer, 64 outputs take **35,467 cycles** versus **38,994** for 63.
A full 16-column panel lets two rows share a weight read. The extra column
saves 9% of the cycles at the cost of 116 extra bytes. Include the reverse
projection too if the next layer consumes that extra column.

- [Compare 20 speech encoders](speech/README.md) or supply your own shapes.
- [Compare five weight formats](../examples/quantization.py) with `python3 examples/quantization.py`.
- [Try a decoder block](../examples/transformer.py) with `python3 examples/transformer.py`.

The simulated cycles cover matrix operations and transfers on an always-ready
link. They exclude host layers and physical FPGA delays. Use your own validation
set for model quality. [Measurement details](../docs/performance.md)

## With a PyTorch layer

```sh
uv run --locked --with torch==2.10.0 examples/torch_projection.py
```

The [example](../examples/torch_projection.py) quantizes five rows and 19 output
channels. It compares all 95 integer sums and the rescaled output against PyTorch.
The final relative error measures the effect of quantizing a random layer.
A correct accelerator can still produce a poor approximation to the original layer.

To try your own layer, call `check_projection(x, layer.weight)` with a 2D
activation and a linear weight tensor. Exclude bias. To try another quantizer,
supply your own INT8 activations and ternary codes to
[`shohin.project`](../docs/performance.md#check-real-values). The scales stay
on the host. The simulator accepts NumPy arrays, so PyTorch is optional.

To work from your existing Python environment, build the workers once.
Then set these paths in your training shell with PyTorch and NumPy installed.

```sh
repo=/path/to/penzai-silicon
export SHOHIN_BIN="$repo/build/runtime"
export PYTHONPATH="$repo/runtime/python:$repo${PYTHONPATH:+:$PYTHONPATH}"
```

```python
from examples.torch_projection import check_projection

check_projection(activation.reshape(-1, layer.in_features), layer.weight)
```

Only the selected tensors leave your training loop. The worker runs locally.

## With a classifier

This [tone example](../docs/inference.md) builds a small model, two labeled
tones and a silence clip. `eval` runs the full ONNX graph on the CPU. The next command
sends the two matrix products through the RTL simulator. Expect two correct
labels, zero false triggers and a decision of `high`.

```sh
demo=$(mktemp -d build/demo.XXXXXX)
uv run --locked --extra export examples/tone.py "$demo/model"
shohin eval "$demo/model" --dataset "$demo/model/clips.csv"
shohin run "$demo/model" "$demo/model/high.wav" --backend rtl --capture "$demo/run"
accord check "$demo/run" --rtl
```

Look for **Lean schedule** and **RTL replay**. A recording contains the
values exchanged with Shohin. Checking how long a host buffer stays live
also needs a proposed execution plan. Run `make accord-quick` for that
[separate test](../verification/accord/README.md#check-a-feed-forward-block).

For your own [exported packages](../docs/cli.md#model-packages), pass local
directories and a labeled CSV directly.

```sh
shohin eval ~/models/baseline ~/models/candidate --dataset ~/data/clips.csv
```

For a raw checkpoint, start with the tensor example. You only need to export
a model if you want to run the whole classifier through Shohin's runtime.
[Our speech results](speech/conformer/README.md) use a separate set of private exports.
