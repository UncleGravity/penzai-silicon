# SPDX-License-Identifier: Apache-2.0
"""Replay runtime captures on Shohin RTL and count activity on the KR260 link."""

import argparse
import csv
import json
import subprocess
from collections import Counter
from io import BytesIO
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory

import numpy as np

from hardware.boards.shohin.revision import REFERENCE
from verification.accord.recording import Run
from verification.accord.shohin.wire import (
    CRC32C,
    READ,
    RUN,
    UNIT,
    WAIT,
    WRITE,
    frame,
    packed,
    require,
)

from . import spice
from .returns import response, steady

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BOARD = ROOT / "hardware/boards/shohin"
BITS = np.array([i.bit_count() for i in range(1024)], np.uint8)


def v3(data):
    crc = 0xFFFFFFFF
    for byte in data:
        crc = CRC32C[(crc ^ byte) & 255] ^ (crc >> 8)
    return data + pack("<I", crc ^ 0xFFFFFFFF)


def stress():
    """Full banks, same and opposite neighbour transitions, then a solid byte reversal."""
    accept, done = v3(b"\0"), v3(b"\1")
    tx, rx = b"", b""
    for pattern in (bytes(4) + b"\xff" * 4, b"\x55" * 4 + b"\xaa" * 4, b"\x00\xff" * 4):
        payload = bytearray(pattern * 512)
        # Arrange the first read CRC to end in FF. The next ACCEPT launches
        # VALID high against eight falling outputs, as in a speech capture.
        if pattern.startswith(bytes(4)):
            payload[-8] = 0x9C
        body = v3(payload)
        tx += v3(pack("<3I", WRITE, 0, 4096)) + body + v3(pack("<3I", READ, 0, 4096))
        rx += accept + done + accept + body
    # Two Q2 depth slices with unit scales. The second RUN reads partial sums.
    # This holds Q4 high through a long WAIT, even with VALID deasserted.
    m, n, k = 10, 64, 192
    w = np.tile(np.array([1, -1], np.int8), (n, k // 2))
    x = np.tile(np.array([127, -127], np.int8), (m, k // 2))
    for addr, data in (
        (0, packed(w)),
        (8192, x.tobytes()),
        (10752, UNIT * (x.size // 32)),
        (10240, UNIT * (w.size // 64)),
    ):
        tx += v3(pack("<3I", WRITE, addr, len(data))) + v3(data)
        rx += accept + done
    for control in (0x304, 0x204):
        tx += v3(pack("<3I", RUN, 0, 32)) + v3(pack("<II24x", control, m | n << 8 | k << 16))
        tx += v3(pack("<3I", WAIT, 0, 0))
        rx += (accept + done) * 2
    expected = 2 * (x.astype(np.int32) @ w.astype(np.int32).T)
    tx += v3(pack("<3I", READ, 12288, expected.nbytes))
    rx += accept + v3(expected.astype("<f4").tobytes())
    # Keep the same eight-bit rises but vary their spacing. The return
    # network can ring more with a three- or four-beat train than with 00/FF.
    body = v3((b"\0\xff\0" * 683)[:2048] + b"\0\xff\0\0" * 512)
    tx += v3(pack("<3I", WRITE, 4096, 4096)) + body + v3(pack("<3I", READ, 4096, 4096))
    rx += accept + done + accept + body
    return [(tx, rx, 43963)]


def capture(path):
    run = Run(path)
    require(not run.bench and run.backend == "rtl", "expected shohin run --backend rtl")
    calls = []
    for i, call in enumerate(run.calls):
        tx, rx = (run.tensors[f"{d}{i}"] for d in ("tx", "rx"))
        require(
            all(a.ndim == 1 and a.dtype == np.uint8 for a in (tx, rx))
            and (tx.size, rx.size) == (call["sent"], call["received"]),
            "bad capture size",
        )
        require(call["cycles"] > 0, "missing cycle count")
        calls.append((tx.tobytes(), rx.tobytes(), call["cycles"]))
    return calls


def packet(data, replies):
    return pack("<HH", len(data) // 4, replies) + data


def packets(data, counts):
    """Wait for ACCEPT before every payload and for WAIT after every RUN."""
    stream = BytesIO(data)
    busy = False
    while stream.tell() < len(data):
        start = stream.tell()
        op, _, size = unpack("<3I", frame(stream, 12))
        require(busy == (op == WAIT) and op in (READ, WRITE, RUN, WAIT), "expected wait-first V3")
        busy = op == RUN
        counts[{READ: "read", WRITE: "write", RUN: "run", WAIT: "wait"}[op]] += 1
        replies = {READ: size + 9, WAIT: 10, RUN: 5, WRITE: 5}[op]
        yield packet(data[start : stream.tell()], replies)
        if op in (WRITE, RUN):
            require(0 < size <= 4096 and size % 4 == 0, "bad payload size")
            start = stream.tell()
            frame(stream, size)
            yield packet(data[start : stream.tell()], 5)
    require(not busy, "missing final WAIT")


INFO = v3(pack("<3I", 0x4D030000, 0, 0))
INFO_REPLY = v3(b"\0") + v3(pack("<8I", 16384, 4096, 0xFF8, 8, 2, 0x01004010, 16, 3))


def replay(exe, calls):
    def simulate(data):
        out = subprocess.check_output([exe], input=data + bytes(2), timeout=180)
        return np.frombuffer(out, "<u2")

    def received(pins):
        return pins[pins & 256 != 0].astype(np.uint8).tobytes()

    # One bad header must elicit BAD_CRC, even if the command itself is valid.
    bad = simulate(packet(INFO[:-1] + bytes([INFO[-1] ^ 1]), 5))
    require(received(bad) == v3(b"\x83"), "negative control failed")
    counts = Counter()
    data = b"".join(p for tx, _, _ in calls for p in packets(tx, counts))
    pins = simulate(packet(INFO, len(INFO_REPLY)) + data)
    require(received(pins) == INFO_REPLY + b"".join(rx for _, rx, _ in calls), "RTL readback mismatch")
    ends = np.flatnonzero(pins & 256)[np.cumsum([len(INFO_REPLY)] + [len(rx) for _, rx, _ in calls]) - 1] + 1
    for i, ((_, _, cycles), actual) in enumerate(zip(calls, np.diff(ends), strict=True)):
        require(actual == cycles, f"projection {i} clocks {actual} != {cycles}")
    # Keep the final INFO beat only as the initial state for transition counting.
    return pins[ends[0] - 1 :], counts


def build(path):
    rtl = ROOT / "hardware/ip/accelerator"
    sources = sorted(rtl.glob("*/*.sv"))
    subprocess.run(
        [
            "verilator",
            "--cc",
            "--exe",
            "--build",
            "-j",
            "3",
            "--Mdir",
            path,
            "--top-module",
            "fp32_matmul_endpoint",
            "-DBEHAVIORAL_SRAM",
            "-DSYNCHRONOUS_STATE_RESET",
            "-DMATMUL_SINGLE_LOAD_INGRESS",
            "-DFP32_PHASE_GATES",
            *sources,
            HERE / "pins.cpp",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    return path / "Vfp32_matmul_endpoint"


def physical(calls):
    """Word order on D00..31, including the retained INFO CRC before the first call."""
    with (BOARD / "host.csv").open() as f:
        wiring = {p["signal"]: p["socket_signal"] for p in csv.DictReader(f)}
    order = [3, 1, 2, 0]
    for bit in range(32):
        logic = 8 * order[bit // 8] + bit % 8
        require(wiring[f"h2c_data[{bit}]"] == f"h2c_data[{logic}]", "unexpected P4 lane assignment")
    data = INFO[-4:] + b"".join(tx for tx, _, _ in calls)
    return np.frombuffer(data, np.uint8).reshape(-1, 4)[:, order]


def longest(mask):
    bounds = np.flatnonzero(np.diff(mask, prepend=False, append=False))
    return int((bounds[1::2] - bounds[::2]).max(initial=0))


def auxiliary(f_rise, r_rise, f_high, r_high, period, high, v, cpd, tolerance):
    """Charge per rising edge and average pull current per beat, per host.md."""
    f, r = v * (25 + cpd) / period, v * (60 + cpd) / period  # pC/ns = mA
    # RESET_N and return READY stay high. Add one clock charge per cycle.
    ma = f * (f_rise + 1) + r * r_rise + 10
    ma += v / tolerance * ((f_high + 2 + high / period) / 10 + r_high / 2.2)
    budget = f * (35 / 2 + 1) + r * 5 + 10 + v / tolerance * (36 / 10 + 10 / 2.2)
    integral = np.empty(len(ma) + 1)
    integral[0] = 0
    np.cumsum(ma, out=integral[1:])
    peaks = {}
    for n in (1, 5, 64, 1024):
        if len(ma) >= n:
            sums = integral[n:] - integral[:-n]
            i = int(sums.argmax())
            peaks[n] = {"mA": round(float(sums[i]) / n, 3), "start": i}
    return {
        "mean_mA": round(float(ma.mean()), 3),
        "alternating_budget_mA": round(budget, 3),
        "peak_by_clocks": peaks,
    }


def near_clock(rise, fall, period, high, launches, link):
    """D edges within ±2 ns of the clock fall. This is a coincidence count, not jitter."""

    def peak(up, down):
        changed = BITS[rise & up] + BITS[fall & down]
        return int(changed.sum(axis=1).max())

    mask = np.array([255 if abs(t - (1 + high)) <= 2 else 0 for t in launches], np.uint8)
    result = {"source": peak(mask, mask)}
    if link:
        # Clock delays include the 1 ns base phase. Restore only the removed
        # high extension. D offsets are already relative to the half period.
        study = link / ("centered" if period == 40 else "bringup")
        summary = json.loads((study / "summary.json").read_text())
        require(summary["board"] == REFERENCE, "arrival study belongs to another carrier revision")
        path = study / "arrival.csv"
        with path.open() as f:
            rows = list(csv.DictReader(f))
        for corner in ("early", "nominal", "late"):
            pad = {(r["physical"], r["edge"]): float(r["pad_ns"]) for r in rows if r["profile"] == corner}
            clk = pad["link_clk", "fall"] + high - period / 2
            masks = []
            for edge in ("rise", "fall"):
                near = [abs(pad[f"h2c_data[{i}]", edge] - clk) <= 2 for i in range(32)]
                masks.append(np.packbits(near, bitorder="little"))
            result[f"pad_{corner}"] = peak(*masks)
    return result


def measure(pins, data, link=None, check_spice=False):
    clocks = len(pins) - 1
    valid = (pins & 1024) != 0
    accept = (pins & 2048) != 0
    launch = np.flatnonzero(valid[1:] & (~valid[:-1] | accept[:-1]))
    require(len(launch) == accept.sum() == len(data) - 1, "TX handshake mismatch")
    bank = pins[1:] >> 12
    require(np.all(BITS[bank] <= 1), "multiple simultaneous SRAM grants")
    q = pins & 1023  # Q0..7, C2H_VALID and H2C_READY, including idle holds
    diff = q[1:] ^ q[:-1]
    change = data[1:] ^ data[:-1]
    rise, fall = change & data[1:], change & data[:-1]
    tog = BITS[change]
    ret = (q[1:] & 256) != 0
    report = {
        "clocks": clocks,
        "tx_bytes": 4 * len(launch),
        "rx_bytes": int(ret.sum()),
        "tx_duty": round(len(launch) / clocks, 6),
        "rx_duty": round(float(ret.mean()), 6),
        "max_tx_train": longest(accept[1:]),
        "max_rx_train": longest(ret),
        "tx_stall_clocks": int(valid.sum() - accept.sum()),
        "grants_by_bank": [int((bank == 1 << i).sum()) for i in range(4)],
        "tx_flips_per_word": round(float(tog.sum() / len(launch)), 3),
        "tx_max_flips": int(tog.sum(axis=1).max()),
        "tx_full_reversals": int((tog.sum(axis=1) == 32).sum()),
        "tx_max_rising": int(BITS[rise].sum(axis=1).max()),
        "full_byte_flips": (tog == 8).sum(axis=0).tolist(),
        "full_byte_rises": (rise == 255).sum(axis=0).tolist(),
        "d16_reset_neighbour_flips": int((change[:, 2] & 1).sum()),
        "rx_max_flips_incl_controls": int(BITS[diff].max()),
        "valid_rise_vs_all_falling": int(((q[:-1] == 255) & (q[1:] == 256)).sum()),
        "q4_steady": steady(),
        "q4_high_while_invalid": longest((q[1:] & 272) == 16),
        "rx_full_byte_flips": int(((diff & 255) == 255).sum()),
        "rx_full_byte_rises": int(((diff & q[1:] & 255) == 255).sum()),
        "q0_q4_together": int(((diff & 17) == 17).sum()),
        "q0_q4_high_clocks": [longest(q[1:] & mask != 0) for mask in (1, 16)],
    }
    # D30 (J7.36) has D29/D31 on either side. Same-direction all-bit
    # reversals never excite both neighbouring conductors against this one.
    triplet = (change[:, 3] & 0xE0) == 0xE0
    states = data[1:, 3] & 0xE0
    report["d30_opposed_both"] = int((triplet & np.isin(states, [0x40, 0xA0])).sum())
    report["d30_aligned_both"] = int((triplet & np.isin(states, [0, 0xE0])).sum())
    report["d22_opposed_d23"] = int(
        (((change[:, 2] & 0xC0) == 0xC0) & np.isin(data[1:, 2] & 0xC0, [0x40, 0x80])).sum()
    )
    # Bin forward inputs and corresponding return outputs at each RTL rise.
    # Held TX words continue to load the pull-downs through stalls and compute.
    f_rise = (valid[1:] & ~valid[:-1]).astype(np.uint8)
    f_rise[launch] += BITS[rise].sum(axis=1, dtype=np.uint8)
    f_high = np.repeat(BITS[data].sum(axis=1, dtype=np.uint8), np.diff(np.r_[0, launch, clocks]))
    f_high += valid[1:]
    r_rise, r_high = BITS[diff & q[1:]], BITS[q[1:]]
    byte_rises = BITS[diff & q[1:] & 255]
    for period, high, times in [(40, 23.5, (23, 21, 19.5, 17)), (80, 43, (40, 43.5, 46.5, 50))]:

        def load(*args, period=period, high=high):
            return auxiliary(f_rise, r_rise, f_high, r_high, period, high, *args)

        u17 = {}
        for nf, nh in ((100, 1), (50, 1), (100, 2)):
            peak = response(byte_rises, period, nf, nh)
            if check_spice:
                peak["spice_mV"] = spice.check(byte_rises, period, nf, nh, peak)
            u17[f"{nf}nF_{nh}nH"] = peak
        report[f"{1000 / period:g}_MHz"] = {
            "simulated_ms": clocks * period / 1e6,
            "d_edges_near_clock_fall": near_clock(rise, fall, period, high, times, link),
            "aux_nominal": load(3.3, 33, 1),
            "aux_high": load(3.3495, 49.5, 0.99),
            "u17_sensitivity": u17,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, nargs="?", help="otherwise run the public full-bank stress")
    parser.add_argument("--link", type=Path, help="optional carrier timing study with arrival.csv for each clock rate")
    parser.add_argument("--spice", action="store_true", help="cross-check U17 peaks with ngspice")
    args = parser.parse_args()
    calls = capture(args.capture) if args.capture else stress()
    with TemporaryDirectory() as temp:
        pins, counts = replay(build(Path(temp)), calls)
    report = measure(pins, physical(calls), args.link, args.spice)
    if not args.capture:
        require(
            report["tx_max_rising"] == 32
            and report["rx_max_flips_incl_controls"] == 9
            and report["valid_rise_vs_all_falling"]
            and report["d30_opposed_both"] == 1023
            and report["q0_q4_high_clocks"][1] == 9928,
            "stress coverage changed",
        )
        for rate, mv in (("25_MHz", 31.247), ("12.5_MHz", 25.536)):
            # Independent narrow-pulse ngspice check at the two limiting bursts.
            droop = report[rate]["u17_sensitivity"]["100nF_1nH"]["droop_mV"]
            require(abs(droop - mv) < 0.01, "U17 response changed")
    print(
        json.dumps(
            dict(
                projections=len(calls) if args.capture else 0,
                commands=counts,
                bad_crc_rejected=True,
                **report,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
