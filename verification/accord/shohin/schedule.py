# SPDX-License-Identifier: Apache-2.0
"""Build and check Shohin schedules using the shared Lean proofs."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .. import OUT
from ..core.report import run

HERE = Path(__file__).resolve().parent
CORE = HERE.parent / "core"
LEAN = ["env", "LEAN_PATH=.", "lean", "-DwarningAsError=true"]


def prepare_schedule(folder=OUT):
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("Accumulation", "Projection", "Policy", "Schedule", "Chain"):
        source = CORE if name in ("Accumulation", "Projection") else HERE
        shutil.copyfile(source / f"{name}.lean", folder / f"{name}.lean")
    for name in ("Accumulation", "Projection", "Policy"):
        run(folder, name, [*LEAN, "-o", name + ".olean", name + ".lean"])


def schedule_command(*paths, allow_overlap=False):
    flags = ["--allow-overlap"] if allow_overlap else []
    return [*LEAN, "--run", "Schedule.lean", *flags, *paths]


def schedule(label, text, error=None, *, allow_overlap=False, folder=OUT):
    name = label + ".trace"
    (folder / name).write_text(text)
    return run(folder, label, schedule_command(name, allow_overlap=allow_overlap),
               code=1 if error else 0, expect=error or "overlapping uploads").stdout.strip()


def check_recording(trace):
    # A concurrent check must never replace this trace or its compiled proofs.
    with TemporaryDirectory(prefix="accord-") as tmp:
        folder = Path(tmp)
        prepare_schedule(folder)
        schedule("recorded", trace, folder=folder)
