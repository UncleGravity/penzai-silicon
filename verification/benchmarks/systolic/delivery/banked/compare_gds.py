# SPDX-License-Identifier: Apache-2.0
"""Check the equal-area rail strips, then compare the remaining GDS hierarchy exactly."""

import sys
import xml.etree.ElementTree as ET
from collections import Counter

import klayout.db as kdb

PREFIX = "gf180mcu_as_sc_mcu7t3v3__fillcap_"


def check_master(ly, cell, w):
    width = 560 * w

    def layer(n, d=0):
        return kdb.Region(cell.begin_shapes_rec(ly.layer(n, d)))

    rails = kdb.Region(kdb.Box(0, -300, width, 300)) + kdb.Region(kdb.Box(0, 3620, width, 4220))
    assert (rails ^ layer(34, 10)).is_empty() and (rails - layer(34)).is_empty()
    labels = {
        s.text.string: s.text.trans.disp.y
        for s in cell.shapes(ly.layer(34, 10)).each()
        if s.is_text()
    }
    assert labels == {"VDD": 3920, "VSS": 0}
    # Master boundaries and extended N/P wells + implants must join continuously.
    for n, pad, y1, y2 in [
        (0, 0, 0, 3920),
        (21, 430, 1770, 4350),
        (204, 430, -430, 1770),
        (31, 80, 1770, 4150),
        (32, 80, -230, 1770),
    ]:
        expected = kdb.Region(kdb.Box(-pad, y1, width + pad, y2))
        assert (expected ^ layer(n)).is_empty(), (cell.name, n)


def markers(report):
    root = ET.parse(report).getroot()
    active = {c.findtext("name") for c in root.findall("./categories/category")}
    assert {"DF.10", "CO.6", "M1.1", "PL.1_LV", "V1.1", "DCF.1a"} <= active
    items = Counter()
    for item in root.findall("./items/item"):
        rule = item.findtext("category").strip("'")
        values = tuple(v.text for v in item.findall("./values/value"))
        items[(rule, item.findtext("cell"), values)] += int(item.findtext("multiplicity"))
    print(
        report,
        len(active),
        "categories",
        sum(items.values()),
        "markers",
        sorted({k[0] for k in items}),
    )
    return active, items


def strip(gds):
    ly = kdb.Layout()
    ly.read(gds)
    assert ly.dbu == 0.001
    top = ly.top_cell()
    assert top.name == "chip_top"
    widths = {}
    count = Counter()
    strips = set()
    for cell in ly.each_cell():
        if cell.name.startswith(PREFIX):
            w = int(cell.name[len(PREFIX) :])
            assert w in (4, 8, 16)
            check_master(ly, cell, w)
            widths[cell.cell_index()] = w
    for inst in top.each_inst():
        if inst.cell_index not in widths:
            continue
        w = widths[inst.cell_index]
        assert not inst.is_regular_array() and not inst.is_complex() and inst.trans.angle == 0
        pt = inst.trans.disp
        for i in range(w // 4):
            key = (pt.x + i * 2240, pt.y, inst.trans.is_mirror())
            assert key not in strips
            strips.add(key)
        count[w] += 1
    ly.delete_cells(list(widths))
    print(gds, dict(count), len(strips), top.child_instances())
    return ly, count, strips


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    if len(sys.argv) not in (3, 5):
        raise SystemExit("mixed.gds small.gds [mixed.lyrdb small.lyrdb]")
    a, b = map(strip, sys.argv[1:3])
    assert set(a[1]) == {4, 8, 16} and set(b[1]) == {4}
    assert a[2] == b[2] and a[2]
    assert kdb.LayoutDiff().compare(a[0].top_cell(), b[0].top_cell(), 0, 0)
    print("All other instances, hierarchy, shapes and texts match.")
    if len(sys.argv) == 5:
        x, y = map(markers, sys.argv[3:])
        assert x == y, "Rule coverage or marker geometry differs"
        print("Same checked categories and marker geometry, including pre-fill density markers.")
