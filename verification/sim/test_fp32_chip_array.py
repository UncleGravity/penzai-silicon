# SPDX-License-Identifier: Apache-2.0
"""Verify the same Q4/Q8 jobs in paired- and single-row schedules on a shared link."""

import json
import random
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, Timer
from cocotb.utils import get_sim_time

from verification.reference.fp32_matmul import (
    BANK0_BASE,
    BANK1_BASE,
    SW_BASE,
    SX_BASE,
    WFORMAT_Q4_0,
    WFORMAT_Q8_0,
    WSCALE_K32,
    X_BASE,
    Y_BASE,
    FP32Descriptor,
    execute_tile,
    pack_weights,
)
from verification.sim.test_fp32_chip import (
    Profile2PinHost,
    f16_bits,
    pack_i8_mat,
    pack_u16_mat,
)


class ArraySlotHost(Profile2PinHost):
    def __init__(self, dut):
        super().__init__(dut)
        self.real_dut = dut
        self.hold_last_tx = True

    async def select(self, slot: int) -> None:
        # Change only at falling edges and leave one clock of break before make.
        async def switch(mask):
            await FallingEdge(self.real_dut.clk)
            self.real_dut.select_onehot.value = mask

        for mask in (0, 1 << slot):
            task = cocotb.start_soon(switch(mask))
            self.last_outputs = None
            await self.tick()
            await task

    async def reset(self):
        self.real_dut.select_onehot.value = 1
        await super().reset()
        await self.select(0)


def make_job(rng, bank):
    def scale():
        return f16_bits(rng.uniform(-1.2, 1.2))

    m, n, k = 2, 16, 64
    limit = 128 if bank else 8
    fmt = WFORMAT_Q8_0 if bank else WFORMAT_Q4_0
    desc = FP32Descriptor(
        m=m, n=n, k=k, first=True, wformat=fmt, wscale_group=WSCALE_K32, wbank=bank
    )
    x = [[rng.randint(-127, 127) for _ in range(k)] for _ in range(m)]
    sx = [[scale() for _ in range(k // 32)] for _ in range(m)]
    w = [[rng.randint(-limit, limit - 1) for _ in range(n)] for _ in range(k)]
    sw = [[scale() for _ in range(n)] for _ in range(k // 32)]
    sram = bytearray(16384)
    weights = [
        (SW_BASE, pack_u16_mat(sw)),
        (BANK1_BASE if bank else BANK0_BASE, pack_weights(w, fmt)),
    ]
    for addr, data in [(X_BASE, pack_i8_mat(x)), (SX_BASE, pack_u16_mat(sx)), *weights]:
        sram[addr : addr + len(data)] = data
    execute_tile(sram, desc)
    return desc, x, sx, weights, bytes(sram[Y_BASE : Y_BASE + m * n * 4])


@cocotb.test()
async def powered_profile2_packages_share_link(dut):
    """No host writes during compute. Verify every package, including the second-row clock."""
    slots = len(dut.select_onehot)
    assert slots in (2, 4, 8)
    rng = random.Random(20261209)
    jobs = [make_job(rng, slot % 2) for slot in range(slots)]
    assert len({job[-1] for job in jobs}) == slots
    profiles = {}
    for name, rows, high, low in (("paired", 2, 23, 17), ("serial", 1, 43, 37)):
        await Timer(1, unit="ns")  # Start each clock profile under reset.
        host = ArraySlotHost(dut)
        host.high_ns, host.low_ns = high, low
        await host.reset()
        for slot in range(slots):
            await host.select(slot)
            await host.info()

        start, first = int(get_sim_time("ns")), host.cycles
        totals = [[] for _ in jobs]
        got = [bytearray() for _ in jobs]
        for row in range(0, 2, rows):
            for slot, (_, x, sx, weights, _) in enumerate(jobs):
                await host.select(slot)
                await host.write_burst(X_BASE, pack_i8_mat(x[row : row + rows]))
                await host.write_burst(SX_BASE, pack_u16_mat(sx[row : row + rows]))
                if row == 0:
                    for addr, data in weights:
                        await host.write_burst(addr, data)
            for slot, (desc, *_) in enumerate(jobs):
                await host.select(slot)
                await host.launch_fp32(replace(desc, m=rows))
            for slot in reversed(range(slots)):
                await host.select(slot)
                await host.wait_fp32()
                st = await host.stats()
                assert not st["busy"] and st["last_valid"] and st["cycles_total"] > 0
                totals[slot].append(st["cycles_total"])
                got[slot] += await host.read_burst(Y_BASE, rows * 16 * 4)

        elapsed = int(get_sim_time("ns")) - start
        cycles = host.cycles - first
        assert elapsed == (high + low) * cycles
        for slot in range(slots):
            assert got[slot] == jobs[slot][-1], f"{name} slot {slot} output mismatch"
        pair_edges = [int(dut.slots[i].pair_edges.value) for i in range(slots)]
        assert all((e > 0) == (rows == 2) for e in pair_edges), (name, pair_edges)
        profiles[name] = {
            "rows": rows,
            "high_ns": high,
            "low_ns": low,
            "link_cycles": cycles,
            "elapsed_ns": elapsed,
            "job_cycles": totals,
            "pair_clock_rises": pair_edges,
            "output_sha256": sha256(b"".join(got)).hexdigest(),
        }
        dut._log.info(
            "%s: %d ns over %d slots, pair clock edges %s", name, elapsed, slots, pair_edges
        )
    assert profiles["paired"]["output_sha256"] == profiles["serial"]["output_sha256"]
    Path("array.json").write_text(json.dumps(profiles, indent=2) + "\n")
