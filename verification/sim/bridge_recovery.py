"""Interrupt the powered KR260 bridge through its existing vector interface."""

import subprocess
from pathlib import Path

from verification.reference import fp32_matmul as m
from verification.reference import memory_transfer as wire


def extend_fixture(source, output):
    # Only extend vector dispatch in a build-local copy. Preserve the AXI,
    # MMCM, clock, package wiring, reset monitors and watchdog unchanged.
    text = source.read_text()
    anchor = 'if (op == "TX") begin'
    if text.count(anchor) != 1:
        raise ValueError(f"Unexpected bridge vector dispatcher in {source}")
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


def half_rate(source, output):
    """Run the 100 MHz bridge at divider 2 and check its 43/37 ns clock."""
    fixture = source.read_text()
    for old, new in [
        ("kr260_asic_bridge_top dut (", "kr260_asic_bridge_top #(.QUARTER_CYCLES(2)) dut ("),
        ("!= 17000", "!= 37000"),
        ("!= 23000", "!= 43000"),
        ("!= 111000", "!= 121000"),
        ("!= 139000", "!= 279000"),
        ("!= 299000", "!= 599000"),
        ("#500000000;", "#1000000000;"),  # Same 12,500-cycle watchdog at half rate.
        ("17 ns low", "37 ns low"),
        ("23 ns high", "43 ns high"),
        ("111 ns", "121 ns"),
    ]:
        if old not in fixture:
            raise ValueError(f"Unexpected bridge clock fixture, missing {old!r}")
        fixture = fixture.replace(old, new)
    target = output / ("slow_" + source.name)
    target.write_text(fixture)
    return target
