"""Apply one local, site-specific change list to its original routed stage."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from check32 import PHYSICAL
from finish32 import DETAIL, run_step, start


def apply(build, src, dest, sites):
    edits = sites.read_text()
    digest = hashlib.sha256((src / "chip_top.def").read_bytes()).hexdigest()
    if edits.splitlines()[0] != f"# source-def {digest}":
        raise ValueError("Routed DEF changed, regenerate the site list")
    cfg = json.loads((build / "resolved-config.json").read_text())
    if shutil.disk_usage(build).free < 40 * 1024**3:
        raise OSError("Less than 40 GiB free")
    dest.mkdir(parents=True)
    shutil.copy2(src / "chip_top.sdc", dest / "chip_top.sdc")
    tcl = start(cfg, src / "chip_top.odb") + [
        (PHYSICAL / "local.tcl").read_text(),
        edits,
        """global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose""",
        DETAIL,
    ]
    run_step(dest, "local", tcl, 6)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "source", "out", "sites"):
        p.add_argument("--" + name, type=Path, required=True)
    a = p.parse_args()
    apply(a.build.resolve(), a.source.resolve(), a.out.resolve(), a.sites.resolve())


if __name__ == "__main__":
    main()
