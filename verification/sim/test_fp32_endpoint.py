#!/usr/bin/env python3
"""Bit-exact Shohin wire tests for all formats, bank handoffs, faults and resets."""

from __future__ import annotations

import argparse
from pathlib import Path
import random
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from verification.reference import fp32_matmul as m, memory_transfer as wire
from examples.matmul import example

RTL_SOURCES = [
    "hardware/ip/accelerator/core/fp32_weight_unpack.sv",
    "hardware/ip/accelerator/core/fp32_block_scaler.sv",
    "hardware/ip/accelerator/core/fp32_epilogue.sv",
    "hardware/ip/accelerator/core/fp32_matmul_engine.sv",
    "hardware/ip/accelerator/core/fp32_memory_controller.sv",
    "hardware/ip/accelerator/platform/link_frontend.sv",
    "hardware/ip/accelerator/platform/fp32_bank_arbiter.sv",
    "hardware/ip/accelerator/platform/matmul_scratchpad.sv",
    "hardware/ip/accelerator/platform/fp32_matmul_endpoint.sv",
]


def status_frame(code: int) -> bytes:
    b = bytes([code])
    return b + wire.crc32c(b).to_bytes(4, "little")


def body_frame(data: bytes) -> bytes:
    return data + wire.crc32c(data).to_bytes(4, "little")


class WireScript:
    def __init__(self) -> None:
        self.buf = bytearray()
        self.expected_rx = bytearray()
        self.captures: list[tuple[str, int, int]] = []  # (label, offset, length)

    def reset(self) -> None:
        self.buf.append(1)

    def set_stalls(self, enabled: bool) -> None:
        self.buf.append(2)
        self.buf.append(1 if enabled else 0)

    def send_words(self, words: list[int]) -> None:
        self.buf.append(3)
        self.buf.extend(struct.pack("<I", len(words)))
        for w in words:
            self.buf.extend(struct.pack("<I", w & 0xFFFFFFFF))

    def expect_rx(self, data: bytes) -> None:
        self.buf.append(4)
        self.buf.extend(struct.pack("<I", len(data)))
        self.expected_rx.extend(data)

    def capture_rx(self, label: str, length: int) -> None:
        """Receive `length` bytes whose contents are verified dynamically after simulation."""
        off = len(self.expected_rx)
        self.buf.append(4)
        self.buf.extend(struct.pack("<I", length))
        self.expected_rx.extend(bytes(length))  # placeholder masked out during exact compare
        self.captures.append((label, off, length))

    def mark_cycles(self) -> None:
        self.buf.append(5)

    def v3_info(self) -> None:
        self.send_words(m.proto_request(m.OP_INFO))
        self.expect_rx(status_frame(m.STATUS_ACCEPT) + body_frame(wire.words_to_bytes(m.v3_info_words())))

    def stats(self, label: str) -> None:
        self.send_words(m.proto_request(m.OP_STATS))
        self.expect_rx(status_frame(m.STATUS_ACCEPT))
        self.capture_rx(label, 24)  # 20B payload + 4B CRC

    def wait_done(self, expected_status: int = m.STATUS_DONE) -> None:
        self.send_words(m.proto_request(m.OP_WAIT))
        self.expect_rx(status_frame(m.STATUS_ACCEPT) + status_frame(expected_status))

    def write_mem(self, addr: int, data: bytes, chunk_size: int = m.PROFILE2_MAX_TRANSFER_BYTES) -> None:
        assert addr % 4 == 0
        padded = data + bytes((-len(data)) % 4)
        for off in range(0, len(padded), chunk_size):
            chunk = padded[off : off + chunk_size]
            self.send_words(m.proto_request(m.OP_WRITE, addr + off, len(chunk)))
            self.expect_rx(status_frame(m.STATUS_ACCEPT))
            self.send_words(wire.encode_write_data(chunk))
            self.expect_rx(status_frame(m.STATUS_DONE))

    def read_mem(self, addr: int, expected: bytes, chunk_size: int = m.PROFILE2_MAX_TRANSFER_BYTES) -> None:
        assert addr % 4 == 0 and len(expected) % 4 == 0
        for off in range(0, len(expected), chunk_size):
            chunk = expected[off : off + chunk_size]
            self.send_words(m.proto_request(m.OP_READ, addr + off, len(chunk)))
            self.expect_rx(status_frame(m.STATUS_ACCEPT) + body_frame(chunk))

    def launch_desc_words(self, words: list[int], expected_launch_status: int = m.STATUS_DONE) -> None:
        self.send_words(m.proto_request(m.OP_RUN, 0, 32))
        self.expect_rx(status_frame(m.STATUS_ACCEPT))
        self.send_words(words + [wire.crc32c(wire.words_to_bytes(words))])
        self.expect_rx(status_frame(expected_launch_status))

    def launch_tile(self, desc: m.FP32Descriptor) -> None:
        self.launch_desc_words(desc.encode_words(), expected_launch_status=m.STATUS_DONE)

    def run_tile(self, desc: m.FP32Descriptor, expected_wait_status: int = m.STATUS_DONE) -> None:
        self.launch_tile(desc)
        self.wait_done(expected_status=expected_wait_status)


