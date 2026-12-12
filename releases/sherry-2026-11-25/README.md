# Sherry prototype candidate · 25 November 2026

This is a reproducible engineering baseline for the 32-lane, 16 KiB, 3.3 V prototype. The selected sources include the pipelined partial sums, retimed scaler, Sherry reader, 13 hold buffers and the single-net antenna repair. The matching motherboard is the four-layer, nine-site DFM revision with the 3.3735 V socket supply option. The alternative ECP5 module has eight layers.

| Check on the selected geometry | Recorded result |
|---|---|
| Internal 25 MHz STA | Worst setup +0.66794 ns and hold +0.03932 ns over nine extracted corners |
| Native detailed routing | Zero routing markers. Whole-chip native antenna flags 346 nets and 465 pins |
| Foundry antenna | 2,119 findings on merged GDS before metal fill |
| Modeled synchronous KR260 link | Forward setup/hold +8.078/+6.778 ns. Return +4.879/+6.827 ns at +7.5 ns sampling |
| External interface limits | Slowest ASIC return edge 3.442 ns. R80 is populated at 0 Ω and exceeds the modeled IRQ clamp limit. The simulated 33 Ω option needs a board decision |
| Hot, low-source voltage | Raw/packed lowest cell voltage 2.99528/3.00184 V at 0.52 Ω package round trip. Both fall below 3 V at 0.66 Ω |

These results apply to this layout and the modeled operating conditions. Full-chip antenna closure, low-voltage margin, pad behavior, final fill-aware signoff and physical board/silicon measurements remain open.

## Reproduce a check

The source build instructions below apply to the frozen organized revision `0ec57fef3d7fa2d4dbbb7e72fb6b69949f4d8db8`. To replay this bundle from a later checkout, use the explicit release selection shown below.

- `make test` runs the portable reference, logic and formal checks. With the pinned PDK, `make check-first-silicon` exercises one, two, four and eight powered package models.
- `make build-first-silicon` rebuilds the selected ASIC from RTL and checks the final extracted timing. `make sim-gl` tests the resulting powered netlist.
- `make pcb-baseline pcb-sim` checks the native KiCad projects, compares their net assignments and copper, and stages the corresponding host inputs. Use the [board guide](../../hardware/boards/README.md) and [target guide](../../hardware/targets/kr260-host/README.md) for tool requirements.
- The separately stored release bundle contains the saved ASIC views, host programming files, link and rail reports, IRQ SPICE decks, and final rail-current and geometry inputs. Its [SHA-256 inventory](inputs.json) pins each file. Supply its directory as `RELEASE_INPUTS`. A source-only checkout can run the normal logic tests and cold ASIC build independently of this bundle.

```sh
# In the full Nix shell, with PDK_ROOT set:
make build-first-silicon sim-gl

# In nix develop .#memory-link, with RELEASE_INPUTS and PDK_ROOT set:
make verify-release replay-irq replay-power RELEASE=sherry-2026-11-25
```

The IRQ replay runs 16 transients across the two resistor values, quiet states, supply conditions and solver grids. The power replay solves the distributed VDD and VSS networks for four raw/packed and bond-resistance combinations with the saved converged current distributions. It recomputes the lowest cell and SRAM voltages. It does not recapture switching activity. The [release validation record](validation.md) identifies the checks repeated during the migration.
