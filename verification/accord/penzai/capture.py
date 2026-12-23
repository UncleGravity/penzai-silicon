# SPDX-License-Identifier: Apache-2.0
"""Build the Penzai observer and compare CPU and RTL captures."""
import os
from pathlib import Path
import subprocess

from .. import OUT, ROOT
from ..core.quantization import quantize_k32
from ..core.report import run
from ..core.trace import projections

HERE = Path(__file__).resolve().parent
PENZAI = Path(os.environ.get("PENZAI", ROOT.parent / "penzai")).resolve()
HOST = OUT / "host"


def build_host(controls=False):
    if not (PENZAI / "runtime/core/asic_tiler.cpp").is_file():
        raise SystemExit(f"Set PENZAI to the companion checkout. No ASIC tiler in {PENZAI}")
    HOST.mkdir(parents=True, exist_ok=True)
    cache = HOST / "CMakeCache.txt"
    # A source move invalidates CMake's build tree, including its cached Verilator rules.
    fresh = cache.exists() and f"CMAKE_HOME_DIRECTORY:INTERNAL={HERE}" not in cache.read_text().splitlines()
    run(OUT, "configure", ["cmake", *(["--fresh"] if fresh else []), "-S", HERE, "-B", HOST,
                           f"-DPENZAI={PENZAI}", f"-DPENZAI_WAFERSPACE_DIR={ROOT}",
                           f"-DACCORD_CONTROLS={'ON' if controls else 'OFF'}"])
    run(OUT, "build", ["cmake", "--build", HOST, "--parallel", "3"])
    return HOST


def tensor_input(x):
    """FP32 input followed by the expected FP16 scales and INT8 codes."""
    scales, codes = quantize_k32(x)
    return x.astype("<f4", copy=False).tobytes() + scales.astype("<f2", copy=False).tobytes() + codes.tobytes()


def paired_calls(exe, mode, args, *, mismatch=False, value=None, tensors=None):
    results = []
    for backend in ("cpu", "rtl"):
        cmd = [exe, mode, backend, *map(str, args)]
        proc = subprocess.run(cmd, input=tensors, capture_output=True, timeout=360 if tensors else 30)
        stdout, stderr = proc.stdout.decode(), proc.stderr.decode()
        if (proc.returncode != int(mismatch) or (mismatch and "wrong projection result" not in stderr)
                or (value is not None and f"value={value}" not in stderr.splitlines())):
            raise SystemExit(f"Unexpected result for {cmd}\n{stderr}")
        results.append((stdout, stderr))
    (cpu, _), (rtl, log) = results
    if not cpu or cpu != rtl or not log.startswith("rtl_cycles="):
        for backend, (stdout, stderr) in zip(("cpu", "rtl"), results):
            (OUT / f"last-{backend}.log").write_text(stdout + stderr)
        raise SystemExit(f"Check {OUT}/last-*.log for {mode} {args}")

    def measurements():
        for line in log.splitlines():
            if line.startswith("rtl_cycles="):
                metrics = dict(field.split("=", 1) for field in line.split())
                yield tuple(int(metrics[k]) for k in ("rtl_cycles", "sent", "received"))

    return projections(cpu, measurements())


def pair(*args, **kwargs):
    result, = paired_calls(*args, **kwargs)
    return result
