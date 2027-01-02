# From a WAV to a decision

The [tone classifier](../examples/tone.py) asks Shohin for two matrix products.
The host extracts features, applies the model’s scales and makes the decision.
[Build the example](cli.md#run-a-classifier), then follow `high.wav` through the
RTL simulator.

![The host sends 75 and 127 to the bands projection, rescales the alternating negative and positive results, and sends zeros and 127s to readout. The host selects high with 92.8% confidence.](diagrams/inference.svg)

The first two outputs of `bands` are **75 − 127 = −52** and **127 − 75 = 52**.
That pair repeats eight times. ReLU turns the negative values into zeros.
The second projection is an identity matrix, which makes it easy to check
the handoff. The host accepts the higher score only if it exceeds 60%.

The arrows show **graph values**. Gold carries INT8 activations and teal
carries INT32 sums. On the [wire](spec/physical-link.md), the
[driver](../runtime/python/shohin/device.py) pads the input width to a
multiple of 64. The [worker](../runtime/workers/project.cpp) packs the
ternary weights, requests unit scales and converts exact FP32 results to
integers. Both projections therefore use one 64-input tile each. The RTL
run counts 520 bytes sent and 133 received per tile, including protocol overhead.

## When a buffer can be reused

The [classifier runner](../runtime/python/shohin/model.py) keeps both
16-element result tensors for the final graph evaluation, 128 bytes in all.
To see how memory can be reused, run the [feed-forward benchmark](../runtime/workers/audio_ffn.cpp).
It generates a layer that expands 176 features to 704, applies SiLU on the
host and projects back to 176.

```sh
shohin bench ffn --frames 4 --backend rtl --json
```

Each strip below represents one frame. The columns show the same host
buffers at three points in the run. Hatching marks unused capacity.

![Shohin expands four frames from 176 to 704 features. The host applies bias and SiLU, then quantizes all 704 features before Shohin’s contraction can overwrite the hidden values.](diagrams/inference-buffers.svg)

The host quantizes **all four frames** before the second projection
overwrites the first result. Check that `reused_buffers` is true.
The two buffers use 2,816 bytes for INT8 codes and 11,264 bytes for FP32
results. Another 176 bytes of FP16 scales bring `workspace_bytes` to 14,256.
This excludes weights, other allocations and Shohin’s [on-chip memory](architecture.md).

[See how Accord catches an early overwrite](../verification/accord/README.md#check-a-feed-forward-block).
