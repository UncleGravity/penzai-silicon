"""Bind each frozen P4 host profile to its exact routed checkpoint."""

import csv
import hashlib
import json
import os
import shutil
from pathlib import Path

if not __debug__:
    raise SystemExit("Do not use python -O for this check")
R, P, W = (Path(os.environ[k]) for k in ("R", "P", "W"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


archive = {
    path: d
    for d, path in [
        line.split(None, 1) for line in (P / "SHA256SUMS").read_text().splitlines()
    ]
}
receipts = {}
for profile, dirname in [("bringup", "slowhost"), ("centered", "fpga/centered")]:
    (run,) = (P / dirname / "3120/vm/penzai/build/fpga/asic-bridge/runs").iterdir()
    staged = (W / profile / "penzai/fpga/build").resolve()
    inputs = {
        path: d
        for d, path in [
            line.split(None, 1)
            for line in (
                R / "hardware/targets/kr260-host/shohin" / profile / "sources.sha256"
            )
            .read_text()
            .splitlines()
        ]
    }
    for p, d in inputs.items():
        assert sha(W / profile / p) == d, p
    for f in ["routed.dcp", "source_files.tsv", "manifest.tsv"]:
        assert sha(run / f) == archive[str((run / f).relative_to(P))], f
    manifest = dict(
        list(
            csv.reader((run / "manifest.tsv").read_text().splitlines(), delimiter="\t")
        )[1:]
    )
    assert (
        manifest["target"],
        manifest["variant"],
        manifest["status"],
        manifest["build_intent"],
    ) == ("asic-bridge", "f100", "vivado_pass", "route-only")
    assert manifest["source_sha256"] == sha(run / "source_files.tsv")
    routed = dict(
        list(
            csv.reader(
                (run / "source_files.tsv").read_text().splitlines(), delimiter="\t"
            )
        )[1:]
    )
    assert len(routed) == 11
    for path, d in routed.items():
        file = (staged / path).resolve()
        assert d == sha(file) == inputs[str(file.relative_to(W / profile))]
    print(profile, sha(run / "routed.dcp"), sha(run / "source_files.tsv"))
    d = W / "vm" / profile
    d.mkdir(exist_ok=True)
    shutil.copy(run / "routed.dcp", d)
    shutil.copy(staged / "../bridge/bridge_timing.tcl", d)
    (d / "bit.bif").write_text(
        "all:\n{\n    [destination_device = pl] shohin-" + profile + ".bit\n}\n"
    )
    receipts[profile] = {
        "dcp_sha256": sha(run / "routed.dcp"),
        "source_sha256": sha(run / "source_files.tsv"),
        "archive": str(run.relative_to(R)),
        "timing_tcl_sha256": sha(d / "bridge_timing.tcl"),
    }
(W / "sources.json").write_text(json.dumps(receipts, indent=2) + "\n")
