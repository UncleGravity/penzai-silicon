# SPDX-License-Identifier: Apache-2.0
"""Block 3 inputs shared by the Bonsai benchmarks."""
import os
from pathlib import Path

PROJECTIONS = ("attn_q", "attn_k", "attn_v", "attn_output", "ffn_gate", "ffn_up", "ffn_down")


def inputs(files):
    """Check all requested captures before building either simulator."""
    root = Path(__file__).resolve().parents[3] / "artifacts"
    models = Path(os.environ.get("SHOHIN_MODELS", root / "models"))
    model = models / "Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf"
    reference = Path(os.environ.get("SHOHIN_BONSAI_REFERENCE", root / "ml/runs/bonsai-block-20261118/reference"))
    for path in (model, *(reference / name for name in files)):
        if not path.is_file():
            raise SystemExit(f"Missing Bonsai input {path}. See verification/benchmarks/bonsai/README.md")
    return model, reference
