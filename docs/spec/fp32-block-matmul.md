# Shohin commands and arithmetic

The host submits one matrix tile at a time. A tile has `M` rows of INT8 inputs,
`N` output columns and `K` terms per dot product. The accelerator treats each
group of 32 terms as one block. It computes exact integer dots, applies FP16
scales and accumulates the results in FP32 in Bank 3. An optional activation
and requantization step prepares inputs for the next layer.

The wire protocol version (V3) describes the frames. The accelerator profile
(Profile 2) describes the matrix job inside a frame. Profile revision 3
adds `K` up to 256, activation and requantization. Rev 2 descriptors leave
control bits 15–17 clear and remain valid. Check the profile and revision in
`INFO` before sending a job. See the [physical link](physical-link.md) for pin
timing and reset.

Use [`verification/reference/fp32_matmul.py`](../../verification/reference/fp32_matmul.py) for the V3 header
(`proto_request`), job (`FP32Descriptor`), packing and numerical result
(`execute_tile`). Some frozen RTL and Python headers still say Rev 2. The
controller's `INFO` word 7 and the model's `PROFILE2_REV` both report Rev 3.
[`memory_transfer.py`](../../verification/reference/memory_transfer.py) supplies shared CRC
and byte utilities. Its legacy `request()` defaults to V1 and lacks
`STATS` and `WAIT`. The accelerator accepts V3 only.

## 1. Wire protocol and discovery

Every host command begins with a 4-word little-endian header over `h2c_data[31:0]`:

| Word | Field | Encoding |
|---:|---|---|
| 0 | `command` | `bits[31:24] = 0x4D` (`'M'`), `bits[23:16] = 3` (version), `bits[15:8] = opcode`, `bits[7:0] = 0` |
| 1 | `address` | Byte address (`0` for `INFO`, `RUN`, `STATS`, `WAIT`; 4-byte aligned for `READ`/`WRITE`) |
| 2 | `length` | Byte length (`0` for `INFO`, `STATS`, `WAIT`; `32` for `RUN`; aligned `4..4096` for `READ`/`WRITE`) |
| 3 | `crc32c` | Little-endian CRC-32C (Castagnoli, `0x82f63b78`) over header words `0..2` |

Each status and payload carries its own CRC-32C. Use the reflected polynomial
`0x82f63b78`, initial value and final XOR `0xffffffff`, least significant byte
first. Validate `ACCEPT` before sending the body of a `WRITE` or `RUN`. Consume and
check the entire response before issuing another command. On a bad response CRC
or malformed frame, reset both ends and discard the affected job. A failed
`WRITE` can already have modified SRAM.

### Opcodes

| Opcode | Name | Args | Behavior While Compute Busy | Response Framing (`c2h_data[7:0]`) |
|---:|---|---|---|---|
| `0` | `INFO` | `addr=0, len=0` | Allowed (non-blocking) | `ACCEPT` (5B) + 32B capability payload + 4B CRC-32C |
| `1` | `READ` | `4..4096 B`, aligned | Allowed only inside idle weight bank `!active_wbank`; else `BUSY` | `ACCEPT` (5B) + `len` bytes + 4B CRC-32C |
| `2` | `WRITE` | `4..4096 B`, aligned | Allowed only inside idle weight bank `!active_wbank`; else `BUSY` | `ACCEPT` (5B), then host sends `len`B + 4B CRC, then `DONE` (5B) |
| `3` | `RUN` | `addr=0, len=32` | Rejected with `BUSY` (`0x85`) | `ACCEPT` (5B), then host sends 32B descriptor + 4B CRC, then immediate `DONE` (5B) on launch (or `BAD_ARGUMENT`) |
| `4` | `STATS` | `addr=0, len=0` | Allowed (non-blocking atomic snapshot) | `ACCEPT` (5B) + 20B telemetry payload + 4B CRC-32C |
| `5` | `WAIT` | `addr=0, len=0` | Blocks until compute completes | `ACCEPT` (5B), then `last_done_status` (5B: `DONE` or `COMPUTE_FAULT`) once idle |

