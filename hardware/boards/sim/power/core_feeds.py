"""Generate the three-feed board model consumed by transient_ir_check.py.

Use KiCad Python for 'extract carrier' and 'extract cob' in separate processes,
then the pinned board solver Python for 'solve'. All three commands take a
common work directory. Pass --output to solve to write southeast-board.json.
"""

import argparse
import json
from pathlib import Path

import socket_planes as planes

ROOT = Path(__file__).resolve().parents[4]
BOARDS = {
    "carrier": ROOT / "hardware/boards/motherboard/kr260-motherboard.kicad_pcb",
    "cob": ROOT / "artifacts/boards/mezzanine-1x0p5.kicad_pcb",
}
# Axis, socket contact, positive CoB net, positive finger, return finger.
FEEDS = (
    ("west", 9, "VDD_IO_3", 71, 72),
    ("southeast", 62, "VDD_IO_0", 20, 19),
    ("north", 46, "VDD_CORE_0", 41, 42),
)
TAPS = {
    "carrier": {
        **planes.PINS["carrier"],
        "SOCKET_PRE_3V3": ["U12.5", "R200.1", "L200.2"],
        "SOCKET_3V3": ["U12.6", *[f"J1.{n}" for n in (9, 11, 19, 24, 44, 46, 54, 62)]],
    },
    "cob": {
        "GND": [*[f"U102.{f[4]}" for f in FEEDS], *[f"U101.{n}" for n in planes.CONTACTS]],
        **{net: [f"U102.{finger}", f"U101.{pin}"] for _, pin, net, finger, _ in FEEDS},
    },
}
CONTACT_OHM = 0.090
TEMP_C = 85
PLATING_MM = 0.020
RADIUS_MM = 0.070


def ground_matrix(carrier, module):
    """Return finger voltages relative to R201.2 for each 1 A return injection."""
    import numpy as np

    rm, rc = (np.asarray(item["resistance_ohm"]) for item in (carrier, module))
    tm, tc = carrier["taps"], module["taps"]
    m = [tm.index(f"J1.{n}") for n in planes.CONTACTS]
    c = [tc.index(f"U101.{n}") for n in planes.CONTACTS]
    ref, sense = tm.index("U11.8"), tm.index("R201.2")
    fingers = [tc.index(f"U102.{f[4]}") for f in FEEDS]
    n = len(m)
    g = rm[np.ix_(m, m)] + rc[np.ix_(c, c)] + CONTACT_OHM * np.eye(n)
    lhs = np.block([[g, np.ones((n, 1))], [np.ones((1, n)), np.zeros((1, 1))]])
    ground = np.zeros((len(fingers), len(fingers)))
    for j, terminal in enumerate(fingers):
        currents = np.linalg.solve(lhs, np.r_[rm[m, ref] + rc[c, terminal], 1.0])[:-1]
        ic, im = np.zeros(len(tc)), np.zeros(len(tm))
        ic[c], im[m] = -currents, currents
        ic[terminal], im[ref] = 1.0, -1.0
        vc, vm = rc @ ic, rm @ im
        offset = -vc[c] + CONTACT_OHM * currents + vm[m] - vm[sense]
        if np.ptp(offset) > 1e-8 or abs(sum(currents) - 1) > 1e-8 or min(currents) <= 0:
            raise ValueError("Inconsistent mated ground currents or voltages")
        ground[:, j] = vc[fingers] + offset.mean()
    return ground


def mesh(data, label, work):
    import numpy as np

    size = {"fine": 1.0, "tight": 0.35}[label]

    def solve(board, net, area):
        model = planes.solve(data[board], net, area, RADIUS_MM, TEMP_C, PLATING_MM)
        (work / f"{label}-{board}-{net}.json").write_text(json.dumps(model, allow_nan=False))
        return model

    def port(model, a, b):
        basis = np.eye(len(model["taps"]))
        return basis[model["taps"].index(a)] - basis[model["taps"].index(b)]

    pre = solve("carrier", "SOCKET_PRE_3V3", 0.01 * size)
    sense = port(pre, "R200.1", "U12.5") @ pre["resistance_ohm"] @ port(pre, "L200.2", "U12.5")
    post = solve("carrier", "SOCKET_3V3", 0.01 * size)
    branches = np.array([port(post, "U12.6", f"J1.{f[1]}") for f in FEEDS])
    positive = branches @ post["resistance_ohm"] @ branches.T + sense
    for j, (_, pin, net, finger, _) in enumerate(FEEDS):
        model = solve("cob", net, 0.0015 * size)
        branch = port(model, f"U101.{pin}", f"U102.{finger}")
        positive[j, j] += CONTACT_OHM + branch @ model["resistance_ohm"] @ branch
    ground = ground_matrix(solve("carrier", "GND", 0.25 if label == "fine" else 0.09),
                           solve("cob", "GND", 0.035 * size))
    return {
        "temperature_C": TEMP_C,
        "barrel_plating_mm": PLATING_MM,
        "contact_ohm": CONTACT_OHM,
        "tap_radius_mm": RADIUS_MM,
        "axes": [f[0] for f in FEEDS],
        "notes": "Columns inject 1 A at one feed. Rows measure losses to CoB fingers relative to "
                 "R200.1 and R201.2. Sources L200.2 and U12.6, sinks U12.5 and U11.8. "
                 "U12 device loss and wire bonds are separate.",
        "pre_sense_to_breaker_ohm": float(sense),
        "positive_ohm": positive.tolist(),
        "ground_ohm": ground.tolist(),
        "differential_ohm": (positive + ground).tolist(),
    }


def generate(work):
    import numpy as np

    manifest = json.loads((ROOT / "hardware/boards/shared/references/cob/manifest.json").read_text())
    if planes.sha(BOARDS["cob"]) != manifest["board_source"]["sha256"]:
        raise ValueError("CoB does not match the pinned Run 2 board")
    data = {}
    for name, board in BOARDS.items():
        item = json.loads((work / f"{name}.json").read_text())
        planes.validate_geometry(item)
        if item["profile"] != name or item["board_sha256"] != planes.sha(board):
            raise ValueError(f"Extract current {name} board first")
        for net, pins in TAPS[name].items():
            if sorted(pins) != sorted(t["ref"] for t in item["nets"][net]["taps"]):
                raise ValueError(f"Unexpected terminals on {name} {net}")
        data[name] = item
    meshes = {label: mesh(data, label, work) for label in ("fine", "tight")}
    return {
        "meshes": meshes,
        "fine_to_tight_ohm": {
            key: float(np.max(np.abs(np.subtract(meshes["tight"][key], meshes["fine"][key]))))
            for key in ("positive_ohm", "ground_ohm", "differential_ohm")
        },
        "board_sha256": {name: item["board_sha256"] for name, item in data.items()},
        "copper_layers_mm": {name: item["layers"] for name, item in data.items()},
        "feeds": FEEDS,
        "solver_versions": json.loads((work / "tight-carrier-GND.json").read_text())["versions"],
        "kicad_versions": {name: item["kicad_version"] for name, item in data.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract")
    extract.add_argument("profile", choices=BOARDS)
    solve = commands.add_parser("solve")
    solve.add_argument("--output", type=Path, required=True)
    for command in (extract, solve):
        command.add_argument("work", type=Path)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    if args.command == "extract":
        result = planes.extract(BOARDS[args.profile], args.profile, TAPS[args.profile])
        output = args.work / f"{args.profile}.json"
    else:
        result = generate(args.work)
        output = args.output
    output.write_text(json.dumps(result, indent=2 if args.command == "solve" else None, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
