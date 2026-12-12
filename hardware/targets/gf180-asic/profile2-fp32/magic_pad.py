"""Local GF180 pad extraction compatibility for Magic 8.3.706 and PDK 18519922."""

import shutil
from hashlib import sha256
from pathlib import Path

DECK = Path("libs.tech/magic/gf180mcuD-extract.tech")
STOCK_SHA = "4909f7d395f1f5e9fc0c74449d625815d285e7419b82ba46467a5ed400c0ec14"
ORDERED_SHA = "363afa701c8b2cab570560e82e08ef6c876c1b5d02cbc1eb61c7acfea498d719"


def reorder_dss(deck: bytes) -> bytes:
    """Put the mixed-diffusion form first for each 6 V polarity. Keep every rule."""
    lines = deck.splitlines(keepends=True)
    for polarity in (b"pfet", b"nfet"):
        prefix = b" device msubcircuit " + polarity + b"_06v0_dss "
        pair = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        if len(pair) != 2 or pair[1] != pair[0] + 2:
            raise ValueError(f"Unexpected Magic rule pair for {prefix.decode().strip()}")
        i, j = pair
        lines[i:j + 2] = lines[j:j + 2] + lines[i:j]
    return b"".join(lines)


def prepare_magic(pdk: Path, work: Path, *, stock: bool = False):
    """Return the PDK view for this Magic subprocess only, plus its provenance."""
    source = (pdk / DECK).read_bytes()
    original = sha256(source).hexdigest()
    effective = original
    view = pdk
    # On this deck, the stock order loses all 20 output fingers in bi_24t.
    # Other PDKs run unchanged and must pass the same device and LVS checks.
    if original == STOCK_SHA and not stock:
        view = work / "magic-pdk" / pdk.name
        shutil.copytree((pdk / DECK).parent, (view / DECK).parent, copy_function=shutil.copyfile)
        (view / "libs.ref").symlink_to((pdk / "libs.ref").resolve(), target_is_directory=True)
        (view / DECK).write_bytes(reorder_dss(source))
        effective = sha256((view / DECK).read_bytes()).hexdigest()
        if effective != ORDERED_SHA:
            raise ValueError("Unexpected local Magic DSS extraction deck")
    return view, {"source_sha256": original, "effective_sha256": effective,
                  "reordered_6v_dss": view != pdk}
