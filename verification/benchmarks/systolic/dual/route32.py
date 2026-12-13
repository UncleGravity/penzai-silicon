"""Stage a 32-lane engine on the unmodified Shohin floorplan and supply grid."""

import argparse
import hashlib
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROFILE = Path("hardware/targets/gf180-asic/profile2-fp32").resolve()
sys.path.insert(0, str(PROFILE))


def stage(
    build, engine, *, arbiter=None, endpoint=None, synth_only=False, density=None
):
    import implement
    from librelane.common import set_tpe

    if not PROFILE.is_dir():
        raise ValueError("Start in the repository root")
    build.mkdir(parents=True)
    if shutil.disk_usage(build).free < 40 * 1024**3:
        raise ValueError("Less than 40 GiB free")
    pdk = Path(os.environ["PDK_ROOT"]).resolve() / "gf180mcuD"
    implement.prepare(build, pdk, phase_gates=True)
    manifest = build / "rtl-sha256.json"
    inputs = json.loads(manifest.read_text())
    sources = json.loads((PROFILE / "sources.json").read_text())
    replacements = {"fp32_matmul_engine.sv": engine}
    if arbiter is not None:
        replacements["fp32_bank_arbiter.sv"] = arbiter
    if endpoint is not None:
        replacements["fp32_matmul_endpoint.sv"] = endpoint
    for name, src in replacements.items():
        dst = build / "sources" / name
        shutil.copyfile(src, dst)
        inputs[sources[name]] = hashlib.sha256(dst.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(inputs, indent=2) + "\n")
    path = build / "config.json"
    cfg = json.loads(path.read_text())
    cfg.update(OPENROAD_THREADS=6, STA_THREADS=3)
    if density is not None:
        cfg["PL_TARGET_DENSITY_PCT"] = density
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    set_tpe(ThreadPoolExecutor(4))
    flow = implement.configure(build, pdk)
    stop = "Yosys.Synthesis" if synth_only else "OpenROAD.GlobalRouting-1"
    print("Building through", stop, flush=True)
    flow.start(_force_run_dir=str(build / "route"), to=stop)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument(
        "--arbiter", type=Path, help="Replace the SRAM bank arbiter too"
    )
    parser.add_argument(
        "--endpoint", type=Path, help="Replace the endpoint wrapper too"
    )
    parser.add_argument("--synth-only", action="store_true", help="Stop after mapping")
    parser.add_argument(
        "--density", type=int, help="Global placement density in percent"
    )
    args = parser.parse_args()
    if args.density is not None and not 0 < args.density < 100:
        parser.error("--density must be between 1 and 99")
    arbiter = args.arbiter.resolve(strict=True) if args.arbiter else None
    stage(
        args.build.resolve(),
        args.engine.resolve(strict=True),
        arbiter=arbiter,
        endpoint=args.endpoint.resolve(strict=True) if args.endpoint else None,
        synth_only=args.synth_only,
        density=args.density,
    )


if __name__ == "__main__":
    main()
