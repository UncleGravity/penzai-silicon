# Coupled package and pad check

Run from the checkout root in the [physical Nix shell](../../../nix/README.md) with its Python 3.14, NumPy, OpenROAD and stock ngspice 47. Use KiCad Python only for new board extraction. Use this screen when the routed core changes under the same Rev 3 pad ring, Run 2 CoB and motherboard. The [power checks](../power) cover the core grid and compare the released I/O polygons in GDS.

## Inputs

The external model bundle consists of `models/` and `geometry.json`. Keep it with the verification artifacts. [sources.json](sources.json) pins every input, including the TI models, output circuits, extracted receivers, supply mesh, bond geometry, transistor inventory, two reviewed channel helpers and relevant PDK files. Changes to the carrier, motherboard or I/O library require a new extraction and review.

Use the [Lean manifest](../../../releases/profile2-rev3-lean-2026-12-09/manifest.json) for the 47 Ω motherboard. Keep the local archive under `artifacts/releases/lean-dec9`. The [CoB board input](../../../docs/research-inputs.md#populated-pcb-fit) and pinned PDK must also be present. Choose a fresh output directory and stop on any hash mismatch.

```sh
set -e
work=build/verification/package-inputs
mkdir -p build/verification
mkdir "$work"
python3 - "$work" <<'PYTHON'
import hashlib, json, pathlib, sys, tarfile
review = json.loads(pathlib.Path("releases/profile2-rev3-lean-2026-12-09/manifest.json").read_text())
name = "inputs/verified-models.tar.gz"
archive = pathlib.Path(review["local_bundle"]) / name
if hashlib.sha256(archive.read_bytes()).hexdigest() != review["archives_sha256"][name]:
    raise SystemExit("Package model archive does not match the Lean review")
with tarfile.open(archive) as bundle:
    bundle.extractall(sys.argv[1], filter="data")
PYTHON
python3 verification/electrical/package/bundle.py "$work/models"
```

To reconstruct the bundle from individual source files instead, pass the original verification archive to `bundle.py "$work/models" --archive "$archive"`. Generate `"$work/geometry.json"` with [extract_inputs.py](../signal_integrity/extract_inputs.py) under KiCad Python with pcbnew and wx.

## Check output transitions

Use the same bundle for a short comparison independent of the package. It reproduces the active A-to-PAD arcs with permanent output enable.

```sh
python3 verification/electrical/pads/transitions.py build/verification/output-slew --models "$work/models"
```

The test compares both SL ties at 80, 500 and 1,000 ps input transitions. It pairs FF, TT and SS with 8.055, 12.2 and 17.1 pF external load. The output model is the LVS-matched 24t pad with ideal equal core and I/O rails. The Liberty load axis includes intrinsic PAD capacitance. Each run records 50% delay, 10–90% transition and minimum unloaded Liberty rise. The 5 ns PAD limit in PDK `18519922` applies independently of transaction frequency. Repeat in a fresh folder with `--step 5` for numerical sensitivity.

## Run a routed candidate

Set `build` to the physical build that contains `models` and `candidate`. The example uses the lower socket source for active reads, the upper source for reset and nominal 3.3 V U7/U8 drivers. Choose a new output directory for each comparison. A 25 MHz replay takes several minutes on a laptop.

```sh
pkg=verification/electrical/package
work=build/verification/package-inputs
out=build/verification/package-check
route="$build/candidate"
python3 "$pkg/overlay.py" "$route" "$out/view.json"
run() {
    name=$1
    shift
    python3 "$pkg/study.py" "$out/$name" --pattern "$name" \
        --geometry "$work/geometry.json" --models "$work/models" \
        --layout "$route/chip_top.def" --overlay "$out/view.json" "$@"
}
run quiet --volts 3.294495 --irq-high --step 10 --window 12.5
run routed --volts 3.294495 --reference "$out/quiet" --irq-high --stress --step 10 --window 12.5
run reset-ref --volts 3.442 --step 12
run warm --volts 3.442 --reference "$out/reset-ref" --stress --step 12 --d31-high
run release --volts 3.442 --stress --step 12
python3 "$pkg/compare.py" "$out/quiet" "$out/routed"
```

Use a new output directory and fresh overlay for each comparison. To test the upper socket voltage use `--volts 3.442` on both read commands. Discard incomplete traces even when the simulator exits successfully. See the [complete Lean replays](../power/lean.md#reproduce-the-checks) for voltage feedback at both held D31 levels. Use `--d31-high` on both commands to test the other held header polarity. The stock control for the high header used `--step 12 --window 25`. For a held-low reset assertion, remove `--d31-high` from `run warm` and choose fresh output names. The two readback workloads in [readback.py](../power/readback.py) leave D31 low for a 1,032-byte read and high for a 1,024-byte read. Both hold IRQ high while compute is active.

The overlay checks all 72 fixed pad sites, electrical ties and selected fanouts. OpenROAD reads the ODB and minimum SPEF for fast silicon at −40 °C. It measures CLK, RESET and D31 loads and each byte output's rising and falling input slew and earliest arrival. A separate local copy of the SDC exposes the reset-to-data and reset-to-VALID paths for this analysis. The routed SDC remains unchanged. Input ramps and path delays use FF Liberty at 3.60 V logic and 3.63 V I/O, while the transistor model sees the selected socket supply and dynamic rails. The replay does not recompute the internal logic delay during a voltage transient. The warm reset test requires constant output enables. Lean drives the return byte to zero during powered reset.

- **quiet** clocks the package with byte zero. **routed** sends 00 → FF → 00 on consecutive rising edges with VALID high and READY low. The quiet receiver's first clock crossing replaces the STA input pad arc. The extracted core clock tree and data path determine each launch. **aligned** forces all bits together as an independent stress case.
- **reset-ref** measures a falling RESET with the clock stopped low. **warm** starts at FF with VALID high, then drives all nine pins low at their respective extracted delays from the input receiver. **release** exercises a rising RESET during the clock sequence with the reset-masked outputs low. These finite windows cover the electrical transitions. The [startup checks](../startup) exercise the digital sequence.
- **--stress** records all terminal pairs for the 4,718 modeled FETs. The 216 DC-biased MOS capacitors use their high-bias slope. Each replay checks the minimum bias against the PDK capacitance expression. **--prepare** emits the deck and receipts only. Run `python3 verification/electrical/package/test_study.py` for the fast unit checks.

## How to read a result

Inspect `summary.json` alongside `params.json`. `logic` covers the expected number and direction of crossings at the receiver pins and die, plus the three extracted input paths. Read voltage excursions, branch currents, absolute exposure time and device terminal stresses separately. The ±300 mV pad screen, 3.0–3.63 V rail screen and 5 ns Liberty output transition check answer different questions. A clean logic result gives no transient reliability waiver.

The extracted return paths include the pin-specific TI receiver package and the fast 3.6 V IBIS input model. The deck models the U8 Y7 and Y6 pins through R68/R67 and routed copper. D31 uses U7 B8's quiet IBIS slope (11.12 Ω low, 12.495 Ω high at 3.3 V), its package, R61, RN16.4 and J1.38. It solves 30 mutually coupled bond wires, including the eight output bits, READY, VALID and IRQ, against the CoB and motherboard supply network. The center profile assumes 25 µm copper bonds, 0.25 mm die elevation, 0.45 mm loop apex, 90 mΩ and 0.6 nH contacts, and 47 nF effective bypass per CoB site. The core surrogate is 70 mA and 2.244 nF. This sweep omits simultaneous activity on other input nets, package tolerances and upstream FPGA jitter.

Use `--bond low` for a lower-inductance sensitivity at the same pad and finger coordinates. It uses 32 µm copper, 0.15 mm die elevation and a 0.25 mm loop apex. The `high` profile uses 20 µm, 0.40 and 0.70 mm. All 30 series resistances and self terms and 435 mutual terms change together. These bounds are geometric assumptions. Only the center profile feeds the powered readback check.

The default 25 ps KU/KD bin averages preserve integrated driver coefficients. Repeat with `--window 0` to retain the converter's time points and with a finer `--step` to check numerical sensitivity. The low-clamp current includes displacement through two explicit diodes and excludes other junctions. The raw reader rejects truncated, aborted or nonfinite runs. Never count a partial waveform. `params.json` records the simulator binary hash. The summary recognizes the reviewed stock build and a separate sidewall-charge diagnostic build. A reported diagnostic run is sensitivity evidence only. A new stock binary on a different platform will appear as unrecognized until its provenance is checked.

`--series` changes the simulated byte termination only. `--slow-byte` sets SL high on the eight byte outputs for a separate slew experiment. Omit `--stress` for this case, as the FET mapping assumes the released SL ties.

## Return-byte staggering

The Lean overlay already includes the routed return delays. For an independent sensitivity study only, repeat the `routed` and `warm` cases in fresh directories with `--skew 1.6 --delay-bits 0 4 5 6`. This adds 1.6 ns to both data edges during reads and to the four falling edges during reset. VALID, READY and IRQ keep their original timing. Use the same reference, load, solver, integration step and D31 level for each pair. Check that exactly four data sources changed in the two decks. Keep incomplete transients out of comparisons.

`make formal-return-release` checks that the return byte and VALID are sampled low through the four settling clocks after four reset clocks. The proof does not check analog hazards. A physical implementation needs routed delay, setup, hold, reset and power checks. The per-pad transition constraint still applies.
