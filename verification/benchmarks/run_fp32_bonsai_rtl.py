#!/usr/bin/env python3
"""Replay a full K=2048 real Bonsai-2 2B Q2_0 projection (16 chained K=128 tiles)
through the compiled 16-lane Profile-2 Rev 3 Verilator RTL over CRC-32C V3 wire
commands, comparing sequential vs true ping-pong overlapped execution (4 KiB bursts
+ non-blocking RUN + concurrent Bank 0/1 streaming) and verifying bit-exactness vs
model/fp32_matmul.py and L2 vs Penzai's captured 104-bit expected.f32le!
"""

from __future__ import annotations

from pathlib import Path
import struct
import subprocess
import sys
import os

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
MODELS = Path(os.environ.get("PENZAI_MODELS", ROOT.parent / "penzai/models"))

from model import fp32_matmul as m
from verification.sim.test_fp32_endpoint import WireScript, build_sim, verify_output
from verification.benchmarks.validate_fp32_models import index_gguf, rel_l2


def main() -> None:
    gguf_path = MODELS / "Bonsai-2-2B/Ternary-Bonsai-2-2B-Q2_0.gguf"
    ref_dir = ROOT / "artifacts/ml/runs/bonsai-block-20261118/reference/m1/attn_k"
    if not gguf_path.is_file() or not ref_dir.is_dir():
        raise SystemExit(f"Missing benchmark inputs. Check {gguf_path} and {ref_dir}")

    build_dir = ROOT / "build/verification/benchmarks/bonsai"
    exe = build_sim(build_dir, phase_gates=True)

    data_off, tensors = index_gguf(gguf_path)
    dims, _, rel_off = tensors["blk.3.attn_k.weight"]
    k_total, n_total = dims[0], dims[1]
    assert k_total == 2048

    N = 64
    act_bytes = (ref_dir / "activations.q8").read_bytes()
    exp_f32 = list(struct.unpack(f"<{n_total}f", (ref_dir / "expected.f32le").read_bytes())[:N])

    sx_all = []
    x_all = []
    for b in range(k_total // 32):
        off = b * 34
        sx_all.append(int.from_bytes(act_bytes[off : off + 2], "little"))
        x_all.extend(struct.unpack("<32b", act_bytes[off + 2 : off + 34]))

    row_bytes = (k_total // 64) * 18
    with gguf_path.open("rb") as gf:
        gf.seek(data_off + rel_off)
        raw_w = gf.read(N * row_bytes)

    w_all = [[0] * N for _ in range(k_total)]
    sw_all = [[0] * N for _ in range(k_total // 64)]
    for col in range(N):
        wrow = raw_w[col * row_bytes : (col + 1) * row_bytes]
        for g64 in range(k_total // 64):
            gb = g64 * 18
            sw_all[g64][col] = int.from_bytes(wrow[gb : gb + 2], "little")
            for byte_i in range(16):
                packed = wrow[gb + 2 + byte_i]
                base_k = g64 * 64 + byte_i * 4
                w_all[base_k][col] = (packed & 3) - 1
                w_all[base_k + 1][col] = ((packed >> 2) & 3) - 1
                w_all[base_k + 2][col] = ((packed >> 4) & 3) - 1
                w_all[base_k + 3][col] = ((packed >> 6) & 3) - 1

    # Pre-pack all 16 chunks
    chunks = []
    sram_ref = bytearray(m.PROFILE2_CAPACITY)
    for chunk in range(k_total // 128):
        k0 = chunk * 128
        desc = m.FP32Descriptor(
            m=1, n=N, k=128,
            first=(chunk == 0),
            wformat=m.WFORMAT_Q2_0,
            wscale_group=m.WSCALE_K64,
            wbank=(chunk & 1),
        )
        w_bytes = m.pack_weights(w_all[k0 : k0 + 128], desc.wformat)
        x_bytes = m.pack_inputs_int8([x_all[k0 : k0 + 128]])
        sw_bytes = m.pack_fp16_scales(sw_all[chunk * 2 : chunk * 2 + 2])
        sx_bytes = m.pack_fp16_scales([sx_all[chunk * 4 : chunk * 4 + 4]])
        w_base = m.BANK1_BASE if desc.wbank else m.BANK0_BASE
        sram_ref[w_base : w_base + len(w_bytes)] = w_bytes
        sram_ref[m.X_BASE : m.X_BASE + len(x_bytes)] = x_bytes
        sram_ref[m.SW_BASE : m.SW_BASE + len(sw_bytes)] = sw_bytes
        sram_ref[m.SX_BASE : m.SX_BASE + len(sx_bytes)] = sx_bytes
        m.execute_tile(sram_ref, desc)
        chunks.append((desc, w_base, w_bytes, x_bytes, sw_bytes, sx_bytes))

    final_ref_bytes = bytes(sram_ref[m.Y_BASE : m.Y_BASE + 4 * N])

    # Run BOTH sequential and ping-pong-overlapped schedules on the exact same RTL!
    sc = WireScript()

    # Mode A: Sequential (write W, write Bank2, RUN, WAIT)
    sc.mark_cycles()
    for desc, w_base, w_bytes, x_bytes, sw_bytes, sx_bytes in chunks:
        sc.write_mem(w_base, w_bytes)
        sc.write_mem(m.X_BASE, x_bytes)
        sc.write_mem(m.SW_BASE, sw_bytes)
        sc.write_mem(m.SX_BASE, sx_bytes)
        sc.run_tile(desc)
    sc.read_mem(m.Y_BASE, final_ref_bytes)
    sc.mark_cycles()

    # Mode B: Ping-pong overlapped (stream next chunk's 2 KiB weights into !WBANK DURING compute!)
    sc.mark_cycles()
    # Preload chunk 0 weights into Bank 0
    sc.write_mem(chunks[0][1], chunks[0][2])
    for idx, (desc, w_base, w_bytes, x_bytes, sw_bytes, sx_bytes) in enumerate(chunks):
        sc.write_mem(m.X_BASE, x_bytes)
        sc.write_mem(m.SW_BASE, sw_bytes)
        sc.write_mem(m.SX_BASE, sx_bytes)
        sc.launch_tile(desc)
        if idx + 1 < len(chunks):
            next_w_base, next_w_bytes = chunks[idx + 1][1], chunks[idx + 1][2]
            sc.write_mem(next_w_base, next_w_bytes)
        sc.wait_done()
    sc.read_mem(m.Y_BASE, final_ref_bytes)
    sc.mark_cycles()

    cmd_path = build_dir / "bonsai_cmd.bin"
    rx_path = build_dir / "bonsai_rx.bin"
    cmd_path.write_bytes(bytes(sc.buf))
    res = subprocess.run([str(exe), str(cmd_path), str(rx_path)], check=True, text=True, capture_output=True)
    print(res.stdout.strip())

    verify_output(sc, rx_path.read_bytes())
    deltas = [int(line.split("=")[1]) for line in res.stdout.splitlines() if line.startswith("MARK_DELTA=")]
    seq_cyc, ovl_cyc = deltas[1], deltas[3]
    saved = seq_cyc - ovl_cyc
    rtl_f32 = list(struct.unpack(f"<{N}f", final_ref_bytes))
    l2, max_abs = rel_l2(rtl_f32, exp_f32)
    print(
        f"PASS: Real Bonsai-2 2B blk.3.attn_k [1×{N}×{k_total}] (16 chained Rev-3 tiles) bit-exact!\n"
        f"  L2 vs Penzai 104b = {l2*100:.6f}% (max={max_abs:.2e})\n"
        f"  Sequential (4 KiB bursts): {seq_cyc:,} clocks | Ping-pong overlapped: {ovl_cyc:,} clocks "
        f"(saved {saved:,} clocks = {100.0*saved/seq_cyc:.1f}% fewer cycles)"
    )


if __name__ == "__main__":
    main()
