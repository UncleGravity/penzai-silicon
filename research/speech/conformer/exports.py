# SPDX-License-Identifier: Apache-2.0
"""Independent CPU reference for the five exports in this study."""
import json
from pathlib import Path

import numpy as np

from verification.accord.host.inputs import MAX_SAMPLES, MIN_SAMPLES, check_file, cpu_session

PACKAGE_SHA256 = json.loads(Path(__file__).with_name("results.json").read_text())["packages"]


def verify_package(model_root: Path, name: str, *extras: str) -> dict:
    """Verify one baseline's metadata and executable ONNX graphs, then return its metadata."""
    if name not in PACKAGE_SHA256:
        raise ValueError(f"Unknown model export {name!r}. Expected one of {', '.join(PACKAGE_SHA256)}.")
    directory = model_root / name
    manifest = directory / "package.json"
    check_file(manifest, PACKAGE_SHA256[name])
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    for filename in ("frontend.onnx", "full.onnx", *extras):
        check_file(directory / filename, metadata["artifacts"][filename])
    return metadata


class IntentModel:
    """Use each export's embedded rejection decision and label ordering."""

    def __init__(self, directory: Path, *, threads: int = 1, extras=()):
        self.metadata = metadata = verify_package(directory.parent, directory.name, *extras)
        self.intents = tuple(metadata["intents"])
        self.policy = {key: value for key, value in metadata["policy"].items()
                       if key in ("kind", "confidence_threshold", "gate_threshold")}
        self.frontend = cpu_session(directory / "frontend.onnx", threads)
        self.classifier = cpu_session(directory / "full.onnx", threads)

    def predict(self, waveform: np.ndarray) -> dict:
        """Accept one preprocessed waveform and return its top class and gated action."""
        return self.classify(self.features(waveform))

    def features(self, waveform: np.ndarray) -> dict:
        if waveform.ndim != 2 or waveform.shape[0] != 1 or waveform.dtype != np.float32:
            raise ValueError("Expected one float32 waveform of shape [1, samples]")
        if not MIN_SAMPLES <= waveform.shape[1] <= MAX_SAMPLES:
            raise ValueError("Expected between 20 ms and 3 s of 16 kHz audio")
        if not np.isfinite(waveform).all():
            raise ValueError("Audio contains a nonfinite sample")
        features, lengths = self.frontend.run(["mel/features", "mel/features_lens"], {"audio": waveform})
        return {"mel": np.ascontiguousarray(features.transpose(0, 2, 1)), "lengths": lengths}

    def classify(self, feed: dict) -> dict:
        probs, gate, action = self.classifier.run(["probs", "gate_probability", "action"], feed)
        if not np.isfinite(probs).all() or not np.isfinite(gate).all():
            raise ValueError("The classifier produced a nonfinite probability")
        top = int(probs[0].argmax())
        index = int(action[0])
        if index not in (top, len(self.intents)):
            raise ValueError(f"The classifier returned an unexpected action index: {index}")
        return {
            "top_intent": self.intents[top],
            "confidence": float(probs[0, top]),
            "gate_probability": float(gate[0]) if self.policy["kind"] == "gate" else None,
            "action": self.intents[index] if index < len(self.intents) else None,
        }
