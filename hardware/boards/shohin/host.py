"""Compare the Shohin wiring with the frozen die and host connector maps."""

import argparse
import csv
import json
from pathlib import Path
from xml.etree import ElementTree

HEADERS = {"J2": "J3", "J18": "J4", "J19": "J5", "J20": "J6", "J21": "J7"}
RAILS = {
    "VCORE": {9, 19, 46, 54, 62},
    "VIO": {11, 24, 44},
    "GND": {10, 18, 25, 45, 53, 61},
}
STRAPS = {"spi_mosi": "pull_low", "spi_sclk": "pull_low", "spi_cs_n": "pull_VIO"}
EXTRA = {
    "if_enable": "enable",
    "if_power_good_n": "power_good_n",
    "irq": "guard_low",
    "c2h_clk": "pull_low",
    "spi_miso": "pull_low",
    "spi_cs_n": "NC",
    "spi_mosi": "NC",
    "spi_sclk": "NC",
}


def require(ok, what):
    if not ok:
        raise ValueError(f"Host contract mismatch at {what}")


def interface(root, xml):
    pins = root / "hardware/targets/kr260-host/pins"
    cob = root / "hardware/boards/shared/references/cob/cob-geometry.json"
    package = json.loads(cob.read_text())["boards"]["run-2"]["interface"]
    contacts = {
        int(p["number"]): p["net"]
        for p in package["connector"]["pads"]
        if p["number"].isdigit()
    }
    fingers = {
        p["net"]: p["number"] for p in package["die"]["pads"] if p["net"] != "GND"
    }
    host = {
        (p["header"], p["schematic_contact"]): p
        for p in json.loads((pins / "kr260-pins.json").read_text())["pins"]
    }
    existing = json.loads((pins / "interface.json").read_text())
    ports = {(r["header"], r["schematic_contact"]): r["port"] for r in existing}
    direction = {r["port"]: r["direction"] for r in existing}
    require(len(host) == 88 and len(ports) == len(direction) == 54, "header count")
    # The legacy I/O report describes IRQ as an input. The polling image holds AB14 low.
    routed = json.loads((pins / "routed-io.json").read_text())
    for key, name in ports.items():
        pin = routed[name]
        require(pin["ball"] == host[key]["fpga_package_ball"], f"{name} ball")
        require(pin["standard"] == "LVCMOS33", f"{name} voltage")
        if name != "irq":
            require(pin["direction"].lower() == direction[name], f"{name} direction")
            if direction[name] == "output":
                require((pin["drive"], pin["slew"]) == ("4", "SLOW"), f"{name} drive")
    a, b = ("J20", 1), ("J21", 7)
    require((ports[a], ports[b]) == ("c2h_clk", "reset_n"), "reference reset profile")
    require(host[b]["fpga_package_ball"] == "AG14", "ribbon reset")
    require(
        ports["J20", 6] == "if_enable" and direction["if_enable"] == "output",
        "host request",
    )
    require(
        ports["J20", 8] == "if_power_good_n"
        and direction["if_power_good_n"] == "input",
        "power status",
    )
    require(
        ports["J21", 11] == "irq"
        and direction["irq"] == "output"
        and routed["irq"]["ball"] == "AB14",
        "polling guard",
    )
    pads = {f"/bidir_{n}": f"h2c_data[{n}]" for n in range(32)}
    pads.update({f"/bidir_{32 + n}": f"c2h_data[{n}]" for n in range(8)})
    pads.update({f"/an_{n}": f"analog[{n}]" for n in range(4)})
    pads.update(
        {
            f"/in_{n}": s
            for n, s in enumerate(("h2c_valid", "c2h_ready", "spi_sclk", "spi_mosi"))
        }
    )
    pads.update(
        {
            f"/bidir_{40 + n}": s
            for n, s in enumerate(
                ("h2c_ready", "c2h_valid", "spi_miso", "irq", "spi_cs_n", "c2h_clk")
            )
        }
    )
    pads.update({"/clk": "link_clk", "/rst_n": "reset_n"})
    socket = {
        int(n.get("pin")): n.get("pinfunction")
        for n in xml.findall('nets/net/node[@ref="J1"]')
    }
    require(set(socket) == set(contacts) == set(range(1, 71)), "socket count")
    destinations = {}
    for pin, net in contacts.items():
        rail = next((r for r, ids in RAILS.items() if pin in ids), None)
        name = rail or pads[net]
        legend = {"VCORE": "VDD", "VIO": "DVDD", "GND": "VSS"}.get(name, name)
        require(socket[pin] == f"{legend}_{pin}", f"J1.{pin} {name}")
        if rail or name in EXTRA or name.startswith("analog"):
            continue
        returns = name.startswith("c2h_data") or name in ("c2h_valid", "h2c_ready")
        require(direction[name] == ("input" if returns else "output"), name)
        destinations[name] = pin
    require(
        set(ports.values()) == set(destinations) | EXTRA.keys()
        and len(destinations) == 46,
        "active links",
    )
    # Indexed by physical KR260 byte. ASIC data numbers are at J1.
    device_signal = {
        f"h2c_data[{8 * byte + bit}]": f"h2c_data[{8 * target + bit}]"
        for byte, target in enumerate((3, 1, 2, 0))
        for bit in range(8)
    }
    rows = [
        ["signal", "connection", "kr260", "carrier", "ball", "J1", "bond", "cob_net", "socket_signal"]
    ]
    for (header, pin), info in host.items():
        name = ports.get((header, pin), info.get("net", info.get("som_net")))
        logical = device_signal.get(name, name)
        j = destinations.get(logical)
        role = EXTRA.get(name, "NC")
        if j:
            role = "forward" if direction[name] == "output" else "return"
            require(not info.get("on_carrier_pullup_ohm"), name)
        elif name == "GND":
            role = "ground"
        elif (header, pin) == ("J20", 11):
            require(name == "PMOD_3V3", "host sense")
            role = "host_sense"
        net = contacts[j] if j else ""
        rows.append(
            [
                name,
                role,
                f"{header}.{pin}",
                f"{HEADERS[header]}.{pin}",
                info.get("fpga_package_ball", ""),
                str(j or ""),
                fingers.get(net, ""),
                net,
                logical if j else "",
            ]
        )
    for j, net in sorted(contacts.items()):
        if j not in destinations.values():
            rail = next((r for r, ids in RAILS.items() if j in ids), None)
            name = rail or pads[net]
            role = "supply" if rail else STRAPS.get(name, "NC")
            rows.append(
                [name, role, "", "", "", str(j), fingers.get(net, "common"), net, name]
            )
    return rows


