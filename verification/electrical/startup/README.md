# Power sequencing and isolation

The board and partial-power scripts exercise the single-supply simulation fixture. Rebuild the board checks and sweep each domain independently for a split-supply carrier. Include supply tracking, source ramp and loss of either rail. See [board requirements](../../../releases/gf180mcu/README.md).

Run from the project root in the usual tool shell with Icarus Verilog and ngspice 47. The bridge test uses a sibling Penzai checkout. The DC test needs the three normalized, LVS-matched pads and their extraction manifest. Set `GDS_REVIEW` to the [physical verification](../../physical/README.md) output directory from `make verify-gds` for the same layout.

```sh
out=build/verification/startup
python3 verification/electrical/startup/board.py --out "$out"
python3 verification/electrical/startup/bridge.py --out "$out/bridge" --penzai ../penzai
python3 verification/electrical/startup/partial.py --out "$out/partial" \
  --pex "${GDS_REVIEW:?Select the physical verification output}/direct"
```

## What these checks establish

- `board.py` reads the KiCad pad connections, follows the 52 application signals through their series resistors, checks the switch poles, buffer directions, grounds, CS bias and ECP5 pin supply, and enumerates 32 ideal combinations of power, switch and enable. The input called `requested` is the actual enable pin level. A high request with a dead socket is an injected fault. PG divider outputs include initial resistor tolerance and pin leakage. The single-pole gate estimates cover typical capacitance and two sensitivities.
- `bridge.py` runs Penzai’s standard pin test and reuses its DUT, simulation clocks, assertions and bus tasks for a separate sweep at the FPGA PG input. It injects 200 disturbances at five startup, reset and transfer stages. The expected revoke time starts at the digital pin, after power detection and the analog switching path. No clock jitter or metastability is modeled.
- `partial.py` sweeps the tied core and I/O supplies of one extracted receiver from 0 to 3.45 V. Inspect the ARM and DISARM cases separately from enabled-driver faults. The positive sign of `into_rail_uA` means the forced rail sinks current. The local-bias case represents changing SW2 pin 6 to the socket supply. It exercises only the CS pull, omitting the LED and other socket loads.

## Operating boundary

For the [fixture](../../../hardware/boards/bringup.md), keep SW2 in DISARM through startup, shutdown, module changes and host configuration. The FPGA cannot see SW2. Switching to ARM with a pending request can bypass the intended settle interval.

The [TPS25947 data sheet](https://www.ti.com/lit/ds/symlink/tps25947.pdf) gives U12's PG thresholds, leakage and deglitch. The [DMN26D0UT data sheet](https://www.diodes.com/datasheet/download/DMN26D0UT.pdf) gives the typical input capacitance under its own test conditions. Neither a PG indication nor an RC estimate guarantees the 3 V die floor or isolation on sudden supply loss. The [LVC245A](https://www.ti.com/lit/ds/symlink/sn74lvc245a.pdf) and [LVC541A](https://www.ti.com/lit/ds/symlink/sn74lvc541a.pdf) partial-power specifications apply at the stated supply conditions.

Treat the DC sweeps below the characterized supply range as sensitivity tests. The driver resistance approximates small-signal behavior near a driven level. During severe faults the buffer will not behave like a 10 Ω ideal source. Neither those current estimates nor an independently clamped rail predict the voltage of an unpowered full module. Measure the dummy socket before installing a chip. A complete fault study also needs source decay, isolation delays, the power switch's actual response, output impedance versus bias and temperature, and the attached module's load.
