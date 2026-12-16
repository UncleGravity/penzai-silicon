"""Check the pinned shuttle tools, actual Magic execution and GF180 special layers."""

import argparse
import hashlib
import json
import subprocess
from importlib.metadata import version
from pathlib import Path

from klayout import db

PRECHECK = "f4fd988132611075e1ddb874bc0feefbf37a0baf"  # 1.8.3
PDK = "18519922fbe66f4bb44388c662ab9bb1daa19f53"
LIBRELANE = "3.1.0rc1"
# A diagnostic copy with the upstream bond-pad fix has the same nodeinfo.
# Only the untouched shuttle rules may supply the official precheck.
SHUTTLE_MAGIC = {
    "gf180mcuD-cifout.tech": "03a7ac25a32482b8a8de9a7daff21013a1e4b90dd1b105ee25ce880986bf2738",
    "gf180mcuD-drc.tech": "76768e90b1f6a8d1c6030f000d9d30f7e58de2f4e6df9af528ef0f37d05bd4a1",
}


def pdk_revision(root: Path):
    for name, expected in SHUTTLE_MAGIC.items():
        deck = root / "gf180mcuD/libs.tech/magic" / name
        if hashlib.sha256(deck.read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Expected the unmodified wafer.space Magic deck in {deck}")
    node = json.loads((root / "gf180mcuD/.config/nodeinfo.json").read_text())
    return node["commit"]["open_pdks"]


def inputs(script: Path, root: Path):
    script = script.resolve(strict=True)
    git = ["git", "-C", script.parent]
    rev = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output([*git, "status", "--porcelain"])
    if rev != PRECHECK or script.name != "precheck.py" or dirty:
        raise SystemExit("Expected a clean wafer.space precheck 1.8.3 checkout")
    if pdk_revision(root) != PDK or version("librelane") != LIBRELANE:
        raise SystemExit(f"Expected GF180 PDK {PDK[:8]} and LibreLane {LIBRELANE}")


def verify_id(layout, die_id):
    """Read the actual stamp geometry, independently of the filename and log."""
    import qrcode

    if len(die_id) != 8:
        raise SystemExit("Expected an eight-character wafer.space ID")
    qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_H, border=0)
    qr.add_data(die_id)
    qr.make(fit=False)
    pitch = round(6.8 / layout.dbu)
    # Precheck uses octagons with each corner clipped at 20% of the pitch.
    c = pitch // 5
    pixel = db.Polygon([db.Point(x * c, y * c) for x, y in
                        [(0, 1), (0, 4), (1, 5), (4, 5), (5, 4), (5, 1), (4, 0), (1, 0)]])
    expected = db.Region()
    for y, row in enumerate(qr.get_matrix()):
        for x, dark in enumerate(row):
            if dark:
                expected.insert(pixel.moved(x * pitch, (20 - y) * pitch))
    font = db.TextGenerator.default_generator()
    for metal in (34, 36, 42, 46, 81):
        layer = layout.find_layer(metal, 0)
        if layer is None:
            raise SystemExit(f"Missing ID metal {metal}/0")
        for name, text in (("shuttle", die_id[:4]), ("project", die_id[4:])):
            cell = layout.cell(f"gf180mcu_ws_ip__{name}_id")
            actual = db.Region(cell.begin_shapes_rec(layer))
            if not (actual ^ font.text(text, layout.dbu, 85)).is_empty():
                raise SystemExit(f"Incorrect {name} ID on {metal}/0")
        cell = layout.cell("gf180mcu_ws_ip__qrcode_id")
        tiles = db.Region(cell.begin_shapes_rec(layer))
        if not (tiles ^ expected).is_empty():
            raise SystemExit(f"Incorrect QR pattern on {metal}/0")
    print(f"Verified {die_id} text and QR pattern on all five metals.")


def compare_stamp(layout, source):
    """Allow the pinned mask mapping and three ID cells to change in a CoB export."""
    # read_layout.py writes dummy poly and metal on the corresponding
    # manufacturing layers. Apply just that map to the independent input.
    layers = db.LayerMap()
    for index, layer in enumerate((30, 34, 36, 42, 46, 81)):
        # Explicitly merge both inputs as the GDS writer does on round-trip.
        layers.map(db.LayerInfo(layer, 0), index, db.LayerInfo(layer, 0))
        layers.map(db.LayerInfo(layer, 4), index, db.LayerInfo(layer, 0))
    options = db.LoadLayoutOptions()
    options.set_layer_map(layers, True)
    before = db.Layout()
    before.read(str(source), options)
    for name in ("shuttle_id", "project_id", "qrcode_id"):
        old, new = (ly.cell(f"gf180mcu_ws_ip__{name}") for ly in (before, layout))
        if old is None or new is None or old.bbox() != new.bbox():
            raise SystemExit(f"Missing or resized stamp cell {name}")
        old.clear()
        new.clear()
    diff = db.LayoutDiff()
    if before.dbu != layout.dbu or not diff.compare(
        before.top_cell(), layout.top_cell(), db.LayoutDiff.Silent, 0
    ):
        raise SystemExit("Precheck changed geometry outside the three ID cells")
    print("Verified identical hierarchy and geometry outside the IDs after the six fill layer mappings.")


