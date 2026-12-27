"""Assemble or validate the portable archived electrical models, including the two reviewed channel helpers."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
DEFAULT_PD = ROOT / "artifacts/pdk-18519922/gf180mcuD"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(path, expected):
    if not path.is_file() or sha(path) != expected:
        raise ValueError(f"Missing or changed electrical input {path}")


def verify(bundle, pdk=DEFAULT_PD, archive=None):
    manifest = json.loads((HERE / "sources.json").read_text())
    for key, digest in manifest["checkout"].items():
        # The signed record uses the path in the historical checkout.
        path = key.replace("hardware/boards/motherboard/", "build/boards/fixtures/motherboard/")
        check(ROOT / path, digest)
    for key, digest in manifest["pdk"].items():
        check(pdk / key, digest)
    for name, item in manifest["models"].items():
        dest = bundle / name
        if archive:
            src = archive / item["source"]
            check(src, item["sha256"])
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
        check(dest, item["sha256"])
    return sha(HERE / "sources.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--pdk", type=Path, default=DEFAULT_PD)
    parser.add_argument(
        "--archive",
        type=Path,
        help="Historical verification tree used only when exporting the bundle",
    )
    args = parser.parse_args()
    print("Verified", verify(args.bundle, args.pdk, args.archive))
