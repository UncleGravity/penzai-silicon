"""Export the reviewed Shohin P4 package locally. Run via make pcb-order."""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from hardware.boards.shohin.revision import check_inputs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BOARD = ROOT / "hardware/boards/shohin"
PCB = BOARD / "shohin.kicad_pcb"
DEST = ROOT / "build/boards/shohin/order"
HAND = {"J3", "J4", "J5", "J6", "J7"}
LAYERS = (
    "F.Cu,In1.Cu,In2.Cu,In3.Cu,In4.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
)


def require(ok, what):
    if not ok:
        raise ValueError(what)


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def assembly(bom, native, dest, hand):
    positions = {row["Ref"]: row for row in native}
    require(len(native) == len(positions) == 281, "Expected 281 distinct placements")
    factory, manual, parts = [], [], {}
    for row in bom:
        refs = row["Designator"].split(",")
        require(len(refs) == int(row["Quantity"]), f"Wrong quantity for {refs}")
        code = row["LCSC"]
        require(re.fullmatch(r"C[0-9]+", code) and row["MPN"], f"Part ID for {refs}")
        package = row["Footprint"].split(":")[-1]
        for ref in refs:
            require(ref in positions and ref not in parts, f"Unknown or duplicate {ref}")
            parts[ref] = row
            p = positions[ref]
            require(
                row["Assembly"] == ("Hand fit" if ref in HAND else "JLCPCB"),
                f"Review assembly method for {ref}",
            )
            require(
                (p["Val"], p["Package"], p["Side"]) == (row["Value"], package, "top"),
                f"Placement / part mismatch at {ref}",
            )
        if "U11" in refs:
            require(
                refs == ["U11"] and (row["MPN"], code) == ("TLV9022DR", "C2871718"),
                "Review U11 protection comparator",
            )
        if set(refs) <= hand:
            manual.append([row[k] for k in ("Designator", "Quantity", "Manufacturer", "MPN", "Value")])
        else:
            factory.append([row["Value"], row["Designator"], package, code, row["MPN"], len(refs)])

    require(parts.keys() == positions.keys() and hand <= parts.keys(), "Missing BOM references")
    require(len(factory) == len({r[3] for r in factory}) == 71 - ("U11" in hand), "Wrong factory code count")
    write_csv(dest / "hand-fit.csv", ["Designator", "Per board", "Manufacturer", "MPN", "Item"], manual)
    write_csv(
        dest / "shohin-bom.csv",
        ["Comment", "Designator", "Footprint", "LCSC Part #", "MPN", "Quantity"],
        factory,
    )
    cpl = [[r, p["PosX"], p["PosY"], p["Rot"], "Top"] for r, p in positions.items() if r not in hand]
    write_csv(dest / "shohin-cpl.csv", ["Designator", "Mid X", "Mid Y", "Rotation", "Layer"], cpl)
    return positions, parts


def pad_centers(copper):
    # KiCad X2 pad attributes from the verified plot. These are pad locations,
    # independent of the potentially offset footprint origins in the CPL.
    pins = {}
    for ref, pin, x, y in re.findall(
        r"^%TO\.P,([A-Z]+\d+),(\w+)[^\n]*\n(?:%TO\.N,[^\n]*\n)?X(\d+)Y(-\d+)D03\*",
        copper,
        re.MULTILINE,
    ):
        pins.setdefault(ref, {})[pin] = (int(x) / 1e6, int(y) / 1e6)
    return pins


def orientation(copper, positions, parts, dest):
    pins = pad_centers(copper)
    rows = []
    for ref, pos in positions.items():
        if ref.startswith(("R", "C")):
            continue
        selected = {"J2": ["A1"], "D6": ["1", "3"]}.get(ref, ["1"])
        for pin in selected:
            x, y = pins[ref][pin]
            xs, ys = zip(*pins[ref].values())
            dx, dy = x - (max(xs) + min(xs)) / 2, y - (max(ys) + min(ys)) / 2
            direction = "N" if dy > 0.01 else "S" if dy < -0.01 else ""
            direction += "E" if dx > 0.01 else "W" if dx < -0.01 else ""
            rows.append([ref, parts[ref]["MPN"], pos["Rot"], pin, direction, x, y])
    write_csv(
        dest / "orientation.csv",
        ["Ref", "MPN", "KiCad CCW deg", "Pad", "Direction from pad array center", "Pad X mm", "Pad Y mm"],
        rows,
    )


