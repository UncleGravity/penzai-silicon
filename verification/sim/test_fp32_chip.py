"""Profile-2 Rev 3 FP32 verification through powered chip_top pads and real 16x SRAM macros."""

import random
import struct
from types import SimpleNamespace

import cocotb
from cocotb.triggers import Timer

from verification.reference.fp32_matmul import (
    BANK0_BASE, BANK1_BASE, SX_BASE, SW_BASE, X_BASE, Y_BASE,
    OP_INFO, OP_READ, OP_RUN, OP_STATS, OP_WAIT, OP_WRITE,
    STATUS_ACCEPT, STATUS_BAD_CRC, STATUS_BAD_HEADER, STATUS_BUSY, STATUS_DONE,
    WFORMAT_Q1_0, WFORMAT_Q2_0, WFORMAT_SHERRY34, WFORMAT_Q4_0, WFORMAT_Q8_0,
    WSCALE_K32, WSCALE_K64, WSCALE_K128,
    FP32Descriptor, decode_stats, execute_tile, pack_weights, proto_request, v3_info_words,
)
from verification.reference.memory_transfer import (
    bytes_to_words, crc32c, decode_data, encode_write_data, request, words_to_bytes,
)
from verification.sim.memory_host import MemoryHost
from verification.silicon import paired

EXPECTED_V3_INFO = tuple(v3_info_words())


class PinOnlyView:
    """Gate/chip smoke sees pins only; internal checking belongs to Verilator RTL tests."""
    def __init__(self, dut):
        self.dut = dut

    def __getattr__(self, name):
        if name in ("frontend", "module_board", "chip"):
            raise AttributeError(name)
        if name.startswith("mem_"):
            return SimpleNamespace(value=0)
        return getattr(self.dut, name)


class PinHost(MemoryHost):
    def __init__(self, dut):
        super().__init__(PinOnlyView(dut), max_cycles=200000)
        self.verify_host_commits = False
        self.return_cycles = []

    async def tick(self, **kwargs):
        sample = await super().tick(**kwargs)
        if sample.output_byte is not None:
            self.return_cycles.append(self.cycles - 1)
        return sample

    async def reset(self):
        await self.tick(reset=True)
        await super().reset()


async def locked(host):
    for _ in range(12):
        sample = await host.tick()
        assert not sample.input_ready and not sample.output_valid


def f16_bits(val: float) -> int:
    return struct.unpack("<H", struct.pack("<e", float(val)))[0]


def pack_i8_mat(mat: list[list[int]]) -> bytes:
    return bytes((v & 0xFF) for row in mat for v in row)


def pack_u16_mat(mat: list[list[int]]) -> bytes:
    return b"".join(int(v).to_bytes(2, "little") for row in mat for v in row)


class Profile2PinHost(PinHost):
    high_ns, low_ns = 23, 17

    async def status(self, expected=None, stall=0, rng=None):
        raw = await self.receive_bytes(5, stall=stall, rng=rng)
        code = raw[0]
        got_crc = int.from_bytes(raw[1:5], "little")
        exp_crc = crc32c(bytes([code]))
        assert got_crc == exp_crc, f"Status CRC mismatch: got {got_crc:#010x}, expected {exp_crc:#010x}"
        if expected is not None:
            assert code == expected, f"Status mismatch: got {code:#04x}, expected {expected:#04x}"
        if code != STATUS_ACCEPT:
            self.response_finished()
        return code

    async def info(self, version=3):
        await self.send_words(proto_request(OP_INFO))
        await self.status(expected=STATUS_ACCEPT)
        raw = await self.receive_bytes(36, require_irq=True)
        got = tuple(bytes_to_words(decode_data(raw, 32)))
        assert got == EXPECTED_V3_INFO, f"V3 INFO mismatch: {got} != {EXPECTED_V3_INFO}"
        self.response_finished()
        return got

    async def write_burst(self, addr: int, data: bytes, cadence: bool = False):
        await self.send_words(proto_request(OP_WRITE, addr, len(data)))
        await self.status(expected=STATUS_ACCEPT)
        await self.send_words(encode_write_data(data))
        await self.status(expected=STATUS_DONE)

    async def read_burst(self, addr: int, length: int, cadence: bool = False) -> bytes:
        await self.send_words(proto_request(OP_READ, addr, length))
        await self.status(expected=STATUS_ACCEPT)
        raw = await self.receive_bytes(length + 4, require_irq=True, stall=1 if cadence else 0)
        self.response_finished()
        return decode_data(raw, length)

    async def launch_fp32(self, desc: FP32Descriptor):
        await self.send_words(proto_request(OP_RUN, 0, 32))
        await self.status(expected=STATUS_ACCEPT)
        await self.send_words(desc.encode_with_crc())
        await self.status(expected=STATUS_DONE)

    async def wait_fp32(self, expected_status: int = STATUS_DONE, stall: int = 0):
        await self.send_words(proto_request(OP_WAIT))
        await self.status(expected=STATUS_ACCEPT)
        await self.status(expected=expected_status, stall=stall)

    async def stats(self) -> dict:
        await self.send_words(proto_request(OP_STATS))
        await self.status(expected=STATUS_ACCEPT)
        raw = await self.receive_bytes(24, require_irq=True)
        self.response_finished()
        return decode_stats(raw)


