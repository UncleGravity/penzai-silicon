# SPDX-License-Identifier: Apache-2.0
"""Refill an already routed Guard chip, preserving every non-capacitor site and route."""

import argparse
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

PROFILE = Path("hardware/targets/gf180-asic/profile2-fp32").resolve()
sys.path.insert(0, str(PROFILE))
from signoff import corner_libs, run_openroad

SCL = "gf180mcu_as_sc_mcu7t3v3__"
FILL = re.compile(
    r"    - (\S+) " + SCL + r"fillcap_(4|8|16) \+ SOURCE DIST \+ PLACED \( (\d+) (\d+) \) (\S+) ;"
)
PWR = re.compile(
    SCL
    + r"fillcap_(4|8|16) (\S+) \(\.VDD\(VDD\),\s+\.VNW\(VDD\),\s+\.VPW\(VSS\),\s+\.VSS\(VSS\)\);"
)
POPULATE = """
remove_fillers
filler_placement {gf180mcu_as_sc_mcu7t3v3__fillcap_4 gf180mcu_as_sc_mcu7t3v3__fill_2 gf180mcu_as_sc_mcu7t3v3__fill_1}
global_connect
check_placement -verbose
if {![design_is_routed -verbose]} {error "Incomplete route"}
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v
"""


def digest(f):
    with f.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def active(netlist):
    data = re.sub(" " + SCL + r"fillcap_[^;]+;\n", "", netlist)
    assert "fillcap_" not in data
    return hashlib.sha256(data.encode()).hexdigest()


def fingerprint(path):
    """Hash all geometry except fillcap instances. Expand each capacitor into four-site strips."""
    def_file = path / "chip_top.def"
    other = hashlib.sha256()
    cells = {}
    strips = set()
    with def_file.open() as f:
        for line in f:
            if line.startswith("UNITS DISTANCE MICRONS "):
                dbu = int(line.split()[3])
                pitch = round(dbu * 2.24)
            if line.startswith("COMPONENTS "):
                total = int(line.split()[1])
                continue
            if SCL + "fillcap_" not in line:
                other.update(line.encode())
                continue
            name, width, x, y, orient = FILL.fullmatch(line.rstrip()).groups()
            assert name not in cells
            cells[name] = int(width)
            for i in range(int(width) // 4):
                strip = (int(x) + i * pitch, int(y), orient)
                assert strip not in strips
                strips.add(strip)
    netlist = (path / "chip_top.pnl.v").read_text()
    wired = {name: int(w) for w, name in PWR.findall(netlist)}
    assert cells == wired and len(cells) == netlist.count(SCL + "fillcap_")
    hashes = {
        "def_sha256": digest(def_file),
        "active_powered_sha256": active(netlist),
        "active_sha256": active((path / "chip_top.nl.v").read_text()),
        "sdc_sha256": digest(path / "chip_top.sdc"),
        "fixed_geometry_sha256": other.hexdigest(),
        "noncap_cells": total - len(cells),
        "fillcap_counts": dict(Counter(cells.values())),
        "four_site_strips": len(strips),
    }
    return hashes, strips


def check(src, out, *, review):
    before, orig = fingerprint(src)
    after, small = fingerprint(out)
    for k in (
        "fixed_geometry_sha256",
        "sdc_sha256",
        "noncap_cells",
        "active_sha256",
        "active_powered_sha256",
    ):
        assert before[k] == after[k], k
    assert orig == small and after["fillcap_counts"] == {4: len(orig)}
    assert sum(before["fillcap_counts"].values()) < len(orig)
    report = {"mixed": before, "small": after}
    dest = out / "refill.json"
    payload = json.dumps(report, indent=2) + "\n"
    if review:
        assert json.loads(dest.read_text()) == json.loads(payload)
    else:
        dest.write_text(payload)
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("build", "source", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--review", action="store_true")
    a = p.parse_args()
    if not __debug__:
        p.error("Assertions must be enabled")
    src, out = a.source.resolve(), a.out.resolve()
    if not a.review:
        cfg = json.loads((a.build / "resolved-config.json").read_text())
        out.mkdir(parents=True)
        shutil.copyfile(src / "chip_top.sdc", out / "chip_top.sdc")
        lines = [f"read_liberty {{{p}}}" for p in corner_libs(cfg, "ss_125C_3v00")]
        lines.extend([f"read_db {{{src / 'chip_top.odb'}}}", POPULATE])
        run_openroad(out, "refill", "\n".join(lines), threads=2)
    check(src, out, review=a.review)
