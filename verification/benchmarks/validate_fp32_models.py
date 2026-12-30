#!/usr/bin/env python3
"""Compare the FP32 accumulator reference with selected Bonsai or FastConformer exports."""

from __future__ import annotations

import argparse
import ast
import math
from pathlib import Path
import random
import struct
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from verification.benchmarks.bonsai import PROJECTIONS
from verification.reference import bonsai_scale, fp32_matmul as m


_GGUF_SCALARS = {
    0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i",
    6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d",
}


def _read_str(f) -> str:
    n = struct.unpack("<Q", f.read(8))[0]
    return f.read(n).decode("utf-8")


def _skip_val(f, vtype: int) -> None:
    if vtype in _GGUF_SCALARS:
        f.seek(struct.calcsize(_GGUF_SCALARS[vtype]), 1)
    elif vtype == 8:
        n = struct.unpack("<Q", f.read(8))[0]
        f.seek(n, 1)
    elif vtype == 9:
        et, count = struct.unpack("<IQ", f.read(12))
        if et in _GGUF_SCALARS:
            f.seek(struct.calcsize(_GGUF_SCALARS[et]) * count, 1)
        else:
            for _ in range(count):
                _skip_val(f, et)
    else:
        raise ValueError(f"Unsupported GGUF metadata type {vtype}")


def index_gguf(path: Path) -> tuple[int, dict[str, tuple[tuple[int, ...], int, int]]]:
    """Return (data_offset, {name: (dims, ggml_type, rel_offset)})."""
    with path.open("rb") as f:
        magic = f.read(4)
        if magic != b"GGUF":
            raise ValueError(f"Not a GGUF file: {path}")
        version, n_tensors, n_kv = struct.unpack("<IQQ", f.read(20))
        alignment = 32
        for _ in range(n_kv):
            key = _read_str(f)
            vtype = struct.unpack("<I", f.read(4))[0]
            if key == "general.alignment" and vtype in _GGUF_SCALARS:
                alignment = struct.unpack(_GGUF_SCALARS[vtype], f.read(struct.calcsize(_GGUF_SCALARS[vtype])))[0]
            else:
                _skip_val(f, vtype)
        tensors = {}
        for _ in range(n_tensors):
            name = _read_str(f)
            ndims = struct.unpack("<I", f.read(4))[0]
            dims = struct.unpack(f"<{ndims}Q", f.read(8 * ndims))
            gtype, offset = struct.unpack("<IQ", f.read(12))
            tensors[name] = (dims, gtype, offset)
        pos = f.tell()
        data_offset = (pos + alignment - 1) // alignment * alignment
        return data_offset, tensors


def read_npy_bytes(z: zipfile.ZipFile, name: str) -> tuple[tuple[int, ...], str, bytes]:
    raw = z.read(name)
    if raw[:6] != b"\x93NUMPY":
        raise ValueError(f"Expected a NumPy array in {name}")
    major = raw[6]
    if major == 1:
        hlen = struct.unpack("<H", raw[8:10])[0]
        hdr = ast.literal_eval(raw[10 : 10 + hlen].decode("latin1"))
        body = raw[10 + hlen :]
    else:
        hlen = struct.unpack("<I", raw[8:12])[0]
        hdr = ast.literal_eval(raw[12 : 12 + hlen].decode("latin1"))
        body = raw[12 + hlen :]
    return hdr["shape"], hdr["descr"], body


def rel_l2(a: list[float], b: list[float]) -> tuple[float, float]:
    num = sum((x - y) ** 2 for x, y in zip(a, b))
    den = sum(y ** 2 for y in b)
    max_abs = max((abs(x - y) for x, y in zip(a, b)), default=0.0)
    return (math.sqrt(num / den) if den > 0 else 0.0), max_abs


