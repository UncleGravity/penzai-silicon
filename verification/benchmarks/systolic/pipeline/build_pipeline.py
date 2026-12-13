# SPDX-License-Identifier: Apache-2.0
"""Build a staged Penzai endpoint with cycle and per-bank grant checks."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "paired/replay"))
from build import build


def probes(pipeline, dual):
    # The ordinary replay observes one grant per clock. Count both accepted
    # banks individually, including the correct write bit and ownership.
    stage = "root->fp32_matmul_endpoint__DOT__engine__DOT__"
    mac = stage + ("array__DOT__mac_fire" if pipeline else "mac_fire")
    scale = stage + "scale__DOT__busy" if pipeline else "(state == 7)"
    fire = (
        stage + "scale__DOT__fire"
        if pipeline
        else f"({stage}sc_in_valid && (!({stage}scaler__DOT__valid & 64u) || {stage}sc_ready))"
    )
    return f"""
        const bool scale = {scale};
        if ({mac}) ++samples[52];
        if (scale) ++samples[53];
        if ({fire}) {{
            ++samples[54];
            if ({mac}) ++samples[63];
        }}
        if (scale && state != 7) ++samples[55];
        if (scale && state == 6) ++samples[56];
        if (scale && {mac}) ++samples[57];
        if (grant) ++samples[58];
        const unsigned mask = root->fp32_matmul_endpoint__DOT__banks__DOT__mem_write;
        if (std::popcount(grant) > 1) {{
            const unsigned w = 1u << root->fp32_matmul_endpoint__DOT__active_wbank;
            if (!root->fp32_matmul_endpoint__DOT__compute_busy || (mask & w)) std::abort();
            if (!{str(dual).lower()} || grant != (w | 4u) || (mask & 4u)) std::abort();
            const auto off = (root->fp32_matmul_endpoint__DOT__banks__DOT__mem_addr >> 20u) & 1023u;
            ++samples[off < 512 ? 59 : 60];
        }}
"""


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--silicon", type=Path, default=Path.cwd())
    for key in ("penzai", "qad", "out", "variant"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--cpu", action="store_true")
    p.add_argument(
        "--pipeline", action="store_true", help="Probe a separate scaling engine"
    )
    p.add_argument(
        "--dual", action="store_true", help="Permit weight plus Bank 2 reads"
    )
    args = p.parse_args()
    args.overlap = 1
    args.engine = args.variant / "fp32_matmul_engine.sv"
    build(
        args,
        variant=args.variant,
        probes=probes(args.pipeline, args.dual),
    )
