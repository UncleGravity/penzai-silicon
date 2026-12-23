# SPDX-License-Identifier: Apache-2.0
"""Build and check Shohin schedules using the shared Lean proofs."""
import os
from pathlib import Path
import shutil

from .. import OUT
from ..core.report import run

HERE = Path(__file__).resolve().parent
CORE = HERE.parent / "core"
LEAN = ["lean", "-DwarningAsError=true"]


def prepare_schedule():
    os.environ["LEAN_PATH"] = "."
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("Accumulation", "Projection", "Policy", "Schedule", "Chain"):
        source = CORE if name in ("Accumulation", "Projection") else HERE
        shutil.copyfile(source / f"{name}.lean", OUT / f"{name}.lean")
    for name in ("Accumulation", "Projection", "Policy"):
        run(OUT, name, [*LEAN, "-o", name + ".olean", name + ".lean"])


def schedule_command(*paths, allow_overlap=False):
    flags = ["--allow-overlap"] if allow_overlap else []
    return [*LEAN, "--run", "Schedule.lean", *flags, *paths]


def schedule(label, text, error=None, *, allow_overlap=False):
    name = label + ".trace"
    (OUT / name).write_text(text)
    return run(OUT, label, schedule_command(name, allow_overlap=allow_overlap),
               code=1 if error else 0, expect=error or "overlapping uploads").stdout.strip()
