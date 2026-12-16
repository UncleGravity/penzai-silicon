"""Harden the five-supply ECO from the routed pre-refill checkpoint."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from collections import defaultdict
from route import start, SITES, DETAIL, run_step, apply

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--build", type=Path, required=True)
parser.add_argument("--parent", type=Path, required=True)
args = parser.parse_args()
version = subprocess.check_output(["openroad", "-version"], text=True).strip()
if version != "26Q4":
    parser.error(
        f"P4 routing requires OpenROAD 26Q4, found {version}. Set P4_ROUTER_DIR to its bin directory."
    )
parent, build = args.parent.resolve(), args.build.resolve()
record = json.loads(
    (
        Path(__file__).resolve().parents[4] / "releases/gf180mcu/manifest.json"
    ).read_text()
)
for name, digest in record["archives"].items():
    if (
        name.startswith("parent/")
        and hashlib.sha256((parent / Path(name).name).read_bytes()).hexdigest()
        != digest
    ):
        raise SystemExit(f"Unexpected parent checkpoint: {name}")
if shutil.disk_usage(build).free < 40 * 1024**3:
    raise SystemExit("Less than 40 GiB free")
out = build / "edited"
out.mkdir()
shutil.copy2(parent / "chip_top.sdc", out / "chip_top.sdc")
cfg = json.loads((build / "resolved-config.json").read_text())
cmd = start(cfg, parent / "chip_top.odb")
cmd.append(r"""
set block [ord::get_db_block]
set tech [ord::get_db_tech]
foreach domain {vdd vss} {
    foreach {i j prefix} {1 3 {} 4 4 {} 2 1 d 3 2 d} {
        set ins [$block findInst [format {d%s_pads\[%d\].pad} $domain $i]]
        if {![ $ins rename [format {%s%s_pads\[%d\].pad} $prefix $domain $j]]} {error rename}
        if {$prefix eq ""} {
            if {![$ins swapMaster [[ord::get_db] findMaster gf180mcu_ocd_io__$domain]]} {error swap}
        }
        if {[$ins getPlacementStatus] ne "FIRM"} {error moved}
        foreach t [$ins getITerms] {
            if {[[$t getNet] getName] ne [[$t getMTerm] getName]} {error cross}
        }
    }
}
foreach {rail y} {VDD 1262000 VSS 980000} {
    set main [$block findBTerm $rail]
    set io [$block findBTerm D$rail]
    foreach pin [$io getBPins] {
        set bb [lindex [$pin getBoxes] 0]
        if {([$bb xMin]>7000000 && [$bb yMin]<2000000) || ([$bb xMin]<1000000 && [$bb yMin]>3000000)} {odb::dbBPin_destroy $pin}
    }
    if {[llength [$io getBPins]]!=3} {error io_count}
    foreach pin [$main getBPins] {
        set bb [lindex [$pin getBoxes] 0]
        if {[$bb xMin]>1000000} {continue}
        set xa [$bb xMin]
        set xb [$bb xMax]
        set ya [$bb yMin]
        set yb [$bb yMax]
        foreach w {0 1} {
            set new [odb::dbBPin_create $main]
            $new setPlacementStatus FIRM
            if {$w} {
                odb::dbBox_create $new [$tech findLayer Metal5] $xa [expr {$ya+2820000}] $xb [expr {$yb+2820000}]
            } else {
                odb::dbBox_create $new [$tech findLayer Metal5] [expr {7864000-$xb}] $ya [expr {7864000-$xa}] $yb
            }
        }
    }
    if {[llength [$main getBPins]]!=5} {error core_count}
}
""")
data = (parent / "chip_top.def").read_text()
special = data.split("SPECIALNETS 60 ;")[1].split("END SPECIALNETS")[0]
# Replicate the complete working west pad's six fingers, including via arrays
# and Metal3 enclosures. Use the known Metal4 ring centres on each side.
for rail, y in [("VDD", 1262000), ("VSS", 980000)]:
    region = special.split("    - " + rail + " ")[1].split("    - ")[0]
    cmd.append("set sw [lindex [[$block findNet " + rail + "] getSWires] 0]")
    for west in (False, True):
        count = 0

        def xx(x):
            return x if west else 7864640 - x

        def yy(y):
            return y + 2820000 if west else y

        for m in re.finditer(
            r"NEW (Metal[23]) (\d+) \+ SHAPE (\w+) \( (\d+) (\d+) \) (.*)", region
        ):
            x, b = int(m[4]), int(m[5])
            if x >= 900000 or abs(b - y) >= 75000:
                continue
            width = int(m[2])
            if width:
                x2, b2 = map(int, m[6].split()[1:3])
                if b != b2:
                    raise ValueError("Expected a horizontal pad finger")
                l, r = sorted((xx(x), xx(x2)))
                if not west and m[1] == "Metal2":
                    r -= 640
                cmd.append(
                    f"odb::dbSBox_create $sw [$tech findLayer {m[1]}] {l} {yy(b) - width // 2} {r} {yy(b) + width // 2} {m[3]}"
                )
            else:
                via = m[6].split()[0]
                cmd.append(
                    f"odb::dbSBox_create $sw [$block findVia {via}] {xx(x)} {yy(b)} {m[3]}"
                )
            count += 1
        if count != 492:
            raise ValueError("Unexpected ring geometry")
cmd.append((SITES / "local.tcl").read_text())
sites = defaultdict(set)
for m in re.finditer(
    r" - \S+ gf180mcu_as_sc_mcu7t3v3__fill(?:cap)?_(\d+) \+ SOURCE DIST \+ PLACED \( (\d+) (\d+) \) (N|FS) ;",
    data,
):
    n, x, y = map(int, m.group(1, 2, 3))
    if y > 3300000:
        sites[y, m[4]].update(range(x, x + n * 1120, 1120))


def place(tx, ty):
    candidates = []
    for (y, o), row in sites.items():
        if abs(y - ty) > 240000:
            continue
        for x in row:
            if abs(x - tx) > 265000:
                continue
            if all(x + j * 1120 in row for j in range(14)):
                candidates.append((abs(x - tx) + abs(y - ty), x, y, o))
    dist, x, y, o = min(candidates)
    sites[y, o].difference_update(range(x, x + 15680, 1120))
    return x, y, "R0" if o == "N" else "MX"


for bit, first, last in [
    (0, 4, 6),
    (3, 0, 1),
    (4, 4, 6),
    (5, 4, 7),
    (6, 4, 7),
    (7, 0, 1),
]:
    driver = {3: "wire10254", 7: "wire10252"}.get(bit, "return_drive_" + str(bit))
    m = re.search(
        r" - "
        + driver
        + r" gf180mcu_as_sc_mcu7t3v3__buff_8 .*?PLACED \( (\d+) (\d+) \)",
        data,
    )
    dx, dy = map(int, m.groups())
    cmd.append(
        r"""set bit %d
