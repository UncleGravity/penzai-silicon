# SPDX-License-Identifier: Apache-2.0
"""Independent V3 capture fixtures. No runtime build or private inputs required."""
from concurrent.futures import ThreadPoolExecutor
from struct import pack
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from verification.reference.memory_transfer import crc32c
from ..recording import differences
from ..shohin import schedule, wire


def frame(data):
    return data + pack("<I", crc32c(data))


def tile(*, wrong_weight=False, wait=True, value=3):
    # 1×1×1, with the other 63 input columns zero-padded. Every response
    # has a valid CRC, even in the deliberately broken test cases.
    weights = pack("<I", 0x55555554 if wrong_weight else 0x55555556) + b"\x55" * 252
    tx = rx = b""
    for addr, data in ((0, weights), (8192, b"\3" + bytes(63)), (10752, b"\0<\0<"),
                       (10240, b"\0<\0\0"), (0, pack("<8I", 0x304, 0x400101, 0, 0, 0, 0, 0, 0))):
        op = 0x4D030300 if len(data) == 32 else 0x4D030200
        tx += frame(pack("<3I", op, addr, len(data))) + frame(data)
        rx += frame(b"\0") + frame(b"\1")
    if wait:
        tx += frame(pack("<3I", 0x4D030500, 0, 0))
        rx += frame(b"\0") + frame(b"\1")
    tx += frame(pack("<3I", 0x4D030100, 12288, 4))
    rx += frame(b"\0") + frame(pack("<f", value))
    return tx, rx


def check(tx, rx):
    x = np.array([[[3]]], np.int8)
    stats = dict(tile_k=128, padded_k=64, tile_n=64, tiles=1, sent=len(tx), received=len(rx))
    return wire.check(x, np.ones((1, 1), np.int8), x.astype(np.int32), tx, rx, stats)


class Offline(unittest.TestCase):
    def test_frames(self):
        tx, rx = tile()
        self.assertIn("WAIT\nREAD 12288 4 0 0", check(tx, rx))
        with self.assertRaisesRegex(ValueError, "CRC"):
            check(tx[:24] + b"\0" + tx[25:], rx)
        with self.assertRaisesRegex(ValueError, "operand"):
            check(*tile(wrong_weight=True))
        with self.assertRaisesRegex(ValueError, "WAIT"):
            check(*tile(wait=False))
        with self.assertRaisesRegex(ValueError, "readback"):
            check(*tile(value=4))
        with self.assertRaisesRegex(ValueError, "trailing"):
            check(tx, rx + b"\0")

    def test_concurrent_recordings(self):
        # Make both checks finish writing before either Lean reader opens its trace.
        ready = Barrier(2)
        seen = {}

        def read(folder, label, args, **kwargs):
            if label == "recorded":
                ready.wait(timeout=5)
                seen[folder] = (folder / args[-1]).read_text()
            return SimpleNamespace(stdout="")

        with patch.object(schedule, "run", read), ThreadPoolExecutor(2) as pool:
            list(pool.map(schedule.check_recording, ["first", "second"]))
        self.assertCountEqual(seen.values(), ["first", "second"])
        self.assertFalse(any(folder.exists() for folder in seen))

    def test_diff(self):
        def capture(scale):
            return SimpleNamespace(bench=False, calls=[dict(name="layer", cycles=scale)],
                                   meta=dict(model_sha256="A", input_sha256="B", result={}),
                                   outputs={"action"},
                                   tensors={k: np.zeros((1, 2, 3), np.int8)
                                            for k in ("waveform", "action", "x0", "tx0", "y0", "rx0")})
        a, b = capture(0), capture(100)
        self.assertFalse(list(differences(a, b)))
        b.tensors["x0"][0, 1, 2] = 1
        b.tensors["y0"][0, 0, 1] = -1
        self.assertEqual(list(differences(a, b)), ["layer codes[0,1,2]: 0 vs 1", "layer sums[0,0,1]: 0 vs -1"])
