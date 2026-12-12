"""Check GDS evidence for the reused I/O network and the actual M1 rail bottlenecks."""

import argparse
import hashlib
import json

import klayout.db as k
from core import GDS, LAYOUT, OUT, PDK, digest, read, write


def load(path):
    view = k.Layout()
    view.read(str(path))
    assert view.dbu == 0.001 and view.top_cell().name == "chip_top"
    return view


def io_cells(view):
    return sorted(
        (i.cell.name, str(i.trans))
        for i in view.top_cell().each_inst()
        if i.cell.name.startswith("gf180mcu_ocd_io__")
    )


def compare():
    design = load(GDS)
    candidate = PDK / "libs.ref/gf180mcu_ocd_io/gds/gf180mcu_ocd_io.gds"
    old = k.Layout()
    old.read(str(candidate))
    assert old.dbu == design.dbu
    pads = io_cells(design)
    assert (
        hashlib.sha256(json.dumps(pads).encode()).hexdigest()
        == "4bb182b295fd5622597b3b6c2778d4b430a4ab645c563234cfd14fd795a39eed"
    )
    count = 0
    for name in sorted({s[0] for s in pads}):
        for n in [34, 35, 36, 38, 42, 40, 46, 41, 81, 37]:

            def region(view, name=name, n=n):
                return k.Region(view.cell(name).begin_shapes_rec(view.layer(n, 0)))

            a = region(design)
            b = region(old)
            assert (a ^ b).is_empty(), (name, n)
            count += not a.is_empty()
    return design, {
        "gds_sha256": digest(GDS),
        "pdk_io_sha256": digest(candidate),
        "def_sha256": digest(LAYOUT / "chip_top.def"),
        "io_instances": len(pads),
        "occupied_io_layers": count,
    }


def crossing(view, item):
    """Check that the winning interval is entirely covered by the M1 rail."""
    y = round(item["y_um"] * 1000)
    x0 = round(item["left_um"] * 1000)
    x1 = round(item["right_um"] * 1000)
    if x1 == x0:
        x1 += 1
    box = k.Box(x0, y - 300, x1, y + 300)
    top = view.top_cell()
    metal = k.Region(top.begin_shapes_rec_overlapping(view.layer(34, 0), box))
    assert (k.Region(box) - metal).is_empty(), box
    return [x0, y - 300, x1, y + 300]


def cell_pins(view, item):
    """Count real contact cuts under the connected M1 power rail at the largest cell load."""
    x, y = (round(p * 1000) for p in item["xy"])
    winners = []
    for inst in view.top_cell().each_inst():
        if not inst.cell.name.startswith("gf180mcu_as_sc_mcu7t3v3__"):
            continue
        if not inst.bbox().contains(k.Point(x, y)):
            continue
        metal = (
            k.Region(inst.cell.begin_shapes_rec(view.layer(34, 0)))
            .transformed(inst.trans)
            .merged()
        )
        cut = k.Region(inst.cell.begin_shapes_rec(view.layer(33, 0))).transformed(
            inst.trans
        )
        for p in metal.each():
            if p.bbox().width() < 0.8 * inst.bbox().width():
                continue
            y0 = p.bbox().center().y
            if abs(y0 - y) > 1300:
                continue
            winners.append(
                (abs(y0 - y), inst.cell.name, int(cut.inside(k.Region(p)).count()))
            )
    if not winners:
        return {"cell": None}
    _, name, n = min(winners)
    return {"cell": name, "connected_poly_or_comp_contacts": n}


def upper(view, name, item):
    """Spot-check each winning graph edge against the physical conductor."""
    metal = [34, 36, 42, 46, 81]
    via = [35, 38, 40, 41]
    idx = int(name[-1]) - 1
    x, y = (round(q * 1000) for q in item["a"])
    z, t = (round(q * 1000) for q in item["b"])
    u, v = (x + z) // 2, (y + t) // 2
    guess = item["width_um_or_cuts"]

    def region(layer, box):
        seen = view.top_cell().begin_shapes_rec_overlapping(view.layer(layer, 0), box)
        return k.Region(seen).merged() & k.Region(box)

    if name.startswith("M"):
        # Midpoint slice normal to the major axis. Never credit extra width.
        box = (
            k.Box(u, v - 28000, u + 1, v + 28000)
            if abs(x - z) > abs(y - t)
            else k.Box(u - 28000, v, u + 28000, v + 1)
        )
        (width,) = [
            p.area() / 1000
            for p in region(metal[idx], box).each()
            if p.bbox().contains(k.Point(u, v))
        ]
        return {
            "midpoint_um": width,
            "graph_um": guess,
            "fraction85": item["fraction85"] * guess / min(guess, width),
        }
    # OpenROAD splits a physical array into several graph groups, each
    # representing a subset of the cuts. Check availability, never add cuts.
    box = k.Box(u - 28000, v - 28000, u + 28000, v + 28000)
    overlap = region(metal[idx], box) & region(metal[idx + 1], box)
    cuts = region(via[idx], box)
    sites = []
    for poly in overlap.each():
        q = poly.bbox()
        dist = (
            max(0, q.left - u, u - q.right) ** 2 + max(0, q.bottom - v, v - q.top) ** 2
        ) ** 0.5 / 1000
        count = int(cuts.inside(k.Region(poly)).count())
        if count:
            sites.append((dist, count))
    distance, count = min(sites)
    return {
        "nearby_array_cuts": count,
        "offset_um": distance,
        "graph_cuts": int(guess),
        "fraction85": item["fraction85"] * guess / min(guess, count),
    }


def main(cases, variants):
    chip, meta = compare()
    out = {}
    for case in cases:
        for variant in variants:
            for rail in ["VDD", "VSS"]:
                d = read(OUT / case / variant / f"{rail}-rows.json")
                key = f"{case}/{variant}/{rail}"
                groups = read(OUT / case / variant / f"{rail}-em.json")["groups"]
                out[key] = {
                    "upper": {
                        name: upper(chip, name, g["top"][0])
                        for name, g in groups.items()
                        if name != "M1"
                    },
                    "rail_box_nm": crossing(chip, d["cut"]),
                    "tap": cell_pins(chip, d["cell"]),
                }
                print(key, out[key], flush=True)
    write(OUT / "physical.json", dict(**meta, checks=out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cases", nargs="+")
    ap.add_argument(
        "--variants", nargs="+", default=["measured-2", "measured-0", "dc100"]
    )
    a = ap.parse_args()
    main(a.cases, a.variants)
