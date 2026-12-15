# SPDX-License-Identifier: Apache-2.0
"""Run PDK seal, dummy fill and density on a disposable copy of a GF180 streamout."""

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory


def check(config, src, report):
    cfg = json.loads(config.read_text())
    assert cfg["PDK"] == "gf180mcuD" and cfg["KLAYOUT_DENSITY_DEFINES"]["decks"] == "density"
    if report.exists():
        raise FileExistsError(report)
    _, _, width, height = cfg["DIE_AREA"]
    with TemporaryDirectory(dir=report.parent) as tmp:

        def klayout(script, **parameters):
            args = ["klayout", "-b", "-zz", "-r", cfg[script]]
            for key, value in parameters.items():
                args += ["-rd", f"{key}={value}"]
            job = subprocess.run(
                args,
                check=False,
                cwd=tmp,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            print(job.stdout, end="")
            job.check_returncode()
            return job.stdout

        sealed, filled = Path(tmp) / "sealed.gds", Path(tmp) / "filled.gds"
        cmd = [sys.executable, cfg["KLAYOUT_SEALRING_SCRIPT"], "--input", src, "--output", sealed]
        cmd += ["--die-width", str(width), "--die-height", str(height)]
        subprocess.run(cmd, check=True, cwd=tmp)
        klayout(
            "KLAYOUT_FILLER_SCRIPT",
            input=sealed,
            output=filled,
            **cfg["KLAYOUT_FILLER_DEFINES"],
            threads=2,
        )
        opts = {**cfg["KLAYOUT_DENSITY_DEFINES"], "workers": 1, "threads": 2}
        log = klayout(
            "KLAYOUT_DENSITY_RUNSET",
            input=filled,
            report=report,
            topcell=cfg["DESIGN_NAME"],
            **opts,
        )
    # Global density categories appear in the XML only when they fail.
    rules = ("DCF.1a", "DCF.1b", "DCF.1d", "PL.8", "M1.4", "M2.4", "M3.4", "M4.4", "M5.4", "MT.3")
    assert all(f"Executing rule {name}" in log for name in rules)
    root = ET.parse(report)
    assert root.findtext("./top-cell") == cfg["DESIGN_NAME"]
    assert "DCF.1a" in [c.findtext("name") for c in root.findall("./categories/category")]
    assert not root.findall("./items/item") and "DRC RESULT: SUCCESS" in log, report


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    check(*(Path(p).resolve() for p in sys.argv[1:]))
