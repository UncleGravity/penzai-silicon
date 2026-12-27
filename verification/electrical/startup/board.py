"""Audit physical enable, bias and sensing paths independent of the FPGA.

A switch model describes the two stable mechanical positions. It does not
model hot switching, bounce, ramp behavior, chip leakage or fault duration.
"""

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BOARDS = ROOT / "build/boards/fixtures"
MB = BOARDS / "motherboard/kr260-motherboard.kicad_pcb"
FP = BOARDS / "ecp5-module/ecp5-module.kicad_pcb"
LPF = ROOT / "hardware/targets/ecp5-accelerator/constraints/ecp5u25-cabga256-draft.lpf"
BRIDGE = ROOT / "hardware/targets/ecp5-accelerator/rtl/ecp5_stream_top.sv"


def read_pcb(path):
    nets, values, pins = {}, {}, {}
    for chunk in path.read_text().split("\n\t(footprint ")[1:]:
        fp = chunk.split("\n\t)")[0]
        ref = re.search(r'\(property "Reference" "([^"]+)"', fp)[1]
        assert ref not in nets
        values[ref] = re.search(r'\(property "Value" "([^"]+)"', fp)[1]
        ports = {}
        for part in fp.split('\n\t\t(pad "')[1:]:
            pad = part.split("\n\t\t)")[0]
            n = pad.split('"')[0]
            net = re.search(r'\(net "([^"]+)"', pad)
            pin = re.search(r'\(pinfunction "([^"]+)"', pad)
            if n and net:
                assert n not in ports or ports[n] == net[1]
                ports[n] = net[1]
                if pin:
                    pins[(ref, n)] = pin[1]
        nets[ref] = ports
    return nets, values, pins


def passive_paths(nets, values):
    """Follow series resistors to IC pins. Stop the search at every rail and pull."""
    graph = defaultdict(set)
    shunts = defaultdict(list)
    buffers = defaultdict(list)
    for r, pins in nets.items():
        if r.startswith("RN"):
            assert values[r] == "10k"
            for n in range(1, 5):
                if pins[str(9 - n)] == "GND":
                    shunts[pins[str(n)]].append(r)
        elif re.fullmatch(r"R\d+", r) and len(pins) == 2:
            a, b = pins["1"], pins["2"]
            if r == "R122":
                shunts[b].append(r)
            else:
                graph[a].add(b)
                graph[b].add(a)
        elif r in ("U1", "U2", "U4", "U5", "U6", "U7", "U8"):
            for n, net in pins.items():
                buffers[net].append(f"{r}.{n}")
    paths = {}
    for contact, net in nets["J1"].items():
        if not net.startswith("MOD_"):
            continue
        nodes = {net}
        while True:
            reach = nodes.union(*(graph[x] for x in nodes))
            assert not reach.intersection({"SOCKET_3V3", "MOD_IF_3V3", "HOST_3V3", "GND"})
            if len(reach) == len(nodes):
                break
            nodes = reach
        ends = [u for n in nodes for u in buffers[n]]
        pulls = [r for n in nodes for r in shunts[n]]
        assert len(ends) == 1 and len(pulls) == 1, (net, ends, pulls)
        device, pin = ends[0].split(".")
        forward = device not in ("U1", "U2")
        assert (11 <= int(pin) <= 18) if forward else (2 <= int(pin) <= 9)
        assert (net == "MOD_spi_cs_n") == (pulls == ["R122"])
        paths[net] = {
            "pin": contact,
            "endpoint": ends[0],
            "pull": pulls[0],
            "direction": "forward" if forward else "return",
        }
    assert len(paths) == 52
    return paths


