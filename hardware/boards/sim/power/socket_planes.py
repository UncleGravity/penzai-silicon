"""Extract native PCB conductors and reduce them to a DC multiport resistance model.

Extract needs KiCad Python. Solve needs numpy, scipy, shapely 2 and triangle.
Coordinates and layer spacings are millimetres. Via plating and temperature
are explicit assumptions. Contacts are connected by the system-level caller.
"""

import argparse
import json
import math
import re
from hashlib import sha256
from pathlib import Path

CONTACTS = (10, 18, 25, 45, 53, 61)
PINS = {
    "carrier": {
        "GND": ["U11.8", "C201.2", "R201.2", "J3.A1", *[f"J1.{n}" for n in CONTACTS]]
    },
    "cob": {
        "GND": ["U102.72", *[f"U101.{n}" for n in CONTACTS]],
        "VDD_IO_3": ["U102.71", "U101.9"],
    },
    "ecp5": {
        "GND": [
            "U4.8",
            "U3.9",
            "U6.4",
            "U20.10",
            "U1.A1",
            "U1.T16",
            *[f"J1.{n}" for n in CONTACTS],
        ]
    },
}


def sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def copper_layers(text):
    """Read the KiCad stackup only. A dielectric may contain several plies."""
    start = text.find("(stackup")
    if start < 0:
        raise ValueError("Missing stackup")
    # Parse the small stackup subtree, including bare 'addsublayer' markers.
    # Quoted strings can contain parentheses and escaped quotes.
    tree = []
    parents = [tree]
    for token in re.compile(r'"(?:[^"\\]|\\.)*"|[()]|[^\s()"]+').finditer(text, start):
        value = token.group()
        if value == "(":
            child = []
            parents[-1].append(child)
            parents.append(child)
        elif value == ")":
            parents.pop()
            if len(parents) == 1:
                break
        else:
            parents[-1].append(value.strip('"'))
    else:
        raise ValueError("Unterminated stackup")

    height = 0.0
    layers = []
    expect_copper = True
    for row in tree[0][1:]:
        if not isinstance(row, list) or row[0] != "layer":
            continue
        name = row[1]
        fields = [item for item in row[2:] if isinstance(item, list)]
        kind, = [item[1] for item in fields if item[0] == "type"]
        if kind not in ("copper", "core", "prepreg"):
            if name.endswith(".Cu") or name.startswith("dielectric "):
                raise ValueError(f"Unknown stackup material on {name}")
            continue
        copper = kind == "copper"
        if copper != expect_copper:
            raise ValueError(f"Missing copper or dielectric before {name}")
        plies = [item[1:] for item in fields if item[0] == "thickness"]
        if len(plies) != 1 + row.count("addsublayer") or (copper and len(plies) != 1):
            raise ValueError(f"Missing or duplicate thickness on {name}")
        if any(not ply or ply[1:] not in ([], ["locked"]) for ply in plies):
            raise ValueError(f"Invalid thickness on {name}")
        depths = [float(ply[0]) for ply in plies]
        if not all(math.isfinite(t) and t > 0 for t in depths):
            raise ValueError(f"Nonpositive or invalid thickness on {name}")
        thickness = sum(depths)
        if copper:
            layers.append({"name": name, "thickness": thickness, "z": height + thickness / 2})
        height += thickness
        expect_copper = not copper
    names = [layer["name"] for layer in layers]
    if expect_copper or names[0] != "F.Cu" or names[-1] != "B.Cu" or len(set(names)) != len(names):
        raise ValueError("Incomplete or duplicate copper layers")
    return layers


def validate_geometry(data):
    board = Path(data["board"])
    if sha(board) != data["board_sha256"]:
        raise ValueError("Changed native board")
    if copper_layers(board.read_text()) != data["layers"]:
        raise ValueError("Stale stackup geometry, repeat native extraction")