def normalized(path):
    # Remove just KiCad's generated timestamps. Preserve all commands, X2
    # attributes, drill records and software versions from the reviewed set.
    prefixes = (
        b"%TF.CreationDate,",
        b"G04 Created by KiCad ",
        b"; #@! TF.CreationDate,",
        b"; DRILL file KiCad ",
    )
    return b"\n".join(line for line in path.read_bytes().splitlines() if not line.startswith(prefixes))


def profile(p):
    return b"\n".join(
        line
        for line in normalized(p).splitlines()
        if line.startswith((b"X", b"Y", b"G0", b"G75", b"%FS", b"%MO")) and not line.startswith(b"G04")
    )


def stack(raw):
    job = json.loads((raw / "shohin-job.gbrjob").read_text())
    spec = job["GeneralSpecs"]

    def thickness(kind):
        return [l["Thickness"] for l in job["MaterialStackup"] if l["Type"] == kind]

    require(
        (spec["LayerNumber"], spec["BoardThickness"], spec["Finish"]) == (6, 1.6, "ENIG")
        and thickness("Copper") == [0.035, 0.0152, 0.0152, 0.0152, 0.0152, 0.035]
        and thickness("Dielectric") == [0.0764, 0.075, 0.2104, 0.7, 0.2104, 0.075, 0.0764],
        "Check JLC06161H-1080C stack",
    )
    # Distances in this screen use the reviewed 100 mm profile and its plot origin.
    outline = profile(raw / "shohin-Edge_Cuts.gm1")
    require(
        hashlib.sha256(outline).hexdigest()
        == "0f54952fa904868c22f12b845c9d0c70442e09e8d489ae3999fb7170b48b346e",
        "Review updated profile before measuring clearances",
    )
    return job


def suppress_u11(paste):
    # One complete X2 attribute block. Keep the preceding aperture selection
    # for following components. The checked 4.6 coordinates are in nm.
    block = re.compile(rb"^%TO\.C,U11\*%\n((?:X\d+Y-\d+D03\*\n){8})%TD\*%\n", re.MULTILINE)
    matches = block.findall(paste)
    expected = {
        f"X{x}Y-{y}D03*".encode()
        for x in (55525000, 60475000)
        for y in (70095000, 71365000, 72635000, 73905000)
    }
    require(
        len(matches) == 1 and set(matches[0].splitlines()) == expected,
        "Cannot isolate exactly U11's eight stencil openings",
    )
    return block.sub(b"", paste)


