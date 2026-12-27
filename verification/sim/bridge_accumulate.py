# SPDX-License-Identifier: Apache-2.0
"""Two activation rows, five accumulated formats. Same FP32 reference at both rates."""

import dataclasses
import hashlib
import json
import random
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from verification.reference import fp32_matmul as m
from verification.reference import memory_transfer as wire


def workload(rows):
    rng = random.Random(20261207)
    reference = bytearray(16384)
    n, k = 16, 64
    x = [[rng.randint(-127, 127) for _ in range(k)] for _ in range(2)]
    sx = [[rng.uniform(-1.5, 1.5) for _ in range(k // 32)] for _ in range(2)]
    sw = m.pack_fp16_scales([[rng.uniform(-1.5, 1.5) for _ in range(n)] for _ in range(k // 32)])
    for addr, data in [
        (m.X_BASE, m.pack_inputs_int8(x)),
        (m.SX_BASE, m.pack_fp16_scales(sx)),
        (m.SW_BASE, sw),
    ]:
        reference[addr : addr + len(data)] = data

    stages = []
    digest = hashlib.sha256()
    for fmt, alphabet in [
        (m.WFORMAT_Q1_0, (-1, 1)),
        (m.WFORMAT_Q2_0, (-1, 0, 1)),
        (m.WFORMAT_SHERRY34, (-1, 1)),
        (m.WFORMAT_Q4_0, range(-8, 8)),
        (m.WFORMAT_Q8_0, range(-128, 128)),
    ]:
        weights = [[rng.choice(alphabet) for _ in range(n)] for _ in range(k)]
        if fmt == m.WFORMAT_SHERRY34:
            for col in range(n):
                for pos in range(0, k, 4):
                    weights[pos + rng.randrange(4)][col] = 0
        packed = m.pack_weights(weights, fmt)
        addr = m.BANK1_BASE if fmt % 2 else m.BANK0_BASE
        reference[addr : addr + len(packed)] = packed
        desc = m.FP32Descriptor(
            m=2, n=n, k=k, first=not stages, wformat=fmt, wscale_group=m.WSCALE_K32, wbank=fmt % 2
        )
        m.execute_tile(reference, desc)
        expected = bytes(reference[m.Y_BASE : m.Y_BASE + 2 * n * 4])
        stages.append((desc, addr, packed, expected))
        digest.update(expected)

    stream = []

    def tx(words):
        stream.extend(("TX", word) for word in words)

    def rx(data):
        stream.extend(("RX", byte) for byte in data + wire.crc32c(data).to_bytes(4, "little"))

    def accept(op, addr=0, size=0):
        tx(m.proto_request(op, addr, size))
        rx(bytes([m.STATUS_ACCEPT]))

    def write(addr, data):
        accept(m.OP_WRITE, addr, len(data))
        tx(wire.encode_write_data(data))
        rx(bytes([m.STATUS_DONE]))

    accept(m.OP_INFO)
    rx(wire.words_to_bytes(m.v3_info_words()))
    write(m.SW_BASE, sw)
    for i in range(0, 2, rows):
        write(m.X_BASE, m.pack_inputs_int8(x[i : i + rows]))
        write(m.SX_BASE, m.pack_fp16_scales(sx[i : i + rows]))
        for desc, addr, packed, expected in stages:
            write(addr, packed)
            accept(m.OP_RUN, 0, 32)
            tx(dataclasses.replace(desc, m=rows).encode_with_crc())
            rx(bytes([m.STATUS_DONE]))
            accept(m.OP_WAIT)
            rx(bytes([m.STATUS_DONE]))
            accept(m.OP_READ, m.Y_BASE, rows * n * 4)
            rx(expected[i * n * 4 : (i + rows) * n * 4])
    return stream, digest.hexdigest()


out = Path(sys.argv[1]).resolve()
report_file = out / "accumulate.json"
report_file.unlink(missing_ok=True)
rows = int(sys.argv[2])
stream, digest = workload(rows)
stimulus = out / "accumulate.txt"
stimulus.write_text("".join(f"{op} {data:08x}\n" for op, data in stream))
with (out / "accumulate.log").open("w") as log:
    subprocess.run(
        ["vvp", "sim_build/sim.vvp", f"+vectors={stimulus}"],
        cwd=out,
        stdout=log,
        stderr=subprocess.STDOUT,
        check=True,
    )
log = (out / "accumulate.log").read_text()
tx = sum(op == "TX" for op, _ in stream)
rx = len(stream) - tx
assert f"PASS powered Rev 3 bridge replay: {tx} TX words, {rx} RX bytes" in log.splitlines()
ps = int(re.search(r"finish called at (\d+) \(1ps\)", log)[1])
report = {
    "status": "PASS",
    "rows": rows,
    "formats": 5,
    "exact_bytes": 640,
    "reference_sha256": digest,
    "tx_words": tx,
    "rx_bytes": rx,
    "fixture_end_ps": ps,
}

# Also interrupt five startup phases before the ordinary smoke replay.
reference = next(
    l for l in (out / "bridge.log").read_text().splitlines() if l.startswith("PASS powered")
)
for stage in range(5):
    log = out / f"loss-{stage}.log"
    with log.open("w") as f:
        subprocess.run(
            [
                "vvp",
                "sim_build/sim.vvp",
                f"+vectors={out / 'vectors.txt'}",
                f"+startup_loss={stage}",
            ],
            cwd=out,
            stdout=f,
            stderr=subprocess.STDOUT,
            check=True,
        )
    lines = log.read_text().splitlines()
    assert reference in lines and any(
        l.startswith(f"PASS startup loss stage {stage},") for l in lines
    )
print("Startup interruption 0..4, rearm and full vectors passed.")
report["startup_interruptions"] = 5
report_file.write_text(json.dumps(report, indent=2) + "\n")
print(report)