### Status codes (1 byte plus 4-byte CRC-32C)

| Code | Name | Recoverable? | Meaning |
|---:|---|---|---|
| `0x00` | `ACCEPT` | Yes | Header accepted; payload/action follows |
| `0x01` | `DONE` | Yes | `WRITE` committed, `RUN` launched, or `WAIT` completed cleanly |
| `0x80` | `BAD_HEADER` | Yes | Invalid magic, version (`!= 3`), reserved flags, or unknown opcode |
| `0x81` | `BAD_ARGUMENT` | Yes | Invalid address/length alignment, `len > 4096`, or invalid `RUN` descriptor |
| `0x82` | `OUT_OF_RANGE` | Yes | `READ`/`WRITE` range exceeds 16 KiB scratchpad |
| `0x83` | `BAD_CRC` | No (reset) | Header or payload CRC-32C mismatch; endpoint locks until reset |
| `0x84` | `COMPUTE_FAULT` | No (reset) | The chip reports a non-finite FP16 scale or Bank 3 FP32 prior on `WAIT` or a subsequent valid `RUN`, `READ` or `WRITE`. The endpoint then locks until reset |
| `0x85` | `BUSY` | Yes | `RUN` while compute active, or `READ`/`WRITE` touching active banks `{active_wbank, Bank 2, Bank 3}` while compute active |

### `INFO` payload (8 × 32-bit words + CRC-32C)

| Word | Field | Profile-2 Rev 3 Value |
|---:|---|---|
| 0 | Scratchpad capacity (bytes) | `16384` |
| 1 | Maximum `READ`/`WRITE` payload (bytes) | `4096` |
| 2 | Capabilities bitmask | `0x00000FF8` (`SHERRY34 \| BLOCK_SCALE_FP32 \| Q1_0 \| Q4_0 \| Q8_0 \| PINGPONG_OVERLAP \| TELEMETRY_STATS \| K_EXT_256 \| EPILOGUE_ACT_REQUANT`) |
| 3 | `RUN` descriptor length (words) | `8` (32 bytes, excluding CRC) |
| 4 | Arithmetic / layout profile | `2` |
| 5 | Maximum tile dimensions | `16 \| (64 << 8) \| (256 << 16)` = `0x01004010` |
| 6 | Output lanes per row | `16` (panel width, independent of the number of active rows) |
| 7 | Profile revision | `3` |

### `STATS` snapshot (5 × 32-bit words + CRC-32C)

| Word | Field | Encoding |
|---:|---|---|
| 0 | `flags` | `bit[0] = busy`, `bit[1] = last_valid`, `bit[2] = active_wbank`, `bits[10:3] = last_done_status`, `bits[31:11] = 0` |
| 1 | `cycles_total` | Total clock cycles elapsed in the current or most recent `RUN` job |
| 2 | `cycles_compute` | Active MAC/scaler/epilogue cycles |
| 3 | `cycles_wait` | Non-compute active cycles (`cycles_total - cycles_compute`) |
| 4 | `sram_ops` | Total SRAM bank grants (`\|(mem_valid & mem_ready)`) during the job (including concurrent ping-pong host accesses) |

### Completion

`RUN → DONE` means the job launched. For that launch, check `WAIT → ACCEPT → DONE`
before using the results. A polling host can instead check a single `STATS`
snapshot for `busy=0`, `last_valid=1` and `last_done_status=DONE`. A busy
engine can still report the previous job’s status. A fault also clears
`busy`. Discard all outstanding work on reset, even if a later `WAIT` returns
`DONE`. Reset initializes the stored status to `DONE` with `last_valid=0`.

---

## 2. Operation descriptor (`BLOCK_SCALE_FP32`, Op = 4)

`RUN` (`0x4d030300`, `addr = 0`, `len = 32`) carries eight 32-bit words plus CRC-32C:

