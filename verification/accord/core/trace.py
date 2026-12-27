# SPDX-License-Identifier: Apache-2.0
"""Associate each projection in a trace with exactly one measurement."""
from typing import NamedTuple

import numpy as np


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


def difference(name, a, b):
    if a.shape != b.shape or a.dtype != b.dtype:
        return f"{name}: {a.dtype}{a.shape} vs {b.dtype}{b.shape}"
    if not np.array_equal(a, b):
        ix = np.unravel_index(np.argmax(a != b), a.shape)
        return f"{name}[{','.join(str(i) for i in ix)}]: {a[ix].item()} vs {b[ix].item()}"