def results(run: Path, gds: Path, die_id: str, source: Path | None = None, *, reviewed=False):
    steps = list(run.glob("[0-9][0-9]-*/state_out.json"))
    if len(steps) != 17:
        raise SystemExit("Incomplete 1.8.3 precheck")
    resolved = json.loads((run / "resolved.json").read_text())
    if (resolved["meta"]["librelane_version"] != LIBRELANE
            or pdk_revision(Path(resolved["PDK_ROOT"])) != PDK
            or resolved["WS_ID"] != die_id or resolved["WS_SLOT"] != "1x0p5" or not resolved["WS_COB"]):
        raise SystemExit("Unexpected toolchain, die ID or slot in the saved precheck")
    metrics = json.loads((run / "17-klayout-writelayout/state_out.json").read_text())["metrics"]
    expected_magic = 0
    if reviewed:
        record = json.loads((Path(__file__).resolve().parents[4] / "releases/gf180mcu/manifest.json").read_text())
        report = run / "13-magic-drc/reports/drc.magic.rpt"
        if (die_id != record["manufacturing_id"] or source is None
                or hashlib.sha256(source.read_bytes()).hexdigest() != record["input_gds_sha256"]
                or hashlib.sha256(report.read_bytes()).hexdigest() != record["precheck"]["stock_magic_report_sha256"]):
            raise SystemExit("The reviewed bond-pad exception does not cover this layout or Magic report")
        expected_magic = 28419
        print("Reviewed MSLOTMT.1 exception matches the 72 stock bond pads.")
    if metrics.get("magic__drc_error__count") != expected_magic:
        raise SystemExit("Missing or unexpected Magic finding count")
    for name in ("klayout__density_error__count", "klayout__zero_area_polygons__count",
                 "klayout__antenna_error__count", "klayout__drc_error__count"):
        if metrics.get(name) != 0:
            raise SystemExit(f"Missing or nonzero precheck metric {name}")
    # Older Magic builds can report zero violations without loading chip_top.
    log = (run / "13-magic-drc/magic-drc.log").read_text()
    for marker in ('Reading "chip_top".', 'DRC style is now "drc(full)"',
                   f"[INFO] COUNT: {expected_magic}\n", "[INFO] DRC Checking DONE"):
        if marker not in log:
            raise SystemExit(f"Missing Magic evidence {marker!r}. Check the PDK and Magic version.")
    if any(x in log for x in ("contained errors:", "couldn't be read", "Creating new cell",
                              "Don't know how to read GDS-II", "is required by this techfile")):
        raise SystemExit("Magic reported an import or technology error")
    layout = db.Layout()
    layout.read(str(gds))
    top = layout.top_cell()
    if top.name != "chip_top":
        raise SystemExit("Unexpected top cell in the exported GDS")
    verify_id(layout, die_id)
    # Precheck 1.8.3 tests 96/0 twice. generic_layers.rb maps FuseWindow_D
    # to 96/1 and POLYFUSE to 220/0. Include the official checks too.
    guard = (167, 5)
    for layer in [(82, 0), (53, 0), (24, 0), (96, 0), (96, 1), (220, 0), guard]:
        index = layout.find_layer(*layer)
        present = index is not None and not db.Region(top.begin_shapes_rec(index)).is_empty()
        if present != (layer == guard):
            raise SystemExit(f"Unexpected layer occupancy for {layer} in {gds}")
    print("Verified all 17 stages, Magic design loading and special layers.")
    if source:
        compare_stamp(layout, source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inputs", "results"])
    parser.add_argument("paths", type=Path, nargs=2)
    parser.add_argument("--id", help="Expected eight-character ID for the stamped layout")
    parser.add_argument("--source", type=Path, help="Original filled CoB layout before ID insertion")
    parser.add_argument("--reviewed", action="store_true", help="Allow only the exact archived bond-pad report")
    args = parser.parse_args()
    if args.action == "inputs":
        inputs(*args.paths)
    elif args.id:
        results(*args.paths, args.id, args.source, reviewed=args.reviewed)
    else:
        parser.error("results requires --id")