@cocotb.test()
async def powered_profile2_pads_and_protocols(dut):
    """Verify V3 INFO, V1/V2 rejection, 1 KiB burst R/W, STATS, BAD_CRC lock, and async reset drive-low."""
    host = Profile2PinHost(dut)
    await host.reset()
    await host.info()
    st0 = await host.stats()
    assert not st0["busy"] and not st0["last_valid"] and st0["last_done_status"] == STATUS_DONE

    # Confirm V1/V2 headers are rejected cleanly with BAD_HEADER (recoverable)
    for old_ver in (1, 2):
        await host.send_words(request(0, version=old_ver))
        await host.status(expected=STATUS_BAD_HEADER)

    # Single 1 KiB burst (>256B!) WRITE & READ across bank boundary (0x0E00..0x11FF)
    payload = words_to_bytes([(0xA5000000 ^ (i * 0x0103070D)) & 0xFFFFFFFF for i in range(256)])
    await host.write_burst(0x0E00, payload, cadence=True)
    assert await host.read_burst(0x0E00, 1024, cadence=True) == payload

    # BAD_CRC lockout + async reset drive-low
    bad = proto_request(OP_INFO)
    bad[-1] ^= 1
    await host.send_words(bad)
    await host.status(expected=STATUS_BAD_CRC)
    await locked(host)
    await Timer(1, unit="ns")
    dut.rst_n.value = 0
    await Timer(10, unit="ns")
    assert not int(dut.h2c_ready.value) and not int(dut.c2h_valid.value) and not int(dut.irq.value)
    assert int(dut.c2h_data.value) == 0
    await host.reset()
    await host.info()


