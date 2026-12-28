# SPDX-License-Identifier: Apache-2.0
"""After make runtime, run uv run --locked --extra export python -m examples.check_capture."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np

from shohin import Model
from verification import accord


def main():
    with TemporaryDirectory(dir="build") as tmp:
        model, clean = Path(tmp) / "tone", Path(tmp) / "high"
        subprocess.run([sys.executable, "-m", "examples.tone", model], check=True, stdout=subprocess.DEVNULL)
        Model.load(model, backend="ref").run(model / "high.wav", capture=clean)
        report = accord.check(clean)
        print("Checked", ", ".join(report["checks"]))
        for name, reason in report["skipped"].items():
            print(f"Skipped {name} ({reason})")

        # Flip one transmitted bit in a copy. The recorded decision stays the same.
        changed = shutil.copytree(clean, Path(tmp) / "changed")
        with np.load(changed / "tensors.npz") as data:
            tensors = dict(data)
        tensors["tx0"][24] ^= 1
        np.savez(changed / "tensors.npz", **tensors)
        print("First difference", accord.diff(clean, changed)["differences"][0])
        try:
            accord.check(changed)
        except ValueError as error:
            if "CRC-32C" not in str(error):
                raise
            print("Rejected altered recording", error)
        else:
            raise AssertionError("Accord missed the corrupted frame")


if __name__ == "__main__":
    main()
