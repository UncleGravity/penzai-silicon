"""Capture switching activity from the selected powered gate netlist."""

import hashlib
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from implement import ROOT

PERIOD_PS = 40_000
# The raw burst starts 18 ns before the first pad rise. Replay starts 10 ns before it.
WINDOW_OFFSET_PS = 8_000
WINDOW_TAG = b"$comment rail replay origin +8000ps $end\n"


def capture_offset(header):
    return WINDOW_OFFSET_PS if WINDOW_TAG in header else 0


def gated_phases(netlist):
    """Named gates in a phase-gated engine, including optional two-row branches."""
    phases = {"mac", "meta", "fp"}
    if ".engine.run_pair " in netlist:
        phases.add("pair")
    if ".engine.run_snapshot " in netlist:
        if "pair" not in phases:
            raise ValueError("Snapshot gate requires paired MACs")
        phases.add("snapshot")
    groups = set(re.findall(r"\.engine\.scale\.run_acc\[(\d+)\] ", netlist))
    if groups:
        if groups != set("01234567") or "snapshot" not in phases:
            raise ValueError("Expected eight accumulator gates and a snapshot clock")
        phases.update(f"acc{i}" for i in groups)
    return phases


def gate_enables(netlist):
    """Find each AND's data input by walking the powered pad-to-clock tree."""
    drivers = defaultdict(list)
    root = None
    for cell, name, body in re.findall(r"(?ms)^\s*(gf180mcu_\S+)\s+(\S+)\s+\((.*?)\);", netlist):
        pins = dict(re.findall(r"\.(A|B|Y)\((\S+?)\s*\)", body))
        if name == "clk_pad":
            root = pins["Y"]
        elif "Y" in pins and "A" in pins:
            for pin in ("A", "B"):
                if pin in pins:
                    drivers[pins[pin]].append((cell, name, pin, pins["Y"]))
    queue, seen, enables = [root], set(), {}
    while queue:
        clock = queue.pop()
        if clock in seen:
            raise ValueError("Ambiguous gate control path")
        seen.add(clock)
        for cell, name, pin, out in drivers.get(clock, ()):
            if "__and2_" in cell:
                enables[name] = "B" if pin == "A" else "A"
            queue.append(out)
    phases = gated_phases(netlist)
    expected = (0, 3) if len(phases) == 3 else (len(phases),)
    if len(enables) not in expected:
        raise ValueError(f"Expected gate count in {expected}, got {enables}")
    return enables


def clock_only_arcs(layout):
    """Select physical pulse arrival, solely in the current-waveform estimator.

    The falling edge launches enable data too. OpenSTA merges that later
    data arrival into the CLK fall interval, although the AND is already
    low. Leave the signoff SDC, gating checks and VCD power untouched.
    """
    pins = gate_enables((layout / "chip_top.pnl.v").read_text())
    if not pins:
        return []
    return ['puts "Power waveform only: isolating physical clock arcs"'] + [
        f"set_disable_timing -from {pin} -to Y [get_cells {{{name}}}]" for name, pin in pins.items()
    ]


def clock_tree(header):
    """Trace real VCD connectivity from the pad, including CTS dummy loads.

    Each two-input clock gate starts one domain. Its enable is data, never
    a clock. A gate driving several CTS roots must only be counted once.
    """
    drivers = defaultdict(list)
    leaves = {}
    root = None
    for block in header.split(b"$scope module ")[1:]:
        name = block.split(b" ", 1)[0].decode()
        pins = {key: code for code, key in re.findall(rb"\$var wire 1 (\S+) (A|B|Y|CLK|Q) \$end", block)}
        if name == "clk_pad":
            root = pins[b"Y"]
        elif b"CLK" in pins and b"Q" in pins:
            leaves[name] = (pins[b"CLK"], pins[b"Q"])
        elif b"Y" in pins and b"A" in pins:
            for pin in (b"A", b"B"):
                if pin in pins:
                    drivers[pins[pin]].append((name, pins[b"Y"], b"B" in pins))
    if not root or not leaves:
        raise ValueError("Missing clock pad or register pins")
    domains = {root: "link"}
    cells, gates = {}, set()
    queue = [root]
    while queue:
        code = queue.pop()
        for name, out, is_gate in drivers.get(code, ()):
            if out in domains:
                raise ValueError(f"Ambiguous clock path through {name}")
            if is_gate:
                gates.add(name)
            domains[out] = name if is_gate else domains[code]
            cells[name] = domains[out]
            queue.append(out)
    if any(clk not in domains for clk, _ in leaves.values()):
        raise ValueError("Clock walk failed to reach all register clock pins")
    return domains, cells, gates, leaves