def build_sim(build_dir: Path, *, phase_gates: bool = False) -> Path:
    build_dir.mkdir(parents=True, exist_ok=True)
    exe = build_dir / "Vfp32_matmul_endpoint"
    cmd = [
        "verilator", "--cc", "--exe", "--build", "-j", "0", "-O3",
        "-Wall", "-Wno-DECLFILENAME",
        "-DBEHAVIORAL_SRAM", "-DSYNCHRONOUS_STATE_RESET",
        *(["-DFP32_PHASE_GATES", "-DMATMUL_SINGLE_LOAD_INGRESS", "--assert", "-DCHECK_ACC_GATES"]
          if phase_gates else []),
        "--Mdir", str(build_dir),
        "--top-module", "fp32_matmul_endpoint",
        "-o", str(exe),
        *[str(ROOT / s) for s in RTL_SOURCES],
        str(ROOT / "verification/sim/endpoint_checks.sv"),
        str(ROOT / "verification/sim/fp32_endpoint_tb.cpp"),
    ]
    print("Building Verilator simulation...")
    subprocess.run(cmd, check=True)
    return exe


def make_sherry_weights(rng: random.Random, k: int, n: int) -> list[list[int]]:
    w = [[0] * n for _ in range(k)]
    for q in range(0, k, 4):
        for c in range(n):
            z = rng.randrange(4)
            for j in range(4):
                w[q + j][c] = 0 if j == z else rng.choice((-1, 1))
    return w


def make_weights(rng: random.Random, wfmt: int, k: int, n: int) -> list[list[int]]:
    if wfmt == m.WFORMAT_Q1_0:
        return [[rng.choice((-1, 1)) for _ in range(n)] for _ in range(k)]
    if wfmt == m.WFORMAT_Q2_0:
        return [[rng.choice((-1, 0, 1)) for _ in range(n)] for _ in range(k)]
    if wfmt == m.WFORMAT_SHERRY34:
        return make_sherry_weights(rng, k, n)
    if wfmt == m.WFORMAT_Q4_0:
        return [[rng.randint(-8, 7) for _ in range(n)] for _ in range(k)]
    if wfmt == m.WFORMAT_Q8_0:
        return [[rng.randint(-128, 127) for _ in range(n)] for _ in range(k)]
    raise ValueError(f"Unknown wfmt {wfmt}")


def queue_tile_check(
    sc: WireScript,
    sram_ref: bytearray,
    x_mat: list[list[int]],
    w_mat: list[list[int]],
    sx_mat: list[list[int]],
    sw_mat: list[list[int]],
    desc: m.FP32Descriptor,
    *,
    measure: bool = False,
    stats_label: str | None = None,
) -> None:
    w_bytes = m.pack_weights(w_mat, desc.wformat)
    w_base = m.BANK1_BASE if desc.wbank else m.BANK0_BASE
    x_bytes = m.pack_inputs_int8(x_mat)
    sw_bytes = m.pack_fp16_scales(sw_mat)
    sx_bytes = m.pack_fp16_scales(sx_mat)

    def _pad4(b: bytes) -> bytes:
        return b + bytes((-len(b)) % 4)

    w_p, x_p, sw_p, sx_p = _pad4(w_bytes), _pad4(x_bytes), _pad4(sw_bytes), _pad4(sx_bytes)
    sram_ref[w_base : w_base + len(w_p)] = w_p
    sram_ref[m.X_BASE : m.X_BASE + len(x_p)] = x_p
    sram_ref[m.SW_BASE : m.SW_BASE + len(sw_p)] = sw_p
    sram_ref[m.SX_BASE : m.SX_BASE + len(sx_p)] = sx_p
    m.execute_tile(sram_ref, desc)

    sc.write_mem(w_base, w_bytes)
    sc.write_mem(m.X_BASE, x_bytes)
    sc.write_mem(m.SW_BASE, sw_bytes)
    sc.write_mem(m.SX_BASE, sx_bytes)
    if measure:
        sc.mark_cycles()
    sc.run_tile(desc)
    if measure:
        sc.mark_cycles()
    if stats_label:
        sc.stats(stats_label)
    out_bytes = bytes(sram_ref[m.Y_BASE : m.Y_BASE + 4 * desc.m * desc.n])
    sc.read_mem(m.Y_BASE, out_bytes)


