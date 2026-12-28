# SPDX-License-Identifier: Apache-2.0
"""Build the runtime observer and compare CPU and RTL captures."""
import fcntl
import subprocess
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

from .. import OUT
from ..core.quantization import quantize_k32
from ..core.report import run
from ..core.trace import projections

HERE = Path(__file__).resolve().parent
HOST = OUT / "host"


def build_host(controls=False):
    HOST.mkdir(parents=True, exist_ok=True)
    # Share the compiled simulator across checks, but serialize CMake writers.
    with (OUT / "host.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cache = HOST / "CMakeCache.txt"
        # A source move invalidates CMake's build tree, including its cached Verilator rules.
        fresh = cache.exists() and f"CMAKE_HOME_DIRECTORY:INTERNAL={HERE}" not in cache.read_text().splitlines()
        run(OUT, "configure", ["cmake", *(["--fresh"] if fresh else []), "-S", HERE, "-B", HOST,
                               "-DCMAKE_BUILD_TYPE=Release",
                               f"-DACCORD_CONTROLS={'ON' if controls else 'OFF'}"])
        run(OUT, "build", ["cmake", "--build", HOST, "--parallel", "3"])
    return HOST


def tensor_input(x):
    """FP32 input followed by the expected FP16 scales and INT8 codes."""
    scales, codes = quantize_k32(x)
    return x.astype("<f4", copy=False).tobytes() + scales.astype("<f2", copy=False).tobytes() + codes.tobytes()


def paired_calls(exe, mode, args, *, mismatch=False, value=None, tensors=None, raw_output=None):
    """Optionally fill a contiguous INT32 buffer with the checked RTL result."""
    if raw_output is not None and (len(args) != 4 or args[0] != "raw" or
                                   raw_output.shape != (1, args[3], args[1]) or raw_output.dtype != "<i4" or
                                   not raw_output.flags.c_contiguous or not raw_output.flags.writeable):
        raise ValueError("Expected a single raw projection and M × N INT32 output buffer")
    results = []
    for backend in ("cpu", "rtl"):
        readback = raw_output is not None and backend == "rtl"
        call_args = ("raw-out", *args[1:]) if readback else args
        cmd = [exe, mode, backend, *map(str, call_args)]
        proc = subprocess.run(cmd, check=False, input=tensors, capture_output=True, timeout=360 if tensors else 30)
        stdout = proc.stdout
        if readback:
            if proc.returncode:
                raise SystemExit(f"RTL readback failed: {proc.stderr.decode()}")
            # The last M × N words are binary, not part of the Lean trace.
            stdout, sums = stdout[:-raw_output.nbytes], stdout[-raw_output.nbytes:]
            if sums != tensors[-raw_output.nbytes:]:
                raise SystemExit("RTL INT32 readback differs from reference")
        stdout, stderr = stdout.decode(), proc.stderr.decode()
        if (proc.returncode != int(mismatch) or (mismatch and "wrong projection result" not in stderr)
                or (value is not None and f"value={value}" not in stderr.splitlines())):
            raise SystemExit(f"Unexpected result for {cmd}\n{stderr}")
        results.append((stdout, stderr))
    (cpu, _), (rtl, log) = results
    if not cpu or cpu != rtl or not log.startswith("rtl_cycles="):
        folder = Path(mkdtemp(dir=OUT, prefix="mismatch-"))
        for backend, (stdout, stderr) in zip(("cpu", "rtl"), results):
            (folder / f"{backend}.log").write_text(stdout + stderr)
        raise SystemExit(f"Check {folder}/*.log for {mode} {args}")

    def measurements():
        for line in log.splitlines():
            if line.startswith("rtl_cycles="):
                metrics = dict(field.split("=", 1) for field in line.split())
                yield tuple(int(metrics[k]) for k in ("rtl_cycles", "sent", "received"))

    calls = projections(cpu, measurements())
    if raw_output is not None:
        memoryview(raw_output).cast("B")[:] = sums
    return calls


def pair(*args, **kwargs):
    result, = paired_calls(*args, **kwargs)
    return result


def raw_projection(capture, x, w):
    if (x.ndim != 3 or x.shape[0] != 1 or x.dtype != np.int8 or w.ndim != 2 or
            x.shape[2] != w.shape[1] or not x.size or not w.size or
            w.dtype != np.int8 or np.any((w < -1) | (w > 1))):
        raise ValueError("Expected a single INT8 batch and ternary weights")
    m, k = x.shape[1:]
    n = w.shape[0]
    pad = -k % 64
    # With unit scales, the INT8 × ternary sums are exactly representable
    # in FP32. Check both transports against NumPy, then feed the actual
    # RTL result to the next host operation.
    expected = x.astype(np.int32) @ w.astype(np.int32).T
    y = np.empty(expected.shape, dtype="<i4")
    data = (np.pad(w, ((0, 0), (0, pad))).tobytes() +
            np.pad(x[0], ((0, 0), (0, pad))).tobytes() + expected.astype("<i4", copy=False).tobytes())
    r = pair(capture, "seq", ("raw", n, k + pad, m), tensors=data, raw_output=y)
    return y, r
