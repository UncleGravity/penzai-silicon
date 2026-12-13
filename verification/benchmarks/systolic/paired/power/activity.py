"""Measure one powered run, with observed per-cycle SRAM commands and phase clocks."""

import argparse
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from core import BASE, LAYOUT, OUT, PDK, ROOT, digest, ir, read, write
from supply import space

act = ir.power_activity


def capture(folder, k, case, build):
    # Stage only the stimulus. Preserve the reference operands, output checks and
    # host requests. The two VCD markers now bracket RUN through WAIT.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        top = Path(tmp)
        for p in ("model", "hardware", "artifacts", "spec"):
            if (ROOT / p).is_dir():
                (top / p).symlink_to(ROOT / p)
        bench = top / "verification/sim"
        bench.mkdir(parents=True)
        sim = ROOT / "verification/sim"
        for f in sim.iterdir():
            if f.name == "run_fp32_chip.py":
                shutil.copyfile(f, bench / f.name)
            elif f.name != "fp32_power.py":
                (bench / f.name).symlink_to(f)
        data = (sim / "fp32_power.py").read_text()
        for old, new in [
            ("32 if epilogue else 256", f"32 if epilogue else {k}"),
            (
                "    await host.launch_fp32(desc)",
                "    await Timer(1, unit='ps')\n    dut.capture.value = 1\n    await host.launch_fp32(desc)",
            ),
            (
                '    await Timer(1, unit="ps")\n    if case != "warm-reset":\n        dut.capture.value = 1',
                "",
            ),
            ('    await Timer(1, unit="ps")\n    if not epilogue:\n        dut.capture.value = 0', ""),
            (
                '    assert after["cycles_compute"] > before["cycles_compute"]\n    await host.wait_fp32()',
                """    assert after["cycles_compute"] > before["cycles_compute"]
    await host.wait_fp32()
    await Timer(1, unit='ps')
    dut.capture.value = 0
    final = await host.stats()
    dut._log.info('TILE_STATS %s', json.dumps(final, sort_keys=True))""",
            ),
        ]:
            if data.count(old) != 1:
                raise ValueError(f"Review updated bench near {old}")
            data = data.replace(old, new)
        (bench / "fp32_power.py").write_text(data)
        original = act.ROOT
        try:
            act.ROOT = top
            act.capture(build, LAYOUT, folder, workload=case)
        finally:
            act.ROOT = original


