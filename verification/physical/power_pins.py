"""Group conductor components from the filled GDS without using labels to join disconnected shapes."""

from pathlib import Path
from collections import Counter, defaultdict
import klayout.db as k
import hashlib, json, sys

if not __debug__:
    sys.exit("Validation requires assertions")
gds = Path(sys.argv[1]).resolve(strict=True)
here = Path(sys.argv[2])
here.mkdir(parents=True, exist_ok=False)
metal_low = 1
ly = k.Layout()
ly.read(str(gds))
top = ly.top_cell()
assert top.name == "chip_top"
conductors = [34, 35, 36, 38, 42, 40, 46, 41, 81][2 * (metal_low - 1) :]
l = k.LayoutToNetlist(k.RecursiveShapeIterator(ly, top, []))
l.threads = 2
layers = [l.make_polygon_layer(ly.find_layer(key, 0), f"L{key}") for key in conductors]
for ii, layer in enumerate(layers):
    l.connect(layer)
    if ii:
        l.connect(layers[ii - 1], layer)
print("Starting geometric connectivity extraction", conductors, flush=True)
l.extract_netlist()
print("Done", flush=True)
groups = defaultdict(list)
for s in top.shapes(ly.find_layer(81, 10)).each(k.Shapes.STexts):
    label = s.text.string
    if label not in ("DVSS", "DVDD", "VSS", "VDD"):
        continue
    pt = k.Point(s.text.trans.disp)
    net = l.probe_net(layers[-1], pt)
    assert net is not None
    groups[label].append([str(pt), net.circuit().name, net.cluster_id])
assert {n: len(v) for n, v in groups.items()} == {
    "DVSS": 5,
    "DVDD": 5,
    "VSS": 3,
    "VDD": 3,
}
components = {n: {(circ, id) for pos, circ, id in v} for n, v in groups.items()}
print("Components", components, flush=True)
assert all(len(v) == 1 for v in components.values())
assert len(set.union(*components.values())) == 4
assert all(circ == "chip_top" for v in components.values() for circ, idx in v)
report = {
    "sha256": hashlib.sha256(gds.read_bytes()).hexdigest(),
    "kdb": k.__version__,
    "conductors": conductors,
    "layers": f"M{metal_low} to M5",
    "method": "No label connection, no global nets. Probe M5 at all 16 labels after extracting drawn conductor polygons and vias.",
    "groups": groups,
}
(here / f"rail-groups-M{metal_low}.json").write_text(
    json.dumps(report, indent=2) + "\n"
)

parents = Counter()
markers = defaultdict(k.Region)
counts = Counter()
labels_by_cell = {}
for inst in top.each_inst():
    c = inst.cell
    if not c.name.startswith(
        ("gf180mcu_as_sc_mcu7t3v3__", "gf180mcu_ocd_io__", "gf180mcu_ocd_ip_sram__")
    ):
        continue
    if c.name not in labels_by_cell:
        labels_by_cell[c.name] = []
        for ix in range(5):
            layer = ly.find_layer(conductors[ix * 2], 10)
            if layer is None:
                continue
            for text in c.shapes(layer).each(k.Shapes.STexts):
                name = text.text.string
                if name in groups:
                    labels_by_cell[c.name].append(
                        (ix, name, k.Point(text.text.trans.disp))
                    )
    count_type = c.name.split("__")[0]
    for transform in inst.cell_inst.each_trans():
        if labels_by_cell[c.name]:
            parents[count_type] += 1
        for ix, name, pt in labels_by_cell[c.name]:
            dest = transform * pt
            markers[ix, name].insert(
                k.Box(dest.x - 1, dest.y - 1, dest.x + 1, dest.y + 1)
            )
            counts[count_type, ix, name] += 1
print("Instances with rail labels", parents, "label counts", counts, flush=True)
assert parents["gf180mcu_ocd_ip_sram"] == 16
errors = {}
for (ix, name), points in sorted(markers.items(), reverse=True):
    pos = groups[name][0][0]
    net = l.probe_net(layers[-1], k.Point(*map(int, pos.split(","))))
    geo = l.shapes_of_net(net, layers[2 * ix], True)
    missing = points.not_interacting(geo)
    print(
        "M",
        ix + 1,
        name,
        points.count(),
        "access points, unmatched",
        missing.count(),
        flush=True,
    )
    if not missing.is_empty():
        errors[f"M{ix + 1}_{name}"] = {
            "misses": missing.count(),
            "samples": str(missing)[:600],
        }
summary = dict(
    rail_group_topology=report,
    pin_occurrences=sum(counts.values()),
    instances=parents,
    labels={f"{inst}_M{ix + 1}_{rail}": n for (inst, ix, rail), n in counts.items()},
    unconnected=errors,
)
(here / "power-pins.json").write_text(json.dumps(summary, indent=2) + "\n")
assert not errors
