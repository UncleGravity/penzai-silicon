"""Match a checkout and any supplied physical views to the Shohin manufacturing record."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "releases/gf180mcu/manifest.json"
PROFILE = ROOT / "hardware/targets/gf180-asic/profile2-fp32"


def check_file(path, expected, *, unpack=False):
    digest = hashlib.sha256()
    with (gzip.open if unpack else open)(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        view = "uncompressed " if unpack else ""
        raise ValueError(f"{view}{path} differs from the manufacturing record")


def check_sources(manifest):
    sources = json.loads((PROFILE / "sources.json").read_text())
    if set(sources.values()) != set(manifest["rtl"]) or len(sources) != len(manifest["rtl"]):
        raise ValueError("ASIC source list differs from the manufacturing record")
    for group in ("rtl", "physical_inputs", "integration"):
        for path, expected in manifest[group].items():
            check_file(ROOT / path, expected)
    carrier = ROOT / "hardware/boards/shohin"
    for name, expected in json.loads((carrier / "carrier.json").read_text())["inputs"].items():
        check_file(carrier / name, expected)
    # The sibling Penzai sources are checked separately by make host-check.
    profiles = ROOT / "hardware/targets/kr260-host/shohin"
    for profile in ("bringup", "centered"):
        directory = profiles / profile
        hashes = (directory / "sources.sha256").read_text().splitlines()
        expected = {Path(name).name: sha for sha, name in map(str.split, hashes)}
        for name in manifest["local_host_files"][profile]:
            check_file(directory / name, expected[name])
    print(f"Matched {len(sources)} RTL sources, physical inputs, carrier and host profiles.")
    return sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, help="Also check staged sources and the mapped netlist")
    parser.add_argument("--layout", type=Path, help="Also check all five routed views")
    parser.add_argument("--archive", type=Path, help="Verify the local manufacturing bundle")
    parser.add_argument("--restore", type=Path, help="Restore the exact routed views and raw GDS into a fresh build")
    args = parser.parse_args()
    if args.restore and not args.archive:
        parser.error("--restore requires --archive")
    m = json.loads(MANIFEST.read_text())
    sources = check_sources(m)
    if args.build:
        for name, path in sources.items():
            check_file(args.build / "sources" / name, m["rtl"][path])
        check_file(args.build / "route/06-yosys-synthesis/chip_top.nl.v", m["netlists"]["synth"])
        print("Matched staged RTL and synthesized netlist.")
    if args.layout:
        for name, expected in m["route"].items():
            check_file(args.layout / name, expected)
        print("Matched routed DEF, ODB, SDC and both netlists.")
    if args.archive:
        for name, expected in m["archives"].items():
            check_file(args.archive / name, expected)
        gds = args.archive / m["input_file"]
        check_file(gds, m["input_gzip_sha256"])
        check_file(gds, m["input_gds_sha256"], unpack=True)
        print(f"Matched {m['manufacturing_id']} archives and both GDS hashes.")
    if args.restore:
        import shutil
        import tarfile
        layout = args.restore / "candidate"
        raw = args.restore / "backend-final/final/gds/chip_top.gds"
        if layout.exists() or raw.exists():
            parser.error("Use a fresh build directory. Existing layout or GDS found.")
        with tarfile.open(args.archive / "routed.tar.gz") as archive:
            members = [m for m in archive if m.isfile() and m.name.startswith("candidate/")]
            archive.extractall(args.restore, members=members, filter="data")
        for name, expected in m["route"].items():
            check_file(layout / name, expected)
        raw.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(gds, "rb") as src, raw.open("xb") as dest:
            shutil.copyfileobj(src, dest)
        print(f"Restored checked route, SPEF and pre-stamp layout to {args.restore}.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