def check_wiring(design, rows):
    """Trace each path through real resistor and IC pad numbers, independent of signal labels."""
    from collections import Counter, defaultdict

    net = {
        f"{node.get('ref')}.{node.get('pin')}": wire.get("name")
        for wire in design.findall("nets/net")
        for node in wire.findall("node")
    }

    # Keep IC and connector endpoints. Represent a passive as (value, opposite net).
    # RN packages have four independent elements, pads 1–8, 2–7, 3–6 and 4–5.
    tags = {}
    for part in design.findall("components/comp"):
        ref = part.get("ref")
        if not ref.startswith(("R", "C")):
            continue
        value = part.findtext("value")
        count = 4 if ref.startswith("RN") else 1
        for i in range(1, count * 2 + 1):
            far = net[f"{ref}.{count * 2 + 1 - i}"]
            tags[f"{ref}.{i}"] = (value.removeprefix("4x"), far)

    nodes = defaultdict(Counter)
    for pin, name in net.items():
        nodes[name][tags.get(pin, pin)] += 1

    def exact(pin, *peers):
        have = nodes[net[pin]]
        want = Counter((pin, *peers))
        require(
            have == want,
            f"{pin} missing {list((want - have).elements())}, extra {list((have - want).elements())}",
        )

    def on(rail, *pins):
        for pin in pins:
            require(
                net.get(pin) == rail, f"{pin} expected {rail}, found {net.get(pin)}"
            )

    def unused(pin):
        exact(pin)
        require(net[pin].startswith("unconnected-"), f"{pin} must be NC")

    def through(pin, value):
        ends = [t[1] for t in nodes[net[pin]] if isinstance(t, tuple) and t[0] == value]
        require(len(ends) == 1, f"{pin} expected one {value} branch")
        return ends[0]

    def snubber(pin, r, c):
        mid = through(pin, r)
        require(
            nodes[mid] == Counter([(r, net[pin]), (c, "GND")]),
            f"{pin} series {r} + {c}",
        )
        return (r, mid)

    buffers = range(12, 19)
    aux, down = "3V3_AUX", ("10k", "GND")
    up = ("10k", aux)
    inputs = {f"U{u}.{i}": f"U{u}.{20 - i}" for u in buffers for i in range(2, 10)}
    for signal, role, _, header, _, number, *_ in rows[1:]:
        socket = f"J1.{number}"
        pin = header or socket
        if role in ("ground", "supply"):
            on(signal, pin)
        elif role == "NC":
            unused(pin)
        elif role in ("pull_low", "pull_VIO"):
            exact(pin, down if role == "pull_low" else ("10k", "VIO"))
        elif role == "guard_low":
            exact(pin, ("2k2", "GND"), snubber(pin, "22R", "220p"))
        elif role in ("forward", "return"):
            forward = role == "forward"
            source, load = (header, socket) if forward else (socket, header)
            filtered = header.endswith((".1", ".2")) and not header.startswith("J7.")
            rin = "5R1" if signal == "link_clk" else "22R" if filtered else None
            if signal == "link_clk":
                on("K_CLK_SRC", "J6.3", "R143.1")
                on("K_CLK", "R143.2", "RN17.1", "U12.2")
            rout = "47R"
            if not forward:
                rin, rout = "68R", "28R" if filtered else "62R"

            # Follow the source into one 541 channel. Remove it so it cannot be reused.
            at = through(source, rin) if rin else net[source]
            found = nodes[at].keys() & inputs.keys()
            require(len(found) == 1, f"{signal} expected one buffer input")
            a = found.pop()
            y = inputs.pop(a)
            if rin:
                exact(source, (rin, at))
                exact(a, (rin, net[source]), down)
            elif header.startswith("J7."):
                exact(a, source, down, snubber(a, "56R", "51p"))
            else:
                exact(a, source, down)
            exact(y, (rout, net[load]))
            exact(load, (rout, net[y]), down if forward else ("2k2", "GND"))

    require(len(inputs) == 10, "46 distinct channels")
    for a, y in inputs.items():
        on("GND", a)
        unused(y)

    # Supervisor, Schmitt inverters and open-drain status. Only the host supplies its pull-up.
    on(aux, "U3.5", "U19.6", "U20.5", "U21.5", *(f"U{u}.20" for u in buffers))
    on("GND", "U19.2", "U20.2", "U21.3", *(f"U{u}.10" for u in buffers))
    on("PG_ASIC", "U19.3")
    exact("J6.11", ("61k9", net["U19.5"]), ("10k", net["J6.8"]))
    exact("U19.5", ("61k9", net["J6.11"]), down, ("1n", "GND"))
    exact("U19.4", ("100k", aux))
    exact("U19.1", "U20.1", up)
    exact("J6.6", "U20.3", ("2k2", "GND"))
    exact("U20.6", "U21.2", up, *(f"U{u}.1" for u in buffers))
    exact("U20.4", up, *(f"U{u}.19" for u in buffers))
    exact("J6.8", "U21.4", ("10k", net["J6.11"]))
    unused("U21.1")
    require(nodes[aux][("100n", "GND")] >= 10, "host logic decoupling")
    require(nodes[aux][("4u7", "GND")] >= 3, "AUX bulk capacitors")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    target = Path(__file__).with_suffix(".csv")
    design = ElementTree.parse(args.root / "build/boards/shohin/design.xml")
    expected = interface(args.root, design)
    check_wiring(design, expected)
    if args.write:
        with target.open("w", newline="") as file:
            csv.writer(file, lineterminator="\n").writerows(expected)
    with target.open(newline="") as file:
        require(list(csv.reader(file)) == expected, target)
    print("Host wiring OK. 88 host contacts, 70 socket contacts, 46 buffered paths.")
