# Toolchain

Use Nix with flakes enabled. Run the command for your task from the repository root. Runtime and RTL checks work without a process kit.

| Shell | Use |
| --- | --- |
| `nix develop .#core` | [Runtime](../docs/workspace.md), RTL simulation and formal hardware checks |
| `nix develop .#accord` | The core tools plus the Lean theorem prover for [Accord](../verification/accord/README.md) |
| `nix develop .#memory-link` | Standalone [electrical studies](../verification/electrical/README.md) with NumPy, SciPy, ngspice, Magic and Netgen |
| `nix develop` | [ASIC implementation](../hardware/targets/gf180-asic/README.md), patched KLayout and the GF180 runset. The first use may compile KLayout. |

## Pins and integration

[gf180mcu-klayout-drc.nix](gf180mcu-klayout-drc.nix) fetches revision
`f36c7890d9f3b512a6743ed4740edcd5e533196f` with NAR hash
`sha256-FWDBqjrmIAeLr4WM6qqZ8IO8cgPsBhfc47yioFrE/FY=`. This is the verification
source recorded in the project's [pinned open-pdks manifest](https://github.com/fossi-foundation/open-pdks/blob/18519922fbe66f4bb44388c662ab9bb1daa19f53/gf180mcu/gf180mcu.json).
Nix patches a separate store output. Ciel's cached PDK files remain unmodified.

The toolchain follows wafer.space [project template 1.6.3](https://github.com/wafer-space/gf180mcu-project-template/tree/1.6.3).
The project uses the template's exact lock file, including the LibreLane release commit.

| Input | Pin |
| --- | --- |
| LibreLane | 3.1.0rc1 at `ad205bb27222391ad14740d71046f26e6fab5535` |
| OpenPDKs | `18519922fbe66f4bb44388c662ab9bb1daa19f53` |
| Ciel | 3.3.0 via nix-eda |
| nix-eda | 8.0.0 at `c5fbb79555008ea7d14fd34c0dcc8d48d5a8a239` |
| Submission precheck | 1.8.3 at `f4fd988132611075e1ddb874bc0feefbf37a0baf` |

The [nix-eda package](https://github.com/fossi-foundation/nix-eda/blob/c5fbb79555008ea7d14fd34c0dcc8d48d5a8a239/nix/cocotb.nix)
provides cocotb 2.1.0. Its Python metadata reports `0.0.0`. Keep pytest in the simulation shells because cocotb imports it at runtime.

Run `make clone-pdk` from the repository root to install the PDK under
`artifacts/pdk-18519922`. For the optional [shuttle check](../hardware/targets/gf180-asic/README.md#physical-review), install the precheck in a fresh directory. Its Git metadata is required to verify the revision.

```sh
git clone --branch 1.8.3 --depth 1 https://github.com/wafer-space/gf180mcu-precheck.git artifacts/precheck-1.8.3
```

The pinned OpenROAD 26.4.post5 requires an explicit scene in multi-corner
`report_power`. The project adapts LibreLane's mid-route timing script in the
build directory and checks that the upstream command still matches. The final
timing audit runs a separate process for each of nine PVT and RC combinations.

The physical shell sets `LIBRELANE_RUNSET_CONFIG` to a YAML file with paths
to the patched design-rule, density and antenna checks. The project launcher
loads it automatically. When running LibreLane directly, pass this file before
the design configuration. LibreLane takes the design directory from the last file. If changing `PDK_COMMIT`,
update the runset source and hash to match it.

## Local patches

| Patch | Purpose | Upstream |
| --- | --- | --- |
| [gf180mcu-worker-exit.patch](patches/gf180mcu-worker-exit.patch) | Exit forked workers with `Process.exit!(0)` after saving reports and closing the result pipe, bypassing inherited shutdown handlers | [GF180 physical-verification library](https://github.com/fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv), `klayout/drc/rule_framework.rb` |
| [rdb-merge-value-tags.patch](patches/rdb-merge-value-tags.patch) | Translate named-value tag IDs when merging report databases and preserve user/system tag namespaces | [KLayout](https://github.com/KLayout/klayout), `src/rdb/rdb/rdb.cc` |

The GF180 worker patch avoids a shutdown hang on macOS arm64 after forked
workers have saved their reports. The parent still collects errors and removes
temporary files. The KLayout patch prevents a named report value such as
`GATE_AREA` from inheriting another tag such as `RATIO` during a merge. Equal
geometry and counts alone would miss that error.

DRC and antenna use parallel workers with one geometry thread each. Density
retains its upstream threading defaults. Retire a patch only when the pinned
dependencies include the corresponding fix and the regression below passes.

Verilator combines the two reset synchronizer bits when checking their uses.
The [lint configuration](../verification/stream_link_host.vlt) limits the exception
to that signal. For Magic pad extraction, follow the [physical review](../verification/physical/README.md#interpreting-the-supplemental-comparison). The supplemental
comparison uses a scratch deck and preserves the installed PDK.

## Regression check

Run the platform check from the repository root on Apple silicon.

```sh
nix build --accept-flake-config --no-update-lock-file --no-link --print-out-paths \
  .#checks.aarch64-darwin.klayout-parallel
```

The output contains logs, reports, and `results.json`. The regression covers the following cases.

- Focused merging with different tag IDs, user/system tags sharing a name,
  numeric values, unnamed geometry, item flags and comments.
- All 1,803 markers and 7,214 named values in the deep-mode antenna test must match between
  sequential and patched parallel execution (4 workers × 16 threads).
- Metal1 with 296 known violations.
- Density fixtures with zero violations and exactly one M1.4 violation.
- A wide active-area gap with exactly one new DCF.1a violation. Clean fixtures
  retain 50% active coverage using 10 µm stripes/gaps to satisfy this rule.
- A failing worker deck that must exit 1 with the expected diagnostic and no success report.

The harness in [nix/tests](tests) preserves category hierarchy,
cell references/transforms, geometry, values, multiplicity, and comments when
comparing reports. It ignores ordering, XML formatting and run-specific report
descriptions/paths. Each subprocess has a private process group and a 60-second
timeout. `python3 nix/tests/run.py --help` describes direct invocation.
`--output` must be new or empty, and `--timeout` can be increased for slower hosts.
Upstream fixtures are fetched from the pinned source. Generated density fixtures
stay inside the test output. The regression code is Apache-2.0.
