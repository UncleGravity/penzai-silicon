"""Read back completed LibreLane physical checks for this standalone candidate."""

from pathlib import Path
import argparse
from collections import Counter
import json, re, hashlib, sys


def read(p):
    return json.loads(p.read_text())


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def decks(r, stage):
    text = (r / stage / (stage[3:] + ".log")).read_text()
    selected = re.search(r"Selected decks: (.+)", text)[1].split(", ")
    done = re.findall(r"Completed deck : (\S+)", text)
    started = re.findall(r"Executing deck : (\S+)", text)
    assert Counter(selected) == Counter(done) == Counter(started), (
        stage,
        Counter(selected) - Counter(done),
    )
    assert "DRC RESULT: SUCCESS (0 violations)" in text
    return len(selected)


def netgen(p):
    text = p.read_text()
    assert (
        "Final result: Circuits match uniquely." in text
        and "property errors" not in text.lower()
    )
    result = {}
    for kind in ("devices", "nets"):
        a, b = re.findall(
            rf"Number of {kind}: *(\d+) *\|Number of {kind}: *(\d+)", text
        )[-1]
        assert a == b
        result[kind] = int(a)
    return result


# GDS identities from the 18519922 installation. Missing or different cells
# need a fresh physical review even if the exported HDL names are the same.
LIBRARY_GDS = {
    "gf180mcu_as_sc_mcu7t3v3": "728d0be728fe55240172ddb1da2ef8ea1dadd8a7e2ec92e9df61723ea60290be",
    "gf180mcu_ocd_ip_sram": "1a84f6324002e09774e56b787e854198b49bf96bfffd0932611d1df58f7f3f82",
    "gf180mcu_ocd_io": "b3de214d96ee6d57bb325f56c54009c8df1ca1a1aa39bc2231c3b7a682b90d27",
}


def library_masks(gds, pdk):
    """Compare each used reference cell on every populated polygon layer."""
    import klayout.db as k

    chip = k.Layout()
    chip.read(str(gds))
    used = {i.cell.name for i in chip.top_cell().each_inst()}
    results = {}
    for name, expected in LIBRARY_GDS.items():
        lib = k.Layout()
        filename = (
            name + ("__sram1024x8m8wm1" if name.endswith("ip_sram") else "") + ".gds"
        )
        source = pdk / "libs.ref" / name / "gds" / filename
        if sha(source) != expected:
            raise ValueError(f"Unexpected reference layout {source}")
        lib.read(str(source))
        cells = sorted(c for c in used if c.startswith(name + "__"))
        if chip.dbu != lib.dbu or not cells:
            raise ValueError(f"Check units and instantiation of {name}")
        layers = {
            (i.layer, i.datatype)
            for layout in (chip, lib)
            for i in layout.layer_infos()
        }
        count = 0
        for cell in cells:
            if lib.cell(cell) is None:
                raise ValueError(f"Unknown {cell}")
            for layer in sorted(layers):
                a, b = (
                    k.Region(db.cell(cell).begin_shapes_rec(db.layer(*layer)))
                    for db in (chip, lib)
                )
                if a.is_empty() and b.is_empty():
                    continue
                count += 1
                if not (a ^ b).is_empty():
                    raise ValueError(f"Layout differs from PDK at {cell} {layer}")
        results[name] = {
            "sha256": expected,
            "cells": len(cells),
            "occupied_layers_checked": count,
        }
    return results


def main():
    if not __debug__:
        sys.exit("Validation requires assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--layout", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--pdk", type=Path, required=True)
    args = parser.parse_args()
    r = args.build.resolve() / "backend-final"
    target = args.out
    target.parent.mkdir(parents=True, exist_ok=True)
    layout = args.layout.resolve()
    steps = sorted(r.glob("??-*/state_out.json"))
    assert len(steps) == 19
    m = read(r / "final/metrics.json")
    assert len(m) == 13 and not any(m.values()), m
    inputs = {
        key: str(layout / f"chip_top.{suffix}")
        for key, suffix in [
            ("odb", "odb"),
            ("def", "def"),
            ("pnl", "pnl.v"),
            ("nl", "nl.v"),
            ("sdc", "sdc"),
        ]
    }
    for key, path in inputs.items():
        final = r / "final" / key / Path(path).name
        assert sha(Path(path)) == sha(final), key
    assert all(
        read(f)[k] == inputs[k]
        for f in steps
        for k in ("odb", "def", "pnl", "nl", "sdc")
    )
    gds = r / "final/gds/chip_top.gds"
    assert sha(gds) == sha(r / "09-klayout-filler/chip_top.gds")
    lvs = netgen(r / "18-netgen-lvs/reports/lvs.netgen.rpt")
    magic = (r / "12-magic-drc/magic-drc.log").read_text()
    for word in [
        'Reading "chip_top".',
        'DRC style is now "drc(full)"',
        "No errors found.",
        "[INFO] COUNT: 0",
        "[INFO] DRC Checking DONE",
    ]:
        assert word in magic, word
    for word in [
        "contained errors:",
        "couldn't be read",
        "Creating new cell",
        "Don't know how to read GDS-II",
        "is required by this techfile",
    ]:
        assert word not in magic, word
    coverage = {
        stage: decks(r, stage)
        for stage in ("06-klayout-antenna", "10-klayout-density", "13-klayout-drc")
    }
    report = dict(
        candidate={k: sha(Path(v)) for k, v in inputs.items() if k != "spef"},
        steps=len(steps),
        metrics=m,
        def_lvs=lvs,
        klayout_completed=coverage,
        gds=str(gds),
        sha256=sha(gds),
    )
    report["libraries"] = library_masks(gds, args.pdk)
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    main()
