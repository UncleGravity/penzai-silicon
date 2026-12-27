"""Run one ngspice transient, keeping only the requested samples."""

import subprocess
import tempfile
from pathlib import Path

import numpy as np


def check(condition, message):
    if not condition:
        raise ValueError(message)


def simulate(deck, signals, step_us, stop_us, *, initial=False):
    currents = " ".join(s for s in signals.split() if s.startswith("@"))
    deck += f"""
.control
set wr_singlescale
save all {currents}
tran {step_us}u {stop_us}u 0 {step_us}u {"uic" if initial else ""}
wrdata trace {signals}
quit
.endc
.end
"""
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "model.cir").write_text(deck)
        result = subprocess.run(
            ["ngspice", "-n", "-b", "model.cir"],
            cwd=folder,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        trace = Path(folder, "trace")
        detail = f"{deck.splitlines()[0]}\n{result.stdout[-1600:]}"
        check(not result.returncode and trace.exists(), detail)
        data = np.loadtxt(trace, ndmin=2)
    check(
        data.shape[1] == len(signals.split()) + 1
        and len(data) > 1
        and np.isfinite(data).all()
        and abs(data[-1, 0] * 1e6 - stop_us) < 1e-4,
        detail,
    )
    return data.T
