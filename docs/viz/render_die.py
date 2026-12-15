"""Draw selected layers of the release GDS with KLayout. Needs the klayout package and cwebp."""

from hashlib import sha256
from pathlib import Path
import argparse
import gzip
import json
import subprocess
import tempfile

from klayout import db, lay


def render(source, output):
    layout = db.Layout()
    layout.read(str(source))
    top = layout.top_cell()
    macro = layout.cell("gf180mcu_ocd_ip_sram__sram1024x8m8wm1")
    # Display copies only. Highlight SRAM, then draw chip-level routes over the cells.
    layers = []
    for m, copper, teal in zip((34, 36, 42, 30, 22),
                               (0x302D37, 0x78503D, 0xE8A765, 0xD1985F, 0x22313B),
                               (0x136354, 0x2AA691, 0x157C72, 0x087170, 0x20A9A0)):
        src, dst = layout.layer(m, 0), layout.layer(m, 100)
        for index in (macro.cell_index(), *macro.called_cells()):
            cell = layout.cell(index)
            cell.copy(cell, src, dst)
        layers.extend([(m, 0, copper), (m, 100, teal)])
    for m, color in [(36, 0x62372D), (42, 0xDA914E)]:
        top.copy(top, layout.layer(m, 0), layout.layer(m, 200))
        layers.append((m, 200, color))
    layers.append((37, 0, 0xFFE2A8))  # Bond openings
    view = lay.LayoutView()
    view.show_layout(layout, "", False, False)
    view.max_hier()
    view.set_config("background-color", "#0c1b23")
    view.set_config("grid-visible", "false")
    view.set_config("text-visible", "false")
    for layer, datatype, color in layers:
        props = lay.LayerProperties()
        props.source = f"{layer}/{datatype}@1"
        props.fill_color = props.frame_color = color
        props.dither_pattern = 0
        view.insert_layer(view.end_layers(), props)
    with tempfile.TemporaryDirectory() as tmp:
        png = str(Path(tmp) / "die.png")
        view.save_image_with_options(png, 2360, 1519, 1, 3, 0, top.dbbox())
        subprocess.run(["cwebp", "-quiet", "-q", "92", png, "-o", str(output)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gds", type=Path, help="Path to chip_top.gds.gz")
    source = parser.parse_args().gds
    root = Path(__file__).resolve().parents[2]
    record = json.loads((root / "releases/gf180mcu/manifest.json").read_text())
    if sha256(gzip.decompress(source.read_bytes())).hexdigest() != record["input_gds_sha256"]:
        parser.error("Layout hash differs from the release manifest.")
    render(source, root / "docs/diagrams/shohin.webp")
