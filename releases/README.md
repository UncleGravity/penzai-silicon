# Shohin layout records

Start with the [selected chip layout](profile2-rev3-lean-2026-12-11/README.md). It identifies the manufacturing file, its checksum and the accepted bond-pad warnings. The [engineering summary](../docs/project-status.md) explains the operating limits.

There is one accelerator design. A dated review describes a particular physical implementation and the measurements or simulations that apply to it. The names in the directories distinguish the command set (Profile 2, revision 3), the implementation that reuses scales (Lean) and the artwork on the top metal (Mask 05).

Git holds the manifests, commands and conclusions. The original development commit IDs identify provenance and may predate this repository’s history. The layouts, models, FPGA exports and raw reports live separately under `artifacts/releases/`. Match their hashes before relying on a result. The manufacturing file is distributed separately from the sources.

## Historical comparisons

| Review | What it establishes |
| --- | --- |
| [Dec 9 · Lean](profile2-rev3-lean-2026-12-09/README.md) | Frozen route, repair replay, system evidence and power study |
| [Dec 8 · Power](profile2-rev3-power-2026-12-08/README.md) | Package, SRAM current and supply assumptions on the staggered layout |
| [Dec 7 · Staggered](profile2-rev3-stagger-2026-12-07/README.md) | Return-byte timing with staggered outputs |
| [Dec 7 · Unstaggered](profile2-rev3-2026-12-07/README.md) | Driven reset byte and updated SiLU |
| [Dec 6 · Fanout](profile2-rev3-fanout-2026-12-06/README.md) | Clock gating, warm reset and fanout repair on earlier Rev 3 layouts |
| [Nov 27 · Sherry](sherry-2026-11-27/README.md) | Retained channel inputs for board and bridge review |
| [Nov 25 · Sherry](sherry-2026-11-25/README.md) | Earlier physical baseline |

## Replaying the 41.2 Ω Lean control

The original Lean write study used a 41.2 Ω reset resistor. To reproduce it
after adopting a new motherboard, restore the matching board, matrix,
package manifest and Lean runner from
`artifacts/releases/lean-dec9/inputs/power-lean-original-checkout.tar.gz`
into a **separate disposable copy** of the checkout. Use its restored
`lean.md`, the original `power-lean.tar.gz` and the three common inputs
from the old release. In the disposable copy, first set
`export POWER_INPUTS="$PWD/artifacts/releases/rev3-dec7/inputs"`.
Keep the active checkout intact.