def measure_clocks(vcd):
    """Measure gated edges, including the boundary pulses of a short window.

    A short rail window contains five complete rising and falling pairs.
    Whole bursts start just before a fall and retain measured mean activity.
    """
    header, data = vcd.read_bytes().split(b"#0\n$dumpvars\n", 1)
    offset = capture_offset(header)
    domains, cells, gates, leaves = clock_tree(header)
    changes = data.split(b"\n$end\n", 1)[1]
    cycles = int(changes.strip().rsplit(b"#", 1)[-1].splitlines()[0]) // PERIOD_PS
    # Use one bit per cycle per polarity. Inverting balance loads swap the
    # output polarity, so classify each event by the source clock phase.
    masks = {code: [0, 0] for code in domains}
    counts = Counter()
    for event in changes.removeprefix(b"#").split(b"\n#"):
        stamp, _, values = event.partition(b"\n")
        cycle, phase = divmod(int(stamp), PERIOD_PS)
        edge = int((phase + offset) % PERIOD_PS < 17000)
        mask = 1 << cycle
        for line in values.splitlines():
            code = line[1:]
            if code in masks:
                if line[:1] not in (b"0", b"1") or cycle >= cycles or masks[code][edge] & mask:
                    raise ValueError(f"Unknown, duplicate or extra clock edge at {stamp}: {line}")
                masks[code][edge] |= mask
            if line[:1] in (b"0", b"1"):
                counts[code] += 1

    full = (1 << cycles) - 1
    patterns = {"link": [full, full]}
    for code, domain in domains.items():
        if patterns.setdefault(domain, masks[code]) != masks[code]:
            raise ValueError(f"Clock branches disagree in domain {domain}")
    enable = {}
    for name, (rise, fall) in patterns.items():
        if offset:
            if cycles != 5 or rise != fall:
                raise ValueError(f"Incomplete gated pulse in {name}")
        elif (rise << 1) & full != fall & ~1:
            raise ValueError(f"Incomplete gated pulse in {name}")
        if cycles == 5:
            if not offset and (rise >> 4) != (fall & 1):
                raise ValueError("Nonperiodic legacy window needs a fresh capture")
            enable[name] = [[(rise >> i) & 1 for i in range(5)] for _ in range(2)]
        else:
            enable[name] = [[edge.bit_count() / cycles] * 5 for edge in (rise, fall)]
    return {"cycles": cycles, "cells": cells, "gates": gates, "enable": enable,
            "registers": {name: domains[clk] for name, (clk, _) in leaves.items()},
            "toggles": {name: counts[q] / cycles for name, (_, q) in leaves.items()}}


