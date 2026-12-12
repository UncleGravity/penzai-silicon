#!/usr/bin/env python3
"""Stage the host bridge and audited KR260 physical I/O assignments for Vivado."""

import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]
WIRING = ROOT / "hardware/targets/kr260-host/pins/interface.json"
PIN_SOURCE = ROOT / "hardware/targets/kr260-host/pins/kr260-pins.json"
SOURCE_MANIFEST = ROOT / "hardware/targets/kr260-host/pins/kr260-source-manifest.json"
BRIDGE = ROOT / "hardware/targets/kr260-host/rtl/stream_link_host.sv"
TOP = ROOT / "hardware/targets/kr260-host/rtl/kr260_timing_top.sv"
BUILD_TCL = ROOT / "hardware/targets/kr260-host/kr260.tcl"
EXPECTED_PORTS = ({f"h2c_data[{index}]" for index in range(32)}
                  | {f"c2h_data[{index}]" for index in range(8)}
                  | {"link_clk", "reset_n", "h2c_valid", "h2c_ready", "c2h_valid", "c2h_ready",
                     "spi_sclk", "spi_mosi", "spi_miso", "spi_cs_n", "irq", "c2h_clk",
                     "if_enable", "if_power_good_n"})


def digest(data):
    return hashlib.sha256(data).hexdigest()


def assignments(wiring, source):
    lookup = {}
    for pin in source["pins"]:
        key = (pin["header"], pin["schematic_contact"])
        if key in lookup:
            raise ValueError(f"Duplicate source header contact: {key}")
        lookup[key] = pin
    ports = []
    for entry in wiring:
        name, direction = entry["port"], entry["direction"]
        pin = lookup[entry["header"], entry["schematic_contact"]]
        ball, bank = pin["fpga_package_ball"], pin["fpga_bank"]
        if (not re.fullmatch(r"[A-Z]+[0-9]+", ball) or bank not in (43, 44, 45)
                or pin["io_standard"] != "LVCMOS33" or pin["io_voltage_nominal_v"] != 3.3
                or direction not in ("input", "output")):
            raise ValueError(f"{name}: unexpected package, bank, direction or I/O voltage")
        ports.append({
            "port": name, "package_pin": ball, "bank": bank, "direction": direction,
            "io_standard": "LVCMOS33", "drive_ma": 4 if direction == "output" else None,
            "slew": "SLOW" if direction == "output" else None,
            "pullup": name == "if_power_good_n",
            "header": pin["header"], "schematic_contact": pin["schematic_contact"],
            "som_net": pin["som_net"], "som_pcb_min_delay_ns": pin["som_pcb_min_delay_ns"],
            "som_pcb_max_delay_ns": pin["som_pcb_max_delay_ns"],
        })
    if len(ports) != 54 or {pin["port"] for pin in ports} != EXPECTED_PORTS:
        raise ValueError("The complete 54-port board interface is required")
    if len({pin["package_pin"] for pin in ports}) != 54:
        raise ValueError("Package pins are assigned more than once")
    irq = next(pin for pin in ports if pin["port"] == "irq")
    if (irq["header"], irq["schematic_contact"], irq["package_pin"], irq["bank"], irq["direction"]) != (
        "J21", 11, "AB14", 44, "output"
    ):
        raise ValueError("Polling hardware requires J21.11 (AB14) as a low output with U2 isolated")
    return sorted(ports, key=lambda pin: pin["port"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/fpga/kr260/input")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "prepare-manifest.json"
    manifest = {"status": "PREPARING"}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    try:
        inputs = {path: path.read_bytes() for path in
                  (WIRING, PIN_SOURCE, SOURCE_MANIFEST, BRIDGE, TOP, BUILD_TCL, Path(__file__).resolve())}
        ports = assignments(json.loads(inputs[WIRING]), json.loads(inputs[PIN_SOURCE]))
        lines = [
            "# Polling motherboard only. AB14 drives low. Remove R80 and isolate U2 before use.",
            "# Candidate 4 mA / SLOW outputs; physical signal integrity remains unqualified.",
            "# Pin and I/O settings only: no timing constraints are asserted here.",
        ]
        for pin in ports:
            target = f'[get_ports {{{pin["port"]}}}]'
            lines += [f'set_property PACKAGE_PIN {pin["package_pin"]} {target}',
                      f'set_property IOSTANDARD LVCMOS33 {target}']
            if pin["direction"] == "output":
                lines += [f"set_property DRIVE 4 {target}", f"set_property SLEW SLOW {target}"]
            if pin["pullup"]:
                lines.append(f"set_property PULLUP TRUE {target}")
        fields = ["port", "package_pin", "bank", "direction", "io_standard", "drive_ma", "slew", "pullup"]
        table = ["\t".join(fields)]
        table += ["\t".join("" if pin[field] is None else str(pin[field]) for field in fields)
                  for pin in ports]
        generated = {"stream_link_host.sv": inputs[BRIDGE],
                     "kr260_timing_top.sv": inputs[TOP], "kr260.tcl": inputs[BUILD_TCL],
                     "pins.xdc": ("\n".join(lines) + "\n").encode(),
                     "expected-ports.tsv": ("\n".join(table) + "\n").encode()}
        for name, data in generated.items():
            (output / name).write_bytes(data)
        if any(path.read_bytes() != data for path, data in inputs.items()):
            raise RuntimeError("Inputs changed during preparation; rerun with stable sources")
        manifest.update(
            status="PREPARED_PHYSICAL_IO_ONLY", port_count=len(ports), ports=ports,
            motherboard="polling-only, U2 isolated, R80 absent, FPGA drives J21.11 low",
            sources={str(path.relative_to(ROOT)): digest(data) for path, data in inputs.items()},
            generated={name: digest(data) for name, data in generated.items()},
            scope="Host bridge, timing fixture, Vivado build Tcl and physical pin settings; no timing closure claim",
            limitations=[
                "Source pin map retains carrier-revision and release caveats from its source manifest.",
                "4 mA SLOW is a candidate setting; the 300 mm HAT ribbon requires electrical validation.",
                "SOM PCB delays are recorded for later accounting, not installed as I/O timing constraints.",
                "Power-good pull-up is diagnostic only; physical ARM plus if_enable controls the buffers.",
            ],
        )
    except (Exception, KeyboardInterrupt) as error:
        manifest.update(status="FAILED", error=str(error) or type(error).__name__)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        parser.exit(1, f"KR260 preparation failed: {manifest['error']}\n")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Prepared {len(ports)} audited physical ports in {output}")


if __name__ == "__main__":
    main()
