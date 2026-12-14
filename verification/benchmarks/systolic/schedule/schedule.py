# SPDX-License-Identifier: Apache-2.0
"""Stage a host write policy on top of the existing Guard engine."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
from stage import ENGINE, IP, stage

RULES = {
    "guard": None,
    "serial": "1'b1",
    "quiet": "pending || scale_busy",
    "early": "pending || scale_busy || mac_done",
    "meta": "scale_busy && (state == FETCH_SX || state == FETCH_SW)",
}


def replace(path, before, after):
    src = path.read_text()
    if src.count(before) != 1:
        raise ValueError((path, before))
    path.write_text(src.replace(before, after))


def schedule(mode, out, tree=False):
    stage("guard", out, tree)
    expr = RULES[mode]
    if expr is None:
        return
    engine = (out / IP / "core" if tree else out) / ENGINE
    endpoint = (out / IP / "platform" if tree else out) / "fp32_matmul_endpoint.sv"
    inhibit = "compute_busy && host_mem_write"
    if mode != "serial":
        replace(
            engine,
            "    input  wire         job_valid,",
            "    output wire         defer_write,\n    input  wire         job_valid,",
        )
        anchor = "    wire mac_fire, mac_done;" if mode == "early" else "    logic pending;"
        replace(engine, anchor, f"{anchor}\n    assign defer_write = {expr};")
        replace(
            endpoint,
            "    fp32_matmul_engine engine (",
            "    wire defer_write;\n    fp32_matmul_engine engine (\n        .defer_write(defer_write),",
        )
        inhibit += " && defer_write"
    # Header validation precedes SRAM access. Stall at issue only, leaving
    # read traffic, all responses and the engine completion path untouched.
    replace(endpoint, ".host_enable(1'b1)", f".host_enable(!({inhibit}))")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=RULES)
    p.add_argument("out", type=Path)
    p.add_argument("--tree", action="store_true")
    a = p.parse_args()
    schedule(a.mode, a.out.resolve(), a.tree)
