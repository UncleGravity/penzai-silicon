"""Compare both two-row engines in disposable copies of the full GF180 chip.

Run from the repository root in the physical shell with the 26Q4 OpenROAD
Tcl binary. Post-route checks use the 25 MHz ASIC pin fixture. No final ECO,
package, GDS, or board signoff is implied by a successful measurement.
"""

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

PROFILE = Path("hardware/targets/gf180-asic/profile2-fp32")
ENGINE = Path("hardware/ip/accelerator/core/fp32_matmul_engine.sv")
MODES = ("baseline", "streamed", "cached")


def snapshot(work, route):
    """Freeze the initial detailed route before any optional antenna reroutes."""
    drt = next(route.glob("*-openroad-detailedrouting"))
    odb = drt / "drt-run-0/chip_top.odb"
    sdc = Path(json.loads((drt / "state_in.json").read_text())["sdc"])
    cfg = json.loads((work / "resolved-config.json").read_text())
    fill = " ".join(cfg["DECAP_CELLS"] + cfg["FILL_CELLS"])
    layout = work / "drt0"
    layout.mkdir()
    shutil.copy2(sdc, layout / "chip_top.sdc")
    (layout / "insert.tcl").write_text(f"""read_db {{{odb}}}
if {{![design_is_routed -verbose]}} {{error "Unrouted nets"}}
filler_placement {{{fill}}}
global_connect
write_db chip_top.odb
write_def chip_top.def
write_verilog -include_pwr_gnd chip_top.pnl.v
write_verilog chip_top.nl.v
""")
    with (layout / "insert.log").open("w") as log:
        subprocess.run(
            ["openroad", "-threads", "3", "-no_init", "-exit", "insert.tcl"],
            cwd=layout,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    return layout


def build(root, out, mode, engine):
    if shutil.disk_usage(out).free < 40 * 1024**3:
        raise RuntimeError(
            "This study requires at least 40 GiB free before each route."
        )
    work = out / mode
    src = work / "src"
    work.mkdir()
    for tree in (PROFILE.parent, Path("hardware/ip")):
        shutil.copytree(
            root / tree, src / tree, ignore=shutil.ignore_patterns("__pycache__")
        )
    if mode == "baseline":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from stage import release_engine

        (src / ENGINE).write_bytes(release_engine(root))
    else:
        rtl = engine.read_text()
        default = "parameter bit OVERLAP = 1'b1"
        if rtl.count(default) != 1:
            raise ValueError(
                "Expected the streamed RTL with OVERLAP enabled by default"
            )
        (src / ENGINE).write_text(
            rtl if mode == "streamed" else rtl.replace(default, default[:-1] + "0")
        )

    def run(tool, *args, check=True):
        with (work / f"{tool}.log").open("w") as log:
            cmd = [sys.executable, src / PROFILE / f"{tool}.py", *args]
            result = subprocess.run(
                cmd, stdout=log, stderr=subprocess.STDOUT, cwd=src, check=False
            )
        if result.returncode and check:
            raise RuntimeError(f"See {log.name}")
        if result.returncode:
            print(f"Review failures in {log.name}", file=sys.stderr)

    if mode == "baseline":
        run("implement", "--out", work, "--synth-only")
        return
    # All pre-route antenna protection remains active. Avoid repeat post-route passes.
    config = src / PROFILE / "config.json"
    data = json.loads(config.read_text())
    data["DRT_ANTENNA_REPAIR_ITERS"] = 0
    config.write_text(json.dumps(data, indent=2) + "\n")
    run("implement", "--out", work, "--to", "OpenROAD.DetailedRouting")
    layout = snapshot(work, work / "route")
    # Report failures are experimental results. Missing reports fail the CSV step.
    run(
        "signoff",
        "--build",
        work,
        "--out",
        layout / "signoff",
        "--odb",
        layout / "chip_top.odb",
        "--def-file",
        layout / "chip_top.def",
        "--sdc",
        layout / "chip_top.sdc",
        check=False,
    )
    for tool in ("phase_gate_review", "host_link_review"):
        run(tool, "--build", work, "--layout", layout, check=False)


def measure(mode, work, layout=None):
    lib = next((work / "models").glob("gf180mcu_as*__tt*lib"))
    areas = {
        n: float(v)
        for n, v in re.findall(
            r"^  cell \((\w+)\) \{\n(?:[^\n]*\n)*?\s*area : ([0-9.]+);",
            lib.read_text(),
            re.MULTILINE,
        )
    }

    def area(cells):
        return round(
            sum(
                areas[k] * n
                for k, n in cells.items()
                if k.startswith("gf180mcu_as_sc_mcu7t3v3__")
                and "__fill" not in k
                and "__tap" not in k
            )
            / 1e6,
            6,
        )

    stat = next(work.glob("*/06-yosys-synthesis/reports/stat.json"))
    cells = json.loads(stat.read_text())["design"]["num_cells_by_type"]
    row = {
        "mode": mode,
        "synth_logic_mm2": area(cells),
        "flops": sum(v for k, v in cells.items() if "__df" in k),
    }
    if layout is None:
        return row
    logic = Counter(
        re.findall(
            r"^\s*(gf180mcu_as_sc_mcu7t3v3__\w+)\s+\S+\s*\(",
            (layout / "chip_top.nl.v").read_text(),
            re.MULTILINE,
        )
    )
    report = json.loads((layout / "signoff/signoff-report.json").read_text())
    gates = json.loads((layout / "phase-gates/phase-gates.json").read_text())
    host = json.loads((layout / "host-link-review/host-link-report.json").read_text())
    corners = report["corners"]
    if any(len(c) != 9 for c in (corners, gates["corners"], host["corners"])):
        raise ValueError("Incomplete corner coverage")
    row.update(
        stage="release" if mode == "baseline" else "drt0", routed_logic_mm2=area(logic)
    )
    for check in ("setup", "hold"):
        worst = min(corners, key=lambda c: c[check + "_slack_ns"])
        row[check + "_ns"] = worst[check + "_slack_ns"]
        row[check + "_corner"] = worst["corner"]
    row.update(
        **report["native"],
        timing_pass=report["all_timing_pass"],
        electrical_pass=report["all_electrical_pass"],
        gates_pass=gates["passed"],
        pin_fixture_pass=host["all_pass"],
    )
    for key in ("lib_slew_internal", "lib_cap", "lib_fanout"):
        row["peak_" + key + "_pins"] = max(c["violations"][key] for c in corners)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path, required=True, help="New disposable directory"
    )
    parser.add_argument(
        "--engine", type=Path, help="Two-row engine with OVERLAP enabled"
    )
    parser.add_argument(
        "--release",
        type=Path,
        help="Optional original hardened baseline layout directory",
    )
    parser.add_argument(
        "--openroad-tcl",
        type=Path,
        help="Optional standalone 26Q4 binary for Tcl steps",
    )
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    root, out = Path.cwd(), args.out.resolve()
    if not args.report_only:
        if (
            not args.engine
            or not args.engine.is_file()
            or not (root / PROFILE).is_dir()
        ):
            parser.error("Run at the repository root with --engine")
        os.environ.setdefault("PDK_ROOT", str(root / "artifacts/pdk-18519922"))
        out.mkdir(parents=True)
        if args.openroad_tcl:
            # Keep LibreLane's Python OpenDB adapter and select the tested Tcl release.
            os.environ["OPENROAD_TCL"] = str(args.openroad_tcl.resolve(strict=True))
            os.environ["OPENROAD_PY"] = shutil.which("openroad") or parser.error(
                "Source the physical shell"
            )
            tool = out / "tools/openroad"
            tool.parent.mkdir()
            tool.write_text("""#!/bin/sh
for arg; do
    if [ "$arg" = "-python" ]; then exec "$OPENROAD_PY" "$@"; fi
done
exec "$OPENROAD_TCL" "$@"
""")
            tool.chmod(0o755)
            os.environ["PATH"] = str(tool.parent) + os.pathsep + os.environ["PATH"]
        for mode in MODES:
            print(f"Building {mode}", file=sys.stderr, flush=True)
            build(root, out, mode, args.engine)
    rows = [
        measure(m, out / m, args.release if m == "baseline" else out / m / "drt0")
        for m in MODES
    ]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[-1].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