set drive [$block findInst %s]
set pad [$block findInst [format {bidir\[%%d\].pad} [expr {32+$bit}]]]
if {[[$pad findITerm A] getNet] ne [[$drive findITerm Y] getNet]} {error "wrong bit $bit"}
set sink [$drive findITerm A]
set old [$sink getNet]
$sink disconnect"""
        % (bit, driver)
    )
    for j in range(first, last):
        x, y, o = place(dx - 15680 * (last - j), dy)
        cmd.append(
            r"""set name [format {i_chip_core.return_bit\[%d\].delayed.stage\[%d\].return_delay_cell} $bit """
            + str(j)
            + r"""]
set delay [odb::dbInst_create $block [[ord::get_db] findMaster gf180mcu_as_sc_mcu7t3v3__dlybuff_4] $name]
$delay setOrient """
            + o
            + f"""
$delay setLocation {x} {y}
$delay setPlacementStatus PLACED
[$delay findITerm A] connect $old
set old [odb::dbNet_create $block return_eco_{bit}_{j}]
[$delay findITerm Y] connect $old"""
        )
    cmd.append("$sink connect $old")
cmd += [
    """global_connect
check_placement -verbose
global_route -end_incremental -congestion_iterations 15 -verbose
write_db global.odb
write_def global.def""",
    DETAIL,
]
run_step(out, "local", cmd, 6)

protected = build / "protected"
apply(build, out, protected, SITES / "return-protect.tcl")
for report in ("antenna.rpt", "drt.drc"):
    if (protected / report).stat().st_size:
        raise SystemExit(f"Review {protected / report} before refill")
