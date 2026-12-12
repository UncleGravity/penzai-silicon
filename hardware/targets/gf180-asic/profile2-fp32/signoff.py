#!/usr/bin/env python3
"""Audit routed timing, electrical limits, antenna and routing on the selected ASIC.
The host, package and power studies have separate reports.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from host_link_review import RETURNS
from implement import DEFAULT_BUILD, routed_layout

HERE = Path(__file__).resolve().parent
TARGET = HERE.parent
ROOT = TARGET.parents[2]

RC_CORNERS = ("min", "nom", "max")
PVT_CORNERS = (
    ("ss_125C_3v00", 3.0),
    ("tt_025C_3v30", 3.3),
    ("ff_n40C_3v60", 3.6),
)
RETURN_PADS = {port: pin.removesuffix("/A") + "/PAD" for _, port, pin in RETURNS}
PAD_LIMIT_NS = 5.0


def verify_return_limits(log: str) -> None:
    """Require the actual Liberty PAD check for each of the eleven return nets."""
    rows = re.findall(r"^(\S+\.pad/PAD)\s+(\S+)\s+\S+\s+\S+\s+\((?:MET|VIOLATED)\)", log, re.M)
    if [pin for pin, _ in rows] != list(RETURN_PADS.values()) or any(
        float(limit) != PAD_LIMIT_NS for _, limit in rows
    ):
        raise ValueError(f"Unexpected return PAD checks or Liberty limits: {rows}")


def return_slew_category(pin: str, limit: float, slew: float, *, liberty_only: bool) -> str | None:
    """Only the external side of each verified return uses the PAD limit."""
    if pin in RETURN_PADS:
        category = "slew_port_out"
    elif pin in RETURN_PADS.values():
        category = "slew_pad_out"
    else:
        return None
    if not liberty_only and limit == 1.5 and 1.5 < slew <= PAD_LIMIT_NS:
        return "external_above_core_target"
    return category


def run_openroad(work: Path, name: str, script: str, threads: int = 16) -> str:
    work.mkdir(parents=True, exist_ok=True)
    tcl = work / f"{name}.tcl"
    log = work / f"{name}.log"
    tcl.write_text(script, encoding="utf-8")
    with log.open("w", encoding="utf-8") as fh:
        res = subprocess.run(
            ["openroad", "-threads", str(threads), "-no_init", "-exit", str(tcl)],
            cwd=work,
            check=False,
            stdout=fh,
            stderr=subprocess.STDOUT,
        )
    text = log.read_text(encoding="utf-8", errors="replace")
    if res.returncode != 0:
        tail = "\n".join(text.splitlines()[-30:])
        raise RuntimeError(f"OpenROAD step {name} failed (rc={res.returncode}). Log: {log}\n{tail}")
    return text


def tech_lef_cmds(cfg: dict, rc: str) -> list[str]:
    cmds = [f"read_lef {{{cfg['TECH_LEFS'][rc + '_*']}}}"]
    for site, (w, h) in cfg["PAD_FAKE_SITES"].items():
        cmds.append(f"make_fake_io_site -name {site} -width {w} -height {h}")
    macros = [p for m in cfg["MACROS"].values() for p in m["lef"]]
    for lef in [*cfg["CELL_LEFS"], *macros, *cfg["PAD_LEFS"], *(cfg.get("EXTRA_LEFS") or [])]:
        cmds.append(f"read_lef {{{lef}}}")
    return cmds


def corner_libs(cfg: dict, pvt: str) -> list[str]:
    key = f"*_{pvt}"
    libs = [*cfg["CELL_LIBS"][key], *cfg["PAD_LIBS"][key]]
    for m in cfg["MACROS"].values():
        for lk, lv in m.get("lib", {}).items():
            if lk in ("*", key):
                libs.extend(lv)
    return libs


def timing_inputs(odb, sdc, spef_dir, cfg):
    paths = {odb, sdc, *(spef_dir / f"{rc}.spef" for rc in RC_CORNERS)}
    for pvt, _ in PVT_CORNERS:
        paths.update(Path(p) for p in corner_libs(cfg, pvt))
    return {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def check_native_drc_antenna(odb: Path, out: Path, threads: int) -> dict:
    script = f"""read_db {{{odb}}}
