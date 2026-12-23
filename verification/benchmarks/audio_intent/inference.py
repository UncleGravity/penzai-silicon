"""Run the frozen car-intent frontend and full classifier on CPU."""

from math import gcd
from pathlib import Path

import numpy as np
import onnxruntime as ort
import soundfile as sf
from scipy.signal import resample_poly

from .assets import PACKAGE_SHA256, verify_package

SAMPLE_RATE = 16_000
MAX_SECONDS = 3
MAX_SAMPLES = MAX_SECONDS * SAMPLE_RATE
# The exported mel normalizer needs two valid 10 ms frames.
MIN_SAMPLES = 320


def read_wav(path: Path) -> np.ndarray:
    """Mix to mono, resample, and return the first three seconds as [1, samples]."""
    try:
        source = sf.SoundFile(path)
    except sf.LibsndfileError as error:
        raise ValueError(f"Could not open audio file {path}: {error}") from error
    with source:
        rate = source.samplerate
        # Keep a little filter context past the crop so the last samples match
        # resampling the full recording, even for high-rate or very long WAVs.
        context = 32 * max(1, (rate + SAMPLE_RATE - 1) // SAMPLE_RATE)
        samples = source.read(MAX_SECONDS * rate + context, dtype="float32", always_2d=True)
    if not samples.size:
        raise ValueError(f"Empty audio: {path}")
    mono = samples.mean(axis=1)
    if rate != SAMPLE_RATE:
        common = gcd(rate, SAMPLE_RATE)
        mono = resample_poly(mono, SAMPLE_RATE // common, rate // common)
    return np.ascontiguousarray(mono[None, :MAX_SAMPLES], dtype=np.float32)


def cpu_session(path: Path | bytes, threads: int = 1):
    """Keep audio preprocessing and classifier arithmetic consistent across runners."""
    if threads < 1:
        raise ValueError("Use at least one ONNX Runtime thread")
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(path if isinstance(path, bytes) else str(path), options, providers=["CPUExecutionProvider"])


class IntentModel:
    """Use each export's embedded rejection decision and label ordering."""

    def __init__(self, directory: Path, *, threads: int = 1, extras=()):
        self.metadata = metadata = verify_package(directory.parent, directory.name, *extras)
        self.package_sha256 = PACKAGE_SHA256[directory.name]
        self.graph_sha256 = {name: metadata["artifacts"][name] for name in ("frontend.onnx", "full.onnx")}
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
