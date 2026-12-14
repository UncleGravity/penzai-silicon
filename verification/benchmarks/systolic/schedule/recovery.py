# SPDX-License-Identifier: Apache-2.0
"""Run the pipeline wire tests and interrupt transactions on both sides of the arbiter."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import regress
from regress import endpoint

m = endpoint.m


class TransferResets(endpoint.WireScript):
    def __init__(self):
        super().__init__()
        tile = m.FP32Descriptor(8, 32, 128, True, m.WFORMAT_Q8_0)
        self.write_mem(m.BANK0_BASE, b"\x01" * 4096)
        self.write_mem(m.BANK1_BASE, b"\x5a" * 4096)
        self.write_mem(m.X_BASE, b"\x01" * 1024)
        self.write_mem(m.SX_BASE, b"\x00\x3c" * 32)
        self.write_mem(m.SW_BASE, b"\x00\x3c" * 64)
        # Even with all writes deferred, a read can reset while both owners
        # have operations in flight. Keep the original simultaneous-reset check.
        for count in range(1, 9):
            self.launch_tile(tile)
            self.send_words(m.proto_request(m.OP_READ, m.BANK1_BASE, 4096))
            self.expect_rx(endpoint.status_frame(m.STATUS_ACCEPT) + b"\x5a" * count)
            self.reset()
            self.v3_info()
        # A malformed payload must still fault after backpressure.
        self.launch_tile(tile)
        self.send_words(m.proto_request(m.OP_WRITE, m.BANK1_BASE, 4096))
        self.expect_rx(endpoint.status_frame(m.STATUS_ACCEPT))
        payload = endpoint.wire.encode_write_data(bytes(4096))
        payload[-1] ^= 1
        self.send_words(payload)
        self.expect_rx(endpoint.status_frame(m.STATUS_BAD_CRC))
        self.reset()
        self.v3_info()
        # An already accepted write drains even if the job faults in flight.
        self.write_mem(m.SX_BASE, b"\x00\x7c\x00\x3c")
        self.launch_tile(tile)
        self.write_mem(m.BANK1_BASE, b"\x73" * 4096)
        self.wait_done(m.STATUS_COMPUTE_FAULT)
        self.reset()
        self.v3_info()
        self.read_mem(m.BANK1_BASE, b"\x73" * 4096)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", type=Path)
    p.add_argument("-j", "--jobs", type=int, default=1)
    args = p.parse_args()
    args.stage = args.stage.resolve()
    args.mode = "single"
    args.endpoint_only = True
    args.engine_only = False
    original = regress.restart

    def restart(exe, work):
        with patch.object(endpoint, "WireScript", TransferResets):
            original(exe, work)

    with TemporaryDirectory() as temp, patch.object(regress, "restart", restart):
        regress.run(args, Path(temp))
