"""Supplemental full-chip extraction from filled GDS, independent of DEF LVS.

Compare pad polygons, verify each extracted pad against the PDK, then orient
DSS source/drain parasitics in a scratch netlist. Preserve the raw comparison.
"""

import argparse
import json
import os
from pathlib import Path
import re
import sys
from collections import Counter

import klayout.db as k
from librelane.config import Config
from librelane.state import State
from librelane.steps import Checker, Magic, Netgen

FLOW = Path(__file__).resolve().parents[2] / "hardware/targets/gf180-asic/profile2-fp32"
sys.path.insert(0, str(FLOW))
import pad_pex as pads
from magic_pad import prepare_magic
from implement import routed_layout


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def region(layout, name, key):
    it = layout.cell(name).begin_shapes_rec(layout.layer(key))
    it.shape_flags = k.Shapes.SBoxes | k.Shapes.SPaths | k.Shapes.SPolygons
    return k.Region(it)


def flatten(gds, pnl, work, pdk):
    layout = k.Layout()
    layout.read(str(gds))
    top = layout.top_cell()
    require(top.name == "chip_top", "Unexpected top")
    instances = Counter(i.cell.name for i in top.each_inst())
    artwork = [
        "gf180mcu_ws_ip__" + n
        for n in ("marker", "project_id", "qrcode_id", "shuttle_id", "logo")
    ]
    for name in artwork:
        require(
            instances[name] == 1
            and len(re.findall(r"\b" + name + r"\s+\S+\s*\(\s*\)\s*;", pnl)) == 1,
            name,
        )
    for cell in pads.PADS:
        target = work / cell
        target.mkdir()
        pads.extract(gds, pdk, target, pad_name=cell)
        flat = k.Layout()
        flat.read(str(target / "full.gds"))
        require(flat.top_cell().name == cell, cell)
        layout.cell(cell).clear()
        layout.cell(cell).copy_tree(flat.top_cell())
    options = k.SaveLayoutOptions()
    options.select_cell(top.cell_index())
    scratch = work / "extraction-only.gds"
    layout.write(str(scratch), options)
    del top, layout
    source, staged = k.Layout(), k.Layout()
    source.read(str(gds))
    staged.read(str(scratch))
    require(source.dbu == staged.dbu, "unit mismatch")
    for cell in pads.PADS:
        layers = 0
        for key in set(source.layer_infos()) | set(staged.layer_infos()):
            a, b = region(source, cell, key), region(staged, cell, key)
            if a.is_empty() and b.is_empty():
                continue
            layers += 1
            require((a ^ b).is_empty(), (cell, key))
        require(layers == 29, (cell, layers))
        source.cell(cell).clear()
        staged.cell(cell).clear()
    require(
        k.LayoutDiff().compare(source.cell("chip_top"), staged.cell("chip_top"), 0, 0),
        "Changes outside the three independently checked pad definitions",
    )
    return scratch, artwork


def orient(original, work):
    text = original
    for cell, ports in pads.PADS.items():
        match = re.search(
            r"(?ms)^\.subckt " + cell + r" ([^\n]+)\n.*?^\.ends[^\n]*", text
        )
        require(match and sorted(match[1].split()) == sorted(ports.split()), cell)
        src, dst = work / (cell + ".before.spice"), work / (cell + ".normalized.spice")
        src.write_text(match[0].replace(match[1], ports, 1) + "\n")
        pads.normalize(src, dst, cell)
        fixed = dst.read_text().rstrip("\n").replace(ports, match[1], 1)
        text = text[: match.start()] + fixed + text[match.end() :]
    require(
        ".subckt chip_top " in text
        and text.split(".subckt chip_top ")[-1]
        == original.split(".subckt chip_top ")[-1],
        "Top-level connectivity changed",
    )
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    build, work = args.build.resolve(), args.out.resolve()
    pdk = Path(os.environ["PDK_ROOT"]).resolve() / "gf180mcuD"
    layout = routed_layout(build)
    work.mkdir(parents=True, exist_ok=False)
    files = {
        "gds": build / "backend-final/final/gds/chip_top.gds",
        "pnl": layout / "chip_top.pnl.v",
        "def": layout / "chip_top.def",
    }
    hashes = {k: pads.digest(v) for k, v in files.items()}
    scratch, artwork = flatten(files["gds"], files["pnl"].read_text(), work, pdk)
    view, deck = prepare_magic(pdk, work)
    if view != pdk:
        for path in (pdk / "libs.tech").iterdir():
            if path.name != "magic":
                (view / "libs.tech" / path.name).symlink_to(path)
        (view / ".config").symlink_to(pdk / ".config")
    scope = dict(
        inputs=hashes, scratch=pads.digest(scratch), magic=deck, artwork=artwork
    )
    (work / "scope.json").write_text(json.dumps(scope, indent=2) + "\n")
    cfg = json.loads((build / "resolved-config.json").read_text())
    require(Path(cfg["PDK_ROOT"]).resolve() == pdk.parent, "PDK mismatch")
    # Resolved source paths can move after a run. Use its own saved timing file.
    cfg.update(
        FALLBACK_SDC=str((layout / "chip_top.sdc").resolve(strict=True)),
        MAGIC_EXT_USE_GDS=True,
        DESIGN_DIR=str(FLOW),
        LVS_IGNORE_CELLS=artwork,
        EXTRA_SPICE_MODELS=[
            str(
                pdk
                / "libs.ref/gf180mcu_ocd_ip_sram/spice/gf180mcu_ocd_ip_sram__sram1024x8m8wm1.spice"
            )
        ],
    )

    def run(cls, state, root):
        variables = cls.get_all_config_variables()
        own = {v.name: cfg[v.name] for v in variables if v.name in cfg}
        base = pdk.parent
        if cls is Magic.SpiceExtraction:
            base = view.parent
            own["PDK_ROOT"] = str(base)
            for key in ("MAGICRC", "MAGIC_TECH", "MAGIC_PDK_SETUP"):
                if key in own:
                    own[key] = own[key].replace(str(pdk.parent), str(base))
        config, _ = Config.load(
            own,
            flow_config_vars=variables,
            design_dir=str(FLOW),
            pdk_root=str(base),
            _load_pdk_configs=False,
        )
        return cls(config=config, state_in=state).start(step_dir=str(root / cls.id))

    state = State.loads(
        json.dumps({k: str(v) for k, v in (files | {"gds": scratch}).items()})
    )
    for cls in (Magic.SpiceExtraction, Checker.IllegalOverlap):
        state = run(cls, state, work)
    raw = run(Netgen.LVS, state, work)
    raw_metrics = dict(raw.metrics)
    print("As extracted", raw_metrics, flush=True)
    raw_state = json.loads((work / "Checker.IllegalOverlap/state_out.json").read_text())
    original = Path(raw_state["spice"]).read_text()
    oriented = work / "oriented.spice"
    oriented.write_text(orient(original, work))
    raw_state["spice"] = str(oriented)
    state = State.loads(json.dumps(raw_state))
    for cls in (Netgen.LVS, Checker.LVS):
        state = run(cls, state, work / "oriented")
    metrics = dict(state.metrics)
    require(
        metrics.get("design__lvs_error__count") == 0
        and metrics.get("magic__illegal_overlap__count") == 0,
        metrics,
    )
    require({k: pads.digest(v) for k, v in files.items()} == hashes, "inputs changed")
    report = dict(scope, raw=raw_metrics, oriented=metrics)
    (work / "result.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    print("With oriented DSS fingers", metrics)


if __name__ == "__main__":
    main()
