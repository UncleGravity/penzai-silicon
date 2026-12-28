# SPDX-License-Identifier: Apache-2.0
"""Check a recorded inference or compare captures without accessing a board."""
from pathlib import Path

from .recording import check, diff

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/verification/accord"
