#!/usr/bin/env python3
"""Stage a KR260 bench image that replays CRC-protected Profile-2 Rev 3 vectors."""

import argparse
import json
from pathlib import Path
import sys

import duty
import prototype

ROOT = prototype.ROOT
sys.path.insert(0, str(ROOT))
from verification.reference import fp32_matmul as m2
from verification.reference import memory_transfer as wire


def vectors():
    """Each TX entry is one word. Each RX entry is one exact expected byte."""
    stream = []

    def tx(words):
        stream.extend(("TX", word) for word in words)

    def rx(payload):
        protected = payload + wire.crc32c(payload).to_bytes(4, "little")
        stream.extend(("RX", byte) for byte in protected)

    def command(op, address=0, length=0):
        tx(m2.proto_request(op, address, length))
        rx(bytes([m2.STATUS_ACCEPT]))

    def write(address, payload):
        command(m2.OP_WRITE, address, len(payload))
        tx(wire.encode_write_data(payload))
        rx(bytes([m2.STATUS_DONE]))

    def read(address, expected):
        command(m2.OP_READ, address, len(expected))
        rx(expected)

    def run_and_wait(desc):
        command(m2.OP_RUN, length=32)
        tx(desc.encode_with_crc())
        rx(bytes([m2.STATUS_DONE]))
        command(m2.OP_WAIT)
        rx(bytes([m2.STATUS_DONE]))

    command(m2.OP_INFO)
    rx(wire.words_to_bytes(m2.v3_info_words()))

    # Distinct signatures at both ends of every 4 KiB bank.
    probes = [(address, wire.words_to_bytes([0x95c3ac67 ^ (address * 2654435761 & 0xffffffff)]))
              for bank in range(4) for address in (bank * 4096, bank * 4096 + 4092)]
    for address, payload in probes:
        write(address, payload)
    for address, payload in reversed(probes):
        read(address, payload)

    # Profile-2 Rev 3 known-answer tile (Q2_0 and SHERRY34 into Bank-3 FP32).
    x = [3, -2, 7, -4] * 8
    w = [1, -1, 0, -1] * 8
    sx, sw = 0x3800, 0x3400  # 0.5 and 0.25 FP16
    write(m2.X_BASE, m2.pack_inputs_int8([x]))
    write(m2.SW_BASE, wire.words_to_bytes([sw]))
    write(m2.SX_BASE, wire.words_to_bytes([sx]))

    for wfmt, flip in ((m2.WFORMAT_Q2_0, False), (m2.WFORMAT_SHERRY34, True)):
        row = [-v for v in w] if flip else w
        w_bytes = m2.pack_weights([[v] for v in row], wfmt)
        write(m2.BANK0_BASE, w_bytes)
        desc = m2.FP32Descriptor(m=1, n=1, k=32, first=True, wformat=wfmt, wscale_group=m2.WSCALE_K32, wbank=0)
        dot = sum(a * b for a, b in zip(x, row))
        expected_fp32 = m2.update_fp32(0, dot, sx, sw)
        run_and_wait(desc)
        read(m2.Y_BASE, wire.words_to_bytes([expected_fp32]))
    return stream


def rom(stream):
    width = len(stream).bit_length()
    rows = [f"module matrix_smoke_rom(input wire [{width-1}:0] address, output reg [33:0] beat);",
            "    always @* case (address)"]
    for i, (direction, value) in enumerate(stream):
        opcode = int(direction == "RX")
        rows.append(f"        {width}'d{i}: beat = {{2'd{opcode}, 32'h{value:08x}}};")
    rows += ["        default: beat = {2'd2, 32'd0};", "    endcase", "endmodule", ""]
    return "\n".join(rows)


def player(stream):
    source = (ROOT / "hardware/targets/kr260-host/rtl/matrix_smoke_player.sv").read_text()
    return prototype.replace_once(source, "parameter integer PC_BITS = 16",
                                  f"parameter integer PC_BITS = {len(stream).bit_length()}") + rom(stream)


def stage(directory):
    duty.stage(directory)
    target = directory / "input"
    top = target / "kr260_link_test_top.sv"
    top.write_text(prototype.replace_once(top.read_text(), "link_test_engine engine (",
                                          "matrix_smoke_player engine ("))
    stream = vectors()
    (target / "link_test_engine.sv").write_text(player(stream))
    manifest_path = target / "prepare-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for name in ["hardware/targets/kr260-host/rtl/matrix_smoke_player.sv", "hardware/targets/kr260-host/matrix_smoke.py",
                 "verification/reference/fp32_matmul.py", "verification/reference/memory_transfer.py"]:
        source = ROOT / name
        snapshot = directory / "source" / name
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_bytes(source.read_bytes())
        manifest["sources"][name] = prototype.sha(snapshot)
        manifest["source_snapshots"][name] = str(snapshot)
    manifest.update(profile="profile2-rev3-matrix-25mhz", vector_beats=len(stream),
                    response_bytes=sum(direction == "RX" for direction, _ in stream),
                    scope="V3 Profile-2 Rev 3 INFO, SRAM bank boundaries, Q2_0 and SHERRY34 FP32 known answers")
    manifest["generated"] = {name: prototype.sha(target / name) for name in manifest["generated"]}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    (directory / "vectors.json").write_text(json.dumps(stream) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    stage(parser.parse_args().directory.resolve())
