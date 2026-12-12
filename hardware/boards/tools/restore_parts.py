"""Verify the two connector STEP models, optionally restoring local vendor files."""
import argparse
import hashlib
import json
from pathlib import Path


SHARED = Path(__file__).resolve().parents[1] / "shared"


def restore(shared, source=None, include_pdfs=False):
    shared = shared.resolve()
    parts = shared / "references/parts"
    models = shared / "footprints/models"
    files = json.loads((parts / "manifest.json").read_text())["files"]
    pending = {}
    verified = 0
    for entry in files:
        path = Path(entry["file"])
        if path.suffix == ".pdf" and not include_pdfs:
            continue
        dest = (models if path.suffix == ".step" else parts) / path.name
        if dest.is_symlink() or (parts / path).resolve() != dest:
            raise ValueError(f"Unexpected vendor destination {path}")
        original = dest
        if not dest.exists() and source is not None:
            original = source / path.name
        if not original.is_file():
            raise ValueError(f"Missing {original}")
        data = original.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {original}")
        if original != dest:
            pending[dest] = data
        verified += 1

    # Validate the whole selection before creating any file. Never replace a local copy.
    for dest, data in pending.items():
        with dest.open("xb") as out:
            out.write(data)
    return verified, len(pending)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-dir", type=Path, help="Local folder with the vendor filenames")
    parser.add_argument("--all", action="store_true", help="Also check the six reference PDFs")
    args = parser.parse_args()
    try:
        checked, copied = restore(SHARED, args.from_dir, args.all)
    except (ValueError, OSError) as error:
        raise SystemExit(
            f"{error}\nSee hardware/boards/shared/references/parts/README.md for sources. "
            "Supply the exact files with --from-dir DIR or make pcb-models PCB_VENDOR_DIR=DIR."
        ) from None
    print(f"Verified {checked} vendor files. Restored {copied} missing files.")
