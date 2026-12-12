"""Multi-package Profile-2 Rev 3 powered array test over one shared external link."""

import random

import cocotb
from cocotb.triggers import Timer

from model.fp32_matmul import (
    BANK0_BASE, BANK1_BASE, SX_BASE, SW_BASE, X_BASE, Y_BASE,
    WFORMAT_Q4_0, WFORMAT_Q8_0, WSCALE_K32,
    FP32Descriptor, execute_tile, pack_weights,
)
from verification.sim.test_fp32_chip import Profile2PinHost, f16_bits, pack_i8_mat, pack_u16_mat


class ArraySlotHost(Profile2PinHost):
    def __init__(self, dut):
        super().__init__(dut)
        self.real_dut = dut
        self.slot = 0

    async def select(self, slot: int) -> None:
        self.slot = slot
        await Timer(1, unit="ns")
        self.real_dut.select_onehot.value = 0
        self.last_outputs = None
        await self.tick()
        await Timer(1, unit="ns")
        self.real_dut.select_onehot.value = 1 << slot
        self.last_outputs = None
        await self.tick()

    async def reset(self):
        self.real_dut.select_onehot.value = 1
        await super().reset()
        await self.select(0)


@cocotb.test()
async def powered_profile2_packages_share_link(dut):
    """Each selected package must retain its own job across other slot traffic."""
    host = ArraySlotHost(dut)
    await host.reset()
    slots = len(dut.select_onehot)
    assert slots in (2, 4, 8)
    rng = random.Random(20261209)
    m, n, k = 2, 16, 64
    jobs = []
    expected = []

    def scale():
        return f16_bits(rng.uniform(-1.2, 1.2))

    # Each slot receives distinct data at the same addresses. Alternating
    # formats exercise both weight banks and unequal job durations.
    for slot in range(slots):
        await host.select(slot)
        await host.info()
        bank = slot % 2
        limit = 128 if bank else 8
        fmt = WFORMAT_Q8_0 if bank else WFORMAT_Q4_0
        desc = FP32Descriptor(m=m, n=n, k=k, first=True, wformat=fmt, wscale_group=WSCALE_K32, wbank=bank)
        x = [[rng.randint(-127, 127) for _ in range(k)] for _ in range(m)]
        sx = [[scale() for _ in range(k // 32)] for _ in range(m)]
        w = [[rng.randint(-limit, limit - 1) for _ in range(n)] for _ in range(k)]
        sw = [[scale() for _ in range(n)] for _ in range(k // 32)]
        sram = bytearray(16384)
        for addr, data in (
            (X_BASE, pack_i8_mat(x)), (SX_BASE, pack_u16_mat(sx)),
            (SW_BASE, pack_u16_mat(sw)), (BANK1_BASE if bank else BANK0_BASE, pack_weights(w, fmt)),
        ):
            sram[addr:addr + len(data)] = data
            await host.write_burst(addr, data)
        execute_tile(sram, desc)
        jobs.append(desc)
        expected.append(bytes(sram[Y_BASE:Y_BASE + m * n * 4]))

    assert len(set(expected)) == slots
    for slot, desc in enumerate(jobs):
        await host.select(slot)
        await host.launch_fp32(desc)

    for slot in reversed(range(slots)):
        await host.select(slot)
        await host.wait_fp32()
        st = await host.stats()
        assert not st["busy"] and st["last_valid"] and st["cycles_total"] > 0
        got = await host.read_burst(Y_BASE, m * n * 4)
        assert got == expected[slot], f"Slot {slot} output mismatch in {slots}-package array"
    dut._log.info("Verified independent jobs and readbacks on all %d slots", slots)
