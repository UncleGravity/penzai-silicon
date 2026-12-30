# SPDX-License-Identifier: Apache-2.0
"""Check a bias-free PyTorch linear layer against the Shohin reference and RTL.

After make runtime, run uv run --locked --with torch==2.10.0 examples/torch_projection.py
"""
import torch

from shohin import project


def check_projection(x, weight):
    """Pass activations [rows, inputs] and a linear layer's weight [outputs, inputs]."""
    x = x.detach().cpu().float()
    weight = weight.detach().cpu().float()

    # Round each row scale to FP16. The smallest positive FP16 keeps zero rows safe.
    sx = (x.abs().amax(dim=1, keepdim=True) / 127).half().float().clamp_min(2**-24)
    # Ternarize each output channel using its mean absolute weight.
    sw = weight.abs().mean(dim=1, keepdim=True).clamp_min(2**-24)
    qx = (x / sx).round().clamp(-127, 127).to(torch.int8)
    qw = (weight / sw).round().clamp(-1, 1).to(torch.int8)

    # PyTorch dequantizes before multiplication. Shohin returns integer sums
    # and the host restores the scales afterwards.
    sums = qx.int() @ qw.int().T
    expected = (qx.double() * sx) @ (qw.double() * sw).T
    for backend in ("ref", "rtl"):
        result = project(qx.numpy(), qw.numpy(), backend=backend)
        actual = torch.tensor(result.output)
        torch.testing.assert_close(actual, sums, rtol=0, atol=0)
        restored = actual.float() * sx * sw.T
        torch.testing.assert_close(restored, expected.float())
        print(f"{backend} matches PyTorch on all {actual.numel()} integer sums and rescaled outputs")

    m = result.measurement
    print(f"RTL endpoint   {m.cycles} cycles   {m.sent} bytes sent   {m.received} bytes received")
    original = x @ weight.T
    error = (restored - original).norm() / original.norm().clamp_min(1e-12)
    print(f"Relative L2 error from quantization   {error:.2%}")


if __name__ == "__main__":
    torch.manual_seed(803)
    # Odd row count, partial output tile and a width that needs padding.
    check_projection(torch.randn(5, 176), torch.randn(19, 176))
