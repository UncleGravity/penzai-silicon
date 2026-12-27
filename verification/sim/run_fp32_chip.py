#!/usr/bin/env python3
"""Verify the powered Profile-2 FP32 chip_top (RTL or gate netlist) with real OCD pads & 16x SRAMs."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from cocotb_tools.runner import Icarus, get_runner

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "verification/sim")]
from run import check_results

PROFILE2_RTL = [
    "hardware/ip/accelerator/core/fp32_weight_unpack.sv",
    "hardware/ip/accelerator/core/fp32_block_scaler.sv",
    "hardware/ip/accelerator/core/fp32_epilogue.sv",
    "hardware/ip/accelerator/core/fp32_matmul_engine.sv",
    "hardware/ip/accelerator/core/fp32_memory_controller.sv",
    "hardware/ip/accelerator/platform/link_frontend.sv",
    "hardware/ip/accelerator/platform/fp32_bank_arbiter.sv",
    "hardware/ip/accelerator/platform/matmul_scratchpad.sv",
    "hardware/ip/accelerator/platform/fp32_matmul_endpoint.sv",
    "hardware/targets/gf180-asic/rtl/chip_core.sv",
    "hardware/targets/gf180-asic/rtl/chip_top.sv",
]


class PowerIcarus(Icarus):
    """Enable the bench's time-limited VCD dump. Cocotb defaults to -none or -fst."""

    def _test_command(self):
        commands = super()._test_command()
        for command in commands:
            command.append("-vcd")
        return commands


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_simulator(runner, sources, top, output, defines, slots=None, waves=False):
    # A restored netlist can be older than sim.vvp. Timestamps also miss changed defines and SLOTS.
    runner.build(
        sources=sources,
        hdl_toplevel=top,
        defines=defines,
        includes=[ROOT / "hardware/targets/gf180-asic/rtl", ROOT / "hardware/targets/gf180-asic/rtl/platform"],
        parameters={"SLOTS": slots} if slots else {},
        build_dir=output / "sim_build",
        always=True,
        waves=waves,
        timescale=("1ns", "1ps"),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlist", type=Path, help="Optional powered chip_top.pnl.v gate netlist")
    parser.add_argument("--phase-gates", action=argparse.BooleanOptionalAction,
                        help="Gate the ASIC datapath clocks (default on for RTL, fixed by a netlist)")
    parser.add_argument("--array", type=int, nargs="?", const=2, choices=(2, 4, 8),
                        help="Simulate 2, 4, or 8 powered packages sharing one link")
    parser.add_argument("--waves", action="store_true", help="Save FST waveforms")
    parser.add_argument("--power-activity", action="store_true", help="Trace one busy compute/write burst")
    parser.add_argument("--startup", action="store_true", help="Run single-chip startup and recovery checks")
    parser.add_argument("--bridge", type=Path, help="Staged bridge and tests for the full AXI to powered package replay")
    parser.add_argument("--host-rtl", type=Path, help="Override KR260 RTL for a bridge comparison")
    parser.add_argument("--half-rate", action="store_true", help="Run the bridge fixture at 12.5 MHz")
    parser.add_argument("--bridge-recovery", action="store_true",
                        help="Interrupt live AXI/package transactions and verify rearm after each fault")
    parser.add_argument("--output", type=Path, default=ROOT / "build/tests/fp32-chip")
    args = parser.parse_args()
    if args.startup and (args.bridge or args.array or args.power_activity):
        parser.error("--startup requires a single package without bridge or power activity")
    if (args.bridge_recovery or args.host_rtl or args.half_rate) and not args.bridge:
        parser.error("--bridge-recovery, --half-rate and --host-rtl require --bridge")
    if args.bridge and (not args.netlist or args.array or args.waves or args.power_activity):
        parser.error("--bridge requires one powered gate netlist without waveform capture")
    if args.power_activity and (not args.netlist or args.array or args.waves):
        parser.error("--power-activity requires one powered gate netlist and a dedicated VCD")

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    pdk = Path(os.environ.get("PDK_ROOT", ROOT / "artifacts/pdk-18519922")) / "gf180mcuD/libs.ref"
    models = [
        pdk / "gf180mcu_ocd_io/verilog/gf180mcu_ocd_io.v",
        pdk / "gf180mcu_ocd_ip_sram/verilog/gf180mcu_ocd_ip_sram__sram1024x8m8wm1.v",
    ]
    markers = [
        ROOT / f"hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__{name}/vh/gf180mcu_ws_ip__{name}.v"
        for name in ("logo", "marker", "qrcode_id", "shuttle_id", "project_id")
    ]
    defines = {
        "FP32_MATMUL_IMAGE": 1,
        "FIVE_FEED_PADS": 1,
        "MATMUL_SINGLE_LOAD_INGRESS": 1,
        "SYNCHRONOUS_STATE_RESET": 1,
        "SRAM_gf180mcu_ocd_ip_sram": 1,
        "USE_POWER_PINS": 1,
        "PAD_gf180mcu_ocd_io": 1,
        "SCL_gf180mcu_as_sc_mcu7t3v3": 1,
        "PDK_gf180mcuD": 1,
        "FUNCTIONAL": 1,
    }
    if args.netlist and args.phase_gates is not None:
        parser.error("Clock gating is fixed in a gate netlist. Select a clock mode for RTL only.")
    if not args.netlist and args.phase_gates is not False:
        defines["FP32_PHASE_GATES"] = 1
    cells = pdk / "gf180mcu_as_sc_mcu7t3v3/verilog/gf180mcu_as_sc_mcu7t3v3.v"
    if args.netlist:
        sources = [args.netlist.resolve(strict=True), cells]
        defines["MATMUL_GATE_CHIP"] = 1
    else:
        defines["ASIC_RETURN_STAGGER"] = 1
        sources = [ROOT / p for p in PROFILE2_RTL] + [cells]

    sources += models + markers + [ROOT / "verification/sim/matmul_chip_tb.sv"]
    top = "matmul_chip_array_tb" if args.array else "matmul_chip_tb"
    test_module = "test_fp32_chip_array" if args.array else "test_fp32_chip"
    if args.bridge:
        top = "kr260_bridge_pins_tb"
        host = ROOT / "hardware/targets/kr260-host"
        bridge = args.bridge.resolve()
        sys.path.insert(0, str(host))
        from matrix_smoke import vectors

        defines.update(POWERED_BRIDGE=1, HOST_PHASE_SWEEP=1, HOST_DELAYED_CLOCK=1, HOST_DUTY_CLOCK=1)
        fixture = bridge / f"tests/{top}.sv"
        import bridge_recovery
        if args.half_rate:
            fixture = bridge_recovery.half_rate(fixture, output)
        if args.bridge_recovery:
            fixture = bridge_recovery.extend_fixture(fixture, output)
        host_rtl = (args.host_rtl or host / "rtl").resolve()
        bridge_sources = [
            fixture, bridge / "fpga/bridge/kr260_asic_bridge_top.v", bridge / "fpga/bridge/axi_asic_bridge.sv",
            host_rtl / "kr260_sample_clock.sv", host_rtl / "stream_link_host.sv",
        ]
        sources += bridge_sources
    elif args.startup:
        test_module = "fp32_startup"
        expected = {"powered_startup_recovery"}
    elif args.power_activity:
        defines["CAPTURE_POWER"] = 1
        test_module = "fp32_power"
        expected = {"powered_tile_overlap"}
    elif args.array:
        sources.append(ROOT / "verification/sim/matmul_chip_array_tb.sv")
        expected = {"powered_profile2_packages_share_link"}
    else:
        expected = {
            "powered_profile2_pads_and_protocols",
            "powered_profile2_all_formats_and_accumulate",
        }

    engine = ROOT / "hardware/ip/accelerator/core/fp32_matmul_engine.sv"
    dual = (".engine.run_pair " in args.netlist.read_text() if args.netlist
            else "wire pair_active =" in engine.read_text())
    report = {
        "status": "RUNNING",
        "netlist": str(args.netlist.resolve()) if args.netlist else None,
        "mode": "powered_gate" if args.netlist else "powered_rtl",
        "phase_gates": None if args.netlist else "FP32_PHASE_GATES" in defines,
        "chips": args.array or 1,
        "lanes": 32 if dual else 16,
        "profile": 2,
    }
    if args.netlist:
        report["netlist_sha256"] = digest(args.netlist)
    try:
        (output / "results.xml").unlink(missing_ok=True)
        runner = PowerIcarus() if args.power_activity else get_runner("icarus")
        build_simulator(runner, sources, top, output, defines, args.array, args.waves)
        if args.netlist and digest(args.netlist) != report["netlist_sha256"]:
            raise RuntimeError("Gate netlist changed while compiling")
        if args.bridge:
            report["link_mhz"] = 12.5 if args.half_rate else 25
            entries = vectors()
            report["bridge_sha256"] = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in bridge_sources}
            if args.bridge_recovery:
                cases = bridge_recovery.run(output, entries)
                report.update(mode="powered_bridge_recovery", status="PASS", tests_passed=len(cases), cases=cases)
                return
            stimulus = output / "vectors.txt"
            stimulus.write_text("".join(f"{op} {value:08x}\n" for op, value in entries))
            with (output / "bridge.log").open("w") as log:
                subprocess.run(["vvp", "sim_build/sim.vvp", f"+vectors={stimulus}"], cwd=output,
                               stdout=log, stderr=subprocess.STDOUT, check=True)
            tx = sum(op == "TX" for op, _ in entries)
            message = f"PASS powered Rev 3 bridge replay: {tx} TX words, {len(entries)-tx} RX bytes"
            if message not in (output / "bridge.log").read_text().splitlines():
                raise RuntimeError("Incomplete powered bridge replay")
            print(message)
            report.update(mode="powered_bridge", status="PASS", tests_passed=1)
            return
        runner.test(
            hdl_toplevel=top,
            test_module=test_module,
            build_dir=output / "sim_build",
            test_dir=output,
            waves=args.waves,
            results_xml=str(output / "results.xml"),
            seed=1,
            extra_env={"MEMORY_BACKEND": "internal", "MEMORY_CAPACITY": "16384"},
        )
        report["tests_passed"] = check_results(output / "results.xml", expected)
        report["status"] = "PASS"
    except BaseException as err:
        report.update(status="FAIL", error=str(err))
        raise
    finally:
        (output / "run.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