| Word | Field | Encoding |
|---:|---|---|
| 0 | `control` | `bits[7:0] = 4`; `bit[8] = FIRST`; `bits[11:9] = WFORMAT`; `bits[13:12] = WSCALE_GROUP`; `bit[14] = WBANK`; `bits[16:15] = ACT_MODE`; `bit[17] = REQUANT_TO_BANK2`; `bits[31:18] = 0` |
| 1 | `dims` | `M = bits[7:0]` (`1..16`), `N = bits[15:8]` (`1..64`), `K = bits[31:16]` (`32, 64, 96, 128, 160, 192, 224, or 256`) |
| 2..7 | `reserved` | Must be `0` |

### Control fields

| Field | Values | Meaning |
|---|---|---|
| `FIRST` (`bit 8`) | `0` / `1` | `1`: initialize Bank-3 accumulators from `+0.0`; `0`: accumulate onto existing Bank-3 FP32 |
| `WFORMAT` (`bits 11:9`) | `0=Q1_0`, `1=Q2_0`, `2=SHERRY34`, `3=Q4_0`, `4=Q8_0` (`5..7` invalid) | Weight encoding in selected weight bank |
| `WSCALE_GROUP` (`bits 13:12`) | `0=K64`, `1=K128`, `2=K32` (`3` invalid) | Number of `K` inputs sharing one FP16 weight scale |
| `WBANK` (`bit 14`) | `0` = Bank 0 (`0x0000`), `1` = Bank 1 (`0x1000`) | Active weight bank for compute; `!WBANK` stays open for concurrent host `WRITE`/`READ` |
| `ACT_MODE` (`bits 16:15`) | `0=NONE`, `1=ReLU`, `2=SiLU` (`3` invalid) | Streaming FP32 activation applied as final outputs commit to Bank 3 |
| `REQUANT_TO_BANK2` (`bit 17`) | `0` / `1` | `1`: requantize committed Bank-3 FP32 outputs into Bank-2 `INT8 X` (`0x2000`) + `FP16 Sx` (`0x2A00`) per K32 output block; requires `N ∈ {32, 64}` |

### Descriptor validation

The controller checks every `RUN` descriptor before launch. Invalid descriptors return `BAD_ARGUMENT (0x81)` without touching SRAM.

1. **Dimensions & Enums:** `1 ≤ M ≤ 16`, `1 ≤ N ≤ 64`, `K ∈ {32, 64, 96, 128, 160, 192, 224, 256}`, `WFORMAT ∈ 0..4`, `WSCALE_GROUP ∈ 0..2`, `ACT_MODE ∈ 0..2`, reserved bits `[31:18] == 0` and words `2..7 == 0`.
2. **Bank-2 `X` Capacity (`2,048 B`):** `M * (K / 32) <= 64` (i.e. `M * K <= 2048`; allows `K = 256` for `M ≤ 8`, `K = 128` for `M ≤ 16`).
3. **Bank-2 `Sw` Capacity (`512 B` for `K32`):** if `WSCALE_GROUP == K32`, `(K / 32) * N <= 256` (e.g. `N ≤ 64` for `K ≤ 128`, `N ≤ 32` for `K = 256`). `K64` and `K128` always fit `≤ 512 B` for all `N ≤ 64, K ≤ 256`.
4. **Weight Bank Capacity (`4,096 B`):** with `P = ceil(N / 16)` and `B = K / 32`:
   - `Q1_0`, `Q2_0`, `SHERRY34`: all `N ≤ 64, K ≤ 256` fit inside `4,096 B`.
   - `Q4_0`: `P * B <= 16` (e.g. `N ≤ 64 & K ≤ 128`, or `N ≤ 32 & K ≤ 256`).
   - `Q8_0`: `P * B <= 8` (e.g. `N ≤ 32 & K ≤ 128`, `N ≤ 64 & K ≤ 64`, or `N ≤ 16 & K ≤ 256`).
5. **Requantization Alignment:** if `REQUANT_TO_BANK2 == 1`, `N % 32 == 0` (`N ∈ {32, 64}`).

---

## 3. Scratchpad layout and scheduling

