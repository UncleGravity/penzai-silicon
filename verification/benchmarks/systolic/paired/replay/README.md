# Full endpoint replay

The default baseline reads the one-row engine from commit `d52d410`
and checks its SHA-256. Keep that commit available locally.
Use `--overlap 1` for streamed V2 and `--overlap 0` for the cached variant.
Each trial uses a temporary Verilator build. The
unchanged V3 client runs the same packed panels against the clock-gated RTL
endpoint and Penzai CPU reference. The four SRAM banks use the behavioral
scratchpad model. No FPGA or physical board is needed.

The original runs used Penzai `ac67ccf`, release `d52d410`, and
`speech_intent_quantization_experiments` at `e068787`. Set `PENZAI` to the
Penzai checkout, `QAD` to that speech repository's `qad` directory,
`ENGINE` to the trial `fp32_matmul_engine.sv`, and `tools` to this directory.
Use Python 3.11+, NumPy, Verilator 5.054 and a C++20 compiler. Run from the
silicon root on a little-endian host. Builds and logs go in a fresh directory. Keep the folder names below
so the counter checks use the correct schedule.

```sh
out=$(mktemp -d)
build_trial() {
    python3 "$tools/build.py" --silicon "$PWD" --penzai "$PENZAI" --qad "$QAD" "$@"
}
build_trial --out "$out/baseline" --cpu
build_trial --out "$out/streamed" --engine "$ENGINE" --overlap 1
build_trial --out "$out/cached" --engine "$ENGINE" --overlap 0
```

For speech, set `AUDIO` to the folder from `qad/verify_penzai.py --wide --trace`
with the two weight archives and their companion traces. The default
speech workload names select `ls_dev_clean-203`, the 4 s clip. Use e.g.
`conv_int4-vp_dev-200` for another record. Position projections are treated
as cached. At K256 the pair schedule alternates the weight banks. Other
shapes use K128 with ping-pong. The optional Bonsai workload uses
`GGUF` for the Bonsai 2 2B Q2_0 file and the existing block 3 captures at
`artifacts/ml/runs/bonsai-block-20261118/reference`. Either set can be omitted.

```sh
for design in baseline streamed cached; do
    run_trial() {
        python3 "$tools/replay.py" --silicon "$PWD" --variant "$out/$design" \
            --cpu "$out/baseline/cpu.so" "$@"
    }
    run_trial --gguf "$GGUF" bonsai1 bonsai8 bonsai16
    for arm in conv_int4 ffn_int4; do
        run_trial --audio "$AUDIO" "$arm"
        for clip in ls_dev_clean-315 ls_dev_clean-420 ls_dev_other-176 \
            ls_dev_other-214 ls_dev_other-301 vp_dev-200 vp_dev-249 vp_dev-27; do
            run_trial --audio "$AUDIO" "$arm-$clip"
        done
    done
done
python3 "$tools/summarize.py" --silicon "$PWD" \
    "$out/baseline" "$out/streamed" "$out/cached" > "$out/results.csv"
python3 "$tools/compare.py" "$out/results.csv" > "$out/summary.csv"
```

To limit speech to the 4 s pair, skip the inner `clip` loop and add
`--count 2` to `compare.py`. The latter reports mean and range of
percentage time saved per clip, and changes in total grant counts.
The exact output count covers projection outputs only. It says nothing
about the models' recognition quality. Omit this step for text alone.

Each logged projection passed bitwise comparison to the CPU transport.
Speech additionally matches the captured projection outputs. Times are
V3 transport clocks divided by 25 MHz, including the wire, descriptor,
scratchpad, compute and result readback. They exclude unrelated graph work
and CPU preparation. The counters observe accepted scratchpad requests
on the settled low phase before each rising edge. They check one grant
per clock and compare external traffic and tile counts with the release.

`acc_grants` counts Bank 3 transfers by the engine. `host_y` counts separate
result reads by the host. `engine` and `host` split all four banks by owner.
`writes` includes both owners. The cycle columns for MAC, scaling and
metadata fetches are subsets of the total time. For M×N×K with tile
depth TK, the streamed engine adds
`floor(M/2) × N × (K/TK) × (TK/32 − 1)` reads and the same number of
writes between 32-term groups. We check this prediction against the
observed split on each projection, including unpaired final rows.

Omit `--silicon` from the summary command to skip SRAM energy estimates.
With the option, the script verifies the two 3.31 V byte profiles against
the release manifest. Each clock uses 16 idle byte charges, replacing four
with the corresponding read or write charge on every grant. The result
covers SRAM alone. The two profiles are alternative assumptions for the
same accesses. They exclude logic, package and supply effects.

For the recorded table, all 42 paired-row trials ran directly. Five release
comparisons ran again (the 4 s clip on each model and three text cases).
Sixteen additional speech references use the matching release replay logs.
Those logs already contain total traffic and cycles. Their Bank 3 split is
derived from the schedule, with one write per output per K tile and one
read per output after the first K tile. Both the total and the two freshly
replayed reference clips were cross-checked. The commands above rerun
every case with the individual read and write counters enabled.
