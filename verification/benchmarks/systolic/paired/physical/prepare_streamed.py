"""Restore the exact streamed routing inputs in a new work directory.

Run at the project root. Skip --archive to rebind an already extracted
checkpoint after moving it. Prior reports are historical, not regenerated.
"""

import argparse
import hashlib
import json
import os
import re
import tarfile
from pathlib import Path

ARCHIVE = "02d453e2e249abd5a67b7b9d55d8dffaa5da4a6621060015a6fb53d4efc69b16"
SEED_DEF = "969c16855f2ceb41ae98ff6024fb0e1020a0385c5a6969d2b33fcc588249f8df"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def rebind(build, root):
    if digest(build / "localroute/chip_top.def") != SEED_DEF:
        raise ValueError("Unrecognized streamed layout")
    for name, expected in json.loads((build / "rtl-sha256.json").read_text()).items():
        src = Path(name)
        if digest(root / src) != expected:
            raise ValueError(f"Live source differs from the checkpoint: {src}")
        relative = (
            Path("platform/chip_config.svh")
            if src.name == "chip_config.svh"
            else Path(src.name)
        )
        path = build / "sources" / relative
        # Original saved archive missed the nested platform header.
        if not path.exists() and src == Path(
            "hardware/targets/gf180-asic/rtl/platform/chip_config.svh"
        ):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((root / src).read_bytes())
        if digest(path) != expected:
            raise ValueError(f"Unexpected RTL content: {path}")
    cfg = json.loads((build / "resolved-config.json").read_text())
    base = Path(cfg["CELL_LIBS"]["*_tt_025C_3v30"][0]).parents[1]
    old_root = Path(cfg["MACROS"]["gf180mcu_ws_ip__qrcode_id"]["gds"][0]).parents[6]
    pdk = Path(os.environ.get("PDK_ROOT", root / "artifacts/pdk-18519922")).resolve()
    pairs = [(cfg["PDK_ROOT"], pdk), (base, build), (old_root, root)]
    for path in [
        build / "resolved-config.json",
        build / "config.json",
        *(build / "route/06-yosys-synthesis").glob("*.json"),
    ]:
        original = path.read_text()
        text = original
        for before, after in pairs:
            text = text.replace(
                '"' + str(before) + "/", '"' + str(after) + "/"
            ).replace('"' + str(before) + '"', '"' + str(after) + '"')
        for item in set(re.findall(r'"(/[^"]+?)"', text)):
            if "*" not in item and not Path(item).exists():
                raise FileNotFoundError(f"{path.name} references {item}")
        if original != text:
            path.write_text(text)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--archive", type=Path)
    a = p.parse_args()
    b = a.build.resolve()
    if a.archive:
        if digest(a.archive) != ARCHIVE:
            p.error("Expected the original paired-d52d410/streamed.tar.gz")
        b.mkdir(parents=True)
        with tarfile.open(a.archive, "r:gz") as f:
            f.extractall(
                b,
                members=(m for m in f if not m.name.startswith("drt0/")),
                filter="data",
            )
    rebind(b, Path.cwd())


if __name__ == "__main__":
    main()