| Bank | Byte Range | Contents | Max Span |
|---:|---|---|---:|
| 0 | `0x0000 – 0x0FFF` | Weight slot 0 (`WBANK = 0`), panel-major `P = ceil(N/16)` | `2,048 B` (`Q1_0`) / `2,560 B` (`SHERRY34`) / `4,096 B` (`Q2_0`/`Q4_0`/`Q8_0`) |
| 1 | `0x1000 – 0x1FFF` | Weight slot 1 (`WBANK = 1`), identical format | `4,096 B` |
| 2 | `0x2000 – 0x27FF` | `X[M, K]`: signed INT8 activations, row-major, stride `K` (`M·K ≤ 2,048`) | `2,048 B` (`16×128` or `8×256`) |
| 2 | `0x2800 – 0x29FF` | `Sw[G_w, N]`: FP16 weight scales, little-endian, row-major | `512 B` (`4×64×2` @ K32/K64; `2×64×2` @ K128) |
| 2 | `0x2A00 – 0x2AFF` | `Sx[M, K/32]`: FP16 activation scales, little-endian, row-major | `128 B` (`M·(K/32) ≤ 64`) |
| 2 | `0x2B00 – 0x2FFF` | Unused / host-accessible when idle | `1,280 B` |
| 3 | `0x3000 – 0x3FFF` | `Y[M, N]`: little-endian **FP32** accumulators & final outputs, row-major | `4,096 B` (`16 × 64 × 4`) |

### Overlapping transfers and compute

The engine owns Bank 2, Bank 3 and the weight bank selected by `WBANK`.
The host can read and write the other weight bank. A round-robin arbiter
grants one bank at most per clock, so overlapping the jobs still activates
at most four SRAM macros together.

### Running a tile

