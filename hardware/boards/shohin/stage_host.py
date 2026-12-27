"""Prepare only the source files used by the two routed Shohin bridges."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
HOST = "penzai-silicon/hardware/targets/kr260-host/rtl/stream_link_host.sv"
TOP = "penzai/fpga/bridge/kr260_asic_bridge_top.v"
PROFILES = ROOT / "hardware/targets/kr260-host/shohin"


def profile_inputs(profile):
    """Map the original Vivado paths to verified files in this checkout."""
    sources = PROFILES / profile
    files = {}
    for line in (sources / "sources.sha256").read_text().splitlines():
        digest, path = line.split()
        name = Path(path).name
        src = sources / name
        if not src.is_file():
            src = PROFILES / "common" / name
        if hashlib.sha256(src.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected {profile} bridge source: {src}")
        files[path] = src
    return files


def stage(out, profile):
    """Reuse a stage only if it still matches the selected profile."""
    files = [(src, out / path) for path, src in profile_inputs(profile).items()]
    if out.exists():
        for src, target in files:
            if not target.is_file() or target.read_bytes() != src.read_bytes():
                raise ValueError(f"{target} differs from {profile}. Choose a fresh --out.")
        print(f"Verified {profile} sources in {out}")
        return
    out.mkdir(parents=True)
    for src, target in files:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, target)
    (out / "README.md").write_text(
        f"# Shohin {profile} bridge\n\n"
        "Offline FPGA sources only. Keep R80 fitted on D14. With power off verify "
        "J7.11 isolation from J1.26. Any comment about removing R80 in the "
        "reviewed inputs refers to an older board.\n"
    )
    print(f"Staged {profile} bridge sources in {out}. No device access.")


def check(out, bringup):
    """Run just the pin fixture. The powered gate replay is a separate check."""
    host = (out / HOST).parent
    bridge = (out / TOP).parent
    fixture = out / "penzai/tests/kr260_bridge_pins_tb.sv"
    with tempfile.TemporaryDirectory() as work:
        binary = Path(work) / "pins.vvp"
        if bringup:
            sys.path.insert(0, str(ROOT))
            from verification.sim.bridge_recovery import half_rate

            fixture = half_rate(fixture, Path(work))
        subprocess.run([
            "iverilog", "-g2012", "-s", "kr260_bridge_pins_tb", "-DHOST_PHASE_SWEEP",
            "-DHOST_DELAYED_CLOCK", "-DHOST_DUTY_CLOCK", "-o", binary, fixture,
            out / TOP, bridge / "axi_asic_bridge.sv", host / "kr260_sample_clock.sv", out / HOST,
        ], check=True)
        subprocess.run(["vvp", binary], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("bringup", "centered"), default="bringup")
    parser.add_argument("--check", action="store_true", help="Run the Icarus pin simulation")
    parser.add_argument("--out", type=Path, help="New or matching stage directory")
    args = parser.parse_args()
    directory = args.out or ROOT / "build/fpga/shohin" / args.profile
    stage(directory, args.profile)
    if args.check:
        check(directory, args.profile == "bringup")
