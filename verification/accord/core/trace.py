# SPDX-License-Identifier: Apache-2.0
"""Associate each projection in a trace with exactly one measurement."""
from typing import NamedTuple


class Replay(NamedTuple):
    trace: str
    cycles: int
    sent: int
    received: int

    @property
    def wire_bytes(self):
        return self.sent + self.received


def projections(trace, measurements):
    if not trace.startswith("PROJECT "):
        raise ValueError("Expected a projection trace")
    parts = trace.split("PROJECT ")[1:]
    return [Replay("PROJECT " + part, *counts)
            for part, counts in zip(parts, measurements, strict=True)]
