# SPDX-License-Identifier: Apache-2.0
"""Independent inputs for checking classifier recordings with ONNX Runtime."""
import hashlib
from math import gcd
from pathlib import Path

import numpy as np
import onnxruntime as ort
import soundfile as sf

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
        from scipy.signal import resample_poly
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


def check_file(path: Path, expected: str) -> None:
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {path}: expected {expected}, found {actual}")
