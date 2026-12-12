"""Phase sequencing, interlocks and the actual host-top sampler boundary."""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

QUARTER = int(os.environ['TEST_QUARTER_CYCLES'])


class Bench:
    def __init__(self, dut):
        self.d = dut
        self.control = dut.top.sampling_clock
        cocotb.start_soon(Clock(dut.clk, 10, unit='ns').start())

    async def edge(self):
        await RisingEdge(self.d.clk)
        await ReadOnly()

    async def drive(self, **values):
        await FallingEdge(self.d.clk)
        for name, value in values.items():
            getattr(self.d, name).value = value & 511 if name == 'target_steps' else value

    async def boot(self, *, deny_lock=False):
        await self.drive(rst_n=0, release_reset=0, enable_requested=0, apply=0,
                         target_steps=0, deny_lock=int(deny_lock), drop_lock=0,
                         suppress_ack=0, c2h_data=0, c2h_valid=0, h2c_ready=0)
        for _ in range(5):
            await self.edge()
            assert not int(self.d.if_enable.value)
        await self.drive(rst_n=1)
        if not deny_lock:
            await self.settled(0)

    async def settled(self, expected, limit=3000):
        for _ in range(limit):
            await self.edge()
            assert not int(self.control.fault.value), 'Unexpected phase fault'
            if int(self.control.settled.value):
                assert int(self.control.phase_steps.value) == expected & 511
                assert int(self.control.locked.value)
                assert not int(self.control.busy.value)
                return
        raise AssertionError('Phase did not settle')

    async def command(self, target):
        await self.drive(apply=0, target_steps=target)
        await self.edge()
        await self.drive(apply=1)
        await self.edge()
        await self.drive(apply=0)

    async def fault(self, limit=100):
        for _ in range(limit):
            await self.edge()
            if int(self.control.fault.value):
                assert not int(self.control.settled.value)
                assert not int(self.d.if_enable.value)
                assert not int(self.d.reset_n.value)
                return
        raise AssertionError('Expected phase fault did not latch')

    async def recover(self):
        await self.drive(enable_requested=0, release_reset=0, deny_lock=0,
                         drop_lock=0, suppress_ack=0)
        await self.command(0)
        await self.settled(0)
        assert int(self.control.mmcm.model_steps.value) == 0


@cocotb.test()
async def phase_steps_and_capture(dut):
    b = Bench(dut)
    await b.boot()
    for steps in (-112, -56, 0, 56, 112):
        await b.drive(enable_requested=0, release_reset=0)
        await b.command(steps)
        await b.settled(steps)
        assert int(b.control.mmcm.model_steps.value) & 0xffffffff == steps & 0xffffffff
        await b.drive(enable_requested=1, release_reset=1)
        for _ in range(1100 * QUARTER):
            await b.edge()
            if int(dut.top.active.value):
                break
        else:
            raise AssertionError('Bridge did not start')
        previous = None
        for index in range(4):
            await RisingEdge(dut.link_clk)
            now = get_sim_time(unit='ps')
            if previous is not None:
                assert now - previous == 40000 * QUARTER
            previous = now
            # Distinct values before and after the capture window prove that
            # the related-clock sampler captures once, then holds for phase1.
            await Timer(2000, unit='ps')
            value = 0x40 + index
            dut.c2h_data.value = value
            dut.c2h_valid.value = index & 1
            dut.h2c_ready.value = (index + 1) & 1
            await FallingEdge(dut.top.sample_clk)
            sampled_at = get_sim_time(unit='ps')
            await ReadOnly()
            assert abs(sampled_at - now - (5000 + steps * 1000 / 56)) <= 1
            assert int(dut.top.bridge.sampled_c2h_data.value) == value
            assert int(dut.top.bridge.sampled_c2h_valid.value) == index & 1
            assert int(dut.top.bridge.sampled_h2c_ready.value) == (index + 1) & 1
            await Timer(8000 - (sampled_at - now), unit='ps')
            dut.c2h_data.value = value ^ 0xff
            await Timer(3000, unit='ps')
            await ReadOnly()
            assert int(dut.top.bridge.sampled_c2h_data.value) == value


@cocotb.test()
async def phase_interlocks_and_recovery(dut):
    b = Bench(dut)
    await b.boot()
    for invalid in (-113, 113, -256, 255):
        await b.command(invalid)
        await b.fault()
        await b.command(1)  # A nonzero request cannot clear the fault.
        await b.fault()
        await b.recover()
    for controls in ({'enable_requested': 1}, {'release_reset': 1}):
        await b.drive(**controls)
        await b.command(10)
        await b.fault()
        await b.recover()
    await b.command(112)
    await b.command(-112)  # Reject a second command during an active move.
    await b.fault()
    await b.recover()
    # Holding apply high is one request, not an auto-retriggering step train.
    await b.drive(target_steps=56, apply=1)
    await b.settled(56)
    for _ in range(50):
        await b.edge()
        assert int(b.control.settled.value)
        assert int(b.control.phase_steps.value) == 56
    await b.drive(apply=0, enable_requested=1, release_reset=1)
    await b.edge()
    assert int(dut.if_enable.value)
    await b.drive(drop_lock=1)
    await b.fault()
    await b.recover()


@cocotb.test()
async def phase_timeouts(dut):
    b = Bench(dut)
    await b.boot(deny_lock=True)
    await b.fault(limit=65600)
    await b.recover()
    await b.drive(suppress_ack=1)
    await b.command(1)
    await b.fault(limit=100)
    await b.recover()
