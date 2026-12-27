# SPDX-License-Identifier: Apache-2.0
"""Check captured V3 streams against a unit-scale Q2 projection, without the runtime."""
from io import BytesIO
from struct import unpack

import numpy as np

READ, WRITE, RUN, WAIT = 0x4D030100, 0x4D030200, 0x4D030300, 0x4D030500
UNIT = b"\x00\x3c"  # FP16 1.0, physical scales are applied by the host


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def crc_entry(x):
    for _ in range(8):
        x = (x >> 1) ^ (0x82F63B78 if x & 1 else 0)
    return x


CRC32C = tuple(map(crc_entry, range(256)))


def frame(stream, size):
    data = stream.read(size)
    crc = 0xFFFFFFFF
    for b in data:
        crc = CRC32C[(crc ^ b) & 255] ^ (crc >> 8)
    require(len(data) == size and stream.read(4) == (crc ^ 0xFFFFFFFF).to_bytes(4, "little"),
            f"truncated V3 frame or CRC-32C mismatch near byte {stream.tell()}")
    return data


def jobs(m, n, k, depth):
    """Label RUNs in the runtime's two-panel wait-first order, including reverse sweeps."""
    rows = range(0, m, min(16, 2048 // min(k, depth)))
    cols = range(0, n, 64)
    if k <= depth and len(rows) > 1:
        for offset in range(0, len(cols), 2):
            pair = cols[offset:offset + 2]
            reverse = ((len(cols) - offset - 1) // 2) % 2
            for i, row in enumerate(reversed(rows) if reverse else rows):
                for col in pair if i % 2 else reversed(pair):
                    yield row, col, 0, rows.step
    else:
        for row in rows:
            for col in cols:
                for start in range(0, k, depth):
                    yield row, col, start, rows.step


def packed(w):
    """Sixteen output lanes in each little-endian word, zero-filled last panel."""
    codes = np.pad(w, ((0, -len(w) % 16), (0, 0))) + 1
    fields = codes.reshape(-1, 16, w.shape[1]).astype("<u4")
    return np.bitwise_or.reduce(fields << (2 * np.arange(16, dtype="<u4")[:, None]), axis=1).tobytes()


def check(x, w, y, tx, rx, stats):
    """Validate payloads at use, and recover a labelled trace for Lean."""
    m, width = x.shape[1:]
    n = w.shape[0]
    k = width + (-width % 64)
    depth = stats["tile_k"]
    require(stats["tile_n"] == 64 and stats["padded_k"] == k and depth in (64, 128, 192, 256),
            "incorrect tile geometry")
    require(stats["sent"] == len(tx) and stats["received"] == len(rx), "wire byte counts differ")
    x = np.pad(x[0], ((0, 0), (0, k - width)))
    w = np.pad(w, ((0, 0), (0, k - width)))
    sent, received = BytesIO(tx), BytesIO(rx)
    trace = [f"PROJECT {m} {n} {k} 1 64"]
    pending = {}
    resident, active = {}, {}
    work = jobs(m, n, k, depth)
    busy = False
    result = None
    runs = 0

    def operand(addr, data, label=""):
        actual = resident.get(addr, b"")
        # Scale writes can serve several differently sized tiles by prefix.
        if addr in pending:
            trace[pending.pop(addr)] += label
            active[addr] = label
        elif not label:
            actual = actual[:len(data)]
        require(label == active.get(addr) and data == actual, f"wrong or missing operand at 0x{addr:04x} for RUN {runs}")

    while sent.tell() < len(tx):
        cmd, addr, length = unpack("<3I", frame(sent, 12))
        require(frame(received, 1) == b"\0", "missing ACCEPT")
        require(busy == (cmd == WAIT), "expected WAIT immediately after RUN")
        if cmd == WRITE:
            require(addr in (0, 4096, 8192, 10240, 10752) and addr not in pending
                    and 0 < length <= 4096 and length % 4 == 0, "unexpected or unused WRITE")
            pending[addr] = len(trace)
            resident[addr] = frame(sent, length)
            trace.append(f"WRITE {addr} {length}")
        elif cmd == RUN:
            job = next(work, None)
            require(addr == 0 and length == 32 and job is not None and result is None, "unexpected RUN")
            row, col, start, batch = job
            a = x[row:row+batch, start:start+depth]
            b = w[col:col+64, start:start+depth]
            size = a.shape[1]
            words = unpack("<8I", frame(sent, 32))
            bank = (words[0] >> 14) & 1
            control = 4 | (int(start == 0) << 8) | (1 << 9) | (bank << 14)
            dims = len(a) | (len(b) << 8) | (size << 16)
            require(words == (control, dims, 0, 0, 0, 0, 0, 0), "wrong RUN descriptor")
            operand(8192, a.tobytes(), f" {row} {len(a)} {start} {size}")
            operand(bank * 4096, packed(b), f" {col} {len(b)} {start} {size}")
            operand(10752, UNIT * (a.size // 32))
            scales = UNIT * (b.size // 64)
            operand(10240, scales + bytes(-len(scales) % 4))
            busy = True
            runs += 1
            if start + size == k:
                result = y[0, row:row+batch, col:col+64]
            trace.append("RUN " + " ".join(map(str, words)))
        elif cmd == WAIT:
            require(addr == length == 0, "invalid WAIT")
            busy = False
            trace.append("WAIT")
        elif cmd == READ:
            require(addr == 12288 and result is not None and length == result.nbytes, "unexpected READ")
            raw = np.frombuffer(frame(received, length), "<f4")
            require(np.array_equal(raw, result.ravel()), f"wrong readback at row {row} column {col}")
            trace.append(f"READ {addr} {length} {row} {col}")
            result = None
            continue
        else:
            raise ValueError(f"unexpected V3 command {cmd:#x}")
        require(frame(received, 1) == b"\1", "missing DONE")
    require(not busy and result is None and not pending and next(work, None) is None and
            runs == stats["tiles"] and not received.read(), "incomplete projection or trailing frames")
    return "\n".join(trace) + "\n"
