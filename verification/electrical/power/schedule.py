# SPDX-License-Identifier: Apache-2.0
"""Replay the selected rail cases using one disposable, hash-checked solver tree."""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from screen import HERE, ROOT, SCHEDULE, SMOKE, STUDIES, cases, evidence, index

LAYOUT = STUDIES / "shohin-p4-2026-12-15"
RAILS = STUDIES / "shohin-lab-rails-2026-12-15"
ARCHIVES = {
    LAYOUT: "e9cbea309ed04f07468dc515e16dcd6380537cae729132150e3e106f7aaf5459",
    RAILS: "9ee9e94d29ec38c5951e5dff832417764cf1e253ac0ad5252b4bd150a3ce7616",
    SCHEDULE: "5f3ddd57bee061fb1b69c544e9ad5fa1b91b094699c010854356bbf4370d5e0a",
}


def verify(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Study digest mismatch at {path}")


def inputs():
    if sys.version_info < (3, 14) or not __debug__ or os.getenv("PYTHONOPTIMIZE"):
        raise SystemExit("Use Python 3.14 with assertions enabled in the physical shell")
    pdk = Path(os.environ.get("PDK_ROOT", ROOT / "artifacts/pdk-18519922")).resolve()
    if not (pdk / "gf180mcuD").is_dir() or not shutil.which("openroad"):
        raise SystemExit("Use the physical shell and PDK_ROOT with gf180mcuD")
    for folder, digest in ARCHIVES.items():
        print("Checking", folder)
        manifest = folder / "SHA256SUMS"
        if not manifest.is_file():
            raise SystemExit(f"Missing {manifest}. Set POWER_STUDIES to the private studies directory.")
        verify(manifest, digest)
        for line in manifest.read_text().splitlines():
            sha, name = line.split(maxsplit=1)
            verify(folder / name, sha)
    return pdk


def space(work, reserve=50):
    if shutil.disk_usage(work).free < reserve * 2**30:
        raise SystemExit(f"Need {reserve} GiB free on {work}. Set POWER_SCRATCH to a larger volume.")


def replay(work, pdk, expected, smoke):
    space(work, 62)
    print("Temporary replay directory", work)
    x = work / "work"
    solver = x / "replay/restored/solver"
    build = x / "penzai-silicon/build/asic/shohin"
    env = os.environ.copy()
    for k in ("TIMING", "RPAD", "PYTHONPATH", "POWER_OUT", "POWER_LAYOUT", "POWER_BUILD",
              "POWER_INPUTS", "SOCKET_MESH", "TRANSFER", "STUDY", "MODE", "SLOW_MODE", "SCHED_FOLDER"):
        env.pop(k, None)
    env.update(R=ROOT, J=SCHEDULE, D=RAILS, P=LAYOUT, L=work, X=x, B=x / "replay",
               C=x / "penzai-silicon", O=build / "candidate", A=solver.parent,
               S=solver, H=solver.parent / "host", PADROOT=RAILS / "inputs",
               RINGROOT=RAILS / "thermal", LAYER_MESH=work / "mesh", PDK_ROOT=pdk,
               OMP_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               PYTHONDONTWRITEBYTECODE="1")
    capture = work / "capture"
    gates = dict(env, OPENROAD_EXE=shutil.which("openroad"),
                 POWER_BUILD=build, POWER_LAYOUT=build / "candidate",
                 POWER_OUT=solver / "data/normal",
                 PYTHONPATH=capture / "src/verification/electrical/power")

    def run(*args, environment=gates):
        space(work)
        subprocess.run(args, cwd=work, env=environment, check=True)

    run("bash", HERE / "prepare.sh", "max11", "min11", *([] if smoke else ["max"]), environment=env)
    py = [sys.executable, "-Bu"]
    tags = ["fullserial"] if smoke else ["fullserial", "full0"]
    run(*py, SCHEDULE / "gates/check.py", capture, *tags)
    run(*py, SCHEDULE / "gates/pins.py", capture, *tags)
    run(*py, "census.py", *tags)
    run(*py, "timing.py")

    def export(key):
        run(*py, "export.py", ":".join(map(str, key)))

    def solve(key):
        run(*py, "replay.py", ":".join(map(str, key)), environment=env)
        margin = evidence(work, key, expected[key])
        print(f"Reproduced {key} rail margin {margin:+.3f} mV")

    keys = list(SMOKE)
    if not smoke:
        keys.extend(k for k in expected if k not in SMOKE)
    windows = dict.fromkeys((t, n, index(g)) for t, n, g in keys)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(export, windows))
        list(pool.map(solve, keys))
    print(f"Matched all {len(keys)} scheduling cases to 1 µV")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("smoke", "full"))
    mode = parser.parse_args().mode
    expected = cases()
    pdk = inputs()
    with tempfile.TemporaryDirectory(prefix="shohin-power-", dir=os.getenv("POWER_SCRATCH")) as tmp:
        replay(Path(tmp).resolve(), pdk, expected, mode == "smoke")
