# Power sequencing and isolation

For Shohin, pair the FPGA test below with the [carrier supply checks](../../boards/power/README.md) and [bench sequence](../../../hardware/boards/shohin/host.md#bench-checks). The SW2 switch described below belongs only to the single-supply fixture.

## Test the KR260 bridge

Run this digital fault test from the project root. It uses the public 25 MHz FPGA sources and Icarus.

```sh
nix develop .#core --command python3 verification/electrical/startup/bridge.py --out build/verification/startup/bridge
```

[`bridge.py`](bridge.py) checks the pins, then injects 200 pulses at the FPGA’s
power-good input during startup, reset and transfers. A pulse that misses the
100 MHz sampling edge can go undetected. For a sampled fault, the bridge must
disable the interface one clock after detection and wait for software to rearm it.
Timing starts at the FPGA pin and excludes analog detection and switching delays,
clock jitter and metastability.

## Single-supply fixture only

Run `board.py` against the [restored KiCad files](../../boards/legacy/README.md). Skip `make pcb-fixtures` if they already exist. For the partial-power DC sweep, use the physical shell with ngspice 47 and the pinned PDK. Set `GDS_REVIEW` to the [physical review](../../physical/README.md) directory containing three normalized, LVS-matched pads and the extraction manifest from `make verify-gds`.

```sh
make pcb-fixtures
out=build/verification/startup
python3 verification/electrical/startup/board.py --out "$out"
python3 verification/electrical/startup/partial.py --out "$out/partial" \
  --pex "${GDS_REVIEW:?Select the physical verification output}/direct"
```

- `board.py` reads the KiCad pad connections, follows the 52 application signals through their series resistors, checks the switch poles, buffer directions, grounds, CS bias and ECP5 pin supply, and enumerates 32 ideal combinations of power, switch and enable. The input called `requested` is the actual enable pin level. A high request with a dead socket is an injected fault. PG divider outputs include initial resistor tolerance and pin leakage. The single-pole gate estimates cover typical capacitance and two sensitivities.
- `partial.py` sweeps the tied core and I/O supplies of one extracted receiver from 0 to 3.45 V. Inspect the ARM and DISARM cases separately from enabled-driver faults. The positive sign of `into_rail_uA` means the forced rail sinks current. The local-bias case represents changing SW2 pin 6 to the socket supply. It exercises only the CS pull, omitting the LED and other socket loads.

### Fixture operating limits

For the [fixture](../../boards/legacy/README.md), keep SW2 in DISARM through startup, shutdown, module changes and host configuration. The FPGA cannot see SW2. Switching to ARM with a pending request can bypass the intended settle interval.

The [TPS25947 data sheet](https://www.ti.com/lit/ds/symlink/tps25947.pdf) gives U12's PG thresholds, leakage and deglitch. The [DMN26D0UT data sheet](https://www.diodes.com/datasheet/download/DMN26D0UT.pdf) gives the typical input capacitance under its own test conditions. Neither a PG indication nor an RC estimate guarantees the 3 V die floor or isolation on sudden supply loss. The [LVC245A](https://www.ti.com/lit/ds/symlink/sn74lvc245a.pdf) and [LVC541A](https://www.ti.com/lit/ds/symlink/sn74lvc541a.pdf) partial-power specifications apply at the stated supply conditions.

Treat the DC sweeps below the characterized supply range as sensitivity tests. The driver resistance approximates small-signal behavior near a driven level. During severe faults the buffer will not behave like a 10 Ω ideal source. Neither those current estimates nor an independently clamped rail predict the voltage of an unpowered full module. Check the fixture with dummy loads. Never install Shohin in it. A complete fault study also needs source decay, isolation delays, the power switch's actual response, output impedance versus bias and temperature, and the attached module's load.