1. Write packed weights to Bank 0 and `X`, `Sw` and `Sx` to Bank 2. Pad each transfer to a multiple of four bytes, with no padding between rows.
2. Launch `RUN` with `FIRST=1` and `WBANK=0`. For a partial sum, set `ACT_MODE=NONE` and `REQUANT_TO_BANK2=0`.
3. By default, wait for [completion](#completion) with `WAIT` before sending the next weights to Bank 1. Concurrent uploads to the idle bank are optional. Bank 2 stays busy throughout compute.
4. Read the result from Bank 3 or continue as below.

**More terms for the same outputs.** Keep `M`, `N` and the output order fixed.
Refresh `X`, `Sx` and `Sw` for the next K chunk, select the prepared weight bank
and set `FIRST=0`. Bank 3 supplies the prior FP32 sums. Split at weight
scale group boundaries so local scale indices still select the right groups. Apply activation
and optional requantization only on the final chunk.

**Another layer.** With `REQUANT_TO_BANK2=1`, the completed tile has replaced
`X` and `Sx` in Bank 2. A compatible layer can consume these directly with
`K_next=N`, the same `M` and `FIRST=1`. Supply its own weights and `Sw`. Save
any Bank 3 output the host still needs before starting the new layer.

---

## 4. Weight packing and arithmetic lanes

Output columns `0..N-1` are grouped into `P = ceil(N/16)` panels of 16 lanes (`1 ≤ P ≤ 4`).
Within panel `p`, lane `l ∈ {0..15}` maps to column `n = 16*p + l`.

| `WFORMAT` | Name | Encoding | Words per K32 panel | Max bank use | MAC slices per term | MACs/clock |
|---:|---|---|---:|---:|---:|---:|
| `0` | `Q1_0` | 1-bit binary (`0=-1, 1=+1`); 2 K-rows/word (`k` even in `[15:0]`, odd in `[31:16]`) | `16` | `2,048 B` | `1` | `16` |
| `1` | `Q2_0` | 2-bit ternary (`00=-1, 01=0, 10=+1, 11=0`); 1 K-row/word (`2*l +: 2`) | `32` | `4,096 B` | `1` | `16` |
| `2` | `SHERRY34` | 3-of-4 ternary (5b/quartet: `[1:0]=zero_idx, [4:2]=3 signs`); 5 words / 8 K-rows | `20` | `2,560 B` | `1` | `16` |
| `3` | `Q4_0` | 4-bit offset binary (`q = w + 8` in `0..15`, `w ∈ [-8,+7]`); 2 words/row (`4*l +: 4` across 64b) | `64` | `4,096 B`* | `2` (1 if `x=0`) | `8` |
| `4` | `Q8_0` | 8-bit signed two's complement (`w ∈ [-128,+127]`); 4 words/row (`8*l +: 8` across 128b) | `128` | `4,096 B`* | `4` (1 if `x=0`) | `4` |

\*`Q4_0` enforces `ceil(N/16) * (K/32) <= 16`; `Q8_0` enforces `ceil(N/16) * (K/32) <= 8`.

**Packing order.** Store panels consecutively in increasing column order.
Within each panel, store increasing K rows, least significant lane first.
Allocate the full 16 lanes even in a partial panel. Unused columns are ignored.
The rate assumes a full panel and nonzero inputs. It excludes transfers,
scale reads, FP32 accumulation and the epilogue.

**Sherry example.** A quartet spans four consecutive K rows of **one column**.
Exactly one value is zero. Bits 0–1 give its zero-based position. Bits 2, 3
and 4 encode the remaining values in order, with 1 meaning negative.
`[+1, 0, −1, +1]` encodes as `01001` (9). Pack 16 lane codes for the first
quartet into the low 80 bits and 16 for the next into the high 80 bits.
Transmit the five 32-bit words least significant first.

### Radix-4 modified Booth decomposition

Any signed $2S$-bit two's-complement weight $w$ decomposes identically into $S$ signed digits $d_s \in \{-2, -1, 0, +1, +2\}$:

$$w = \sum_{s=0}^{S-1} 4^s d_s, \qquad d_s = -2 b_{2s+1} + b_{2s} + b_{2s-1} \quad (b_{-1} = 0)$$

For a `Q4_0` unsigned nibble `q`, the signed two's-complement representation is `w4 = {~q[3], q[2:0]}`.
Each slice produces 3 control bits per lane (`w_nz`, `w_neg`, `w_two`) plus a shared 2-bit slice index `w_shift = s`.
For each active row the engine computes `{+x, -x, +2x, -2x} << (2*s)` and feeds 16 multiplier-free 21-bit shift-add accumulators. Two rows share one weight fetch when at least two rows remain, the panel has 16 columns and activation is disabled. Remaining rows, partial panels and fused activations use one row at a time. For `Q4_0` and `Q8_0`, a zero input needs no additional slices in single-row execution. A pair advances in one cycle only when both inputs are zero. If either is nonzero, the engine completes all slices for each live row.

---

## 5. Exact arithmetic and output processing

For every active output `(m, n)` (`0 ≤ m < M`, `0 ≤ n < N`):

1. **Initialization:**
   - `FIRST == 1`: `acc = 0x00000000` (`+0.0`).
   - `FIRST == 0`: load 32-bit `acc` from Bank 3 `0x3000 + 4 * (m * N + n)`.
     Non-finite `acc[30:23] == 0xFF` raises `COMPUTE_FAULT`; `acc[30:23] == 0x00` is treated as zero.

2. **K32 Block Loop (`b = 0, 1, ..., K/32 - 1` in strictly ascending order):**
   - **Integer Dot Product:**
     `dot = sum_{j=0}^{31} int(X[m, 32*b + j]) * W[32*b + j, n]`
     Exact across all 5 formats: `dot ∈ [-524288, +524288]` (21-bit signed).
   - **FP16 Scale Validation & Decomposition:**
     Read 16-bit `sx = Sx[m, b]` and `sw = Sw[g_w, n]` (`g_w = b` for `K32`, `b >> 1` for `K64`, `b >> 2` for `K128`).
     Non-finite `(sx & 0x7c00) == 0x7c00` or `(sw & 0x7c00) == 0x7c00` raises `COMPUTE_FAULT`.
     Decompose finite FP16 into `(sign, mant11, exp)`:
     normal (`exp_raw ∈ 1..30`) → `mant = 1024 + frac, e = exp_raw - 25`;
     zero/subnormal (`exp_raw == 0`) → `mant = frac, e = -24`.
   - **Exact Scaled Term to Truncated FP32 (`term_f32`):**
     - `mag = mant_x * mant_w * abs(dot)` (unsigned 41-bit integer, max `2,196,876,296,192 < 2^41`).
     - If `mag == 0`: `term_f32 = 0x00000000`.
     - Else: `sign_t = sign_x ^ sign_w ^ (dot < 0)`, `lead = floor(log2(mag))` (`0..40`),
       `exp_t = 127 + e_x + e_w + lead` in `[79, 177]` for a nonzero term.
       Align bit `lead` to bit 23 (truncating lower bits toward zero):
       `sig24 = (mag >> (lead - 23))` if `lead >= 23` else `(mag << (23 - lead))`,
       `term_f32 = (sign_t << 31) | (exp_t << 23) | (sig24 & 0x7fffff)`.
   - **Truncating FP32 Accumulation (`acc = fadd_trunc(acc, term_f32)`):**
     The [reference adder](../../verification/reference/fp32_matmul.py) uses a 23-bit mantissa with flush-zero on `exp == 0`, truncating alignment shift (zero when `exp_diff > 24`), 25-bit add/sub, leading-one normalize, signed zero on underflow, saturate to `±FLT_MAX` (`0x7f7fffff` / `0xff7fffff`) on overflow.

3. **Streaming Activation (`ACT_MODE`) & Bank-3 Commit:**
   - `ACT_NONE (0)`: `y = acc`.
   - `ACT_RELU (1)`: `y = (acc[31] == 1) ? 0x00000000 : acc`.
   - `ACT_SILU (2)`: 32-segment PWL `sigmoid(|x|)` LUT over `[0, 8)` (saturated to `x` for `x ≥ 8`, `0` for `x ≤ -8`) multiplied by 16-bit `mant(x)` and normalized to FP32 (`< 0.004` max abs error on `[-10, 10]`).
   - Write `y` to Bank 3 `0x3000 + 4 * (m * N + n)`.

4. **Optional Bank-3 → Bank-2 K32 Requantization (`REQUANT_TO_BANK2 == 1`, `N ∈ {32, 64}`):**
   - For each row `r ∈ 0..M-1` and output K32 block `b ∈ 0..(N/32)-1`:
     - Find `max_abs = max_{j=0..31} (y[r, 32*b + j] & 0x7FFFFFFF)`.
     - Index the 16-bin upper-bound FP16 scale LUT (`b_idx = max_abs[22:19]`) to emit `FP16 Sx` into Bank 2 `0x2A00 + 2 * (r * (N/32) + b)` and select the paired 11-bit reciprocal `recip`.
     - For a normal FP16 scale, let `d = max_abs[30:23] − y[30:23]` and `mant8 = 128 + y[22:16]`.
       Quantize the magnitude as `min(127, (mant8 * recip + (1 << (10+d))) >> (11+d))`.
       Restore the sign. An exponent of zero or `d ≥ 8` gives zero.
       See `requant_k32_block` in the [reference model](../../verification/reference/fp32_matmul.py)
       for the lookup tables and scale underflow and saturation cases.
   - Bank 3 retains the FP32 result. Check [completion](#completion) before using either bank.

## 6. Host packing

The weight bank expects panel data. A GGUF block also contains scale data and
uses a different element order. The [runtime packer](../../runtime/core/packing.cpp) separates
`Sw` and repacks weights before transmission. Its `repack_gguf_tensor` uses K128
for `Q1_0`, K64 for `Q2_0` and K32 for `Q4_0` and `Q8_0`. For `SHERRY34`,
`pack_dense_projection` requires weights that already meet the quartet rule.
These are host conventions. The descriptor independently selects the weight
format and scale group.

The [Bonsai projection replay](../../verification/benchmarks/bonsai/rtl.py)
shows the conversion, K accumulation and optional weight prefetch for a captured
projection. It requires external model data.
