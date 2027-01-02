# Physical review

Start with a [completed ASIC route](../../hardware/targets/gf180-asic/README.md#rebuild-the-submitted-route)
in the [physical Nix shell](../../nix/README.md) with the pinned PDK.
Keep `PROFILE2_BUILD` set to the same directory throughout.
By default, the checks read `$PROFILE2_BUILD/candidate/` and write to
`$PROFILE2_BUILD/qualification/physical/`. Set `GDS_REVIEW` to choose
another output directory.

1. `make backend-profile2` streams the layout, checks antenna rules and density, adds the seal ring and fill, and runs KLayout, Magic and the standard DEF-based LVS.
2. `make verify-gds` first runs `make verify-backend` to check all 19 steps, compare physical views and library polygons, and confirm the rule decks ran. A zero metric alone is insufficient. It then extracts devices from the filled stream, checks the three pad masters, and traces the four supply networks through metal and vias without electrically joining labels. It compares powered instance counts to the layout. Metal fill, via instances, the seal ring and pinless shuttle artwork are counted separately.
3. Install the [pinned precheck](../../nix/README.md#pins-and-integration) and choose a fresh `WS_OUT` directory. The default manufacturing ID is `G803TPU0`. For the submitted layout, `make precheck-reviewed` accepts only the exact bond-pad report in the [manufacturing record](../../releases/gf180mcu/README.md). For a changed layout, `make precheck-profile2` requires zero findings.

## Interpreting the supplemental comparison

The [direct extraction](direct_lvs.py) uses a scratch Magic deck with reordered 6 V DSS rules. It preserves the original GDS, confirms identical pad masks after flattening, and saves the unmodified comparison. The expected raw mismatch is 12 source/drain property errors. It checks each extracted pad against its reference before orienting the affected fingers in a scratch netlist. The second comparison must be clean. The [Magic extraction audit](extraction.py) also checks the specific repeated supply labels, decoupling structures and duplicate placements. A different mismatch or warning set needs investigation. This cross-check supplements the unmodified backend and shuttle checks.

See the [electrical review](../electrical/README.md) for limits that connectivity checks cannot verify. Retain the inputs to each check until its result has been reviewed and archived.
