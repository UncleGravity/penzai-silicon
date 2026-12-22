"""Build the pinless Shohin seal on the 143.25 µm shuttle logo footprint."""
from pathlib import Path

from klayout import db

# Use the header mark's 36-unit grid. GDS coordinates are in nm, with Y up.
SIZE = 143_250
PITCH = 3_700
INSET = (SIZE - 34 * PITCH) // 2


def polygon(*points):
    vertices = [
        db.Point(INSET + round((x - 1) * PITCH), SIZE - INSET - round((y - 1) * PITCH))
        for x, y in points
    ]
    return db.Region(db.Polygon(vertices))


def rect(x, y, w, h):
    return polygon((x, y), (x + w, y), (x + w, y + h), (x, y + h))


def artwork():
    frame = polygon((1, 1), (35, 1), (35, 30), (30, 35), (1, 35))
    frame -= polygon((5, 5), (5, 31), (30, 31), (31, 30), (31, 5))

    # SHO / HIN
    frame += polygon(
        (13, 7), (7, 7), (7, 12), (11, 12), (11, 14), (7, 14),
        (7, 16), (13, 16), (13, 10), (9, 10), (9, 9), (13, 9),
    )
    for x, y in ((15, 7), (7, 20)):
        frame += rect(x, y, 2, 9) + rect(x + 4, y, 2, 9) + rect(x + 2, y + 3, 2, 2)
    frame += rect(23, 7, 6, 9) - rect(25, 9, 2, 5)
    frame += rect(15, 20, 6, 2) + rect(17, 22, 2, 5) + rect(15, 27, 6, 2)

    # Approximate the N's 2:1 slope using eight 0.925 µm steps.
    frame += rect(23, 20, 2, 9) + rect(27, 20, 2, 9)
    for i in range(8):
        frame += rect(25 + i / 4, 20.25 + i / 2, 0.25, 5)
    return frame.merged()


def main():
    seal = artwork()
    assert seal.count() == 7
    assert seal.bbox() == db.Box(INSET, INSET, SIZE - INSET, SIZE - INSET)
    assert seal.grid_check(5, 5).is_empty()
    assert seal.width_check(440).is_empty()
    assert seal.space_check(600).is_empty()
    for edge in seal.edges().each():
        assert edge.dx() == 0 or edge.dy() == 0 or abs(edge.dx()) == abs(edge.dy())

    layout = db.Layout()
    layout.dbu = 0.001
    cell = layout.create_cell("gf180mcu_ws_ip__logo")
    for metal in (34, 36, 42, 46, 81):
        cell.shapes(layout.layer(metal, 0)).insert(seal)
    for layer, datatype in ((0, 0), (152, 5)):
        cell.shapes(layout.layer(layer, datatype)).insert(db.Box(0, 0, SIZE, SIZE))

    options = db.SaveLayoutOptions()
    options.gds2_write_timestamps = False
    output = Path(__file__).resolve().parents[1] / "gds/shohin-seal.gds"
    layout.write(str(output), options)


if __name__ == "__main__":
    main()