def validate_bonsai2_q2(gguf_path: Path, ref_dir: Path, sample_rows: int = 256) -> None:
    print(f"\nBonsai-2 2B Q2_0 (block 3 · up to {sample_rows} rows/projection)")
    data_off, tensors = index_gguf(gguf_path)
    with gguf_path.open("rb") as gf:
        for local_name in PROJECTIONS:
            (k, n_rows), gtype, rel_off = tensors[f"blk.3.{local_name}.weight"]
            if gtype != 42 or not k or k % 64 or not n_rows:
                raise ValueError(f"Expected Q2_0 weights for {local_name}")
            pdir = ref_dir / local_name
            act_bytes = (pdir / "activations.q8").read_bytes()
            exp_bytes = (pdir / "expected.f32le").read_bytes()
            nat_bytes = (pdir / "native.f32le").read_bytes()
            exp_u32 = struct.unpack(f"<{n_rows}I", exp_bytes)
            exp_f32 = struct.unpack(f"<{n_rows}f", exp_bytes)
            nat_f32 = struct.unpack(f"<{n_rows}f", nat_bytes)

            # Decode Q8 activation row once: k//32 blocks of (2B fp16 scale + 32B int8)
            n_blocks = k // 32
            sx_list = []
            x_blocks = []
            for b in range(n_blocks):
                off = b * 34
                sx_list.append(int.from_bytes(act_bytes[off : off + 2], "little"))
                x_blocks.append(struct.unpack("<32b", act_bytes[off + 2 : off + 34]))

            row_bytes = (k // 64) * 18
            gf.seek(data_off + rel_off)
            check_rows = min(n_rows, sample_rows)
            raw_w = gf.read(check_rows * row_bytes)

            exact_mismatches = 0
            fp32_vals = []
            exp_sub = list(exp_f32[:check_rows])
            nat_sub = list(nat_f32[:check_rows])

            for r in range(check_rows):
                wrow = raw_w[r * row_bytes : (r + 1) * row_bytes]
                acc104 = 0
                acc32 = 0
                out104 = 0
                for b in range(n_blocks):
                    wb = (b // 2) * 18
                    sw = int.from_bytes(wrow[wb : wb + 2], "little")
                    # Extract 32 2-bit codes for half (b % 2)
                    half_off = wb + 2 + (8 if (b & 1) else 0)
                    dot = 0
                    xb = x_blocks[b]
                    for byte_i in range(8):
                        packed = wrow[half_off + byte_i]
                        base_j = byte_i * 4
                        dot += ((packed & 3) - 1) * xb[base_j]
                        dot += (((packed >> 2) & 3) - 1) * xb[base_j + 1]
                        dot += (((packed >> 4) & 3) - 1) * xb[base_j + 2]
                        dot += (((packed >> 6) & 3) - 1) * xb[base_j + 3]
                    if r < 16:  # Spot-verify exact 104-bit oracle bit-for-bit on first 16 rows
                        acc104, out104 = bonsai_scale.update(acc104, dot, sx_list[b], sw)
                    acc32 = m.update_fp32(acc32, dot, sx_list[b], sw)
                if r < 16 and out104 != exp_u32[r]:
                    exact_mismatches += 1
                fp32_vals.append(m.bits_to_f32(acc32))

            l2_vs_104, max_vs_104 = rel_l2(fp32_vals, exp_sub)
            l2_vs_cpu, _ = rel_l2(fp32_vals, nat_sub)
            l2_104_vs_cpu, _ = rel_l2(exp_sub, nat_sub)
            print(
                f"  {local_name:11s} [{n_rows:4d}×{k:4d}]  "
                f"104b-guard={exact_mismatches} err  |  "
                f"FP32 vs 104b L2={l2_vs_104*100:.6f}% (max={max_vs_104:.2e})  |  "
                f"FP32 vs CPU={l2_vs_cpu*100:.4f}% (104b vs CPU={l2_104_vs_cpu*100:.4f}%)"
            )
            if exact_mismatches:
                raise ValueError(f"GGUF decode mismatch on {local_name}")


def validate_bonsai_q1(gguf_path: Path, sample_rows: int = 128) -> None:
    print(f"\nBonsai-1.7B Q1_0 (up to {sample_rows} rows/tensor)")
    data_off, tensors = index_gguf(gguf_path)
    rng = random.Random(2026)
    with gguf_path.open("rb") as gf:
        for tname in ("blk.3.attn_q.weight", "blk.3.ffn_gate.weight", "blk.3.ffn_down.weight"):
            (k, n_rows), gtype, rel_off = tensors[tname]
            if gtype != 41 or not k or k % 128 or n_rows < 16:
                raise ValueError(f"Expected Q1_0 weights for {tname}")
            row_bytes = (k // 128) * 18  # Q1_0: 2B fp16 scale + 16B (128 1-bit weights)
            gf.seek(data_off + rel_off)
            check_rows = min(n_rows, sample_rows)
            raw_w = gf.read(check_rows * row_bytes)

            # Synthetic realistic Q8 activation vector (Gaussian-like INT8 + FP16 block scales)
            n_blocks = k // 32
            sx_list = [m.f16_to_bits(rng.uniform(0.005, 0.08)) for _ in range(n_blocks)]
            sx_f64 = [m.bits_to_f16(s) for s in sx_list]
            x_blocks = [[max(-127, min(127, int(rng.gauss(0, 42)))) for _ in range(32)] for _ in range(n_blocks)]

            fp32_vals, f64_vals = [], []
            # Also verify full 16 KiB tile pack/execute_tile roundtrip on first 16 rows × K=128
            tile_w = [[0] * 16 for _ in range(128)]
            tile_sw = [0] * 16

            for r in range(check_rows):
                wrow = raw_w[r * row_bytes : (r + 1) * row_bytes]
                acc32 = 0
                acc64 = 0.0
                for g128 in range(k // 128):
                    gb = g128 * 18
                    sw = int.from_bytes(wrow[gb : gb + 2], "little")
                    sw_f64 = m.bits_to_f16(sw)
                    if r < 16 and g128 == 0:
                        tile_sw[r] = sw
                    for sub in range(4):
                        b = g128 * 4 + sub
                        xb = x_blocks[b]
                        dot = 0
                        for byte_i in range(4):
                            byte_v = wrow[gb + 2 + sub * 4 + byte_i]
                            for bit_i in range(8):
                                w_val = 1 if ((byte_v >> bit_i) & 1) else -1
                                idx32 = byte_i * 8 + bit_i
                                dot += w_val * xb[idx32]
                                if r < 16 and g128 == 0:
                                    tile_w[sub * 32 + idx32][r] = w_val
                        acc32 = m.update_fp32(acc32, dot, sx_list[b], sw)
                        acc64 += float(dot) * sx_f64[b] * sw_f64
                fp32_vals.append(m.bits_to_f32(acc32))
                f64_vals.append(acc64)

            # Verify full 16 KiB SRAM tile simulation matches row loop bit-exact on first K=128
            sram = bytearray(m.PROFILE2_CAPACITY)
            w_packed = m.pack_weights_q1(tile_w)
            sram[m.BANK0_BASE : m.BANK0_BASE + len(w_packed)] = w_packed
            x_flat = bytes((v & 0xFF) for blk in x_blocks[:4] for v in blk)
            sram[m.X_BASE : m.X_BASE + len(x_flat)] = x_flat
            sram[m.SW_BASE : m.SW_BASE + 32] = b"".join(s.to_bytes(2, "little") for s in tile_sw)
            sram[m.SX_BASE : m.SX_BASE + 8] = b"".join(s.to_bytes(2, "little") for s in sx_list[:4])
            m.execute_tile(sram, m.FP32Descriptor(1, 16, 128, first=True, wformat=m.WFORMAT_Q1_0, wscale_group=m.WSCALE_K128))
            for r in range(16):
                ref_acc = 0
                for sub in range(4):
                    dot = sum(x_blocks[sub][j] * tile_w[sub * 32 + j][r] for j in range(32))
                    ref_acc = m.update_fp32(ref_acc, dot, sx_list[sub], tile_sw[r])
                got = int.from_bytes(sram[m.Y_BASE + 4 * r : m.Y_BASE + 4 * r + 4], "little")
                if got != ref_acc:
                    raise ValueError(f"Q1_0 tile simulation mismatch on {tname}")

            l2, max_abs = rel_l2(fp32_vals, f64_vals)
            print(
                f"  {tname:22s} [{n_rows:4d}×{k:4d}]  "
                f"tile-check=PASS  |  FP32 vs float64 L2={l2*100:.6f}% (max={max_abs:.2e})"
            )


def validate_audio_fastconformer(npz_path: Path) -> None:
    print(f"\nFastConformer (K176 padded to K192 and K704)")
    rng = random.Random(99)
    worst_l2 = -1.0
    worst_layer = ""
    with zipfile.ZipFile(npz_path) as z:
        code_names = sorted(n for n in z.namelist() if n.endswith(".codes_int8.npy"))
        if len(code_names) != 44 or len(set(code_names)) != 44:
            raise ValueError(f"Expected 44 distinct FastConformer projections, found {len(set(code_names))}")
        for cname in code_names:
            base = cname[: -len(".codes_int8.npy")]
            shape, code_type, cbody = read_npy_bytes(z, cname)
            _, scale_type, sbody = read_npy_bytes(z, base + ".scale_fp16.npy")
            if shape not in ((176, 704), (704, 176)) or code_type != "|i1" or scale_type != "<f2":
                raise ValueError(f"Expected FastConformer INT8 codes and FP16 scales for {base}")
            n_out, k_in = shape
            sw_u16 = struct.unpack(f"<{n_out}H", sbody)
            sw_f64 = [m.bits_to_f16(s) for s in sw_u16]
            codes = struct.unpack(f"<{n_out * k_in}b", cbody)
            if min(codes) < -1 or max(codes) > 1:
                raise ValueError(f"Nonternary weights in {base}")

            # Pad K to multiple of 32 (176 -> 192, 704 -> 704)
            k_pad = ((k_in + 31) // 32) * 32
            n_blocks = k_pad // 32
            sx_u16 = m.f16_to_bits(rng.uniform(0.01, 0.15))
            sx_f64 = m.bits_to_f16(sx_u16)
            x_vec = [max(-127, min(127, int(rng.gauss(0, 40)))) for _ in range(k_in)] + [0] * (k_pad - k_in)

            fp32_vals, ref_vals = [], []
            for r in range(n_out):
                row_off = r * k_in
                acc32 = 0
                raw_sum = 0
                for b in range(n_blocks):
                    dot = 0
                    b0 = b * 32
                    for j in range(32):
                        idx = b0 + j
                        if idx < k_in:
                            dot += x_vec[idx] * codes[row_off + idx]
                    raw_sum += dot
                    acc32 = m.update_fp32(acc32, dot, sx_u16, sw_u16[r])
                fp32_vals.append(m.bits_to_f32(acc32))
                ref_vals.append(float(raw_sum) * sx_f64 * sw_f64[r])

            l2, _ = rel_l2(fp32_vals, ref_vals)
            if l2 > worst_l2:
                worst_l2 = l2
                worst_layer = f"{base} [{n_out}×{k_in}→{k_pad}]"

    print(
        f"  Checked {len(code_names)} feed-forward projections, worst FP32 vs exact INT32*FP16 L2 = "
        f"{worst_l2*100:.6f}% ({worst_layer})"
    )


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q1", type=Path, metavar="GGUF", help="Bonsai 1.7B binary weights")
    parser.add_argument("--q2", type=Path, nargs=2, metavar=("GGUF", "REFERENCE"),
                        help="Bonsai 2B ternary weights and a directory of captured m1 projections")
    parser.add_argument("--audio", type=Path, metavar="NPZ", help="FastConformer native-ffns.npz")
    args = parser.parse_args(argv)
    if not any(vars(args).values()):
        parser.error("select at least one benchmark with --q1, --q2 or --audio")
    try:
        if args.q1:
            validate_bonsai_q1(args.q1)
        if args.q2:
            validate_bonsai2_q2(*args.q2)
        if args.audio:
            validate_audio_fastconformer(args.audio)
    except (OSError, ValueError, KeyError, struct.error, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Invalid benchmark input or result: {exc}\n")


if __name__ == "__main__":
    main()
