"""Interrupt the powered Penzai fixture through its existing vector interface."""

import subprocess
from pathlib import Path

from model import fp32_matmul as m
from model import memory_transfer as wire


def extend_fixture(source, output):
    # Only extend vector dispatch in a build-local copy. Preserve Penzai's AXI,
    # MMCM, clock, package wiring, reset monitors and watchdog unchanged.
    text = source.read_text()
    anchor = 'if (op == "TX") begin'
    if text.count(anchor) != 1:
        raise ValueError(f"Unexpected Penzai vector dispatcher in {source}")
    inject = Path(__file__).with_suffix(".svh").read_text()
    target = output / source.name
    target.write_text(text.replace(anchor, inject + anchor))
    return target


def interrupted(smoke):
    def tx(words):
        return [("TX", word) for word in words]

    def status(code):
        body = bytes([code])
        return [("RX", b) for b in body + wire.crc32c(body).to_bytes(4, "little")]

    data = bytes(range(256)) * 2  # more than the 256-byte bridge RX FIFO
    write = tx(m.proto_request(m.OP_WRITE, 0, len(data))) + status(m.STATUS_ACCEPT)
    body = tx(wire.encode_write_data(data))
    stall = write + body + status(m.STATUS_DONE) + tx(m.proto_request(m.OP_READ, 0, len(data)))
    # Stop after launch acknowledgment, before the first WAIT. This sets up
    # all operands from scratch, including on the first job after an abort.
    wait = tx(m.proto_request(m.OP_WAIT))
    launch = smoke[: next(i for i in range(len(smoke)) if smoke[i : i + len(wait)] == wait)]
    return {"write": write + body[:16], "mac": launch, "scaler": launch, "stalled_read": stall}


def run(output, smoke):
    cases = []
    scenarios = interrupted(smoke)
    for op, failure in (("PG", "power_good"), ("LL", "clock_lock"), ("SR", "software_reset")):
        entries = []
        for index, prefix in enumerate(scenarios.values()):
            entries += prefix + [(op, index)] + smoke
        stimulus = output / f"{failure}.txt"
        stimulus.write_text("".join(f"{k} {v:08x}\n" for k, v in entries))
        log = output / f"{failure}.log"
        with log.open("w") as out:
            result = subprocess.run(
                ["vvp", "sim_build/sim.vvp", f"+vectors={stimulus}"],
                cwd=output,
                stdout=out,
                stderr=subprocess.STDOUT,
                check=False,
            )
        lines = log.read_text().splitlines()
        tx = sum(k == "TX" for k, _ in entries)
        rx = sum(k == "RX" for k, _ in entries)
        expected = [f"REARM {op} {i}" for i in range(len(scenarios))]
        complete = f"PASS powered Rev 3 bridge replay: {tx} TX words, {rx} RX bytes"
        if (
            result.returncode
            or complete not in lines
            or [s for s in lines if s.startswith("REARM ")] != expected
        ):
            raise RuntimeError(f"Failed powered bridge recovery in {log}\n" + "\n".join(lines[-8:]))
        print(f"{failure} during {', '.join(scenarios)}. {complete}")
        cases += [f"{failure}/{stage}" for stage in scenarios]
    return cases
