#!/usr/bin/env python3
"""Clean from-scratch LibreLane/OpenROAD build for the Profile-2 16-lane FP32 ASIC.

Zero legacy ECO scripts or manual patches. Uses the clean +-corridor SRAM floorplan,
validated 3-feed CoB padring (West + North + SE core VDD/VSS), and single-load ingress.

Run inside the full physical Nix shell (`nix develop`):
  python3 hardware/targets/gf180-asic/profile2-fp32/implement.py --out build/asic/profile2-fp32
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE.parent
ROOT = TARGET.parents[2]
DEFAULT_BUILD = ROOT / "build/asic/profile2-lean-18519922-mask05"
DEFAULT_PDK_ROOT = ROOT / "artifacts/pdk-18519922"
SCL = "gf180mcu_as_sc_mcu7t3v3"
SRAM = "gf180mcu_ocd_ip_sram"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def correct_model(source: Path, output: Path, before: str, after: str, original_hash: str, result_hash: str) -> None:
    if digest(source) != original_hash:
        raise ValueError(f"Unexpected PDK model revision in {source}")
    text = source.read_text(encoding="utf-8")
    if text.count(before) != 1:
        raise ValueError(f"Expected one metadata correction site in {source}")
    output.write_text(text.replace(before, after), encoding="utf-8")
    if digest(output) != result_hash:
        raise ValueError(f"Model correction hash mismatch in {output}")


def routed_layout(build: Path) -> Path:
    """Prefer the selected post-ECO layout over any earlier repair checkpoint."""
    return build / ("candidate" if (build / "candidate").is_dir() else "eco-final")


def prepare(out: Path, pdk: Path, *, phase_gates: bool = True) -> None:
    import yaml

    out.mkdir(parents=True, exist_ok=True)
    inputs = {}
    for name, rel_path in read_json(HERE / "sources.json").items():
        src = ROOT / rel_path
        dst = out / "sources" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        inputs[rel_path] = digest(dst)

    models = out / "models"
    models.mkdir(exist_ok=True)
    recipe = read_json(HERE / "implementation/sram-metadata.json")
    edits = {
        "lib": ("address_width : 9;", "address_width : 10;"),
        "lef": ("  PIN A[9]\n", "  PIN A[9]\n    DIRECTION INPUT ;\n    USE SIGNAL ;\n"),
    }
    for name, info in recipe["sram_metadata"].items():
        ext = name.rsplit(".", 1)[1]
        correct_model(
            pdk / "libs.ref" / SRAM / ext / name,
            models / name,
            *edits[ext],
            info["source_sha256"],
            info["corrected_sha256"],
        )

    cell_revision = read_json(pdk / ".config/nodeinfo.json")["stdcells"][SCL]
    diode_models = read_json(HERE / "implementation/diode-models.json")
    if cell_revision not in diode_models:
        raise ValueError(f"Unreviewed diode model in {SCL} revision {cell_revision}")
    for name, (original, corrected) in diode_models[cell_revision].items():
        pin = "    pin (DIODE) {\n"
        correct_model(
            pdk / "libs.ref" / SCL / "lib" / name,
            models / name,
            pin,
            pin + "      capacitance : 0.0011000;\n",
            original,
            corrected,
        )

    profile = yaml.safe_load(Path(os.environ["LIBRELANE_RUNSET_CONFIG"]).read_text(encoding="utf-8"))
    cfg = (HERE / "config.json").read_text(encoding="utf-8")
    for key, value in {
        "TARGET": TARGET,
        "PDK": pdk,
        "MODELS": models,
        "SOURCES": out / "sources",
        "DRC_RUNSET": profile["KLAYOUT_DRC_RUNSET"],
    }.items():
        cfg = cfg.replace(f"@{key}@", json.dumps(str(value))[1:-1])

    if phase_gates:
        design = json.loads(cfg)
        design["VERILOG_DEFINES"].append("FP32_PHASE_GATES")
        design["CTS_BALANCE_LEVELS"] = True
        cfg = json.dumps(design, indent=2) + "\n"
    (out / "config.json").write_text(cfg, encoding="utf-8")
    (out / "rtl-sha256.json").write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")


def configure(out: Path, pdk: Path):
    from librelane.flows import Flow
    from librelane.steps import OpenROAD

    clock_buffers = [f"{SCL}__clkbuff_{n}" for n in (4, 8, 12)]

    class MatrixCTS(OpenROAD.CTS):
        def prepare_env(self, env, state):
            env = super().prepare_env(env, state)
            excluded = env["_PNR_EXCLUDED_CELLS"].split()
            assert all(cell in excluded for cell in clock_buffers)
            env["_PNR_EXCLUDED_CELLS"] = " ".join(cell for cell in excluded if cell not in clock_buffers)
            return env

    class ProtectPlacedCells(OpenROAD.RepairAntennas.Steps[0]):
        def get_script_path(self):
            return str(HERE / "implementation/antenna_protect.tcl")

    class AntennaRepair(OpenROAD.RepairAntennas):
        Steps = [ProtectPlacedCells, *OpenROAD.RepairAntennas.Steps[1:]]

    class SceneAwareSTA(OpenROAD.STAMidPNR):
        def get_script_path(self):
            # LibreLane selects a corner for this report. OpenROAD 26Q4
            # also needs that scene explicitly on report_power in multi-PVT runs.
            source = Path(super().get_script_path())
            text = source.read_text()
            if text.count("\nreport_power\n") != 1:
                raise ValueError("Recheck the 26Q4 mid-PnR report_power workaround")
            script = out / "mid-pnr.tcl"
            script.write_text(text.replace("\nreport_power\n", "\nreport_power -scene $corner_name\n"))
            return str(script)

    os.environ["SRAM_DEFINE"] = "SRAM_" + SRAM
    flow_type = Flow.factory.get("Chip").Substitute({
        "OpenROAD.CTS": MatrixCTS,
        "OpenROAD.STAMidPNR*": SceneAwareSTA,
        "OpenROAD.RepairDesignPostGRT": None,
        "+OpenROAD.RepairAntennas": OpenROAD.RepairDesignPostGRT,
        "+OpenROAD.RepairDesignPostGRT": OpenROAD.GlobalRouting,
        "OpenROAD.RepairAntennas": AntennaRepair,
    })
    flow = flow_type(
        str(out / "config.json"),
        design_dir=str(HERE),
        pdk=pdk.name,
        pdk_root=str(pdk.parent),
        scl=SCL,
        pad="gf180mcu_ocd_io",
    )
    (out / "resolved-config.json").write_text(flow.config.dumps(), encoding="utf-8")
    return flow


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_BUILD)
    parser.add_argument("--to", default="OpenROAD.STAPostPNR",
                        help="LibreLane stop step (default: OpenROAD.STAPostPNR for full detailed route + RCX + 9-corner STA)")
    stages = parser.add_mutually_exclusive_group()
    stages.add_argument("--prepare-only", action="store_true")
    stages.add_argument("--configure-only", action="store_true",
                        help="Resolve fresh views for checks on a copy of an existing layout")
    stages.add_argument("--synth-only", action="store_true")
    parser.add_argument("--phase-gates", action=argparse.BooleanOptionalAction, default=True,
                        help="Gate the three ASIC datapath clocks (default on). Disable only for comparisons.")
    args = parser.parse_args()

    out = args.out.resolve()
    if (out / "candidate").exists() or (out / "backend-final/final/gds/chip_top.gds").exists():
        parser.error("This build has a selected layout or release GDS. Use a fresh --out.")
    if not args.phase_gates and out == DEFAULT_BUILD.resolve():
        parser.error("Use a separate --out for an ungated comparison")
    pdk_root = Path(os.environ.get("PDK_ROOT", DEFAULT_PDK_ROOT)).resolve()
    pdk = pdk_root / os.environ.get("PDK", "gf180mcuD")
    if not pdk.is_dir():
        raise SystemExit(f"PDK not found at {pdk}")

    prepare(out, pdk, phase_gates=args.phase_gates)
    if args.prepare_only:
        print(f"Prepared clean Profile-2 config in {out}")
        return

    flow = configure(out, pdk)
    if args.configure_only:
        return
    stop_step = "Yosys.Synthesis" if args.synth_only else args.to
    tag = "synth" if args.synth_only else "route"
    print(f"Running LibreLane flow -> {stop_step} in {out / tag}")
    flow.start(_force_run_dir=str(out / tag), to=stop_step)


if __name__ == "__main__":
    main()