def high_activity(trace: bytes, work: Path, cycles: int, first_cycle=None, *, readback=False) -> dict:
    """Rank five-cycle windows by scalar net toggles, a proxy for switching power."""
    header, data = trace.split(b"#0\n$dumpvars\n", 1)
    chip = header.split(b"$scope module chip $end", 1)[1].split(b"$scope module", 1)[0]
    clock_codes, *_ = clock_tree(header)
    signals = {code for code, name in re.findall(rb"\$var wire 1 (\S+) (\S+) \$end", chip)
               if not name.startswith(b"clk") and code not in clock_codes}
    initial, changes = data.split(b"\n$end\n", 1)
    # The last raw period lacks the following fall. Never fabricate a closing edge.
    cycles -= 1
    if cycles < 5:
        raise ValueError("Need five complete rise-to-fall cycles")
    counts = [0] * cycles
    events = []
    for event in changes.removeprefix(b"#").split(b"\n#"):
        stamp, _, values = event.partition(b"\n")
        time = int(stamp)
        if time >= WINDOW_OFFSET_PS + cycles * PERIOD_PS:
            break
        events.append((time, values))
        if time >= WINDOW_OFFSET_PS:
            counts[(time - WINDOW_OFFSET_PS) // PERIOD_PS] += sum(
                line[1:] in signals for line in values.splitlines() if line.startswith((b"0", b"1")))
    peak, peak_first = max((sum(counts[i:i+5]), i) for i in range(cycles - 4))
    first = peak_first if first_cycle is None else first_cycle
    if readback and first_cycle is None:
        # Rank only complete READ_DATA windows with an isolated full-byte
        # transition pair centered in the five cycles. Keep the global peak too.
        pad, = re.findall(rb"\$var wire 46 (\S+) bidir_PAD ", chip)
        payload = [None] * cycles
        samples = {0: None}
        for time, values in events:
            for word in re.findall(rb"(?m)^b([01zx]{46}) " + re.escape(pad) + rb"$", values):
                bits = word[::-1]
                if bits[43:44] == bits[41:42] == b"1" and bits[40:41] == b"0":
                    samples[max(0, (time - WINDOW_OFFSET_PS) // PERIOD_PS)] = int(word[-40:-32], 2)
                else:
                    samples[max(0, (time - WINDOW_OFFSET_PS) // PERIOD_PS)] = None
        byte = None
        for i in range(cycles):
            byte = samples.get(i, byte)
            payload[i] = byte
        _, first = max((sum(counts[i:i+5]), i) for i in range(cycles - 4)
                       if payload[i:i+5] == [0, 0, 255, 0, 0])
    if not 0 <= first <= cycles - 5:
        raise ValueError("Five-cycle comparison window outside the burst")
    toggles = sum(counts[first:first+5])
    if not toggles:
        raise RuntimeError("Missing gate-level activity in VCD")
    # Seed every net with its actual pre-window state, including vectors and X/Z.
    state = {}
    def update(values):
        for line in values.splitlines():
            code = line.split()[1] if line.startswith((b"b", b"r")) else line[1:]
            state[code] = line

    update(initial)
    start = first * PERIOD_PS + WINDOW_OFFSET_PS
    for time, values in events:
        if time >= start:
            break
        update(values)
    with (work / "high-activity.vcd").open("wb") as out:
        out.write(WINDOW_TAG + header + b"#0\n$dumpvars\n" + b"\n".join(state.values()) + b"\n$end\n")
        for time, values in events:
            if start <= time < start + 5 * PERIOD_PS:
                out.write(b"#%d\n" % (time - start) + values + b"\n")
        out.write(b"#%d\n" % (5 * PERIOD_PS))
    return {"first_cycle_zero_based": first, "window_offset_ps": WINDOW_OFFSET_PS, "cycles": 5, "nonclock_scalar_toggle_proxy": toggles,
            "peak_first_cycle_zero_based": peak_first, "peak_toggles": peak}


def sram_cycle(active, *, dual_reads=False):
    """Allow only an active weight bank plus the input bank in paired-read captures."""
    if len(active) < 2:
        return tuple(active[0]) if active else (None, "idle")
    banks = [bank for bank, _ in active]
    if dual_reads and banks in ([0, 2], [1, 2]) and all(op == "read" for _, op in active):
        return banks, "read"
    raise ValueError("Multiple banks active on one clock outside the read policy")


def sram_commands(vcd, *, dual_reads=False):
    """Sample all 16 macro controls just before each rising edge of the short window."""
    header, data = vcd.read_bytes().split(b"#0\n$dumpvars\n", 1)
    cells = {}
    for block in header.split(b"$scope module ")[1:]:
        m = re.search(rb"\.banks\[(\d)\]\.lanes\[(\d)\]\.mem \$end", block.partition(b"\n")[0])
        if m:
            cells[int(m[1]), int(m[2])] = {key: code for code, key in re.findall(
                rb"\$var wire 1 (\S+) (CLK|CEN|GWEN) \$end", block)}
    if len(cells) != 16 or any(len(pins) != 3 for pins in cells.values()):
        raise ValueError("Expected CLK, CEN and GWEN on all 16 SRAMs")
    signals = {code for pins in cells.values() for code in pins.values()}
    initial, events = data.split(b"\n$end\n", 1)
    state = {line[1:]: line[:1] for line in initial.splitlines() if line[1:] in signals}
    commands = []
    for event in events.removeprefix(b"#").split(b"\n#"):
        update = {line[1:]: line[:1] for line in event.splitlines()[1:] if line[1:] in signals}
        rising = [update.get(p[b"CLK"]) == b"1" for p in cells.values()]
        if any(rising):
            if not all(rising):
                raise ValueError("SRAM clocks disagree in the functional netlist")
            active = []
            for bank in range(4):
                lanes = [cells[bank, lane] for lane in range(4)]
                enabled = {state[p[b"CEN"]] for p in lanes}
                if enabled == {b"1"}:
                    continue
                write = {state[p[b"GWEN"]] for p in lanes}
                if enabled != {b"0"} or write not in ({b"0"}, {b"1"}):
                    raise ValueError("Indeterminate or inconsistent SRAM controls")
                active.append((bank, "write" if write == {b"0"} else "read"))
            commands.append(sram_cycle(active, dual_reads=dual_reads))
        state.update(update)
    if len(commands) != 5:
        raise ValueError("Incomplete five-cycle SRAM trace")
    return commands


WORKLOADS = ("q8", "q8-flip", "q8-step", "q8-readback", "q8-readback-high", "q8-skip", "q1", "q2",
             "sherry", "q4", "q2-silu", "warm-reset")


def capture(build: Path, layout: Path, work: Path, first_cycle=None, force_clocks_on=False, workload="q8",
            quiet_reset_metadata=False, *, dual_reads=False, normalize=None) -> Path:
    """Produce an OpenSTA-ready VCD covering only the busy interval at 25 MHz."""
    from implement import routed_layout
    layout = layout or routed_layout(build)
    netlist = (layout / "chip_top.pnl.v").resolve(strict=True)
    digest = hashlib.sha256(netlist.read_bytes()).hexdigest()
    work.mkdir(parents=True, exist_ok=True)
    # Use the project's cocotb shell for simulation, independent of the SciPy interpreter.
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PDK_ROOT"] = json.loads((build / "resolved-config.json").read_text())["PDK_ROOT"]
    forced = gate_enables(netlist.read_text()) if force_clocks_on else {}
    if force_clocks_on and not forced:
        raise ValueError("No phase gates to force on this netlist")
    env["FP32_FORCE_GATE_PINS"] = json.dumps(forced)
    env["FP32_POWER_WORKLOAD"] = workload
    env.pop("FP32_RESET_METADATA_PIN", None)
    if quiet_reset_metadata:
        review = json.loads((layout / "phase-gates/phase-gates.json").read_text())
        meta, = {c["phases"]["meta"]["gate"] for c in review["corners"]}
        cell, pin = meta.split("/")
        if workload != "warm-reset" or forced or gate_enables(netlist.read_text()).get(cell) != pin:
            raise ValueError("Quiet metadata needs a verified gate pin and the normal warm-reset workload")
        env["FP32_RESET_METADATA_PIN"] = meta
    with TemporaryDirectory(dir=work.resolve()) as output:
        command = ["python3", "-B", "verification/sim/run_fp32_chip.py",
                   "--netlist", str(netlist), "--power-activity", "--output", output]
        with (work / "activity.log").open("w") as log:
            subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        run = json.loads((Path(output) / "run.json").read_text())
        if run["status"] != "PASS" or run["netlist_sha256"] != digest:
            raise RuntimeError("Power capture failed or the powered netlist changed during simulation")
        # Icarus writes an artificial X transition on every signal at $dumpoff.
        trace, stop, _ = (Path(output) / "burst.vcd").read_bytes().partition(b"$dumpoff")
        if not stop or not re.search(rb"\$timescale\s+1ps\s+\$end", trace):
            raise RuntimeError("Incomplete power capture or unexpected VCD timescale")
        timestamps = list(re.finditer(rb"(?m)^#(\d+)$", trace))
        start = int(timestamps[0][1])
        duration = int(timestamps[-1][1]) - start
        if workload == "warm-reset":
            if duration // PERIOD_PS != 8:
                raise RuntimeError("Expected four reset and four release cycles")
        elif duration < 1024 * PERIOD_PS:
            raise RuntimeError("Power capture is shorter than a 4 KiB word burst")
        trace = re.sub(rb"(?m)^#(\d+)$", lambda m: b"#%d" % (int(m[1]) - start), trace)
        if normalize is not None:
            run.update(physical_duration_ps=duration, physical_hash=hashlib.sha256(trace).hexdigest())
            trace, duration, run["clock_edges"] = normalize(trace)
        run.update(duration_ps=duration, vcd_sha256=hashlib.sha256(trace).hexdigest(),
                   forced_gate_pins=forced, workload=workload, reset_metadata_pin=env.get("FP32_RESET_METADATA_PIN"))
        run["high_activity"] = high_activity(trace, work, duration // PERIOD_PS, first_cycle,
                                             readback=workload.startswith("q8-readback"))
        run["sram_commands"] = sram_commands(work / "high-activity.vcd", dual_reads=dual_reads)
        if workload == "warm-reset" and any(op != "idle" for _, op in run["sram_commands"]):
            raise ValueError("Expected idle SRAM during warm reset")
        vcd = work / "busy.vcd"
        vcd.write_bytes(trace)
        (work / "activity.json").write_text(json.dumps(run, indent=2) + "\n")
        return vcd