@cocotb.test()
async def powered_profile2_all_formats_and_accumulate(dut):
    """Run all 5 formats (Q1_0, Q2_0, SHERRY34, Q4_0, Q8_0) + concurrent ping-pong WRITE + STATS/WAIT."""
    host = Profile2PinHost(dut)
    await host.reset()
    await host.info()

    rng = random.Random(20261202)
    sram = bytearray(16384)

    async def write_sram(addr: int, data: bytes) -> None:
        sram[addr:addr + len(data)] = data
        await host.write_burst(addr, data)

    def rand_fp16() -> int:
        return f16_bits(rng.uniform(-1.5, 1.5))

    M, N, K = 2, 16, 64
    x_rows = [[rng.randint(-127, 127) for _ in range(K)] for _ in range(M)]
    sx = [[rand_fp16() for _ in range(K // 32)] for _ in range(M)]
    sw_k32 = [[rand_fp16() for _ in range(N)] for _ in range(K // 32)]

    w_q2 = [[rng.choice([-1, 0, 1]) for _ in range(N)] for _ in range(K)]
    w_q4 = [[rng.randint(-8, 7) for _ in range(N)] for _ in range(K)]
    w_q8 = [[rng.randint(-128, 127) for _ in range(N)] for _ in range(K)]
    w_q1 = [[rng.choice([-1, 1]) for _ in range(N)] for _ in range(K)]
    w_sh = [[0] * N for _ in range(K)]
    for c in range(N):
        for g in range(0, K, 4):
            z = rng.randrange(4)
            for j in range(4):
                w_sh[g + j][c] = 0 if j == z else rng.choice([-1, 1])

    # Load Bank 2 + Bank 0 (Q2_0)
    await write_sram(X_BASE, pack_i8_mat(x_rows))
    await write_sram(SX_BASE, pack_u16_mat(sx))
    await write_sram(SW_BASE, pack_u16_mat(sw_k32))
    await write_sram(BANK0_BASE, pack_weights(w_q2, WFORMAT_Q2_0))

    # 1) Launch Q2_0 on WBANK=0 (FIRST=1) -> OVERLAP Q4_0 WRITE into idle Bank 1 while running!
    desc1 = FP32Descriptor(m=M, n=N, k=K, first=True, wformat=WFORMAT_Q2_0, wscale_group=WSCALE_K32, wbank=0)
    execute_tile(sram, desc1)
    await host.launch_fp32(desc1)
    st_mid = await host.stats()
    assert st_mid["busy"] and st_mid["active_wbank"] == 0, f"Expected busy on bank 0, got {st_mid}"
    # Verify BUSY on Bank 0 while active
    await host.send_words(proto_request(OP_WRITE, BANK0_BASE, 16))
    await host.status(expected=STATUS_BUSY)
    # Concurrent ping-pong write of Q4_0 weights into Bank 1!
    await write_sram(BANK1_BASE, pack_weights(w_q4, WFORMAT_Q4_0))
    await host.wait_fp32()
    st_done = await host.stats()
    assert not st_done["busy"] and st_done["last_valid"] and st_done["cycles_total"] == st_done["cycles_compute"] + st_done["cycles_wait"]
    got1 = await host.read_burst(Y_BASE, M * N * 4)
    assert got1 == bytes(sram[Y_BASE:Y_BASE + M * N * 4]), "Q2_0 FIRST=1 mismatch on powered chip_top"

    # 2) Launch Q4_0 on WBANK=1 (FIRST=0) -> OVERLAP Q8_0 WRITE into idle Bank 0!
    desc2 = FP32Descriptor(m=M, n=N, k=K, first=False, wformat=WFORMAT_Q4_0, wscale_group=WSCALE_K32, wbank=1)
    execute_tile(sram, desc2)
    await host.launch_fp32(desc2)
    await write_sram(BANK0_BASE, pack_weights(w_q8, WFORMAT_Q8_0))
    await host.wait_fp32()
    assert await host.read_burst(Y_BASE, M * N * 4) == bytes(sram[Y_BASE:Y_BASE + M * N * 4]), "Q4_0 mismatch"

    # 3) Launch Q8_0 on WBANK=0 (FIRST=0) -> OVERLAP Q1_0 WRITE into idle Bank 1!
    desc3 = FP32Descriptor(m=M, n=N, k=K, first=False, wformat=WFORMAT_Q8_0, wscale_group=WSCALE_K32, wbank=0)
    execute_tile(sram, desc3)
    await host.launch_fp32(desc3)
    await write_sram(BANK1_BASE, pack_weights(w_q1, WFORMAT_Q1_0))
    await host.wait_fp32()
    assert await host.read_burst(Y_BASE, M * N * 4) == bytes(sram[Y_BASE:Y_BASE + M * N * 4]), "Q8_0 mismatch"

    # 4) Launch Q1_0 on WBANK=1 (FIRST=0) -> OVERLAP SHERRY34 WRITE into idle Bank 0!
    desc4 = FP32Descriptor(m=M, n=N, k=K, first=False, wformat=WFORMAT_Q1_0, wscale_group=WSCALE_K64, wbank=1)
    execute_tile(sram, desc4)
    await host.launch_fp32(desc4)
    await write_sram(BANK0_BASE, pack_weights(w_sh, WFORMAT_SHERRY34))
    await host.wait_fp32()

    # 5) Launch SHERRY34 on WBANK=0 (FIRST=0) -> WAIT -> verify final accumulated Bank 3!
    desc5 = FP32Descriptor(m=M, n=N, k=K, first=False, wformat=WFORMAT_SHERRY34, wscale_group=WSCALE_K128, wbank=0)
    execute_tile(sram, desc5)
    await host.launch_fp32(desc5)
    await host.wait_fp32()
    got5 = await host.read_burst(Y_BASE, M * N * 4)
    assert got5 == bytes(sram[Y_BASE:Y_BASE + M * N * 4]), "SHERRY34 final accumulate mismatch on powered chip_top"

    # Replay the bench's pair + tail after the accumulation chain. A first
    # job must ignore the old Y contents. Check both the math and weight reuse.
    await write_sram(X_BASE, pack_i8_mat(paired.X))
    await write_sram(SX_BASE, pack_u16_mat([[f16_bits(v) for v in row] for row in paired.SX]))
    await write_sram(BANK0_BASE, pack_weights(paired.W, WFORMAT_Q8_0))
    await write_sram(SW_BASE, pack_u16_mat([[f16_bits(v) for v in row] for row in paired.SW]))
    job = FP32Descriptor(3, 16, 64, wformat=WFORMAT_Q8_0, wscale_group=WSCALE_K32)
    execute_tile(sram, job)
    assert sram[Y_BASE:Y_BASE + len(paired.EXPECTED)] == paired.EXPECTED
    await host.launch_fp32(job)
    await host.wait_fp32()
    assert (await host.stats())["sram_ops"] == 643
    assert await host.read_burst(Y_BASE, len(paired.EXPECTED)) == paired.EXPECTED
