"""Check the two solder-mask plots against the Excellon via drills. CAM Y is negative."""

import hashlib
import re

from shapely import Point, Polygon, STRtree
from shapely.affinity import scale

from .export import require


def plated_vias(text, board):
    """Use the ViaDrill tool, never component drills or slots."""
    require(
        "METRIC" in text and "\nG90\n" in text and text.strip().endswith("M30"),
        "Expected absolute metric Excellon",
    )
    tools = re.findall(r"^; #@! TA.AperFunction,Plated,PTH,ViaDrill\n(T\d+)C([\d.]+)$", text, re.MULTILINE)
    require(len(tools) == 1 and float(tools[0][1]) == 0.25, "Expected a single 0.25 mm via tool")
    tool, dia = tools[0]
    points, current = [], None
    for line in text.splitlines():
        if re.fullmatch(r"T\d+|M30", line):
            current = line
        elif current == tool:
            match = re.fullmatch(r"X([-\d.]+)Y([-\d.]+)", line)
            require(match, "Unexpected via drill statement: " + line)
            points.append(Point(*map(float, match.groups())))
    vias = re.findall(r"\(via\s+\(at ([-\d.]+) ([-\d.]+)\)\s+\(size [\d.]+\)\s+\(drill ([\d.]+)\)", board)
    require(len(points) == len(vias) == board.count("\n\t(via\n") and len(points) > 0, "Via count mismatch")
    tree = STRtree(points)
    used = set()
    for x, y, d in vias:
        pos = Point(float(x) - 50, 50 - float(y))
        i = tree.nearest(pos)
        require(
            float(d) == float(dia) and i not in used and pos.distance(points[i]) < 0.00071,
            f"Via mismatch between PCB and drill file at {x}, {y}",
        )
        used.add(i)
    return points, float(dia) / 2


def read_mask(text, side):
    """The Shohin mask job writes one closed dark region per opening."""
    for command in (
        "%FSLAX46Y46*%",
        "%MOMM*%",
        "%LPD*%",
        "%TF.FilePolarity,Negative*%",
        f"%TF.FileFunction,Soldermask,{side}*%",
        "M02*",
    ):
        require(command in text, "Missing Gerber setting: " + command)
    shapes, ring = [], None
    for line in text.splitlines():
        if line.startswith(("G04 ", "%TF.")) or line in {
            "%FSLAX46Y46*%",
            "%MOMM*%",
            "%LPD*%",
            "G01*",
            "M02*",
        }:
            continue
        if line == "G36*":
            require(ring is None, "Nested region")
            ring = []
        elif line == "G37*":
            require(ring and ring[0] == ring[-1], "Missing or open mask region")
            p = Polygon(ring)
            require(p.is_valid and p.area > 0, "Invalid opening")
            shapes.append(p)
            ring = None
        else:
            m = re.fullmatch(r"X(-?\d+)Y(-?\d+)D0([12])\*", line)
            require(
                m and ring is not None and m[3] == ("1" if ring else "2"), "Unsupported mask command: " + line
            )
            ring.append((int(m[1]) / 1e6, int(m[2]) / 1e6))
    require(ring is None and len(shapes) > 1, "Incomplete Gerber")
    return shapes


def measure(shapes, vias, radius):
    index = STRtree(shapes)
    # Each opening queries its nearest other opening. Overlaps and touching edges give zero.
    ids, distances = index.query_nearest(shapes, exclusive=True, return_distance=True)
    require(len(set(shapes)) == len(shapes), "Duplicate mask opening")
    i = distances.argmin()
    web = distances[i]
    first = shapes[ids[0, i]]
    vi, dist = index.query_nearest(vias, return_distance=True)
    j = dist.argmin()
    gap = dist[j] - radius
    require(web >= 0.15 - 1e-7, f"Mask web below 0.15 mm: {web:.6f}")
    require(gap > 0, f"Via bore reaches mask opening: {gap:.6f}")
    return {
        "openings": len(shapes),
        "minimum_web_mm": round(float(web), 6),
        "web_at_xy_mm": [round(v, 6) for v in first.centroid.coords[0]],
        "minimum_via_drill_edge_to_opening_mm": round(float(gap), 5),
        "via_at_xy_mm": list(vias[vi[0, j]].coords[0]),
    }


def stencil(objects, front, openings):
    """Each stencil flash must land on a pad in a single mask opening."""
    exposed = STRtree([scale(p, yfact=-1, origin=(0, 0)) for p in openings])
    copper = STRtree([g for _, g, k in front if k == "flash"])
    minimum = 1.0
    for _, g, kind in objects:
        ids = exposed.query(g, predicate="intersects")
        require(kind == "flash" and len(ids) == 1, f"Check stencil against mask at {g.centroid}")
        coverage = g.intersection(exposed.geometries[ids[0]]).area / g.area
        # KiCad plots the rounded mask boundary as short straight segments.
        require(
            coverage >= 0.99 and len(copper.query(g, predicate="covered_by")) >= 1,
            f"Paste off pad at {g.centroid}",
        )
        minimum = min(coverage, minimum)
    return round(minimum, 6)


def scan(raw, pcb, paste, front):
    board = (raw.parent / "shohin.kicad_pcb").read_bytes()
    require(board == pcb.read_bytes(), "CAM source PCB differs from design")

    def read(f):
        return (raw / ("shohin-" + f)).read_text()

    vias, radius = plated_vias(read("PTH.drl"), board.decode())
    top = read_mask(read("F_Mask.gts"), "Top")
    bottom = read_mask(read("B_Mask.gbs"), "Bot")
    probes = re.findall(r'\(property "Reference" "(TP\d+)"', board.decode())
    require(
        len(probes) == 14 and len(top) == 1092 + len(probes) and len(bottom) == 100,
        f"Unexpected opening counts, {len(top)} top / {len(bottom)} bottom with {len(probes)} probes",
    )
    return {
        "min_paste_fraction_in_mask": stencil(paste, front, top),
        "pcb": hashlib.sha256(board).hexdigest(),
        "vias": len(vias),
        "top": measure(top, vias, radius),
        "bottom": measure(bottom, vias, radius),
    }
