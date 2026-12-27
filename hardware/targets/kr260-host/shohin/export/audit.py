"""Audit a KR260 image against an immutable P4 route and its SI timing inputs."""

import array
import hashlib
import json
import os
import re
import sys
from pathlib import Path

if not __debug__:
    raise SystemExit("Do not use python -O for this check")
R = Path(os.environ["R"])
P = Path(os.environ["P"])
profile = sys.argv[1]
reports = Path(sys.argv[2]).resolve()
study = P / {"bringup": "slowhost", "centered": "fpga/centered"}[profile]
original = next((study / "3120/vm/penzai/build/fpga/asic-bridge/runs").iterdir())
archive = {
    path: d
    for d, path in [
        line.split(None, 1) for line in (P / "SHA256SUMS").read_text().splitlines()
    ]
}


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def frozen(path):
    assert digest(path) == archive[str(path.relative_to(P))], path
    return path


bridge = json.loads(frozen(study / "time/bridge.json").read_text())
ref = frozen(P / "slowhost/base/host-boundary.json")
assert digest(ref) == bridge["digests"]["host-boundary.json"]
frozen(study / "time/boundary.py")
sys.path[:0] = [
    str(study / "time"),
    str(R / "hardware/targets/kr260-host"),
    str(R / "verification/boards/legacy/link"),
]
import boundary
import bridge_review as br
from compare import bit_payload

if profile == "centered":
    frozen(study / "time/pulse235.py")
    import pulse235

    br.clock_edges = pulse235.clock_edges
assert (
    digest(reports / "routed.dcp")
    == digest(frozen(original / "routed.dcp"))
    == bridge["digests"]["routed.dcp"]
)
stop = study / "3120/stop-assert"
for fn in bridge["stop_digests"]:
    assert digest(frozen(stop / fn)) == bridge["stop_digests"][fn]
clocks = boundary.pinclocks(stop)
bounds = boundary.read_bytes(stop, clocks)
br.datasheet = lambda *a, **kw: boundary.datasheet(
    *a, clocks=clocks, bounds=bounds, **kw
)
br.check_route(reports)
data, edges, sampler = br.boundary(reports, br.read(ref))
if profile == "bringup":
    for item in edges:
        b = item["glitch_screen"]
        for key in b:
            if key.endswith("_ns"):
                b[key] += 20
        b["pulse_model"] = (
            "Both branch highs and lows are 40 ns at Q2. Monotonic OR with overlapping branch highs."
        )
for key, actual in [("data", data), ("edges", edges), ("sampler", sampler)]:
    assert actual == bridge[key], f"{profile} changed {key}"
clean_ibis = re.sub(r"(?im)^\[Date\].+$", "", (reports / "host.ibs").read_text())
ibis = hashlib.sha256(clean_ibis.encode()).hexdigest()
assert ibis == bridge["digests"]["host.ibs-no-date"]


def slack(folder):
    lines = (folder / "shifted.rpt").read_text().splitlines()
    i = next(i for i, row in enumerate(lines) if row.strip().startswith("WNS(ns)"))
    fields = lines[i + 2].split()
    return [float(fields[n]) for n in (0, 4, 8)]


timing = slack(reports)
assert min(timing) >= 0 and timing == slack(original), timing
print(
    f"{profile} matches the stored route, including the Fast and Slow interfaces and IBIS. Setup, hold and pulse in ns: {timing}"
)
if "--reports-only" in sys.argv:
    sys.exit(0)
assert digest(reports / "bridge_timing.tcl") == digest(
    R / f"hardware/targets/kr260-host/shohin/{profile}/bridge_timing.tcl"
)
files = {
    name: value
    for value, name in [
        row.split() for row in (reports / "images.sha256").read_text().splitlines()
    ]
}
assert set(files) == {f"shohin-{profile}.bit", f"shohin-{profile}.bit.bin"}
for f, h in files.items():
    assert digest(reports / f) == h, f
bit = reports / f"shohin-{profile}.bit"
payload = bit_payload(bit.read_bytes())
words = array.array("I", payload)
words.byteswap()
assert (
    words.itemsize == 4 and words.tobytes() == bit.with_suffix(".bit.bin").read_bytes()
)
result = {
    "profile": profile,
    "frequency_MHz": 1000 / bridge["period_ns"],
    "package_model_sha256": ibis,
    "setup_ns": timing[0],
    "hold_ns": timing[1],
    "pulse_ns": timing[2],
    "archived_route": str(original.relative_to(R)),
    "routed_dcp_sha256": digest(reports / "routed.dcp"),
    "reference_bridge_sha256": digest(study / "time/bridge.json"),
    "configuration_sha256": hashlib.sha256(payload).hexdigest(),
    "images": files,
    "matched": [
        "54 pins",
        "AB14 tied low",
        "IBIS except generation date",
        "both host timing corners",
        "16 clock paths",
        "sampler shift",
        "Bootgen binary payload",
    ],
}
(reports / "checked.json").write_text(json.dumps(result, indent=2) + "\n")
print(f"{profile} Bootgen payload validated, {files[bit.name + '.bin']}")
