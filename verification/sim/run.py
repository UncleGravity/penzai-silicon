"""Run controller, memory-backend, delayed-link, compute and chip behavior suites."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
MAC_TESTS = {
    "exhaustive_terms", "directed_streams", "overflow_sequences",
    "reset_discards_work", "seeded_streams",
}
COMMAND_TESTS = {
    "known_vectors_and_buffer_reuse", "full_buffer_and_length_bounds",
    "malformed_commands_and_payloads", "reset_aborts_transactions",
    "backpressure_and_seeded_streams",
}
LINK_TESTS = {"queued_words_follow_module_edges", "randomized_traffic_and_backpressure",
              "reset_discards_inflight", "timing_profile_guards"}
MEMORY_BACKENDS = {"memory", "memory-ram", "memory-sram"}
MEMORY_WRAPPERS = {"memory-ecp5", "memory-chip"}
MEMORY_TARGETS = MEMORY_BACKENDS | MEMORY_WRAPPERS
COMPUTE_BACKENDS = {"compute-ram", "compute-sram"}
COMPUTE_WRAPPERS = {"compute-ecp5", "compute-chip"}
COMPUTE_TARGETS = COMPUTE_BACKENDS | COMPUTE_WRAPPERS
LINK_TARGETS = {"link", "memory-link", "compute-link"}
COMPUTE_TESTS = {
    "compute_discovery_and_copy", "compute_job_rejections", "compute_crc_faults_and_recovery",
    "compute_stalls_and_commit", "compute_reset_cancels_work", "compute_seeded_jobs",
    "compute_runtime_fault_and_recovery",
}
COMPUTE_LINK_TESTS = {"compute_link_roundtrip", "compute_link_fault_reset"}
OWNERSHIP_TESTS = {
    "host_pipeline_and_handoff", "compute_exclusion_and_final_write_drain",
    "compute_address_faults", "reset_cancels_ownership", "diagnostic_copy_with_stalls",
    "engine_fault_drains_and_latches",
}
MEMORY_TESTS = {
    "discovery_and_packed_readback", "memory_bounds_and_rejections",
    "header_crc_faults_and_recovery", "write_crc_faults_and_visibility",
    "stalls_preserve_frames", "reset_cancels_transactions", "seeded_memory_transactions",
    "pipelined_memory_backpressure",
}
MEMORY_LINK_TESTS = {"memory_roundtrip_and_stalls", "crc_failure_and_reset", "reset_during_transfer",
                     "reset_between_clock_and_sample"}
# Synthetic digital-delay stress cases, never measured electrical board bounds.
LINK_PROFILES = {
    "q1": dict(QUARTER_CYCLES=1, CLOCK_DELAY_PS=11000, FORWARD_DELAY_PS=15000,
               RESET_DELAY_PS=7000, RETURN_CONTROL_DELAY_PS=16000, RETURN_DATA_DELAY_PS=14000),
    "q1-long-return": dict(QUARTER_CYCLES=1, CLOCK_DELAY_PS=11000, FORWARD_DELAY_PS=15000,
                           RESET_DELAY_PS=7000, RETURN_CONTROL_DELAY_PS=32000, RETURN_DATA_DELAY_PS=31000),
    "q1-short-return": dict(QUARTER_CYCLES=1, CLOCK_DELAY_PS=4000, FORWARD_DELAY_PS=15000,
                            RESET_DELAY_PS=7000, RETURN_CONTROL_DELAY_PS=4000, RETURN_DATA_DELAY_PS=4000),
    "q2": dict(QUARTER_CYCLES=2, CLOCK_DELAY_PS=12000, FORWARD_DELAY_PS=25000,
               RESET_DELAY_PS=19000, RETURN_CONTROL_DELAY_PS=31000, RETURN_DATA_DELAY_PS=29000),
    "q25": dict(QUARTER_CYCLES=25, CLOCK_DELAY_PS=13000, FORWARD_DELAY_PS=37000,
                RESET_DELAY_PS=23000, RETURN_CONTROL_DELAY_PS=53000, RETURN_DATA_DELAY_PS=47000),
}


def validate_link_profile(profile):
    """Reject a digital fixture outside its declared setup/hold/reset windows.

    sys_clk is 10 ns; the return snapshot is always 5 ns after phase0.
    The 1 ns guard is a test allocation, not a device spec.
    Endpoint state logic has zero simulated delay; return assignments represent
    its bounded total delay. No analog edge, metastability or STA is simulated.
    """
    if any(type(v) is not int or v < 0 for v in profile.values()) or profile["QUARTER_CYCLES"] < 1:
        raise ValueError("Invalid link divider or delay")
    quarter = 10000 * profile["QUARTER_CYCLES"]
    clock, forward = profile["CLOCK_DELAY_PS"], profile["FORWARD_DELAY_PS"]
    returns = [profile["RETURN_CONTROL_DELAY_PS"], profile["RETURN_DATA_DELAY_PS"]]
    # The HDL continuous assignment is inertial: delaying a clock longer
    # than its high/low pulse would filter out edges, regardless of margins.
    if clock >= 2 * quarter:
        raise ValueError("Inertial clock delay must be shorter than the link half-period")
    margins = {
        "return_setup": 4 * quarter + 5000 - clock - max(returns) - 1000,
        "return_hold": clock + min(returns) - 5000 - 1000,
        "forward_setup": 2 * quarter + clock - forward - 1000,
        "forward_hold": 2 * quarter + forward - clock - 1000,
        "reset_release": 2 * quarter + clock - profile["RESET_DELAY_PS"] - 1000,
    }
    if any(value <= 0 for value in margins.values()):
        raise ValueError("Synthetic link timing profile violates guard: " + str(margins))
    return margins


def check_results(path, required_tests):
    """Require each expected test exactly once, with no failures or skips."""
    cases = ET.parse(path).getroot().findall(".//testcase")
    names = [case.get("name") for case in cases]
    if len(names) != len(required_tests) or set(names) != required_tests:
        raise RuntimeError(f"Required tests did not all run: {names}")
    if any(case.find(tag) is not None for case in cases for tag in ("failure", "error", "skipped")):
        raise RuntimeError("Simulation report contains a failed, errored, or skipped test")
    return len(cases)


def mac_widths(value):
    try:
        act_w, acc_w = map(int, value.split(":"))
        if act_w >= 1 and acc_w > act_w:
            return act_w, acc_w
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("MAC widths must satisfy ACT_W >= 1 and ACC_W > ACT_W")


def design(target, config):
    """Select sources and wiring; test behavior stays in the behavior suites."""
    if target == "ownership":
        return dict(hdl_toplevel="ownership_tb", defines={}, parameters={}, sources=[ROOT / name for name in (
            "hardware/ip/accelerator/core/memory_ownership.sv", "hardware/ip/accelerator/core/memory_copy_engine.sv", "verification/sim/ownership_tb.sv")])
    compute = target in COMPUTE_TARGETS or target == "compute-link"
    if compute:
        target = target.replace("compute-", "memory-", 1)
    if target in MEMORY_TARGETS or target == "memory-link":
        sources = [ROOT / "hardware/ip/accelerator/core/memory_controller.sv"]
        defines, parameters = {}, {}
        if target in MEMORY_BACKENDS:
            parameters["CAPACITY_BYTES"] = config
        top = "memory_controller"
        if target != "memory":
            top = "memory_endpoint"
            sources += [ROOT / name for name in (
                "hardware/ip/accelerator/core/memory_ownership.sv", "hardware/ip/accelerator/core/memory_copy_engine.sv",
                "hardware/ip/accelerator/platform/link_frontend.sv",
                "hardware/ip/accelerator/platform/sram_512x8.sv", "hardware/ip/accelerator/platform/memory_scratchpad.sv",
                "hardware/ip/accelerator/platform/memory_endpoint.sv")]
            if compute and target in MEMORY_BACKENDS:
                parameters["ENABLE_COMPUTE"] = 1
            if target in ("memory-sram", "memory-chip"):
                pdk = Path(os.getenv("PDK_ROOT", ROOT / "artifacts/pdk-18519922")) / os.getenv("PDK", "gf180mcuD")
                sram = os.getenv("SRAM", "gf180mcu_fd_ip_sram")
                if sram not in ("gf180mcu_fd_ip_sram", "gf180mcu_ocd_ip_sram"):
                    raise ValueError("Unsupported SRAM model")
                defines[f"SRAM_{sram}"] = True
                sources.append(pdk / f"libs.ref/{sram}/verilog/{sram}__sram512x8m8wm1.v")
            else:
                defines["BEHAVIORAL_SRAM"] = True
        if target in MEMORY_WRAPPERS or target == "memory-link":
            defines["MEMORY_IMAGE"] = True
            if compute:
                defines["MEMORY_COMPUTE"] = True
            sources.append(ROOT / "hardware/targets/gf180-asic/rtl/chip_core.sv")
            if target != "memory-chip":
                sources.append(ROOT / "hardware/targets/ecp5-accelerator/rtl/ecp5_stream_top.sv")
        if target in MEMORY_WRAPPERS:
            top = "memory_pin_tb"
            sources.append(ROOT / "verification/sim/memory_pin_tb.sv")
        if target == "memory-chip":
            pad = os.getenv("PAD", "gf180mcu_fd_io")
            scl = os.getenv("SCL", "gf180mcu_fd_sc_mcu7t5v0")
            defines.update(MEMORY_CHIP_PADS=True, USE_POWER_PINS=True)
            defines.update({f"PDK_{pdk.name.replace('-', '_')}": True,
                            f"SCL_{scl}": True, f"PAD_{pad}": True})
            sources += [ROOT / "hardware/targets/gf180-asic/rtl/chip_top.sv", pdk / f"libs.ref/{pad}/verilog/{pad}.v"]
            sources += [ROOT / f"hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__{name}/vh/gf180mcu_ws_ip__{name}.v"
                        for name in ("logo", "marker", "qrcode_id", "shuttle_id", "project_id")]
        if target == "memory-link":
            top = "memory_link_tb"
            parameters = dict(LINK_PROFILES[config])
            validate_link_profile(parameters)
            sources += [ROOT / "hardware/targets/kr260-host/rtl/stream_link_host.sv", ROOT / "verification/sim/memory_link_tb.sv"]
        return dict(hdl_toplevel=top, sources=sources, defines=defines, parameters=parameters)
    sources = [ROOT / "hardware/ip/accelerator/core/lowbit_mac.sv"]
    defines, parameters = {}, {}
    top = "lowbit_mac"
    if target == "mac":
        act_w, acc_w = config
        parameters = {"ACT_W": act_w, "ACC_W": acc_w}
    elif target == "engine":
        top = "dot_product_tb"
        sources += [ROOT / name for name in (
            "hardware/ip/accelerator/core/dot_product_engine.sv", "hardware/ip/accelerator/platform/sram_512x8.sv",
            "verification/sim/dot_product_tb.sv")]
        defines["BEHAVIORAL_SRAM"] = True
    elif target == "link":
        top = "link_tb"
        parameters = dict(LINK_PROFILES[config])
        validate_link_profile(parameters)
        sources += [ROOT / name for name in (
            "hardware/ip/accelerator/core/dot_product_engine.sv", "hardware/ip/accelerator/platform/sram_512x8.sv",
            "hardware/targets/kr260-host/rtl/stream_link_host.sv", "hardware/targets/gf180-asic/rtl/chip_core.sv", "hardware/targets/ecp5-accelerator/rtl/ecp5_stream_top.sv",
            "verification/sim/link_tb.sv")]
        defines["BEHAVIORAL_SRAM"] = True
    else:
        top = "chip_stream_tb"
        pdk = Path(os.getenv("PDK_ROOT", ROOT / "artifacts/pdk-18519922")) / os.getenv("PDK", "gf180mcuD")
        scl = os.getenv("SCL", "gf180mcu_fd_sc_mcu7t5v0")
        pad = os.getenv("PAD", "gf180mcu_fd_io")
        sram = os.getenv("SRAM", "gf180mcu_fd_ip_sram")
        if os.getenv("SLOT", "1x0p5") != "1x0p5":
            raise ValueError("The host pad map requires SLOT=1x0p5")
        defines = {f"PDK_{pdk.name.replace('-', '_')}": True,
                   f"SCL_{scl}": True, f"PAD_{pad}": True, f"SRAM_{sram}": True}
        if target == "chip":
            sources += [ROOT / name for name in (
                "hardware/targets/gf180-asic/rtl/chip_top.sv", "hardware/targets/gf180-asic/rtl/chip_core.sv", "hardware/ip/accelerator/core/dot_product_engine.sv",
                "hardware/ip/accelerator/platform/sram_512x8.sv")]
            defines["USE_POWER_PINS"] = True
        else:
            netlist = Path(os.getenv("GATE_NETLIST", ROOT / "final/pnl/chip_top.pnl.v")).resolve()
            if "i_chip_core.sram_0.mem" not in netlist.read_text():
                raise ValueError("Gate netlist is not the SRAM accelerator; build the current chip first")
            sources = [netlist, pdk / f"libs.ref/{scl}/verilog/{scl}.v"]
            if scl != "gf180mcu_as_sc_mcu7t3v3":
                sources.append(pdk / f"libs.ref/{scl}/verilog/primitives.v")
            defines.update(GATE_LEVEL=True, FUNCTIONAL=True)
            if os.getenv("GATE_POWER_PINS", "1") == "1":
                defines["USE_POWER_PINS"] = True
        sources += [ROOT / "verification/sim/chip_stream_tb.sv",
                    pdk / f"libs.ref/{pad}/verilog/{pad}.v",
                    pdk / f"libs.ref/{sram}/verilog/{sram}__sram512x8m8wm1.v"]
        sources += [ROOT / f"hardware/targets/gf180-asic/ip/gf180mcu_ws_ip__{name}/vh/gf180mcu_ws_ip__{name}.v"
                    for name in ("logo", "marker", "qrcode_id", "shuttle_id", "project_id")]
    return dict(hdl_toplevel=top, sources=sources, defines=defines, parameters=parameters)


def simulate(args, config, output):
    from cocotb_tools.runner import get_runner

    selected = design(args.target, config)
    runner = get_runner(args.sim)
    runner.build(**selected, includes=[ROOT / "hardware/targets/gf180-asic/rtl"], build_dir=output / "sim_build",
                 build_args=["--timing", "--assert", "--Wno-fatal"] if args.sim == "verilator" else [],
                 timescale=("1ns", "1ps"), waves=args.waves, always=True)
    # Cocotb imports the test module inside the simulator process.
    sys.path[:0] = [str(ROOT), str(ROOT / "verification/sim")]
    runner.test(hdl_toplevel=selected["hdl_toplevel"],
                test_module=("test_lowbit_mac" if args.target == "mac" else
                             "test_memory_ownership" if args.target == "ownership" else
                             "test_memory_compute" if args.target in COMPUTE_TARGETS else
                             "test_compute_link" if args.target == "compute-link" else
                             "test_memory_controller" if args.target in MEMORY_TARGETS else
                             "test_memory_link" if args.target == "memory-link" else
                             "test_link" if args.target == "link" else "test_dot_product_engine"),
                build_dir=output / "sim_build", test_dir=output, results_xml=str(output / "results.xml"),
                seed=args.seed, extra_env={"TEST_SEED": str(args.seed), "LINK_PROFILE": str(config),
                                          "MEMORY_CAPACITY": str(config if args.target in MEMORY_TARGETS | COMPUTE_TARGETS else 2048),
                                          "MEMORY_BACKEND": "external" if args.target == "memory" else "internal"},
                waves=args.waves)


def run_with_timeout(command, log, timeout):
    """Bound compilation and simulation, and stop their child processes on timeout."""
    with subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                          start_new_session=True) as process:
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            # The worker can exit while a simulator child ignores SIGTERM.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        if returncode:
            raise subprocess.CalledProcessError(returncode, command)


def run(args, config):
    output = ROOT / "build/tests" / args.target
    if args.target in LINK_TARGETS:
        output /= config
    elif args.target in MEMORY_TARGETS | COMPUTE_TARGETS:
        output /= str(config)
    elif config:
        output /= f"{config[0]}x{config[1]}"
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    selected = design(args.target, config)
    command = [sys.executable, str(Path(__file__).resolve()), args.target,
               "--sim", args.sim, "--seed", str(args.seed), "--timeout", str(args.timeout)]
    if args.target in LINK_TARGETS:
        command += ["--link-profile", config]
    elif args.target in MEMORY_BACKENDS | COMPUTE_BACKENDS:
        command += ["--memory-capacity", str(config)]
    elif args.target in MEMORY_WRAPPERS | COMPUTE_WRAPPERS:
        pass  # Pin wrappers use the hardware's fixed 2 KiB configuration.
    elif config:
        command += ["--config", f"{config[0]}:{config[1]}"]
    if args.waves:
        command.append("--waves")
    inputs = selected["sources"] + [Path(__file__).resolve(), ROOT / "flake.nix", ROOT / "flake.lock",
                                    ROOT / "model/lowbit_mac.py"]
    if args.target == "ownership":
        inputs += [ROOT / "verification/sim/test_memory_ownership.py"]
    elif args.target in COMPUTE_TARGETS:
        inputs += [ROOT / name for name in ("verification/sim/test_memory_compute.py", "verification/sim/memory_host.py",
                                           "model/memory_transfer.py")]
    elif args.target == "compute-link":
        inputs += [ROOT / name for name in ("verification/sim/test_compute_link.py", "verification/sim/link_host.py",
                                           "verification/sim/test_memory_link.py",
                                           "model/memory_transfer.py")]
    elif args.target in MEMORY_TARGETS:
        inputs += [ROOT / name for name in ("verification/sim/test_memory_controller.py", "verification/sim/memory_host.py",
                                           "model/memory_transfer.py")]
    elif args.target == "memory-link":
        inputs += [ROOT / name for name in ("verification/sim/test_memory_link.py", "verification/sim/link_host.py",
                                           "model/memory_transfer.py")]
    elif args.target == "mac":
        inputs += [ROOT / "verification/sim/test_lowbit_mac.py"]
    elif args.target == "link":
        inputs += [ROOT / "verification/sim/test_link.py", ROOT / "verification/sim/link_host.py", ROOT / "model/stream_protocol.py"]
    else:
        inputs += [ROOT / name for name in ("verification/sim/test_dot_product_engine.py", "verification/sim/stream_host.py",
                                          "model/stream_protocol.py")]
    if args.target in ("chip", "memory-chip", "compute-chip"):
        inputs.append(ROOT / "hardware/targets/gf180-asic/rtl/platform/chip_config.svh")
    simulator = ["iverilog", "-V"] if args.sim == "icarus" else ["verilator", "--version"]
    record = dict(target=args.target, config=config, simulator=args.sim, seed=args.seed, waves=args.waves,
                  timeout_seconds=args.timeout, defines=selected["defines"], parameters=selected["parameters"], status="running", command=command,
                  environment={key: os.environ[key] for key in (
                      "PDK_ROOT", "PDK", "SCL", "PAD", "SRAM", "SLOT", "GATE_NETLIST", "GATE_POWER_PINS")
                      if key in os.environ},
                  source_sha256={str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs},
                  python=sys.version, cocotb=importlib.metadata.version("cocotb"),
                  simulator_version=subprocess.check_output(simulator, stderr=subprocess.STDOUT, text=True).splitlines()[0])
    report = output / "run.json"
    report.write_text(json.dumps(record, indent=2) + "\n")
    print(f"{args.target}: {output.relative_to(ROOT)}", flush=True)
    try:
        with (output / "runner.log").open("w") as log:
            run_with_timeout(command + ["--worker", str(output)], log, args.timeout)
        required = (OWNERSHIP_TESTS if args.target == "ownership" else
                    COMPUTE_TESTS if args.target in COMPUTE_TARGETS else
                    COMPUTE_LINK_TESTS if args.target == "compute-link" else
                    MEMORY_TESTS if args.target in MEMORY_TARGETS else
                    MEMORY_LINK_TESTS if args.target == "memory-link" else
                    MAC_TESTS if args.target == "mac" else
                    LINK_TESTS if args.target == "link" else COMMAND_TESTS)
        record["tests"] = check_results(output / "results.xml", required)
        record["status"] = "passed"
        print(f"  {record['tests']} tests passed", flush=True)
    except Exception as error:
        record.update(status="failed", error=str(error))
        print((output / "runner.log").read_text()[-12000:], file=sys.stderr)
        raise
    finally:
        report.write_text(json.dumps(record, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("mac", "engine", "link", "chip", "gate",
                                           "memory", "memory-ram", "memory-sram", "memory-link",
                                           "memory-ecp5", "memory-chip", "ownership",
                                           "compute-ram", "compute-sram", "compute-ecp5", "compute-chip", "compute-link"))
    parser.add_argument("--sim", choices=("icarus", "verilator"), default=os.getenv("SIM", "icarus"))
    parser.add_argument("--seed", type=int, default=int(os.getenv("SEED", "1")))
    parser.add_argument("--waves", action="store_true", default=os.getenv("WAVES", "0") == "1")
    parser.add_argument("--config", action="append", type=mac_widths, metavar="ACT_W:ACC_W",
                        help="MAC widths; may be repeated")
    parser.add_argument("--link-profile", choices=tuple(LINK_PROFILES), action="append",
                        help="Synthetic delayed link profile; default runs all profiles")
    parser.add_argument("--memory-capacity", type=int, action="append", metavar="BYTES",
                        help="Memory backend capacity, a multiple of 2048; default tests 2048 and 4096; may be repeated")
    parser.add_argument("--timeout", type=float, default=float(os.getenv("TIMEOUT", "180")))
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.config and args.target != "mac":
        parser.error("Only the MAC has configurable widths")
    if args.link_profile and args.target not in LINK_TARGETS:
        parser.error("Link delay profiles apply only to the link target")
    if args.memory_capacity and (args.target not in MEMORY_BACKENDS | COMPUTE_BACKENDS or any(
            size < 2048 or size > 0xfffff800 or size % 2048 for size in args.memory_capacity)):
        parser.error("Memory backend capacities must be positive multiples of 2048 fitting 32 bits")
    if args.timeout <= 0:
        parser.error("The timeout must be positive")
    if args.target in LINK_TARGETS:
        configs = args.link_profile or list(LINK_PROFILES)
    elif args.target in MEMORY_BACKENDS | COMPUTE_BACKENDS:
        configs = args.memory_capacity or [2048, 4096]
    elif args.target in MEMORY_WRAPPERS | COMPUTE_WRAPPERS:
        configs = [2048]
    else:
        configs = args.config or ([(8, 32), (8, 9), (1, 2), (4, 8)] if args.target == "mac" else [None])
    if args.worker:
        simulate(args, configs[0], args.worker)
    else:
        for config in configs:
            run(args, config)


if __name__ == "__main__":
    main()
