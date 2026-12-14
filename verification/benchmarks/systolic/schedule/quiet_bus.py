# SPDX-License-Identifier: Apache-2.0
"""Isolate H2C channel switching at the two guard Q8 write source endpoints."""

import argparse
import re
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import cycle_spice
import nonlinear
from core import digest, read, write


def held_low(text, channels):
    """Preserve all KU/KD sample times, all passive loads and the clock driver."""
    expected = {r["site"] for r in channels[:32]}
    touched = set()

    def freeze(m):
        pts = re.findall(r"(?m)^\+ ([\d.]+n) ([-+.\deE]+)", m[0])
        assert len(pts) == m[0].count("\n+") > 100 and pts[0][0] == "0.000n"
        out, n = re.subn(r"(?m)^(\+ [\d.]+n )[-+.\deE]+", lambda a: a[1] + pts[0][1], m[0])
        assert n == len(pts)
        return out

    def driver(m):
        site = int(m[1])
        if site not in expected:
            return m[0]
        assert site not in touched
        touched.add(site)
        body, count = re.subn(r"(?m)^Vk[ud] K[UD] GND PWL\([^)]+\)", freeze, m[0])
        assert count == 2
        return body

    fixed = re.sub(r"(?ms)^\.subckt wdriver(\d+) GND PIN\n.*?^\.ends wdriver\1$", driver, text)
    assert len(touched) == 32 and touched == expected and channels[32]["site"] not in touched
    return fixed


def suppress(d):
    p = read(d / "params.json")
    assert p["window"] == nonlinear.WRITE and p["capture"]["first_cycle_zero_based"] == 534
    ch = read(d / "channels.json")
    events = read(d / "events.json")
    for i, row in enumerate(ch[:32]):
        assert i == row["bit"] and [e[1] for e in row["pad_targets_ns"]] == ["rise", "fall", "rise"]
        row.update(held=0, pad_targets_ns=[], driver_commands_ns=[])
    inc = d / "inputs.inc"
    p["original_inputs_sha256"] = digest(inc)
    inc.write_text(held_low(inc.read_text(), ch))
    write(d / "channels.json", ch)
    write(d / "events.json", [e for e in events if e[1] >= 32])
    p["counterfactual"] = "H2C data held at initial low. Die currents unchanged, not an executable payload."
    for k in ("inputs.inc", "channels.json", "events.json"):
        p["files"][k] = digest(d / k)
    write(d / "params.json", p)


def run(endpoint, report=False):
    base = nonlinear.simulate

    def quiet(d, mode):
        suppress(d)
        base(d, mode)

    name = "quiet-" + endpoint
    with (
        patch.dict(cycle_spice.ENDPOINTS, {name: cycle_spice.ENDPOINTS[endpoint]}),
        patch.object(nonlinear, "simulate", quiet),
    ):
        cycle_spice.run(name, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", choices=("trim-min", "trim-max"))
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    run(args.endpoint, args.report)
