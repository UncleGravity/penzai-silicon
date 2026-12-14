# Host writes during compute

Penzai can upload the next weight tile to the inactive SRAM bank while
the current tile runs. The [endpoint comparison](host-schedule.csv) replays
the same V3 transfers with five compile-time policies on the 32-lane Guard
design. Each policy keeps the one-grant-per-clock limit and all bank checks.

| Policy | Defer a host write while the engine is busy | Longest observed input stall |
| --- | --- | ---: |
| `guard` | Never beyond ordinary arbitration | 3 clocks |
| `serial` | Always | 15,975 clocks |
| `quiet` | A handoff is pending or scaling is active | 41 clocks |
| `meta` | Scaling overlaps a scale-factor fetch | 20 clocks |
| `early` | Quiet conditions or the final MAC of a group | 42 clocks |

The controller checks each command and keeps deferred data in its write
queue. The arbiter still retires outstanding responses. Compute needs
only its own banks and can finish independently. Reads and the wire
protocol stay unchanged.

The scratchpad registers a grant one clock before the SRAM write.
Quiet can still issue a write on the final MAC, just before a handoff.
Early blocks that grant as well. A new handoff requires the final MAC,
and the scaler can start only from a pending handoff. The Early replay
checks both SRAM write enables during handoff and scaling.

On each 4 s speech input, 128 of 160 projections preload both banks
at K256. Only the other 32 projections stream new weights during compute.
Quiet preserves that overlap and adds 0.15–0.16% to total projection
time. Early costs 0.18–0.19% on those clips and 2.87%, 0.90% and 0.47%
on the one-, eight- and sixteen-position Bonsai runs. Meta adds less
latency but shifts some writes into cycles that run both the scaler and MAC.

The write columns describe the grant edge. `busy_writes` counts host
writes accepted by the arbiter during compute. The
`scaling_meta_writes` and `scaling_mac_writes` columns are subsets of
`scaling_writes`. `adjacent_writes` counts busy writes immediately after
another busy write. The ingress columns count accepted link words,
including commands. The input queues can still accept words while a
write is deferred. Stalls count input VALID clocks without READY.
These counts alone cannot establish voltage margin.

## Reproduce

From the checkout root, use the [paired replay inputs](../paired/replay/README.md)
and set `PENZAI`, `QAD`, `GGUF` and `AUDIO`. Run in the silicon development shell.

```bash
set -eu
s=verification/benchmarks/systolic/schedule
r=verification/benchmarks/systolic/paired/replay
out=$(mktemp -d)
replay() {
    python3 "$r/replay.py" --silicon "$PWD" --cpu "$out/guard/cpu.so" \
        --variant "$out/$policy" --fingerprint "$@"
}
for policy in guard serial quiet meta early; do
    rtl="$out/rtl-$policy"
    python3 "$s/schedule.py" "$policy" "$rtl"
    python3 "$s/recovery.py" "$rtl"
    python3 "$s/build_schedule.py" "$policy" --variant "$rtl" --out "$out/$policy" \
        --penzai "$PENZAI" --qad "$QAD"
    replay --gguf "$GGUF" bonsai1 bonsai8 bonsai16
    replay --audio "$AUDIO" conv_int4
    replay --audio "$AUDIO" ffn_int4
done
python3 "$s/compare_schedule.py" "$out" > "$out/host-schedule.csv"
```

Each primary policy checks 14,603,264 FP32 words against Penzai's CPU path and
also checks speech against the saved outputs. Projection hashes cover
codes, scales and results. The comparator checks transfer counts and
the original Guard cycle totals. The endpoint tests include interrupted
reads and writes, a bad payload CRC, and a write that finishes despite
a concurrent compute fault. No measured stall is a formal bound.

Times use 25 MHz endpoint clocks, behavioral SRAM and a fully offered
host stream. They exclude board delays, host software, cached speech
position projections, non-projection layers and decoding. The speech
weights use Q2 and Q4. A dedicated Q8 power stress run tests different data.

## Extend to all nine speech clips

| Speech family | Guard mean | Quiet mean | Mean time increase per clip | Range |
| --- | ---: | ---: | ---: | ---: |
| `conv_int4` | 11.2959 s | 11.3126 s | 0.152% | 0.141–0.175% |
| `ffn_int4` | 11.2972 s | 11.3149 s | 0.163% | 0.150–0.186% |

Across both arms each policy matches 147,202,048 speech output words.
Quiet keeps 79,993,808 of the original 79,994,880 writes overlapped with
compute. The 1,072 shifted writes are all in `ffn_int4-vp_dev-249`.
Wire bytes and total SRAM grants stay identical. Early runs only in the
primary comparison.

Continue in the same Bash shell with the primary outputs in place.
The extended comparison uses Guard and Quiet on both speech models.
The unsuffixed speech entries are `ls_dev_clean-203`.

```bash
for policy in guard quiet; do
    for arm in conv_int4 ffn_int4; do
        for clip in ls_dev_clean-315 ls_dev_clean-420 ls_dev_other-176 \
            ls_dev_other-214 ls_dev_other-301 vp_dev-200 vp_dev-249 vp_dev-27; do
            replay --audio "$AUDIO" "$arm-$clip"
        done
    done
done
python3 "$s/compare_schedule.py" --all "$out" > "$out/host-extended.csv"
```

The [extended table](host-extended.csv) contains all 18 speech cases
and the same three text cases per policy. Each case also checks Guard
against the [pipeline reference](../pipeline/extended.csv).
