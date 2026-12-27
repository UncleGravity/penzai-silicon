"""Pin-only startup and abort checks on the four-state Rev 3 package."""

import struct

import cocotb
from cocotb.triggers import Timer
from test_fp32_chip import Profile2PinHost

from verification.reference import fp32_matmul as m


async def restart(host, lead_ns, pause_ns):
    """Assert reset with the clock stopped, then issue four reset and four release clocks."""
    dut = host.dut
    await Timer(1, unit="ns")
    dut.clk.value = 0
    dut.rst_n.value = 0
    dut.h2c_valid.value = 0
    dut.h2c_data.value = 0
    dut.c2h_ready.value = 0
    await Timer(pause_ns, unit="ns")
    assert host._outputs() == (0, 0, 0, 0)
    assert int(dut.c2h_data.value) == 0
    for _ in range(4):
        await host.tick(reset=True)

    # Move the release within the 17 ns low phase. Check every cycle
    # instead of waiting indefinitely for READY or discarding stale bytes.
    await Timer(1, unit="ns")
    dut.clk.value = 0
    await Timer(host.low_ns - lead_ns, unit="ns")
    dut.rst_n.value = 1
    await Timer(lead_ns, unit="ns")
    assert host._outputs() == (0, 0, 0, 0)
    dut.clk.value = 1
    await Timer(host.high_ns - 1, unit="ns")
    assert host._outputs() == (0, 0, 0, 0)
    for _ in range(3):
        assert not (await host.tick()).output_valid
        assert host.last_outputs[3] == 0
    assert host.last_outputs[0] == 1
    await host.info()
    stats = await host.stats()
    assert not stats["busy"] and not stats["last_valid"]
    assert stats["last_done_status"] == m.STATUS_DONE
    assert not any(stats[key] for key in ("cycles_total", "cycles_compute", "cycles_wait", "sram_ops"))


async def first_tile(host, index):
    # Fresh operands and a different answer after every reset. Do not
    # initialize SRAM globally or depend on a partially written transaction.
    bank = index % 2
    desc = m.FP32Descriptor(4, 16, 32, wbank=bank)
    x = [index + 1, -2, 3, -4]
    w = [1, -1] * 8
    await host.write_burst(m.X_BASE, m.pack_inputs_int8([[v] * 32 for v in x]))
    await host.write_burst(m.SX_BASE, struct.pack("<e", 0.5) * 4)
    await host.write_burst(m.SW_BASE, struct.pack("<e", 0.25) * 16)
    await host.write_burst(m.BANK1_BASE if bank else m.BANK0_BASE, m.pack_weights([w] * 32, desc.wformat))
    await host.launch_fp32(desc)
    await host.wait_fp32()
    expected = b"".join(struct.pack("<f", 4 * a * b) for a in x for b in w)
    assert await host.read_burst(m.Y_BASE, len(expected)) == expected
    return desc


@cocotb.test()
async def powered_startup_recovery(dut):
    """Start with uninitialized registers and SRAM, then reset during active work."""
    host = Profile2PinHost(dut)
    host.high_ns, host.low_ns, host.max_cycles = 23, 17, 2048
    previous = None
    for index, (case, lead, pause) in enumerate((
        ("cold", 14, 60), ("write", 9, 15), ("compute", 4, 120),
        ("stalled_read", 12, 500), ("header", 6, 32),
    )):
        if case == "write":
            await host.send_words(m.proto_request(m.OP_WRITE, m.X_BASE, 128))
            await host.status(m.STATUS_ACCEPT)
            await host.send_words([0xDEADBEEF] * 9)
        elif case == "compute":
            assert previous is not None
            await host.launch_fp32(previous)
            assert (await host.stats())["busy"]
        elif case == "stalled_read":
            await host.send_words(m.proto_request(m.OP_READ, m.Y_BASE, 64))
            await host.status(m.STATUS_ACCEPT)
            await host.receive_bytes(7, require_irq=True)
            for _ in range(4):
                assert (await host.tick(require_irq=True)).output_valid
        elif case == "header":
            await host.send_words(m.proto_request(m.OP_RUN, 0, 32)[:3])

        await restart(host, lead, pause)
        previous = await first_tile(host, index)
        dut._log.info("PASS %s: release %d ns before rise, pause %d ns", case, lead, pause)
