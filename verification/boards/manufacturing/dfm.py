"""Preflight Shohin from temporary KiCad exports. Never create ordering files."""

import hashlib
import itertools
import json
import os
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from shapely import Point, STRtree, get_parts, union_all

from . import cam, mask
from .export import (
    BOARD,
    HAND,
    ROOT,
    assembly,
    native,
    pad_centers,
    read_csv,
    require,
    stack,
)

REPORT = ROOT / "build/boards/shohin/dfm.json"
# Only fabrication rules, severities and net classes. Exclude editor preferences.
RULES = "c16913a61ee724c0a41e04ebdd68c727b4791df12a4488ea8a2b5f6e770b3d65"


def design_checks(folder):
    project = folder / "shohin.kicad_pro"
    cfg = json.loads(project.read_text())
    settings = cfg["board"]["design_settings"]
    levels = settings["rule_severities"]
    reviewed = json.dumps([settings["rules"], levels, cfg["net_settings"]], sort_keys=True)
    require(hashlib.sha256(reviewed.encode()).hexdigest() == RULES, "Review changed project design rules")
    require(
        not settings["drc_exclusions"] and not project.with_suffix(".kicad_dru").exists(),
        "Review custom rules or exclusions",
    )
    # Enable even the normally ignored rules on the disposable copy.
    levels.update({k: "warning" for k, v in levels.items() if v == "ignore"})
    project.write_text(json.dumps(cfg))
    cli = os.environ.get("KICAD_CLI", "kicad-cli")
    subprocess.run(
        [cli, "sch", "erc", "--severity-all", "--exit-code-violations", "-o", "erc.txt", "shohin.kicad_sch"],
        cwd=folder,
        check=True,
    )
    subprocess.run(
        [
            cli,
            "pcb",
            "drc",
            "--refill-zones",
            "--save-board",
            "--schematic-parity",
            "--all-track-errors",
            "--severity-all",
            "--format",
            "json",
            "-o",
            "strict.json",
            "shohin.kicad_pcb",
        ],
        cwd=folder,
        check=True,
    )
    drc = json.loads((folder / "strict.json").read_text())
    require(not drc["ignored_checks"], "Expected full DRC coverage")
    notes = []
    for item in drc["violations"] + drc["unconnected_items"] + drc["schematic_parity"]:
        # KiCad's generic connector filter doesn't include this project footprint.
        require(
            item["type"] == "footprint_filters_mismatch"
            and item["severity"] == "warning"
            and item["items"][0]["description"] == "Footprint J2"
            and item["description"].startswith("Waferspace:USB_C_HRO_TYPE-C-31-M-12 "),
            str(item),
        )
        notes.append(item["description"])
    return notes


def tracks(board):
    """KiCad catches dangling ends. Also reject duplicated or retraced runs."""
    paths = defaultdict(list)
    segments = re.findall(
        r'\n\t\(segment\s+\(start ([-.\d]+) ([-.\d]+)\)\s+\(end ([-.\d]+) ([-.\d]+)\)\s+\(width [.\d]+\)\s+\(layer "([^"]+)"\)',
        board,
    )
    require(
        segments and len(segments) == board.count("\n\t(segment\n") and "\n\t(arc\n" not in board,
        "Unexpected track format",
    )
    for *coords, layer in segments:
        # KiCad rotations introduce up to 2 nm of coordinate noise.
        x, y, a, b = [round(float(v) * 1e5) * 10 for v in coords]
        dx, dy = a - x, b - y
        require(
            (dx or dy) and (not dx or not dy or abs(dx) == abs(dy)), f"Check angle or zero length at {coords}"
        )
        if not dx:
            key, run = ("v", x), (y, b)
        else:
            slope = dy // dx
            key, run = (slope, y - slope * x), (x, a)
        paths[layer, key].append(sorted(run))
    for key, runs in paths.items():
        runs.sort()
        for first, second in itertools.pairwise(runs):
            require(first[1] <= second[0], f"Overlapping tracks {key}: {first} / {second} in nm")
    return len(segments)