def extract(board_path, profile, pins=None):
    import pcbnew as k
    import wx

    pins = PINS[profile] if pins is None else pins
    wx.Log.EnableLogging(False)
    _app = wx.App(False)  # KiCad requires an active wx context during file access.
    board = k.LoadBoard(str(board_path.resolve()))
    layers = copper_layers(board_path.read_text())
    if len(layers) != (8 if profile == "ecp5" else 4):
        raise ValueError("Unexpected number of copper layers")
    nets = {
        name: {"shapes": [[] for _ in layers], "taps": [], "barrels": []}
        for name in pins
    }

    def points(ring):
        return [[v.x / 1e6, v.y / 1e6] for v in ring.CPoints()]

    def rings(shape):
        return [
            [
                points(shape.COutline(i)),
                *[points(shape.CHole(i, h)) for h in range(shape.HoleCount(i))],
            ]
            for i in range(shape.OutlineCount())
        ]

    items = [*board.GetTracks(), *(p for f in board.GetFootprints() for p in f.Pads())]
    for item in items:
        name = item.GetNetname()
        if name not in nets:
            continue
        ispad = isinstance(item, k.PAD)
        isvia = isinstance(item, k.PCB_VIA)
        xy = [v / 1e6 for v in item.GetPosition()] if ispad or isvia else None
        ref = (
            item.GetParentFootprint().GetReference() + "." + item.GetNumber()
            if ispad
            else None
        )
        if isvia:
            if item.GetViaType() != k.VIATYPE_THROUGH:
                raise ValueError("Unexpected non-through via")
            hole = item.GetDrillValue() / 1e6
            nets[name]["barrels"].append({"xy": xy, "diameter": hole})
        if ispad and item.GetAttribute() == k.PAD_ATTRIB_PTH:
            shape = k.SHAPE_POLY_SET()
            item.TransformHoleToPolygon(shape, 0, 1000, k.ERROR_INSIDE)
            [bore] = rings(shape)
            nets[name]["barrels"].append({"xy": xy, "bore": bore})
        for number, info in enumerate(layers):
            layer = board.GetLayerID(info["name"])
            if (
                not item.IsOnLayer(layer)
                or (ispad or isvia)
                and not item.FlashLayer(layer)
            ):
                continue
            shape = k.SHAPE_POLY_SET()
            item.TransformShapeToPolygon(shape, layer, 0, 1000, k.ERROR_INSIDE)
            polys = rings(shape)
            nets[name]["shapes"][number].extend(polys)
            if ref in pins[name]:
                if item.GetAttribute() == k.PAD_ATTRIB_PTH:
                    raise ValueError("Tapped pads must be surface lands")
                nets[name]["taps"].append({"ref": ref, "layer": number, "xy": xy})
    for zone in board.Zones():
        name = zone.GetNetname()
        if name not in nets:
            continue
        for number, info in enumerate(layers):
            layer = board.GetLayerID(info["name"])
            if zone.IsOnLayer(layer):
                if not zone.HasFilledPolysForLayer(layer):
                    raise ValueError("Missing saved copper fill")
                nets[name]["shapes"][number].extend(
                    rings(zone.GetFilledPolysList(layer))
                )
    for name, data in nets.items():
        if sorted(t["ref"] for t in data["taps"]) != sorted(pins[name]):
            raise ValueError(f"Missing or duplicate terminal on {name}: {data['taps']}")
    return {
        "profile": profile,
        "board": str(board_path.resolve()),
        "board_sha256": sha(board_path),
        "kicad_version": k.GetBuildVersion(),
        "layers": layers,
        "nets": nets,
    }


def sheet_matrix(vertices, triangles, conductance):
    import numpy as np
    from scipy.sparse import coo_matrix

    xy = vertices[triangles]
    d = np.roll(xy, -1, axis=1) - np.roll(xy, 1, axis=1)
    area2 = abs(d[:, 0, 0] * d[:, 1, 1] - d[:, 0, 1] * d[:, 1, 0])
    if np.any(area2 <= 0):
        raise ValueError("Degenerate triangle")
    # Element stiffness t/rho * integral(grad N_i . grad N_j) dA.
    values = conductance * (d @ d.transpose(0, 2, 1)) / (2 * area2[:, None, None])
    return coo_matrix(
        (
            values.ravel(),
            (
                np.repeat(triangles, 3, axis=1).ravel(),
                np.tile(triangles, (1, 3)).ravel(),
            ),
        ),
        shape=(len(vertices), len(vertices)),
    )


