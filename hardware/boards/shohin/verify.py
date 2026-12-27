"""Check the power netlist, parts list and optional KiCad placement report."""

import csv
import json
import sys
from pathlib import Path
from xml.etree import ElementTree


def check_bom(root):
    live = {}
    for part in root.findall("components/comp"):
        if part.find("property[@name='exclude_from_bom']") is not None:
            continue
        fields = {f.get("name"): f.text for f in part.findall("fields/field")}
        live[part.get("ref")] = (
            part.findtext("value"),
            part.findtext("footprint"),
            fields["Manufacturer"],
            fields["MPN"],
            fields["LCSC"],
        )
    listed = {}
    with Path(__file__).with_name("bom.csv").open() as stream:
        for row in csv.DictReader(stream):
            refs = row["Designator"].split(",")
            if len(refs) != int(row["Quantity"]) or len(refs) != len(set(refs)):
                sys.exit(f"Invalid quantity for {refs}")
            for ref in refs:
                if ref in listed:
                    sys.exit(f"Duplicate designator {ref}")
                listed[ref] = tuple(
                    row[k]
                    for k in ("Value", "Footprint", "Manufacturer", "MPN", "LCSC")
                )
    diff = sorted(
        r for r in live.keys() | listed.keys() if live.get(r) != listed.get(r)
    )
    if diff:
        sys.exit(f"Schematic / BOM mismatch at {diff}")
    print(
        f"{len(live)} fitted parts, {len({p[-1] for p in live.values()})} distinct stock codes"
    )


def check_power(root):
    pins = {
        node.get("ref") + "." + node.get("pin"): net.get("name")
        for net in root.findall("nets/net")
        for node in net.findall("node")
    }

    def connect(group, net=None):
        first, *rest = group.split()
        expected = net or pins[first]
        for pin in [first, *rest]:
            if pins.get(pin) != expected or expected.startswith("unconnected"):
                sys.exit(f"{pin} expected on {expected}, found {pins.get(pin)}")

    # The LT3045s share 3.344 V and add 56.2 mV for core and 30.1 mV for I/O.
    for ref, expected in {
        "R20": "110R",
        "R21": "8k25",
        "R23": "562R",
        "R26": "301R",
    }.items():
        value = root.findtext(f"components/comp[@ref='{ref}']/value")
        if value != expected:
            sys.exit(f"{ref} expected {expected} for the 5+3 supply, found {value}")

    if (
        root.findtext("components/comp[@ref='R26']/fields/field[@name='LCSC']")
        != "C2089450"
    ):
        sys.exit("R26 substitution needs review. The 5.5 V SET fault exceeds 100 mW.")

    connect("TP9.1 TP11.1 TP13.1 TP14.1", "GND")

    # Use the die bonds. The generic CoB supply names cross our domain boundary.
    for net, pins_j1 in [
        ("VCORE", (9, 19, 46, 54, 62)),
        ("VIO", (11, 24, 44)),
        ("GND", (10, 18, 25, 45, 53, 61)),
    ]:
        actual = {
            int(p[3:]) for p, n in pins.items() if p.startswith("J1.") and n == net
        }
        if actual != set(pins_j1):
            sys.exit(f"J1 {net} expected {pins_j1}, found {sorted(actual)}")
    for net, group in {
        "VCORE": "U7.10 U7.11 U7.12 D6.1 TP8.1 R24.1 R28.1 R37.1 R42.1",
        "VIO": "U8.10 U8.11 U8.12 D6.2 TP10.1 R27.1 R31.1 R38.1 R43.1",
        "V5": "U1.4 U3.1 U4.2 U6.7 U7.1 U7.7 U8.1 U8.7 D3.2 R40.2 R41.2",
        "HOLD": "D3.1 C9.1 U2.6 U5.7 U5.8",
        "PERMIT": "U1.2 U1.20 U2.3 U9.6 U10.6 U11.1 U11.7 SW1.2",
        "RUN": "U2.1 U5.1 U5.5 U7.4 U8.4 D4.1",
        "PG_ASIC": "U9.1 U10.1 D4.2 Q1.1 TP12.1",
        "DRAIN": "Q2.1 R17.2 R18.1",
        "GND": "U5.4 U5.9 Q2.2 SW1.1 R45.2 R46.2 R24.2 R27.2",
    }.items():
        connect(group, net)
    for net, capacitors in {
        "VCORE": (20, 21, 22, 23, 38, 39, 40, 42, 45),
        "VIO": (26, 27, 28, 29, 41, 43, 44),
    }.items():
        for cap in capacitors:
            connect(f"C{cap}.1", net)
            connect(f"C{cap}.2", "GND")
    for group in (
        "J2.A5 R1.1 D2.3",
        "J2.B5 R2.1 D2.5",
        "J2.A4 U1.9 R11.1 D1.1",
        "U4.6 R16.1",
        "R16.2 U5.2",
        "U5.10 R19.1",
        "R19.2 C17.1 R44.1",
        "R44.2 U6.3",
        "U6.6 R20.2 R23.1 R26.1 TP7.1",
        "U6.2 R20.1 R21.2",
        "U7.8 R23.2 C19.1",
        "U8.8 R26.2 C25.1",
        "U11.3 R37.2 R40.1",
        "U11.2 R43.2 R46.1",
        "U11.5 R38.2 R41.1",
        "U11.6 R42.2 R45.1",
        "U5.6 R17.1",
        "D6.3 R39.1",
        "R39.2 Q2.3",
    ):
        connect(group)
    print("Socket domains, bypass, common ramp, interlocks and discharge wiring OK")


def check_placement(report):
    findings = (
        report["violations"] + report["schematic_parity"] + report["unconnected_items"]
    )
    for item in findings:
        print(item["description"])
    if findings:
        sys.exit(
            f"{len(findings)} layout, connectivity or parity findings. See placement.json"
        )
    print("Power layout, connectivity and schematic parity OK")


if __name__ == "__main__":
    if sys.argv[1] == "--placement":
        check_placement(json.loads(Path(sys.argv[2]).read_text()))
    else:
        design = ElementTree.parse(sys.argv[1])
        check_bom(design)
        check_power(design)
