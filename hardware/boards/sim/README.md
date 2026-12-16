# Fixed-supply fixture simulation

For the split-supply board use the [P4 carrier checks](../shohin/README.md). The studies below use the older motherboard and ECP5 module.

`make pcb-legacy-sim` loads both boards in KiCad, checks the FPGA assignments and extracts 52 module and 154 motherboard networks. The polling revision adds a guard and three series RC branches. The check verifies these against the staged host and the saved routes. The November 27 [reference](link/retained-sherry.json) describes the earlier R80 board. Apply the [300 mm coupling adjustments](link/polling_timing.py) after the routed Penzai bridge review. This step verifies the board and FPGA launch hashes. A changed route or different cable requires a new channel study.

The reference ground and power return models in `power/` accept native board paths. Run `socket_planes.py extract BOARD carrier|cob|ecp5 --output FILE` in KiCad Python, then `socket_plane_study.py --help` using the [pinned numerical environment](solver-requirements.txt). The Run 2 CoB PCB must match the [pinned input](../shared/references/cob/manifest.json). The USB field models in `usb/` use the ECP5 eight-layer stackup and native geometry. Run `extract.py --output build/boards/usb/native.json` with KiCad Python before a pad study. Create the output directory first.

`make pcb-em` exposes the optional gerber2ems/openEMS calibration stages. The retained calibration reached the simulation iteration limit. The EM example does not qualify either PCB. [EM reproduction](em/README.md)

## Warm-reset channel

[reset_channel.py](link/reset_channel.py) checks AG14 through J21.7, U8, R67, J1.7 and the CoB to the extracted reset pad. The commands below use the repaired layout and the verified guarded bridge IBIS. Specify the matching layout and filled GDS together. The standalone script retains the phase 2 warm-reset control defaults for historical comparisons. Save [TI’s SN74LVC541A IBIS archive](https://www.ti.com/lit/zip/scem198) as `build/verification/phase3/reset-channel/scem198.zip`. The helper verifies the model. It first looks for hash-checked simulation utilities in the local review bundle under `artifacts/releases/rev3-dec7/inputs/reset`, then in the full Git history. A shallow clone needs that bundle.

```sh
s=hardware/boards/sim/link/reset_channel.py
b=${PROFILE2_BUILD:?Select the routed build}
gds="$b/backend-final/final/gds/chip_top.gds"
out=${REVIEW_OUT:?Choose a fresh evidence directory}/reset
host=${BRIDGE_ROUTE:?Select the matching Vivado route}/host.ibs
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 "$s" extract --out "$out"
python3 "$s" models --host "$host" --out "$out" --ti-archive build/verification/phase3/reset-channel/scem198.zip
# Continue in the pinned ASIC development shell.
python3 "$s" solver --out "$out"
python3 "$s" pex --out "$out" --build "$b" --gds "$gds"
python3 "$s" simulate --host "$host" --out "$out" --build "$b" --gds "$gds"
python3 "$s" simulate --host "$host" --cross-passives --out "$out" --build "$b" --gds "$gds"
```

The fitted [R67](../manufacturing.md#assembly-and-sourcing) is 47 Ω. Add `--series 0` for the old jumper. In addition to the 1% endpoints, test 46.0553 and 47.9447 Ω to bound initial tolerance and ±100 ppm/°C over a 100 °C change from 25 °C. These independent worst cases are sensitivity checks.

`summary.json` records the fitted resistor. The series override writes separate results. Repeat both simulation commands with 46.53 and 47.47 Ω to bracket 1% tolerance. `--shunt-pf 10` or `15` models a capacitor at RN20.1 with its 10 kΩ pull-down retained. Replace `simulate` with `report` to reread the saved cases. The paired study covers nine timing corners. The separate sensitivity report varies the passive assumptions independently at maximum extracted RC. Check both reports for rail excursions, pin recrossings and the internal Y result. A failed simulator timestep is retained. The report lists the two completed steps used for refinement for each case. A single Y transition permits conditional timing analysis even if the pin screen needs review. The isolated ngspice sidewall correction and ±0.30 V pad screen are diagnostics. They do not establish a 3.3 V transient rating.

The original [I/O DC table](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/blob/4e55e60c9d85135cb505bc7690cf8c3ae4f9cf90/docs/specs/18_Electrical_Characteristics.csv) gives 0.8 V low and 2 V high limits under [4.5–5.5 V operating conditions](https://github.com/RTimothyEdwards/gf180mcu_ocd_io/blob/4e55e60c9d85135cb505bc7690cf8c3ae4f9cf90/docs/specs/15_Operating_Conditions.csv). For this 3.3 V study, 0.8/1.5/2.0 V and 30/50/70% are screening levels. The TT I/O Liberty uses 50% for timing and 10–90% for slew. Only the extracted pad response establishes whether Y toggled in the simulation.