def supports(raw, outer):
    """Distances in mm from actual 3.2 mm NPTH drill axes to surface copper."""
    drill = (raw / "shohin-NPTH.drl").read_text()
    tool = re.search(r"^(T\d+)C3\.200$", drill, re.MULTILINE)
    require(tool and "\nMETRIC\n" in drill and "\nG90\n" in drill, "Expected metric M3 clearance holes")
    data = drill.split("\n" + tool[1] + "\n")[-1].split("\nT")[0]
    holes = {(float(x), float(y)) for x, y in re.findall(r"^X([\d.]+)Y-([\d.]+)$", data, re.MULTILINE)}
    centers = [(5, 5), (95, 18), (5, 95), (95, 95)]
    require(holes == set(centers), "Check support positions, drill axes or CAM origin")
    distances = {}
    for i, xy in enumerate(centers, 1):
        p = Point(xy)
        distances[f"H{i}"] = [round(min(p.distance(g) for _, g, _ in layer), 5) for layer in outer]
    return distances


def passives(positions, pins, front):
    # This carrier has a routed 100 mm square outline. Use body dimensions
    # encoded in KiCad's metric package names, including 90-degree rotations.
    clearances, unequal = {}, []
    pours = union_all([g for _, g, k in front if k == "zone"])
    for ref, p in positions.items():
        if not re.fullmatch(r"[RC]\d+", ref):
            continue
        package = re.fullmatch(r"[RC]_\d+_(\d\d)(\d\d)Metric", p["Package"])
        require(package and float(p["Rot"]) % 90 == 0, f"Check passive body {ref}")
        w, h = (int(d) / 10 for d in package.groups())
        if float(p["Rot"]) % 180:
            w, h = h, w
        x, y = float(p["PosX"]), -float(p["PosY"])
        clearances[ref] = round(min(x - w / 2, 100 - x - w / 2, y - h / 2, 100 - y - h / 2), 5)
        require(set(pins[ref]) == {"1", "2"}, f"Expected two pads for {ref}")
        if sum(pours.covers(Point(a, -b)) for a, b in pins[ref].values()) == 1:
            unequal.append(ref)
    return {
        "count": len(clearances),
        "closest_mm": min(clearances.values()),
        "within_3mm": {k: v for k, v in clearances.items() if v < 3},
        "one_end_in_pour": unequal,
    }


def headers(pins, plane):
    """Check four 0.30 mm copper spokes at two radii on every hand-fit GND land."""
    lands = {
        (round(g.centroid.x, 5), round(g.centroid.y, 5)): g
        for n, g, k in plane
        if n == "GND" and k == "flash"
    }
    gnd = union_all([g for n, g, k in plane if n == "GND" and k == "zone"])
    bad = []
    for ref in sorted(HAND):
        for pin in [6, 9, 14, 20, 25, 30, 34, 39] if ref == "J7" else [9, 10]:
            x, y = pins[ref][str(pin)]
            key = round(x, 5), round(-y, 5)
            require(key in lands, f"Missing GND land at {ref}.{pin}")
            pad = lands[key]
            radius = (pad.bounds[2] - pad.bounds[0]) / 2
            for gap in (0.04, 0.10):
                ring = pad.centroid.buffer(radius + gap, quad_segs=96).exterior
                lengths = [arc.length for arc in get_parts(ring.intersection(gnd))]
                if len(lengths) != 4 or not all(0.28 < v < 0.32 for v in lengths):
                    bad.append(f"{ref}.{pin}")
                    break
    return sorted(bad)


