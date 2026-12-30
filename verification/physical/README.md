# Physical review

Run in the [physical Nix shell](../../nix/README.md) with the pinned PDK and a [completed ASIC route](../../hardware/targets/gf180-asic/README.md#generate-a-new-route). Keep `PROFILE2_BUILD` set to the same directory through every step. Select a fresh output directory with `GDS_REVIEW` or use its default under the build. The default layout is `candidate` under that build. See the [manufacturing record](../../releases/gf180mcu/README.md) for the exact input hashes and accepted stock-pad report.

1. `make backend-profile2` streams the layout, checks antenna rules and density, adds the seal ring and fill, and runs KLayout, Magic and the standard DEF-based LVS.
2. `make verify-backend` checks all 19 completed steps, compares physical views and library polygons, and checks that the rule decks actually ran. A zero metric alone is insufficient.
3. `make verify-gds` includes step 2. It also extracts devices from the filled stream, checks the three pad masters, and traces the four supply networks through metal and vias without electrically joining labels. It compares powered instance counts to the layout. Metal fill, via instances, the seal ring and pinless shuttle artwork are counted separately.
4. Install the [pinned precheck](../../nix/README.md#pins-and-integration) before running `make precheck-profile2` for the shuttle checks. The default ID is G803TPU0. Use `make precheck-reviewed` for the exact bond-pad exception in the [manufacturing record](../../releases/gf180mcu/README.md).

## Interpreting the supplemental comparison

The [direct extraction](direct_lvs.py) uses a scratch Magic deck with reordered 6 V DSS rules. It preserves the original GDS, confirms identical pad masks after flattening, and saves the unmodified comparison. The expected raw mismatch is 12 source/drain property errors. It checks each extracted pad against its reference before orienting the affected fingers in a scratch netlist. The second comparison must be clean. The [feedback review](extraction.py) also checks the specific repeated supply labels, decoupling structures and duplicate placements. A different mismatch or warning set needs investigation. This cross-check supplements the unmodified backend and shuttle checks.

See the [electrical review](../electrical/README.md) for limits that connectivity checks cannot verify. Retain the inputs to each check until its result has been reviewed and archived.
