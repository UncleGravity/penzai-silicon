#!/usr/bin/env python3
"""Open a saved physical layout with the configuration that produced its state."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VIEWS = {"openroad": ("odb", "OpenROAD.OpenGUI"), "klayout": ("def", "KLayout.OpenGUI")}
KLAYOUT_SETTINGS = ("KLAYOUT_TECH", "KLAYOUT_PROPERTIES", "KLAYOUT_DEF_LAYER_MAP")
SAVED_IDENTITY = ("DESIGN_NAME", "PDK_ROOT", "PDK", "STD_CELL_LIBRARY", "PAD_CELL_LIBRARY")


def viewer_config(config_path, viewer):
    """Restore omitted viewer settings from this run, without changing its inputs."""
    config_path = Path(config_path)
    saved = json.loads(config_path.read_text())
    if viewer != "klayout":
        return saved
    # Step configs contain only that step's variables. A final checker omits
    # the viewer's technology files, even though earlier KLayout steps used them.
    step_number = int(config_path.parent.name.split("-", 1)[0])
    run = config_path.parent.parent
    earlier = [path / "config.json" for path in run.iterdir()
               if path.is_dir() and path.name.split("-", 1)[0].isdigit()
               and int(path.name.split("-", 1)[0]) < step_number]
    earlier.sort(key=lambda path: int(path.parent.name.split("-", 1)[0]), reverse=True)
    for path in earlier + [run / "resolved.json", run / "config.json"]:
        if all(saved.get(key) for key in KLAYOUT_SETTINGS):
            break
        if not path.is_file():
            continue
        candidate = json.loads(path.read_text())
        if (not saved.get("PDK_ROOT") or not saved.get("PDK")
                or any(saved.get(key) != candidate.get(key) for key in SAVED_IDENTITY)):
            continue
        for key in KLAYOUT_SETTINGS:
            if not saved.get(key) and candidate.get(key):
                saved[key] = candidate[key]
    missing = [key for key in KLAYOUT_SETTINGS if not saved.get(key)]
    if missing:
        raise ValueError(f"Saved run {run.name!r} has no matching KLayout viewer settings: "
                         + ", ".join(missing))
    for key in KLAYOUT_SETTINGS:
        if not Path(saved[key]).is_file():
            raise ValueError(f"Saved {key} file is missing: {saved[key]}")
    return saved


def select_layout(runs_dir, viewer="openroad", run_tag=None):
    """Find the newest completed state with an existing layout and saved config."""
    runs_dir = Path(runs_dir)
    view, _ = VIEWS[viewer]
    if run_tag:
        if Path(run_tag).name != run_tag or not (runs_dir / run_tag).is_dir():
            raise ValueError(f"No such run: {run_tag}")
        runs = [runs_dir / run_tag]
    else:
        runs = list(runs_dir.iterdir()) if runs_dir.is_dir() else []
    candidates = []
    for run in runs:
        if not run.is_dir():
            continue
        steps = [path for path in run.iterdir()
                 if path.is_dir() and path.name.split("-", 1)[0].isdigit()]
        for step in sorted(steps, key=lambda path: int(path.name.split("-", 1)[0]), reverse=True):
            state_path, config_path = step / "state_out.json", step / "config.json"
            if not state_path.is_file() or not config_path.is_file():
                continue
            state = json.loads(state_path.read_text())
            layout = state.get(view)
            if layout and Path(layout).is_file():
                if viewer == "klayout":
                    saved = json.loads(config_path.read_text())
                    use_gds = saved.get("KLAYOUT_GUI_USE_GDS", saved.get("KLAYOUT_PRIORITIZE_GDS", True))
                    if use_gds and state.get("gds"):
                        layout = state["gds"]
                candidates.append((state_path, config_path, Path(layout)))
                break
    if not candidates:
        scope = f"run {run_tag!r}" if run_tag else "saved runs"
        raise ValueError(f"No usable {view.upper()} layout in {scope}. "
                         "Synthesis alone creates no layout; run make build-first-silicon first.")
    selected = max(candidates, key=lambda item: item[0].stat().st_mtime_ns)
    if not selected[2].is_file():
        raise ValueError(f"Saved layout file is missing: {selected[2]}")
    return selected


def step_settings(saved, viewer):
    from librelane.steps import Step

    variables = Step.factory.get(VIEWS[viewer][1]).get_all_config_variables()
    allowed = {variable.name for variable in variables}
    return {name: value for name, value in saved.items() if name in allowed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("viewer", choices=VIEWS)
    parser.add_argument("--build", type=Path, default=ROOT / "build/asic/profile2-lean-18519922-mask05",
                        help="ASIC run containing the resolved configuration and final layout")
    parser.add_argument("--layout", type=Path, help="Override the selected physical layout directory")
    parser.add_argument("--run-tag", help="Select this run instead of the newest saved layout")
    parser.add_argument("--dry-run", action="store_true", help="Show the selected layout without opening a window")
    args = parser.parse_args()
    try:
        physical = args.build.resolve()
        if args.run_tag:
            state, config, layout = select_layout(physical, args.viewer, args.run_tag)
            saved = viewer_config(config, args.viewer)
        else:
            view = VIEWS[args.viewer][0]
            final = args.layout.resolve() if args.layout else next(
                (physical / d for d in ("candidate", "eco-final", "final") if (physical / d).is_dir()),
                physical / "eco-final")
            layout = final / ("chip_top." + view)
            if not layout.is_file():
                raise ValueError("Selected layout is missing. Check PROFILE2_BUILD and PROFILE2_LAYOUT.")
            saved = json.loads((physical / "resolved-config.json").read_text())
            if args.viewer == "klayout":
                for key in KLAYOUT_SETTINGS:
                    if not saved.get(key) or not Path(saved[key]).is_file():
                        raise ValueError(f"Missing {key} from the saved layout environment")
            state = None
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
    if state:
        print(f"Opening saved run: {state.parent.parent.name} ({state.parent.name})", flush=True)
    print(f"Layout: {layout}", flush=True)
    print(f"Saved libraries: {saved.get('STD_CELL_LIBRARY')} / {saved.get('PAD_CELL_LIBRARY')}", flush=True)
    print("This is the saved layout; current RTL changes are not rebuilt.", flush=True)
    # Viewer logs belong outside the source run. Opening a GUI must not replace
    # its resolved configuration or make it the newest implementation run.
    parent = ROOT / "build/views"
    if args.dry_run:
        temporary = tempfile.TemporaryDirectory(prefix="layout-view-")
        output = temporary.name
    else:
        parent.mkdir(parents=True, exist_ok=True)
        output = tempfile.mkdtemp(prefix=args.viewer + "-", dir=parent)
    viewer_config_path = Path(output) / "viewer-config.json"
    viewer_config_path.write_text(json.dumps(step_settings(saved, args.viewer), indent=2) + "\n")
    if state is None:
        state = Path(output) / "state.json"
        views = {VIEWS[args.viewer][0]: str(layout)}
        if args.viewer == "openroad":
            spef = final / "signoff/spef" if (final / "signoff/spef").is_dir() else final
            corners = {rc + "_*": str(spef / (rc + ".spef")) for rc in ("min", "nom", "max")}
            if all(Path(path).is_file() for path in corners.values()):
                views["spef"] = corners
        state.write_text(json.dumps(views))
    if args.dry_run:
        from librelane.steps import Step

        try:
            Step.factory.get(VIEWS[args.viewer][1]).load(str(viewer_config_path), str(state))
        finally:
            temporary.cleanup()
        return
    command = [sys.executable, "-m", "librelane.steps", "run", "--id", VIEWS[args.viewer][1],
               "--config", str(viewer_config_path), "--state-in", str(state), "--output", output]
    raise SystemExit(subprocess.call(command, cwd=ROOT))


if __name__ == "__main__":
    main()
