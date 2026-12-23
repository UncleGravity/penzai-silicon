# SPDX-License-Identifier: Apache-2.0
"""Local paths shared by the Accord runner and its integrations."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/verification/accord"
