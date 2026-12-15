# SRAM access during scaling

Shohin V2 can fetch the next block while it scales the current one. Both output rows
stay in the accumulators. The original bank-2 exclusion and bank-3 streaming proofs
assume an earlier schedule and cannot establish these properties.

Run in the silicon shell from the repository root. Set `BANKED` to the selected
build directory to compare all nine RTL inputs with the ones used for synthesis.

```sh
base=verification/benchmarks/systolic
scratch=$(mktemp -d)
python3 "$base/pipeline/stage.py" banked "$scratch/tree" --tree
bash "$base/delivery/banked/proof/run.sh" "$scratch/tree" "$scratch/proof"
```

The proof uses the real gated engine, arbiter and SRAM select pipeline. It leaves
packet and arithmetic outputs unconstrained, including the scaler fault signal.
At each rising edge at most one bank can be selected. During scaling there can be
no bank-3 request or access. A bank-2 access with the FP clock enabled must be a
compute read of metadata or operands. Covers require both kinds of overlap, a
bank-2 write outside scaling and a host read to be reachable.

This checks control and scheduling only. Numerical correctness, cell timing and
voltage still require their own checks.