def census(folder):
    """Count banks just before SRAM rises, combine with actual coincident phase clocks."""
    a = read(folder / "activity.json")
    assert a["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert digest(folder / "busy.vcd") == a["vcd_sha256"]
    cycles = a["duration_ps"] // 40000
    header, data = (folder / "busy.vcd").read_bytes().split(b"#0\n$dumpvars\n", 1)
    chip = header.split(b"$scope module chip $end", 1)[1].split(b"$scope module", 1)[0]
    domains, _, gates, leaves = act.clock_tree(header)
    scalars = {
        code
        for code, name in re.findall(rb"\$var wire 1 (\S+) (\S+) \$end", chip)
        if not name.startswith(b"clk") and code not in domains
    }
    gate_out = {}
    macros = {}
    for block in header.split(b"$scope module ")[1:]:
        name = block.partition(b" ")[0].decode()
        if name in gates:
            gate_out[name] = re.search(rb"\$var wire 1 (\S+) Y \$end", block)[1]
        m = re.search(rb"\.banks\[(\d)\]\.lanes\[(\d)\]\.mem \$end", block.partition(b"\n")[0])
        if m:
            macros[int(m[1]), int(m[2])] = {
                key: code for code, key in re.findall(rb"\$var wire 1 (\S+) (CLK|CEN|GWEN) \$end", block)
            }
    labels = {}
    netlist = (LAYOUT / "chip_top.pnl.v").read_text()
    for name, domain in re.findall(
        r"__dfxt[pn]_2 (\w+) \([^;]*?\.CLK\([^)]*?\.engine\.clk_(fp|mac|meta|pair) ", netlist
    ):
        gate = domains[leaves[name][0]]
        assert labels.setdefault(gate, domain) == domain
    expected = {"fp", "mac", "meta"}
    if ".engine.run_pair " in netlist:
        expected.add("pair")
    assert set(labels) == set(gate_out) and set(labels.values()) == expected
    assert len(macros) == 16 and all(len(p) == 3 for p in macros.values())
    signals = {code for m in macros.values() for code in m.values()} | set(gate_out.values())
    initial, changes = data.split(b"\n$end\n", 1)
    del data, header
    state = {line[1:]: line[:1] for line in initial.splitlines() if line[1:] in signals}
    commands, counts, phase = [], [0] * cycles, []
    # replay.data_events supports payload, clock and READY. Keep auxiliary
    # probes out of bus turnaround and response edges it cannot represent.
    eligible = [True] * cycles
    old = re.search(rb"(?m)^b([01zx]+) &$", initial)[1]
    for event in changes.removeprefix(b"#").split(b"\n#"):
        stamp, _, values = event.partition(b"\n")
        slot = (int(stamp) - act.WINDOW_OFFSET_PS) // 40000
        ls = values.splitlines()
        for bits in re.findall(rb"(?m)^b([01zx]+) &$", values):
            t, offset = divmod(int(stamp) - 18000, 40000)
            if 0 <= t < cycles:
                eligible[t] &= len(bits) == len(old) == 46 and all(
                    {x, y} == {48, 49} and ((bit < 32 and offset == 23000) or (bit == 40 and offset == 2000))
                    for bit, (x, y) in enumerate(zip(old[::-1], bits[::-1]))
                    if x != y
                )
            old = bits
        if 0 <= slot < cycles:
            counts[slot] += sum(line[1:] in scalars for line in ls if line.startswith((b"0", b"1")))
        update = {line[1:]: line[:1] for line in ls if line[1:] in signals}
        rising = [update.get(m[b"CLK"]) == b"1" for m in macros.values()]
        if any(rising):
            assert all(rising) and len(commands) == slot
            active = []
            for b in range(4):
                words = [macros[b, lane] for lane in range(4)]
                en = {state[m[b"CEN"]] for m in words}
                if en == {b"1"}:
                    continue
                w = {state[m[b"GWEN"]] for m in words}
                assert en == {b"0"} and w in ({b"1"}, {b"0"})
                active.append([b, "read" if w == {b"1"} else "write"])
            assert len(active) <= 1
            commands.append(active[0] if active else [None, "idle"])
            phase.append([labels[gate] for gate, pin in gate_out.items() if update.get(pin) == b"1"])
        state.update(update)
    assert len(commands) == cycles
    first = a["high_activity"]["first_cycle_zero_based"]
    assert commands[first : first + 5] == a["sram_commands"]
    assert sum(counts[first : first + 5]) == a["high_activity"]["nonclock_scalar_toggle_proxy"]
    ops = Counter(f"b{b}-{op}" if b is not None else op for b, op in commands)
    search = {}
    for b, op, clk in (
        (0, "read", "mac"),
        (0, "read", "pair"),
        (3, "write", "fp"),
        (3, "read", "fp"),
        (3, "write", None),
        (3, "read", None),
        (1, "write", "fp"),
    ):
        hits = [int(cmd == [b, op] and (not clk or clk in phases)) for cmd, phases in zip(commands, phase)]
        num, toggles, start = max(
            (sum(hits[t : t + 5]), sum(counts[t : t + 5]), t)
            for t in range(cycles - 5)
            if all(eligible[t : t + 5])
        )
        search[f"b{b}-{op}-{clk or 'any'}"] = {
            "count": sum(hits),
            "best_overlap": num,
            "toggles": toggles,
            "first": start,
            "commands": commands[start : start + 5],
            "phases": phase[start : start + 5],
        }
    summary = {
        "cycles": cycles,
        "operations": dict(ops),
        "search": search,
        "gate_labels": labels,
        "peak_phase": phase[first : first + 5],
        "peak_commands": commands[first : first + 5],
    }
    write(folder / "census.json", summary)
    print(folder.name, summary["operations"], summary["peak_phase"], flush=True)
    return summary


def energy(folder, cfg):
    c = read(folder / "census.json")
    a = read(folder / "activity.json")
    stats = re.findall(r"TILE_STATS (.+)", (folder / "activity.log").read_text())
    assert len(stats) == 1
    import json

    st = json.loads(stats[0])
    assert st["last_valid"] and not st["busy"]
    counts = Counter()
    for op, n in c["operations"].items():
        counts[op.split("-")[-1]] += n
    cycles = c["cycles"]
    assert sum(counts.values()) == cycles
    # All compute requests plus the concurrent 4096 B host transfer.
    assert counts["read"] + counts["write"] == st["sram_ops"]
    assert c["operations"]["b1-write"] == 1024
    if (folder / "transient-ir-report.json").exists():
        data = read(folder / "transient-ir-report.json")
        assert data["vcd_sha256"] == a["vcd_sha256"]
        edges, reg = data["logic_edges"], data["registers"]
    else:
        activity = {name: act.measure_clocks(folder / f"{name}.vcd") for name in ("busy", "high-activity")}
        assert activity["busy"]["cycles"] == cycles
        print("Measuring TT power", folder, cycles, flush=True)
        ir.power_timing.RC_CORNERS = ("nom",)
        ir.power_timing.measure(LAYOUT, folder, cfg)
        edges = ir.power_edges.estimate(folder, LAYOUT, cfg, activity)
        reg, _ = ir.power_registers.estimate(folder, LAYOUT, 5, activity, PDK)
    mW = {
        "switching": edges["busy_mw"],
        "clocks": edges["clocks"]["busy_mw"],
        "register_internal": reg["busy"]["internal_mw"],
    }
    ns = cycles * 40
    out = {
        "census": c,
        "counters": st,
        "gate": a,
        "power_mW": mW,
        "total_ns": ns,
        "sram": {},
        "netlist_sha256": digest(LAYOUT / "chip_top.pnl.v"),
        "spef_sha256": digest(LAYOUT / "signoff/spef/nom.spef"),
    }
    out["logic_nominal_nJ"] = sum(mW.values()) * ns / 1000
    for label in ("bank1b3", "bank3b1-highc"):
        model = read(OUT / "profiles" / f"sram-{label}-3310mv-50ps.json")["operations"]
        pC = {op: x["profile_charge_pC"] for op, x in model.items()}
        # 4 active bytes per command, remainder idle. No double-counting.
        total_pC = 4 * (counts["read"] * pC["read"] + counts["write"] * pC["write"])
        total_pC += (cycles * 16 - 4 * (counts["read"] + counts["write"])) * pC["idle"]
        e = total_pC * 3.3 / 1000
        out["sram"][label] = {
            "energy_nJ": e,
            "total_nominal_nJ": out["logic_nominal_nJ"] + e,
            "total_guarded_nJ": 1.1 * out["logic_nominal_nJ"] + e,
        }
    print(folder, out["logic_nominal_nJ"], out["sram"], flush=True)
    write(folder / "energy.json", out)


def main():
    """Capture a complete RUN or the production concurrent-host interval."""
    import sys

    import core
    from models import verify_models

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", choices=("q2", "q4", "q8-step"))
    p.add_argument("--k", type=int, choices=(128, 256), default=256)
    p.add_argument("--host-only", action="store_true")
    p.add_argument("--energy-only", action="store_true")
    p.add_argument(
        "--window",
        choices=("b0-read-mac", "b0-read-pair", "b3-write-fp", "b3-read-fp", "b1-write-fp"),
        help="Additional five-cycle interval by census label",
    )
    args = p.parse_args()
    space()
    verify_models()
    build = Path(os.environ["POWER_BUILD"]).resolve()
    short = args.host_only or args.case == "q8-step"
    assert not (short and (args.k != 256 or args.energy_only))
    primary = args.case if short else f"{args.case}_tile{args.k}"
    name = primary if not args.window else f"{primary}_{args.window}"
    original = BASE / primary
    folder = BASE / name
    folder.mkdir(parents=True, exist_ok=True)
    if not (original / "activity.json").exists():
        if args.window:
            raise ValueError("Run the primary capture first")
        if short:
            act.capture(build, LAYOUT, original, workload=args.case)
        else:
            capture(original, args.k, args.case, build)
    meta = read(original / "activity.json")
    assert meta["status"] == "PASS" and meta["netlist_sha256"] == digest(LAYOUT / "chip_top.pnl.v")
    assert meta["vcd_sha256"] == digest(original / "busy.vcd")
    assert meta["workload"] == args.case and not meta["forced_gate_pins"]
    if args.window:
        assert not args.energy_only
        pick = read(original / "census.json")["search"][args.window]
        if not pick["count"]:
            raise ValueError(f"No {args.window} commands")
        meta["high_activity"] = act.high_activity(
            (original / "busy.vcd").read_bytes(), folder, meta["duration_ps"] // 40000, pick["first"]
        )
        meta["sram_commands"] = list(map(list, act.sram_commands(folder / "high-activity.vcd")))
        assert meta["sram_commands"] == pick["commands"]
        write(folder / "activity.json", meta)
        if not (folder / "busy.vcd").exists():
            (folder / "busy.vcd").symlink_to(original / "busy.vcd")
    else:
        census(original)
    if not args.energy_only:
        # Reuse the verified VCD with the production nine-corner power extraction.
        # A low-voltage screen failure is a measurement, not a missing report.
        assert digest(folder / "busy.vcd") == meta["vcd_sha256"]
        act.capture = lambda *_, **kw: folder / "busy.vcd"
        sys.argv = [
            "capture.py",
            "--build",
            str(build),
            "--layout",
            str(LAYOUT),
            "--recorded-window-only",
            "--workload",
            args.case,
            "--refine-zones",
            "--step-ps",
            "5",
            "--core-current-scale",
            "1.1",
            "--out",
            str(folder),
        ]
        try:
            ir.main()
        except SystemExit as exc:
            if str(exc) != "Rev 3 power screen fell below 3.0 V":
                raise
            print(exc)
        core.prepare(name, OUT / name)
    if not short and not args.window:
        energy(folder, read(build / "resolved-config.json"))


if __name__ == "__main__":
    main()
