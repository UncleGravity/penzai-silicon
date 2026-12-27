"""Bind the current carrier review to the files tested in KiCad.

carrier.json stays byte-for-byte as recorded at ASIC submission. Its original
copper was superseded. The active carrier and its evidence live in review.json.
"""

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PCB = "shohin.kicad_pcb"
REFERENCE = "07a41554f18f03f42f9e43529f1875d144bf6eb46e4163648ac28d8edc692fab"


def check_inputs():
    review = json.loads((HERE / "review.json").read_text())
    inputs = review["inputs"]
    required = {PCB, "shohin.kicad_pro", "bom.csv", "host.csv", "Shohin.kicad_sym",
                "fp-lib-table", "sym-lib-table"} | {p.name for p in HERE.glob("*.kicad_sch")}
    if set(inputs) != required or inputs.get(PCB) != REFERENCE:
        raise ValueError("Review the carrier revision and source inventory")
    for name, expected in inputs.items():
        if hashlib.sha256((HERE / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Review changed carrier input before reuse: {name}")
    return review


if __name__ == "__main__":
    print(check_inputs()["inputs"][PCB])
