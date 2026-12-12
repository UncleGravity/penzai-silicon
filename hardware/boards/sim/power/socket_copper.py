"""Extract the revised motherboard's positive rails and solve their DC sheet resistance.

Use KiCad Python for 'extract' and Python with NumPy/SciPy for 'solve'. The CoB
case sends all current through contact 9. The ECP5 case joins the eight
positive contacts at an ideal module-side node. Neither case models ground
spreading, package bonds, switch dynamics or regulator ripple.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re


RAILS = ("SOCKET_PRE_3V3", "SOCKET_3V3")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copper_shapes(board_file):
    import pcbnew as pcb

    board = pcb.LoadBoard(str(board_file.resolve()))
    text = board_file.read_text()
    thickness = dict(re.findall(r'\(layer "([^"]+)"\s+\(type "copper"\)\s+\(thickness ([\d.]+)\)', text))
    for name in ("F.Cu", "B.Cu"):
        if float(thickness[name]) != .035:
            raise ValueError(f"Recheck resistance assumptions for {name}")
    rails = {name: {"shapes": [], "vias": []} for name in RAILS}
    items = [*board.GetTracks(), *(pad for fp in board.GetFootprints() for pad in fp.Pads())]
    for side, layer in enumerate((pcb.F_Cu, pcb.B_Cu)):
        def add_shape(net, shape, ref=None):
            # A fractured boundary includes the holes via zero-area bridges.
            shape.Fracture()
            for i in range(shape.OutlineCount()):
                if shape.HoleCount(i):
                    raise ValueError("Unexpected unfractured pour hole")
                vertices = [[round(pcb.ToMM(v.x), 5), round(pcb.ToMM(v.y), 5)]
                            for v in shape.COutline(i).CPoints()]
                rails[net]["shapes"].append([side, ref, vertices])
        for item in items:
            net = item.GetNetname()
            if net not in rails or not item.IsOnLayer(layer):
                continue
            ref = None
            if isinstance(item, pcb.PAD):
                ref = item.GetParentFootprint().GetReference() + "." + item.GetNumber()
            if isinstance(item, pcb.PCB_VIA) and side == 0:
                if item.GetViaType() != pcb.VIATYPE_THROUGH:
                    raise ValueError("Model supports through vias only")
                rails[net]["vias"].append([pcb.ToMM(v) for v in item.GetPosition()]
                                          + [pcb.ToMM(item.GetDrillValue())])
            shape = pcb.SHAPE_POLY_SET()
            item.TransformShapeToPolygon(shape, layer, 0, 1000, pcb.ERROR_INSIDE)
            add_shape(net, shape, ref)
        for zone in board.Zones():
            if zone.GetNetname() in rails and zone.IsOnLayer(layer):
                if not zone.HasFilledPolysForLayer(layer):
                    raise ValueError("Refill and save all power zones before extracting")
                add_shape(zone.GetNetname(), pcb.SHAPE_POLY_SET(zone.GetFilledPolysList(layer)))
    return {"board": str(board_file.resolve()), "board_sha256": digest(board_file),
            "board_thickness_mm": pcb.ToMM(board.GetDesignSettings().GetBoardThickness()),
            "outer_copper_mm": .035, "rails": rails}


def solve_rail(data, rail, pitch, temperature, current, contact):
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    shapes = data["rails"][rail]["shapes"]
    vertices = np.concatenate([np.asarray(poly) for side, ref, poly in shapes])
    origin = np.floor(vertices.min(axis=0) - 1)
    width, height = np.ceil((np.ceil(vertices.max(axis=0) + 1) - origin) / pitch).astype(int) + 1
    filled = np.zeros((2, height, width), dtype=bool)
    pads = {}
    for side, ref, polygon in shapes:
        xs, ys = ((np.asarray(polygon) - origin) / pitch).T
        xt, yt = np.roll(xs, -1), np.roll(ys, -1)
        for y in range(math.ceil(min(ys)), math.floor(max(ys)) + 1):
            cross = (ys > y) != (yt > y)
            hits = sorted(xs[cross] + (y-ys[cross])*(xt[cross]-xs[cross])/(yt[cross]-ys[cross]))
            for left, right in zip(hits[::2], hits[1::2]):
                a, b = math.ceil(left), math.floor(right) + 1
                if a >= b:
                    continue
                filled[side, y, a:b] = True
                if ref:
                    pads.setdefault(ref, []).append((side, y, a, b))

    ids = np.full(filled.shape, -1, dtype=np.int64)
    ids[filled] = np.arange(filled.sum())
    for spans in pads.values():
        side, y, a, _ = spans[0]
        land = ids[side, y, a]
        for side, y, a, b in spans:
            ids[side, y, a:b] = land
    unique, ids[filled] = np.unique(ids[filled], return_inverse=True)
    count = len(unique)
    pins = {ref: ids[spans[0][:3]] for ref, spans in pads.items()}
    if not set(("U12.5", "R200.1") if rail == RAILS[0] else ("U12.6", "J1.9")) <= pins.keys():
        raise ValueError("Missing regulator sense, breaker or connector lands")

    rho = 1.724e-8 * (1 + .00393 * (temperature - 20))
    square_conductance = .001 * data["outer_copper_mm"] / rho
    start, end, conductance = [], [], []
    def connect(a, b, g):
        a, b = np.atleast_1d(a), np.atleast_1d(b)
        start.append(a)
        end.append(b)
        conductance.append(np.broadcast_to(g, a.shape))

    for a, b in ((ids[:, :, 1:], ids[:, :, :-1]), (ids[:, 1:, :], ids[:, :-1, :])):
        joined = (a >= 0) & (b >= 0) & (a != b)
        connect(a[joined], b[joined], square_conductance)
    for x, y, hole in data["rails"][rail]["vias"]:
        xx, yy = np.rint((np.asarray([x, y]) - origin) / pitch).astype(int)
        a, b = ids[:, yy, xx]
        if min(a, b) < 0:
            raise ValueError("Mesh missed a via")
        radius = hole / 2
        barrel_mm2 = math.pi * ((radius + .020)**2 - radius**2)
        connect(a, b, barrel_mm2 * 1e-6 / (rho * data["board_thickness_mm"] * 1e-3))
    contacts = {ref: pin for ref, pin in pins.items() if ref.startswith("J1.") and contact in (None, ref)}
    if rail == RAILS[0]:
        source, sink = pins["L200.2"], pins["U12.5"]
    else:
        if len(contacts) != (1 if contact else 8):
            raise ValueError("Unexpected connector supply inventory")
        source, sink = pins["U12.6"], count
        count += 1
        for pin in contacts.values():
            connect(pin, sink, 1 / .090)
    a, b, g = map(np.concatenate, (start, end, conductance))
    matrix = coo_matrix((np.r_[g, g, -g, -g], (np.r_[a, b, a, b], np.r_[a, b, b, a])),
                        shape=(count, count)).tocsc()
    keep = np.arange(count) != source
    volts, rhs = np.zeros(count), np.zeros(count)
    rhs[sink] = -current
    volts[keep] = spsolve(matrix[keep, :][:, keep], rhs[keep])
    residual = float(np.max(np.abs((matrix @ volts - rhs)[keep])))
    if not math.isfinite(residual) or residual >= 1e-6:
        raise ValueError(f"Network residual {residual} A")
    if rail == RAILS[0]:
        return {"feedback_tap_to_breaker_mV": 1000*(volts[pins["R200.1"]]-volts[sink]), "residual_A": residual}
    amps = {ref: (volts[pin]-volts[sink])/.090 for ref, pin in contacts.items()}
    if abs(sum(amps.values())-current) > 1e-6:
        raise ValueError("Mated connector currents do not sum to the load")
    return {"breaker_land_to_mated_positive_mV": -1000*volts[sink], "supply_contacts_A": amps, "residual_A": residual}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    extract = sub.add_parser("extract")
    extract.add_argument("board", type=Path)
    solve = sub.add_parser("solve")
    solve.add_argument("geometry", type=Path)
    solve.add_argument("--load", type=float, required=True)
    solve.add_argument("--temperature", type=float, default=85)
    solve.add_argument("--pitch", type=float, default=.025, help="Grid pitch in mm")
    solve.add_argument("--contact", choices=["J1.9"], help="One core contact on the pinned CoB")
    for command in (extract, solve):
        command.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "extract":
        import wx
        wx.Log.EnableLogging(False)
        app = wx.App(False)
        result = copper_shapes(args.board)
    else:
        if not (args.load > 0 and .005 <= args.pitch <= .1 and -40 <= args.temperature <= 125):
            parser.error("Positive load, 0.005–0.1 mm pitch and -40–125 C temperature required")
        data = json.loads(args.geometry.read_text())
        if digest(Path(data["board"])) != data["board_sha256"]:
            raise ValueError("The board changed after copper extraction")
        result = {rail: solve_rail(data, rail, args.pitch, args.temperature, args.load, args.contact) for rail in RAILS}
        result.update(board_sha256=data["board_sha256"], geometry_sha256=digest(args.geometry),
                      load_A=args.load, grid_mm=args.pitch, temperature_C=args.temperature,
                      via_plating_mm=.020, contact_ohm=.090, selected_contact=args.contact)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
