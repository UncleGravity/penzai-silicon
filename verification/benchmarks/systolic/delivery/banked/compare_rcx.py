# SPDX-License-Identifier: Apache-2.0
"""Prove the two fills have identical extracted signal parasitics and STA results."""

import hashlib
import json
import re
import sys
from pathlib import Path


def spef(path):
    hdr, body = path.read_bytes().split(b"*PORTS", 1)
    pre, table = hdr.split(b"*NAME_MAP")
    names = dict(re.findall(rb"(?m)^\*(\d+) (\S+)$", table))
    # Filler-only instances change the name indices even on untouched signals.
    data = re.sub(rb"\*(\d+)", lambda m: names[m[1]], body)
    assert b"FILLER_" not in data
    h = hashlib.sha256(re.sub(rb"(?m)^\*DATE.+\n", b"", pre))
    h.update(data)
    return {"nets": body.count(b"*D_NET"), "sha256": h.hexdigest()}


def capture(src):
    root = src / "signoff"
    native = (root / "native-checks.log").read_text()
    for rail in ("VDD", "VSS", "DVDD", "DVSS"):
        assert f"All shapes on net {rail} are connected." in native
    j = json.loads((root / "signoff-report.json").read_text())
    assert j["all_signoff_pass"] and len(j["corners"]) == 9
    print(
        src,
        j["native"],
        j["all_signoff_pass"],
        min(c["setup_slack_ns"] for c in j["corners"]),
        min(c["hold_slack_ns"] for c in j["corners"]),
    )
    return {
        "sha256": hashlib.sha256((src / "chip_top.def").read_bytes()).hexdigest(),
        "spef": {k: spef(root / "spef" / f"{k}.spef") for k in ("min", "nom", "max")},
        "native": j["native"],
        "corners": j["corners"],
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    src, out = map(Path, sys.argv[1:])
    a, b = map(capture, [src, out])
    rpt = json.loads((out / "refill.json").read_text())
    assert a["sha256"] == rpt["mixed"]["def_sha256"] and b["sha256"] == rpt["small"]["def_sha256"]
    for key in ("spef", "native", "corners"):
        assert a[key] == b[key], key
    print("Identical RC and corner reports", a["spef"])
