"""Read Shohin's KiCad 10 positive, absolute 4.6 metric Gerber copper, in board mm."""

import re
from collections import defaultdict
from pathlib import Path

from shapely import LineString, Point, Polygon, STRtree, box, get_parts, union_all
from shapely.ops import nearest_points

# Only the RoundRect aperture emitted by KiCad is supported.
_ROUND = """4,1,4,$2,$3,$4,$5,$6,$7,$8,$9,$2,$3,0*
1,1,$1+$1,$2,$3*
1,1,$1+$1,$4,$5*
1,1,$1+$1,$6,$7*
1,1,$1+$1,$8,$9*
20,1,$1+$1,$2,$3,$4,$5,0*
20,1,$1+$1,$4,$5,$6,$7,0*
20,1,$1+$1,$6,$7,$8,$9,0*
20,1,$1+$1,$8,$9,$2,$3,0*%"""


def _flash(x, y, kind, v):
    if kind == "C":
        return Point(x, y).buffer(v[0] / 2, quad_segs=48)
    if kind == "RoundRect":
        rect = Polygon([(x + a, y - b) for a, b in zip(v[1:9:2], v[2:9:2])])
        return rect.buffer(v[0], quad_segs=48)
    w, h = v
    if kind == "R":
        return box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
    r = min(w, h) / 2
    dx, dy = w / 2 - r, h / 2 - r
    return LineString([(x - dx, y - dy), (x + dx, y + dy)]).buffer(r, quad_segs=48)


def read(file):
    """Yield (net, polygonal copper, kind) for each flash, wire and filled zone."""
    p = Path(file)
    rows = p.read_text().splitlines()
    required = {"%FSLAX46Y46*%", "%MOMM*%", "%LPD*%", "%TF.FilePolarity,Positive*%"}
    if required.difference(rows) or rows[-1] != "M02*":
        raise ValueError(f"{p.name}: unexpected format or incomplete plot")
    apertures = {}
    net, zone, prev, size = "", None, None, None
    macro = False
    entries = iter(enumerate(rows[:-1], 1))
    for line, row in entries:
        context = f"{p.name}:{line}: {row}"
        if row.startswith("%TF.FilePolarity,") and row not in required:
            raise ValueError(context)
        if (
            row in required
            or row in ("G01*", "%TD.AperFunction*%")
            or row.startswith(("G04 ", "%TF.", "%TA.", "%TO.P,", "%TO.C,"))
        ):
            continue
        if row == "%AMRoundRect*":
            body = []
            for _, part in entries:
                if not part.startswith("0 "):
                    body.append(part)
                if part.endswith("%"):
                    break
            if "\n".join(body) != _ROUND:
                raise ValueError(context)
            macro = True
        elif m := re.fullmatch(r"%ADD(\d+)(C|R|O|RoundRect),([\d.X-]+)\*%", row):
            code, shape, args = m.groups()
            values = list(map(float, args.split("X")))
            if len(values) != {"C": 1, "R": 2, "O": 2, "RoundRect": 10}[shape] or (
                shape == "RoundRect" and (not macro or values[-1] != 0)
            ):
                raise ValueError(context)
            if code in apertures or min(values[:1] if shape == "RoundRect" else values) <= 0:
                raise ValueError(context)
            apertures[code] = shape, values
        elif row == "%TD*%":
            net = ""
        elif row.startswith("%TO.N,") and row.endswith("*%"):
            net = row[6:-2]
        elif row.startswith("D") and row.endswith("*") and row[1:-1] in apertures:
            aperture, size = apertures[row[1:-1]]
        elif row == "G36*" and zone is None:
            zone = []
        elif row == "G37*" and zone and zone[-1] == zone[0]:
            # KiCad opens each hole with an exact retraced edge. Remove those seams.
            g = Polygon(zone).buffer(0)
            if g.is_empty:
                raise ValueError(context)
            yield net, g, "zone"
            zone = None
        elif m := re.fullmatch(r"X(-?\d+)Y(-?\d+)D0([123])\*", row):
            x, y, cmd = map(int, m.groups())
            pt = (x / 1e6, -y / 1e6)
            if zone is not None:
                if cmd != (1 if zone else 2):
                    raise ValueError(context)
                zone.append(pt)
            elif cmd == 3 and size:
                yield net, _flash(*pt, aperture, size), "flash"
            elif cmd == 1 and prev and size and aperture == "C":
                yield (
                    net,
                    LineString([prev, pt]).buffer(size[0] / 2, quad_segs=48),
                    "wire",
                )
            elif cmd != 2:
                raise ValueError(context)
            prev = pt
        else:
            raise ValueError(context)
    if zone is not None:
        raise ValueError(f"{p.name}: unfinished region")


# JLCPCB multilayer trace gap. The post-union same-net test is also applied
# to distinct copper islands, even when vias join them on another layer.
GAP = 0.09


def _notches(g):
    # Close openings narrower than GAP, then rank only pockets large enough to
    # hide a half-gap-square of etch. Tiny wedges occur at normal pad entries.
    # This is an inspection aid, not a manufacturing limit.
    radius = GAP / 2
    closed = g.buffer(radius, quad_segs=12).buffer(-radius, quad_segs=12)
    for pit in get_parts(closed.difference(g)):
        if pit.area >= GAP**2 / 2:
            yield {
                "xy_mm": [round(a, 4) for a in pit.centroid.coords[0]],
                "area_mm2": round(pit.area, 6),
            }


def screen(objects):
    """Require separation after coalescing touching copper of each net."""
    by_net = defaultdict(list)
    for i, (name, geom, _) in enumerate(objects):
        # Two nameless flashes cannot be assumed to be the same circuit.
        by_net[name or f"<unnamed {i}>"].append(geom)
    nets, polys, review = [], [], []
    for name, items in by_net.items():
        for island in get_parts(union_all(items)):
            nets.append(name)
            polys.append(island)
            if not island.equals(island.convex_hull):
                review.extend({"net": name, **pit} for pit in _notches(island))
    if len(polys) < 2:
        raise ValueError("Insufficient copper to check Shohin layer")
    # Search the full local neighborhood. There may be another, closer net
    # between the minimum-spacing same-net features.
    all_min = same_min = None
    tree = STRtree(polys)
    for i, j in zip(*tree.query(polys, predicate="dwithin", distance=0.25)):
        if i >= j:
            continue
        gap = round(polys[i].distance(polys[j]), 6)
        if gap < GAP:
            loc = nearest_points(polys[i], polys[j])[0]
            raise ValueError(f"{nets[i]} / {nets[j]} gap {gap} mm near {loc.x:.4f}, {loc.y:.4f} mm")
        all_min = min(all_min, gap) if all_min is not None else gap
        if nets[i] and nets[i] == nets[j]:
            same_min = min(same_min, gap) if same_min is not None else gap
    return {
        "islands": len(polys),
        "search_radius_mm": 0.25,
        "min_gap_mm": all_min,
        "min_same_net_gap_mm": same_min,
        "review_notches": review,
    }


def check(raw_dir):
    result = {}
    for layer, path in enumerate(sorted(Path(raw_dir).glob("shohin-L*")), 1):
        if (
            layer > 6
            or not path.name.startswith(f"shohin-L{layer} ")
            or f"%TF.FileFunction,Copper,L{layer}," not in path.read_text()
        ):
            raise ValueError(f"Unexpected copper layer {path.name}")
        try:
            result[f"L{layer}"] = screen(read(path))
        except ValueError as e:
            raise ValueError(f"{path.name}: {e}") from e
    if len(result) != 6:
        raise ValueError("Expected six Shohin copper Gerbers")
    return result
