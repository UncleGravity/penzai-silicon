# SPDX-License-Identifier: Apache-2.0
"""Check optional model benchmarks without reading private inputs."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from verification.benchmarks.validate_fp32_models import main


class ModelInputs(unittest.TestCase):
    def assert_rejected(self, args, message):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as err:
            with self.assertRaises(SystemExit) as exit:
                main(args)
        self.assertNotEqual(exit.exception.code, 0)
        self.assertIn(message, err.getvalue())

    def test_no_model(self):
        self.assert_rejected([], "select at least one benchmark")

    def test_missing_requested_model(self):
        with TemporaryDirectory() as root:
            self.assert_rejected(["--q1", str(Path(root) / "missing.gguf")], "missing.gguf")

    def test_partial_audio_export(self):
        with TemporaryDirectory() as root:
            archive = Path(root) / "native-ffns.npz"
            with ZipFile(archive, "w") as z:
                z.writestr("projection.codes_int8.npy", b"")
            self.assert_rejected(["--audio", str(archive)], "44 distinct FastConformer projections")