def verify():
    m, v, _ = read_pcb(MB)
    e, ev, ef = read_pcb(FP)
    ctrl = "/Interface control/"
    g = ctrl + "IF_ENABLE_GATES"
    bias = ctrl + "CS_BIAS"
    pg = ctrl + "MODULE_PG_GATE"

    def part(ref, value, *nets):
        assert v[ref] == value and m[ref] == {str(i): n for i, n in enumerate(nets, 1)}, ref

    source = m["SW2"]["6"]
    assert source in ("MOD_IF_3V3", "SOCKET_3V3")
    part("SW2", "DISARM / ARM", "GND", g, ctrl + "ARM_REQUEST", "GND", bias, source)
    part("R120", "1k", "HOST_if_enable", ctrl + "ARM_REQUEST")
    part("R121", "10k", g, "GND")
    part("R122", "10k", bias, "MOD_spi_cs_n")
    part("R125", "680 / 1%", bias, ctrl + "ARM_LED_A")
    part("D104", "ARMED yellow", "GND", ctrl + "ARM_LED_A")
    green = "/Protected module power/POWER_LED_A"
    part("R115", "1.2k / 1%", "SOCKET_3V3", green)
    part("D103", "POWER green", "GND", green)
    part("R1", "1k", "HOST_3V3", "RET_OE_N")
    part("R17", "1.02k", "MOD_IF_3V3", "FWD_OE_N")
    part("Q2", "DMN26D0UT-7", g, "GND", "FWD_OE_N")
    part("Q3", "DMN26D0UT-7", g, "GND", "RET_OE_N")
    part("Q4", "DMN26D0UT-7", pg, "GND", "HOST_if_power_good_n")
    part("R123", "10k", "SOCKET_PG", pg)
    part("R124", "100k", pg, "GND")
    part("R213", "10k", "SOCKET_3V3", "SOCKET_PG")
    part("R214", "15.4k 0.1%", "SOCKET_3V3", "SOCKET_PGTH")
    part("R215", "10.0k 0.1%", "SOCKET_PGTH", "GND")
    assert v["U12"] == "TPS259474LRPWR"
    assert [m["U12"][str(p)] for p in [3, 4, 5, 6]] == [
        "SOCKET_PG",
        "SOCKET_PGTH",
        "SOCKET_PRE_3V3",
        "SOCKET_3V3",
    ]
    for u in ("U1", "U2", "U4", "U5", "U6", "U7", "U8"):
        fwd = u not in ("U1", "U2")
        assert v[u] == ("SN74LVC541A" if u in ("U1", "U2", "U8") else "SN74LVC245A")
        assert m[u]["19"] == ("FWD_OE_N" if fwd else "RET_OE_N")
        assert m[u]["20"] == ("MOD_IF_3V3" if fwd else "HOST_3V3")
        assert m[u]["1"] == ("MOD_IF_3V3" if u in ("U4", "U5", "U6", "U7") else "GND")
    assert m["U8"]["6"] == "HOST_spi_cs_n" and m["U8"]["14"] == m["R66"]["1"]
    part("R66", "0", m["U8"]["14"], "MOD_spi_cs_n")
    assert m["J1"]["23"] == "MOD_spi_cs_n" and e["J1"]["23"] == e["U1"]["E9"] == "spi_cs_n"
    assert 'LOCATE COMP "spi_cs_n" SITE "E9";' in LPF.read_text()
    assert 'IOBUF PORT "spi_cs_n" IO_TYPE=LVCMOS33 PULLMODE=NONE;' in LPF.read_text()
    assert "1'b0, spi_cs_n, 12'b0, h2c_data" in BRIDGE.read_text()
    vccio = [p for (ref, p), f in ef.items() if ref == "U1" and f.startswith("VCCIO")]
    assert len(vccio) >= 10 and all(e["U1"][p] == "+3V3" for p in vccio)
    assert all(e["J1"][p] == "+3V3" for p, net in m["J1"].items() if net == "SOCKET_3V3")
    assert ev["U22"] == "SN74LVC1G17DBVR" and e["U22"]["5"] == "+3V3"
    assert e["R302"]["1"] == "USB_VBUS" and e["R302"]["2"] == e["R303"]["1"] == e["U22"]["2"]
    assert e["R303"]["2"] == "GND" and ev["R302"] == "47k 1%" and ev["R303"] == "100k 1%"
    paths = passive_paths(m, v)
    assert paths["MOD_spi_cs_n"]["endpoint"] == "U8.14"
    return {
        "paths": paths,
        "counts": dict(Counter(row["direction"] for row in paths.values())),
        "vccio": vccio,
        "bias_source": source,
        "hashes": {str(p): sha256(p.read_bytes()).hexdigest() for p in (MB, FP, BRIDGE, LPF)},
    }


def states():
    result = []
    for host, interface, socket, arm, requested in product([False, True], repeat=5):
        # Requested means the host pin actually remains high. This includes
        # emulated PG-delay cases. Steady logic does not request a dead socket.
        gate = host and arm and requested
        fwd = interface and gate
        ret = host and gate
        result.append(
            {
                "host": host,
                "interface": interface,
                "socket": socket,
                "arm": arm,
                "request": requested,
                "forward": fwd,
                "ret": ret,
                "original_cs_source": arm and interface,
                "socket_cs_source": arm and socket,
                "exposed_bias": arm and interface and not socket and not fwd,
                "exposed_driver": fwd and not socket,
            }
        )
    assert all(not x["forward"] and not x["ret"] for x in result if not x["arm"])
    return result


def thresholds():
    # U12 TPS259474L, TI SLVSFC9C, tables 6.5 and 6.6, at specified
    # conditions. Include 0.1% divider tolerance, no extra resistor drift.
    result = {}
    for direction, limits in [("rising", (1.183, 1.223)), ("falling", (1.076, 1.116))]:
        volts = [
            (1 + top / bottom) * v + top * i
            for v, i, top, bottom in product(
                limits, (-0.1e-6, 0.3e-6), (15400 * 0.999, 15400 * 1.001), (10000 * 0.999, 10000 * 1.001)
            )
        ]
        result[direction + "_V"] = [min(volts), max(volts)]
    result["PG_deglitch_typ_us"] = 12
    result["extra_LED_mA_ceiling"] = 3.60 / (0.680 * 0.99)
    # Illustrative analog gate response, separate from digital detection.
    # DMN26D0UT 14.1 pF is Ciss typical under the specified 15 V test,
    # not a guarantee at this bias. Include a 4x sensitivity for routing,
    # bias, Miller charge and capacitance variation. No threshold timing
    # claim for the buffer or the AA10 pull-up is made here.
    result["gate_sensitivity_ns"] = []
    for factor in (1, 2, 4):
        c = 14.1e-3 * factor  # pF -> ns per ohm
        gate_end = 3.3 * 10000 / 11000
        tau = 2 * c * (1000 * 10000 / 11000)
        q4_end = 3.30 * 100000 / (100000 + 10000 + 10000)
        result["gate_sensitivity_ns"].append(
            {
                "Ciss_scale": factor,
                "Q2_Q3_to_1v8": -tau * math.log(1 - 1.8 / gate_end),
                "Q2_Q3_to_0v5": tau * math.log(gate_end / 0.5),
                "Q2_Q3_floating_host_to_0v5": 2 * c * 10000 * math.log(gate_end / 0.5),
                "Q4_to_0v5": c * (10000 * 100000 / 110000) * math.log(q4_end / 0.5),
            }
        )
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report = verify()
    report.update(states=states(), thresholds=thresholds())
    (args.out / "board.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["counts"], report["thresholds"])
