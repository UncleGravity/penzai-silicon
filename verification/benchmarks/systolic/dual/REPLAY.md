# Two rows through the V3 endpoint

Each run uses Penzai to send the same tiles through the clock-gated RTL
with behavioral SRAM. The 16-lane reference takes turns on two rows.
Both 32-lane designs work on them together. They differ in whether the
second row updates on the rising or falling edge.

| Projections at 25 MHz | 16 lanes | 32 lanes, either clocking | Time saved |
|---|---:|---:|---:|
| Conv INT4, 4 s speech | 14.615 s | 13.171 s | 9.88% |
| FFN INT4, same clip | 14.568 s | 13.165 s | 9.63% |
| Bonsai, 1 position | 0.489 s | 0.489 s | 0% |
| Bonsai, 8 positions | 2.450 s | 2.188 s | 10.70% |
| Bonsai, 16 positions | 4.781 s | 4.231 s | 11.50% |

Across nine clips and two speech models, mean projection time drops from
16.953 s to 15.280 s. The mean saving per run is **9.85%**, with individual
savings from 9.63% to 10.10%.

Why only about 10%? On the 4 s clip, the weight and input reads alone
take 5.00 s of the 5.66–5.67 s multiply-accumulate phase at one SRAM
grant per clock. Scaling still takes 4.42 s. The new lanes save arithmetic
cycles but leave the number of SRAM transfers and link bytes unchanged.
A single position has no second row to run in parallel.

The [full results](replay32.csv) cover 160 projections per speech clip
and seven from Bonsai 2 2B block 3. The other 16 relative-position
projections use a precomputed host table (6.27 MiB per model). For all
nine clips, the captured codes, scales and results matched centered slices
of the longest clip bit for bit.

Both clockings have identical cycle counts and traffic. Each matched
147,202,048 speech and 537,600 Bonsai FP32 values against the CPU bit
for bit. Speech also matched the captured outputs. Times include commands,
transfers and readback. They exclude host preparation, other operations,
decoding and physical board delays. A zero-delay replay cannot establish
timing or voltage margin.

## Reproduce

From the repository root, use the [paired replay prerequisites](../paired/replay/README.md)
to set `PENZAI`, `QAD`, `AUDIO` and `GGUF`. Keep each speech trial
in a separate process and run the three text cases together to match
the 16-lane reference's transport initialization. The comparison reads the `streamed` rows of
[the 16-lane table](../paired/results.csv).

```sh
tools=verification/benchmarks/systolic/paired/replay
dual=verification/benchmarks/systolic/dual
out=$(mktemp -d)
engine=hardware/ip/accelerator/core/fp32_matmul_engine.sv
python3 "$dual/stage.py" sync "$out/rtl-sync"
python3 "$dual/stage.py" phased "$out/rtl-phased"
build_dual_replay() {
    python3 "$tools/build.py" --silicon "$PWD" --penzai "$PENZAI" \
        --qad "$QAD" --overlap 1 "$@"
}
build_dual_replay --out "$out/sync" --engine "$out/rtl-sync/$engine" --cpu
build_dual_replay --out "$out/phased" --engine "$out/rtl-phased/$engine"
for design in sync phased; do
    replay_dual_case() {
        python3 "$tools/replay.py" --silicon "$PWD" --variant "$out/$design" \
            --cpu "$out/sync/cpu.so" "$@"
    }
    replay_dual_case --gguf "$GGUF" bonsai1 bonsai8 bonsai16
    for arm in conv_int4 ffn_int4; do
        replay_dual_case --audio "$AUDIO" "$arm"
        for clip in ls_dev_clean-315 ls_dev_clean-420 ls_dev_other-176 \
            ls_dev_other-214 ls_dev_other-301 vp_dev-200 vp_dev-249 vp_dev-27; do
            replay_dual_case --audio "$AUDIO" "$arm-$clip"
        done
    done
done
python3 "$dual/replay32.py" "$out" > "$out/replay32.csv"
diff -u "$dual/replay32.csv" "$out/replay32.csv"
```

For the five cases above, omit the inner clip loop, add `--primary` to
the comparison command and skip the full-table diff.
