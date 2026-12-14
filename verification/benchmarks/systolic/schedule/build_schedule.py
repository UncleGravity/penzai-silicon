# SPDX-License-Identifier: Apache-2.0
"""Instrument accepted host writes before the clock edge in the V3 endpoint."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "paired/replay"))
from build import build

PROBES = """
        const bool scale = root->fp32_matmul_endpoint__DOT__engine__DOT__scale__DOT__busy;
        const unsigned mask = root->fp32_matmul_endpoint__DOT__banks__DOT__mem_write;
        const bool busy = root->fp32_matmul_endpoint__DOT__compute_busy;
        const bool pending = root->fp32_matmul_endpoint__DOT__engine__DOT__pending;
        const unsigned inactive = root->fp32_matmul_endpoint__DOT__active_wbank ? 1u : 2u;
        const bool host = busy && (grant & inactive & mask);
        const bool meta = scale && (state == 4 || state == 5);
        if (std::popcount(grant) > 1 || (host && (POLICY))) std::abort();
        static bool previous = false;
        static unsigned long long wait = 0;
        if (host) {
            ++samples[52];
            if (scale) ++samples[53];
            if (pending) ++samples[54];
            if (meta) ++samples[55];
            if (scale && state == 6) ++samples[56];
            if (previous) ++samples[57];
            if (scale || pending) ++samples[58];
        }
        if (EARLY && busy && (scale || pending)) {
            // The scratchpad registers a grant one clock before the actual write.
            const bool w0 = root->fp32_matmul_endpoint__DOT__scratchpad__DOT__banks__BRA__0__KET____DOT__macro_enable &&
                            root->fp32_matmul_endpoint__DOT__scratchpad__DOT__banks__BRA__0__KET____DOT__macro_write;
            const bool w1 = root->fp32_matmul_endpoint__DOT__scratchpad__DOT__banks__BRA__1__KET____DOT__macro_enable &&
                            root->fp32_matmul_endpoint__DOT__scratchpad__DOT__banks__BRA__1__KET____DOT__macro_write;
            if (previous || w0 || w1) std::abort();
        }
        previous = host;
        if (dut_->h2c_valid && !dut_->h2c_ready) {
            ++samples[59];
            if (++wait > samples[60]) samples[60] = wait;
        } else wait = 0;
        if (dut_->h2c_valid && dut_->h2c_ready && busy) {
            ++samples[61];
            if (scale || pending) ++samples[62];
            if (meta) ++samples[63];
        }
"""
POLICY = {
    "guard": "false",
    "serial": "true",
    "quiet": "scale || pending",
    "meta": "meta",
    "early": "scale || pending || root->fp32_matmul_endpoint__DOT__engine__DOT__array__DOT__complete",
}

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=POLICY)
    p.add_argument("--silicon", type=Path, default=Path.cwd())
    for key in ("penzai", "qad", "out", "variant"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    args.overlap = 1
    args.cpu = args.mode == "guard"
    args.engine = args.variant / "fp32_matmul_engine.sv"
    probes = PROBES.replace("POLICY", POLICY[args.mode]).replace(
        "EARLY", str(args.mode == "early").lower()
    )
    build(args, variant=args.variant, probes=probes)
