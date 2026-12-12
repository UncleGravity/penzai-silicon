"""Replay the fixed 3.3 V socket copper and ground-contact sensitivity study."""

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import socket_planes

SOLVER = Path(socket_planes.__file__).resolve()
ECP5_GROUND_TAPS = ("U4.8", "U3.9", "U6.4", "U20.10", "U1.A1", "U1.T16")
MESHES = (
    # Label, carrier GND, CoB GND, CoB VDD_IO_3 (maximum triangle areas in mm²).
    ("coarse", 1.4, 0.25, 0.1),
    ("fine", 0.25, 0.035, 0.0015),
    ("tight", 0.09, 0.012, 0.0006),
)
BOND_OFFSETS_MM = (-0.35, 0.0, 0.35)


def field_cases():
    """Yield board, net, result label, mesh area, tap radius and bond offset."""
    yield "ecp5", "GND", "ecpcoarse", 1.0, 0.07, 0
    yield "ecp5", "GND", "ecpfine", 0.20, 0.07, 0
    for name, carrier_area, ground_area, positive_area in MESHES:
        yield "carrier", "GND", f"carrier-{name}", carrier_area, 0.07, 0
        yield "cob", "GND", f"cob-ground-{name}", ground_area, 0.07, 0
        yield "cob", "VDD_IO_3", f"cob-positive-{name}", positive_area, 0.07, 0
    yield "carrier", "GND", "carrier-small", 0.25, 0.035, 0
    for i, offset in enumerate(BOND_OFFSETS_MM):
        yield "cob", "GND", f"cob-ground-small{i}", 0.012, 0.035, offset
        yield "cob", "VDD_IO_3", f"cob-positive-small{i}", 0.0006, 0.035, offset


def run_solver(*args):
    subprocess.run([sys.executable, SOLVER, *map(str, args)], check=True)


def mate_ecp5(carrier_path, module_path, output_path):
    sources = (carrier_path, module_path)
    carrier, module = (json.loads(path.read_text()) for path in sources)
    cases = []
    for pin in ECP5_GROUND_TAPS:
        cases.extend(socket_planes.ground_paths(carrier, module, pin, "J1"))
    result = {
        "cases": cases,
        "source_sha256": {str(path): socket_planes.sha(path) for path in sources},
        "solver_source_sha256": socket_planes.sha(SOLVER),
    }
    output_path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "geometry",
        type=Path,
        help="Directory with carrier.json, cob.json and ecp5.json",
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Fresh result directory"
    )
    args = parser.parse_args()
    geometry = args.geometry.resolve()
    output = args.output.resolve()
    for board in ("carrier", "cob", "ecp5"):
        if not (geometry / f"{board}.json").is_file():
            parser.error(f"Missing {geometry / (board + '.json')}")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error(f"Result directory must be fresh: {output}")
    output.mkdir(parents=True, exist_ok=True)

    def solve(case):
        board, net, name, area, radius, offset = case
        run_solver(
            "solve",
            geometry / f"{board}.json",
            net,
            "--area",
            area,
            "--tap-radius",
            radius,
            "--bond-x",
            offset,
            "--output",
            output / f"{name}.json",
        )

    cases = list(field_cases())
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(solve, cases))

    pairs = [(name, name) for name, *_ in MESHES]
    pairs.extend(("small", f"small{i}") for i in range(len(BOND_OFFSETS_MM)))
    for carrier, cob in pairs:
        run_solver(
            "mate",
            output / f"carrier-{carrier}.json",
            output / f"cob-ground-{cob}.json",
            output / f"cob-positive-{cob}.json",
            "--output",
            output / f"pair-{cob}.json",
        )
    for label, carrier, module in (
        ("coarse", "carrier-coarse", "ecpcoarse"),
        ("fine", "carrier-tight", "ecpfine"),
    ):
        mate_ecp5(
            output / f"{carrier}.json",
            output / f"{module}.json",
            output / f"ecp5-mate-{label}.json",
        )
    print(
        f"Wrote {len(cases)} field solutions and {len(pairs) + 2} mated networks to {output}"
    )


if __name__ == "__main__":
    main()
