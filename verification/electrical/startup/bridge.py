"""Run Penzai's pin test, then inject faults through its simulation harness."""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
TOP = "kr260_bridge_pins_tb"


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--penzai", type=Path, default=ROOT.parent / "penzai")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    dst = args.out.resolve()
    dst.mkdir(parents=True, exist_ok=True)
    host = ROOT / "hardware/targets/kr260-host/rtl"
    link = args.penzai.resolve() / "fpga/bridge"
    tb = args.penzai.resolve() / "tests" / (TOP + ".sv")
    sources = [
        link / "kr260_asic_bridge_top.v",
        link / "axi_asic_bridge.sv",
        host / "kr260_sample_clock.sv",
        host / "stream_link_host.sv",
    ]
    flags = ["-DHOST_PHASE_SWEEP", "-DHOST_DELAYED_CLOCK", "-DHOST_DUTY_CLOCK"]
    marker = "    initial begin\n        #500000000;"
    assert tb.read_text().count(marker) == 1
    sweep = dst / "faults.sv"
    sweep.write_text(tb.read_text().split(marker)[0] + (HERE / "faults.svh").read_text())
    for name, test in [("pins", tb), ("faults", sweep)]:
        binary = dst / (name + ".vvp")
        with (dst / (name + ".log")).open("w") as log:
            subprocess.run(
                ["iverilog", "-g2012", "-s", TOP, *flags, "-o", binary, test, *sources],
                check=True,
                cwd=dst,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            subprocess.run(["vvp", binary], check=True, cwd=dst, stdout=log, stderr=subprocess.STDOUT)
    pins = (dst / "pins.log").read_text()
    assert pins.count("PASS startup loss stage") == 5 and "PASS KR260 startup" in pins
    text = (dst / "faults.log").read_text()
    cases = [list(map(int, x.split()[1:])) for x in text.splitlines() if x.startswith("CASE ")]
    assert len(cases) == len({tuple(x[:3]) for x in cases}) == 200 and "PASS " in text
    for kind, phase, width, caught, delay in cases:
        sample = (5000 - phase) % 10000
        assert caught == (sample < width) and delay == (sample + 10000 if caught else 0)
    inputs = [tb, *sources, HERE / "faults.svh", Path(shutil.which("iverilog")), Path(shutil.which("vvp"))]
    out = {
        "events": len(cases),
        "captured": sum(row[3] for row in cases),
        "unsampled_by_width_ps": {
            str(p): sum(row[2] == p and row[3] == 0 for row in cases) for p in sorted({x[2] for x in cases})
        },
        "max_revoke_ps": max(x[4] for x in cases),
        "sha256": {str(p): digest(p) for p in inputs},
    }
    (dst / "bridge.json").write_text(json.dumps(out, indent=2) + "\n")
    print(text.split("PASS ")[-1].splitlines()[0])


if __name__ == "__main__":
    main()
