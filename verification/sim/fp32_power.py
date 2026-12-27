"""Record powered gate activity during a tile and a concurrent host transfer."""

import json
import os
import random

import cocotb
from cocotb.handle import Force, Release
from cocotb.triggers import Timer
from test_fp32_chip import Profile2PinHost, f16_bits, pack_i8_mat, pack_u16_mat

from verification.reference.fp32_matmul import (
    ACT_NONE,
    ACT_SILU,
    BANK0_BASE,
    BANK1_BASE,
    OP_READ,
    SW_BASE,
    SX_BASE,
    WFORMAT_Q1_0,
    WFORMAT_Q2_0,
    WFORMAT_Q4_0,
    WFORMAT_Q8_0,
    WFORMAT_SHERRY34,
    WSCALE_K32,
    X_BASE,
    Y_BASE,
    FP32Descriptor,
    execute_tile,
    pack_weights,
    proto_request,
)


@cocotb.test()
async def powered_tile_overlap(dut):
    # Optional matched control. Only the three physical AND enables are
    # forced. Keep the original clock, datapath, write enables and checks.
    for name, pin in json.loads(os.environ.get("FP32_FORCE_GATE_PINS", "{}")).items():
        dut._log.info("Forced-clock power control: chip.%s.%s = 1", name, pin)
        dut.chip[name][pin].value = Force(1)
    host = Profile2PinHost(dut)
    host.high_ns, host.low_ns = 23, 17
    await host.reset()
    await host.info()

    rng = random.Random(20261202)
    case = os.environ.get("FP32_POWER_WORKLOAD", "q8")
    fmt = {"q1": WFORMAT_Q1_0, "q2": WFORMAT_Q2_0, "sherry": WFORMAT_SHERRY34,
           "q2-silu": WFORMAT_Q2_0, "warm-reset": WFORMAT_Q8_0,
           "q4": WFORMAT_Q4_0, "q8": WFORMAT_Q8_0, "q8-flip": WFORMAT_Q8_0,
           "q8-readback": WFORMAT_Q8_0, "q8-readback-high": WFORMAT_Q8_0, "q8-step": WFORMAT_Q8_0,
           "q8-skip": WFORMAT_Q8_0}[case]
    # Keep the K32 scale table within 512 bytes and keep compute busy for
    # the entire transfer. Exercise both directions of the bank handoff.
    epilogue = case == "q2-silu"
    m, n, k = 8, 16 if fmt == WFORMAT_Q8_0 else 32, 32 if epilogue else 256
    bank = int(case in ("q1", "sherry", "q8-flip"))
    active, idle = (BANK1_BASE, BANK0_BASE) if bank else (BANK0_BASE, BANK1_BASE)
    sram = bytearray(16384)

    def scales(rows, cols):
        return pack_u16_mat([[f16_bits(rng.uniform(-1.5, 1.5)) for _ in range(cols)] for _ in range(rows)])

    def weights():
        if case == "sherry":
            rows = [[rng.choice((-1, 1)) for _ in range(n)] for _ in range(k)]
            for row in range(0, k, 4):
                for col in range(n):
                    rows[row + rng.randrange(4)][col] = 0
        elif case == "q8-flip":
            rows = [[(-86, 85)[(r + c // 4) % 2] for c in range(n)] for r in range(k)]
        else:
            values = {WFORMAT_Q1_0: (-1, 1), WFORMAT_Q2_0: (-1, 0, 1),
                      WFORMAT_Q4_0: range(-8, 8)}.get(fmt, range(-128, 128))
            rows = [[rng.choice(values) for _ in range(n)] for _ in range(k)]
        return pack_weights(rows, fmt)

    x = [[rng.randint(-127, 127) for _ in range(k)] for _ in range(m)]
    if case == "q8-skip":
        for row in x:
            row[::2] = [0] * (k // 2)
    activations = pack_i8_mat(x)
    for addr, data in ((X_BASE, activations), (SX_BASE, scales(m, k // 32)),
                       (SW_BASE, scales(k // 32, n)), (active, weights())):
        sram[addr:addr + len(data)] = data
        await host.write_burst(addr, data)

    # The next transfer is independent of the active format. Preserve the
    # original Q8 seed sequence, or flip every host bit between 32-bit words.
    next_weights = (b"\xaa" * 4 + b"\x55" * 4) * 512 if case == "q8-flip" else bytes(
        rng.randint(-128, 127) & 255 for _ in range(4096))
    if case == "q8-step":
        # All inputs switch in the same direction on each accepted word.
        next_weights = (bytes(4) + b"\xff" * 4) * 512
    readback = case in ("q8-readback", "q8-readback-high")
    if readback:
        # Keep Q8 operands identical. Read an isolated 00 -> FF -> 00 byte pair
        # repeatedly from the inactive bank while the engine is busy.
        # The final V3 header CRC stays on H2C until a new word is issued.
        host.hold_last_tx = True
        high = case == "q8-readback-high"
        next_weights = (b"\x00\x00\xff" + bytes(5)) * (128 if high else 129)
        held_crc = proto_request(OP_READ, idle, len(next_weights))[-1]
        assert held_crc == (0xa5c2395f if high else 0x53865ab9)
        await host.write_burst(idle, next_weights)
    desc = FP32Descriptor(m=m, n=n, k=k, first=True, wformat=fmt,
                          wscale_group=WSCALE_K32, wbank=bank,
                          act_mode=ACT_SILU if epilogue else ACT_NONE, requant_to_bank2=epilogue)
    execute_tile(sram, desc)
    await host.launch_fp32(desc)
    before = await host.stats()
    assert before["busy"] and before["active_wbank"] == bank
    await Timer(1, unit="ps")
    if case != "warm-reset":
        dut.capture.value = 1
    if readback:
        assert await host.read_burst(idle, len(next_weights)) == next_weights
        assert int(dut.h2c_data.value) == held_crc and not int(dut.h2c_valid.value)
    else:
        await host.write_burst(idle, next_weights)
    await Timer(1, unit="ps")
    if not epilogue:
        dut.capture.value = 0
    after = await host.stats()
    assert after["busy"] and after["active_wbank"] == bank
    assert after["cycles_compute"] > before["cycles_compute"]
    await host.wait_fp32()
    if epilogue:
        await Timer(1, unit="ps")
        dut.capture.value = 0
        for addr, size in ((X_BASE, m * n), (SX_BASE, m * n // 16)):
            assert await host.read_burst(addr, size) == bytes(sram[addr:addr + size])
    assert await host.read_burst(Y_BASE, m * n * 4) == bytes(sram[Y_BASE:Y_BASE + m * n * 4])
    assert await host.read_burst(idle, len(next_weights)) == next_weights
    if case == "warm-reset":
        # Capture four reset and four release clocks with the SRAM idle.
        await host.tick()
        await Timer(1, unit="ps")
        dut.capture.value = 1
        quiet = os.environ.get("FP32_RESET_METADATA_PIN")
        if quiet:
            # Simulation-only counterfactual for the reset-free metadata
            # payload. Change the enable only while the source clock is low.
            name, pin = quiet.split("/")
            gate = dut.chip[name][pin]

            async def suppress():
                await Timer(48, unit="ns")
                gate.value = Force(0)
                await Timer(240, unit="ns")
                gate.value = Release()

            control = cocotb.start_soon(suppress())
        for i in range(8):
            await host.tick(reset=i < 4)
        if quiet:
            await control
        await Timer(1, unit="ps")
        dut.capture.value = 0
        await host.info()
        # Outside the voltage window, prove that the first new job uses
        # its own descriptor and the weights written before warm reset.
        sram[idle:idle + len(next_weights)] = next_weights
        recovery = FP32Descriptor(m=1, n=n, k=k, first=True, wformat=fmt,
                                  wscale_group=WSCALE_K32, wbank=1)
        execute_tile(sram, recovery)
        await host.launch_fp32(recovery)
        await host.wait_fp32()
        assert await host.read_burst(Y_BASE, n * 4) == bytes(sram[Y_BASE:Y_BASE + n * 4])