def preflight(raw, dest, hand_u11):
    """Compare every plot, drill and native placement to the reviewed P4 export."""
    check_inputs()
    manifest = (HERE / "reviewed.sha256").read_text().splitlines()
    expected = {name: sha for sha, name in (s.split("  ", 1) for s in manifest)}
    paths = {p.name: p for p in raw.iterdir() if p.suffix != ".gbrjob"}
    require(paths.keys() == expected.keys() and len(paths) == 16, "Unexpected CAM or position file set")
    data = {name: normalized(path) for name, path in sorted(paths.items())}
    changed = [name for name, b in data.items() if hashlib.sha256(b).hexdigest() != expected[name]]
    require(not changed, f"Changed since KiCad 10.0.7 P4 review, inspect before release: {changed}")

    job = stack(raw)
    hand = HAND | {"U11"} if hand_u11 else HAND
    positions, parts = assembly(read_csv(BOARD / "bom.csv"), read_csv(paths["positions.csv"]), dest, hand)
    data.pop("positions.csv")
    orientation(next(raw.glob("*.gtl")).read_text(), positions, parts, dest)

    top = "shohin-F_Paste.gtp"
    if hand_u11:
        data[top] = suppress_u11(data[top])
    paste = data[top].decode()
    refs = set(re.findall(r"%TO\.C,(\w+)\*%", paste))
    bom = [r for row in read_csv(dest / "shohin-bom.csv") for r in row["Designator"].split(",")]
    cpl = [r["Designator"] for r in read_csv(dest / "shohin-cpl.csv")]
    require(
        set(bom) == set(cpl) == refs == parts.keys() - hand
        and len(bom) == len(cpl) == len(parts) - len(hand),
        "BOM / CPL / paste discrepancy",
    )
    flashes = re.findall(r"^X\d+Y-\d+D03\*", paste, re.MULTILINE)
    windows = 995 if hand_u11 else 1003
    require(len(flashes) == windows + 4 and len(set(flashes)) == windows, "Review J2 shared apertures")
    pth = data["shohin-PTH.drl"]
    npth = data["shohin-NPTH.drl"]
    require(
        (pth.count(b"\nX"), pth.count(b"G85"), npth.count(b"\nX")) == (679, 4, 8),
        "Review plated, slotted and unplated holes",
    )

    with ZipFile(dest / "shohin-fab.zip", "w") as archive:
        for name, plot in data.items():
            archive.writestr(ZipInfo(name.replace(" ", "_")), plot + b"\n", compress_type=ZIP_DEFLATED)
    report = {
        "kicad": job["Header"]["GenerationSoftware"]["Version"],
        "inputs_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (PCB, BOARD / "bom.csv", HERE / "reviewed.sha256")
        },
        "reviewed_native_files_matched": len(paths),
        "paste_omitted": {"U11": 8} if hand_u11 else {},
        "factory_top": len(cpl),
        "factory_codes": len(read_csv(dest / "shohin-bom.csv")),
        "hand_fit": sorted(hand),
        "paste_windows": len(set(flashes)),
        "plated_including_slots": pth.count(b"\nX"),
        "slots": pth.count(b"G85"),
        "unplated": npth.count(b"\nX"),
        "supplier_review": "required — see REVIEW.md",
    }
    (dest / "preflight.json").write_text(json.dumps(report, indent=2) + "\n")
    review = (HERE / "REVIEW.md.in").read_text().format(**report)
    heading = "Hand-fit U11" if hand_u11 else "Factory-fit U11"
    if hand_u11:
        review = (
            "**U11 is factory DNP only. Fit before power.** Tell the assembler to keep "
            "all eight U11 apertures blocked, as supplied. Confirm the stencil preview "
            "shows no paste there. Retain the copper and mask openings. Return unpowered.\n\n"
            "Hand-solder one Texas Instruments TLV9022DR (SOIC-8, 1.27 mm pitch) "
            "at X 58, Y −72 mm, pin 1 northwest. Inspect all joints before "
            "connecting USB or the host. Both rail-tracking trips rely on this part.\n\n"
        ) + review
    (dest / "REVIEW.md").write_text("# Shohin P4 · " + heading + "\n\n" + review)
    checks = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(dest.iterdir())]
    (dest / "SHA256SUMS").write_text("".join(checks))


def native(raw, board=BOARD):
    """Keep KiCad's local project state out of the source tree."""
    raw.mkdir()
    for source in (board / PCB.name, board / "shohin.kicad_pro"):
        shutil.copyfile(source, raw.parent / source.name)
    cli = os.environ.get("KICAD_CLI", "kicad-cli")
    for options, output in [
        (f"gerbers --layers {LAYERS} --check-zones --use-drill-file-origin", str(raw) + "/"),
        (
            "drill --format excellon --excellon-units mm --drill-origin plot --excellon-separate-th",
            str(raw) + "/",
        ),
        (
            "pos --format csv --units mm --side both --use-drill-file-origin --exclude-dnp",
            raw / "positions.csv",
        ),
    ]:
        args = [cli, "pcb", "export", *options.split(), "-o", output, raw.parent / PCB.name]
        subprocess.run(args, check=True, timeout=300)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hand-fit-u11",
        action="store_true",
        help="Omit U11 from factory BOM, placements and paste. Fit before power.",
    )
    hand_u11 = parser.parse_args().hand_fit_u11
    dest = DEST.with_name("order-hand-fit-u11") if hand_u11 else DEST
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as scratch:
        raw, stage, old = (Path(scratch) / name for name in ("raw", "package", "previous"))
        stage.mkdir()
        native(raw)
        preflight(raw, stage, hand_u11)
        if dest.exists():
            require(
                not dest.is_symlink()
                and {p.name for p in dest.iterdir()} == {p.name for p in stage.iterdir()}
                and all(p.is_file() for p in dest.iterdir()),
                f"Unexpected contents in {dest}",
            )
            dest.rename(old)
        try:
            stage.rename(dest)
        except OSError:
            if old.exists():
                old.rename(dest)
            raise
    count = "275 top, 6 hand fit (U11 required before power)" if hand_u11 else "276 top, 5 hand fit"
    print(f"{dest} — {count}. Review supplier exceptions before order.")


if __name__ == "__main__":
    main()
