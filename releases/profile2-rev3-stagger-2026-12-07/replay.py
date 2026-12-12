"""Reproduce the three local passes from this review's archived first-pass ODB."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "hardware/targets/gf180-asic/profile2-fp32"))
from signoff import corner_libs, run_openroad


def verify(folder, checksums):
    for name, expected in checksums.items():
        with (folder / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Unrecognized layout view {folder / name}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    source = args.input.resolve()
    expected = json.loads((HERE / "views.json").read_text())
    verify(source, expected["input"])
    cfg = json.loads((args.build / "resolved-config.json").read_text())
    libs = corner_libs(cfg, "ff_n40C_3v60")
    args.out.mkdir(parents=True, exist_ok=False)
    for stage, name in enumerate(["local1", "local2", "candidate"], start=1):
        target = args.out.resolve() / name
        target.mkdir()
        shutil.copyfile(source / "chip_top.sdc", target / "chip_top.sdc")
        lines = [f"read_liberty {{{path}}}" for path in libs]
        lines.extend(
            [
                f"read_db {{{source}/chip_top.odb}}",
                f"read_sdc {{{source}/chip_top.sdc}}",
                f"set stage {stage}",
                f"source {{{HERE}/repair.tcl}}",
            ]
        )
        run_openroad(target, "repair", "\n".join(lines), threads=8)
        verify(target, expected[name])
        print(f"All five {name} views match", flush=True)
        source = target


if __name__ == "__main__":
    main()