def solve(data, name, max_area, tap_radius, temperature, plating, bond_x=0.0):
    import numpy as np
    import scipy
    import shapely as sh
    import triangle
    from scipy.sparse import block_diag, coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse.linalg import splu
    from scipy.spatial import cKDTree

    def polygon(rings):
        return sh.Polygon(rings[0], rings[1:])

    def parts(shape):
        if shape.geom_type == "Polygon":
            yield shape
        elif hasattr(shape, "geoms"):
            for child in shape.geoms:
                yield from parts(child)

    def clean(shape):
        return sh.set_precision(sh.make_valid(shape), 0.0001)

    def mesh(poly):
        rings = [np.asarray(r.coords[:-1]) for r in [poly.exterior, *poly.interiors]]
        segments = []
        offset = 0
        for ring in rings:
            a = np.arange(len(ring)) + offset
            segments.append(np.column_stack([a, np.roll(a, -1)]))
            offset += len(ring)
        raw = np.vstack(rings)
        pts, inverse = np.unique(raw, axis=0, return_inverse=True)
        args = {"vertices": pts, "segments": inverse[np.vstack(segments)]}
        if poly.interiors:
            args["holes"] = [
                sh.Polygon(r).representative_point().coords[0] for r in poly.interiors
            ]
        ret = triangle.triangulate(args, f"pQa{max_area:.8f}")
        v, tri = ret["vertices"], ret["triangles"]
        return v, tri

    src = data["nets"][name]
    barrels = src["barrels"]
    taps = src["taps"]
    holes = [
        clean(
            polygon(b["bore"])
            if "bore" in b
            else sh.Point(b["xy"]).buffer(b["diameter"] / 2, quad_segs=10)
        )
        for b in barrels
    ]
    disks = []
    for tap in taps:
        x, y = tap["xy"]
        if tap["ref"] in ("U102.71", "U102.72"):
            x += bond_x
        disks.append(clean(sh.Point(x, y).buffer(tap_radius, quad_segs=10)))
    if any(t.area <= 0 for t in [*holes, *disks]):
        raise ValueError("Empty opening")
    rho = 1.724e-5 * (1 + 0.00393 * (temperature - 20))  # ohm mm
    layer_count = len(data["layers"])
    vertical = []
    nodes = []
    blocks = []
    tap_refs = [t["ref"] for t in taps]
    target_count = len(taps) + len(holes) * layer_count
    node_offset = 0
    layer_stats = []
    for li, info in enumerate(data["layers"]):
        local_taps = [
            (i, disk)
            for i, (tap, disk) in enumerate(zip(taps, disks))
            if tap["layer"] == li
        ]
        local_holes = [
            (len(taps) + i * layer_count + li, s) for i, s in enumerate(holes)
        ]
        labels = [*local_taps, *local_holes]
        rings = [p for row in src["shapes"][li] for p in parts(clean(polygon(row)))]
        metal = sh.union_all(rings, grid_size=0.0001)
        for i, disk in local_taps:
            if not metal.covers(disk):
                raise ValueError(f"Tapped patch {taps[i]['ref']} is outside copper")
        metal = sh.difference(
            metal,
            sh.union_all([s for _, s in labels], grid_size=0.0001),
            grid_size=0.0001,
        )
        sheet_shapes = list(parts(metal))
        used = []
        layer_triangles = 0
        # Mesh only islands with at least two ports. Floating metal cannot carry DC.
        boundaries = sh.STRtree([s for _, s in labels])
        for island in sheet_shapes:
            near = boundaries.query(island, predicate="intersects")
            if len(near) < 2 or island.area < 1e-5:
                continue
            v, tri = mesh(island)
            if not len(tri):
                continue
            ids = np.arange(
                node_offset + target_count, node_offset + target_count + len(v)
            )
            tree = cKDTree(v)
            connected = []
            for idx in near:
                target, opening = labels[idx]
                cen = np.array(opening.centroid.coords[0])
                coords = np.asarray(opening.exterior.coords)
                candidates = np.asarray(
                    tree.query_ball_point(
                        cen, np.max(np.linalg.norm(coords - cen, axis=1)) + 0.001
                    ),
                    dtype=int,
                )
                distance = sh.distance(sh.points(v[candidates]), opening.boundary)
                edge = candidates[distance < 0.00018]
                if len(edge):
                    if np.any(ids[edge] < target_count):
                        raise ValueError("Overlapping electrode openings")
                    ids[edge] = target
                    connected.append(target)
            if len(connected) < 2:
                continue
            used += connected
            node_offset += len(v)
            nodes.append(ids)
            blocks.append(sheet_matrix(v, tri, info["thickness"] / rho))
            layer_triangles += len(tri)
        for i, _ in local_taps:
            if i not in used:
                raise ValueError(f"Isolated terminal {taps[i]['ref']}")
        layer_stats.append(
            {
                "layer": info["name"],
                "triangles": layer_triangles,
                "area_mm2": metal.area,
            }
        )
    for i, opening in enumerate(holes):
        section = opening.length * plating + math.pi * plating**2
        for j in range(layer_count - 1):
            a = len(taps) + layer_count * i + j
            b = a + 1
            dz = data["layers"][j + 1]["z"] - data["layers"][j]["z"]
            vertical.append((a, b, section / (rho * dz)))
    sheet = block_diag(blocks, format="coo")
    ids = np.concatenate(nodes)
    row, col, ss = ids[sheet.row], ids[sheet.col], sheet.data
    if vertical:
        a, b, g = map(np.asarray, zip(*vertical))
        row, col, ss = (
            np.r_[row, a, a, b, b],
            np.r_[col, a, b, a, b],
            np.r_[ss, g, -g, -g, g],
        )
    size = max(row.max(), col.max()) + 1
    matrix = coo_matrix((ss, (row, col)), shape=(size, size)).tocsr()
    matrix.eliminate_zeros()
    _, components = connected_components(matrix, directed=False)
    keep = np.flatnonzero(components == components[0])
    if not np.all(components[: len(taps)] == components[0]):
        raise ValueError("Terminals lie on different copper networks")
    matrix = matrix[keep][:, keep].tocsc()
    n = len(taps)
    # Ground the last terminal. Invert the internal system once for all terminal currents.
    mask = np.arange(len(keep)) != n - 1
    din = matrix[mask][:, mask].tocsc()
    excitation = np.eye(len(keep) - 1, n - 1)
    volts = splu(din).solve(excitation)
    error = np.max(np.abs(din @ volts - excitation))
    r = np.zeros((n, n))
    r[:-1, :-1] = volts[: n - 1, :]
    if error > 1e-6 or np.max(np.abs(r - r.T)) > 1e-7:
        raise ValueError(f"Unsatisfied KCL or reciprocity: {error}")
    return {
        "taps": tap_refs,
        "resistance_ohm": r.tolist(),
        "residual_A": error,
        "max_triangle_area_mm2": max_area,
        "tap_radius_mm": tap_radius,
        "layers": layer_stats,
        "modeled_nodes": len(keep),
        "copper_C": temperature,
        "via_plating_mm": plating,
        "bond_x_mm": bond_x,
        "board_sha256": data["board_sha256"],
        "net": name,
        "versions": {
            "scipy": scipy.__version__,
            "numpy": np.__version__,
            "triangle": triangle.__version__,
            "shapely": sh.__version__,
        },
    }


