"""Validate the package bundle and fixed receiver drive, SRAM and capacitance templates."""

import argparse
import os
import sys
import tarfile
from pathlib import Path

from core import MODELS, PDK, ROOT, WORK, digest, read

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "package"))
from bundle import verify

DRIVES = WORK / "drives"
INPUTS = Path(
    os.environ.get("POWER_INPUTS") or ROOT / "artifacts/releases/lean-dec9/inputs"
)


def verify_models():
    verify(MODELS, PDK)
    for group in ("drives", "profiles"):
        for name, record in read(HERE / f"{group}.json").items():
            target = WORK / group / name
            if digest(target) != record["sha256"]:
                raise ValueError(f"Changed power input {target}")


def unpack(inputs):
    # Extract only regular files under the expected top-level directories.
    for key, to in (
        ("verified-models", MODELS),
        ("power-drives", DRIVES),
        ("power-profiles", WORK / "profiles"),
    ):
        if to.exists():
            continue
        with tarfile.open(inputs / (key + ".tar.gz")) as archive:
            for member in archive:
                parts = Path(member.name).parts
                if Path(member.name).name.startswith("._"):
                    continue
                if member.name == "geometry.json" and key == "verified-models":
                    continue
                if parts[0] != to.name or not (member.isdir() or member.isfile()):
                    raise ValueError(member.name)
                archive.extract(member, path=to.parent, filter="data")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unpack", nargs="?", type=Path, const=INPUTS)
    args = parser.parse_args()
    if args.unpack:
        unpack(args.unpack)
    verify_models()
    print("Checked package models, board, PDK, power waveforms and capacitance")
