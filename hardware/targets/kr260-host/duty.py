#!/usr/bin/env python3
"""Stage the optional 23/17 ns KR260 forwarded-clock prototype; never program it."""
import argparse
import json
from pathlib import Path

import prototype

ROOT = Path(__file__).resolve().parents[3]


def stage(directory, replay_from=None):
    prototype.stage_host(directory, True)
    target = directory / "input"
    recipe = (target / "kr260.tcl").read_text()
    recipe = prototype.replace_once(recipe, "verilog_define {HOST_PHASE_SWEEP}",
                                    "verilog_define {HOST_PHASE_SWEEP HOST_DELAYED_CLOCK HOST_DUTY_CLOCK}")
    (target / "kr260.tcl").write_text(recipe)
    (target / "bench_phase.tcl").write_bytes((ROOT / "hardware/targets/kr260-host/duty_checks.tcl").read_bytes())
    manifest = json.loads((target / "prepare-manifest.json").read_text())
    sources = (prototype.HOST_SOURCES | prototype.PHASE_SOURCES
               | {"hardware/targets/kr260-host/duty.py", "hardware/targets/kr260-host/duty_checks.tcl"})
    sources -= {"hardware/targets/kr260-host/bench_phase.tcl", "hardware/targets/kr260-host/bench_review.py"}
    manifest.update(profile="duty-clock", defines=["HOST_PHASE_SWEEP", "HOST_DELAYED_CLOCK", "HOST_DUTY_CLOCK"],
                    requested_schedule_ns={"base_period": 10, "period_q1": 40, "high_q1": 23,
                                           "low_q1": 17, "rise_phase": 1, "fall_phase": 24,
                                           "sample_home": 6.5, "sample_operating": 7.5,
                                           "operating_relative_phase_steps": 56},
                    sources={name: prototype.sha(ROOT / name) for name in sorted(sources)},
                    generated={name: prototype.sha(target / name)
                               for name in sorted(prototype.HOST_STAGED | prototype.PHASE_STAGED)},
                    scope="Optional paired-launch forwarded-clock ASIC prototype; exact realized waveform and all related-clock timing require routed review")
    snapshots = directory / "source"
    for name, digest in manifest["sources"].items():
        source, destination = ROOT / name, snapshots / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        assert prototype.sha(destination) == digest
    if replay_from is not None:
        parent_manifest_path = replay_from / "input/prepare-manifest.json"
        parent = json.loads(parent_manifest_path.read_text())
        # Only the report helper may differ; every synthesized source, pin file
        # and implementation recipe must be byte-identical to the routed run.
        for name, digest in manifest["generated"].items():
            if name != "bench_phase.tcl":
                assert parent["generated"][name] == digest, name
        vm_path = replay_from / "vm-build.json"
        vm = json.loads(vm_path.read_text())
        manifest["implementation_parent"] = {
            "directory": str(replay_from), "windows_project": vm["local_project"],
            "artifact_sha256": {str(path): prototype.sha(path) for path in
                                [parent_manifest_path, vm_path, replay_from / "routed.dcp", replay_from / "vivado.log", replay_from / "synth-run-used.tcl"]}}
    manifest["source_snapshots"] = {name: str((snapshots / name).resolve()) for name in manifest["sources"]}
    (target / "prepare-manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--replay-from", type=Path, help="Replay reports from a byte-matched routed implementation; no resynthesis/reroute")
    args = parser.parse_args()
    stage(args.directory.resolve(), args.replay_from.resolve() if args.replay_from else None)
