# SPDX-License-Identifier: Apache-2.0
"""Report pre-layout full-chip logic area and check synchronous clock domains."""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(
    0, str(Path("verification/benchmarks/systolic/paired/physical").resolve())
)
from physical import measure

ENGINE = "i_chip_core.matrix_fp32.engine."
SCL = "gf180mcu_as_sc_mcu7t3v3__"
SRAM = "gf180mcu_ocd_ip_sram__sram1024x8m8wm1"


def mapped(build):
    row = measure(build.name, build)
    netlist = build / "route/06-yosys-synthesis/chip_top.nl.v.json"
    design = json.loads(netlist.read_text())["modules"]["chip_top"]

    def net(name):
        (bit,) = design["netnames"][name]["bits"]
        return bit

    root = net("clk_PAD2CORE")
    ff, drivers = Counter(), {}
    memories = 0
    for cell in design["cells"].values():
        ports = cell["connections"]
        ty = cell["type"]
        for port in ("Q", "Y"):
            if port in ports and len(ports[port]) == 1:
                drivers[ports[port][0]] = cell
        if ty == SRAM:
            if ports["CLK"] != [root]:
                raise ValueError("Gated SRAM clock")
            memories += 1
        elif ty.startswith(SCL + "df"):
            ff[ports["CLK"][0]] += 1

    row["link_ff"] = ff[root]
    phases = ["mac", "pair", "meta", "fp"]
    if ENGINE + "run_snapshot" in design["netnames"]:
        phases.append("snapshot")
    pairs = [(net(ENGINE + "run_" + name), net(ENGINE + "clk_" + name)) for name in phases]
    if ENGINE + "scale.run_acc[0]" in design["netnames"]:
        for i in range(8):
            clk = net(ENGINE + f"scale.clk_acc[{i}]")
            if ff[clk] != 128:
                raise ValueError(f"Expected four words on accumulator clock {i}")
            phases.append(f"acc{i}")
            pairs.append((net(ENGINE + f"scale.run_acc[{i}]"), clk))
    for phase, (enable, clk) in zip(phases, pairs, strict=True):
        reg, gate = drivers[enable], drivers[clk]
        ports = gate["connections"]
        if (
            reg["type"] != SCL + "dfxtn_2"
            or reg["connections"]["CLK"] != [root]
            or gate["type"] not in {SCL + "and2_2", SCL + "and2_4"}
            or {ports["A"][0], ports["B"][0]} != {root, enable}
            or not ff[clk]
        ):
            raise ValueError(f"Unexpected {phase} clock tree in {build}")
        row[f"{phase}_ff"] = ff[clk]
    if len(ff) != len(phases) + 1 or row["flops"] != sum(ff.values()) or memories != 16:
        raise ValueError(f"Unexpected register or SRAM topology in {build}")
    return row


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("builds", nargs="+", type=Path)
    rows = [mapped(build) for build in p.parse_args().builds]
    fields = dict.fromkeys(key for row in rows for key in row)
    writer = csv.DictWriter(sys.stdout, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