def verify_output(sc: WireScript, observed: bytes) -> dict[str, bytes]:
    expected = bytes(sc.expected_rx)
    assert len(observed) == len(expected), f"RX length mismatch: got {len(observed)}, expected {len(expected)}"
    # Build mask of captured dynamic spans
    skip = bytearray(len(expected))
    captured: dict[str, bytes] = {}
    for label, off, length in sc.captures:
        captured[label] = observed[off : off + length]
        for i in range(off, off + length):
            skip[i] = 1
    for idx in range(len(expected)):
        if not skip[idx] and observed[idx] != expected[idx]:
            raise AssertionError(
                f"RX mismatch at byte {idx}/{len(expected)}: got 0x{observed[idx]:02x}, expected 0x{expected[idx]:02x}"
            )
    return captured


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase-gates", action="store_true", help="Exercise phase-gated ASIC RTL")
    args = parser.parse_args()
    build_dir = ROOT / "build/tests" / ("fp32-profile2-gated" if args.phase_gates else "fp32-profile2")
    exe = build_sim(build_dir, phase_gates=args.phase_gates)

    rng = random.Random(20261202)
    sc = WireScript()
    sram_ref = bytearray(m.PROFILE2_CAPACITY)

    # 1. V3 INFO discovery + initial STATS check
    sc.v3_info()
    sc.stats("init")

    # Replay the public example over the actual command interface before the sweep.
    job, writes, y = example()
    for address, data in writes.items():
        sc.write_mem(address, data)
    sc.run_tile(job)
    sc.read_mem(m.Y_BASE, struct.pack("<16f", *y))

    # 2. Full-bank 4 KiB single-burst WRITE & READ across all 4 banks
    for bank in range(4):
        burst = bytes((rng.randrange(256) for _ in range(4096)))
        sc.write_mem(bank * 4096, burst)
        sc.read_mem(bank * 4096, burst)

    # 3. Comprehensive 5-format / shape / scale-group / odd-N / stall sweep
    cases = [
        # (M, N, K, wformat, wscale, first, wbank, stalls)
        (1, 1, 32, m.WFORMAT_Q1_0, m.WSCALE_K128, True, 0, False),
        (5, 15, 96, m.WFORMAT_Q1_0, m.WSCALE_K128, True, 1, True),
        (2, 3, 64, m.WFORMAT_Q2_0, m.WSCALE_K64, True, 1, True),
        (3, 17, 96, m.WFORMAT_Q2_0, m.WSCALE_K64, True, 0, True),
        (4, 19, 64, m.WFORMAT_SHERRY34, m.WSCALE_K32, True, 1, True),
        (2, 33, 128, m.WFORMAT_SHERRY34, m.WSCALE_K128, True, 0, False),
        # Q4_0: odd N, stalls, and full 16x64x128 max tile (4 KiB W + 4 KiB Y!)
        (2, 17, 64, m.WFORMAT_Q4_0, m.WSCALE_K32, True, 0, True),
        (16, 64, 128, m.WFORMAT_Q4_0, m.WSCALE_K32, True, 1, False),
        # Q8_0: odd N, max K=128 (N=32 -> 4 KiB W), max N=64 (K=64 -> 4 KiB W)
        (3, 19, 96, m.WFORMAT_Q8_0, m.WSCALE_K32, True, 0, True),
        (16, 32, 128, m.WFORMAT_Q8_0, m.WSCALE_K32, True, 1, False),
        (4, 64, 64, m.WFORMAT_Q8_0, m.WSCALE_K64, True, 0, False),
    ]
    for M, N, K, wfmt, wsc, first, wb, stalls in cases:
        sc.set_stalls(stalls)
        w = make_weights(rng, wfmt, K, N)
        x = [[rng.randint(-128, 127) for _ in range(K)] for _ in range(M)]
        sx = [[m.f16_to_bits(rng.uniform(-1.5, 1.5)) for _ in range(K // 32)] for _ in range(M)]
        gw = m.wscale_rows(K, wsc)
        sw = [[m.f16_to_bits(rng.uniform(-0.5, 0.5)) for _ in range(N)] for _ in range(gw)]
        desc = m.FP32Descriptor(M, N, K, first=first, wformat=wfmt, wscale_group=wsc, wbank=wb)
        queue_tile_check(sc, sram_ref, x, w, sx, sw, desc)

    # 3b. Worst-case Q8_0 corner: every x = -128, every w = -128 (dot = +524,288) and w = +127
    sc.set_stalls(False)
    x_ext = [[-128] * 32]
    w_ext = [[-128, 127, -128, 127, -1, 1, 0, -64, 64, -32, 32, -8, 7, -128, 127, 0] for _ in range(32)]
    sx_ext = [[m.f16_to_bits(1.0)]]
    sw_ext = [[m.f16_to_bits(1.0)] * 16]
    queue_tile_check(
        sc, sram_ref, x_ext, w_ext, sx_ext, sw_ext,
        m.FP32Descriptor(1, 16, 32, first=True, wformat=m.WFORMAT_Q8_0, wscale_group=m.WSCALE_K32, wbank=0),
    )

    # 4. True concurrent ping-pong overlap test (non-blocking RUN + live STATS + BUSY guards + concurrent 4 KiB Bank-1 WRITE/READ)
    sc.set_stalls(False)
    M, N, K = 8, 64, 128
    w0 = make_weights(rng, m.WFORMAT_Q4_0, K, N)  # 4,096 B in Bank 0
    w1 = make_weights(rng, m.WFORMAT_Q4_0, K, N)  # 4,096 B in Bank 1 (loaded DURING Tile 0 compute!)
    x0 = [[rng.randint(-128, 127) for _ in range(K)] for _ in range(M)]
    sx0 = [[m.f16_to_bits(rng.uniform(0.02, 0.5)) for _ in range(4)] for _ in range(M)]
    sw0 = [[m.f16_to_bits(rng.uniform(-0.2, 0.2)) for _ in range(N)] for _ in range(4)]

    w0_bytes = m.pack_weights(w0, m.WFORMAT_Q4_0)
    w1_bytes = m.pack_weights(w1, m.WFORMAT_Q4_0)
    assert len(w0_bytes) == 4096 and len(w1_bytes) == 4096
    x0_bytes = m.pack_inputs_int8(x0)
    sw0_bytes = m.pack_fp16_scales(sw0)
    sx0_bytes = m.pack_fp16_scales(sx0)

    # Load Tile 0 into Bank 0 + Bank 2
    sc.write_mem(m.BANK0_BASE, w0_bytes)
    sc.write_mem(m.X_BASE, x0_bytes)
    sc.write_mem(m.SW_BASE, sw0_bytes)
    sc.write_mem(m.SX_BASE, sx0_bytes)

    d0 = m.FP32Descriptor(M, N, K, first=True, wformat=m.WFORMAT_Q4_0, wscale_group=m.WSCALE_K32, wbank=0)
    d1 = m.FP32Descriptor(M, N, K, first=False, wformat=m.WFORMAT_Q4_0, wscale_group=m.WSCALE_K32, wbank=1)

    # Mirror Tile 0 in reference SRAM
    sram_ref[m.BANK0_BASE : m.BANK0_BASE + 4096] = w0_bytes
    sram_ref[m.X_BASE : m.X_BASE + len(x0_bytes)] = x0_bytes
    sram_ref[m.SW_BASE : m.SW_BASE + len(sw0_bytes)] = sw0_bytes
    sram_ref[m.SX_BASE : m.SX_BASE + len(sx0_bytes)] = sx0_bytes
    m.execute_tile(sram_ref, d0)

    # Launch Tile 0 (non-blocking! returns DONE immediately while compute runs on Banks 0, 2, 3)
    sc.launch_tile(d0)
    # Query STATS while Tile 0 is mid-flight -> must report busy=1, active_wbank=0!
    sc.stats("mid_pingpong")
    # Confirm BUSY (0x85) rejection on Bank 0 (active), Bank 2 (active), Bank 3 (active), cross-bank 0x0FFC..0x1004, and double-RUN!
    for busy_cmd in (
        m.proto_request(m.OP_WRITE, m.BANK0_BASE, 64),
        m.proto_request(m.OP_READ, m.BANK0_BASE, 64),
        m.proto_request(m.OP_WRITE, m.X_BASE, 64),
        m.proto_request(m.OP_READ, m.Y_BASE, 64),
        m.proto_request(m.OP_WRITE, 0x0FFC, 8),  # straddles Bank 0 -> Bank 1
        m.proto_request(m.OP_RUN, 0, 32),
    ):
        sc.send_words(busy_cmd)
        sc.expect_rx(status_frame(m.STATUS_BUSY))
    # Now stream ALL 4,096 B of Tile 1 weights into idle Bank 1 CONCURRENTLY while Tile 0 runs!
    sc.write_mem(m.BANK1_BASE, w1_bytes)
    # Even verify a concurrent READ of Bank 1 while Tile 0 runs!
    sc.read_mem(m.BANK1_BASE, w1_bytes[:256])
    # Wait for Tile 0 to commit to Bank 3
    sc.wait_done()
    sc.stats("after_tile0")

    # Immediately launch Tile 1 on WBANK=1 (accumulating FIRST=0 onto Tile 0's Bank 3!)
    sram_ref[m.BANK1_BASE : m.BANK1_BASE + 4096] = w1_bytes
    m.execute_tile(sram_ref, d1)
    sc.launch_tile(d1)
    # Overlap a Bank 0 write while Tile 1 runs on Bank 1!
    sc.write_mem(m.BANK0_BASE, w0_bytes[:512])
    sc.wait_done()
    # Read back final accumulated FP32 outputs from Bank 3 (single 2 KiB burst!)
    sc.read_mem(m.Y_BASE, bytes(sram_ref[m.Y_BASE : m.Y_BASE + 4 * M * N]))

    # 5. BAD_HEADER & BAD_ARGUMENT checks (all recoverable without reset)
    for bad_hdr in (
        wire.request(wire.INFO, 0, 0, version=1),   # V1 dropped -> BAD_HEADER
        wire.request(wire.INFO, 0, 0, version=2),   # V2 dropped -> BAD_HEADER
        [0x4D030600, 0, 0, wire.crc32c(wire.words_to_bytes([0x4D030600, 0, 0]))],  # opcode 6 -> BAD_HEADER
    ):
        sc.send_words(bad_hdr)
        sc.expect_rx(status_frame(m.STATUS_BAD_HEADER))

    bad_descs = [
        [0x00000104, 0x00201001, 1, 1, 0, 0, 0, 0],  # two reserved words must not cancel
        [0x00000102, 0x00201001, 0, 0, 0, 0, 0, 0],  # legacy Op 2 rejected
        [0x00000103, 0x00201001, 0, 0, 0, 0, 0, 0],  # legacy Op 3 rejected
        [0x00000B04, 0x00201001, 0, 0, 0, 0, 0, 0],  # WFORMAT=5 invalid
        [0x00003104, 0x00201001, 0, 0, 0, 0, 0, 0],  # WSCALE=3 invalid
        [0x00018104, 0x00202001, 0, 0, 0, 0, 0, 0],  # ACT_MODE=3 invalid
        [0x00020104, 0x00203001, 0, 0, 0, 0, 0, 0],  # REQUANT with N=48 invalid
        [0x00000104, 0x00301001, 0, 0, 0, 0, 0, 0],  # K=48 invalid
        [0x00000104, 0x01201001, 0, 0, 0, 0, 0, 0],  # K=288 > 256 invalid
        [0x00000104, 0x00204101, 0, 0, 0, 0, 0, 0],  # N=65 > 64
        # Q4_0 exceeding 4 KiB bank: N=64, K=160 (4*5=20 > 16)
        [0x00000704, 0x00A04001, 0, 0, 0, 0, 0, 0],
        # Q8_0 exceeding 4 KiB bank: N=48, K=128 (3*4=12 > 8) and N=64, K=96 (4*3=12 > 8)
        [0x00000904, 0x00803001, 0, 0, 0, 0, 0, 0],
        [0x00000904, 0x00604001, 0, 0, 0, 0, 0, 0],
        # Bank-2 X exceeding 2 KiB: M=11, K=192 (11*6=66 > 64)
        [0x00000104, 0x00C0200B, 0, 0, 0, 0, 0, 0],
        # Bank-2 Sw K32 exceeding 256 FP16s: N=64, K=160 (5*64=320 > 256)
        [0x00002104, 0x00A04001, 0, 0, 0, 0, 0, 0],
    ]
    # Every unused bit must still reject the command after compacting the
    # descriptor. Each test has a valid CRC. A valid tile follows this batch.
    for bit in (*range(18, 32), *range(64, 256)):
        desc = [0x00000104, 0x00201001, 0, 0, 0, 0, 0, 0]
        desc[bit // 32] |= 1 << (bit % 32)
        bad_descs.append(desc)
    for bd in bad_descs:
        sc.launch_desc_words(bd, expected_launch_status=m.STATUS_BAD_ARGUMENT)
    sc.v3_info()

    # 5b. Profile-2 Rev 3 Extended K (192 / 256) + On-Chip Streaming Epilogue (ReLU / SiLU + Bank-2 Requant)
    rev3_k_cases = [
        # Audio d_model=192 SHERRY34 single-K-tile (WSCALE_K64 and WSCALE_K128)
        (10, 64, 192, m.WFORMAT_SHERRY34, m.WSCALE_K64, m.ACT_NONE, False, 0, False),
        (4, 37, 192, m.WFORMAT_SHERRY34, m.WSCALE_K128, m.ACT_SILU, False, 1, True),
        # Max K=256 across Q1_0, Q2_0 (4 KiB W + 2 KiB X + 512 B Sw), Q4_0 (4 KiB W), Q8_0 (4 KiB W)
        (8, 64, 256, m.WFORMAT_Q1_0, m.WSCALE_K128, m.ACT_RELU, False, 0, False),
        (8, 64, 256, m.WFORMAT_Q2_0, m.WSCALE_K64, m.ACT_SILU, False, 1, False),
        (8, 32, 256, m.WFORMAT_Q4_0, m.WSCALE_K32, m.ACT_NONE, False, 0, True),
        (8, 16, 256, m.WFORMAT_Q8_0, m.WSCALE_K32, m.ACT_RELU, False, 1, False),
    ]
    for M, N, K, wfmt, wsc, act, rq, wb, stalls in rev3_k_cases:
        sc.set_stalls(stalls)
        w = make_weights(rng, wfmt, K, N)
        x = [[rng.randint(-128, 127) for _ in range(K)] for _ in range(M)]
        sx = [[m.f16_to_bits(rng.uniform(-1.5, 1.5)) for _ in range(K // 32)] for _ in range(M)]
        gw = m.wscale_rows(K, wsc)
        sw = [[m.f16_to_bits(rng.uniform(-0.5, 0.5)) for _ in range(N)] for _ in range(gw)]
        desc = m.FP32Descriptor(
            M, N, K, first=True, wformat=wfmt, wscale_group=wsc, wbank=wb,
            act_mode=act, requant_to_bank2=rq,
        )
        queue_tile_check(sc, sram_ref, x, w, sx, sw, desc)

    # 5c. Chained 2-layer FFN on-chip (Layer 1: 6x64x192 SHERRY34 + SiLU + Requant -> Bank 2;
    #     Layer 2: 6x32x64 Q4_0 + ReLU + Requant using Bank 2 X/Sx directly with ZERO host activation upload!)
    sc.set_stalls(True)
    M_f, K1_f, N1_f, N2_f = 6, 192, 64, 32
    w_l1 = make_weights(rng, m.WFORMAT_SHERRY34, K1_f, N1_f)
    x_l1 = [[rng.randint(-128, 127) for _ in range(K1_f)] for _ in range(M_f)]
    sx_l1 = [[m.f16_to_bits(rng.uniform(0.05, 0.4)) for _ in range(K1_f // 32)] for _ in range(M_f)]
    sw_l1 = [[m.f16_to_bits(rng.uniform(-0.3, 0.3)) for _ in range(N1_f)] for _ in range(m.wscale_rows(K1_f, m.WSCALE_K64))]
    d_l1 = m.FP32Descriptor(
        M_f, N1_f, K1_f, first=True, wformat=m.WFORMAT_SHERRY34, wscale_group=m.WSCALE_K64,
        wbank=0, act_mode=m.ACT_SILU, requant_to_bank2=True,
    )
    queue_tile_check(sc, sram_ref, x_l1, w_l1, sx_l1, sw_l1, d_l1)
    # Verify on-chip Bank-2 X and Sx written by Layer 1 requant!
    sc.read_mem(m.X_BASE, bytes(sram_ref[m.X_BASE : m.X_BASE + M_f * N1_f]))
    sc.read_mem(m.SX_BASE, bytes(sram_ref[m.SX_BASE : m.SX_BASE + ((2 * M_f * (N1_f // 32) + 3) & ~3)]))

    # Layer 2 runs directly off Bank-2 X and Sx produced by Layer 1 (upload ONLY W_l2 and Sw_l2!)
    w_l2 = make_weights(rng, m.WFORMAT_Q4_0, N1_f, N2_f)
    sw_l2 = [[m.f16_to_bits(rng.uniform(-0.3, 0.3)) for _ in range(N2_f)] for _ in range(m.wscale_rows(N1_f, m.WSCALE_K32))]
    w_l2_b = m.pack_weights(w_l2, m.WFORMAT_Q4_0)
    sw_l2_b = m.pack_fp16_scales(sw_l2)
    sram_ref[m.BANK1_BASE : m.BANK1_BASE + len(w_l2_b)] = w_l2_b
    sram_ref[m.SW_BASE : m.SW_BASE + len(sw_l2_b)] = sw_l2_b
    d_l2 = m.FP32Descriptor(
        M_f, N2_f, N1_f, first=True, wformat=m.WFORMAT_Q4_0, wscale_group=m.WSCALE_K32,
        wbank=1, act_mode=m.ACT_RELU, requant_to_bank2=True,
    )
    m.execute_tile(sram_ref, d_l2)
    sc.write_mem(m.BANK1_BASE, w_l2_b)
    sc.write_mem(m.SW_BASE, sw_l2_b)
    sc.run_tile(d_l2)
    sc.read_mem(m.Y_BASE, bytes(sram_ref[m.Y_BASE : m.Y_BASE + 4 * M_f * N2_f]))
    sc.read_mem(m.X_BASE, bytes(sram_ref[m.X_BASE : m.X_BASE + M_f * N2_f]))
    sc.read_mem(m.SX_BASE, bytes(sram_ref[m.SX_BASE : m.SX_BASE + ((2 * M_f * (N2_f // 32) + 3) & ~3)]))

    # 5d. Requant edge cases: M=1, N=32 (odd 2-byte Sx halfword strobe) + all-zero output (ReLU of negatives)
    sc.set_stalls(False)
    x_zero_out = [[10] * 32]
    w_neg_out = [[-1] * 32 for _ in range(32)]
    sx_one = [[m.f16_to_bits(1.0)]]
    sw_one = [[m.f16_to_bits(1.0)] * 32]
    d_zrq = m.FP32Descriptor(
        1, 32, 32, first=True, wformat=m.WFORMAT_Q1_0, wscale_group=m.WSCALE_K32,
        wbank=0, act_mode=m.ACT_RELU, requant_to_bank2=True,
    )
    queue_tile_check(sc, sram_ref, x_zero_out, w_neg_out, sx_one, sw_one, d_zrq)
    sc.read_mem(m.X_BASE, bytes(sram_ref[m.X_BASE : m.X_BASE + 32]))
    sc.read_mem(m.SX_BASE, bytes(sram_ref[m.SX_BASE : m.SX_BASE + 4]))

    # 5e. Zero-activation Booth skip test: Q8_0 8x32x128 dense vs 50%-zero post-ReLU activations
    w_q8_sp = make_weights(rng, m.WFORMAT_Q8_0, 128, 32)
    x_q8_dense = [[rng.choice((-50, 50)) for _ in range(128)] for _ in range(8)]
    x_q8_sparse = [[0 if (j & 1) else rng.choice((-50, 50)) for j in range(128)] for _ in range(8)]
    sx_q8 = [[m.f16_to_bits(0.1)] * 4 for _ in range(8)]
    sw_q8 = [[m.f16_to_bits(0.2)] * 32 for _ in range(4)]
    d_q8_sp = m.FP32Descriptor(8, 32, 128, first=True, wformat=m.WFORMAT_Q8_0, wscale_group=m.WSCALE_K32, wbank=0)
    queue_tile_check(sc, sram_ref, x_q8_dense, w_q8_sp, sx_q8, sw_q8, d_q8_sp, stats_label="q8_dense")
    queue_tile_check(sc, sram_ref, x_q8_sparse, w_q8_sp, sx_q8, sw_q8, d_q8_sp, stats_label="q8_sparse50")

    # 6. COMPUTE_FAULT on Inf FP16 scale -> delivered on WAIT -> lockout -> reset recovery
    sc.write_mem(m.SX_BASE, (0x7C00).to_bytes(2, "little") + b"\x00\x00")
    sc.run_tile(m.FP32Descriptor(1, 1, 32, first=True), expected_wait_status=m.STATUS_COMPUTE_FAULT)
    sc.reset()
    sc.v3_info()

    # 7. Exact cycle benchmarks on 8x32x128 tiles across ALL 5 formats!
    sc.set_stalls(False)
    bench_fmts = [
        ("Q1_0", m.WFORMAT_Q1_0),
        ("SHERRY34", m.WFORMAT_SHERRY34),
        ("Q2_0", m.WFORMAT_Q2_0),
        ("Q4_0", m.WFORMAT_Q4_0),
        ("Q8_0", m.WFORMAT_Q8_0),
    ]
    for label, wfmt in bench_fmts:
        M, N, K = 8, 32, 128
        w = make_weights(rng, wfmt, K, N)
        x = [[rng.randint(-128, 127) for _ in range(K)] for _ in range(M)]
        sx = [[m.f16_to_bits(0.1) for _ in range(4)] for _ in range(M)]
        sw = [[m.f16_to_bits(0.2) for _ in range(N)] for _ in range(4)]
        desc = m.FP32Descriptor(M, N, K, first=True, wformat=wfmt, wscale_group=m.WSCALE_K32, wbank=0)
        queue_tile_check(sc, sram_ref, x, w, sx, sw, desc, measure=True, stats_label=f"bench_{label}")

    # Interrupt live reads and writes, then verify recovery with an exact result.
    job = m.FP32Descriptor(8, 32, 128, True, m.WFORMAT_Q8_0)
    # Both compute and an unrelated host transfer are in flight across reset.
    sc.write_mem(m.BANK0_BASE, b"\x01" * 4096)
    sc.write_mem(m.X_BASE, b"\x01" * 1024)
    sc.write_mem(m.SX_BASE, b"\x00\x3c" * 32)
    sc.write_mem(m.SW_BASE, b"\x00\x3c" * 64)
    stops = (1, 13, 29, 51, 85, 145, 173, 255, 343, 511, 827)
    for stop in stops:
        sc.launch_tile(job)
        sc.stats(f"busy{stop}")
        sc.send_words(m.proto_request(m.OP_WRITE, m.BANK1_BASE, 4096))
        sc.expect_rx(status_frame(m.STATUS_ACCEPT))
        sc.send_words([0x55AA1234] * stop)
        sc.reset()
        sc.v3_info()
        sc.stats(f"reset{stop}")
    sc.run_tile(job)
    sc.read_mem(m.Y_BASE, struct.pack("<f", 128.0) * 256)
    # A small operation retires while the host is still writing the inactive bank.
    sc.launch_tile(m.FP32Descriptor(2, 16, 32, True, m.WFORMAT_Q8_0))
    sc.write_mem(m.BANK1_BASE, bytes(4096))
    sc.wait_done()

    cmd_path = build_dir / "cmd.bin"
    rx_path = build_dir / "rx.bin"
    cmd_path.write_bytes(bytes(sc.buf))
    res = subprocess.run([exe, cmd_path, rx_path], text=True, stdout=subprocess.PIPE)
    print(res.stdout.strip())
    res.check_returncode()

    captured = verify_output(sc, rx_path.read_bytes())

    for stop in stops:
        assert m.decode_stats(captured[f"busy{stop}"])["busy"]
        stats = m.decode_stats(captured[f"reset{stop}"])
        assert not stats["busy"] and not stats["last_valid"] and stats["sram_ops"] == 0
    assert "SIMULTANEOUS_RESET=1" in res.stdout, "No reset with pending host and compute requests"

    st_init = m.decode_stats(captured["init"])
    assert not st_init["busy"] and not st_init["last_valid"] and st_init["last_done_status"] == m.STATUS_DONE
    st_mid = m.decode_stats(captured["mid_pingpong"])
    assert st_mid["busy"] and st_mid["active_wbank"] == 0, f"Expected busy=1 wbank=0 mid-pingpong, got {st_mid}"
    assert st_mid["cycles_total"] == st_mid["cycles_compute"] + st_mid["cycles_wait"]
    st_t0 = m.decode_stats(captured["after_tile0"])
    assert not st_t0["busy"] and st_t0["last_valid"] and st_t0["last_done_status"] == m.STATUS_DONE
    assert st_t0["cycles_total"] == st_t0["cycles_compute"] + st_t0["cycles_wait"]
    assert st_t0["sram_ops"] > 1024, f"Expected overlapped SRAM ops > 1024, got {st_t0}"
    print(
        f"  Ping-pong live STATS verified: mid=(busy={st_mid['busy']}, wbank={st_mid['active_wbank']}, "
        f"cyc={st_mid['cycles_total']}), done=(cyc={st_t0['cycles_total']}, "
        f"cmp={st_t0['cycles_compute']}, wait={st_t0['cycles_wait']}, sram_ops={st_t0['sram_ops']})"
    )

    st_q8_d = m.decode_stats(captured["q8_dense"])
    st_q8_s = m.decode_stats(captured["q8_sparse50"])
    assert st_q8_s["cycles_total"] < st_q8_d["cycles_total"], (
        f"Expected 50%-zero Q8_0 skip speedup, got sparse={st_q8_s['cycles_total']} vs dense={st_q8_d['cycles_total']}"
    )
    print(
        f"  Zero-activation Booth skip verified (Q8_0 8x32x128): "
        f"dense={st_q8_d['cycles_total']} clk -> 50%-zero={st_q8_s['cycles_total']} clk "
        f"({st_q8_d['cycles_total'] / st_q8_s['cycles_total']:.2f}x faster)"
    )

    # Print exact 8x32x128 tile cycle counts & STATS across all 5 formats
    deltas = [int(line.split("=")[1]) for line in res.stdout.splitlines() if line.startswith("MARK_DELTA=")]
    print("  8x32x128 tile benchmarks (compute engine STATS + wire wall clocks):")
    for idx, (label, _) in enumerate(bench_fmts):
        st = m.decode_stats(captured[f"bench_{label}"])
        assert st["cycles_total"] == st["cycles_compute"] + st["cycles_wait"]
        wall_cyc = deltas[idx * 2 + 1]
        util = 100.0 * st["cycles_compute"] / max(1, st["cycles_total"])
        print(
            f"    {label:8s}: engine={st['cycles_total']:5d} clk "
            f"(cmp={st['cycles_compute']:5d}, wait={st['cycles_wait']:4d}, util={util:5.1f}%, "
            f"sram_ops={st['sram_ops']:5d}) | wire_wall={wall_cyc:5d} clk"
        )
    print(f"PASS: Verified {len(sc.expected_rx):,} wire response bytes + live STATS bit-exact against verification/reference/fp32_matmul.py!")


if __name__ == "__main__":
    main()
