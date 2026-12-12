"""Run LibreLane's full GF180 physical tapeout signoff (Steps 59..77) on a routed Profile-2 layout.

Executes Magic.StreamOut -> KLayout.StreamOut -> KLayout.XOR -> KLayout.Antenna ->
KLayout.SealRing -> KLayout.Filler -> KLayout.Density -> Magic.DRC -> KLayout.DRC ->
Magic.SpiceExtraction -> Checker.IllegalOverlap -> Netgen.LVS -> Checker.LVS.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE.parent
ROOT = TARGET.parents[2]

sys.path.insert(0, str(HERE))
import implement


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=implement.DEFAULT_BUILD)
    parser.add_argument("--layout", type=Path, help="Directory with chip_top.{odb,def,pnl.v,sdc} (default: selected candidate or <build>/eco-final)")
    parser.add_argument("--out", type=Path, help="LibreLane backend run dir (default: <build>/backend-final)")
    parser.add_argument("--to", default="Checker.LVS", help="Stop step (default: Checker.LVS)")
    args = parser.parse_args()

    build = args.build.resolve()
    layout = (args.layout or implement.routed_layout(build)).resolve()
    out = (args.out or build / "backend-final").resolve()

    pdk_root = Path(os.environ.get("PDK_ROOT", implement.DEFAULT_PDK_ROOT)).resolve()
    pdk = pdk_root / os.environ.get("PDK", "gf180mcuD")

    odb = (layout / "chip_top.odb").resolve(strict=True)
    def_path = (layout / "chip_top.def").resolve(strict=True)
    pnl = (layout / "chip_top.pnl.v").resolve(strict=True)
    sdc = (layout / "chip_top.sdc").resolve(strict=True)
    nl = layout / "chip_top.nl.v"
    if not nl.exists():
        tcl = layout / "write-nl.tcl"
        tcl.write_text(f"read_db {{{odb}}}\nwrite_verilog {{{nl}}}\n", encoding="utf-8")
        subprocess.run(["openroad", "-threads", "1", "-no_init", "-exit", str(tcl)], check=True)

    # The warm-reset ECO has no route/ state of its own. Use only the selected
    # layout, so a prior route cannot supply stale metrics, SDF or parasitics.
    state_data = {}
    state_data["odb"] = str(odb)
    state_data["def"] = str(def_path)
    state_data["pnl"] = str(pnl)
    state_data["nl"] = str(nl)
    state_data["sdc"] = str(sdc)
    spef_dir = layout / "signoff/spef"
    if (spef_dir / "nom.spef").exists():
        state_data["spef"] = {
            f"{rc}_*": str((spef_dir / f"{rc}.spef").resolve(strict=True))
            for rc in ("min", "nom", "max")
        }

    from librelane.state import State

    init_state = State.loads(json.dumps(state_data))
    flow = implement.configure(build, pdk)
    print(f"Running LibreLane backend signoff Magic.StreamOut -> {args.to} in {out}", flush=True)
    flow.start(
        with_initial_state=init_state,
        frm="Magic.StreamOut",
        to=args.to,
        _force_run_dir=str(out),
    )


if __name__ == "__main__":
    main()
