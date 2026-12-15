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
    for group in ("rtl", "physical_inputs"):
        for path, expected in manifest[group].items():
            check_file(ROOT / path, expected)
    print(f"Matched {len(sources)} RTL and {len(manifest['physical_inputs'])} physical inputs.")
    return sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, help="Also check staged sources and the mapped netlist")
    parser.add_argument("--layout", type=Path, help="Also check all five routed views")
    parser.add_argument("--archive", type=Path, help="Verify the local manufacturing bundle")
    args = parser.parse_args()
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
        check_file(args.archive / "manifest.json", m["original_manifest_sha256"])
        for name, expected in m["archives"].items():
            check_file(args.archive / name, expected)
        gds = args.archive / m["input_file"]
        check_file(gds, m["input_gzip_sha256"])
        check_file(gds, m["input_gds_sha256"], unpack=True)
        print(f"Matched {m['manufacturing_id']} archives and both GDS hashes.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
