# Pipeline checks

Run in the silicon development shell from the checkout root. Staging keeps
the experimental RTL and simulator outputs in a fresh temporary directory.

```sh
p=verification/benchmarks/systolic/pipeline
t=$(mktemp -d)
python3 "$p/stage.py" sync "$t/sync"
python3 "$p/stage.py" split "$t/split"
python3 "$p/stage.py" fast2 "$t/fast2" --tree
python3 "$p/stage.py" fast "$t/fast" --tree
python3 "$p/stage.py" guard "$t/guard" --tree
python3 "$p/regress.py" "$t/guard" exact --sync "$t/fast" --seeds 803 131 29725
python3 "$p/regress.py" "$t/split" exact --sync "$t/sync" --seeds 803 131 29725
python3 "$p/regress.py" "$t/fast2" paired --seeds 803 131 29725
```

`exact` checks the structural split against the synchronous 32-lane engine
on every simulated clock. The second exact comparison checks the extra
snapshot gate in `guard` against `fast` under the same stalls and resets.
The faster schedules use the same architectural
model with `paired` for wide, dual, cache2 and fast2, or `single` for the
other split variants. Paired reads must combine one active weight bank
with bank 2. Host requests and writes stay exclusive.

Each seed changes SRAM grant stalls on the same 307 jobs. The engine test
compares all 4,096 words after each of 301 successful jobs and checks six
numeric faults. It aborts outstanding reads, writes and scaler handoffs,
then reloads the inputs and verifies a fresh job after each reset.

The separate wire test checks 51,397 response bytes, live counters, stalled
traffic, a chained epilogue and recovery. Eleven partial host writes also
interrupt active compute. The monitor checks the count of granted banks
on each active clock. A host grant coincident with retirement falls outside
the counter window, matching the reference. The wire suite takes 302,354
clocks on split and 235,900 on fast2, including 19,246 paired read clocks.
These counts include test setup and recovery traffic.

## Formal proofs

```sh
bash "$p/proof/run.sh" "$t/proofs"
```

With weight credit reuse enabled, the proof checks both four-word queues
against independent shift queues. It tracks arbitrary one-bit word tags
for ordering, occupancy including pending reads, and A/B pair delivery.
Grant stalls and consumer stalls are unconstrained. Assumptions include
in-order replies after three clocks, a payload clock on each reply,
metadata outside outstanding X reads and no pending or new reads on
clear. Reset cancels outstanding work. The engine test checks the clock,
clear and bank-2 routing assumptions dynamically. Covers exercise a full
weight queue that pops, receives and issues on the same cycle, both queues
draining at capacity and a dual grant with dual replies.

The arbiter test uses the original host ownership assumptions and checks every outstanding
response, including writes. Only the active weight bank and bank 2 may
read together. Covers exercise both weight banks. The scaler proof
checks issue order, lane retirement and completion for every legal panel
length through the real seven-stage valid pipeline. It assumes stable
geometry while busy and no push until the last group completes. Arithmetic
and the boundaries between modules are checked by simulation.

## Powered package RTL

```sh
export PDK_ROOT="${PDK_ROOT:-$PWD/artifacts/pdk-18519922}"
chip="$t/fast2/verification/sim/run_fp32_chip.py"
python3 "$chip" --output "$t/chip-1"
python3 "$chip" --startup --output "$t/startup"
for n in 2 4 8; do
    python3 "$chip" --array "$n" --output "$t/chip-$n"
done
```

Six cocotb tests passed using gated RTL and the GF180 pad and SRAM models.
The shared-link tests load distinct Q4 and Q8 jobs, launch each selected
package and read the results in reverse slot order. This checks independent
state and selection. Physical loading, rail droop and timing need separate
analysis.

## Reading the interface

INFO reports 16 output columns per panel. The second physical row shares
those columns and does not widen the wire protocol. STATS counts a clock
once when MAC and scaling overlap. The SRAM operation counter counts both
granted reads on a dual clock. A host transfer still takes a clock of its
own. The split and fallback modes retain the single-bank rule.

The original bank-2 phase exclusion test describes a different schedule.
Here a scale update and a bank-2 access can coincide. The relevant checks
are transaction ordering, exclusive writes, reset recovery, equivalence and
the [supply replay](return-replay.md) of actual simultaneous activity.

## Routed checks

Stage the full tree for the same schedule used in the [route](physical.md).
For the dual-read build, `t` and `chip` refer to the commands above.
Use the layout directory and build from the physical implementation.
`PENZAI` points to the checkout containing the AXI bridge and testbench.

```bash
python3 "$t/fast2/verification/formal/profile2_equivalence.py" \
    --build "$b" --layout "$layout" --out "$t/equiv"
net="$layout/chip_top.pnl.v"
python3 "$chip" --netlist "$net" --output "$t/gate"
python3 "$chip" --netlist "$net" --startup --output "$t/gate-start"
for n in 2 4 8; do
    python3 "$chip" --netlist "$net" --array "$n" --output "$t/gate-$n"
done
python3 "$chip" --netlist "$net" --bridge "$PENZAI" --output "$t/bridge"
python3 "$chip" --netlist "$net" --bridge "$PENZAI" --bridge-recovery \
    --output "$t/recovery"
```

All three final layouts passed equivalence, startup, single-chip and 2/4/8-chip
gate simulations, the normal Penzai bridge and all 12 recovery scenarios.
For a single-read run, stage `fast` or `guard` with `--tree`, substitute that
tree for `fast2` and use its own build and layout directories.

The equivalence test compares each design against its own RTL, checking
the mapped netlist and the routed gates with equal starting state and
equal SRAM responses. The Penzai bridge replay connects the AXI master to
the powered gate netlist through the host RTL. The recovery cases interrupt
a write, a MAC, an active scaling update and a stalled read. Each checks a
fresh transaction after loss of power-good, loss of clock lock or a software
reset. Power-good is a digital input in this test. The separate analog
supply study estimates voltage during normal operation.