def ground_paths(carrier, module, module_source, connector, contact_ohm=0.090):
    """Inject 1 A at a module land and recover the rise above the buck feedback ground."""
    import numpy as np

    if carrier["net"] != "GND" or module["net"] != "GND":
        raise ValueError("Expected two ground models")
    rm, rc = (np.asarray(d["resistance_ohm"]) for d in (carrier, module))
    tm, tc = carrier["taps"], module["taps"]
    m = np.array([tm.index(f"J1.{n}") for n in CONTACTS])
    c = np.array([tc.index(f"{connector}.{n}") for n in CONTACTS])
    gnd = tc.index(module_source)
    sense = tm.index("R201.2")
    results = []
    for sink in ("U11.8", "C201.2", "J3.A1"):
        ref = tm.index(sink)
        for indices in ([*range(len(c))], *[[i] for i in range(len(c))]):
            mc, cc = m[indices], c[indices]
            n = len(indices)
            # Equal-voltage constraints across contact branches, plus sum(I) = 1 A.
            g = rm[np.ix_(mc, mc)] + rc[np.ix_(cc, cc)] + contact_ohm * np.eye(n)
            lhs = np.block([[g, np.ones((n, 1))], [np.ones((1, n)), np.zeros((1, 1))]])
            currents = np.linalg.solve(lhs, np.r_[rm[mc, ref] + rc[cc, gnd], 1.0])[:-1]
            ic, im = np.zeros(len(tc)), np.zeros(len(tm))
            ic[cc], im[mc] = -currents, currents
            ic[gnd], im[ref] = 1.0, -1.0
            vc, vm = rc @ ic, rm @ im
            rise = vc[gnd] - vc[cc] + contact_ohm * currents + vm[mc] - vm[sense]
            if (
                np.ptp(rise) > 1e-8
                or min(currents) <= 0
                or abs(sum(currents) - 1) > 1e-8
            ):
                raise ValueError("Contact voltage or current continuity failed")
            entries = {CONTACTS[i]: float(j) for i, j in zip(indices, currents)}
            contact_loss = float(contact_ohm * currents @ currents)
            results.append(
                {
                    "carrier_sink": sink,
                    "module_source": module_source,
                    "current_fraction": entries,
                    "module_ground_ohm": float(ic @ vc),
                    "contact_ohm_weighted": contact_loss,
                    "carrier_ground_to_feedback_ohm": float(
                        im @ vm + vm[ref] - vm[sense]
                    ),
                    "total_ground_to_feedback_ohm": float(rise.mean()),
                }
            )
    return results


