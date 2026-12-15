# SPDX-License-Identifier: Apache-2.0
"""Capture the slow bridge, preserving a hash of its clock-normalized copy for energy extraction."""

import os
import re
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import activity
from core import BASE, LAYOUT, ROOT, read, write
from power_grid import power_activity as act


def compress(trace):
    # The zero-delay simulator emits no events during these two 20 ns gaps.
    # Keep the 25 MHz extractor's 18 ns rise and 41 ns fall offsets.
    stamps = []

    def stamp(m):
        t = int(m[1])
        n, phase = divmod(t, 80000)
        delta = 20000 if phase >= 38000 else 0
        assert phase <= 18000 or 38000 <= phase <= 60000, (t, phase)
        value = n * 40000 + phase - delta
        assert not stamps or value > stamps[-1]
        stamps.append(value)
        return b"#%d" % value

    out = re.sub(rb"(?m)^#(\d+)$", stamp, trace)
    assert b"$var wire 1 ' clk_PAD" in out

    def edges(data):
        t = 0
        for a, b in re.findall(rb"(?m)^(?:#(\d+)|([01])')$", data):
            if a:
                t = int(a)
            elif t:
                yield t, b

    old, new = list(edges(trace)), list(edges(out))
    assert len(old) == len(new) and old
    for (t, v), (u, w) in zip(old, new):
        assert v == w and t // 80000 == u // 40000
        assert (t % 80000, u % 40000) == ((38000, 18000) if v == b"1" else (1000, 1000)), (t, u, v)
    assert len(old) == 2 * (stamps[-1] // 40000)
    return out, stamps[-1], len(old)


def capture(folder, build, case, mode, *, cold=False):
    assert mode in ("compute", "read", "write")
    assert case == ("q8-readback" if mode == "read" else "q8-step")
    folder.mkdir(parents=True, exist_ok=True)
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
        assert data.count("host.high_ns, host.low_ns = 23, 17") == 1
        assert data.count("    desc = FP32Descriptor(m=m,") == 1
        data = data.replace(
            "host.high_ns, host.low_ns = 23, 17",
            "host.high_ns, host.low_ns = 43, 37\n    host.hold_last_tx = True",
        )
        data = data.replace(
            "    desc = FP32Descriptor(m=m,",
            "    m = 1\n    desc = FP32Descriptor(m=m,",
        )
        a = data.index("    await host.launch_fp32(desc)")
        b = data.index("    assert await host.read_burst(Y_BASE", a)
        data = (
            data[:a]
            + f"""    mode = {mode!r}
    if mode == "compute" and not {cold!r}:
        # Initialize both reset-free row payloads outside the measured trace.
        from dataclasses import replace
        await host.launch_fp32(replace(desc, m=2))
        await host.wait_fp32()
    if mode != "compute":
        # Prime the registered compute inputs before a serial transfer.
        await host.launch_fp32(desc)
        await host.wait_fp32()
        await Timer(1, unit="ps")
        dut.capture.value = 1
    if readback:
        assert await host.read_burst(idle, len(next_weights)) == next_weights
    else:
        await host.write_burst(idle, next_weights)
    await Timer(1, unit="ps")
    dut.capture.value = int(mode == "compute")
    for _ in range(4):
        await host.launch_fp32(desc)
        await host.wait_fp32()
    await Timer(1, unit="ps")
    dut.capture.value = 0
    final = await host.stats()
    dut._log.info('SERIAL %s', json.dumps(final, sort_keys=True))
"""
            + data[b:]
        )
        (bench / "fp32_power.py").write_text(data)
        with patch.object(act, "ROOT", top):
            act.capture(build, LAYOUT, folder, workload=case, normalize=compress)

    meta = read(folder / "activity.json")
    meta.update(
        serial_mode=mode,
        period_ns=80,
        high_ns=43,
        active_rows=1,
        captured_tiles=4 if mode == "compute" else 0,
        primer_rows=0 if cold else (2 if mode == "compute" else 1),
    )
    write(folder / "activity.json", meta)


if __name__ == "__main__":
    import sys

    mode = os.environ["SLOW_MODE"]
    case = "q8-readback" if mode == "read" else "q8-step"
    cold = mode == "compute" and sys.argv[1:] == ["--cold-check"]
    if mode not in ("compute", "read", "write") or (len(sys.argv) != 1 and not cold):
        raise SystemExit("Set SLOW_MODE to compute, read or write in a fresh POWER_OUT")
    folder = BASE / ("cold-" + case if cold else case)
    if not (folder / "activity.json").exists():
        capture(folder, Path(os.environ["POWER_BUILD"]), case, mode, cold=cold)
    info = read(folder / "activity.json")
    assert info["status"] == "PASS" and info["serial_mode"] == mode
    if cold:
        assert not info["primer_rows"] and info["captured_tiles"] == 4
        activity.census(folder)
    else:
        assert info["primer_rows"] == (2 if mode == "compute" else 1)
        vcd = (folder / "high-activity.vcd").read_bytes()
        changes = vcd.split(b"#0\n$dumpvars\n", 1)[1].split(b"\n$end\n", 1)[1]
        assert not any(line.startswith(b"x") for line in changes.splitlines())
        sys.argv.append(case)
        activity.main()
    if mode == "compute":
        labels = read(folder / "census.json")["gate_labels"]
        trace = act.measure_clocks(folder / "busy.vcd")
        counts = {
            name: round(trace["enable"][key][0][0] * trace["cycles"])
            for key, name in labels.items()
        }
        assert counts["pair"] == 0 and counts["mac"] > 0
        if "acc0" in counts:
            assert all(counts[f"acc{i}"] > 0 for i in range(4))
            assert all(counts[f"acc{i}"] == 0 for i in range(4, 8))
        write(folder / "serial-clocks.json", counts)
