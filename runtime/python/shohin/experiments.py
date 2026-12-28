# SPDX-License-Identifier: Apache-2.0
"""Independent projection experiments. Only project() needs NumPy."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import subprocess
from typing import TYPE_CHECKING, Iterable

from .device import Device, NATIVE, worker, worker_hash

if TYPE_CHECKING:
    import numpy as np

FORMATS = ("q1", "q2", "sherry", "q4", "q8")


@dataclass(frozen=True)
class Matmul:
    """Logical X[M,K] @ W[N,K].T before the worker pads K."""

    m: int
    n: int
    k: int
    format: str = "q2"

    def __post_init__(self):
        for name in ("m", "n", "k"):
            value = getattr(self, name)
            if type(value) is not int or not 0 < value <= 131072:
                raise ValueError(f"{name} must be an integer in 1..131072")
        if self.format not in FORMATS:
            raise ValueError(f"format must be one of {', '.join(FORMATS)}")


@dataclass(frozen=True)
class Measurement:
    """One wait-first projection. execute_ms is worker wall time, including simulation."""

    m: int
    n: int
    k: int
    format: str
    backend: str
    worker_sha256: str
    layout_profile: int
    revision: int
    operands: str
    padded_k: int
    tile_k: int
    tile_n: int
    tiles: int
    sent: int
    received: int
    cycles: int | None
    execute_ms: float
    pack_ms: float | None = None
    eng_compute: int | None = None
    eng_wait: int | None = None
    sram_ops: int | None = None

    @property
    def stats(self) -> bool:
        return self.eng_compute is not None

    @property
    def wire_bytes(self) -> int:
        return self.sent + self.received

    @property
    def device_ms_at_25mhz(self) -> float | None:
        return None if self.cycles is None else self.cycles / 25_000

    def speedup_over(self, baseline: Measurement) -> float:
        """RTL cycle ratio for two workloads under matching measurement conditions."""
        if not self.cycles or not baseline.cycles:
            raise ValueError("Speedup requires RTL cycles for both measurements")
        for key in ("backend", "layout_profile", "revision", "operands", "worker_sha256", "stats"):
            if getattr(self, key) != getattr(baseline, key):
                raise ValueError(f"Incompatible measurements: different {key}")
        return baseline.cycles / self.cycles

    def to_dict(self) -> dict:
        """Self-contained JSON row. Clock conversion excludes host and bridge delays."""
        return dict(schema="shohin.matmul.v1", **asdict(self), wire_bytes=self.wire_bytes,
                    device_ms_at_25mhz=self.device_ms_at_25mhz,
                    **conditions(self.backend, stats=self.stats))


def conditions(backend, *, scope="projection", scales="unit", stats=False):
    """The default matches the model worker and the uninstrumented matmul batch."""
    return dict(scope=scope, scheduling="wait_first", scales=scales, stats=stats,
                return_path={"rtl": "always_ready", "ref": "reference", "chip": "bridge"}[backend])


@contextmanager
def batch(backend, *, profile=False):
    """Shared streaming session for Python and the JSON Lines CLI."""
    if profile and backend != "rtl":
        raise ValueError("Batch profiling requires the RTL backend")
    cmd = worker("shohin_bench", backend)
    digest = worker_hash(cmd[-1])
    args = [*cmd, "--backend", backend, "--batch"]
    if profile:
        args.append("--profile")
    with subprocess.Popen(args, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, start_new_session=True) as proc:
        def submit(job):
            print(job.m, job.n, job.k, job.format, file=proc.stdin, flush=True)
            reply = proc.stdout.readline()
            if not reply:
                raise RuntimeError(f"Native measurement failed for {job}")
            row = json.loads(reply)
            if (row["m"], row["n"], row["k"]) != (job.m, job.n, job.k):
                raise ValueError("Worker returned a different shape")
            if ("eng_compute" in row) != profile:
                raise ValueError("Worker returned unexpected profiling mode")
            row["cycles"] = row.pop("rtl_cycles")
            row["execute_ms"] = row.pop("wall_ms")
            return Measurement(**row, format=job.format, backend=backend,
                               worker_sha256=digest, operands="generated")
        yield submit
    if proc.returncode:
        raise RuntimeError(f"Batch worker exited {proc.returncode}")


def measure(jobs: Iterable[Matmul], *, backend="rtl", reuse=False, profile=False) -> list[Measurement]:
    """Measure generated unit-scale projections in request order using one worker.

    reuse=True shares one sample per distinct Matmul within this RTL batch.
    profile=True adds per-tile RTL statistics requests to measured traffic.
    The chip backend requires a prepared board and resets its endpoint.
    """
    if backend not in NATIVE:
        raise ValueError(f"Unsupported projection backend: {backend}")
    if reuse and backend != "rtl":
        raise ValueError("Reuse is only available for RTL projections")
    jobs = list(jobs)
    if any(not isinstance(job, Matmul) for job in jobs):
        raise TypeError("Expected an iterable of Matmul requests")
    if not jobs:
        return []
    with batch(backend, profile=profile) as submit:
        if reuse:
            unique = {job: submit(job) for job in dict.fromkeys(jobs)}
            return [unique[job] for job in jobs]
        return [submit(job) for job in jobs]


@dataclass(frozen=True, eq=False)
class Projection:
    output: np.ndarray
    measurement: Measurement


def project(x: np.ndarray, weights: np.ndarray, *, backend="rtl") -> Projection:
    """Run INT8 X[M,K] @ ternary INT8 weights[N,K].T and return INT32 sums with unit scales."""
    import numpy as np

    if not all(isinstance(a, np.ndarray) and a.ndim == 2 for a in (x, weights)):
        raise ValueError("Expected two matrices X[M,K] and weights[N,K]")
    with Device(backend) as device:
        y, stats, _, _ = device.project(x[None, :, :], weights)
        measurement = Measurement(m=x.shape[0], n=weights.shape[0], k=x.shape[1], format="q2",
                                  operands="supplied", backend=backend, **device.identity(), **stats)
    return Projection(y[0], measurement)