if {{![design_is_routed -verbose]}} {{error "Design is not fully routed"}}
set_routing_layers -signal Metal2-Metal5 -clock Metal4-Metal5
drt::check_drc -output_file native-drc.rpt
check_antennas -report_file antenna.rpt
foreach rail {{VDD VSS DVDD DVSS}} {{
    check_power_grid -net $rail -dont_require_terminals -error_file "${{rail}}-pg.rpt"
}}
"""
    log = run_openroad(out, "native-checks", script, threads=threads)
    drc_markers = (out / "native-drc.rpt").read_text().count("violation type:")
    ant = {kind: int(n) for n, kind in re.findall(r"Found (\d+) (net|pin) violations", log)}
    return {
        "drc_markers": drc_markers,
        "antenna_nets": ant.get("net", -1),
        "antenna_pins": ant.get("pin", -1),
    }


def extract_rc(def_path: Path, cfg: dict, out: Path, rc: str, threads: int) -> Path:
    spef = out / f"{rc}.spef"
    staged = out / f"{rc}.new.spef"
    staged.unlink(missing_ok=True)
    rules = cfg["RCX_RULESETS"][rc + "_*"]
    cmds = tech_lef_cmds(cfg, rc) + [
        f"read_def {{{def_path}}}",
        "define_process_corner -ext_model_index 0 CURRENT_CORNER",
        f"extract_parasitics -ext_model_file {{{rules}}} -lef_res",
        f"write_spef {{{staged}}}",
    ]
    run_openroad(out, f"rcx-{rc}", "\n".join(cmds) + "\n", threads=threads)
    # A timestamp-only rerun must not invalidate every dependent waveform.
    def payload(path):
        return re.sub(rb'(?m)^\*DATE "[^"\n]+"$', b'*DATE', path.read_bytes(), count=1)

    if spef.exists() and payload(staged) == payload(spef):
        staged.unlink()
    else:
        staged.replace(spef)
    return spef


def run_sta_corner(odb: Path, sdc: Path, spef: Path, cfg: dict, out: Path, pvt: str, rc: str) -> dict:
    name = f"{rc}_{pvt}"
    cdir = out / "sta" / name
    lines = [f"read_liberty {{{lib}}}" for lib in corner_libs(cfg, pvt)]
    lines += [
        f"read_db {{{odb}}}",
        f"read_spef {{{spef}}}",
        f"read_sdc {{{sdc}}}",
        "set_propagated_clock [all_clocks]",
        "set sta_report_default_digits 7",
        f"report_parasitic_annotation -report_unannotated > {{{cdir}/annotation.rpt}}",
        "puts \"=== WORST_SETUP ===\"",
        "report_worst_slack -max",
        "puts \"=== WORST_HOLD ===\"",
        "report_worst_slack -min",
        "puts \"=== TNS_WNS ===\"",
        "report_tns",
        "report_wns",
        "puts \"=== CLOCK_SKEW ===\"",
        "report_clock_skew",
        "puts \"=== CHECKS ===\"",
        f"report_check_types -max_slew -max_capacitance -max_fanout -violators -no_line_splits -digits 7 > {{{cdir}/checks.rpt}}",
        "puts \"=== POWER ===\"",
        "report_power",
        # Also audit pure Liberty cell/pad limits (relaxing any SDC design-level overrides)
        "set_max_transition 1000.0 [current_design]",
        "set_max_fanout 100000 [current_design]",
        f"report_check_types -max_slew -max_capacitance -max_fanout -violators -no_line_splits -digits 7 > {{{cdir}/checks-libonly.rpt}}",
        # Confirm each external net connects only the expected PAD to its port.
        # Report the effective Liberty limit even when the check passes.
        f"foreach port {{{' '.join(RETURN_PADS)}}} {{",
        "    set net [[[ord::get_db_block] findBTerm $port] getNet]",
        "    set term [$net getITerms]",
        '    if {[llength $term] != 1 || [[[$term getInst] getMaster] getName] ne "gf180mcu_ocd_io__bi_24t"',
        '        || [[$term getMTerm] getName] ne "PAD"} {error "Unexpected output connection on $port"}',
        "    report_check_types -max_slew -net [$net getName] -no_line_splits -digits 7",
        "}",
    ]
    log = run_openroad(cdir, "sta", "\n".join(lines) + "\n", threads=1)
    verify_return_limits(log)

    def grab(pattern: str) -> float | None:
        m = re.search(pattern, log)
        return float(m.group(1)) if m else None

    setup_slack = grab(r"worst slack max\s+([-+]?\d+(?:\.\d+)?)")
    hold_slack = grab(r"worst slack min\s+([-+]?\d+(?:\.\d+)?)")
    pwr_total = None
    pwr_clk = None
    for ln in log.splitlines():
        if ln.startswith("Clock "):
            parts = ln.split()
            if len(parts) >= 5:
                pwr_clk = float(parts[4])
        elif ln.startswith("Total "):
            parts = ln.split()
            if len(parts) >= 5:
                pwr_total = float(parts[4])

    def parse_checks(path: Path, *, liberty_only: bool) -> tuple[dict[str, int], float]:
        txt = path.read_text(encoding="utf-8", errors="replace")
        sec = None
        c = {
            "slew_core": 0,
            "slew_sram": 0,
            "slew_clk": 0,
            "slew_pad_in": 0,
            "slew_pad_out": 0,
            "slew_port_out": 0,
            "external_above_core_target": 0,
            "clock_fanout": 0,
            "cap": 0,
            "fanout": 0,
        }
        w_slew = 0.0
        for ln in txt.splitlines():
            s = ln.strip()
            if s in ("max slew", "max capacitance", "max fanout"):
                sec = s
                continue
            parts = s.split()
            if len(parts) >= 4 and parts[-1] == "(VIOLATED)":
                pin = parts[0]
                act = float(parts[2])
                if sec == "max capacitance":
                    c["cap"] += 1
                elif sec == "max fanout":
                    c["fanout"] += 1
                    if pin.startswith("clkbuf"):
                        c["clock_fanout"] += 1
                elif sec == "max slew":
                    category = return_slew_category(pin, float(parts[1]), act, liberty_only=liberty_only)
                    if category:
                        c[category] += 1
                    elif ".pad/" in pin or "_pad/" in pin:
                        c["slew_pad_in"] += 1
                        w_slew = max(w_slew, act)
                    elif "scratchpad" in pin:
                        c["slew_sram"] += 1
                        w_slew = max(w_slew, act)
                    elif "clk" in pin.lower():
                        c["slew_clk"] += 1
                        w_slew = max(w_slew, act)
                    else:
                        c["slew_core"] += 1
                        w_slew = max(w_slew, act)
        parsed = sum(v for key, v in c.items() if key != "clock_fanout")
        if parsed != txt.count("(VIOLATED)"):
            raise ValueError(f"Unclassified electrical violation in {path}")
        return c, w_slew

    counts, worst_slew = parse_checks(cdir / "checks.rpt", liberty_only=False)
    lib_counts, lib_worst_slew = parse_checks(cdir / "checks-libonly.rpt", liberty_only=True)
    external_above_core_target = counts.pop("external_above_core_target")
    # Preserve total internal violation summary
    counts["lib_slew_internal"] = (
        lib_counts["slew_core"]
        + lib_counts["slew_sram"]
        + lib_counts["slew_clk"]
        + lib_counts["slew_pad_in"]
    )
    counts["lib_cap"] = lib_counts["cap"]
    counts["lib_fanout"] = lib_counts["fanout"]
    counts["lib_pad_output"] = lib_counts["slew_pad_out"] + lib_counts["slew_port_out"]
    counts["slew_pad"] = counts["slew_pad_in"] + counts["slew_pad_out"]

    return {
        "corner": name,
        "rc": rc,
        "pvt": pvt,
        "setup_slack_ns": setup_slack,
        "hold_slack_ns": hold_slack,
        "worst_internal_slew_ns": round(max(worst_slew, lib_worst_slew), 4),
        "power_total_mw": round(pwr_total * 1000, 2) if pwr_total is not None else None,
        "power_clock_mw": round(pwr_clk * 1000, 2) if pwr_clk is not None else None,
        "violations": counts,
        "external_rows_above_core_target": external_above_core_target,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--out", type=Path, help="Signoff output dir (default: <build>/signoff)")
    parser.add_argument("--odb", type=Path, help="Override ODB path")
    parser.add_argument("--def-file", type=Path, help="Override DEF path")
    parser.add_argument("--sdc", type=Path, help="Override SDC path")
    parser.add_argument("--threads", type=int, default=16)
    parser.add_argument("--internal-only", action="store_true", help="ECO exit status covers internal and native checks only")
    args = parser.parse_args()

    build = args.build.resolve()
    out = (args.out or build / "signoff").resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "signoff-report.json").unlink(missing_ok=True)

    cfg = json.loads((build / "resolved-config.json").read_text())
    final = routed_layout(build)

    def view(override, ext):
        if override:
            return override.resolve(strict=True)
        directory = final if final.is_dir() else build / "route/final" / ext
        return (directory / f"chip_top.{ext}").resolve(strict=True)

    odb, def_path, sdc = view(args.odb, "odb"), view(args.def_file, "def"), view(args.sdc, "sdc")

    t0 = time.perf_counter()
    print(f"[1/3] Running native DRT DRC + antenna + PG check ({args.threads}T)...", flush=True)
    native = check_native_drc_antenna(odb, out, args.threads)
    print(f"      DRC={native['drc_markers']}  ANT_NETS={native['antenna_nets']}  ANT_PINS={native['antenna_pins']}  ({time.perf_counter()-t0:.1f}s)", flush=True)

    t1 = time.perf_counter()
    rcx_threads = max(1, args.threads // 3)
    print(f"[2/3] Extracting 3 RC corners (min/nom/max) in parallel ({rcx_threads}T each)...", flush=True)
    spef_dir = out / "spef"
    with ThreadPoolExecutor(3) as pool:
        spefs = dict(zip(RC_CORNERS, pool.map(lambda rc: extract_rc(def_path, cfg, spef_dir, rc, rcx_threads), RC_CORNERS)))
    print(f"      3-corner RCX complete in {time.perf_counter()-t1:.1f}s", flush=True)

    t2 = time.perf_counter()
    print("[3/3] Running all 9 PVT x RC STA corners in parallel (9 workers)...", flush=True)
    jobs = [(pvt, rc) for rc in RC_CORNERS for pvt, _ in PVT_CORNERS]
    inputs = timing_inputs(odb, sdc, spef_dir, cfg)
    inputs[str(def_path)] = hashlib.sha256(def_path.read_bytes()).hexdigest()
    with ThreadPoolExecutor(len(jobs)) as pool:
        results = list(pool.map(lambda jr: run_sta_corner(odb, sdc, spefs[jr[1]], cfg, out, jr[0], jr[1]), jobs))
    print(f"      9-corner STA complete in {time.perf_counter()-t2:.1f}s\n", flush=True)

    print(f"{'Corner':18s} {'Setup(ns)':>9s} {'Hold(ns)':>9s} {'Clk(mW)':>8s} {'Tot(mW)':>8s} {'IntSlew':>8s} {'LibSlw':>7s} {'Cap':>4s} {'LibFO':>6s} {'PadOut':>8s} {'Ext>1.5':>8s}")
    print("-" * 97)
    for r in results:
        v = r["violations"]
        int_slew = v["slew_core"] + v["slew_sram"] + v["slew_clk"] + v["slew_pad_in"]
        print(
            f"{r['corner']:18s} {r['setup_slack_ns']:9.3f} {r['hold_slack_ns']:9.3f} "
            f"{(r['power_clock_mw'] or 0):8.1f} {(r['power_total_mw'] or 0):8.1f} "
            f"{int_slew:8d} {v['lib_slew_internal']:7d} {v['cap']:4d} {v['lib_fanout']:6d} {v['lib_pad_output']:8d}"
            f" {r['external_rows_above_core_target']:8d}"
        )

    all_timing_pass = all((r["setup_slack_ns"] or -1) > 0 and (r["hold_slack_ns"] or -1) > 0 for r in results)
    internal_pass = all(
        (r["violations"]["slew_core"] + r["violations"]["slew_sram"] + r["violations"]["slew_clk"] + r["violations"]["slew_pad_in"]) == 0
        and r["violations"]["lib_slew_internal"] == 0
        and r["violations"]["cap"] == 0
        and r["violations"]["lib_cap"] == 0
        and r["violations"]["lib_fanout"] == 0
        for r in results
    )
    pad_pass = all(
        not (v["slew_pad_out"] or v["slew_port_out"] or v["lib_pad_output"])
        for v in (row["violations"] for row in results)
    )
    fanout_pass = all(row["violations"]["fanout"] == 0 for row in results)
    all_electrical_pass = internal_pass and pad_pass and fanout_pass
    all_native_pass = (native["drc_markers"] == 0 and native["antenna_nets"] == 0 and native["antenna_pins"] == 0)
    summary = {
        "inputs": inputs,
        "odb": str(odb),
        "def": str(def_path),
        "native": native,
        "corners": results,
        "all_timing_pass": all_timing_pass,
        "internal_electrical_pass": internal_pass,
        "pad_output_transition_pass": pad_pass,
        "project_fanout_pass": fanout_pass,
        "all_electrical_pass": all_electrical_pass,
        "all_signoff_pass": all_timing_pass and all_electrical_pass and all_native_pass,
        "pad_output_slew_note": (
            "Only the eleven gf180mcu_ocd_io__bi_24t return PADs and their ports use the verified "
            "5 ns Liberty limit. Ext>1.5 counts raw pin and port rows above the 1.5 ns core target "
            "in checks.rpt. All internal and Liberty violations remain blocking."
        ),
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }
    (out / "signoff-report.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"\nTiming={all_timing_pass}  Internal={internal_pass} Pad={pad_pass} SDC_fanout={fanout_pass}  Native={all_native_pass}")
    print(f"Saved {out / 'signoff-report.json'} (total {summary['elapsed_s']}s)")
    if not (all_timing_pass and internal_pass and all_native_pass):
        raise SystemExit("Internal timing, electrical or routing checks failed")
    if not args.internal_only and not all_electrical_pass:
        raise SystemExit("Output transition or project fanout limits remain open")


if __name__ == "__main__":
    main()
