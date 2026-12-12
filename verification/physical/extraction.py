"""Classify known Magic feedback and require exact topology and oriented LVS."""

import argparse
from collections import Counter
from pathlib import Path
import json
import re
import sys
import klayout.db as k
from backend import read, sha, netgen


def main():
    if not __debug__:
        sys.exit("Validation requires assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pdk", type=Path, required=True)
    args = ap.parse_args()
    b = args.out.resolve()
    raw = b / "direct"
    extract = raw / "Magic.SpiceExtraction"
    anchor = args.build.resolve() / "backend-final/final/gds/chip_top.gds"
    scope = read(raw / "result.json")
    pins = read(b / "power-pins/power-pins.json")
    assert (
        sha(anchor) == scope["inputs"]["gds"] == pins["rail_group_topology"]["sha256"]
    )
    assert not pins["unconnected"] and pins["pin_occurrences"] > 0
    src = (
        args.pdk
        / "libs.ref/gf180mcu_ocd_ip_sram/spice/gf180mcu_ocd_ip_sram__sram1024x8m8wm1.spice"
    )
    spice = src.read_text()
    warnings = (extract / "feedback.txt").read_text()
    assert (
        warnings.count("feedback add") == 19
        and warnings.count("device missing 1 terminal") == 3
    )
    labels = Counter(
        re.findall(
            r'Label \\"(\w+)\\" attached to more than one unconnected node', warnings
        )
    )
    assert labels == {"VDD": 3, "VSS": 3, "DVDD": 5, "DVSS": 5}, labels
    caps = {}
    for name, expected in [
        ("dcap_103_novia_3v1024x8m81", 1),
        ("pmoscap_R270_3v1024x8m81", 2),
    ]:
        body = spice.split(".subckt " + name + " ")[1].split(".ends")[0]
        ll, ww, mm = re.search(
            r"XM1 bottom top bottom bulk pfet_03v3 L=([.0-9]+)u W=([.0-9]+)u .*? m=(\d+)",
            body,
            re.DOTALL,
        ).groups()
        texts = (extract / "extraction" / (name + ".ext")).read_text()
        assert "scale 1000 1 0.5" in texts
        devices = re.findall(r"^device msubckt pfet_03v3 [^\n]+", texts, re.M)
        assert len(devices) == int(mm) == expected
        for row in devices:
            l, w = map(int, re.search(r"l=(\d+) w=(\d+)", row).groups())
            _, _, ds1, ds2 = re.findall(r'"([^"]+)"', row)
            assert (
                abs(l * 0.005 - float(ll)) < 1e-9 and abs(w * 0.005 - float(ww)) < 1e-9
            )
            assert (
                ds1 == ds2
                and warnings.count("connecting remainder to node " + ds1) == expected
            )
        caps[name] = dict(
            number=expected,
            length_um=float(ll),
            width_um=float(ww),
            source_drain_same_as_designed=True,
        )
    log = (extract / "magic-spiceextraction.log").read_text()
    errors = [s for s in log.splitlines() if "Error while reading" in s]
    assert all("placed on top of itself.  Ignoring the extra one." in s for s in errors)
    counts = Counter(re.findall(r'Error while reading cell "([^"]+)', log))
    ly = k.Layout()
    ly.read(str(anchor))
    for name, num in counts.items():
        duplicate = sum(
            n - 1
            for n in Counter(
                str(i.cell_inst) for i in ly.cell(name).each_inst()
            ).values()
        )
        assert num == duplicate
    # The stream also instantiates vias, density fill and a seal ring.
    # Account for those separately so a missing cell label cannot hide in the total.
    physical = Counter({"sealring": 1, "COMP_FILL": 1, "POLY2_FILL": 1})
    physical.update(f"METAL{i}_FILL" for i in range(1, 6))
    physical.update(scope["artwork"])
    counts_by_master = Counter(
        i.cell.name for i in ly.top_cell().each_inst() for _ in i.cell_inst.each_trans()
    )
    powered = Counter()
    vias = 0
    for master, count in counts_by_master.items():
        if master.startswith("VIA_"):
            vias += count
        elif master in physical:
            physical[master] -= count
        else:
            powered[master.split("__")[0]] += count
    assert not any(physical.values()) and vias > 0
    assert powered == pins["instances"], (powered, pins["instances"])
    first = scope["raw"]
    assert (
        first["design__lvs_property_fail__count"]
        == first["design__lvs_error__count"]
        == 12
    )
    assert not any(
        v
        for key, v in first.items()
        if key not in ("design__lvs_property_fail__count", "design__lvs_error__count")
    )
    assert len(scope["oriented"]) == 8 and not any(scope["oriented"].values())
    path = raw / "oriented/Netgen.LVS/reports/lvs.netgen.rpt"
    report = dict(
        hashes=scope["inputs"],
        magic_deck=scope["magic"],
        supply_labels=labels,
        power_pin_checks=pins["pin_occurrences"],
        instances=sum(counts_by_master.values()),
        powered_instances=powered,
        via_instances=vias,
        sram_caps=caps,
        duplicate_instances=counts,
        pinless_artwork=scope["artwork"],
        raw_metrics=first,
        normalized_metrics=scope["oriented"],
        normalized_lvs=netgen(path),
    )
    assert (raw / "oriented/Checker.LVS/state_out.json").exists()
    (b / "extraction.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        "All 19 extraction warnings classified. Checked pins and LVS",
        report["power_pin_checks"],
        report["normalized_lvs"],
    )


if __name__ == "__main__":
    main()