def mate(carrier, cob, positive, contact_ohm=0.090):
    import numpy as np

    if positive["board_sha256"] != cob["board_sha256"] or positive["net"] != "VDD_IO_3":
        raise ValueError("Expected a matching CoB core positive-rail model")
    results = ground_paths(carrier, cob, "U102.72", "U101", contact_ohm)
    rp = np.asarray(positive["resistance_ohm"])
    a, b = (positive["taps"].index(k) for k in ("U101.9", "U102.71"))
    return {
        "ground_cases": results,
        "contact_ohm": contact_ohm,
        "cob_positive_ohm": float(rp[a, a] + rp[b, b] - rp[a, b] - rp[b, a]),
        "board_sha256": [carrier["board_sha256"], cob["board_sha256"]],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest="action", required=True)
    e = s.add_parser("extract")
    e.add_argument("board", type=Path)
    e.add_argument("profile", choices=PINS)
    m = s.add_parser("solve")
    m.add_argument("geometry", type=Path)
    m.add_argument("net")
    m.add_argument("--area", type=float, default=0.4)
    m.add_argument("--tap-radius", type=float, default=0.07)
    m.add_argument("--temperature", type=float, default=85)
    m.add_argument("--plating", type=float, default=0.020)
    m.add_argument(
        "--bond-x",
        type=float,
        default=0.0,
        help="Shift the two CoB bond contacts along their lands in mm",
    )
    j = s.add_parser("mate")
    for arg in ("carrier_ground", "cob_ground", "cob_positive"):
        j.add_argument(arg, type=Path)
    for command in (e, m, j):
        command.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    if args.action == "extract":
        report = extract(args.board, args.profile)
    elif args.action == "solve":
        if min(args.area, args.tap_radius, args.plating) <= 0:
            p.error("Positive mesh area, tap radius and plating required")
        data = json.loads(args.geometry.read_text())
        validate_geometry(data)
        if args.bond_x and data["profile"] != "cob":
            p.error("--bond-x requires the CoB profile")
        report = solve(
            data,
            args.net,
            args.area,
            args.tap_radius,
            args.temperature,
            args.plating,
            args.bond_x,
        )
        report["geometry_sha256"] = sha(args.geometry)
    else:
        paths = (args.carrier_ground, args.cob_ground, args.cob_positive)
        models = [json.loads(f.read_text()) for f in paths]
        if (
            len(
                {
                    (r["copper_C"], r["via_plating_mm"], r["tap_radius_mm"])
                    for r in models
                }
            )
            != 1
        ):
            raise ValueError("Inconsistent extraction conditions")
        if models[1].get("bond_x_mm", 0) != models[2].get("bond_x_mm", 0):
            raise ValueError("Inconsistent CoB bond location")
        report = mate(*models)
        report["source_sha256"] = {str(f.resolve()): sha(f) for f in paths}
    report["solver_source_sha256"] = sha(__file__)
    args.output.write_text(
        json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