def via_contacts(board, layers):
    """Require traces or planes on at least two layers, ignoring barrel flashes."""
    vias = re.findall(
        r'\(via\s+\(at ([-.\d]+) ([-.\d]+)\)\s+\(size 0\.5\)\s+\(drill 0\.25\)\s+\(layers "F.Cu" "B.Cu"\)\s+\(net "([^"]+)"\)',
        board,
    )
    require(len(vias) == board.count("\n\t(via\n") > 0, "Review via stack or board format")
    points = [Point(float(x) - 50, float(y) - 50) for x, y, _ in vias]
    counts = [0] * len(vias)
    tree = STRtree(points)
    for layer in layers:
        traces = [(n, g) for n, g, k in cam.read(layer) if k != "flash"]
        pairs = tree.query([g for _, g in traces], predicate="intersects")
        for i in {i for j, i in zip(*pairs) if traces[j][0] == vias[i][2]}:
            counts[i] += 1
    for via, n in zip(vias, counts):
        require(n >= 2, f"Via reaches fewer than two layers: {via}")
    return dict(Counter(counts))


def inspect(raw, board):
    stack(raw)
    positions, parts = assembly(read_csv(board / "bom.csv"), read_csv(raw / "positions.csv"), raw, HAND)
    paste = (raw / "shohin-F_Paste.gtp").read_text()
    require(
        set(re.findall(r"%TO\.C,(\w+)\*%", paste)) == parts.keys() - HAND,
        "Paste differs from factory population",
    )
    flashes = re.findall(r"^X\d+Y-\d+D03\*", paste, re.MULTILINE)
    require(len(flashes) == 1007 and len(set(flashes)) == 1003, "Check stencil openings")
    require(not list(cam.read(raw / "shohin-B_Paste.gbp")), "Unexpected back paste")
    layers = sorted(raw.glob("shohin-L*"))
    copper = cam.check(raw)
    pins = pad_centers(layers[0].read_text())
    outer = [list(cam.read(p)) for p in (layers[0], layers[-1])]
    pcb = board / "shohin.kicad_pcb"
    text = pcb.read_text()
    return {
        "tracks": tracks(text),
        "vias_by_contacted_layers": via_contacts(text, layers),
        "mask": mask.scan(raw, pcb, cam.read(raw / "shohin-F_Paste.gtp"), outer[0]),
        "copper": copper,
        "support_radius_top_bottom_mm": supports(raw, outer),
        "passives": passives(positions, pins, outer[0]),
        "relief_exceptions": {f"L{n}": headers(pins, list(cam.read(layers[n - 1]))) for n in (2, 5)},
    }


def findings(result):
    issues = []
    for ref, dist in result["support_radius_top_bottom_mm"].items():
        if min(dist) < 4:
            issues.append(f"{ref} radius below 4 mm")
    p = result["passives"]
    issues.extend(f"{ref} body at {v} mm" for ref, v in p["within_3mm"].items() if v < 2.5)
    issues.extend(f"{ref} one end in pour" for ref in p["one_end_in_pour"])
    for layer, failed in result["relief_exceptions"].items():
        issues.extend(f"{layer} {pin} check thermal relief" for pin in failed)
    for layer, c in result["copper"].items():
        issues.extend(f"{layer} review notch {n}" for n in c["review_notches"])
    return issues


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        folder = shutil.copytree(
            BOARD, root / BOARD.name, ignore=shutil.ignore_patterns("*.kicad_prl", "*lck")
        )
        (root / "shared").symlink_to(BOARD.parent / "shared", target_is_directory=True)
        original = (folder / "shohin.kicad_pcb").read_bytes()
        notes = design_checks(folder)
        require(
            original == (folder / "shohin.kicad_pcb").read_bytes(),
            "Refill and save the board in KiCad 10.0.7 before checking manufacturing",
        )
        raw = root / "raw"
        native(raw, folder)
        result = inspect(raw, folder)
        result["source_sha256"] = hashlib.sha256(original).hexdigest()
        result["notes"] = notes
        result["review"] = findings(result)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(result, indent=2) + "\n")
    print(REPORT)
    for note in notes:
        print("KiCad:", note)
    require(not result["review"], "\n".join(result["review"]))
    print("Shohin passed the manufacturing screen.")


if __name__ == "__main__":
    main()
