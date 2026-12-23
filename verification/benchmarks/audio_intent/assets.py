"""Identify the reviewed private model exports and check the graphs used for inference."""

import hashlib
import json
from pathlib import Path


DEFAULT_MODEL_ROOT = Path(__file__).resolve().parents[3] / "artifacts/ml/runs/car-task-v2/packages"
PACKAGE_SHA256 = {
    "teacher": "5a89a36e223d71ce5c8ad9e54768a17039759d78d2e0d2b90008af04b8f591e7",
    "original-native": "490b9c947781e792465be1e0155999856e5e8728afeafb0eedd0eb1357a263b7",
    "original-fp32": "8d48266ecedefe0c7100e5b97dba1f3dc5c43c042cb70152bc916bcda5232e4d",
    "fast-fp32": "f6d3f2e5c0fdc11c394a8189cc18abb094addd44038f94d31c68c5052b1e27bf",
    "fast-native": "5a659feba3581583d7a52c32dcf751d0afceab1be37180e33cbae2f8f9475820",
}


def _checked_file(path: Path, expected: str) -> None:
    try:
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except FileNotFoundError:
        raise FileNotFoundError(
            f"Missing {path}. Obtain {path.name} from the matching '{path.parent.name}' export."
        ) from None
    if actual != expected:
        raise ValueError(f"Model SHA-256 mismatch for {path}: expected {expected}, found {actual}")


def verify_package(model_root: Path, name: str, *extras: str) -> dict:
    """Verify one baseline's metadata and executable ONNX graphs, then return its metadata."""
    if name not in PACKAGE_SHA256:
        raise ValueError(f"Unknown model export {name!r}. Expected one of {', '.join(PACKAGE_SHA256)}.")
    directory = model_root / name
    manifest = directory / "package.json"
    _checked_file(manifest, PACKAGE_SHA256[name])
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    for filename in ("frontend.onnx", "full.onnx", *extras):
        _checked_file(directory / filename, metadata["artifacts"][filename])
    return metadata
