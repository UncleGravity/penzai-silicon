"""Stage a four-clock engine on the unmodified Shohin floorplan and supply grid."""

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


def stage(build, engine):
    import implement
    from librelane.common import set_tpe

    if not PROFILE.is_dir():
        raise ValueError("Start in the repository root")
    build.mkdir(parents=True)
    if shutil.disk_usage(build).free < 40 * 1024**3:
        raise ValueError("Less than 40 GiB free")
    pdk = Path(os.environ["PDK_ROOT"]).resolve() / "gf180mcuD"
    implement.prepare(build, pdk, phase_gates=True)
    name = "fp32_matmul_engine.sv"
    shutil.copyfile(engine, build / "sources" / name)
    manifest = build / "rtl-sha256.json"
    inputs = json.loads(manifest.read_text())
    key = json.loads((PROFILE / "sources.json").read_text())[name]
    inputs[key] = hashlib.sha256(engine.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(inputs, indent=2) + "\n")
    path = build / "config.json"
    cfg = json.loads(path.read_text())
    cfg.update(OPENROAD_THREADS=6, STA_THREADS=3)
    path.write_text(json.dumps(cfg, indent=2) + "\n")
    set_tpe(ThreadPoolExecutor(4))
    flow = implement.configure(build, pdk)
    stop = "OpenROAD.GlobalRouting-1"
    print("Building through", stop, flush=True)
    flow.start(_force_run_dir=str(build / "route"), to=stop)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    stage(args.build.resolve(), args.engine.resolve(strict=True))


if __name__ == "__main__":
    main()
