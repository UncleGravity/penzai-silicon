"""Check the last forwarded clock pulse for each software reset/disable phase.

This is a digital test of normal AXI commands at the KR260 pins. Emergency
clock/rail faults and the behavior of a disconnected motherboard are separate.
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

from implement import ROOT, digest

# Reuse the clock models, production bridge, AXI tasks and 4+4 startup
# assertions. Replace the bench scenario so stopped clocks may stay low.
TEST = r"""
    time rise, width, warm_stop;
    // Challenge the actual +7.5 ns sampler with an unusable byte and even
    // a spurious VALID. Look after phase-1 bookkeeping, before the next fall.
    integer settle = 0, ignored = 0;
    always @(posedge link_clk) begin
        if (!reset_n) settle = 0;
        else if (settle < 4) begin
            c2h_data = 'x;
            c2h_valid = 1;
            #(SETTLE_PS);
            if (dut.u_host.sampled_c2h_data !== 8'hxx || dut.u_host.sampled_c2h_valid !== 1 ||
                {dut.link_active, c2h_ready, dut.rx_valid} !== 3'b000)
                $fatal(1, "Settling byte escaped or missed the host sampler");
            c2h_data = 0;
            c2h_valid = 0;
            settle++;
            ignored++;
        end
    end
    always @(posedge aclk)
        if (wr && awready && wready && addr == 4 && wr_data == 3 && reset_n)
            warm_stop = $time;
    always @(negedge reset_n) if (warm_stop != 0) begin
        if (link_clk !== 0) $fatal(1, "Reset asserted while clock high");
        $display("WARM_ASSERT_PS=%0d", $time - warm_stop);
    end
    always @(posedge link_clk) if (warm_stop != 0) begin
        $display("WARM_RESTART_PS=%0d", $time - warm_stop);
        warm_stop = 0;
    end
    always @(posedge link_clk) rise = $time;
    always @(negedge link_clk) width = $time - rise;
    initial begin #100000000; $fatal(1, "Clock stop timed out"); end
    initial begin
        repeat (5) @(negedge aclk);
        aresetn = 1;
        repeat (30) @(negedge aclk);
        allow_lock = 1;
        write('h04, 3);
        startup();
        for (int ctrl = 0; ctrl < 4; ctrl++) begin
            if (ctrl == 2) continue; // stays enabled, no reset
            for (int offset = 0; offset < PHASES; offset++) begin
                @(posedge link_clk);
                repeat (offset) @(posedge aclk);
                write('h04, ctrl);
                wait (reset_n === 0 && link_clk === 0);
                #1;
                $display("STOP ctrl=%0d phase=%0d high_ps=%0d", ctrl, offset, width);
                if (ctrl != 3) begin
                    check_off();
                    write('h04, 3);
                end
                startup();
            end
        end
        $display("ALL_RESTARTS_COMPLETE ignored=%0d", ignored);
        $finish;
    end
endmodule
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", type=Path, required=True, help="Staged bridge and tests")
    parser.add_argument("--host-rtl", type=Path, default=ROOT / "hardware/targets/kr260-host/rtl")
    parser.add_argument("--profile", choices=("centered", "bringup", "legacy"), default="legacy")
    parser.add_argument("--legacy-irq-input", action="store_true",
                        help="Use the original input-only Penzai wrapper, fixture and IRQ filter")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "stop.json").unlink(missing_ok=True)
    slow = args.profile == "bringup"
    phases = 8 if slow else 4
    high = {"centered": 23500, "bringup": 43000, "legacy": 23000}[args.profile]
    constants = f"""
    localparam integer PHASES = {phases}, HIGH_PS = {high};
    localparam integer SETTLE_PS = {22000 if slow else 12000};
    localparam integer MAX_WAIT = {8 if slow else 5}, EARLY_CYCLES = {10 if slow else 7};
    """
    host = args.host_rtl.resolve()
    bridge = args.bridge.resolve() / "fpga/bridge"
    fixture = args.bridge.resolve() / "tests/kr260_bridge_pins_tb.sv"
    source = fixture.read_text()
    marker = "    time last_rise = 0,"
    if source.count(marker) != 1:
        raise ValueError(f"Review updated clock fixture {fixture}")
    (work / "stop.sv").write_text(source.split(marker)[0] + constants + TEST)
    inputs = [
        bridge / "kr260_asic_bridge_top.v",
        bridge / "axi_asic_bridge.sv",
        host / "kr260_sample_clock.sv",
        host / "stream_link_host.sv",
    ]
    if args.legacy_irq_input:
        inputs.append(host / "irq_level_filter.sv")

    def simulate(name):
        cmd = [
            "iverilog",
            "-g2012",
            "-DHOST_PHASE_SWEEP",
            "-DHOST_DELAYED_CLOCK",
            "-DHOST_DUTY_CLOCK",
            "-s",
            "kr260_bridge_pins_tb",
            "-o",
            f"{name}.vvp",
            f"{name}.sv",
            *inputs,
        ]
        subprocess.run(cmd, cwd=work, check=True)
        log = work / f"{name}.log"
        with log.open("w") as f:
            subprocess.run(["vvp", f"{name}.vvp"], cwd=work, stdout=f, stderr=subprocess.STDOUT, check=True)
        return log.read_text()

    text = simulate("stop")
    rows = [tuple(map(int, r)) for r in re.findall(r"STOP ctrl=(\d+) phase=(\d+) high_ps=(\d+)", text)]
    if [(c, p) for c, p, _ in rows] != [
        (c, p) for c in (0, 1, 3) for p in range(phases)
    ] or f"ALL_RESTARTS_COMPLETE ignored={4 * (1 + len(rows))}\n" not in text:
        raise ValueError("Incomplete clock stop or restart coverage")
    restarts = [int(t) for t in re.findall(r"WARM_RESTART_PS=(\d+)", text)]
    assertions = [int(t) for t in re.findall(r"WARM_ASSERT_PS=(\d+)", text)]
    if assertions != [10000] * phases or restarts != [121000 if slow else 111000] * phases:
        raise ValueError(f"Unexpected warm reset guard or restart: {assertions}, {restarts}")
    widths = {c: [t for cmd, _, t in rows if cmd == c] for c in (0, 1, 3)}
    skew = ROOT / "verification/sim/bridge_ctrl_skew.svh"
    prefix = source.split(marker)[0]
    for original, updated in [
        ("reg wr = 0, rd = 0;", "reg wr = 0, rd = 0, aw = 0, w = 0, bready = 1;"),
        (".s_axi_awvalid(wr)", ".s_axi_awvalid(aw || wr)"),
        (".s_axi_wvalid(wr)", ".s_axi_wvalid(w || wr)"),
        (".s_axi_bready(1'b1)", ".s_axi_bready(bready)"),
    ]:
        if prefix.count(original) != 1:
            raise ValueError(f"Review updated AXI fixture {fixture}")
        prefix = prefix.replace(original, updated)
    (work / "skew.sv").write_text(prefix + constants + skew.read_text())
    result = {
        "scope": __doc__,
        "irq_mode": "legacy_input" if args.legacy_irq_input else "polling_guard",
        "high_ps_by_ctrl": widths,
        "warm_restart_ps": restarts,
        "warm_assert_ps": assertions,
        "profile": args.profile,
        "expected_high_ps": high,
        "restarts": len(rows),
        "ignored_settling_samples": 4 * (1 + len(rows)),
        "inputs": {str(p): digest(p) for p in [fixture, skew, *inputs]},
    }
    print(widths)
    if any(t != high for _, _, t in rows):
        raise SystemExit("Controlled shutdown shortened a forwarded clock pulse")
    matched = re.search(
        r"PASS (\d+) accepts, (\d+) responses, (\d+) pulses, (\d+) maximum added cycles", simulate("skew")
    )
    if not matched:
        raise ValueError("Incomplete AXI timing sweep")
    result["skew"] = dict(
        zip(("writes", "responses", "pulses", "max_extra_cycles"), map(int, matched.groups()))
    )
    print(matched[0])
    (work / "stop.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
