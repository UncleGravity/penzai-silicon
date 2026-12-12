"""Validate a fixed die interface and recover the D31/CLK/RESET bond couplings."""

import hashlib
import json
import re
import sys

import numpy as np
from bundle import ROOT

sys.path.insert(0, str(ROOT / "hardware/targets/gf180-asic/profile2-fp32"))
import bond_geometry

RING = "bfe4d895abb711f87ad60e8f5277c81a6ce416d80b00012480655d352b9eb546"
SITES = (44, 1, 2)


def placements(layout):
    def order(row):
        _, _, x, y, orient = row
        return {
            "N": (0, int(x)),
            "W": (1, int(y)),
            "FS": (2, -int(x)),
            "FW": (3, -int(y)),
        }[orient]

    text = layout.read_text().replace(chr(92), "")
    # Antenna routing may rewrite FIXED to PLACED on a connected pad.
    # The hash below still locks all instance types, coordinates and rotations.
    raw = re.findall(
        r"- (\S+) gf180mcu_ocd_io__(\w+) \+ (?:FIXED|PLACED) \( (\d+) (\d+) \) (\w+) ;",
        text,
    )
    rows = sorted((s for s in raw if not s[0].startswith("IO_")), key=order)
    if len(rows) != 72 or hashlib.sha256(json.dumps(rows).encode()).hexdigest() != RING:
        raise ValueError(
            "Changed pad cells, placement, or orientation. Regenerate the package model."
        )
    return rows


def inductors(bundle, layout, profile="center"):
    rows = placements(layout)
    saved = json.loads((bundle / "bonds.json").read_text())
    if [list(row[:2]) for row in rows] != saved["positions"]:
        raise ValueError("Mismatch between DEF and archived bond sites")
    fingers = json.loads((ROOT / bond_geometry.GEOMETRY).read_text())["boards"][
        "run-2"
    ]["interface"]["die"]["pads"]
    pins = saved["pins"] + list(SITES)
    pairs = []
    for site in pins:
        _, _, x, y, orient = rows[site - 1]
        x, y = int(x) / 2000, int(y) / 2000
        # Bond opening center is (37.5, 32) um before the DEF transform.
        dx, dy = {
            "N": (37.5, 32),
            "FS": (37.5, 318),
            "W": (318, 37.5),
            "FW": (32, 37.5),
        }[orient]
        center = np.array([(x + dx) / 1000 - 1.966, 1.2655 - (y + dy) / 1000])
        (finger,) = [
            np.array(p["relative_position_mm"])
            for p in fingers
            if p["number"] == str(site)
        ]
        pairs.append((finger, center))
    if not np.allclose(pairs[: -len(SITES)], saved["pairs"]):
        raise ValueError("Reference wire geometry no longer matches GDS")
    diameter, z, apex = bond_geometry.PROFILE[profile]
    # The existing solver changes convention for the second half of the wires.
    # ngspice orients every wire from carrier finger to die.
    sign = np.repeat([1.0, -1.0], len(pairs) // 2)
    L = bond_geometry.calculate(pairs, diameter, z, apex, 112) * np.outer(sign, sign)
    if (
        not np.allclose(L[:-3, :-3], saved[profile]["L_nH"])
        or np.linalg.eigvalsh(L).min() <= 0
    ):
        raise ValueError("Invalid mutual inductance matrix")
    R = bond_geometry.copper_resistance(
        {
            "projected_spans_mm": [np.linalg.norm(a - b) for a, b in pairs],
            "assumed_apex_above_pcb_mm": apex,
            "assumed_apex_fraction_from_finger": 0.65,
            "die_top_above_pcb_mm": z,
            "diameter_um": diameter,
        },
        85,
    )
    if not np.allclose(R[:-3], saved[profile]["R85_ohm"]):
        raise ValueError("Unexpected bond resistance")
    lines = []
    for i, pin in enumerate(pins):
        if pin not in SITES:
            continue
        lines += [
            f"Rbw{pin} finger{pin} bw{pin} {R[i]}",
            f"Lbw{pin} bw{pin} p{pin} {L[i, i]}n",
            f"Cbond{pin} p{pin} vn{pin} 0.1p",
        ]
        for j, other in enumerate(pins[:i]):
            k = L[i, j] / np.sqrt(L[i, i] * L[j, j])
            lines.append(f"Kbw{pin}_{j} Lbw{pin} Lbw{other} {k}")
    return lines, {
        "pins": pins,
        profile: {
            "L_nH": L.tolist(),
            "R85_ohm": list(R),
            "diameter_um": diameter,
            "die_mm": z,
            "apex_mm": apex,
        },
    }


def update_profile(body, bonds, profile):
    """Replace the template's 27 self terms and 351 mutual terms as one set."""
    pins = bonds["pins"][:-3]
    ix = {n: i for i, n in enumerate(pins)}
    r = bonds[profile]["R85_ohm"]
    l = np.array(bonds[profile]["L_nH"])

    def value(match):
        a, b = int(match[3]), match[4]
        i = ix[a]
        if match[2] == "R":
            return match[1] + f"{r[i]:.10g}"
        if match[2] == "L":
            return match[1] + f"{l[i, i]:.10g}n"
        j = int(b)
        if not (j < i and match[1] == f"Kbw{a}_{j} Lbw{a} Lbw{pins[j]} "):
            raise ValueError("Unexpected bond convention")
        return match[1] + f"{l[i, j] / np.sqrt(l[i, i] * l[j, j]):.12g}"

    replaced, n = re.subn(r"(?m)^(([RLK])bw(\d+)(?:_(\d+))? \S+ \S+ )\S+$", value, body)
    if n != len(pins) * (len(pins) + 3) // 2:
        raise ValueError("Incomplete wire inventory")
    return replaced
