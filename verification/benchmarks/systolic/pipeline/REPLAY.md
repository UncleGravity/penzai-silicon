# Replay captured projections

Use the [paired replay prerequisites and captures](../paired/replay/README.md).
Set `PENZAI`, `QAD`, `AUDIO` and `GGUF`. Run in Bash from the silicon repository
root. The first five workloads cover the 4 s clip on both speech models and
seven projections from Bonsai block 3 at one, eight and sixteen positions.
The extended run adds eight clips per speech model for `sync`, `fast`, `fast2` and `guard`.

```bash
set -eu
tools=verification/benchmarks/systolic/paired/replay
pipeline=verification/benchmarks/systolic/pipeline
out=$(mktemp -d)
designs=(sync split stream early wide buffer dual cache cache2 fast fast2 guard)
replay_projection() {
    python3 "$tools/replay.py" --silicon "$PWD" --cpu "$out/sync/cpu.so" \
        --variant "$out/$design" --max-banks "$banks" --fingerprint "$@"
}
for design in "${designs[@]}"; do
    python3 "$pipeline/stage.py" "$design" "$out/rtl-$design"
    banks=1
    flags=(--pipeline)
    case "$design" in
        sync) flags=(--cpu) ;;
        dual|wide|cache2|fast2) flags+=(--dual); banks=2 ;;
    esac
    python3 "$pipeline/build_pipeline.py" --variant "$out/rtl-$design" \
        --out "$out/$design" --qad "$QAD" --penzai "$PENZAI" "${flags[@]}"
    replay_projection --gguf "$GGUF" bonsai1 bonsai8 bonsai16
    for arm in conv_int4 ffn_int4; do
        replay_projection --audio "$AUDIO" "$arm"
        [[ $design = sync || $design = fast || $design = fast2 || $design = guard ]] || continue
        for clip in ls_dev_clean-315 ls_dev_clean-420 ls_dev_other-176 \
            ls_dev_other-214 ls_dev_other-301 vp_dev-200 vp_dev-249 vp_dev-27; do
            replay_projection --audio "$AUDIO" "$arm-$clip"
        done
    done
done
python3 "$pipeline/compare_pipeline.py" "${designs[@]/#/$out/}" > "$out/primary.csv"
python3 "$pipeline/compare_pipeline.py" --all "$out/sync" "$out/fast" "$out/fast2" "$out/guard" > "$out/extended.csv"
```

Each run checks FP32 bits against Penzai's CPU reference and, for speech,
the captured outputs. The comparison checks a per-projection hash of weight
codes and scales, activation codes and scales, and results. It also checks
the transfer schedule and SRAM grant totals. Keep the directory names and
invocation order above so counter checks account for the initial reset.

Times divide gated RTL endpoint cycles by 25 MHz. They include the simulated
wire protocol and behavioral SRAM. They exclude host work, cached speech
position projections, other layers, decoding and physical board delays.

`mac_cycles` and `scale_tail` count disjoint controller states. `scale_busy`
includes `scale_overlap` clocks spent scaling outside that tail, so adding it
to the MAC time would double-count work. `wx` and `wmeta` count simultaneous
weight and activation or metadata reads. Each such clock adds one SRAM grant
beyond `grant_clocks`. `bank3_grants` counts compute traffic on the result
bank. `grants` and `writes` include both compute and host traffic.
